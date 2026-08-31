from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest

from app.errors import AppError, app_error
from app.logging_config import SensitiveDataFilter
from app.models import GenerationRequest
from renderers.docx_renderer import DocxRenderer
from services.job_manager import JobManager
from tests.conftest import RAW_EXPERIENCE


def test_missing_and_corrupt_template_are_actionable(tmp_path: Path) -> None:
    with pytest.raises(AppError) as missing:
        DocxRenderer(tmp_path / "missing.docx").validate_template()
    assert missing.value.code == "TEMPLATE_INVALID"

    corrupt = tmp_path / "corrupt.docx"
    corrupt.write_bytes(b"not a docx package")
    with pytest.raises(AppError) as invalid:
        DocxRenderer(corrupt).validate_template()
    assert invalid.value.code == "TEMPLATE_INVALID"


class PrivateFailureService:
    def generate(self, request, status):
        del request, status
        raise app_error(
            "CODEX_FAILED",
            technical="13800000001 liming@example.com 完整私人经历不应进入日志",
        )


def test_job_log_does_not_include_technical_pii(tmp_path: Path) -> None:
    log_path = tmp_path / "privacy.log"
    logger = logging.getLogger("services.job_manager")
    previous_handlers = list(logger.handlers)
    previous_propagate = logger.propagate
    previous_level = logger.level
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.addFilter(SensitiveDataFilter())
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    manager = JobManager(PrivateFailureService(), max_pending_jobs=1)  # type: ignore[arg-type]
    try:
        job = manager.submit(
            GenerationRequest(jd="JD", experience_text=RAW_EXPERIENCE)
        )
        deadline = time.monotonic() + 2
        while manager.get(job.job_id).error is None and time.monotonic() < deadline:
            time.sleep(0.02)
        handler.flush()
        log_text = log_path.read_text(encoding="utf-8")
        assert "CODEX_FAILED" in log_text
        assert "13800000001" not in log_text
        assert "liming@example.com" not in log_text
        assert "完整私人经历" not in log_text
        assert RAW_EXPERIENCE.strip() not in log_text
    finally:
        manager.shutdown()
        handler.close()
        logger.handlers = previous_handlers
        logger.propagate = previous_propagate
        logger.setLevel(previous_level)
