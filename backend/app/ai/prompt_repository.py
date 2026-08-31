from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ai.contracts import AIErrorKind, AITaskType, AIWorkflowError


DEFAULT_AI_ASSET_ROOT = Path(__file__).resolve().parents[3] / "ai"
_PLACEHOLDER = re.compile(r"{{([a-z][a-z0-9_]*)}}")
_ASSETS = {
    AITaskType.PROFILE_IMPORT: ("profile_import.md", "profile_import.schema.json"),
    AITaskType.JD_ANALYSIS: ("jd_analysis.md", "jd_analysis.schema.json"),
    AITaskType.RESUME_STRATEGY: ("resume_strategy.md", "resume_strategy.schema.json"),
    AITaskType.RESUME_GENERATION: ("resume_generation.md", "resume_generation.schema.json"),
    AITaskType.BLOCK_REWRITE: ("block_rewrite.md", "block_rewrite.schema.json"),
    AITaskType.RESUME_REVIEW: ("resume_review.md", "resume_review.schema.json"),
}


@dataclass(frozen=True, slots=True)
class PromptBundle:
    prompt: str
    schema: dict[str, Any]


class AIPromptRepository:
    def __init__(self, asset_root: Path = DEFAULT_AI_ASSET_ROOT) -> None:
        self.asset_root = asset_root.resolve()

    def bundle(self, task_type: AITaskType, variables: dict[str, Any]) -> PromptBundle:
        prompt_name, schema_name = _ASSETS[task_type]
        prompt_path = self.asset_root / "prompts" / prompt_name
        schema_path = self.asset_root / "schemas" / schema_name
        try:
            template = prompt_path.read_text(encoding="utf-8")
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AIWorkflowError(
                AIErrorKind.CONFIGURATION,
                "AI_ASSET_INVALID",
                "AI Prompt 或 Schema 资源不可用。",
                technical=f"{task_type.value}:{type(exc).__name__}",
            ) from None
        if not isinstance(schema, dict):
            raise AIWorkflowError(
                AIErrorKind.CONFIGURATION,
                "AI_ASSET_INVALID",
                "AI Schema 根节点必须是对象。",
                technical=f"{task_type.value}:schema-root",
            )
        expected = set(_PLACEHOLDER.findall(template))
        supplied = set(variables)
        if expected != supplied:
            raise AIWorkflowError(
                AIErrorKind.CONFIGURATION,
                "AI_PROMPT_VARIABLE_MISMATCH",
                "AI Prompt 变量不完整。",
                technical=(
                    f"{task_type.value}:missing={sorted(expected - supplied)};"
                    f"extra={sorted(supplied - expected)}"
                ),
            )
        prompt = template
        for key, value in variables.items():
            prompt = prompt.replace(
                "{{" + key + "}}",
                json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            )
        if _PLACEHOLDER.search(prompt):
            raise AIWorkflowError(
                AIErrorKind.CONFIGURATION,
                "AI_PROMPT_VARIABLE_MISMATCH",
                "AI Prompt 存在未解析变量。",
                technical=task_type.value,
            )
        return PromptBundle(prompt=prompt, schema=schema)


__all__ = ["AIPromptRepository", "DEFAULT_AI_ASSET_ROOT", "PromptBundle"]
