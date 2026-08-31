from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from app.errors import app_error
from services.fact_guard import (
    LATIN_TOKEN,
    NON_TECH_LATIN,
    _implied_responsibility,
    _numbers,
    _supported_responsibility,
)


def _material_id(item: Mapping[str, Any]) -> str:
    return str(item.get("id", item.get("material_id", ""))).strip()


def _source_text(item: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in (
        "source_text",
        "content",
        "title",
        "subtitle",
        "organization",
        "role",
        "start_date",
        "end_date",
        "location",
    ):
        value = item.get(key)
        if value:
            parts.append(str(value))
    for key in ("technologies", "metrics", "emphasize"):
        value = item.get(key)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            parts.extend(str(part) for part in value if part)
    return "\n".join(parts)


def _latin_claims(value: str) -> set[str]:
    return {
        token.casefold()
        for token in LATIN_TOKEN.findall(unicodedata.normalize("NFKC", value))
        if token.casefold() not in NON_TECH_LATIN and len(token) > 1
    }


def validate_ai_block_content(
    content: str,
    source_material_ids: Sequence[str],
    materials: Sequence[Mapping[str, Any]],
) -> None:
    """Reject AI prose that is not grounded in its declared materials.

    This deterministic gate complements the model prompt/review.  It protects
    the most damaging classes of fabrication (unknown sources, invented
    numbers/technologies, and inflated responsibility) before persistence.
    """

    material_by_id = {_material_id(item): item for item in materials if _material_id(item)}
    requested = [str(item).strip() for item in source_material_ids if str(item).strip()]
    if not requested or any(item not in material_by_id for item in requested):
        raise app_error("MATERIAL_REFERENCE_INVALID", technical="unknown-or-empty-source")

    source = "\n".join(_source_text(material_by_id[item]) for item in requested)
    if not source.strip():
        raise app_error("FACT_VALIDATION_FAILED", technical="empty-source-material")

    unsupported_numbers = _numbers(content) - _numbers(source)
    if unsupported_numbers:
        raise app_error(
            "FACT_VALIDATION_FAILED",
            technical="unsupported-numbers:" + ",".join(sorted(unsupported_numbers)),
        )

    unsupported_latin = _latin_claims(content) - _latin_claims(source)
    if unsupported_latin:
        raise app_error(
            "FACT_VALIDATION_FAILED",
            technical="unsupported-technology:" + ",".join(sorted(unsupported_latin)),
        )

    if _implied_responsibility(content) > _supported_responsibility(source):
        raise app_error("FACT_VALIDATION_FAILED", technical="responsibility-inflation")


__all__ = ["validate_ai_block_content"]
