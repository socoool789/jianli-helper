from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


ResponsibilityLevel = Literal[
    "assisted", "participated", "contributed", "owned", "led", "unspecified"
]


class FactValue(StrictModel):
    value: str | None
    evidence_ids: list[str]


class LinkFact(StrictModel):
    label: str
    value: str
    evidence_ids: list[str]


class BasicInfo(StrictModel):
    name: FactValue
    phone: FactValue
    email: FactValue
    location: FactValue
    links: list[LinkFact]


class ProfileFact(StrictModel):
    fact_id: str
    text: str
    responsibility_level: ResponsibilityLevel
    technology_skill_ids: list[str]
    quantitative_values: list[str]
    evidence_ids: list[str]


class EducationEntry(StrictModel):
    education_id: str
    school: FactValue
    degree: FactValue
    major: FactValue
    start_date: FactValue
    end_date: FactValue
    location: FactValue
    details: list[ProfileFact]


class ExperienceEntry(StrictModel):
    experience_id: str
    employment_type: Literal["work", "internship", "other"]
    company: FactValue
    role: FactValue
    start_date: FactValue
    end_date: FactValue
    location: FactValue
    responsibility_level: ResponsibilityLevel
    responsibility_evidence_ids: list[str]
    facts: list[ProfileFact]


class ProjectEntry(StrictModel):
    project_id: str
    name: FactValue
    role: FactValue
    start_date: FactValue
    end_date: FactValue
    context: FactValue
    technology_skill_ids: list[str]
    facts: list[ProfileFact]


class SkillEntry(StrictModel):
    skill_id: str
    name: str
    category: Literal[
        "language",
        "framework",
        "library",
        "database",
        "middleware",
        "cloud",
        "devops",
        "ai_data",
        "tool",
        "domain",
        "other",
    ]
    usage_level: Literal[
        "used_in_work", "used_in_project", "studied", "mentioned", "unspecified"
    ]
    evidence_ids: list[str]


class EvidenceRecord(StrictModel):
    evidence_id: str
    source_excerpt: str
    source_section: Literal[
        "basic_info",
        "education",
        "work_experience",
        "internship",
        "project",
        "skill",
        "other",
    ]
    fact_type: Literal[
        "identity",
        "contact",
        "date",
        "organization",
        "education",
        "role",
        "responsibility",
        "technology",
        "metric",
        "project",
        "result",
        "other",
    ]
    source_order: int = Field(ge=0)


class NormalizationWarning(StrictModel):
    code: Literal[
        "ambiguous", "missing", "conflicting", "unverifiable", "unsupported_format", "other"
    ]
    message: str
    related_evidence_ids: list[str]
    related_fact_ids: list[str]


class CandidateProfile(StrictModel):
    schema_version: Literal["1.0"]
    basic_info: BasicInfo
    education: list[EducationEntry]
    experiences: list[ExperienceEntry]
    projects: list[ProjectEntry]
    skills: list[SkillEntry]
    other_facts: list[ProfileFact]
    evidence: list[EvidenceRecord]
    normalization_warnings: list[NormalizationWarning]


class ResumeSummary(StrictModel):
    text: str
    fact_ids: list[str]
    evidence_ids: list[str]
    priority: int = Field(ge=0, le=100)


class ResumeSkill(StrictModel):
    source_skill_id: str
    name: str
    evidence_ids: list[str]
    priority: int = Field(ge=0, le=100)


class SkillGroup(StrictModel):
    name: str
    skills: list[ResumeSkill]


class ResumeBullet(StrictModel):
    bullet_id: str
    text: str
    responsibility_level: ResponsibilityLevel
    fact_ids: list[str]
    evidence_ids: list[str]
    priority: int = Field(ge=0, le=100)


class ResumeExperience(StrictModel):
    source_experience_id: str
    company: str | None
    role: str | None
    start_date: str | None
    end_date: str | None
    location: str | None
    priority: int = Field(ge=0, le=100)
    bullets: list[ResumeBullet]


class ResumeProject(StrictModel):
    source_project_id: str
    name: str | None
    role: str | None
    start_date: str | None
    end_date: str | None
    priority: int = Field(ge=0, le=100)
    bullets: list[ResumeBullet]


class EducationDetail(StrictModel):
    text: str
    fact_ids: list[str]
    evidence_ids: list[str]
    priority: int = Field(ge=0, le=100)


class ResumeEducation(StrictModel):
    source_education_id: str
    school: str | None
    degree: str | None
    major: str | None
    start_date: str | None
    end_date: str | None
    priority: int = Field(ge=0, le=100)
    details: list[EducationDetail]


