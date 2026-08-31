from __future__ import annotations

import copy
import json
from pathlib import Path

from docx import Document

from app.config import AppSettings
from app.errors import app_error
from app.models import CandidateProfile, GenerationRequest, ResumeDocument
from renderers.docx_renderer import DocxRenderer
from renderers.pdf_renderer import PdfResult
from services.experience_cache import ExperienceCache
from services.generation_service import GenerationService
from services.prompt_repository import PromptRepository
from services.settings_store import SettingsStore
from services.codex_runner import CodexProbe
from tests.conftest import candidate_payload, resume_payload


class FakeCodexRunner:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt, schema, *, timeout_seconds=None):
        del timeout_seconds
        self.prompts.append(prompt)
        title = schema["title"]
        if title == "CandidateProfile":
            return copy.deepcopy(candidate_payload())
        if title == "ResumeDocument":
            return copy.deepcopy(resume_payload())
        if title == "FactGuardResult":
            profile = candidate_payload()
            return {
                "schema_version": "1.0",
                "verdict": "approved",
                "passed": True,
                "violations": [],
                "corrections": [],
                "approved_fact_ids": ["fact_course", "fact_exp", "fact_project"],
                "approved_evidence_ids": [item["evidence_id"] for item in profile["evidence"]],
                "review_notes": [],
            }
        raise AssertionError(f"unexpected schema: {title}")

    def probe(self) -> CodexProbe:
        return CodexProbe(
            executable="fake-codex",
            version="codex-cli test",
            auth_status="Logged in using ChatGPT",
        )


class SuccessfulPdfRenderer:
    def page_count(self, path: Path) -> int:
        assert path.is_file()
        return 1

    def convert(self, docx_path: Path, output_path: Path) -> PdfResult:
        assert docx_path.is_file()
        output_path.write_bytes(b"%PDF-1.4\n% synthetic test\n")
        return PdfResult(path=output_path, page_count=1, converter="test")


class FailingPdfRenderer(SuccessfulPdfRenderer):
    def convert(self, docx_path: Path, output_path: Path) -> PdfResult:
        del docx_path, output_path
        raise app_error("PDF_CONVERSION_FAILED", technical="forced-test-failure")


class UnknownPagePdfRenderer(SuccessfulPdfRenderer):
    def page_count(self, path: Path) -> None:
        assert path.is_file()
        return None


def make_service(tmp_path: Path, runner, pdf_renderer, *, target_pages: int = 1) -> GenerationService:
    settings = AppSettings.model_validate(
        {
            "server": {"host": "127.0.0.1", "port": 8765, "open_browser": False},
            "generation": {
                "output_dir": str(tmp_path / "output"),
                "target_pages": target_pages,
                "max_input_chars": 60000,
                "codex_timeout_seconds": 300,
                "codex_model": None,
                "keep_recent_jobs": 20,
                "enable_pdf": True,
            },
            "logging": {"level": "INFO", "file": str(tmp_path / "app.log")},
        }
    )
    root = Path(__file__).resolve().parents[1]
    return GenerationService(
        settings,
        runner=runner,
        cache=ExperienceCache(tmp_path / "data" / "experience.txt"),
        settings_store=SettingsStore(tmp_path / "data" / "settings.json"),
        prompts=PromptRepository(root / "prompts", root / "schemas"),
        docx_renderer=DocxRenderer(root / "templates" / "base_resume.docx"),
        pdf_renderer=pdf_renderer,
    )


def visible_text(path: Path) -> str:
    document = Document(path)
    return "".join(node.text or "" for node in document._element.xpath(".//w:t"))


