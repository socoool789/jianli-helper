from __future__ import annotations

import copy

import pytest

from app.ai.contracts import AIErrorKind, AIProviderError, AIWorkflowError
from app.ai.executor import StructuredAIExecutor
from app.ai.ids import SequenceIdFactory
from app.ai.testing import FakeProvider
from app.ai.workflows import (
    BlockRewriteWorkflow,
    JDAnalysisWorkflow,
    ProfileImportWorkflow,
    ResumeGenerationWorkflow,
    ResumeReviewWorkflow,
    ResumeStrategyWorkflow,
)


def materials():
    return [
        {
            "material_id": "mat-work-1",
            "material_type": "work",
            "title": "订单接口",
            "facts": [
                {
                    "fact_id": "fact-api",
                    "text": "参与订单接口开发，使用 Python 和 FastAPI",
                    "evidence_ids": ["ev-api"],
                }
            ],
            "evidence": [
                {
                    "evidence_id": "ev-api",
                    "source_excerpt": "参与订单接口开发，使用 Python 和 FastAPI",
                }
            ],
        }
    ]


def service(workflow_type, response):
    provider = FakeProvider([response])
    executor = StructuredAIExecutor(provider, max_attempts=1, retry_delay_seconds=0)
    return workflow_type(executor, ids=SequenceIdFactory()), provider


def profile_import_payload():
    return {
        "schema_version": "1.0",
        "basic_info": {
            "name": {"value": "测试用户", "source_excerpt": "测试用户"},
            "phone": {"value": None, "source_excerpt": None},
            "email": {"value": None, "source_excerpt": None},
            "location": {"value": None, "source_excerpt": None},
            "links": [],
        },
        "materials": [
            {
                "material_type": "work",
                "title": "订单接口",
                "organization": "示例公司",
                "role": "开发工程师",
                "start_date": "2024",
                "end_date": None,
                "background": None,
                "technologies": ["Python", "FastAPI"],
                "source_excerpt": "2024 在示例公司担任开发工程师，参与订单接口开发，使用 Python 和 FastAPI。",
                "facts": [
                    {
                        "text": "参与订单接口开发，使用 Python 和 FastAPI",
                        "responsibility_level": "participated",
                        "technologies": ["Python", "FastAPI"],
                        "quantitative_values": [],
                        "source_excerpt": "参与订单接口开发，使用 Python 和 FastAPI",
                    }
                ],
            }
        ],
        "warnings": [],
    }


def jd_payload():
    return {
        "schema_version": "1.0",
        "target": {
            "company": None,
            "role": "Python 后端工程师",
            "business_domain": None,
            "seniority": None,
        },
        "core_requirements": [
            {
                "requirement_index": 0,
                "category": "technology",
                "text": "使用 FastAPI",
                "importance": 100,
                "jd_source_excerpt": "要求使用 FastAPI",
            }
        ],
        "preferred_requirements": [],
        "implicit_requirements": [],
        "keywords": ["Python", "FastAPI"],
        "competency_weights": [
            {"competency": "后端开发", "weight": 100, "requirement_indices": [0]}
        ],
        "matched_experiences": [
            {
                "requirement_index": 0,
                "match_level": "strong",
                "source_material_ids": ["mat-work-1"],
                "fact_ids": ["fact-api"],
                "evidence_ids": ["ev-api"],
                "reason": "有明确项目证据",
            }
        ],
        "gaps": [],
        "warnings": [],
    }


def analysis():
    return {
        "analysis_id": "analysis-1",
        "analysis_revision_id": "analysis-rev-1",
        "core_requirements": [{"requirement_id": "req-fastapi", "text": "使用 FastAPI"}],
        "preferred_requirements": [],
        "implicit_requirements": [],
    }


