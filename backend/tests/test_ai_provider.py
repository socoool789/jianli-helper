from __future__ import annotations

import pytest

from app.ai.contracts import AIErrorKind, AIProviderError, AIRequest, AITaskType
from app.ai.providers.codex_cli import CodexCLIProvider
from app.errors import app_error


class Probe:
    version = "codex-test"


class LegacyRunner:
    def __init__(self, *, error=None) -> None:
        self.error = error
        self.calls = []
        self.cancelled = 0

    def probe(self):
        if self.error:
            raise self.error
        return Probe()

    def generate(self, prompt, schema, *, timeout_seconds=None):
        self.calls.append((prompt, schema, timeout_seconds))
        if self.error:
            raise self.error
        return {"ok": True}

    def cancel_all(self):
        self.cancelled += 1


def request() -> AIRequest:
    return AIRequest(
        request_id="req-1",
        task_type=AITaskType.JD_ANALYSIS,
        attempt=1,
        prompt="private",
        output_schema={"type": "object"},
        timeout_seconds=12,
    )


def test_codex_adapter_delegates_structured_request() -> None:
    runner = LegacyRunner()
    provider = CodexCLIProvider(runner=runner)

    assert provider.generate_structured(request()) == {"ok": True}
    assert runner.calls == [("private", {"type": "object"}, 12)]
    assert provider.probe().version == "codex-test"


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (app_error("CODEX_NOT_FOUND"), AIErrorKind.UNAVAILABLE),
        (app_error("CODEX_NOT_LOGGED_IN"), AIErrorKind.AUTHENTICATION),
        (app_error("CODEX_TIMEOUT"), AIErrorKind.TIMEOUT),
        (app_error("CODEX_EMPTY_OUTPUT"), AIErrorKind.EMPTY_OUTPUT),
        (app_error("CODEX_INVALID_JSON"), AIErrorKind.INVALID_JSON),
        (
            app_error("SCHEMA_VALIDATION_FAILED", technical="result-schema:path=$"),
            AIErrorKind.SCHEMA_MISMATCH,
        ),
        (
            app_error("SCHEMA_VALIDATION_FAILED", technical="invalid-output-schema:SchemaError"),
            AIErrorKind.CONFIGURATION,
        ),
        (
            app_error("CODEX_FAILED", technical="exec:returncode=1"),
            AIErrorKind.TRANSIENT,
        ),
        (
            app_error("CODEX_FAILED", technical="help:returncode=1"),
            AIErrorKind.UNAVAILABLE,
        ),
        (app_error("SERVICE_STOPPING"), AIErrorKind.CANCELLED),
        (app_error("FACT_GUARD_FAILED"), AIErrorKind.FACT_GUARD),
    ],
)
def test_codex_errors_are_mapped_to_provider_neutral_kinds(error, kind) -> None:
    provider = CodexCLIProvider(runner=LegacyRunner(error=error))

    with pytest.raises(AIProviderError) as caught:
        provider.generate_structured(request())

    assert caught.value.kind is kind
    assert "private" not in str(caught.value)


def test_single_concurrency_adapter_cancellation_uses_legacy_shutdown() -> None:
    runner = LegacyRunner()
    provider = CodexCLIProvider(runner=runner)

    provider.cancel("req-1")
    provider.close()

    assert runner.cancelled == 2
