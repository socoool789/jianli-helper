from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.models import CandidateProfile, GenerationRequest, ResumeDocument
from renderers.docx_renderer import DocxRenderer
from services.fact_guard import validate_candidate_profile
from tests.conftest import RAW_EXPERIENCE, candidate_payload, resume_payload
from tests.test_generation_service import (
    FakeCodexRunner,
    SuccessfulPdfRenderer,
    make_service,
)


@pytest.mark.parametrize(
    ("jd", "marker"),
    [
        ("某公司招聘 Java 后端工程师，要求 Spring Boot、MySQL。", "Java"),
        ("某公司招聘 Python 后端工程师，要求 FastAPI、PostgreSQL。", "Python"),
        ("某公司招聘 AI 应用开发，负责 RAG 与智能体应用。", "AI"),
    ],
    ids=["TST-01-java-jd", "TST-02-python-jd", "TST-03-ai-jd"],
)
def test_tst_01_to_03_three_jd_directions_are_passed_as_current_context(
    tmp_path: Path,
    jd: str,
    marker: str,
) -> None:
    runner = FakeCodexRunner()
    service = make_service(tmp_path, runner, SuccessfulPdfRenderer())
    profile = CandidateProfile.model_validate(candidate_payload())

    service._generate_resume(jd, RAW_EXPERIENCE, profile)

    prompt = runner.prompts[-1]
    assert json.dumps(jd, ensure_ascii=False, separators=(",", ":")) in prompt
    assert marker in prompt


@pytest.mark.parametrize(
    "jd",
    [
        ("岗位介绍：" + "负责后端服务；要求可靠交付、接口设计与数据库优化。" * 180),
        "职位!! Python后端\n技能=> FastAPI   PostgreSQL\n职责[接口/测试]\t中英文 MIXED -- 3年以上优先",
    ],
    ids=["TST-04-large-copied-jd", "TST-05-messy-jd"],
)
def test_tst_04_and_05_large_or_messy_jd_is_serialized_without_format_requirement(
    tmp_path: Path,
    jd: str,
) -> None:
    runner = FakeCodexRunner()
    service = make_service(tmp_path, runner, SuccessfulPdfRenderer())
    service._generate_resume(
        jd,
        RAW_EXPERIENCE,
        CandidateProfile.model_validate(candidate_payload()),
    )
    assert json.dumps(jd, ensure_ascii=False, separators=(",", ":")) in runner.prompts[-1]


@pytest.mark.parametrize(
    "raw",
    [
        "下面是我的自然语言经历。\n" + RAW_EXPERIENCE + "以上信息均为真实经历。",
        "# 个人经历\n\n- " + RAW_EXPERIENCE.replace("\n", "\n- "),
    ],
    ids=["TST-06-natural-language", "TST-07-markdown"],
)
def test_tst_06_and_07_natural_language_or_markdown_keeps_exact_evidence(
    tmp_path: Path,
    raw: str,
) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    profile = service._normalize(raw)
    validate_candidate_profile(profile, raw)


def test_tst_08_missing_optional_contact_fields_are_valid() -> None:
    raw = RAW_EXPERIENCE.replace(
        "李明，电话 13800000001，邮箱 liming@example.com，所在地杭州。",
        "李明，所在地杭州。",
    )
    payload = candidate_payload()
    payload["basic_info"]["phone"] = {"value": None, "evidence_ids": []}
    payload["basic_info"]["email"] = {"value": None, "evidence_ids": []}
    payload["evidence"] = [
        item for item in payload["evidence"] if item["evidence_id"] not in {"ev_phone", "ev_email"}
    ]
    profile = CandidateProfile.model_validate(payload)
    validate_candidate_profile(profile, raw)


def test_tst_11_small_content_renders_editable_docx(tmp_path: Path) -> None:
    payload = resume_payload()
    payload["projects"] = []
    payload["summary"] = {"text": "", "fact_ids": [], "evidence_ids": [], "priority": 0}
    resume = ResumeDocument.model_validate(payload)
    output = tmp_path / "small.docx"
    DocxRenderer(Path(__file__).resolve().parents[1] / "templates" / "base_resume.docx").render(
        CandidateProfile.model_validate(candidate_payload()),
        resume,
        output,
    )
    assert output.is_file() and output.stat().st_size > 0


class RoleAwareRunner(FakeCodexRunner):
    def generate(self, prompt, schema, *, timeout_seconds=None):
        payload = super().generate(prompt, schema, timeout_seconds=timeout_seconds)
        if schema["title"] == "ResumeDocument":
            if "UNIQUE_JAVA_ROLE" in prompt:
                payload["target_role"] = "Java 后端开发"
                payload["target_company"] = "甲公司"
            elif "UNIQUE_AI_ROLE" in prompt:
                payload["target_role"] = "AI 应用开发"
                payload["target_company"] = "乙公司"
        return payload


def test_tst_13_same_day_different_roles_create_distinct_files(tmp_path: Path) -> None:
    service = make_service(tmp_path, RoleAwareRunner(), SuccessfulPdfRenderer())
    first = service.generate(
        GenerationRequest(
            jd="UNIQUE_JAVA_ROLE",
            experience_text=RAW_EXPERIENCE,
            output_dir=str(tmp_path / "out"),
        )
    )
    second = service.generate(
        GenerationRequest(
            jd="UNIQUE_AI_ROLE",
            experience_text=RAW_EXPERIENCE,
            output_dir=str(tmp_path / "out"),
        )
    )
    assert first.docx_path != second.docx_path
    assert "Java 后端开发" in first.docx_path.name
    assert "AI 应用开发" in second.docx_path.name


def test_tst_18_new_service_instance_reads_saved_experience(tmp_path: Path) -> None:
    first = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    first.cache.save(RAW_EXPERIENCE)
    restarted = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    assert restarted.cache.load() == RAW_EXPERIENCE.strip()


def test_tst_20_production_code_has_no_resume_session_command() -> None:
    root = Path(__file__).resolve().parents[1]
    production = [root / "app", root / "services", root / "renderers", root / "main.py"]
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for item in production
        for path in ([item] if item.is_file() else item.rglob("*.py"))
    ).casefold()
    assert "codex resume" not in text
    assert "resume previous session" not in text
    assert "session_id" not in text
