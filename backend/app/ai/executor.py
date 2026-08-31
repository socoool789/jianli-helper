from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from jsonschema import exceptions as jsonschema_exceptions
from jsonschema import validators

from app.ai.contracts import (
    AIErrorKind,
    AIProvider,
    AIProviderError,
    AIRequest,
    AIResult,
    AITaskType,
    JsonSchema,
)


_RETRYABLE = {
    AIErrorKind.EMPTY_OUTPUT,
    AIErrorKind.INVALID_JSON,
    AIErrorKind.SCHEMA_MISMATCH,
    AIErrorKind.TRANSIENT,
}


class StructuredAIExecutor:
    """Execute schema-constrained calls with one safe, stateless retry.

    Every attempt receives the exact same prompt and request id. Previous model
    output is never appended to a retry, so a retry cannot become an implicit
    conversation or carry malformed content into the next attempt.
    """

    def __init__(
        self,
        provider: AIProvider,
        *,
        timeout_seconds: float = 300,
        max_attempts: int = 2,
        max_concurrency: int = 1,
        retry_delay_seconds: float = 0.1,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_attempts not in {1, 2}:
            raise ValueError("max_attempts must be 1 or 2")
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be positive")
        if retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds must not be negative")
        self.provider = provider
        self.timeout_seconds = float(timeout_seconds)
        self.max_attempts = max_attempts
        self.retry_delay_seconds = float(retry_delay_seconds)
        self._sleeper = sleeper
        self._slots = threading.BoundedSemaphore(max_concurrency)

    def execute(
        self,
        task_type: AITaskType,
        prompt: str,
        output_schema: JsonSchema,
        *,
        request_id: str | None = None,
        timeout_seconds: float | None = None,
    ) -> AIResult:
        validator = self._build_validator(output_schema)
        effective_timeout = self.timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        if effective_timeout <= 0:
            raise ValueError("timeout_seconds must be positive")
        stable_request_id = request_id or uuid.uuid4().hex
        started = time.monotonic()

        if not self._slots.acquire(timeout=effective_timeout):
            raise AIProviderError(
                AIErrorKind.QUEUE_FULL,
                "AI_QUEUE_FULL",
                "AI 工作队列繁忙。",
                technical="executor-slot-timeout",
            )
        try:
            last_error: AIProviderError | None = None
            for attempt in range(1, self.max_attempts + 1):
                remaining = effective_timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise AIProviderError(
                        AIErrorKind.TIMEOUT,
                        "AI_TIMEOUT",
                        "AI 处理超时。",
                        technical="total-deadline-exceeded",
                    ) from None
                request = AIRequest(
                    request_id=stable_request_id,
                    task_type=task_type,
                    attempt=attempt,
                    prompt=prompt,
                    output_schema=copy.deepcopy(dict(output_schema)),
                    timeout_seconds=remaining,
                )
                try:
                    raw = self.provider.generate_structured(request)
                    payload = self._coerce_payload(raw)
                    self._validate_payload(payload, validator)
                    return AIResult(
                        request_id=stable_request_id,
                        task_type=task_type,
                        payload=copy.deepcopy(payload),
                        provider_name=self.provider.name,
                        attempt_count=attempt,
                    )
                except AIProviderError as exc:
                    last_error = exc
                    if exc.kind not in _RETRYABLE or attempt >= self.max_attempts:
                        raise
                    if self.retry_delay_seconds:
                        self._sleeper(self.retry_delay_seconds)
                except Exception as exc:
                    raise AIProviderError(
                        AIErrorKind.UNKNOWN,
                        "AI_PROVIDER_FAILED",
                        "AI Provider 发生未预期错误。",
                        technical=type(exc).__name__,
                    ) from None
            assert last_error is not None
            raise last_error
        finally:
            self._slots.release()

    def cancel(self, request_id: str) -> None:
        self.provider.cancel(request_id)

    def close(self) -> None:
        self.provider.close()

    @staticmethod
    def _build_validator(output_schema: JsonSchema) -> Any:
        try:
            validator_class = validators.validator_for(output_schema)
            validator_class.check_schema(output_schema)
            return validator_class(output_schema)
        except (jsonschema_exceptions.SchemaError, TypeError, ValueError) as exc:
            raise AIProviderError(
                AIErrorKind.CONFIGURATION,
                "AI_SCHEMA_INVALID",
                "AI 输出 Schema 配置无效。",
                technical=type(exc).__name__,
            ) from None

    @staticmethod
    def _coerce_payload(raw: Mapping[str, Any] | str | bytes) -> dict[str, Any]:
        if isinstance(raw, Mapping):
            return dict(raw)
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise AIProviderError(
                    AIErrorKind.INVALID_JSON,
                    "AI_INVALID_JSON",
                    "AI 返回的数据格式无效。",
                    technical="invalid-encoding",
                ) from None
        if isinstance(raw, str):
            if not raw.strip():
                raise AIProviderError(
                    AIErrorKind.EMPTY_OUTPUT,
                    "AI_EMPTY_OUTPUT",
                    "AI 没有返回结果。",
                    technical="empty-string",
                )
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise AIProviderError(
                    AIErrorKind.INVALID_JSON,
                    "AI_INVALID_JSON",
                    "AI 返回的数据格式无效。",
                    technical=type(exc).__name__,
                ) from None
            if isinstance(payload, dict):
                return payload
        raise AIProviderError(
            AIErrorKind.SCHEMA_MISMATCH,
            "AI_SCHEMA_MISMATCH",
            "AI 返回的数据结构不符合要求。",
            technical="root-not-object",
        )

    @staticmethod
    def _validate_payload(payload: dict[str, Any], validator: Any) -> None:
        error = next(validator.iter_errors(payload), None)
        if error is None:
            return
        path = ".".join(str(part) for part in error.path) or "$"
        raise AIProviderError(
            AIErrorKind.SCHEMA_MISMATCH,
            "AI_SCHEMA_MISMATCH",
            "AI 返回的数据结构不符合要求。",
            technical=f"validator={error.validator};path={path}",
        )


__all__ = ["StructuredAIExecutor"]