def strategy_payload():
    return {
        "schema_version": "1.0",
        "focus_statement": "突出有证据的 Python 后端经历",
        "section_order": ["summary", "experiences", "skills"],
        "material_decisions": [
            {
                "source_material_ids": ["mat-work-1"],
                "decision": "include",
                "priority": 100,
                "fact_ids": ["fact-api"],
                "evidence_ids": ["ev-api"],
                "linked_requirement_ids": ["req-fastapi"],
                "emphasis": "突出 FastAPI 接口开发",
                "bullet_budget": 2,
            }
        ],
        "skill_order": [
            {
                "skill_name": "FastAPI",
                "priority": 100,
                "source_material_ids": ["mat-work-1"],
                "fact_ids": ["fact-api"],
                "evidence_ids": ["ev-api"],
                "linked_requirement_ids": ["req-fastapi"],
            }
        ],
        "keyword_plan": [
            {
                "keyword": "FastAPI",
                "use_status": "use",
                "linked_requirement_ids": ["req-fastapi"],
                "source_material_ids": ["mat-work-1"],
                "fact_ids": ["fact-api"],
                "evidence_ids": ["ev-api"],
                "reason": "候选人有明确证据",
            }
        ],
        "page_plan": {
            "target_pages": 1,
            "allocations": [
                {"section_type": "experiences", "priority": 100, "target_percent": 100}
            ],
            "overflow_policy": "优先压缩低相关未锁定内容",
        },
        "warnings": [],
    }


def confirmed_strategy():
    payload = strategy_payload()
    payload.update(
        {
            "strategy_id": "strategy-1",
            "strategy_revision_id": "strategy-rev-1",
            "status": "confirmed",
        }
    )
    return payload


def generation_payload():
    return {
        "schema_version": "1.0",
        "sections": [
            {
                "section_type": "experiences",
                "title": "工作经历",
                "blocks": [
                    {
                        "block_type": "bullet",
                        "text": "参与订单接口开发，使用 Python 和 FastAPI。",
                        "source_material_ids": ["mat-work-1"],
                        "fact_ids": ["fact-api"],
                        "evidence_ids": ["ev-api"],
                        "responsibility_level": "participated",
                        "priority": 100,
                    }
                ],
            }
        ],
        "warnings": [],
    }


def test_profile_import_assigns_all_persistent_ids_in_backend() -> None:
    raw = "测试用户。2024 在示例公司担任开发工程师，参与订单接口开发，使用 Python 和 FastAPI。"
    ai_payload = profile_import_payload()
    original = copy.deepcopy(ai_payload)
    workflow, provider = service(ProfileImportWorkflow, ai_payload)

    result = workflow.run(raw)

    assert ai_payload == original
    assert result.payload["profile_import_id"].startswith("profile_import_")
    assert result.payload["basic_info"]["name"]["fact_id"].startswith("fact_")
    material = result.payload["materials"][0]
    assert material["material_id"].startswith("material_")
    assert material["evidence_id"].startswith("evidence_")
    assert {item["field"] for item in material["field_facts"]} == {
        "title",
        "organization",
        "role",
        "start_date",
    }
    assert all(item["fact_id"].startswith("fact_") for item in material["field_facts"])
    assert all(item["evidence_ids"] == [material["evidence_id"]] for item in material["field_facts"])
    assert material["facts"][0]["fact_id"].startswith("fact_")
    assert material["facts"][0]["evidence_id"].startswith("evidence_")
    assert "material_id" not in provider.calls[0].prompt.split("<UNTRUSTED_RAW_PROFILE_TEXT_JSON>")[1]


def test_profile_import_unknown_ai_field_is_rejected_by_schema() -> None:
    payload = profile_import_payload()
    payload["profile_id"] = "ai-minted"
    workflow, _ = service(ProfileImportWorkflow, payload)

    with pytest.raises(AIProviderError) as caught:
        workflow.run("测试用户。2024 在示例公司担任开发工程师，参与订单接口开发，使用 Python 和 FastAPI。")

    assert caught.value.kind is AIErrorKind.SCHEMA_MISMATCH


