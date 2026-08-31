from __future__ import annotations

import copy
import unicodedata
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError
from app.ai.validation import reject_forbidden_keys
from app.ai.workflows.common import BaseAIWorkflow, WorkflowResult


_PERSISTENT_ID_KEYS = {
    "profile_id",
    "profile_import_id",
    "material_id",
    "fact_id",
    "evidence_id",
    "version_id",
}


class ProfileImportWorkflow(BaseAIWorkflow):
    """Extract a batch of candidate materials without trusting AI-generated IDs."""

    def run(
        self,
        raw_profile_text: str,
        *,
        request_id: str | None = None,
    ) -> WorkflowResult:
        source = raw_profile_text.strip()
        if not source:
            raise AIWorkflowError(
                AIErrorKind.FACT_GUARD,
                "PROFILE_IMPORT_EMPTY",
                "个人经历内容不能为空。",
                technical="empty-input",
            )
        result = self._run(
            AITaskType.PROFILE_IMPORT,
            {"raw_profile_text_json": source},
            request_id=request_id,
        )
        reject_forbidden_keys(result.payload, _PERSISTENT_ID_KEYS)
        self._validate_excerpts(result.payload, source)

        payload = copy.deepcopy(result.payload)
        import_id = self.ids.new("profile_import")
        payload["profile_import_id"] = import_id
        for key, value in payload["basic_info"].items():
            if key == "links":
                for link in value:
                    link["fact_id"] = self.ids.new("fact")
                    link["evidence_id"] = self.ids.new("evidence")
                continue
            if value["value"] is not None:
                value["fact_id"] = self.ids.new("fact")
                value["evidence_id"] = self.ids.new("evidence")
        for material in payload["materials"]:
            material["material_id"] = self.ids.new("material")
            material["evidence_id"] = self.ids.new("evidence")
            material["field_facts"] = []
            for field in ("title", "organization", "role", "start_date", "end_date"):
                if material[field] is None:
                    continue
                material["field_facts"].append(
                    {
                        "fact_id": self.ids.new("fact"),
                        "field": field,
                        "value": material[field],
                        "evidence_ids": [material["evidence_id"]],
                        "source_excerpt": material["source_excerpt"],
                    }
                )
            for fact in material["facts"]:
                fact["fact_id"] = self.ids.new("fact")
                fact["evidence_id"] = self.ids.new("evidence")
        return WorkflowResult(
            request_id=result.request_id,
            entity_id=import_id,
            payload=payload,
            attempt_count=result.attempt_count,
        )

    @staticmethod
    def _validate_excerpts(payload: dict[str, Any], source: str) -> None:
        def require_excerpt(value: Any, label: str) -> None:
            if not isinstance(value, str) or not value or value not in source:
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "PROFILE_IMPORT_EVIDENCE_INVALID",
                    "抽取结果包含无法在原文中定位的证据。",
                    technical=label,
                )

        def canonical(value: str) -> str:
            normalized = unicodedata.normalize("NFKC", value).casefold()
            return "".join(
                character
                for character in normalized
                if character.isalnum() or "\u3400" <= character <= "\u9fff"
            )

        def require_value(value: Any, excerpt: str, label: str) -> None:
            if not isinstance(value, str) or not canonical(value) or canonical(value) not in canonical(excerpt):
                raise AIWorkflowError(
                    AIErrorKind.FACT_GUARD,
                    "PROFILE_IMPORT_FACT_INVALID",
                    "抽取字段与引用原文不一致。",
                    technical=label,
                )

        basic = payload["basic_info"]
        for key in ("name", "phone", "email", "location"):
            item = basic[key]
            if item["value"] is None:
                if item["source_excerpt"] is not None:
                    raise AIWorkflowError(
                        AIErrorKind.FACT_GUARD,
                        "PROFILE_IMPORT_EVIDENCE_INVALID",
                        "缺失字段不能携带证据。",
                        technical=f"basic_info.{key}",
                    )
            else:
                require_excerpt(item["source_excerpt"], f"basic_info.{key}")
                require_value(item["value"], item["source_excerpt"], f"basic_info.{key}.value")
        for index, link in enumerate(basic["links"]):
            require_excerpt(link["source_excerpt"], f"basic_info.links[{index}]")
            require_value(link["value"], link["source_excerpt"], f"basic_info.links[{index}].value")
        for material_index, material in enumerate(payload["materials"]):
            require_excerpt(material["source_excerpt"], f"materials[{material_index}]")
            material_excerpt = material["source_excerpt"]
            for field in ("title", "organization", "role", "start_date", "end_date"):
                if material[field] is not None:
                    require_value(
                        material[field],
                        material_excerpt,
                        f"materials[{material_index}].{field}",
                    )
            for technology in material["technologies"]:
                require_value(
                    technology,
                    material_excerpt,
                    f"materials[{material_index}].technologies",
                )
            for fact_index, fact in enumerate(material["facts"]):
                require_excerpt(
                    fact["source_excerpt"],
                    f"materials[{material_index}].facts[{fact_index}]",
                )
                if fact["source_excerpt"] not in material_excerpt:
                    raise AIWorkflowError(
                        AIErrorKind.FACT_GUARD,
                        "PROFILE_IMPORT_EVIDENCE_INVALID",
                        "事实证据不属于对应素材。",
                        technical=f"materials[{material_index}].facts[{fact_index}]",
                    )
                for technology in fact["technologies"]:
                    require_value(
                        technology,
                        fact["source_excerpt"],
                        f"materials[{material_index}].facts[{fact_index}].technologies",
                    )
                for quantity in fact["quantitative_values"]:
                    require_value(
                        quantity,
                        fact["source_excerpt"],
                        f"materials[{material_index}].facts[{fact_index}].quantitative_values",
                    )


__all__ = ["ProfileImportWorkflow"]
