from __future__ import annotations


class StoreError(Exception):
    """Base class for deterministic persistence failures."""


class RecordNotFoundError(StoreError):
    def __init__(self, entity: str, record_id: str) -> None:
        self.entity = entity
        self.record_id = record_id
        super().__init__(f"{entity} not found: {record_id}")


class RevisionConflictError(StoreError):
    def __init__(
        self,
        entity: str,
        record_id: str,
        expected_revision: int,
        actual_revision: int,
    ) -> None:
        self.entity = entity
        self.record_id = record_id
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        super().__init__(
            f"{entity} revision conflict for {record_id}: "
            f"expected {expected_revision}, actual {actual_revision}"
        )


class LockedRecordError(StoreError):
    def __init__(self, entity: str, record_id: str) -> None:
        self.entity = entity
        self.record_id = record_id
        super().__init__(f"{entity} is locked: {record_id}")


class InvalidStateTransitionError(StoreError):
    def __init__(self, entity: str, record_id: str, source: str, target: str) -> None:
        self.entity = entity
        self.record_id = record_id
        self.source = source
        self.target = target
        super().__init__(f"invalid {entity} transition for {record_id}: {source} -> {target}")


class SchemaVersionError(StoreError):
    pass


__all__ = [
    "InvalidStateTransitionError",
    "LockedRecordError",
    "RecordNotFoundError",
    "RevisionConflictError",
    "SchemaVersionError",
    "StoreError",
]
