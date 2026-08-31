from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.ai.executor import StructuredAIExecutor
from app.ai.ids import UUIDIdFactory
from app.ai.providers.codex_cli import CodexCLIProvider
from app.ai.workflows import (
    BlockRewriteWorkflow,
    JDAnalysisWorkflow,
    ProfileImportWorkflow,
    ResumeGenerationWorkflow,
    ResumeReviewWorkflow,
    ResumeStrategyWorkflow,
)
from app.api.presenters import (
    analysis_view,
    block_view,
    job_view,
    material_view,
    profile_view,
    resume_view,
    strategy_view,
    task_view,
    version_view,
)
from app.config import AppSettings
from app.db.errors import RecordNotFoundError, RevisionConflictError
from app.db.store import WorkbenchStore
from app.domain.models import MaterialRecord, MaterialType, StrategyState
from app.errors import app_error
from app.render.export_service import ResumeExportService
from app.resume.fact_validator import validate_ai_block_content
from app.workbench.task_manager import PersistentTaskManager, TaskOutcome


@dataclass(slots=True)
class AIWorkflows:
    profile_import: ProfileImportWorkflow
    jd_analysis: JDAnalysisWorkflow
    strategy: ResumeStrategyWorkflow
    generation: ResumeGenerationWorkflow
    rewrite: BlockRewriteWorkflow
    review: ResumeReviewWorkflow


def build_ai_workflows(settings: AppSettings) -> tuple[AIWorkflows, StructuredAIExecutor]:
    provider = CodexCLIProvider(
        model=settings.generation.codex_model,
        timeout_seconds=settings.generation.codex_timeout_seconds,
    )
    executor = StructuredAIExecutor(
        provider,
        timeout_seconds=settings.generation.codex_timeout_seconds,
        max_attempts=2,
        max_concurrency=1,
    )
    return (
        AIWorkflows(
            profile_import=ProfileImportWorkflow(executor),
            jd_analysis=JDAnalysisWorkflow(executor),
            strategy=ResumeStrategyWorkflow(executor),
            generation=ResumeGenerationWorkflow(executor),
            rewrite=BlockRewriteWorkflow(executor),
            review=ResumeReviewWorkflow(executor),
        ),
        executor,
    )