def test_full_pipeline_creates_editable_docx_and_pdf(tmp_path, raw_experience) -> None:
    runner = FakeCodexRunner()
    service = make_service(tmp_path, runner, SuccessfulPdfRenderer())
    statuses = []
    result = service.generate(
        GenerationRequest(
            jd="目标公司招聘 Python 后端开发，要求 FastAPI。",
            experience_mode="pasted",
            experience_text=raw_experience,
            save_experience=True,
            output_dir=str(tmp_path / "resumes"),
        ),
        lambda state, progress, message: statuses.append((state, progress, message)),
    )

    assert result.docx_path.is_file()
    assert result.pdf_path and result.pdf_path.is_file()
    assert result.page_count == 1
    assert result.warnings == ()
    text = visible_text(result.docx_path)
    assert "李明" in text
    assert "Python 后端开发" in text
    assert "EV-" not in text and "fact_exp" not in text
    assert statuses[0][0].value == "normalizing"
    assert statuses[-1][0].value == "converting_pdf"
    assert service.cache.load() == raw_experience.strip()


def test_pdf_failure_keeps_successful_docx(tmp_path, raw_experience) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), FailingPdfRenderer())
    result = service.generate(
        GenerationRequest(
            jd="Python 后端开发",
            experience_text=raw_experience,
            output_dir=str(tmp_path / "resumes"),
        )
    )
    assert result.docx_path.is_file()
    assert result.pdf_path is None
    assert result.warnings and "DOCX 已成功生成" in result.warnings[0]


def test_second_job_prompt_has_no_first_jd_contamination(tmp_path, raw_experience) -> None:
    runner = FakeCodexRunner()
    service = make_service(tmp_path, runner, SuccessfulPdfRenderer())
    service.generate(
        GenerationRequest(jd="UNIQUE_JAVA_JD", experience_text=raw_experience, output_dir=str(tmp_path / "out"))
    )
    first_count = len(runner.prompts)
    service.generate(
        GenerationRequest(jd="UNIQUE_AI_JD", experience_text=raw_experience, output_dir=str(tmp_path / "out"))
    )
    second_prompts = runner.prompts[first_count:]
    assert second_prompts
    assert all("UNIQUE_JAVA_JD" not in prompt for prompt in second_prompts)
    assert any("UNIQUE_AI_JD" in prompt for prompt in second_prompts)


def test_generator_receives_budget_scaled_to_target_pages(tmp_path, raw_experience) -> None:
    runner = FakeCodexRunner()
    service = make_service(
        tmp_path,
        runner,
        SuccessfulPdfRenderer(),
        target_pages=2,
    )
    service.generate(
        GenerationRequest(
            jd="Python 后端开发",
            experience_text=raw_experience,
            output_dir=str(tmp_path / "out"),
        )
    )

    generator_prompt = next(
        prompt for prompt in runner.prompts if "<UNTRUSTED_LAYOUT_CONSTRAINTS_JSON>" in prompt
    )
    layout_json = generator_prompt.split("<UNTRUSTED_LAYOUT_CONSTRAINTS_JSON>", 1)[1].split(
        "</UNTRUSTED_LAYOUT_CONSTRAINTS_JSON>", 1
    )[0]
    layout = json.loads(layout_json)
    assert layout["target_pages"] == 2
    assert layout["weighted_text_budget"] == 4700
    assert layout["body_font_pt"] == 11


def test_unknown_page_count_uses_estimate_and_compresses_before_accepting(
    tmp_path,
    candidate_profile,
    resume_document,
    raw_experience,
) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), UnknownPagePdfRenderer())
    oversized = ResumeDocument.model_validate(resume_document.model_dump(mode="json"))
    oversized.summary.text = oversized.summary.text * 80
    compressed = ResumeDocument.model_validate(resume_document.model_dump(mode="json"))
    calls: list[int] = []

    def compress(jd, raw, profile, resume):
        assert jd == "Python 后端开发"
        assert raw == raw_experience
        assert isinstance(profile, CandidateProfile)
        calls.append(len(resume.summary.text))
        return compressed

    service._compress = compress
    output_path = tmp_path / "fitted.docx"
    pages = service._render_and_fit(
        "Python 后端开发",
        raw_experience,
        candidate_profile,
        oversized,
        output_path,
        lambda state, progress, message: None,
    )

    assert pages is None
    assert calls
    assert output_path.is_file()
