from __future__ import annotations

import copy
import unicodedata
from enum import Enum

from app.models import ResumeDocument


BASE_PAGE_BUDGET_UNITS = 2350
LOW_RELEVANCE_PRIORITY_CUTOFF = 50


class ReductionKind(str, Enum):
    """Safe, deterministic reductions performed before semantic compression."""

    LOW_RELEVANCE_BULLET = "low_relevance_bullet"
    LOW_PRIORITY_PROJECT = "low_priority_project"
    PROJECT_BULLET = "project_bullet"


def text_units(value: str | None) -> int:
    if not value:
        return 0
    total = 0.0
    for character in unicodedata.normalize("NFKC", value):
        if character.isspace():
            total += 0.15
        elif "CJK" in unicodedata.name(character, ""):
            total += 1.0
        else:
            total += 0.52
    return int(total + 0.5)


def estimated_budget_for_pages(target_pages: int) -> int:
    """Return the fixed-font text budget for one to three target pages."""

    if isinstance(target_pages, bool) or not isinstance(target_pages, int) or not 1 <= target_pages <= 3:
        raise ValueError("target_pages must be an integer from 1 to 3")
    return BASE_PAGE_BUDGET_UNITS * target_pages


def estimate_resume_units(resume: ResumeDocument) -> int:
    total = 260
    total += text_units(resume.summary.text)
    for group in resume.skill_groups:
        total += 18 + text_units(group.name) + sum(text_units(skill.name) + 2 for skill in group.skills)
    for item in resume.experiences:
        total += 55 + sum(text_units(value) for value in (item.company, item.role, item.start_date, item.end_date))
        total += sum(18 + text_units(bullet.text) for bullet in item.bullets)
    for item in resume.projects:
        total += 50 + sum(text_units(value) for value in (item.name, item.role, item.start_date, item.end_date))
        total += sum(18 + text_units(bullet.text) for bullet in item.bullets)
    for item in resume.education:
        total += 45 + sum(text_units(value) for value in (item.school, item.degree, item.major, item.start_date, item.end_date))
        total += sum(12 + text_units(detail.text) for detail in item.details)
    return total


def _remove_low_relevance_bullet(resume: ResumeDocument) -> bool:
    candidates: list[tuple[int, int, int, int]] = []
    # Project descriptions are the less essential tie-breaker, while priority is
    # always the primary ordering key. Keep one bullet in every visible record.
    for collection_rank, records in enumerate((resume.projects, resume.experiences)):
        for parent_index, item in enumerate(records):
            if len(item.bullets) <= 1:
                continue
            for bullet_index, bullet in enumerate(item.bullets):
                if bullet.priority < LOW_RELEVANCE_PRIORITY_CUTOFF:
                    candidates.append(
                        (bullet.priority, collection_rank, parent_index, bullet_index)
                    )
    if not candidates:
        return False
    _, collection_rank, parent_index, bullet_index = min(candidates)
    records = resume.projects if collection_rank == 0 else resume.experiences
    del records[parent_index].bullets[bullet_index]
    return True


def _remove_lowest_priority_project(resume: ResumeDocument) -> bool:
    # Do not erase the entire project section before semantic compression gets a
    # chance to shorten the summary and long bullets.
    if len(resume.projects) <= 1:
        return False
    project_index = min(
        range(len(resume.projects)),
        key=lambda index: (resume.projects[index].priority, index),
    )
    del resume.projects[project_index]
    return True


def _reduce_project_bullet(resume: ResumeDocument) -> bool:
    candidates: list[tuple[int, int, int]] = []
    for project_index, project in enumerate(resume.projects):
        if len(project.bullets) <= 1:
            continue
        for bullet_index, bullet in enumerate(project.bullets):
            candidates.append((bullet.priority, project_index, bullet_index))
    if not candidates:
        return False
    _, project_index, bullet_index = min(candidates)
    del resume.projects[project_index].bullets[bullet_index]
    return True


def apply_next_structural_reduction(resume: ResumeDocument) -> ReductionKind | None:
    """Apply one safe reduction in the required order.

    This deliberately stops while a usable structure remains. Summary and long
    bullet rewriting requires the evidence-aware, stateless compressor.
    """

    if _remove_low_relevance_bullet(resume):
        return ReductionKind.LOW_RELEVANCE_BULLET
    if _remove_lowest_priority_project(resume):
        return ReductionKind.LOW_PRIORITY_PROJECT
    if _reduce_project_bullet(resume):
        return ReductionKind.PROJECT_BULLET
    return None


def remove_lowest_priority_item(resume: ResumeDocument) -> bool:
    """Backward-compatible boolean wrapper for safe structural reduction."""

    return apply_next_structural_reduction(resume) is not None


def fit_to_estimated_budget(
    resume: ResumeDocument,
    max_units: int | None = None,
    *,
    target_pages: int = 1,
) -> ResumeDocument:
    budget = estimated_budget_for_pages(target_pages) if max_units is None else max_units
    if budget <= 0:
        raise ValueError("max_units must be positive")
    fitted = copy.deepcopy(resume)
    while estimate_resume_units(fitted) > budget:
        if apply_next_structural_reduction(fitted) is None:
            break
    return fitted
