from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import SourceCatalog, collect_string_values, reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult


def analysis_requirement_ids(analysis: Mapping[str, Any]) -> set[str]:
    result: set[str] = set()
    for collection in ("core_requirements", "preferred_requirements", "implicit_requirements"):
        values = analysis.get(collection, [])
        if isinstance(values, list):
            for item in values:
                if isinstance(item, Mapping) and isinstance(item.get("requirement_id"), str):
                    result.add(item["requirement_id"])
    return result


class ResumeStrategyWorkflow(BaseAIWorkflow):
    def run(
        self,
        analysis: Mapping[str, Any],
        candidate_materials: Sequence[Mapping[str, Any]],
        *,
        user_preferences: Mapping[str, Any] | None = None,
        request_id: str | None = None,
    ) -> WorkflowResult:
        analysis_snapshot = copy.deepcopy(dict(analysis))
        materials = copy.deepcopy(list(candidate_materials))
        catalog = SourceCatalog.from_materials(materials)
        known_requirements = analysis_requirement_ids(analysis_snapshot)
        if not known_requirements:
            raise AIWorkflowError(
                AIErrorKind.REVISION_CONFLICT,
                "ANALYSIS_NOT_READY",
                "请先完成岗位分析。",
                technical="no-requirements",
            )
        result = self._run(
            AITaskType.RESUME_STRATEGY,
            {
                "job_analysis_json": analysis_snapshot,
                "candidate_materials_json": materials,
                "user_preferences_json": copy.deepcopy(dict(user_preferences or {})),
            },
            request_id=request_id,
        )
        reject_forbidden_keys(
            result.payload,
            {"strategy_id", "strategy_revision_id", "resume_id", "version_id"},
        )
        catalog.validate_payload(result.payload)
        self._validate_strategy_shape(result.payload)
        referenced_requirements = collect_string_values(result.payload, "linked_requirement_ids")
        unknown = referenced_requirements - known_requirements
        if unknown:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "STRATEGY_REFERENCE_INVALID",
                "简历策略引用了不存在的岗位要求。",
                technical=f"unknown-requirements={sorted(unknown)}",
            )

        payload = copy.deepcopy(result.payload)
        strategy_id = self.ids.new("strategy")
        payload["strategy_id"] = strategy_id
        payload["strategy_revision_id"] = self.ids.new("strategy_rev")
        payload["status"] = "draft"
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=strategy_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )

    @staticmethod
    def _validate_strategy_shape(payload: dict[str, Any]) -> None:
        for index, item in enumerate(payload["material_decisions"]):
            if not item["source_material_ids"]:
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "STRATEGY_SOURCE_INVALID",
                    "素材策略必须指向已有素材。",
                    technical=f"material_decisions[{index}]",
                )
        for index, item in enumerate(payload["skill_order"]):
            if not item["source_material_ids"]:
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "STRATEGY_SOURCE_INVALID",
                    "技能排序必须有素材依据。",
                    technical=f"skill_order[{index}]",
                )
        for index, item in enumerate(payload["keyword_plan"]):
            if item["use_status"] == "use" and not (
                item["source_material_ids"] and item["fact_ids"] and item["evidence_ids"]
            ):
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "STRATEGY_KEYWORD_UNSUPPORTED",
                    "计划写入的岗位关键词缺少候选人证据。",
                    technical=f"keyword_plan[{index}]",
                )
        allocations = payload["page_plan"]["allocations"]
        section_types = [item["section_type"] for item in allocations]
        if len(section_types) != len(set(section_types)):
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "STRATEGY_PAGE_PLAN_INVALID",
                "篇幅计划包含重复模块。",
                technical="duplicate-sections",
            )
        if allocations and sum(item["target_percent"] for item in allocations) != 100:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "STRATEGY_PAGE_PLAN_INVALID",
                "篇幅分配之和必须为 100。",
                technical="allocation-sum",
            )


__all__ = ["ResumeStrategyWorkflow", "analysis_requirement_ids"]
