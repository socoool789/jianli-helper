from __future__ import annotations

import copy

import pytest

from app.errors import AppError
from app.models import CandidateProfile, Correction, ResumeDocument
from services.fact_guard import (
    apply_corrections,
    enforce_conservative_responsibility,
    validate_candidate_profile,
    validate_resume_against_profile,
)
from tests.conftest import candidate_payload, resume_payload


def assert_fact_error(action) -> None:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code == "FACT_GUARD_FAILED"


def test_valid_profile_and_resume(candidate_profile, resume_document, raw_experience) -> None:
    validate_candidate_profile(candidate_profile, raw_experience)
    validate_resume_against_profile(resume_document, candidate_profile)


def test_normalizer_evidence_must_exist_in_raw_text(raw_experience) -> None:
    payload = candidate_payload()
    payload["evidence"][0]["source_excerpt"] = "原文中不存在的姓名"
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_duplicate_evidence_id_is_rejected(raw_experience) -> None:
    payload = candidate_payload()
    duplicate = copy.deepcopy(payload["evidence"][0])
    payload["evidence"].append(duplicate)
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_jd_only_skill_cannot_be_added(candidate_profile) -> None:
    payload = resume_payload()
    payload["skill_groups"][0]["skills"].append(
        {"source_skill_id": "skill_kubernetes", "name": "Kubernetes", "evidence_ids": ["ev_skills"], "priority": 100}
    )
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_company_is_immutable(candidate_profile) -> None:
    payload = resume_payload()
    payload["experiences"][0]["company"] = "另一家公司"
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_participated_cannot_become_led(candidate_profile) -> None:
    payload = resume_payload()
    payload["experiences"][0]["bullets"][0]["responsibility_level"] = "led"
    payload["experiences"][0]["bullets"][0]["text"] = "主导订单接口开发。"
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_unverified_metric_is_rejected(candidate_profile) -> None:
    payload = resume_payload()
    payload["experiences"][0]["bullets"][0]["text"] = "参与订单接口开发，将平均响应时间优化到 80ms。"
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_supported_free_rewrite_remains_valid(raw_experience) -> None:
    profile_payload = candidate_payload()
    profile_payload["experiences"][0]["facts"][0]["text"] = "参与订单接口建设并改善响应耗时"
    profile = CandidateProfile.model_validate(profile_payload)
    validate_candidate_profile(profile, raw_experience)

    payload = resume_payload()
    payload["experiences"][0]["bullets"][0]["text"] = (
        "参与订单接口能力建设，基于 Python、FastAPI 与 PostgreSQL 将响应耗时改善至 120ms。"
    )
    payload["education"][0]["details"][0]["text"] = "修读数据结构与数据库相关课程。"
    resume = ResumeDocument.model_validate(payload)
    validate_resume_against_profile(resume, profile)


@pytest.mark.parametrize(
    ("wording", "safe_level"),
    [
        ("协助", "unspecified"),
        ("参与", "assisted"),
        ("承担", "participated"),
        ("负责", "contributed"),
        ("独立完成", "contributed"),
        ("牵头", "owned"),
        ("带领团队完成", "owned"),
    ],
)
def test_responsibility_wording_cannot_exceed_source_level(wording, safe_level) -> None:
    profile_payload = candidate_payload()
    profile_payload["experiences"][0]["facts"][0]["responsibility_level"] = safe_level
    profile = CandidateProfile.model_validate(profile_payload)

    payload = resume_payload()
    bullet = payload["experiences"][0]["bullets"][0]
    bullet["text"] = f"{wording}订单接口开发，使用 Python、FastAPI 与 PostgreSQL，将响应时间优化到 120ms。"
    bullet["responsibility_level"] = safe_level
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, profile))


def test_resume_skill_cannot_borrow_another_evidence_record(candidate_profile) -> None:
    payload = resume_payload()
    # ev_project_fact does contain Python, but the normalized source_skill does
    # not claim that record as one of its own evidence IDs.
    payload["skill_groups"][0]["skills"][0]["evidence_ids"] = ["ev_project_fact"]
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_bullet_cannot_borrow_globally_known_technology(candidate_profile) -> None:
    payload = resume_payload()
    payload["experiences"][0]["bullets"][0]["text"] += " 使用 Git 管理代码。"
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_summary_cannot_borrow_global_metric(candidate_profile) -> None:
    payload = resume_payload()
    payload["summary"].update(
        {
            "text": "具备 Python 与 PostgreSQL 项目经验，响应时间达到 120ms。",
            "fact_ids": ["fact_project"],
            "evidence_ids": ["ev_project_fact"],
        }
    )
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_git_skill_name_does_not_match_github_actions_product() -> None:
    profile_payload = candidate_payload()
    profile_payload["evidence"].append(
        {
            "evidence_id": "ev_ci",
            "source_excerpt": "协助配置 GitHub Actions CI",
            "source_section": "internship",
            "fact_type": "technology",
            "source_order": 99,
        }
    )
    profile_payload["skills"].append(
        {
            "skill_id": "skill_actions",
            "name": "GitHub Actions",
            "category": "devops",
            "usage_level": "used_in_work",
            "evidence_ids": ["ev_ci"],
        }
    )
    profile_payload["experiences"][0]["facts"].append(
        {
            "fact_id": "fact_ci",
            "text": "协助配置 GitHub Actions CI",
            "responsibility_level": "assisted",
            "technology_skill_ids": ["skill_actions"],
            "quantitative_values": [],
            "evidence_ids": ["ev_ci"],
        }
    )
    profile = CandidateProfile.model_validate(profile_payload)

    payload = resume_payload()
    payload["summary"] = {
        "text": "具备 GitHub Actions CI 实践经验。",
        "fact_ids": ["fact_ci"],
        "evidence_ids": ["ev_ci"],
        "priority": 90,
    }
    resume = ResumeDocument.model_validate(payload)

    validate_resume_against_profile(resume, profile)


