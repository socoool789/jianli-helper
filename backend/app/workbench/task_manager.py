from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from app.ai.contracts import AIProviderError
from app.db.store import WorkbenchStore
from app.domain.models import AITaskRecord, TaskState
from app.errors import AppError, app_error


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TaskOutcome:
    result: Mapping[str, Any]
    result_resource_id: str | None = None


ProgressCallback = Callable[[int, str], None]
TaskOperation = Callable[[str, ProgressCallback], TaskOutcome | Mapping[str, Any]]


class PersistentTaskManager:
    """Small local executor whose user-visible state survives page refreshes."""

    def __init__(
        self,
        store: WorkbenchStore,
        *,
        max_pending: int = 2,
        max_workers: int = 1,
    ) -> None:
        if max_pending < 1 or max_workers < 1:
            raise ValueError("task limits must be positive")
        self.store = store
        self.max_pending = max_pending
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="resume-task")
        self._lock = threading.RLock()
        self._accepting = True
        self._futures: dict[str, Future[None]] = {}
        self.store.mark_interrupted_ai_tasks()

    def submit(
        self,
        task_type: str,
        resource_type: str,
        operation: TaskOperation,
        *,
        resource_id: str | None = None,
        base_revision: int | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> AITaskRecord:
        with self._lock:
            if not self._accepting:
                raise app_error("SERVICE_STOPPING")
            active = self.store.list_ai_tasks(
                states=(TaskState.QUEUED, TaskState.RUNNING),
                limit=self.max_pending + 1,
            )
            if len(active) >= self.max_pending:
                raise app_error("TASK_QUEUE_FULL")
            task = self.store.create_ai_task(
                task_type,
                resource_type,
                resource_id=resource_id,
                base_revision=base_revision,
                metadata={"message": "等待执行", **dict(metadata or {})},
            )
            future = self._executor.submit(self._run, task.task_id, operation)
            self._futures[task.task_id] = future
            future.add_done_callback(lambda done, task_id=task.task_id: self._finish_future(task_id, done))
            return task

    def get(self, task_id: str) -> AITaskRecord:
        return self.store.get_ai_task(task_id)

    def shutdown(self) -> None:
        with self._lock:
            if not self._accepting:
                return
            self._accepting = False
            futures = list(self._futures.items())
        for task_id, future in futures:
            if future.cancel():
                self._set_terminal(task_id, TaskState.CANCELLED, "SERVICE_STOPPING")
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _run(self, task_id: str, operation: TaskOperation) -> None:
        running = self._transition(task_id, state=TaskState.RUNNING, progress=5, message="正在处理")

        def progress(value: int, message: str) -> None:
            nonlocal running
            bounded = max(running.progress, min(95, int(value)))
            running = self.store.update_ai_task(
                task_id,
                expected_revision=running.revision,
                progress=bounded,
                metadata={**running.metadata, "message": message},
            )

        try:
            raw_outcome = operation(task_id, progress)
            outcome = (
                raw_outcome
                if isinstance(raw_outcome, TaskOutcome)
                else TaskOutcome(result=dict(raw_outcome))
            )
            running = self.store.get_ai_task(task_id)
            self.store.update_ai_task(
                task_id,
                expected_revision=running.revision,
                state=TaskState.COMPLETED,
                progress=100,
                metadata={**running.metadata, "message": "处理完成", "result": dict(outcome.result)},
                result_resource_id=outcome.result_resource_id,
            )
        except AppError as exc:
            self._fail(task_id, exc.code, exc.message, exc.action)
        except AIProviderError as exc:
            action = "请检查本机 Codex CLI 登录状态、网络或输入内容后重试。"
            self._fail(task_id, exc.code, exc.message, action)
        except Exception as exc:
            LOGGER.exception("Workbench task %s failed (%s)", task_id, type(exc).__name__)
            safe = app_error("INTERNAL_ERROR", technical=type(exc).__name__)
            self._fail(task_id, safe.code, safe.message, safe.action)

    def _transition(
        self,
        task_id: str,
        *,
        state: TaskState,
        progress: int,
        message: str,
    ) -> AITaskRecord:
        current = self.store.get_ai_task(task_id)
        return self.store.update_ai_task(
            task_id,
            expected_revision=current.revision,
            state=state,
            progress=progress,
            metadata={**current.metadata, "message": message},
        )

    def _fail(self, task_id: str, code: str, message: str, action: str) -> None:
        current = self.store.get_ai_task(task_id)
        if current.state not in {TaskState.QUEUED, TaskState.RUNNING}:
            return
        self.store.update_ai_task(
            task_id,
            expected_revision=current.revision,
            state=TaskState.FAILED,
            metadata={
                **current.metadata,
                "message": "处理失败",
                "error_message": message,
                "error_action": action,
            },
            error_code=code,
        )

    def _set_terminal(self, task_id: str, state: TaskState, error_code: str) -> None:
        current = self.store.get_ai_task(task_id)
        if current.state not in {TaskState.QUEUED, TaskState.RUNNING}:
            return
        self.store.update_ai_task(
            task_id,
            expected_revision=current.revision,
            state=state,
            metadata={**current.metadata, "message": "任务已取消"},
            error_code=error_code,
        )

    def _finish_future(self, task_id: str, future: Future[None]) -> None:
        with self._lock:
            self._futures.pop(task_id, None)
        if future.cancelled():
            self._set_terminal(task_id, TaskState.CANCELLED, "SERVICE_STOPPING")


__all__ = ["PersistentTaskManager", "TaskOutcome"]
