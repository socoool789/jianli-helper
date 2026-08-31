from __future__ import annotations

import threading
from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any

from app.ai.contracts import AIErrorKind, AIProviderStatus, AIRequest


class FakeProvider:
    """Scriptable provider used by unit and integration tests."""

    name = "fake"

    def __init__(self, responses: Iterable[Any] = ()) -> None:
        self._responses = deque(responses)
        self._lock = threading.Lock()
        self.calls: list[AIRequest] = []
        self.cancelled_request_ids: list[str] = []
        self.closed = False

    def probe(self) -> AIProviderStatus:
        return AIProviderStatus(self.name, True, True, "fake-1.0")

    def generate_structured(self, request: AIRequest) -> Mapping[str, Any] | str | bytes:
        with self._lock:
            self.calls.append(request)
            if not self._responses:
                raise RuntimeError("FakeProvider has no queued response")
            response = self._responses.popleft()
        if isinstance(response, BaseException):
            raise response
        if callable(response):
            response = response(request)
        return response

    def cancel(self, request_id: str) -> None:
        self.cancelled_request_ids.append(request_id)

    def close(self) -> None:
        self.closed = True


def provider_error(kind: AIErrorKind) -> Exception:
    from app.ai.contracts import AIProviderError

    return AIProviderError(kind, f"TEST_{kind.value.upper()}", "测试错误。")


__all__ = ["FakeProvider", "provider_error"]
