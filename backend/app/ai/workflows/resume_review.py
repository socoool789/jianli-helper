from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import SourceCatalog, collect_string_values, reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult
from app.ai.workflows.resume_strategy import analysis_requirement_ids


class ResumeReviewWorkflow(BaseAIWorkflow):
    def run(
        self,
        resume: Mapping[str, Any],
        analysis: Mapping[str, Any],
        confirmed_strategy: Mapping[str, Any],
        candidate_materials: Sequence[Mapping[str, Any]],
        *,
        request_id: str | None = None,
    ) -> WorkflowResult:
        resume_snapshot = copy.deepcopy(dict(resume))
        analysis_snapshot = copy.deepcopy(dict(analysis))
        strategy_snapshot = copy.deepcopy(dict(confirmed_strategy))
        materials = copy.deepcopy(list(candidate_materials))
        catalog = SourceCatalog.from_materials(materials)
        catalog.validate_payload(resume_snapshot)
        known_blocks = collect_string_values(resume_snapshot, "block_id")
        known_requirements = analysis_requirement_ids(analysis_snapshot)

        result = self._run(
            AITaskType.RESUME_REVIEW,
            {
                "resume_json": resume_snapshot,
                "job_analysis_json": analysis_snapshot,
                "confirmed_strategy_json": strategy_snapshot,
                "candidate_materials_json": materials,
            },
            request_id=request_id,
        )
        reject_forbidden_keys(
            result.payload,
            {"review_id", "finding_id", "resume_id", "version_id", "corrections"},
        )
        catalog.validate_payload(result.payload)
        unknown_blocks = collect_string_values(result.payload, "block_ids") - known_blocks
        unknown_requirements = (
            collect_string_values(result.payload, "requirement_ids") - known_requirements
        )
        if unknown_blocks or unknown_requirements:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "REVIEW_REFERENCE_INVALID",
                "简历审校引用了不存在的内容。",
                technical=(
                    f"blocks={sorted(unknown_blocks)};"
                    f"requirements={sorted(unknown_requirements)}"
                ),
            )
        payload = copy.deepcopy(result.payload)
        review_id = self.ids.new("review")
        payload["review_id"] = review_id
        for finding in payload["findings"]:
            finding["finding_id"] = self.ids.new("finding")
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=review_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )


__all__ = ["ResumeReviewWorkflow"]
