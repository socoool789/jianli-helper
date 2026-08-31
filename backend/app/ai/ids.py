from __future__ import annotations

import re
import uuid
from typing import Protocol


_PREFIX = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class IdFactory(Protocol):
    def new(self, prefix: str) -> str: ...


class UUIDIdFactory:
    """Create persistent IDs in backend code, never in model output."""

    def new(self, prefix: str) -> str:
        if not _PREFIX.fullmatch(prefix):
            raise ValueError("invalid id prefix")
        return f"{prefix}_{uuid.uuid4().hex}"


class SequenceIdFactory:
    """Deterministic ID factory intended for tests and import fixtures."""

    def __init__(self) -> None:
        self._next = 1

    def new(self, prefix: str) -> str:
        if not _PREFIX.fullmatch(prefix):
            raise ValueError("invalid id prefix")
        value = f"{prefix}_{self._next:04d}"
        self._next += 1
        return value


__all__ = ["IdFactory", "SequenceIdFactory", "UUIDIdFactory"]