def test_percentile_identifier_is_checked_as_a_complete_token() -> None:
    profile_payload = candidate_payload()
    profile_payload["evidence"][7]["source_excerpt"] = (
        "参与订单接口开发，使用 Python、FastAPI 和 PostgreSQL，将接口 P95 响应时间从 260ms 优化到 180ms"
    )
    fact = profile_payload["experiences"][0]["facts"][0]
    fact["text"] = "参与订单接口开发并优化 P95 响应时间"
    fact["quantitative_values"] = ["260ms", "180ms"]
    profile = CandidateProfile.model_validate(profile_payload)

    payload = resume_payload()
    bullet = payload["experiences"][0]["bullets"][0]
    bullet["text"] = (
        "参与订单接口开发，使用 Python、FastAPI 与 PostgreSQL，将接口 P95 响应时间从 260ms 优化到 180ms。"
    )
    resume = ResumeDocument.model_validate(payload)
    validate_resume_against_profile(resume, profile)

    bullet["text"] = bullet["text"].replace("P95", "P99")
    inflated = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(inflated, profile))


def test_education_detail_cannot_borrow_global_technology(candidate_profile) -> None:
    payload = resume_payload()
    payload["education"][0]["details"][0]["text"] = "学习数据结构与数据库，并使用 FastAPI。"
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_bullet_cannot_reference_fact_from_another_entity(candidate_profile) -> None:
    payload = resume_payload()
    bullet = payload["experiences"][0]["bullets"][0]
    bullet.update(
        {
            "text": "使用 Python 和 PostgreSQL 完成活动发布与报名功能。",
            "responsibility_level": "owned",
            "fact_ids": ["fact_project"],
            "evidence_ids": ["ev_project_fact"],
        }
    )
    resume = ResumeDocument.model_validate(payload)
    assert_fact_error(lambda: validate_resume_against_profile(resume, candidate_profile))


def test_fact_value_evidence_must_support_its_value(raw_experience) -> None:
    payload = candidate_payload()
    payload["experiences"][0]["company"]["evidence_ids"] = ["ev_name"]
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_profile_skill_evidence_must_contain_the_skill(raw_experience) -> None:
    payload = candidate_payload()
    payload["skills"][3]["evidence_ids"] = ["ev_exp_fact"]
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_profile_fact_cannot_hide_unrelated_claim_behind_shared_skill(raw_experience) -> None:
    payload = candidate_payload()
    payload["experiences"][0]["facts"][0]["text"] = "参与财务预算制定并使用 Python"
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_profile_fact_technology_must_match_its_evidence(raw_experience) -> None:
    payload = candidate_payload()
    payload["education"][0]["details"][0]["technology_skill_ids"] = ["skill_fastapi"]
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_profile_fact_metric_must_match_its_evidence(raw_experience) -> None:
    payload = candidate_payload()
    payload["experiences"][0]["facts"][0]["quantitative_values"] = ["80ms"]
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_profile_fact_responsibility_must_match_its_evidence(raw_experience) -> None:
    payload = candidate_payload()
    payload["experiences"][0]["facts"][0]["responsibility_level"] = "led"
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, raw_experience))


