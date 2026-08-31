from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


# Keep the runtime boundaries explicit: backend code/configuration lives under
# ``backend`` while mutable data, logs and generated documents live at the
# workspace level.  ``PROJECT_ROOT`` remains as a compatibility alias for old
# backend modules that use it to locate backend-owned assets.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = BACKEND_ROOT.parent
AI_ROOT = WORKSPACE_ROOT / "ai"
FRONTEND_ROOT = WORKSPACE_ROOT / "frontend"
FRONTEND_DIST = FRONTEND_ROOT / "dist"
DATA_ROOT = WORKSPACE_ROOT / "data"
OUTPUT_ROOT = WORKSPACE_ROOT / "outputs"
LOG_ROOT = WORKSPACE_ROOT / "logs"
TEMPLATE_ROOT = BACKEND_ROOT / "templates"
PROJECT_ROOT = BACKEND_ROOT
CONFIG_PATH = BACKEND_ROOT / "config.yaml"

DEFAULT_PREVIEW_SCALE = 0.72
MIN_PREVIEW_SCALE = 0.45
MAX_PREVIEW_SCALE = 0.82


class ServerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    open_browser: bool = True

    @field_validator("host")
    @classmethod
    def local_only(cls, value: str) -> str:
        if value not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("This private tool may only bind to a loopback address")
        return value


class GenerationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_dir: str = "outputs"
    target_pages: int = Field(default=1, ge=1, le=3)
    max_input_chars: int = Field(default=60000, ge=1000, le=300000)
    codex_timeout_seconds: int = Field(default=300, ge=30, le=1800)
    codex_model: str | None = None
    keep_recent_jobs: int = Field(default=20, ge=1, le=200)
    max_pending_jobs: int = Field(default=2, ge=1, le=10)
    enable_pdf: bool = True


class LoggingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: str = "INFO"
    file: str = "logs/resume-generator.log"


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server: ServerSettings = Field(default_factory=ServerSettings)
    generation: GenerationSettings = Field(default_factory=GenerationSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    def resolve_path(self, value: str | Path) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else WORKSPACE_ROOT / path

    @property
    def output_dir(self) -> Path:
        override = os.getenv("RESUME_OUTPUT_DIR")
        return self.resolve_path(override or self.generation.output_dir)

    @property
    def log_file(self) -> Path:
        return self.resolve_path(self.logging.file)


def load_settings(path: Path = CONFIG_PATH) -> AppSettings:
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            parsed = yaml.safe_load(handle) or {}
            if not isinstance(parsed, dict):
                raise ValueError("config.yaml root must be a mapping")
            raw = parsed
    settings = AppSettings.model_validate(raw)
    if port := os.getenv("RESUME_PORT"):
        settings.server.port = int(port)
    if os.getenv("RESUME_NO_BROWSER") == "1":
        settings.server.open_browser = False
    return settings
