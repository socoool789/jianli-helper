from __future__ import annotations

import os
import tempfile
from pathlib import Path

from app.errors import AppError, app_error


class ExperienceCache:
    """UTF-8 cache for the user's original, unstructured experience text."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> str:
        if not self.path.exists():
            return ""
        try:
            return self.path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError) as exc:
            raise app_error("CACHE_READ_FAILED", technical=type(exc).__name__) from exc

    def save(self, text: str) -> None:
        value = text.strip()
        if not value:
            raise app_error("EXPERIENCE_EMPTY")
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
                handle.write(value + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
        except AppError:
            raise
        except OSError as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            raise app_error("CACHE_WRITE_FAILED", technical=type(exc).__name__) from exc


def default_experience_cache(project_root: Path) -> ExperienceCache:
    return ExperienceCache(project_root / "data" / "candidate_experience.txt")

