from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from app.errors import AppError, app_error
from app.models import GenerationJob, GenerationRequest, JobState
from services.generation_service import GenerationService


LOGGER = logging.getLogger(__name__)


class JobManager:
    """In-memory single-worker queue for this private local tool."""

    def __init__(
        self,
        service: GenerationService,
        keep_recent: int = 20,
        max_pending_jobs: int = 2,
    ) -> None:
        if max_pending_jobs < 1:
            raise ValueError("max_pending_jobs must be positive")
        self.service = service
        self.keep_recent = keep_recent
        self.max_pending_jobs = max_pending_jobs
        self._jobs: dict[str, GenerationJob] = {}
        self._order: list[str] = []
        self._futures: dict[str, Future[None]] = {}
        self._lock = threading.RLock()
        self._accepting = True
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="resume-job")

    def submit(self, request: GenerationRequest) -> GenerationJob:
        with self._lock:
            if not self._accepting:
                raise app_error("SERVICE_STOPPING")
            active = sum(
                item.state not in {JobState.COMPLETED, JobState.FAILED}
                for item in self._jobs.values()
            )
            if active >= self.max_pending_jobs:
                raise app_error("QUEUE_FULL")
            job_id = uuid.uuid4().hex[:12]
            job = GenerationJob(job_id=job_id)
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._prune()
            future = self._executor.submit(self._run, job_id, request)
            self._futures[job_id] = future
            future.add_done_callback(
                lambda completed, current_job_id=job_id: self._future_done(
                    current_job_id, completed
                )
            )
        return self.get(job_id)

    def get(self, job_id: str) -> GenerationJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise app_error("JOB_NOT_FOUND")
            return job.model_copy(deep=True)

    def generated_path(self, job_id: str, kind: str) -> Path:
        job = self.get(job_id)
        value = job.docx_path if kind == "docx" else job.pdf_path if kind == "pdf" else None
        if not value:
            raise app_error("OPEN_FILE_FAILED", technical="requested job artifact does not exist")
        path = Path(value).resolve()
        expected_suffix = ".docx" if kind == "docx" else ".pdf"
        if (
            path not in [item.resolve() for item in job.existing_paths()]
            or path.suffix.casefold() != expected_suffix
            or not path.is_file()
            or path.is_symlink()
        ):
            raise app_error("OPEN_FILE_FAILED", technical="artifact path is not owned by job")
        return path

    def shutdown(self) -> None:
        with self._lock:
            if not self._accepting:
                return
            self._accepting = False
            pending = list(self._futures.items())
        cancel = getattr(self.service, "cancel", None)
        if callable(cancel):
            cancel()
        for job_id, future in pending:
            if future.cancel():
                self._mark_cancelled(job_id)
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _run(self, job_id: str, request: GenerationRequest) -> None:
        try:
            result = self.service.generate(
                request,
                lambda state, progress, message: self._update(
                    job_id,
                    state=state,
                    progress=progress,
                    status_message=message,
                ),
            )
            self._update(
                job_id,
                state=JobState.COMPLETED,
                progress=100,
                status_message="生成完成",
                docx_path=str(result.docx_path),
                pdf_path=str(result.pdf_path) if result.pdf_path else None,
                warnings=list(result.warnings),
                finished_at=datetime.now(timezone.utc),
            )
        except AppError as exc:
            LOGGER.warning("Job %s failed with %s", job_id, exc.code)
            self._update(
                job_id,
                state=JobState.FAILED,
                status_message="生成失败",
                error=exc.as_dict(),
                finished_at=datetime.now(timezone.utc),
            )
        except Exception as exc:
            LOGGER.error("Job %s failed unexpectedly (%s)", job_id, type(exc).__name__)
            safe_error = app_error("INTERNAL_ERROR", technical=type(exc).__name__)
            self._update(
                job_id,
                state=JobState.FAILED,
                status_message="生成失败",
                error=safe_error.as_dict(),
                finished_at=datetime.now(timezone.utc),
            )

    def _update(self, job_id: str, **changes) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in changes.items():
                setattr(job, key, value)

    def _future_done(self, job_id: str, future: Future[None]) -> None:
        with self._lock:
            self._futures.pop(job_id, None)
        if future.cancelled():
            self._mark_cancelled(job_id)

    def _mark_cancelled(self, job_id: str) -> None:
        safe_error = app_error("SERVICE_STOPPING")
        self._update(
            job_id,
            state=JobState.FAILED,
            status_message="生成已取消",
            error=safe_error.as_dict(),
            finished_at=datetime.now(timezone.utc),
        )

    def _prune(self) -> None:
        while len(self._order) > self.keep_recent:
            removable = next(
                (
                    item
                    for item in self._order
                    if self._jobs[item].state in {JobState.COMPLETED, JobState.FAILED}
                ),
                None,
            )
            if removable is None:
                return
            self._order.remove(removable)
            self._jobs.pop(removable, None)
