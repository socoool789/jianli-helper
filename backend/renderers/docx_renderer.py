from __future__ import annotations

import tempfile
from pathlib import Path

from docx import Document

from app.errors import app_error
from app.models import CandidateProfile, ResumeDocument
from renderers.docx_components import (
    CONTENT_WIDTH_TWIPS,
    add_basic_info,
    add_bottom_rule,
    add_bullet,
    add_detail,
    add_record_header,
    add_section_header,
    add_title_band,
    clear_document_body,
    configure_document,
)


def _value(value: str | None) -> str:
    return value or ""


class DocxRenderer:
    def __init__(self, template_path: Path) -> None:
        self.template_path = template_path

    def validate_template(self) -> None:
        if not self.template_path.is_file():
            raise app_error("TEMPLATE_INVALID", technical="template file missing")
        try:
            document = Document(self.template_path)
            if not document.sections:
                raise ValueError("template has no section")
        except Exception as exc:
            raise app_error("TEMPLATE_INVALID", technical=type(exc).__name__) from exc

    def render(
        self,
        profile: CandidateProfile,
        resume: ResumeDocument,
        output_path: Path,
    ) -> Path:
        self.validate_template()
        temp_path: Path | None = None
        try:
            document = Document(self.template_path)
            configure_document(document)
            clear_document_body(document)
            add_title_band(document, resume.target_role)

            basic = profile.basic_info
            basic_pairs: list[tuple[str, str]] = []
            for label, fact in (
                ("姓名", basic.name),
                ("电话", basic.phone),
                ("邮箱", basic.email),
                ("所在地", basic.location),
            ):
                if fact.value:
                    basic_pairs.append((label, fact.value))
            for link in basic.links:
                if link.value:
                    basic_pairs.append((link.label or "链接", link.value))
            if basic_pairs:
                add_section_header(document, "基本信息", "Basic Information")
                add_basic_info(document, basic_pairs)

            if resume.summary.text.strip():
                add_section_header(document, "个人简介", "Professional Summary")
                add_detail(document, resume.summary.text.strip())

            if resume.education:
                add_section_header(document, "教育背景", "Education Background")
                for item in resume.education:
                    dates = " - ".join(part for part in (item.start_date, item.end_date) if part)
                    credential = " / ".join(part for part in (item.degree, item.major) if part)
                    add_record_header(
                        document,
                        (dates, item.school, credential),
                        (2600, 3600, CONTENT_WIDTH_TWIPS - 6200),
                    )
                    for detail in item.details:
                        add_detail(document, detail.text)

            if resume.experiences:
                types = {
                    item.employment_type
                    for output in resume.experiences
                    for item in profile.experiences
                    if item.experience_id == output.source_experience_id
                }
                if types == {"internship"}:
                    title = ("实习经历", "Internship Experience")
                elif types == {"work"}:
                    title = ("工作经历", "Work Experience")
                else:
                    title = ("工作经历", "Professional Experience")
                add_section_header(document, *title)
                for item in resume.experiences:
                    dates = " - ".join(part for part in (item.start_date, item.end_date) if part)
                    add_record_header(
                        document,
                        (dates, item.company, item.role),
                        (2600, 4800, CONTENT_WIDTH_TWIPS - 7400),
                    )
                    for bullet in item.bullets:
                        add_bullet(document, bullet.text)

            if resume.projects:
                add_section_header(document, "项目经历", "Project Experience")
                for item in resume.projects:
                    dates = " - ".join(part for part in (item.start_date, item.end_date) if part)
                    name_and_role = " | ".join(part for part in (item.name, item.role) if part)
                    add_record_header(
                        document,
                        (name_and_role, dates),
                        (CONTENT_WIDTH_TWIPS - 2500, 2500),
                    )
                    for bullet in item.bullets:
                        add_bullet(document, bullet.text)

            visible_groups = [group for group in resume.skill_groups if group.skills]
            if visible_groups:
                add_section_header(document, "技能证书", "Skills & Certificates")
                for group in visible_groups:
                    skills = "、".join(skill.name for skill in group.skills)
                    add_bullet(document, f"{group.name}：{skills}")

            add_bottom_rule(document)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=f".{output_path.stem}.",
                suffix=".docx",
                dir=output_path.parent,
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
            document.save(temp_path)
            Document(temp_path)
            temp_path.replace(output_path)
            return output_path
        except Exception as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            if getattr(exc, "code", None):
                raise
            raise app_error("DOCX_RENDER_FAILED", technical=type(exc).__name__) from exc