class FactWarning(StrictModel):
    code: Literal["ambiguous", "missing_evidence", "possible_overstatement", "conflict", "other"]
    message: str
    fact_ids: list[str]
    evidence_ids: list[str]
    blocking: bool


class ResumeDocument(StrictModel):
    schema_version: Literal["1.0"]
    target_company: str | None
    target_role: str
    jd_keywords_used: list[str]
    summary: ResumeSummary
    skill_groups: list[SkillGroup]
    experiences: list[ResumeExperience]
    projects: list[ResumeProject]
    education: list[ResumeEducation]
    fact_warnings: list[FactWarning]

    @field_validator("target_role")
    @classmethod
    def role_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("target_role must not be empty")
        return value


class Violation(StrictModel):
    violation_id: str
    type: Literal[
        "technology_not_in_source",
        "responsibility_inflation",
        "fabricated_metric",
        "fabricated_project",
        "date_mismatch",
        "company_mismatch",
        "education_mismatch",
        "missing_evidence",
        "unsupported_claim",
        "other",
    ]
    severity: Literal["blocking", "warning"]
    json_pointer: str | None
    generated_text: str | None
    explanation: str
    fact_ids: list[str]
    evidence_ids: list[str]
    recommended_action: Literal["keep", "replace", "remove", "abort"]


class Correction(StrictModel):
    correction_id: str
    json_pointer: str
    action: Literal["replace", "remove"]
    replacement_text: str | None
    fact_ids: list[str]
    evidence_ids: list[str]
    reason: str


class FactGuardResult(StrictModel):
    schema_version: Literal["1.0"]
    verdict: Literal["approved", "correction_required", "rejected"]
    passed: bool
    violations: list[Violation]
    corrections: list[Correction]
    approved_fact_ids: list[str]
    approved_evidence_ids: list[str]
    review_notes: list[str]

    @model_validator(mode="after")
    def verdict_matches_passed(self) -> "FactGuardResult":
        if self.passed != (self.verdict == "approved"):
            raise ValueError("passed must be true exactly when verdict is approved")
        if self.verdict == "approved" and self.corrections:
            raise ValueError("approved result cannot contain corrections")
        if self.verdict == "correction_required" and not self.corrections:
            raise ValueError("correction_required result must contain corrections")
        if self.verdict == "approved" and any(item.severity == "blocking" for item in self.violations):
            raise ValueError("approved result cannot contain blocking violations")
        return self


class SummaryRewrite(StrictModel):
    action: Literal["keep", "replace", "remove"]
    json_pointer: str
    original_text: str
    compressed_text: str | None
    fact_ids: list[str]
    evidence_ids: list[str]


class BulletRewrite(StrictModel):
    json_pointer: str
    original_text: str
    compressed_text: str
    fact_ids: list[str]
    evidence_ids: list[str]
    priority: int = Field(ge=0, le=100)


class CompressionRemoval(StrictModel):
    json_pointer: str
    item_type: Literal[
        "summary", "bullet", "project", "experience", "skill", "education_detail"
    ]
    priority: int = Field(ge=0, le=100)
    fact_ids: list[str]
    evidence_ids: list[str]
    reason: str


class CompressedResumePlan(StrictModel):
    schema_version: Literal["1.0"]
    summary_rewrite: SummaryRewrite
    bullet_rewrites: list[BulletRewrite]
    removals: list[CompressionRemoval]
    spacing_recommendation: Literal["none", "tighten_within_template"]
    estimated_reduction: Literal["none", "small", "medium", "large"]
    facts_preserved: bool
    unresolved_overflow: bool
    notes: list[str]


class GenerationRequest(StrictModel):
    jd: str
    experience_mode: Literal["pasted", "cached"] = "pasted"
    experience_text: str = ""
    save_experience: bool = False
    output_dir: str = ""


class SaveExperienceRequest(StrictModel):
    experience_text: str


class UpdateSettingsRequest(StrictModel):
    output_dir: str


class JobState(str, Enum):
    QUEUED = "queued"
    NORMALIZING = "normalizing"
    GENERATING = "generating"
    VALIDATING = "validating"
    FITTING = "fitting"
    RENDERING = "rendering"
    CONVERTING_PDF = "converting_pdf"
    COMPLETED = "completed"
    FAILED = "failed"


class GenerationJob(StrictModel):
    job_id: str
    state: JobState = JobState.QUEUED
    progress: int = Field(default=0, ge=0, le=100)
    status_message: str = "等待开始"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    docx_path: str | None = None
    pdf_path: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error: dict[str, str] | None = None

    def existing_paths(self) -> list[Path]:
        return [Path(value) for value in (self.docx_path, self.pdf_path) if value]
