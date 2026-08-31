from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DomainRecord(BaseModel):
    """Immutable representation of one persisted workbench record."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class MaterialType(str, Enum):
    EDUCATION = "education"
    WORK = "work"
    PROJECT = "project"
    SKILL = "skill"
    ACHIEVEMENT = "achievement"
    RESPONSIBILITY = "responsibility"
    TECHNOLOGY = "technology"
    OTHER = "other"


class StrategyState(str, Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    STALE = "stale"


class TaskState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    STALE = "stale"


class ArtifactKind(str, Enum):
    DOCX = "docx"
    PDF = "pdf"
    PREVIEW = "preview"


class CandidateProfileRecord(DomainRecord):
    profile_id: str
    basic_info: dict[str, Any]
    raw_source_text: str | None = None
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class MaterialRecord(DomainRecord):
    material_id: str
    profile_id: str
    material_type: MaterialType
    title: str
    payload: dict[str, Any]
    enabled: bool
    order_index: int
    revision: int = Field(ge=1)
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TargetJobRecord(DomainRecord):
    target_job_id: str
    profile_id: str
    company: str | None = None
    role: str | None = None
    jd_text: str
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class JobAnalysisRecord(DomainRecord):
    analysis_id: str
    target_job_id: str
    profile_revision: int = Field(ge=1)
    target_job_revision: int = Field(ge=1)
    payload: dict[str, Any]
    stale: bool
    created_at: datetime


class ResumeStrategyRecord(DomainRecord):
    strategy_id: str
    target_job_id: str
    analysis_id: str
    state: StrategyState
    payload: dict[str, Any]
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ResumeRecord(DomainRecord):
    resume_id: str
    profile_id: str
    target_job_id: str
    strategy_id: str | None = None
    title: str
    target_pages: int = Field(ge=1, le=3)
    section_order: list[str]
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ResumeSectionRecord(DomainRecord):
    section_id: str
    resume_id: str
    section_type: str
    title: str
    order_index: int
    visible: bool
    locked: bool
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ResumeBlockRecord(DomainRecord):
    block_id: str
    resume_id: str
    section_id: str
    parent_block_id: str | None = None
    block_type: str
    content: dict[str, Any]
    order_index: int
    locked: bool
    source_material_ids: list[str]
    source_fact_ids: list[str]
    source_evidence_ids: list[str]
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ResumeVersionRecord(DomainRecord):
    version_id: str
    resume_id: str
    version_no: int = Field(ge=1)
    label: str
    snapshot: dict[str, Any]
    created_at: datetime


class AITaskRecord(DomainRecord):
    task_id: str
    task_type: str
    resource_type: str
    resource_id: str | None = None
    base_revision: int | None = Field(default=None, ge=1)
    state: TaskState
    progress: int = Field(ge=0, le=100)
    attempt_count: int = Field(ge=0)
    metadata: dict[str, Any]
    result_resource_id: str | None = None
    error_code: str | None = None
    revision: int = Field(ge=1)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime


class AIArtifactRecord(DomainRecord):
    artifact_id: str
    resume_id: str
    version_id: str | None = None
    kind: ArtifactKind
    path: str
    page_count: int | None = Field(default=None, ge=1)
    checksum_sha256: str | None = None
    created_at: datetime
