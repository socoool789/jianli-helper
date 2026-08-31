from __future__ import annotations

from pathlib import Path
from threading import Event

from app.db.store import WorkbenchStore
from app.domain.models import TaskState
from app.workbench.task_manager import PersistentTaskManager, TaskOutcome


def test_task_manager_persists_success_and_progress(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "workbench.db")
    finished = Event()

    def operation(task_id: str, progress):
        assert task_id
        progress(55, "半程")
        finished.set()
        return TaskOutcome({"value": 42}, result_resource_id="answer")

    manager = PersistentTaskManager(store)
    try:
        task = manager.submit("test", "test", operation)
        assert finished.wait(3)
        # The operation can signal just before the terminal database write.
        for _ in range(100):
            current = store.get_ai_task(task.task_id)
            if current.state == TaskState.COMPLETED:
                break
        assert current.state == TaskState.COMPLETED
        assert current.progress == 100
        assert current.metadata["result"] == {"value": 42}
        assert current.result_resource_id == "answer"
    finally:
        manager.shutdown()