class WorkbenchService:
    def __init__(
        self,
        store: WorkbenchStore,
        settings: AppSettings,
        *,
        workflows: AIWorkflows | None = None,
        task_manager: PersistentTaskManager | None = None,
        export_service: ResumeExportService | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self._owned_executor: StructuredAIExecutor | None = None
        if workflows is None:
            workflows, self._owned_executor = build_ai_workflows(settings)
        self.workflows = workflows
        self.tasks = task_manager or PersistentTaskManager(
            store,
            max_pending=settings.generation.max_pending_jobs,
        )
        self.exports = export_service or ResumeExportService(store, settings)
        self.ids = UUIDIdFactory()

    def shutdown(self) -> None:
        self.tasks.shutdown()
        if self._owned_executor is not None:
            self._owned_executor.close()

    # Profile and material library

    def profile(self) -> dict[str, Any]:
        profiles = self.store.list_profiles()
        profile = profiles[0] if profiles else self.store.create_profile({})
        return profile_view(profile, self.store.list_materials(profile.profile_id))

    def save_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        current = self._profile_record()
        expected = int(payload.get("expected_revision", payload.get("revision", current.revision)))
        basic = payload.get("basic_info", {})
        raw_text = payload.get("raw_text", payload.get("raw_source_text", current.raw_source_text))
        updated = self.store.update_profile(
            current.profile_id,
            expected_revision=expected,
            basic_info=basic,
            raw_source_text=raw_text,
        )
        return profile_view(updated, self.store.list_materials(updated.profile_id))

    def import_profile(self, text: str) -> dict[str, Any]:
        profile = self._profile_record()
        source = text.strip()
        if not source:
            raise app_error("EXPERIENCE_EMPTY")

        def operation(task_id: str, progress):
            progress(15, "正在识别个人信息与经历素材")
            result = self.workflows.profile_import.run(source, request_id=task_id)
            progress(70, "正在校验并保存素材")
            current = self.store.get_profile(profile.profile_id)
            if current.revision != profile.revision:
                raise RevisionConflictError(
                    "profile", profile.profile_id, profile.revision, current.revision
                )
            basic = self._imported_basic_info(result.payload.get("basic_info", {}))
            imported_ids: list[str] = []
            import_materials: list[dict[str, Any]] = []
            for index, material in enumerate(result.payload.get("materials", [])):
                material_id = str(material["material_id"])
                material_type = self._material_type(material.get("material_type", "other"))
                facts = material.get("facts", [])
                content = "\n".join(
                    str(item.get("text", "")).strip()
                    for item in facts
                    if str(item.get("text", "")).strip()
                ) or str(material.get("source_excerpt", "")).strip()
                stored_payload = {
                    **material,
                    "content": content,
                    "source_text": material.get("source_excerpt", source),
                    "employment_type": material.get("material_type")
                    if material.get("material_type") == "internship"
                    else None,
                    "metrics": [
                        value
                        for fact in facts
                        for value in fact.get("quantitative_values", [])
                    ],
                }
                stored_payload.pop("material_id", None)
                import_materials.append(
                    {
                        "material_id": material_id,
                        "material_type": material_type,
                        "title": str(
                            material.get("title")
                            or material.get("organization")
                            or f"导入素材 {index + 1}"
                        ),
                        "payload": stored_payload,
                        "order_index": index,
                        "enabled": True,
                    }
                )
                imported_ids.append(material_id)
            self.store.apply_profile_import(
                profile.profile_id,
                expected_revision=current.revision,
                basic_info=basic,
                raw_source_text=source,
                materials=import_materials,
            )
            refreshed = self.profile()
            return TaskOutcome(
                {
                    **refreshed,
                    "imported_material_ids": imported_ids,
                    "import_warnings": result.payload.get("warnings", []),
                },
                result_resource_id=profile.profile_id,
            )

        return task_view(
            self.tasks.submit(
                "profile_import",
                "profile",
                operation,
                resource_id=profile.profile_id,
                base_revision=profile.revision,
            )
        )

    def create_material(self, payload: dict[str, Any]) -> dict[str, Any]:
        profile = self._profile_record()
        material_id = self.ids.new("material")
        title = str(payload.get("title") or "未命名素材").strip()
        stored = self._user_material_payload(payload, material_id=material_id)
        record = self.store.create_material(
            profile.profile_id,
            self._material_type(payload.get("type", payload.get("material_type", "other"))),
            title,
            stored,
            enabled=bool(payload.get("selected", payload.get("enabled", True))),
            order_index=int(payload.get("order", payload.get("sort_order", 0))),
            material_id=material_id,
        )
        return material_view(record)

    def update_material(self, material_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.store.get_material(material_id)
        expected = int(payload.get("expected_revision", payload.get("revision", -1)))
        stored = self._user_material_payload(payload, material_id=material_id, current=current)
        record = self.store.update_material(
            material_id,
            expected_revision=expected,
            title=str(payload.get("title", current.title)),
            payload=stored,
            enabled=bool(payload.get("selected", current.enabled)),
            order_index=int(payload.get("order", current.order_index)),
        )
        return material_view(record)

    def delete_material(self, material_id: str, expected_revision: int) -> None:
        # User-facing deletion is recoverable archival. Historic resume/version
        # provenance and locked cross-JD content keep their source record.
        self.store.archive_material(
            material_id,
            expected_revision=expected_revision,
            archived=True,
        )

    # Target jobs, analysis and strategy

    def list_jobs(self) -> list[dict[str, Any]]:
        profile = self._profile_record()
        return [self._job_view_with_latest(item) for item in self.store.list_target_jobs(profile.profile_id)]

    def create_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        profile = self._profile_record()
        role = str(payload.get("role") or payload.get("title") or "目标岗位").strip()
        record = self.store.create_target_job(
            profile.profile_id,
            str(payload.get("jd_text", "")),
            company=str(payload.get("company") or "").strip() or None,
            role=role,
        )
        return self._job_view_with_latest(record)

    def update_job(self, job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.store.get_target_job(job_id)
        record = self.store.update_target_job(
            job_id,
            expected_revision=int(payload["expected_revision"]),
            company=str(payload.get("company", current.company or "")).strip() or None,
            role=str(payload.get("role") or payload.get("title") or current.role or "目标岗位").strip(),
            jd_text=str(payload.get("jd_text", current.jd_text)),
        )
        return self._job_view_with_latest(record)

    def analyze_job(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_target_job(job_id)
        profile = self.store.get_profile(job.profile_id)
        materials = self._selected_ai_materials(profile.profile_id)
        if not materials:
            raise app_error("PROFILE_REQUIRED")

        def operation(task_id: str, progress):
            progress(15, "正在分析岗位要求")
            result = self.workflows.jd_analysis.run(job.jd_text, materials, request_id=task_id)
            progress(80, "正在保存结构化岗位分析")
            current_job = self.store.get_target_job(job_id)
            if current_job.revision != job.revision:
                raise RevisionConflictError("target_job", job_id, job.revision, current_job.revision)
            analysis = self.store.create_job_analysis(
                job_id,
                profile.revision,
                result.payload,
                analysis_id=result.entity_id,
            )
            return TaskOutcome(analysis_view(analysis), result_resource_id=analysis.analysis_id)

        return task_view(
            self.tasks.submit(
                "jd_analysis",
                "target_job",
                operation,
                resource_id=job_id,
                base_revision=job.revision,
            )
        )

    def get_analysis(self, job_id: str) -> dict[str, Any]:
        analysis = self.store.latest_current_job_analysis(job_id)
        if analysis is None:
            raise app_error("RESOURCE_NOT_FOUND", technical="job-analysis-missing")
        return analysis_view(analysis)

    def generate_strategy(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_target_job(job_id)
        analysis = self.store.latest_current_job_analysis(job_id)
        if analysis is None:
            raise app_error("ANALYSIS_REQUIRED")
        materials = self._selected_ai_materials(job.profile_id)

        def operation(task_id: str, progress):
            progress(15, "正在制定简历策略")
            result = self.workflows.strategy.run(analysis.payload, materials, request_id=task_id)
            progress(80, "正在保存可调整策略")
            strategy = self.store.create_resume_strategy(
                job_id,
                analysis.analysis_id,
                result.payload,
                strategy_id=result.entity_id,
            )
            return TaskOutcome(strategy_view(strategy), result_resource_id=strategy.strategy_id)

        return task_view(
            self.tasks.submit(
                "resume_strategy",
                "target_job",
                operation,
                resource_id=job_id,
                base_revision=job.revision,
            )
        )

    def get_strategy(self, strategy_id: str) -> dict[str, Any]:
        return strategy_view(self.store.get_resume_strategy(strategy_id))

    def update_strategy(self, strategy_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.store.get_resume_strategy(strategy_id)
        editable = dict(current.payload)
        updates = self._strategy_payload_from_client(payload)
        if "page_plan" in updates:
            editable["page_plan"] = {
                **dict(editable.get("page_plan", {})),
                **dict(updates.pop("page_plan")),
            }
        if "material_decisions" in updates:
            existing_decisions = {
                tuple(item.get("source_material_ids", [])): item
                for item in editable.get("material_decisions", [])
                if isinstance(item, dict)
            }
            updates["material_decisions"] = [
                {
                    **existing_decisions.get(tuple(item.get("source_material_ids", [])), {}),
                    **item,
                    "fact_ids": item.get("fact_ids")
                    or existing_decisions.get(tuple(item.get("source_material_ids", [])), {}).get(
                        "fact_ids", []
                    ),
                    "evidence_ids": item.get("evidence_ids")
                    or existing_decisions.get(tuple(item.get("source_material_ids", [])), {}).get(
                        "evidence_ids", []
                    ),
                    "linked_requirement_ids": item.get("linked_requirement_ids")
                    or existing_decisions.get(tuple(item.get("source_material_ids", [])), {}).get(
                        "linked_requirement_ids", []
                    ),
                }
                for item in updates["material_decisions"]
            ]
        editable.update(updates)
        record = self.store.update_resume_strategy(
            strategy_id,
            editable,
            expected_revision=int(payload["expected_revision"]),
        )
        return strategy_view(record)

    def confirm_strategy(self, strategy_id: str, expected_revision: int) -> dict[str, Any]:
        record = self.store.set_resume_strategy_state(
            strategy_id,
            StrategyState.CONFIRMED,
            expected_revision=expected_revision,
        )
        return strategy_view(record)

    # Resume generation and editing

    def generate_resume(self, job_id: str, strategy_id: str) -> dict[str, Any]:
        job = self.store.get_target_job(job_id)
        profile = self.store.get_profile(job.profile_id)
        strategy = self.store.get_resume_strategy(strategy_id)
        if strategy.target_job_id != job_id or strategy.state != StrategyState.CONFIRMED:
            raise app_error("STRATEGY_NOT_CONFIRMED")
        analysis = self.store.get_job_analysis(strategy.analysis_id)
        locked = self._latest_locked_blocks(profile.profile_id, job_id)
        locked_sources = {
            source_id for block in locked for source_id in block.get("source_material_ids", [])
        }
        materials = self._selected_ai_materials(
            profile.profile_id, include_material_ids=locked_sources
        )
        strategy_payload = {**strategy.payload, "status": "confirmed"}

        def operation(task_id: str, progress):
            progress(10, "正在按已确认策略生成简历")
            result = self.workflows.generation.run(
                analysis.payload,
                strategy_payload,
                materials,
                locked_blocks=locked,
                layout_constraints={
                    "target_pages": strategy.payload.get("page_plan", {}).get("target_pages", 1),
                    "preserve_locked": True,
                },
                request_id=task_id,
            )
            progress(65, "正在执行事实门禁")
            self._validate_generated_resume(result.payload, materials)
            progress(78, "正在保存可编辑内容块")
            resume, version = self._persist_generated_resume(
                profile.profile_id,
                job,
                strategy,
                result.entity_id,
                result.payload,
            )
            progress(90, "正在保存首个版本")
            view = self.get_resume(resume.resume_id)
            view["current_version_id"] = version.version_id
            view["warnings"] = result.payload.get("warnings", [])
            return TaskOutcome(view, result_resource_id=resume.resume_id)

        return task_view(
            self.tasks.submit(
                "resume_generation",
                "target_job",
                operation,
                resource_id=job_id,
                base_revision=strategy.revision,
                metadata={"strategy_id": strategy_id},
            )
        )

    def get_resume(self, resume_id: str) -> dict[str, Any]:
        resume = self.store.get_resume(resume_id)
        versions = self.store.list_resume_versions(resume_id)
        current_version_id = self._matching_version_id(resume_id, versions)
        return resume_view(
            resume,
            self.store.get_target_job(resume.target_job_id),
            self.store.list_resume_sections(resume_id),
            self.store.list_resume_blocks(resume_id),
            current_version_id=current_version_id,
        )

    def update_section(self, resume_id: str, section_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        section = self.store.get_resume_section(section_id)
        if section.resume_id != resume_id:
            raise app_error("RESOURCE_NOT_FOUND")
        expected = int(payload["expected_revision"])
        desired_lock = payload.get("locked")
        requested_block_ids = payload.get("block_ids")
        if requested_block_ids is not None and not isinstance(requested_block_ids, list):
            raise ValueError("block_ids must be a list")
        section_changes = any(
            key in payload for key in ("title", "visible", "order", "position", "locked")
        )
        if section_changes or requested_block_ids is not None:
            section = self.store.update_resume_section_aggregate(
                section_id,
                expected_revision=expected,
                title=payload.get("title"),
                visible=payload.get("visible"),
                order_index=payload.get("order", payload.get("position")),
                locked=bool(desired_lock) if desired_lock is not None else None,
                block_ids=requested_block_ids,
            )
        blocks = self.store.list_resume_blocks(resume_id, section_id=section_id)
        from app.api.presenters import section_view

        return section_view(section, blocks)

    def update_block(self, resume_id: str, block_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.store.get_resume_block(block_id)
        if current.resume_id != resume_id:
            raise app_error("RESOURCE_NOT_FOUND")
        content = dict(current.content)
        for client_key, stored_key in (
            ("title", "title"),
            ("subtitle", "subtitle"),
            ("meta", "meta"),
            ("text", "text"),
            ("visible", "visible"),
        ):
            if client_key in payload:
                content[stored_key] = payload[client_key]
        record = self.store.update_resume_block(
            block_id,
            expected_revision=int(payload["expected_revision"]),
            content=content,
            order_index=payload.get("order"),
        )
        return block_view(record)

    def set_block_lock(
        self,
        resume_id: str,
        block_id: str,
        locked: bool,
        expected_revision: int,
    ) -> dict[str, Any]:
        current = self.store.get_resume_block(block_id)
        if current.resume_id != resume_id:
            raise app_error("RESOURCE_NOT_FOUND")
        return block_view(
            self.store.set_resume_block_lock(
                block_id, locked, expected_revision=expected_revision
            )
        )

    def rewrite_block(self, resume_id: str, block_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        resume = self.store.get_resume(resume_id)
        block = self.store.get_resume_block(block_id)
        if block.resume_id != resume_id:
            raise app_error("RESOURCE_NOT_FOUND")
        base_revision = int(payload.get("base_revision", payload.get("expected_revision", -1)))
        if block.revision != base_revision:
            raise RevisionConflictError("resume_block", block_id, base_revision, block.revision)
        section = self.store.get_resume_section(block.section_id)
        if block.locked or section.locked:
            raise app_error("LOCKED_CONTENT")
        strategy = self.store.get_resume_strategy(resume.strategy_id or "")
        analysis = self.store.get_job_analysis(strategy.analysis_id)
        profile = self.store.get_profile(resume.profile_id)
        if strategy.state != StrategyState.CONFIRMED or analysis.stale:
            raise app_error("AI_RESULT_STALE", technical="rewrite-inputs-stale")
        materials = self._selected_ai_materials(resume.profile_id)
        block_snapshot = {
            "block_id": block.block_id,
            "block_type": block.block_type,
            "text": str(block.content.get("text", block.content.get("content", ""))),
            "source_material_ids": block.source_material_ids,
            "fact_ids": block.source_fact_ids,
            "evidence_ids": block.source_evidence_ids,
            "responsibility_level": block.content.get("responsibility_level", "unspecified"),
            "revision": block.revision,
            "locked": block.locked,
        }
        mode = str(payload.get("mode", payload.get("instruction", "alternate")))
        if mode == "alternative":
            mode = "alternate"
        custom = str(payload.get("instruction", "")) if mode == "custom" else ""

        def operation(task_id: str, progress):
            progress(20, "正在局部改写当前内容块")
            result = self.workflows.rewrite.run(
                block_snapshot,
                mode,
                materials,
                analysis=analysis.payload,
                confirmed_strategy={**strategy.payload, "status": "confirmed"},
                custom_instruction=custom,
                request_id=task_id,
            )
            try:
                current_block = self.store.get_resume_block(block_id)
                current_section = self.store.get_resume_section(current_block.section_id)
                current_profile = self.store.get_profile(resume.profile_id)
                current_strategy = self.store.get_resume_strategy(strategy.strategy_id)
                current_analysis = self.store.get_job_analysis(analysis.analysis_id)
            except RecordNotFoundError:
                raise app_error(
                    "AI_RESULT_STALE", technical="rewrite-input-deleted"
                ) from None
            if (
                current_block.revision != base_revision
                or current_block.locked
                or current_section.locked
                or current_profile.revision != profile.revision
                or current_strategy.revision != strategy.revision
                or current_strategy.state != StrategyState.CONFIRMED
                or current_analysis.stale
            ):
                raise app_error("AI_RESULT_STALE", technical="block-changed-during-rewrite")
            progress(75, "正在校验提案事实来源")
            proposed = str(result.payload["text"])
            validate_ai_block_content(
                proposed,
                result.payload["source_material_ids"],
                [self._fact_guard_material(item) for item in materials],
            )
            proposal = {
                "task_id": task_id,
                "rewrite_id": result.entity_id,
                "block_id": block_id,
                "original_text": block_snapshot["text"],
                "proposed_text": proposed,
                "source_material_ids": result.payload["source_material_ids"],
                "fact_ids": result.payload["fact_ids"],
                "evidence_ids": result.payload["evidence_ids"],
                "base_revision": base_revision,
                "rationale": "；".join(result.payload.get("notes", [])),
            }
            return TaskOutcome(proposal, result_resource_id=result.entity_id)

        return task_view(
            self.tasks.submit(
                "block_rewrite",
                "resume_block",
                operation,
                resource_id=block_id,
                base_revision=base_revision,
            )
        )

    # Versions, tasks and exports

    def list_versions(self, resume_id: str) -> list[dict[str, Any]]:
        return [version_view(item) for item in self.store.list_resume_versions(resume_id)]

    def save_version(self, resume_id: str, name: str, note: str = "") -> dict[str, Any]:
        label = name.strip() or f"版本 {len(self.store.list_resume_versions(resume_id)) + 1}"
        return version_view(
            self.store.create_resume_version(resume_id, label, note=note.strip())
        )

    def restore_version(self, version_id: str) -> dict[str, Any]:
        version = self.store.get_resume_version(version_id)
        current = self.store.get_resume(version.resume_id)
        self.store.restore_resume_version(
            version.resume_id,
            version_id,
            expected_revision=current.revision,
        )
        return self.get_resume(version.resume_id)

    def task(self, task_id: str) -> dict[str, Any]:
        try:
            return task_view(self.tasks.get(task_id))
        except RecordNotFoundError:
            raise app_error("TASK_NOT_FOUND", technical=f"task-id={task_id}") from None

    def export_resume(self, resume_id: str, formats: list[str]) -> dict[str, Any]:
        self.store.get_resume(resume_id)
        normalized_formats = {str(item).casefold() for item in formats}
        if not normalized_formats or not normalized_formats.issubset({"docx", "pdf"}):
            raise ValueError("formats must contain docx and/or pdf")

        def operation(task_id: str, progress):
            del task_id
            progress(20, "正在生成 DOCX")
            result = self.exports.export(resume_id, normalized_formats)
            progress(90, "正在登记导出文件")
            return TaskOutcome(result, result_resource_id=resume_id)

        return task_view(
            self.tasks.submit(
                "resume_export",
                "resume",
                operation,
                resource_id=resume_id,
                base_revision=self.store.get_resume(resume_id).revision,
            )
        )

    # Internal mapping and grounding helpers

    def _profile_record(self):
        profiles = self.store.list_profiles()
        return profiles[0] if profiles else self.store.create_profile({})

    def _job_view_with_latest(self, job) -> dict[str, Any]:
        analyses = [
            item for item in self.store.list_job_analyses(job.target_job_id) if not item.stale
        ]
        strategies = [
            item
            for item in self.store.list_resume_strategies(job.target_job_id)
            if item.state != StrategyState.STALE
        ]
        resumes = self.store.list_resumes(target_job_id=job.target_job_id)
        return job_view(
            job,
            analysis_id=analyses[0].analysis_id if analyses else None,
            strategy_id=strategies[0].strategy_id if strategies else None,
            resume_id=resumes[0].resume_id if resumes else None,
        )

    @staticmethod
    def _material_type(value: Any) -> MaterialType:
        normalized = str(value or "other").casefold()
        if normalized in {"experience", "internship"}:
            normalized = "work"
        if normalized == "basic":
            normalized = "other"
        return MaterialType(normalized)

    @staticmethod
    def _imported_basic_info(raw: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key in ("name", "phone", "email", "location"):
            value = raw.get(key)
            result[key] = value.get("value") if isinstance(value, dict) else value
        result["links"] = [
            {"label": item.get("label", "链接"), "value": item.get("value", "")}
            for item in raw.get("links", [])
            if isinstance(item, dict) and item.get("value")
        ]
        return result

    def _user_material_payload(
        self,
        payload: dict[str, Any],
        *,
        material_id: str,
        current: MaterialRecord | None = None,
    ) -> dict[str, Any]:
        previous = dict(current.payload) if current else {}
        content = str(payload.get("content", previous.get("content", ""))).strip()
        technologies = list(payload.get("technologies", previous.get("technologies", [])))
        metrics = list(payload.get("metrics", previous.get("metrics", [])))
        responsibility = str(
            payload.get("responsibility_level", previous.get("responsibility_level", "unspecified"))
        )
        requested_facts = payload.get("facts")
        old_facts = previous.get("facts", []) if isinstance(previous.get("facts"), list) else []
        if requested_facts is None and old_facts:
            # PATCH semantics: omitted facts mean unchanged. This preserves
            # stable fact/evidence IDs when only title, selection or ordering
            # is edited.
            facts = [dict(item) for item in old_facts if isinstance(item, dict)]
            fact_texts: list[str] = []
        else:
            facts = []
            fact_texts = (
                [str(item).strip() for item in requested_facts if str(item).strip()]
                if isinstance(requested_facts, list)
                else [content] if content else []
            )
        for index, text in enumerate(fact_texts):
            old = old_facts[index] if index < len(old_facts) and isinstance(old_facts[index], dict) else {}
            facts.append(
                {
                    "fact_id": old.get("fact_id") or self.ids.new("fact"),
                    "evidence_id": old.get("evidence_id") or self.ids.new("evidence"),
                    "text": text,
                    "responsibility_level": responsibility,
                    "technologies": technologies,
                    "quantitative_values": metrics,
                    "source_excerpt": content or text,
                }
            )
        return {
            **previous,
            "subtitle": payload.get("subtitle", previous.get("subtitle", "")),
            "organization": payload.get("organization", previous.get("organization", "")),
            "role": payload.get("role", previous.get("role", "")),
            "start_date": payload.get("start_date", previous.get("start_date", "")),
            "end_date": payload.get("end_date", previous.get("end_date", "")),
            "location": payload.get("location", previous.get("location", "")),
            "content": content,
            "source_text": content,
            "technologies": technologies,
            "metrics": metrics,
            "responsibility_level": responsibility,
            "emphasize": payload.get("emphasize", previous.get("emphasize", [])),
            "locked": bool(payload.get("locked", previous.get("locked", False))),
            "facts": facts,
            "material_id": material_id,
        }

    def _selected_ai_materials(
        self,
        profile_id: str,
        *,
        include_material_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        forced = include_material_ids or set()
        return [
            self._material_for_ai(item)
            for item in self.store.list_materials(profile_id, include_archived=True)
            if (item.archived_at is None and item.enabled) or item.material_id in forced
        ]

    @staticmethod
    def _material_for_ai(record: MaterialRecord) -> dict[str, Any]:
        payload = dict(record.payload)
        facts = payload.get("facts", [])
        if not isinstance(facts, list):
            facts = []
        return {
            **payload,
            "material_id": record.material_id,
            "material_type": record.material_type.value,
            "title": record.title,
            "source_excerpt": payload.get("source_excerpt", payload.get("source_text", payload.get("content", ""))),
            "facts": facts,
        }

    @staticmethod
    def _fact_guard_material(item: dict[str, Any]) -> dict[str, Any]:
        return {
            **item,
            "id": item.get("material_id"),
            "content": item.get("content", item.get("source_excerpt", "")),
            "source_text": item.get("source_excerpt", item.get("source_text", "")),
            "metrics": [
                value
                for fact in item.get("facts", [])
                for value in fact.get("quantitative_values", [])
            ],
        }

    @staticmethod
    def _strategy_payload_from_client(payload: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if "focus" in payload:
            result["focus_statement"] = payload["focus"]
        if "summary" in payload:
            result["focus_statement"] = payload["summary"] or result.get("focus_statement", "")
        if "section_order" in payload:
            result["section_order"] = payload["section_order"]
        if "target_pages" in payload:
            result.setdefault("page_plan", {})["target_pages"] = payload["target_pages"]
        if "skill_priorities" in payload:
            result["user_skill_priorities"] = list(payload["skill_priorities"])
        if "work_focus" in payload:
            result["user_work_focus"] = list(payload["work_focus"])
        if "content_to_deemphasize" in payload:
            result["user_content_to_deemphasize"] = list(
                payload["content_to_deemphasize"]
            )
        if "project_priorities" in payload:
            result["material_decisions"] = [
                {
                    "source_material_ids": [item["material_id"]],
                    "decision": "include" if item.get("included", True) else "exclude",
                    "priority": item.get("priority", 50),
                    "fact_ids": [],
                    "evidence_ids": [],
                    "linked_requirement_ids": [],
                    "emphasis": item.get("emphasis") or item.get("label") or "按用户设置",
                    "bullet_budget": 3 if item.get("included", True) else 0,
                }
                for item in payload["project_priorities"]
            ]
        return result

    def _latest_locked_blocks(
        self,
        profile_id: str,
        target_job_id: str,
    ) -> list[dict[str, Any]]:
        resumes = self.store.list_resumes(
            profile_id=profile_id,
            target_job_id=target_job_id,
        )
        if not resumes:
            return []
        resume = resumes[0]
        sections = {item.section_id: item for item in self.store.list_resume_sections(resume.resume_id)}
        locked: list[dict[str, Any]] = []
        for block in self.store.list_resume_blocks(resume.resume_id):
            section = sections[block.section_id]
            if not (block.locked or section.locked):
                continue
            locked.append(
                {
                    "block_id": block.block_id,
                    "block_type": block.block_type,
                    "text": str(block.content.get("text", block.content.get("content", ""))),
                    "source_material_ids": block.source_material_ids,
                    "fact_ids": block.source_fact_ids,
                    "evidence_ids": block.source_evidence_ids,
                    "responsibility_level": block.content.get("responsibility_level", "unspecified"),
                    "priority": int(block.content.get("priority", 100)),
                    "revision": block.revision,
                    "locked": True,
                    "section_type": section.section_type,
                    "position": block.order_index,
                }
            )
        return locked

    def _matching_version_id(self, resume_id: str, versions) -> str | None:
        current = self._semantic_snapshot(self.store.get_resume_snapshot(resume_id))
        for version in versions:
            if self._semantic_snapshot(version.snapshot) == current:
                return version.version_id
        return None

    @staticmethod
    def _semantic_snapshot(snapshot: dict[str, Any]) -> str:
        sections = [item for item in snapshot.get("sections", []) if isinstance(item, dict)]
        section_key = {
            str(item.get("section_id")): (
                int(item.get("order_index", 0)),
                str(item.get("section_type", "")),
                str(item.get("title", "")),
                bool(item.get("visible", True)),
                bool(item.get("locked", False)),
            )
            for item in sections
        }
        semantic_blocks = [
            {
                "section": section_key.get(
                    str(item.get("section_id")), (0, "", "", True, False)
                ),
                "order": int(item.get("order_index", 0)),
                "type": str(item.get("block_type", "")),
                "content": item.get("content", {}),
                "locked": bool(item.get("locked", False)),
                "materials": item.get("source_material_ids", []),
                "facts": item.get("source_fact_ids", []),
                "evidence": item.get("source_evidence_ids", []),
            }
            for item in snapshot.get("blocks", [])
            if isinstance(item, dict)
        ]
        semantic_blocks.sort(
            key=lambda item: json.dumps(
                item, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
        )
        semantic = {
            "resume": snapshot.get("resume", {}),
            "sections": sorted(section_key.values()),
            "blocks": semantic_blocks,
        }
        return json.dumps(semantic, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def _validate_generated_resume(
        self,
        payload: dict[str, Any],
        materials: list[dict[str, Any]],
    ) -> None:
        guard_materials = [self._fact_guard_material(item) for item in materials]
        for section in payload.get("sections", []):
            for block in section.get("blocks", []):
                validate_ai_block_content(
                    str(block.get("text", "")),
                    block.get("source_material_ids", []),
                    guard_materials,
                )

    def _persist_generated_resume(self, profile_id, job, strategy, resume_id, payload):
        page_plan = strategy.payload.get("page_plan", {})
        target_pages = int(page_plan.get("target_pages", 1))
        title = " - ".join(item for item in (job.role, job.company) if item) or "定制简历"
        aggregate_sections: list[dict[str, Any]] = []
        for section_index, section_data in enumerate(payload.get("sections", [])):
            aggregate_blocks: list[dict[str, Any]] = []
            for block_index, block_data in enumerate(section_data.get("blocks", [])):
                content = {
                    "text": block_data["text"],
                    "visible": True,
                    "responsibility_level": block_data.get("responsibility_level", "unspecified"),
                    "priority": block_data.get("priority", 50),
                }
                block_id = block_data.get("block_id")
                if block_data.get("locked"):
                    # A regenerated resume is a separate aggregate. Keep the
                    # exact locked payload/provenance while assigning a fresh
                    # database identity so the prior version remains intact.
                    content["preserved_from_block_id"] = block_id
                    block_id = self.ids.new("block")
                aggregate_blocks.append(
                    {
                        "block_id": block_id,
                        "block_type": block_data["block_type"],
                        "content": content,
                        "order_index": block_index,
                        "locked": bool(block_data.get("locked", False)),
                        "source_material_ids": block_data.get("source_material_ids", []),
                        "source_fact_ids": block_data.get("fact_ids", []),
                        "source_evidence_ids": block_data.get("evidence_ids", []),
                    }
                )
            aggregate_sections.append(
                {
                    "section_id": section_data.get("section_id"),
                    "section_type": section_data["section_type"],
                    "title": section_data["title"],
                    "order_index": section_index,
                    "visible": True,
                    "locked": False,
                    "blocks": aggregate_blocks,
                }
            )
        return self.store.create_resume_aggregate(
            profile_id,
            job.target_job_id,
            title,
            aggregate_sections,
            strategy_id=strategy.strategy_id,
            target_pages=target_pages,
            section_order=payload.get("section_order", []),
            resume_id=resume_id,
            initial_version_label="AI 初稿 v1",
        )


__all__ = ["AIWorkflows", "WorkbenchService", "build_ai_workflows"]
