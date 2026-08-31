from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.ai.contracts import (
    AIErrorKind,
    AIProviderError,
    AIProviderStatus,
    AIRequest,
)
from app.errors import AppError
from services.codex_runner import CodexRunner


class CodexCLIProvider:
    """Provider adapter around the already hardened local Codex runner."""

    name = "codex_cli"

    def __init__(self, runner: CodexRunner | None = None, **runner_options: Any) -> None:
        self.runner = runner or CodexRunner(**runner_options)

    def probe(self) -> AIProviderStatus:
        try:
            probe = self.runner.probe()
        except AppError as exc:
            raise self._translate(exc) from None
        return AIProviderStatus(
            provider_name=self.name,
            available=True,
            authenticated=True,
            version=probe.version,
        )

    def generate_structured(self, request: AIRequest) -> Mapping[str, Any]:
        try:
            return self.runner.generate(
                request.prompt,
                request.output_schema,
                timeout_seconds=request.timeout_seconds,
            )
        except AppError as exc:
            raise self._translate(exc) from None

    def cancel(self, request_id: str) -> None:
        # StructuredAIExecutor defaults to one concurrent Codex request, making
        # the legacy runner's whole-runner cancellation request-safe for now.
        del request_id
        self.runner.cancel_all()

    def close(self) -> None:
        self.runner.cancel_all()

    @staticmethod
    def _translate(exc: AppError) -> AIProviderError:
        technical = exc.technical
        if exc.code == "CODEX_NOT_FOUND":
            kind, code = AIErrorKind.UNAVAILABLE, "AI_PROVIDER_UNAVAILABLE"
        elif exc.code == "CODEX_NOT_LOGGED_IN":
            kind, code = AIErrorKind.AUTHENTICATION, "AI_AUTH_REQUIRED"
        elif exc.code == "CODEX_TIMEOUT":
            kind, code = AIErrorKind.TIMEOUT, "AI_TIMEOUT"
        elif exc.code == "CODEX_EMPTY_OUTPUT":
            kind, code = AIErrorKind.EMPTY_OUTPUT, "AI_EMPTY_OUTPUT"
        elif exc.code == "CODEX_INVALID_JSON":
            kind, code = AIErrorKind.INVALID_JSON, "AI_INVALID_JSON"
        elif exc.code == "SCHEMA_VALIDATION_FAILED":
            if technical and technical.startswith("result-schema:"):
                kind, code = AIErrorKind.SCHEMA_MISMATCH, "AI_SCHEMA_MISMATCH"
            else:
                kind, code = AIErrorKind.CONFIGURATION, "AI_SCHEMA_INVALID"
        elif exc.code == "CODEX_FAILED" and technical and technical.startswith("exec:returncode="):
            kind, code = AIErrorKind.TRANSIENT, "AI_TRANSIENT_FAILURE"
        elif exc.code == "SERVICE_STOPPING":
            kind, code = AIErrorKind.CANCELLED, "AI_CANCELLED"
        elif exc.code == "FACT_GUARD_FAILED":
            kind, code = AIErrorKind.FACT_GUARD, "AI_FACT_GUARD_FAILED"
        else:
            kind, code = AIErrorKind.UNAVAILABLE, "AI_PROVIDER_FAILED"
        return AIProviderError(kind, code, exc.message, technical=technical)


__all__ = ["CodexCLIProvider"]