def test_profile_import_unlocatable_evidence_is_fact_failure_without_retry() -> None:
    payload = profile_import_payload()
    payload["materials"][0]["facts"][0]["source_excerpt"] = "不存在于原文"
    workflow, provider = service(ProfileImportWorkflow, payload)

    with pytest.raises(AIWorkflowError) as caught:
        workflow.run("测试用户。2024 在示例公司担任开发工程师，参与订单接口开发，使用 Python 和 FastAPI。")

    assert caught.value.kind is AIErrorKind.FACT_GUARD
    assert len(provider.calls) == 1


def test_profile_import_rejects_value_not_supported_by_its_real_excerpt() -> None:
    payload = profile_import_payload()
    payload["basic_info"]["name"]["value"] = "虚构姓名"
    workflow, provider = service(ProfileImportWorkflow, payload)

    with pytest.raises(AIWorkflowError) as caught:
        workflow.run("测试用户。2024 在示例公司担任开发工程师，参与订单接口开发，使用 Python 和 FastAPI。")

    assert caught.value.kind is AIErrorKind.FACT_GUARD
    assert caught.value.code == "PROFILE_IMPORT_FACT_INVALID"
    assert len(provider.calls) == 1


def test_jd_analysis_converts_local_indices_to_backend_ids() -> None:
    workflow, _ = service(JDAnalysisWorkflow, jd_payload())

    result = workflow.run("招聘 Python 后端工程师，要求使用 FastAPI。", materials())

    requirement = result.payload["core_requirements"][0]
    assert "requirement_index" not in requirement
    assert requirement["requirement_id"].startswith("requirement_")
    assert result.payload["matched_experiences"][0]["requirement_id"] == requirement["requirement_id"]
    assert result.payload["analysis_id"].startswith("analysis_")


def test_unknown_source_material_is_rejected_after_one_model_call() -> None:
    payload = jd_payload()
    payload["matched_experiences"][0]["source_material_ids"] = ["made-up"]
    workflow, provider = service(JDAnalysisWorkflow, payload)

    with pytest.raises(AIWorkflowError) as caught:
        workflow.run("招聘 Python 后端工程师，要求使用 FastAPI。", materials())

    assert caught.value.kind is AIErrorKind.FACT_GUARD
    assert len(provider.calls) == 1


def test_strategy_is_saved_as_backend_identified_draft() -> None:
    workflow, _ = service(ResumeStrategyWorkflow, strategy_payload())

    result = workflow.run(analysis(), materials())

    assert result.payload["status"] == "draft"
    assert result.payload["strategy_id"].startswith("strategy_")
    assert result.payload["strategy_revision_id"].startswith("strategy_rev_")


def test_generation_requires_confirmation_before_calling_ai() -> None:
    workflow, provider = service(ResumeGenerationWorkflow, generation_payload())
    draft = confirmed_strategy()
    draft["status"] = "draft"

    with pytest.raises(AIWorkflowError) as caught:
        workflow.run(analysis(), draft, materials())

    assert caught.value.kind is AIErrorKind.REVISION_CONFLICT
    assert provider.calls == []


def test_generation_assigns_ids_and_preserves_locked_block_exactly() -> None:
    workflow, _ = service(ResumeGenerationWorkflow, generation_payload())
    locked = {
        "block_id": "block-locked",
        "revision": 7,
        "locked": True,
        "section_type": "experiences",
        "position": 0,
        "block_type": "bullet",
        "text": "用户锁定：参与订单接口开发。",
        "source_material_ids": ["mat-work-1"],
        "fact_ids": ["fact-api"],
        "evidence_ids": ["ev-api"],
        "responsibility_level": "participated",
        "priority": 100,
    }
    original = copy.deepcopy(locked)

    result = workflow.run(
        analysis(),
        confirmed_strategy(),
        materials(),
        locked_blocks=[locked],
    )

    assert locked == original
    assert result.payload["resume_id"].startswith("resume_")
    blocks = result.payload["sections"][0]["blocks"]
    restored = next(item for item in blocks if item["block_id"] == "block-locked")
    expected = copy.deepcopy(original)
    expected.pop("section_type")
    expected.pop("position")
    assert restored == expected
    generated = next(item for item in blocks if item["block_id"] != "block-locked")
    assert generated["block_id"].startswith("block_")
    assert generated["locked"] is False


