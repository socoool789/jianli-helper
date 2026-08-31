from __future__ import annotations

from typing import Any

from app.domain.models import (
    AIArtifactRecord,
    AITaskRecord,
    CandidateProfileRecord,
    JobAnalysisRecord,
    MaterialRecord,
    ResumeBlockRecord,
    ResumeRecord,
    ResumeSectionRecord,
    ResumeStrategyRecord,
    ResumeVersionRecord,
    TargetJobRecord,
)


def material_view(record: MaterialRecord) -> dict[str, Any]:
    payload = dict(record.payload)
    return {
        "id": record.material_id,
        "type": "work" if record.material_type.value == "experience" else record.material_type.value,
        "title": record.title,
        "subtitle": payload.get("subtitle", ""),
        "organization": payload.get("organization", ""),
        "role": payload.get("role", ""),
        "start_date": payload.get("start_date", ""),
        "end_date": payload.get("end_date", ""),
        "location": payload.get("location", ""),
        "content": payload.get("content", ""),
        "facts": payload.get("facts", []),
        "technologies": payload.get("technologies", []),
        "metrics": payload.get("metrics", []),
        "responsibility_level": payload.get("responsibility_level", "unspecified"),
        "emphasize": payload.get("emphasize", []),
        "selected": record.enabled,
        "locked": payload.get("locked", False),
        "order": record.order_index,
        "revision": record.revision,
    }


def profile_view(
    profile: CandidateProfileRecord,
    materials: list[MaterialRecord],
) -> dict[str, Any]:
    return {
        "id": profile.profile_id,
        "basic_info": profile.basic_info,
        "raw_text": profile.raw_source_text or "",
        "materials": [material_view(item) for item in materials],
        "revision": profile.revision,
        "created_at": profile.created_at.isoformat(),
        "updated_at": profile.updated_at.isoformat(),
    }


def job_view(
    record: TargetJobRecord,
    *,
    analysis_id: str | None = None,
    strategy_id: str | None = None,
    resume_id: str | None = None,
) -> dict[str, Any]:
    return {
        "id": record.target_job_id,
        "title": record.role or "目标岗位",
        "company": record.company or "",
        "role": record.role or "",
        "jd_text": record.jd_text,
        "revision": record.revision,
        "analysis_id": analysis_id,
        "strategy_id": strategy_id,
        "resume_id": resume_id,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
    }


def analysis_view(record: JobAnalysisRecord) -> dict[str, Any]:
    payload = dict(record.payload)
    target = payload.get("target", {}) if isinstance(payload.get("target"), dict) else {}
    core = payload.get("core_requirements", [])
    preferred = payload.get("preferred_requirements", [])
    implicit = payload.get("implicit_requirements", [])
    matches = payload.get("matched_experiences", [])
    matched_requirements = {
        str(item.get("requirement_id"))
        for item in matches
        if isinstance(item, dict) and item.get("requirement_id")
    }
    competencies = []
    for item in payload.get("competency_weights", []):
        if not isinstance(item, dict):
            continue
        requirement_ids = item.get("requirement_ids", [])
        competencies.append(
            {
                "name": item.get("competency", ""),
                "weight": item.get("weight", 0),
                "matched": bool(set(requirement_ids) & matched_requirements),
                "requirement_ids": requirement_ids,
            }
        )
    flattened_matches = []
    for item in matches:
        if not isinstance(item, dict):
            continue
        for material_id in item.get("source_material_ids", []):
            flattened_matches.append(
                {"material_id": material_id, "reason": item.get("reason", "")}
            )
    return {
        "id": record.analysis_id,
        "job_id": record.target_job_id,
        "target_role": target.get("role", ""),
        "target_company": target.get("company", ""),
        "business_domain": target.get("business_domain", ""),
        "experience_requirement": target.get("seniority", ""),
        "core_requirements": [
            item.get("text", "") if isinstance(item, dict) else str(item) for item in core
        ],
        "preferred_requirements": [
            item.get("text", "") if isinstance(item, dict) else str(item) for item in preferred
        ],
        "implicit_requirements": [
            item.get("text", "") if isinstance(item, dict) else str(item) for item in implicit
        ],
        "keywords": payload.get("keywords", []),
        "competencies": competencies,
        "matched_experiences": flattened_matches,
        "gaps": [
            item.get("reason", "") if isinstance(item, dict) else str(item)
            for item in payload.get("gaps", [])
        ],
        "warnings": payload.get("warnings", []),
        # Analyses are immutable; expose revision 1 for a uniform client contract.
        "revision": 1,
        "created_at": record.created_at.isoformat(),
    }


