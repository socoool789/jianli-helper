from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.errors import app_error


class SettingsStore:
    """Small atomic JSON store for user-editable local preferences."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load_output_dir(self) -> str | None:
        if not self.path.exists():
            return None
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        value = payload.get("output_dir") if isinstance(payload, dict) else None
        return value.strip() if isinstance(value, str) and value.strip() else None

    def save_output_dir(self, output_dir: Path) -> None:
        temp_path: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                dir=self.path.parent,
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(
                    {"output_dir": str(output_dir)},
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
        except OSError as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            raise app_error("SETTINGS_WRITE_FAILED", technical=type(exc).__name__) from exc