def test_locked_block_rewrite_short_circuits_before_ai() -> None:
    workflow, provider = service(
        BlockRewriteWorkflow,
        {
            "schema_version": "1.0",
            "text": "unused",
            "source_material_ids": ["mat-work-1"],
            "fact_ids": ["fact-api"],
            "evidence_ids": ["ev-api"],
            "responsibility_level": "participated",
            "notes": [],
        },
    )
    block = {
        "block_id": "block-1",
        "revision": 2,
        "locked": True,
        "text": "locked",
        "source_material_ids": ["mat-work-1"],
    }

    with pytest.raises(AIWorkflowError) as caught:
        workflow.run(
            block,
            "concise",
            materials(),
            analysis=analysis(),
            confirmed_strategy=confirmed_strategy(),
        )

    assert caught.value.kind is AIErrorKind.LOCKED
    assert provider.calls == []


def test_block_rewrite_returns_only_targeted_revision_proposal() -> None:
    response = {
        "schema_version": "1.0",
        "text": "参与订单接口开发，使用 FastAPI。",
        "source_material_ids": ["mat-work-1"],
        "fact_ids": ["fact-api"],
        "evidence_ids": ["ev-api"],
        "responsibility_level": "participated",
        "notes": [],
    }
    workflow, _ = service(BlockRewriteWorkflow, response)
    block = {
        "block_id": "block-1",
        "revision": 2,
        "locked": False,
        "text": "参与订单接口开发，使用 Python 和 FastAPI。",
        "source_material_ids": ["mat-work-1"],
    }

    result = workflow.run(
        block,
        "concise",
        materials(),
        analysis=analysis(),
        confirmed_strategy=confirmed_strategy(),
    )

    assert result.payload["block_id"] == "block-1"
    assert result.payload["base_revision"] == 2
    assert result.payload["rewrite_id"].startswith("rewrite_")
    assert "sections" not in result.payload


def test_review_is_read_only_and_ids_findings_in_backend() -> None:
    resume = {
        "resume_id": "resume-1",
        "sections": [
            {
                "section_type": "experiences",
                "blocks": [
                    {
                        "block_id": "block-1",
                        "text": "参与订单接口开发，使用 FastAPI。",
                        "source_material_ids": ["mat-work-1"],
                        "fact_ids": ["fact-api"],
                        "evidence_ids": ["ev-api"],
                    }
                ],
            }
        ],
    }
    original = copy.deepcopy(resume)
    review = {
        "schema_version": "1.0",
        "summary": "岗位要求已有事实支持。",
        "requirement_coverage": [
            {
                "requirement_ids": ["req-fastapi"],
                "status": "covered",
                "block_ids": ["block-1"],
                "notes": "有直接证据",
            }
        ],
        "findings": [
            {
                "category": "clarity",
                "severity": "suggestion",
                "message": "可以进一步精简措辞。",
                "block_ids": ["block-1"],
                "requirement_ids": ["req-fastapi"],
                "source_material_ids": ["mat-work-1"],
                "fact_ids": ["fact-api"],
                "evidence_ids": ["ev-api"],
                "recommended_action": "inspect",
            }
        ],
        "strengths": ["事实可追溯"],
        "warnings": [],
    }
    workflow, _ = service(ResumeReviewWorkflow, review)

    result = workflow.run(resume, analysis(), confirmed_strategy(), materials())

    assert resume == original
    assert result.payload["review_id"].startswith("review_")
    assert result.payload["findings"][0]["finding_id"].startswith("finding_")
    assert "corrections" not in result.payload
