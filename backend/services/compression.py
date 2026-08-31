from __future__ import annotations

import copy
from typing import Any

from app.errors import app_error
from app.models import CompressedResumePlan, ResumeDocument


def _decode_pointer(pointer: str) -> list[str]:
    if not pointer.startswith("/"):
        raise app_error("FACT_GUARD_FAILED", technical="invalid compression pointer")
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer.split("/")[1:]]


def _resolve_parent(payload: Any, parts: list[str]) -> tuple[Any, str]:
    if not parts:
        raise app_error("FACT_GUARD_FAILED", technical="compression pointer targets root")
    current = payload
    for part in parts[:-1]:
        try:
            current = current[int(part)] if isinstance(current, list) else current[part]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise app_error("FACT_GUARD_FAILED", technical="compression pointer not found") from exc
    return current, parts[-1]


def _get(payload: Any, pointer: str) -> Any:
    parent, leaf = _resolve_parent(payload, _decode_pointer(pointer))
    try:
        return parent[int(leaf)] if isinstance(parent, list) else parent[leaf]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise app_error("FACT_GUARD_FAILED", technical="compression target not found") from exc


def apply_compression_plan(
    resume: ResumeDocument,
    plan: CompressedResumePlan,
) -> ResumeDocument:
    if not plan.facts_preserved or plan.unresolved_overflow:
        raise app_error("CONTENT_OVERFLOW", technical="compressor could not preserve facts")
    payload = copy.deepcopy(resume.model_dump(mode="json"))

    summary = plan.summary_rewrite
    if summary.json_pointer != "/summary/text":
        raise app_error("FACT_GUARD_FAILED", technical="summary rewrite pointer is unsafe")
    if _get(payload, summary.json_pointer) != summary.original_text:
        raise app_error("FACT_GUARD_FAILED", technical="summary changed before compression")
    if summary.action == "replace":
        if not summary.compressed_text or len(summary.compressed_text) >= len(summary.original_text):
            raise app_error("FACT_GUARD_FAILED", technical="summary replacement is not shorter")
        payload["summary"]["text"] = summary.compressed_text
        payload["summary"]["fact_ids"] = summary.fact_ids
        payload["summary"]["evidence_ids"] = summary.evidence_ids
    elif summary.action == "remove":
        payload["summary"]["text"] = ""
        payload["summary"]["fact_ids"] = []
        payload["summary"]["evidence_ids"] = []
    elif summary.compressed_text is not None:
        raise app_error("FACT_GUARD_FAILED", technical="kept summary has replacement text")

    for rewrite in plan.bullet_rewrites:
        if not rewrite.json_pointer.endswith("/text"):
            raise app_error("FACT_GUARD_FAILED", technical="bullet rewrite does not target text")
        if _get(payload, rewrite.json_pointer) != rewrite.original_text:
            raise app_error("FACT_GUARD_FAILED", technical="bullet changed before compression")
        if not rewrite.compressed_text or len(rewrite.compressed_text) >= len(rewrite.original_text):
            raise app_error("FACT_GUARD_FAILED", technical="bullet replacement is not shorter")
        parent, leaf = _resolve_parent(payload, _decode_pointer(rewrite.json_pointer))
        if not isinstance(parent, dict) or leaf != "text":
            raise app_error("FACT_GUARD_FAILED", technical="unsafe bullet replacement")
        parent["text"] = rewrite.compressed_text
        parent["fact_ids"] = rewrite.fact_ids
        parent["evidence_ids"] = rewrite.evidence_ids

    removal_targets: list[tuple[list[str], str]] = []
    for removal in plan.removals:
        if removal.item_type == "summary":
            if removal.json_pointer not in {"/summary", "/summary/text"}:
                raise app_error("FACT_GUARD_FAILED", technical="unsafe summary removal")
            payload["summary"]["text"] = ""
            payload["summary"]["fact_ids"] = []
            payload["summary"]["evidence_ids"] = []
            continue
        parts = _decode_pointer(removal.json_pointer)
        parent, leaf = _resolve_parent(payload, parts)
        if not isinstance(parent, list) or not leaf.isdigit():
            raise app_error("FACT_GUARD_FAILED", technical="compression removal must target a list item")
        removal_targets.append((parts, removal.json_pointer))

    for parts, _ in sorted(
        removal_targets,
        key=lambda item: (tuple(item[0][:-1]), int(item[0][-1])),
        reverse=True,
    ):
        parent, leaf = _resolve_parent(payload, parts)
        try:
            del parent[int(leaf)]
        except (IndexError, ValueError, TypeError) as exc:
            raise app_error("FACT_GUARD_FAILED", technical="compression removal index invalid") from exc

    payload["skill_groups"] = [group for group in payload["skill_groups"] if group["skills"]]
    return ResumeDocument.model_validate(payload)

