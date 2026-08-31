from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol, runtime_checkable


JsonObject = dict[str, Any]
JsonSchema = Mapping[str, Any]


class AITaskType(str, Enum):
    PROFILE_IMPORT = "profile_import"
    JD_ANALYSIS = "jd_analysis"
    RESUME_STRATEGY = "resume_strategy"
    RESUME_GENERATION = "resume_generation"
    BLOCK_REWRITE = "block_rewrite"
    RESUME_REVIEW = "resume_review"


class AIErrorKind(str, Enum):
    EMPTY_OUTPUT = "empty_output"
    INVALID_JSON = "invalid_json"
    SCHEMA_MISMATCH = "schema_mismatch"
    TRANSIENT = "transient"
    AUTHENTICATION = "authentication"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    FACT_GUARD = "fact_guard"
    LOCKED = "locked"
    REVISION_CONFLICT = "revision_conflict"
    CONFIGURATION = "configuration"
    QUEUE_FULL = "queue_full"
    UNKNOWN = "unknown"


class AIProviderError(Exception):
    """Provider-neutral failure that never includes model output or user PII."""

    def __init__(
        self,
        kind: AIErrorKind,
        code: str,
        message: str,
        *,
        technical: str | None = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.kind = kind
        self.code = code
        self.message = message
        self.technical = technical


class AIWorkflowError(AIProviderError):
    """Deterministic workflow failure; these errors are never retried."""


@dataclass(frozen=True, slots=True)
class AIProviderStatus:
    provider_name: str
    available: bool
    authenticated: bool
    version: str | None = None


@dataclass(frozen=True, slots=True)
class AIRequest:
    request_id: str
    task_type: AITaskType
    attempt: int
    prompt: str
    output_schema: JsonSchema
    timeout_seconds: float

    def __post_init__(self) -> None:
        if not self.request_id.strip():
            raise ValueError("request_id must not be empty")
        if self.attempt < 1:
            raise ValueError("attempt must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True, slots=True)
class AIResult:
    request_id: str
    task_type: AITaskType
    payload: JsonObject
    provider_name: str
    attempt_count: int


@runtime_checkable
class AIProvider(Protocol):
    name: str

    def probe(self) -> AIProviderStatus: ...

    def generate_structured(self, request: AIRequest) -> Mapping[str, Any] | str | bytes: ...

    def cancel(self, request_id: str) -> None: ...

    def close(self) -> None: ...


__all__ = [
    "AIErrorKind",
    "AIProvider",
    "AIProviderError",
    "AIProviderStatus",
    "AIRequest",
    "AIResult",
    "AITaskType",
    "AIWorkflowError",
    "JsonObject",
    "JsonSchema",
]
