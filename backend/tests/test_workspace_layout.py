from __future__ import annotations

from app.config import (
    AI_ROOT,
    BACKEND_ROOT,
    DATA_ROOT,
    FRONTEND_DIST,
    TEMPLATE_ROOT,
    WORKSPACE_ROOT,
    load_settings,
)


def test_runtime_paths_follow_physical_workspace_boundaries() -> None:
    assert BACKEND_ROOT.parent == WORKSPACE_ROOT
    assert AI_ROOT == WORKSPACE_ROOT / "ai"
    assert DATA_ROOT == WORKSPACE_ROOT / "data"
    assert FRONTEND_DIST == WORKSPACE_ROOT / "frontend" / "dist"
    assert TEMPLATE_ROOT == BACKEND_ROOT / "templates"
    assert load_settings().output_dir == WORKSPACE_ROOT / "outputs"
    assert load_settings().log_file == WORKSPACE_ROOT / "logs" / "resume-generator.log"
