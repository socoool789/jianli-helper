from __future__ import annotations

import pytest

from app.ai.contracts import AIErrorKind, AIProviderError, AITaskType
from app.ai.executor import StructuredAIExecutor
from app.ai.testing import FakeProvider, provider_error


SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


def executor(provider: FakeProvider, *, attempts: int = 2) -> StructuredAIExecutor:
    return StructuredAIExecutor(
        provider,
        max_attempts=attempts,
        retry_delay_seconds=0,
    )


@pytest.mark.parametrize(
    "first",
    [
        "",
        "{not-json",
        {"wrong": True},
        provider_error(AIErrorKind.TRANSIENT),
    ],
)
def test_only_safe_output_and_transient_failures_retry_once(first) -> None:
    provider = FakeProvider([first, {"ok": True}])

    result = executor(provider).execute(
        AITaskType.JD_ANALYSIS,
        "private prompt",
        SCHEMA,
        request_id="request-fixed",
    )

    assert result.payload == {"ok": True}
    assert result.attempt_count == 2
    assert [call.request_id for call in provider.calls] == ["request-fixed", "request-fixed"]
    assert [call.attempt for call in provider.calls] == [1, 2]
    assert [call.prompt for call in provider.calls] == ["private prompt", "private prompt"]


@pytest.mark.parametrize(
    "kind",
    [
        AIErrorKind.AUTHENTICATION,
        AIErrorKind.FACT_GUARD,
        AIErrorKind.LOCKED,
        AIErrorKind.REVISION_CONFLICT,
        AIErrorKind.TIMEOUT,
        AIErrorKind.CANCELLED,
        AIErrorKind.CONFIGURATION,
        AIErrorKind.UNAVAILABLE,
    ],
)
def test_auth_fact_lock_revision_and_other_terminal_errors_do_not_retry(kind) -> None:
    provider = FakeProvider([provider_error(kind), {"ok": True}])

    with pytest.raises(AIProviderError) as caught:
        executor(provider).execute(AITaskType.JD_ANALYSIS, "prompt", SCHEMA)

    assert caught.value.kind is kind
    assert len(provider.calls) == 1


def test_invalid_schema_fails_before_provider_call() -> None:
    provider = FakeProvider([{"ok": True}])

    with pytest.raises(AIProviderError) as caught:
        executor(provider).execute(
            AITaskType.JD_ANALYSIS,
            "prompt",
            {"type": 123},
        )

    assert caught.value.kind is AIErrorKind.CONFIGURATION
    assert provider.calls == []


def test_cancel_and_close_are_delegated_without_prompt_data() -> None:
    provider = FakeProvider()
    service = executor(provider)

    service.cancel("request-1")
    service.close()

    assert provider.cancelled_request_ids == ["request-1"]
    assert provider.closed is True
