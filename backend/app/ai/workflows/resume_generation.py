from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import SourceCatalog, referenced_material_ids, reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult


class ResumeGenerationWorkflow(BaseAIWorkflow):
    def run(
        self,
        analysis: Mapping[str, Any],
        confirmed_strategy: Mapping[str, Any],
        candidate_materials: Sequence[Mapping[str, Any]],
        *,
        locked_blocks: Sequence[Mapping[str, Any]] = (),
        layout_constraints: Mapping[str, Any] | None = None,
        request_id: str | None = None,
    ) -> WorkflowResult:
        strategy = copy.deepcopy(dict(confirmed_strategy))
        if strategy.get("status") != "confirmed":
            raise AIWorkflowError(
                AIErrorKind.REVISION_CONFLICT,
                "STRATEGY_NOT_CONFIRMED",
                "简历策略尚未确认。",
                technical="strategy-status",
            )
        materials = copy.deepcopy(list(candidate_materials))
        locked_snapshot = copy.deepcopy(list(locked_blocks))
        catalog = SourceCatalog.from_materials(materials)
        catalog.validate_payload(locked_snapshot)
        self._validate_locked_blocks(locked_snapshot)

        result = self._run(
            AITaskType.RESUME_GENERATION,
            {
                "job_analysis_json": copy.deepcopy(dict(analysis)),
                "confirmed_strategy_json": strategy,
                "candidate_materials_json": materials,
                "locked_blocks_json": locked_snapshot,
                "layout_constraints_json": copy.deepcopy(dict(layout_constraints or {})),
            },
            request_id=request_id,
        )
        reject_forbidden_keys(
            result.payload,
            {"resume_id", "resume_revision_id", "section_id", "block_id", "version_id"},
        )
        catalog.validate_payload(result.payload)
        self._validate_generated_sections(result.payload, strategy)
        allowed_materials = self._selected_materials(strategy, catalog)
        outside = referenced_material_ids(result.payload) - allowed_materials
        if outside:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "RESUME_STRATEGY_BYPASSED",
                "简历内容使用了策略未选择的素材。",
                technical=f"outside-materials={sorted(outside)}",
            )

        payload = copy.deepcopy(result.payload)
        resume_id = self.ids.new("resume")
        payload["resume_id"] = resume_id
        payload["resume_revision_id"] = self.ids.new("resume_rev")
        self._assign_section_and_block_ids(payload)
        self._merge_locked_blocks(payload, locked_snapshot, strategy)
        self._ensure_unique_block_ids(payload)
        catalog.validate_payload(payload)
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=resume_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )

    @staticmethod
    def _selected_materials(strategy: Mapping[str, Any], catalog: SourceCatalog) -> set[str]:
        selected: set[str] = set()
        decisions = strategy.get("material_decisions", [])
        if isinstance(decisions, list):
            for item in decisions:
                if not isinstance(item, Mapping) or item.get("decision") == "exclude":
                    continue
                values = item.get("source_material_ids", [])
                if isinstance(values, list):
                    selected.update(value for value in values if isinstance(value, str))
        return selected or set(catalog.material_ids)

    @staticmethod
    def _validate_locked_blocks(blocks: Sequence[Mapping[str, Any]]) -> None:
        seen: set[str] = set()
        for block in blocks:
            block_id = block.get("block_id")
            if not isinstance(block_id, str) or not block_id or block_id in seen:
                raise AIWorkflowError(
                    AIErrorKind.LOCKED,
                    "LOCKED_BLOCK_INVALID",
                    "锁定内容状态无效。",
                    technical="duplicate-or-missing-block-id",
                )
            if block.get("locked") is not True:
                raise AIWorkflowError(
                    AIErrorKind.LOCKED,
                    "LOCKED_BLOCK_INVALID",
                    "锁定内容状态无效。",
                    technical=f"not-locked:{block_id}",
                )
            if not isinstance(block.get("section_type"), str):
                raise AIWorkflowError(
                    AIErrorKind.LOCKED,
                    "LOCKED_BLOCK_INVALID",
                    "锁定内容缺少所属模块。",
                    technical=f"section-missing:{block_id}",
                )
            seen.add(block_id)

    @staticmethod
    def _validate_generated_sections(
        payload: Mapping[str, Any],
        strategy: Mapping[str, Any],
    ) -> None:
        section_types = [item["section_type"] for item in payload["sections"]]
        if len(section_types) != len(set(section_types)):
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "RESUME_STRUCTURE_INVALID",
                "AI 返回了重复的简历模块。",
                technical="duplicate-section-type",
            )
        expected = strategy.get("section_order", [])
        allowed = set(expected) if isinstance(expected, list) else set()
        outside = set(section_types) - allowed
        if outside:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "RESUME_STRATEGY_BYPASSED",
                "AI 返回了确认策略之外的简历模块。",
                technical=f"outside-sections={sorted(outside)}",
            )

    def _assign_section_and_block_ids(self, payload: dict[str, Any]) -> None:
        for section in payload["sections"]:
            section["section_id"] = self.ids.new("section")
            for block in section["blocks"]:
                block["block_id"] = self.ids.new("block")
                block["revision"] = 1
                block["locked"] = False

    def _merge_locked_blocks(
        self,
        payload: dict[str, Any],
        locked_blocks: Sequence[Mapping[str, Any]],
        strategy: Mapping[str, Any],
    ) -> None:
        order = strategy.get("section_order", [])
        order_values = [item for item in order if isinstance(item, str)] if isinstance(order, list) else []
        sections = {section["section_type"]: section for section in payload["sections"]}
        for locked in locked_blocks:
            section_type = locked["section_type"]
            section = sections.get(section_type)
            if section is None:
                section = {
                    "section_type": section_type,
                    "title": section_type,
                    "section_id": self.ids.new("section"),
                    "blocks": [],
                }
                sections[section_type] = section
                payload["sections"].append(section)
            block_copy = copy.deepcopy(dict(locked))
            position = block_copy.pop("position", len(section["blocks"]))
            block_copy.pop("section_type", None)
            position = position if isinstance(position, int) else len(section["blocks"])
            position = max(0, min(position, len(section["blocks"])))
            section["blocks"].insert(position, block_copy)
        rank = {value: index for index, value in enumerate(order_values)}
        payload["sections"].sort(
            key=lambda section: (rank.get(section["section_type"], len(rank)), section["section_type"])
        )
        payload["section_order"] = [section["section_type"] for section in payload["sections"]]

    @staticmethod
    def _ensure_unique_block_ids(payload: Mapping[str, Any]) -> None:
        block_ids = [
            block["block_id"]
            for section in payload["sections"]
            for block in section["blocks"]
        ]
        if len(block_ids) != len(set(block_ids)):
            raise AIWorkflowError(
                AIErrorKind.LOCKED,
                "LOCKED_BLOCK_INVALID",
                "锁定内容与新内容的标识发生冲突。",
                technical="duplicate-block-id",
            )


__all__ = ["ResumeGenerationWorkflow"]
