from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import SourceCatalog, reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult


class JDAnalysisWorkflow(BaseAIWorkflow):
    def run(
        self,
        jd_text: str,
        candidate_materials: Sequence[Mapping[str, Any]],
        *,
        request_id: str | None = None,
    ) -> WorkflowResult:
        jd = jd_text.strip()
        if not jd:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "JD_EMPTY",
                "岗位 JD 不能为空。",
            )
        materials = copy.deepcopy(list(candidate_materials))
        catalog = SourceCatalog.from_materials(materials)
        result = self._run(
            AITaskType.JD_ANALYSIS,
            {
                "jd_text_json": jd,
                "candidate_materials_json": materials,
            },
            request_id=request_id,
        )
        reject_forbidden_keys(
            result.payload,
            {"analysis_id", "analysis_revision_id", "requirement_id", "job_id", "profile_id"},
        )
        catalog.validate_payload(result.payload)
        self._validate_jd_evidence(result.payload, jd)
        payload, analysis_id = self._assign_ids(result.payload)
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=analysis_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )

    @staticmethod
    def _validate_jd_evidence(payload: dict[str, Any], jd: str) -> None:
        requirements = [
            *payload["core_requirements"],
            *payload["preferred_requirements"],
            *payload["implicit_requirements"],
        ]
        indices = [item["requirement_index"] for item in requirements]
        if len(indices) != len(set(indices)) or set(indices) != set(range(len(indices))):
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "JD_ANALYSIS_REFERENCE_INVALID",
                "JD 分析中的要求索引无效。",
                technical="requirement-indices",
            )
        explicit = [*payload["core_requirements"], *payload["preferred_requirements"]]
        for item in explicit:
            if item["jd_source_excerpt"] not in jd:
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "JD_ANALYSIS_EVIDENCE_INVALID",
                    "JD 分析包含无法在岗位原文中定位的要求。",
                    technical=f"requirement-index={item['requirement_index']}",
                )
        valid = set(indices)
        for item in payload["implicit_requirements"]:
            if not set(item["basis_requirement_indices"]).issubset(valid):
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "JD_ANALYSIS_REFERENCE_INVALID",
                    "隐含要求引用了不存在的明确要求。",
                    technical=f"requirement-index={item['requirement_index']}",
                )
        for collection in ("matched_experiences", "gaps"):
            if any(item["requirement_index"] not in valid for item in payload[collection]):
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "JD_ANALYSIS_REFERENCE_INVALID",
                    "JD 分析引用了不存在的要求。",
                    technical=collection,
                )
        for item in payload["competency_weights"]:
            if not set(item["requirement_indices"]).issubset(valid):
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "JD_ANALYSIS_REFERENCE_INVALID",
                    "能力权重引用了不存在的要求。",
                    technical="competency_weights",
                )
        weights = [item["weight"] for item in payload["competency_weights"]]
        if weights and sum(weights) != 100:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "JD_ANALYSIS_WEIGHT_INVALID",
                "岗位能力权重之和必须为 100。",
                technical=f"weight-sum={sum(weights)}",
            )

    def _assign_ids(self, raw: dict[str, Any]) -> tuple[dict[str, Any], str]:
        payload = copy.deepcopy(raw)
        analysis_id = self.ids.new("analysis")
        payload["analysis_id"] = analysis_id
        payload["analysis_revision_id"] = self.ids.new("analysis_rev")
        index_to_id: dict[int, str] = {}
        for collection in ("core_requirements", "preferred_requirements", "implicit_requirements"):
            for item in payload[collection]:
                index = item.pop("requirement_index")
                requirement_id = self.ids.new("requirement")
                index_to_id[index] = requirement_id
                item["requirement_id"] = requirement_id
        for item in payload["implicit_requirements"]:
            item["basis_requirement_ids"] = [
                index_to_id[index] for index in item.pop("basis_requirement_indices")
            ]
        for collection in ("matched_experiences", "gaps"):
            for item in payload[collection]:
                item["requirement_id"] = index_to_id[item.pop("requirement_index")]
        for item in payload["competency_weights"]:
            item["requirement_ids"] = [
                index_to_id[index] for index in item.pop("requirement_indices")
            ]
        return payload, analysis_id


__all__ = ["JDAnalysisWorkflow"]
