from __future__ import annotations

from app.models import ResumeDocument
from services.content_budgeter import (
    ReductionKind,
    apply_next_structural_reduction,
    estimate_resume_units,
    estimated_budget_for_pages,
    fit_to_estimated_budget,
)
from tests.conftest import resume_payload


def _adaptive_resume() -> ResumeDocument:
    payload = resume_payload()
    experience = payload["experiences"][0]
    experience["bullets"] = [
        {
            **experience["bullets"][0],
            "bullet_id": "experience-low",
            "text": "低相关经历描述。" * 80,
            "priority": 10,
        },
        {
            **experience["bullets"][0],
            "bullet_id": "experience-core",
            "text": "核心经历描述。" * 80,
            "priority": 90,
        },
    ]

    retained_project = payload["projects"][0]
    retained_project["priority"] = 90
    retained_project["bullets"] = [
        {
            **retained_project["bullets"][0],
            "bullet_id": "project-secondary",
            "text": "项目次要描述。" * 80,
            "priority": 70,
        },
        {
            **retained_project["bullets"][0],
            "bullet_id": "project-core",
            "text": "项目核心描述。" * 80,
            "priority": 95,
        },
    ]
    low_priority_project = {
        **retained_project,
        "source_project_id": "project-low-priority",
        "name": "低优先项目",
        "priority": 20,
        "bullets": [
            {
                **retained_project["bullets"][0],
                "bullet_id": "low-project-core",
                "priority": 75,
            }
        ],
    }
    payload["projects"].append(low_priority_project)
    return ResumeDocument.model_validate(payload)


def test_page_budget_scales_for_supported_target_pages() -> None:
    assert estimated_budget_for_pages(1) == 2350
    assert estimated_budget_for_pages(2) == 4700
    assert estimated_budget_for_pages(3) == 7050


def test_structural_reductions_follow_required_order_and_keep_core_structure() -> None:
    resume = _adaptive_resume()

    assert apply_next_structural_reduction(resume) == ReductionKind.LOW_RELEVANCE_BULLET
    assert [item.bullet_id for item in resume.experiences[0].bullets] == ["experience-core"]

    assert apply_next_structural_reduction(resume) == ReductionKind.LOW_PRIORITY_PROJECT
    assert [item.source_project_id for item in resume.projects] == ["project_1"]

    assert apply_next_structural_reduction(resume) == ReductionKind.PROJECT_BULLET
    assert [item.bullet_id for item in resume.projects[0].bullets] == ["project-core"]

    assert apply_next_structural_reduction(resume) is None
    assert resume.summary.text
    assert len(resume.experiences) == 1 and len(resume.experiences[0].bullets) == 1
    assert len(resume.projects) == 1 and len(resume.projects[0].bullets) == 1
    assert resume.education and resume.skill_groups


def test_larger_page_target_preserves_more_content_before_compression() -> None:
    resume = _adaptive_resume()
    assert 2350 < estimate_resume_units(resume) <= 4700

    one_page = fit_to_estimated_budget(resume, target_pages=1)
    two_pages = fit_to_estimated_budget(resume, target_pages=2)

    assert estimate_resume_units(one_page) < estimate_resume_units(two_pages)
    assert len(one_page.projects) == 1
    assert len(two_pages.projects) == 2
    assert len(one_page.experiences[0].bullets) == 1
    assert len(two_pages.experiences[0].bullets) == 2


def test_budget_fit_stops_before_erasing_sections() -> None:
    resume = _adaptive_resume()
    fitted = fit_to_estimated_budget(resume, max_units=1)

    assert estimate_resume_units(fitted) > 1
    assert fitted.summary.text
    assert fitted.experiences and fitted.experiences[0].bullets
    assert fitted.projects and fitted.projects[0].bullets
    assert fitted.education and fitted.skill_groups
