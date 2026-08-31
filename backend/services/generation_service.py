from __future__ import annotations

import json
import logging
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.config import AI_ROOT, DATA_ROOT, TEMPLATE_ROOT, WORKSPACE_ROOT, AppSettings
from app.errors import AppError, app_error
from app.models import (
    CandidateProfile,
    CompressedResumePlan,
    FactGuardResult,
    GenerationRequest,
    JobState,
    ResumeDocument,
)
from renderers.docx_renderer import DocxRenderer
from renderers.pdf_renderer import PdfRenderer
from services.codex_runner import CodexRunner
from services.compression import apply_compression_plan
from services.content_budgeter import (
    ReductionKind,
    apply_next_structural_reduction,
    estimate_resume_units,
    estimated_budget_for_pages,
    fit_to_estimated_budget,
)
from services.experience_cache import ExperienceCache
from services.fact_guard import (
    apply_corrections,
    enforce_conservative_responsibility,
    validate_candidate_profile,
    validate_resume_against_profile,
)
from services.file_service import ensure_output_dir, reserve_output_pair
from services.prompt_repository import PromptRepository
from services.settings_store import SettingsStore


LOGGER = logging.getLogger(__name__)
StatusCallback = Callable[[JobState, int, str], None]


@dataclass(frozen=True, slots=True)
class GenerationResult:
    docx_path: Path
    pdf_path: Path | None
    page_count: int | None
    warnings: tuple[str, ...]


def _noop_status(state: JobState, progress: int, message: str) -> None:
    del state, progress, message


