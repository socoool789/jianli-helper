from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.ai.contracts import AIResult, AITaskType
from app.ai.executor import StructuredAIExecutor
from app.ai.ids import IdFactory, UUIDIdFactory
from app.ai.prompt_repository import AIPromptRepository


@dataclass(frozen=True, slots=True)
class WorkflowResult:
    request_id: str
    entity_id: str
    payload: dict[str, Any]
    attempt_count: int


class BaseAIWorkflow:
    def __init__(
        self,
        executor: StructuredAIExecutor,
        *,
        prompts: AIPromptRepository | None = None,
        ids: IdFactory | None = None,
    ) -> None:
        self.executor = executor
        self.prompts = prompts or AIPromptRepository()
        self.ids = ids or UUIDIdFactory()

    def _run(
        self,
        task_type: AITaskType,
        variables: dict[str, Any],
        *,
        request_id: str | None = None,
    ) -> AIResult:
        bundle = self.prompts.bundle(task_type, variables)
        return self.executor.execute(
            task_type,
            bundle.prompt,
            bundle.schema,
            request_id=request_id,
        )


__all__ = ["BaseAIWorkflow", "WorkflowResult"]
