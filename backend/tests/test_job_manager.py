from __future__ import annotations

import threading
import time

import pytest

from app.errors import AppError, app_error
from app.models import GenerationRequest, JobState
from services.job_manager import JobManager


class BlockingService:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancelled = threading.Event()

    def generate(self, request, status):
        del request
        status(JobState.NORMALIZING, 10, "blocked test")
        self.started.set()
        self.release.wait(timeout=5)
        if self.cancelled.is_set():
            raise app_error("SERVICE_STOPPING")
        raise app_error("CODEX_FAILED")

    def cancel(self) -> None:
        self.cancelled.set()
        self.release.set()


def request() -> GenerationRequest:
    return GenerationRequest(jd="JD", experience_text="private experience")


def test_queue_is_bounded_and_shutdown_cancels_pending_jobs() -> None:
    service = BlockingService()
    manager = JobManager(service, keep_recent=20, max_pending_jobs=2)  # type: ignore[arg-type]
    first = manager.submit(request())
    assert service.started.wait(timeout=2)
    second = manager.submit(request())

    with pytest.raises(AppError) as caught:
        manager.submit(request())
    assert caught.value.code == "QUEUE_FULL"

    manager.shutdown()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        states = {manager.get(first.job_id).state, manager.get(second.job_id).state}
        if states == {JobState.FAILED}:
            break
        time.sleep(0.02)
    assert manager.get(first.job_id).state == JobState.FAILED
    assert manager.get(second.job_id).state == JobState.FAILED
    assert manager.get(second.job_id).error["code"] == "SERVICE_STOPPING"

    with pytest.raises(AppError) as stopped:
        manager.submit(request())
    assert stopped.value.code == "SERVICE_STOPPING"