def strategy_view(record: ResumeStrategyRecord) -> dict[str, Any]:
    payload = dict(record.payload)
    decisions = [
        item for item in payload.get("material_decisions", []) if isinstance(item, dict)
    ]
    priorities = []
    for item in decisions:
        source_ids = item.get("source_material_ids", [])
        if not source_ids:
            continue
        priorities.append(
            {
                "material_id": source_ids[0],
                "label": item.get("emphasis", source_ids[0]),
                "priority": item.get("priority", 50),
                "emphasis": item.get("emphasis", ""),
                "included": item.get("decision") != "exclude",
            }
        )
    page_plan = payload.get("page_plan", {}) if isinstance(payload.get("page_plan"), dict) else {}
    return {
        "id": record.strategy_id,
        "job_id": record.target_job_id,
        "analysis_id": record.analysis_id,
        "focus": payload.get("focus_statement", ""),
        "summary": payload.get("focus_statement", ""),
        "project_priorities": priorities,
        "skill_priorities": payload.get("user_skill_priorities") or [
            item.get("skill_name", "")
            for item in payload.get("skill_order", [])
            if isinstance(item, dict)
        ],
        "work_focus": payload.get("user_work_focus") or [
            item.get("emphasis", "")
            for item in decisions
            if item.get("decision") == "include"
        ],
        "keywords_to_include": [
            item.get("keyword", "")
            for item in payload.get("keyword_plan", [])
            if isinstance(item, dict) and item.get("use_status") == "use"
        ],
        "content_to_deemphasize": payload.get("user_content_to_deemphasize") or [
            item.get("emphasis", "")
            for item in decisions
            if item.get("decision") in {"deemphasize", "exclude"}
        ],
        "section_order": payload.get("section_order", []),
        "target_pages": page_plan.get("target_pages", 1),
        "notes": "；".join(payload.get("warnings", [])),
        "confirmed": record.state.value == "confirmed",
        "state": record.state.value,
        "revision": record.revision,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
    }


def block_view(record: ResumeBlockRecord) -> dict[str, Any]:
    content = dict(record.content)
    return {
        "id": record.block_id,
        "type": record.block_type,
        "title": content.get("title", content.get("heading", "")),
        "subtitle": content.get("subtitle", content.get("subheading", "")),
        "meta": content.get("meta", content.get("date_range", "")),
        "text": content.get("text", content.get("content", "")),
        "visible": content.get("visible", True),
        "locked": record.locked,
        "order": record.order_index,
        "source_material_ids": record.source_material_ids,
        "revision": record.revision,
    }


def section_view(
    record: ResumeSectionRecord,
    blocks: list[ResumeBlockRecord],
) -> dict[str, Any]:
    return {
        "id": record.section_id,
        "type": record.section_type,
        "title": record.title,
        "visible": record.visible,
        "locked": record.locked,
        "order": record.order_index,
        "blocks": [block_view(item) for item in blocks if item.section_id == record.section_id],
        "revision": record.revision,
    }


def resume_view(
    resume: ResumeRecord,
    job: TargetJobRecord,
    sections: list[ResumeSectionRecord],
    blocks: list[ResumeBlockRecord],
    *,
    current_version_id: str | None = None,
) -> dict[str, Any]:
    ordered_sections = sorted(sections, key=lambda item: (item.order_index, item.section_id))
    ordered_blocks = sorted(blocks, key=lambda item: (item.order_index, item.block_id))
    return {
        "id": resume.resume_id,
        "job_id": resume.target_job_id,
        "title": resume.title,
        "target_company": job.company or "",
        "target_role": job.role or "",
        "target_pages": resume.target_pages,
        "sections": [section_view(item, ordered_blocks) for item in ordered_sections],
        "revision": resume.revision,
        "current_version_id": current_version_id,
        "created_at": resume.created_at.isoformat(),
        "updated_at": resume.updated_at.isoformat(),
    }


def version_view(record: ResumeVersionRecord) -> dict[str, Any]:
    return {
        "id": record.version_id,
        "resume_id": record.resume_id,
        "name": record.label,
        "note": record.snapshot.get("note", ""),
        "created_at": record.created_at.isoformat(),
        "revision": record.version_no,
    }


def task_view(record: AITaskRecord) -> dict[str, Any]:
    result = record.metadata.get("result")
    error = None
    if record.error_code:
        error = {
            "code": record.error_code,
            "message": record.metadata.get("error_message", "任务执行失败。"),
            "action": record.metadata.get("error_action", "请检查输入或本机 Codex 状态后重试。"),
        }
    return {
        "id": record.task_id,
        "task_id": record.task_id,
        "type": record.task_type,
        "state": record.state.value,
        "progress": record.progress,
        "message": record.metadata.get("message", ""),
        "status_message": record.metadata.get("message", ""),
        "result": result,
        "result_resource_id": record.result_resource_id,
        "error": error,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
    }


def artifact_view(record: AIArtifactRecord) -> dict[str, Any]:
    return {
        "id": record.artifact_id,
        "kind": record.kind.value,
        "path": record.path,
        "filename": record.path.replace("\\", "/").rsplit("/", 1)[-1],
        "page_count": record.page_count,
        "created_at": record.created_at.isoformat(),
    }