def test_action_verb_supports_contributed_without_explicit_ownership() -> None:
    raw = "王五开发并交付订单校验功能。"
    payload = candidate_payload()
    payload["basic_info"] = {
        "name": {"value": "王五", "evidence_ids": ["ev_name"]},
        "phone": {"value": None, "evidence_ids": []},
        "email": {"value": None, "evidence_ids": []},
        "location": {"value": None, "evidence_ids": []},
        "links": [],
    }
    payload["education"] = []
    payload["projects"] = []
    payload["skills"] = []
    payload["experiences"] = [
        {
            "experience_id": "exp_action",
            "employment_type": "work",
            "company": {"value": None, "evidence_ids": []},
            "role": {"value": None, "evidence_ids": []},
            "start_date": {"value": None, "evidence_ids": []},
            "end_date": {"value": None, "evidence_ids": []},
            "location": {"value": None, "evidence_ids": []},
            "responsibility_level": "contributed",
            "responsibility_evidence_ids": ["ev_action"],
            "facts": [
                {
                    "fact_id": "fact_action",
                    "text": "开发并交付订单校验功能",
                    "responsibility_level": "contributed",
                    "technology_skill_ids": [],
                    "quantitative_values": [],
                    "evidence_ids": ["ev_action"],
                }
            ],
        }
    ]
    payload["other_facts"] = []
    payload["evidence"] = [
        {"evidence_id": "ev_name", "source_excerpt": "王五", "source_section": "basic_info", "fact_type": "identity", "source_order": 0},
        {"evidence_id": "ev_action", "source_excerpt": "开发并交付订单校验功能", "source_section": "work_experience", "fact_type": "responsibility", "source_order": 1},
    ]
    profile = CandidateProfile.model_validate(payload)
    validate_candidate_profile(profile, raw)


def test_negated_ownership_does_not_support_owned_level(raw_experience) -> None:
    payload = candidate_payload()
    payload["experiences"][0]["facts"][0]["responsibility_level"] = "owned"
    payload["experiences"][0]["facts"][0]["text"] = "不负责订单接口开发"
    payload["evidence"][7]["source_excerpt"] = "参与订单接口开发，不负责架构设计"
    modified_raw = raw_experience.replace(
        "参与订单接口开发，使用 Python、FastAPI 和 PostgreSQL，将接口平均响应时间优化到 120ms",
        "参与订单接口开发，不负责架构设计",
    )
    profile = CandidateProfile.model_validate(payload)
    assert_fact_error(lambda: validate_candidate_profile(profile, modified_raw))


def test_normalizer_responsibility_metadata_is_only_downgraded() -> None:
    raw = "参与订单接口开发并将响应时间优化到 180ms。"
    payload = candidate_payload()
    payload["basic_info"] = {
        "name": {"value": None, "evidence_ids": []},
        "phone": {"value": None, "evidence_ids": []},
        "email": {"value": None, "evidence_ids": []},
        "location": {"value": None, "evidence_ids": []},
        "links": [],
    }
    payload["education"] = []
    payload["projects"] = []
    payload["skills"] = []
    payload["experiences"] = [
        {
            "experience_id": "exp_split",
            "employment_type": "work",
            "company": {"value": None, "evidence_ids": []},
            "role": {"value": None, "evidence_ids": []},
            "start_date": {"value": None, "evidence_ids": []},
            "end_date": {"value": None, "evidence_ids": []},
            "location": {"value": None, "evidence_ids": []},
            "responsibility_level": "contributed",
            "responsibility_evidence_ids": ["ev_split"],
            "facts": [
                {
                    "fact_id": "fact_split",
                    "text": "将响应时间优化到 180ms",
                    "responsibility_level": "contributed",
                    "technology_skill_ids": [],
                    "quantitative_values": ["180ms"],
                    "evidence_ids": ["ev_split"],
                }
            ],
        }
    ]
    payload["other_facts"] = []
    payload["evidence"] = [
        {"evidence_id": "ev_split", "source_excerpt": raw.rstrip("。"), "source_section": "work_experience", "fact_type": "result", "source_order": 0}
    ]
    profile = enforce_conservative_responsibility(CandidateProfile.model_validate(payload))
    assert profile.experiences[0].responsibility_level == "participated"
    assert profile.experiences[0].facts[0].responsibility_level == "participated"
    validate_candidate_profile(profile, raw)


def test_multiple_list_removals_are_applied_from_high_index_to_low(candidate_profile) -> None:
    payload = resume_payload()
    base = payload["experiences"][0]["bullets"][0]
    payload["experiences"][0]["bullets"] = [
        {**base, "bullet_id": f"RB-{index:04d}", "text": base["text"]}
        for index in range(1, 4)
    ]
    resume = ResumeDocument.model_validate(payload)
    corrections = [
        Correction(
            correction_id="C-1",
            json_pointer="/experiences/0/bullets/0",
            action="remove",
            replacement_text=None,
            fact_ids=[],
            evidence_ids=[],
            reason="test",
        ),
        Correction(
            correction_id="C-2",
            json_pointer="/experiences/0/bullets/2",
            action="remove",
            replacement_text=None,
            fact_ids=[],
            evidence_ids=[],
            reason="test",
        ),
    ]
    corrected = apply_corrections(resume, corrections)
    assert [item.bullet_id for item in corrected.experiences[0].bullets] == ["RB-0002"]
    validate_resume_against_profile(corrected, candidate_profile)
