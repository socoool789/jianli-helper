from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.ai.contracts import AIErrorKind, AIWorkflowError


def _fact_error(technical: str) -> AIWorkflowError:
    return AIWorkflowError(
        AIErrorKind.FACT_GUARD,
        "AI_SOURCE_REFERENCE_INVALID",
        "AI 输出包含无法追溯到素材库的内容。",
        technical=technical,
    )


@dataclass(frozen=True, slots=True)
class SourceCatalog:
    material_ids: frozenset[str]
    fact_to_material: Mapping[str, str]
    evidence_to_material: Mapping[str, str]

    @classmethod
    def from_materials(cls, materials: Iterable[Mapping[str, Any]]) -> "SourceCatalog":
        material_ids: set[str] = set()
        facts: dict[str, str] = {}
        evidence: dict[str, str] = {}

        def register(node: Any, material_id: str) -> None:
            if isinstance(node, Mapping):
                fact_id = node.get("fact_id")
                if isinstance(fact_id, str) and fact_id:
                    if fact_id in facts:
                        raise _fact_error(f"duplicate-fact:{fact_id}")
                    facts[fact_id] = material_id
                evidence_id = node.get("evidence_id")
                if isinstance(evidence_id, str) and evidence_id:
                    if evidence_id in evidence:
                        raise _fact_error(f"duplicate-evidence:{evidence_id}")
                    evidence[evidence_id] = material_id
                for value in node.values():
                    register(value, material_id)
            elif isinstance(node, list):
                for value in node:
                    register(value, material_id)

        for material in materials:
            material_id = material.get("material_id")
            if not isinstance(material_id, str) or not material_id.strip():
                raise _fact_error("material-id-missing")
            if material_id in material_ids:
                raise _fact_error(f"duplicate-material:{material_id}")
            material_ids.add(material_id)
            register(material, material_id)
        return cls(frozenset(material_ids), facts, evidence)

    def validate_payload(self, payload: Any) -> None:
        def visit(node: Any, path: str) -> None:
            if isinstance(node, Mapping):
                source_ids = self._id_list(node.get("source_material_ids"), path, optional=True)
                fact_ids = self._id_list(node.get("fact_ids"), path, optional=True)
                evidence_ids = self._id_list(node.get("evidence_ids"), path, optional=True)

                unknown_materials = source_ids - self.material_ids
                unknown_facts = fact_ids - self.fact_to_material.keys()
                unknown_evidence = evidence_ids - self.evidence_to_material.keys()
                if unknown_materials:
                    raise _fact_error(f"{path}:unknown-materials={sorted(unknown_materials)}")
                if unknown_facts:
                    raise _fact_error(f"{path}:unknown-facts={sorted(unknown_facts)}")
                if unknown_evidence:
                    raise _fact_error(f"{path}:unknown-evidence={sorted(unknown_evidence)}")
                owners = {self.fact_to_material[item] for item in fact_ids}
                owners.update(self.evidence_to_material[item] for item in evidence_ids)
                if owners and owners != source_ids:
                    raise _fact_error(
                        f"{path}:material-owners={sorted(owners)};cited={sorted(source_ids)}"
                    )
                for key, value in node.items():
                    visit(value, f"{path}/{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    visit(value, f"{path}/{index}")

        visit(payload, "$")

    @staticmethod
    def _id_list(value: Any, path: str, *, optional: bool) -> set[str]:
        if value is None and optional:
            return set()
        if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
            raise _fact_error(f"{path}:invalid-id-list")
        if len(set(value)) != len(value):
            raise _fact_error(f"{path}:duplicate-id")
        return set(value)


def referenced_material_ids(payload: Any) -> set[str]:
    result: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, Mapping):
            values = node.get("source_material_ids")
            if isinstance(values, list):
                result.update(item for item in values if isinstance(item, str))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(payload)
    return result


def collect_string_values(payload: Any, key: str) -> set[str]:
    result: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, Mapping):
            value = node.get(key)
            if isinstance(value, str):
                result.add(value)
            elif isinstance(value, list):
                result.update(item for item in value if isinstance(item, str))
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(payload)
    return result


def reject_forbidden_keys(payload: Any, forbidden: set[str]) -> None:
    def visit(node: Any, path: str) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if key in forbidden:
                    raise _fact_error(f"{path}:model-generated-persistent-id={key}")
                visit(value, f"{path}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f"{path}/{index}")

    visit(payload, "$")


__all__ = [
    "SourceCatalog",
    "collect_string_values",
    "referenced_material_ids",
    "reject_forbidden_keys",
]
