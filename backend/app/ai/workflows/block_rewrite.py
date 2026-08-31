from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import SourceCatalog, referenced_material_ids, reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult


_OPERATIONS = {
    "concise",
    "detailed",
    "technical",
    "business",
    "results",
    "alternate",
    "custom",
}


class BlockRewriteWorkflow(BaseAIWorkflow):
    def run(
        self,
        block: Mapping[str, Any],
        operation: str,
        candidate_materials: Sequence[Mapping[str, Any]],
        *,
        analysis: Mapping[str, Any],
        confirmed_strategy: Mapping[str, Any],
        allowed_source_material_ids: Sequence[str] | None = None,
        custom_instruction: str = "",
        request_id: str | None = None,
    ) -> WorkflowResult:
        block_snapshot = copy.deepcopy(dict(block))
        block_id = block_snapshot.get("block_id")
        base_revision = block_snapshot.get("revision")
        if not isinstance(block_id, str) or not block_id or base_revision is None:
            raise AIWorkflowError(
                AIErrorKind.REVISION_CONFLICT,
                "BLOCK_REVISION_INVALID",
                "内容块缺少有效版本。",
                technical="block-id-or-revision",
            )
        if block_snapshot.get("locked") is True:
            raise AIWorkflowError(
                AIErrorKind.LOCKED,
                "BLOCK_LOCKED",
                "该内容已锁定，请先解锁。",
                technical=block_id,
            )
        if operation not in _OPERATIONS:
            raise ValueError("unsupported rewrite operation")
        if operation == "custom" and not custom_instruction.strip():
            raise ValueError("custom rewrite requires an instruction")

        materials = copy.deepcopy(list(candidate_materials))
        catalog = SourceCatalog.from_materials(materials)
        current_sources = block_snapshot.get("source_material_ids", [])
        allowed = set(allowed_source_material_ids or current_sources)
        if not allowed.issubset(catalog.material_ids):
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "REWRITE_SOURCE_INVALID",
                "局部改写允许的素材不存在。",
                technical=f"unknown={sorted(allowed - catalog.material_ids)}",
            )
        result = self._run(
            AITaskType.BLOCK_REWRITE,
            {
                "current_block_json": block_snapshot,
                "rewrite_operation_json": operation,
                "custom_instruction_json": custom_instruction,
                "allowed_materials_json": [
                    item for item in materials if item["material_id"] in allowed
                ],
                "job_analysis_json": copy.deepcopy(dict(analysis)),
                "confirmed_strategy_json": copy.deepcopy(dict(confirmed_strategy)),
            },
            request_id=request_id,
        )
        reject_forbidden_keys(
            result.payload,
            {"rewrite_id", "block_id", "resume_id", "version_id", "revision"},
        )
        catalog.validate_payload(result.payload)
        outside = referenced_material_ids(result.payload) - allowed
        if outside:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "REWRITE_SOURCE_INVALID",
                "局部改写引用了未授权素材。",
                technical=f"outside={sorted(outside)}",
            )
        payload = copy.deepcopy(result.payload)
        rewrite_id = self.ids.new("rewrite")
        payload.update(
            {
                "rewrite_id": rewrite_id,
                "block_id": block_id,
                "base_revision": base_revision,
            }
        )
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=rewrite_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )


__all__ = ["BlockRewriteWorkflow"]
