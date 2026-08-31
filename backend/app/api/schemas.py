from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BasicInfoPayload(ApiModel):
    name: str = ""
    phone: str = ""
    email: str = ""
    location: str = ""
    links: list[dict[str, str]] = Field(default_factory=list)


class ProfileUpdate(ApiModel):
    basic_info: BasicInfoPayload
    raw_text: str = ""
    expected_revision: int | None = Field(default=None, ge=0)


class ProfileImportRequest(ApiModel):
    text: str = Field(min_length=1, max_length=60_000)

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class MaterialCreate(ApiModel):
    kind: Literal["education", "experience", "project", "skill", "achievement", "other"]
    title: str = ""
    subtitle: str = ""
    organization: str = ""
    role: str = ""
    start_date: str = ""
    end_date: str = ""
    location: str = ""
    content: str = Field(min_length=1)
    technologies: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    responsibility_level: Literal[
        "assisted", "participated", "contributed", "owned", "led", "unspecified"
    ] = "unspecified"
    emphasize: list[str] = Field(default_factory=list)
    selected: bool = True
    locked: bool = False
    sort_order: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class MaterialUpdate(ApiModel):
    expected_revision: int = Field(ge=0)
    kind: Literal["education", "experience", "project", "skill", "achievement", "other"] | None = None
    title: str | None = None
    subtitle: str | None = None
    organization: str | None = None
    role: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    location: str | None = None
    content: str | None = None
    technologies: list[str] | None = None
    metrics: list[str] | None = None
    responsibility_level: Literal[
        "assisted", "participated", "contributed", "owned", "led", "unspecified"
    ] | None = None
    emphasize: list[str] | None = None
    selected: bool | None = None
    locked: bool | None = None
    sort_order: int | None = None
    metadata: dict[str, Any] | None = None


class TargetJobCreate(ApiModel):
    title: str = ""
    company: str = ""
    jd_text: str = Field(min_length=1, max_length=60_000)


class TargetJobUpdate(ApiModel):
    expected_revision: int = Field(ge=0)
    title: str | None = None
    company: str | None = None
    jd_text: str | None = Field(default=None, min_length=1, max_length=60_000)


class StrategyUpdate(ApiModel):
    expected_revision: int = Field(ge=0)
    content: dict[str, Any]


class ResumeGenerateRequest(ApiModel):
    title: str = ""
    target_pages: int = Field(default=1, ge=1, le=3)
    preserve_locked_from_resume_id: str | None = None


class SectionUpdate(ApiModel):
    expected_revision: int = Field(ge=0)
    title: str | None = None
    title_en: str | None = None
    visible: bool | None = None
    locked: bool | None = None
    position: int | None = None


class BlockUpdate(ApiModel):
    expected_revision: int = Field(ge=0)
    content: str | None = None
    heading: str | None = None
    subheading: str | None = None
    date_range: str | None = None
    location: str | None = None
    visible: bool | None = None
    locked: bool | None = None
    position: int | None = None


class BlockRewriteRequest(ApiModel):
    instruction: Literal[
        "rewrite", "concise", "detailed", "technical", "business", "results", "alternative"
    ] = "rewrite"
    custom_instruction: str = Field(default="", max_length=1_000)
    expected_revision: int = Field(ge=0)


class ProposalAcceptRequest(ApiModel):
    expected_revision: int = Field(ge=0)


class VersionCreate(ApiModel):
    name: str = Field(default="", max_length=100)


class VersionRestore(ApiModel):
    expected_revision: int | None = Field(default=None, ge=0)


class ExportRequest(ApiModel):
    format: Literal["docx", "pdf", "both"] = "both"


class OutputSettingsUpdate(ApiModel):
    output_dir: str


class TaskEnvelope(ApiModel):
    task_id: str
    status: Literal["queued", "running", "completed", "failed"]