class GenerationService:
    def __init__(
        self,
        settings: AppSettings,
        *,
        runner: CodexRunner | None = None,
        cache: ExperienceCache | None = None,
        settings_store: SettingsStore | None = None,
        prompts: PromptRepository | None = None,
        docx_renderer: DocxRenderer | None = None,
        pdf_renderer: PdfRenderer | None = None,
    ) -> None:
        self.settings = settings
        self.runner = runner or CodexRunner(
            model=settings.generation.codex_model,
            timeout_seconds=settings.generation.codex_timeout_seconds,
        )
        self.cache = cache or ExperienceCache(DATA_ROOT / "candidate_experience.txt")
        self.settings_store = settings_store or SettingsStore(DATA_ROOT / "settings.json")
        self.prompts = prompts or PromptRepository(AI_ROOT / "prompts", AI_ROOT / "schemas")
        self.docx_renderer = docx_renderer or DocxRenderer(TEMPLATE_ROOT / "base_resume.docx")
        self.pdf_renderer = pdf_renderer or PdfRenderer()
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        """Cancel an active generation when the local service is shutting down."""

        self._cancelled.set()
        cancel_all = getattr(self.runner, "cancel_all", None)
        if callable(cancel_all):
            cancel_all()

    def _ensure_active(self) -> None:
        if self._cancelled.is_set():
            raise app_error("SERVICE_STOPPING")

    def generate(
        self,
        request: GenerationRequest,
        status: StatusCallback = _noop_status,
    ) -> GenerationResult:
        self._ensure_active()
        jd = request.jd.strip()
        if not jd:
            raise app_error("JD_EMPTY")
        if request.experience_mode == "cached":
            raw_experience = self.cache.load()
            if not raw_experience:
                raise app_error("CACHE_EMPTY")
        else:
            raw_experience = request.experience_text.strip()
            if not raw_experience:
                raise app_error("EXPERIENCE_EMPTY")
        if len(jd) + len(raw_experience) > self.settings.generation.max_input_chars:
            raise app_error("INPUT_TOO_LONG")

        if request.save_experience and request.experience_mode == "pasted":
            self.cache.save(raw_experience)

        output_dir = self._resolve_output_dir(request.output_dir)
        self.settings_store.save_output_dir(output_dir)
        self.docx_renderer.validate_template()

        status(JobState.NORMALIZING, 10, "正在理解并建立经历事实档案")
        self._ensure_active()
        profile = self._normalize(raw_experience)
        validate_candidate_profile(profile, raw_experience)

        status(JobState.GENERATING, 35, "正在根据当前岗位选择真实经历")
        self._ensure_active()
        resume = self._generate_resume(jd, raw_experience, profile)
        validate_resume_against_profile(resume, profile)

        status(JobState.VALIDATING, 55, "正在检查事实、责任等级和量化数据")
        self._ensure_active()
        resume, guard_warnings = self._audit_and_correct(jd, raw_experience, profile, resume)
        validate_resume_against_profile(resume, profile)

        status(JobState.FITTING, 68, "正在按固定模板控制内容长度")
        resume = fit_to_estimated_budget(
            resume,
            target_pages=self.settings.generation.target_pages,
        )
        validate_resume_against_profile(resume, profile)

        warnings = list(guard_warnings)
        # Work on the destination volume so the final os.replace remains
        # atomic even when the user selects D:/ or another local drive.
        with tempfile.TemporaryDirectory(
            prefix=".resume-generation-",
            dir=output_dir,
        ) as directory:
            work_dir = Path(directory)
            working_docx = work_dir / "resume.docx"
            status(JobState.RENDERING, 78, "正在生成可编辑 DOCX")
            self._ensure_active()
            page_count = self._render_and_fit(
                jd,
                raw_experience,
                profile,
                resume,
                working_docx,
                status,
            )
            if page_count is None:
                warnings.append("当前环境无法读取 DOCX 实际页数，已使用固定内容预算完成版面控制。")

            with reserve_output_pair(
                output_dir,
                company=resume.target_company or "",
                role=resume.target_role,
            ) as reservation:
                reservation.commit_docx(working_docx)
                pdf_path: Path | None = None
                if self.settings.generation.enable_pdf:
                    status(JobState.CONVERTING_PDF, 92, "DOCX 已完成，正在尝试生成 PDF")
                    self._ensure_active()
                    try:
                        pdf_result = self.pdf_renderer.convert(
                            reservation.docx_path,
                            reservation.pdf_path,
                        )
                        pdf_path = pdf_result.path
                        page_count = pdf_result.page_count or page_count
                    except AppError as exc:
                        reservation.release_pdf_placeholder()
                        warnings.append(f"{exc.message} {exc.action}")
                else:
                    reservation.release_pdf_placeholder()
                return GenerationResult(
                    docx_path=reservation.docx_path,
                    pdf_path=pdf_path,
                    page_count=page_count,
                    warnings=tuple(warnings),
                )

    def _resolve_output_dir(self, requested: str) -> Path:
        value = requested.strip() or self.settings_store.load_output_dir()
        if value:
            path = Path(value).expanduser()
            if not path.is_absolute():
                path = WORKSPACE_ROOT / path
        else:
            path = self.settings.output_dir
        return ensure_output_dir(path)

    def _normalize(self, raw_experience: str) -> CandidateProfile:
        self._ensure_active()
        prompt = self.prompts.render(
            "input_normalizer.md",
            raw_experience_json=raw_experience,
        )
        payload = self.runner.generate(prompt, self.prompts.schema("candidate_profile.schema.json"))
        profile = self._validate_model(CandidateProfile, payload)
        return enforce_conservative_responsibility(profile)

    def _generate_resume(
        self,
        jd: str,
        raw_experience: str,
        profile: CandidateProfile,
    ) -> ResumeDocument:
        self._ensure_active()
        target_pages = self.settings.generation.target_pages
        layout = {
            "target_pages": target_pages,
            "weighted_text_budget": estimated_budget_for_pages(target_pages),
            "body_font_pt": 11,
            "max_summary_chars": 180,
            "max_bullets_per_experience": 4,
            "max_bullets_per_project": 4,
            "selection_order": [
                "remove_low_relevance_bullets",
                "remove_low_priority_projects",
                "reduce_project_bullets",
                "compress_summary",
                "compress_long_bullets",
            ],
        }
        prompt = self.prompts.render(
            "resume_generator.md",
            jd_text_json=jd,
            raw_experience_json=raw_experience,
            candidate_profile_json=profile.model_dump(mode="json"),
            layout_constraints_json=layout,
        )
        payload = self.runner.generate(prompt, self.prompts.schema("resume.schema.json"))
        return self._validate_model(ResumeDocument, payload)

    def _audit_and_correct(
        self,
        jd: str,
        raw_experience: str,
        profile: CandidateProfile,
        resume: ResumeDocument,
    ) -> tuple[ResumeDocument, tuple[str, ...]]:
        warnings: list[str] = []
        current = resume
        for attempt in range(2):
            guard = self._run_fact_guard(jd, raw_experience, profile, current)
            if guard.verdict == "approved":
                self._validate_guard_coverage(current, guard)
                warnings.extend(item.explanation for item in guard.violations if item.severity == "warning")
                return current, tuple(warnings)
            if guard.verdict == "rejected" or attempt == 1:
                raise app_error("FACT_GUARD_FAILED", technical=f"ai-guard:{guard.verdict}")
            current = apply_corrections(current, guard.corrections)
            validate_resume_against_profile(current, profile)
        raise app_error("FACT_GUARD_FAILED", technical="ai-guard:unexpected-loop")

    def _run_fact_guard(
        self,
        jd: str,
        raw_experience: str,
        profile: CandidateProfile,
        resume: ResumeDocument,
    ) -> FactGuardResult:
        self._ensure_active()
        prompt = self.prompts.render(
            "fact_guard.md",
            jd_text_json=jd,
            raw_experience_json=raw_experience,
            candidate_profile_json=profile.model_dump(mode="json"),
            draft_resume_json=resume.model_dump(mode="json"),
        )
        payload = self.runner.generate(prompt, self.prompts.schema("fact_guard.schema.json"))
        return self._validate_model(FactGuardResult, payload)

    def _compress(
        self,
        jd: str,
        raw_experience: str,
        profile: CandidateProfile,
        resume: ResumeDocument,
    ) -> ResumeDocument:
        self._ensure_active()
        prompt = self.prompts.render(
            "resume_compressor.md",
            jd_text_json=jd,
            raw_experience_json=raw_experience,
            candidate_profile_json=profile.model_dump(mode="json"),
            resume_json=resume.model_dump(mode="json"),
            compression_target_json={
                "target_pages": self.settings.generation.target_pages,
                "current_weighted_units": estimate_resume_units(resume),
                "body_font_pt": 11,
                "font_may_shrink": False,
            },
        )
        payload = self.runner.generate(prompt, self.prompts.schema("compressed_resume.schema.json"))
        plan = self._validate_model(CompressedResumePlan, payload)
        compressed = apply_compression_plan(resume, plan)
        validate_resume_against_profile(compressed, profile)
        compressed, _ = self._audit_and_correct(jd, raw_experience, profile, compressed)
        return compressed

    def _render_and_fit(
        self,
        jd: str,
        raw_experience: str,
        profile: CandidateProfile,
        resume: ResumeDocument,
        output_path: Path,
        status: StatusCallback,
    ) -> int | None:
        current = resume
        used_compressor = False
        estimated_budget = estimated_budget_for_pages(self.settings.generation.target_pages)
        for attempt in range(30):
            self._ensure_active()
            candidate_path = output_path.with_name(f"resume-{attempt}.docx")
            self.docx_renderer.render(profile, current, candidate_path)
            pages = self.pdf_renderer.page_count(candidate_path)
            estimated_overflow = estimate_resume_units(current) > estimated_budget
            if (
                (pages is not None and pages <= self.settings.generation.target_pages)
                or (pages is None and not estimated_overflow)
            ):
                candidate_path.replace(output_path)
                return pages
            candidate_path.unlink(missing_ok=True)
            reduction = apply_next_structural_reduction(current)
            if reduction is not None:
                messages = {
                    ReductionKind.LOW_RELEVANCE_BULLET: "内容超出目标页数，正在移除低相关描述",
                    ReductionKind.LOW_PRIORITY_PROJECT: "内容超出目标页数，正在移除低优先项目",
                    ReductionKind.PROJECT_BULLET: "内容超出目标页数，正在减少项目中的低价值描述",
                }
                status(JobState.FITTING, min(77, 69 + attempt), messages[reduction])
                validate_resume_against_profile(current, profile)
                continue
            if not used_compressor:
                status(JobState.FITTING, 75, "正在以新的无状态请求压缩保留内容")
                current = self._compress(jd, raw_experience, profile, current)
                used_compressor = True
                continue
            detail = (
                f"page-count={pages}"
                if pages is not None
                else f"estimated-units={estimate_resume_units(current)},budget={estimated_budget}"
            )
            raise app_error("CONTENT_OVERFLOW", technical=detail)
        raise app_error("CONTENT_OVERFLOW", technical="fitting-attempt-limit")

    @staticmethod
    def _validate_guard_coverage(resume: ResumeDocument, guard: FactGuardResult) -> None:
        required_facts: set[str] = set(resume.summary.fact_ids)
        required_evidence: set[str] = set(resume.summary.evidence_ids)
        for group in resume.skill_groups:
            for skill in group.skills:
                required_evidence.update(skill.evidence_ids)
        for collection in (resume.experiences, resume.projects):
            for item in collection:
                for bullet in item.bullets:
                    required_facts.update(bullet.fact_ids)
                    required_evidence.update(bullet.evidence_ids)
        for item in resume.education:
            for detail in item.details:
                required_facts.update(detail.fact_ids)
                required_evidence.update(detail.evidence_ids)
        if not required_facts.issubset(set(guard.approved_fact_ids)):
            raise app_error("FACT_GUARD_FAILED", technical="guard did not approve every fact id")
        if not required_evidence.issubset(set(guard.approved_evidence_ids)):
            raise app_error("FACT_GUARD_FAILED", technical="guard did not approve every evidence id")

    @staticmethod
    def _validate_model(model_type, payload):
        try:
            return model_type.model_validate(payload)
        except ValidationError as exc:
            raise app_error("SCHEMA_VALIDATION_FAILED", technical=type(exc).__name__) from None
