from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import AI_ROOT


class PromptRepository:
    def __init__(self, prompt_dir: Path, schema_dir: Path) -> None:
        self.prompt_dir = prompt_dir
        self.schema_dir = schema_dir

    def schema(self, name: str) -> dict[str, Any]:
        path = self.schema_dir / name
        if not path.is_file():
            # Migrated callers may still pass ``backend/schemas``.  AI assets
            # now have one authoritative home under the workspace ``ai`` dir.
            path = AI_ROOT / "schemas" / name
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"schema root must be an object: {name}")
        return payload

    def render(self, name: str, **variables: Any) -> str:
        path = self.prompt_dir / name
        if not path.is_file():
            path = AI_ROOT / "prompts" / name
        prompt = path.read_text(encoding="utf-8")
        for key, value in variables.items():
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            placeholder = "{{" + key + "}}"
            if placeholder not in prompt:
                raise ValueError(f"prompt variable is not declared: {key}")
            prompt = prompt.replace(placeholder, encoded)
        if "{{" in prompt or "}}" in prompt:
            raise ValueError(f"prompt has unresolved variables: {name}")
        return prompt
