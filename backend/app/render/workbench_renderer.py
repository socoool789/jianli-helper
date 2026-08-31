from __future__ import annotations

import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from docx import Document

from app.errors import app_error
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


SECTION_LABELS: dict[str, tuple[str, str]] = {
    "summary": ("个人简介", "Professional Summary"),
    "experience": ("工作经历", "Professional Experience"),
    "experiences": ("工作经历", "Professional Experience"),
    "work": ("工作经历", "Professional Experience"),
    "project": ("项目经历", "Project Experience"),
    "projects": ("项目经历", "Project Experience"),
    "education": ("教育背景", "Education Background"),
    "skills": ("专业技能", "Professional Skills"),
    "skill": ("专业技能", "Professional Skills"),
    "achievements": ("成果亮点", "Achievements"),
    "other": ("其他信息", "Additional Information"),
}


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> Sequence[Any]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()


def _sort_key(item: Mapping[str, Any]) -> tuple[int, str]:
    position = item.get("position", item.get("sort_order", item.get("order", 0)))
    try:
        order = int(position)
    except (TypeError, ValueError):
        order = 0
    return order, _text(item.get("id"))


class WorkbenchDocxRenderer:
    """Render a persisted workbench snapshot without delegating style to AI.

    The renderer intentionally accepts plain mappings.  A version snapshot can
    therefore be rendered exactly as saved, without needing to hydrate mutable
    database entities first.  Unknown metadata is ignored; visible text and
    order remain deterministic.
    """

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

    def render(self, snapshot: Mapping[str, Any], output_path: Path) -> Path:
        self.validate_template()
        temporary: Path | None = None
        try:
            resume = _mapping(snapshot.get("resume", snapshot))
            profile = _mapping(snapshot.get("profile"))
            document = Document(self.template_path)
            configure_document(document)
            clear_document_body(document)
            add_title_band(document, _text(resume.get("target_role")) or None)
            self._add_profile(document, profile)

            sections = [_mapping(item) for item in _sequence(snapshot.get("sections"))]
            if not sections:
                sections = [_mapping(item) for item in _sequence(resume.get("sections"))]
            for section in sorted(sections, key=_sort_key):
                if section.get("visible", True) is False:
                    continue
                self._add_section(document, section)

            add_bottom_rule(document)
            output_path = output_path.resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=f".{output_path.stem}.",
                suffix=".docx",
                dir=output_path.parent,
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
            document.save(temporary)
            # Reopening catches malformed packages before replacing a prior
            # successful export.
            Document(temporary)
            temporary.replace(output_path)
            return output_path
        except Exception as exc:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            if getattr(exc, "code", None):
                raise
            raise app_error("DOCX_RENDER_FAILED", technical=type(exc).__name__) from exc

    @staticmethod
    def _add_profile(document: Any, profile: Mapping[str, Any]) -> None:
        basic = _mapping(profile.get("basic_info", profile))
        pairs: list[tuple[str, str]] = []
        for key, label in (
            ("name", "姓名"),
            ("phone", "电话"),
            ("email", "邮箱"),
            ("location", "所在地"),
        ):
            raw = basic.get(key)
            if isinstance(raw, Mapping):
                raw = raw.get("value")
            value = _text(raw)
            if value:
                pairs.append((label, value))
        for item in _sequence(basic.get("links")):
            link = _mapping(item)
            value = _text(link.get("value", link.get("url")))
            if value:
                pairs.append((_text(link.get("label")) or "链接", value))
        if pairs:
            add_section_header(document, "基本信息", "Basic Information")
            add_basic_info(document, pairs)

    def _add_section(self, document: Any, section: Mapping[str, Any]) -> None:
        kind = _text(section.get("kind", section.get("section_type"))).casefold() or "other"
        default_cn, default_en = SECTION_LABELS.get(kind, SECTION_LABELS["other"])
        title = _text(section.get("title")) or default_cn
        title_en = _text(section.get("title_en", section.get("subtitle"))) or default_en
        blocks = [_mapping(item) for item in _sequence(section.get("blocks"))]
        blocks = [item for item in sorted(blocks, key=_sort_key) if item.get("visible", True) is not False]
        if not blocks:
            return
        add_section_header(document, title, title_en)
        for block in blocks:
            self._add_block(document, block, kind)

    @staticmethod
    def _add_block(document: Any, block: Mapping[str, Any], section_kind: str) -> None:
        content = _text(block.get("content", block.get("text")))
        heading = _text(block.get("heading", block.get("title")))
        subheading = _text(block.get("subheading", block.get("subtitle")))
        date_range = _text(block.get("date_range", block.get("dates", block.get("meta"))))
        if not date_range:
            start = _text(block.get("start_date"))
            end = _text(block.get("end_date"))
            date_range = " - ".join(item for item in (start, end) if item)
        location = _text(block.get("location"))
        block_kind = _text(block.get("kind", block.get("block_type"))).casefold()

        if block_kind == "heading" and content and not heading:
            heading, content = content, ""

        if heading or subheading or date_range:
            if section_kind == "education":
                values = (date_range, heading, subheading)
                widths = (2600, 3600, CONTENT_WIDTH_TWIPS - 6200)
            elif section_kind in {"experience", "experiences", "work"}:
                values = (date_range, heading, subheading or location)
                widths = (2600, 4800, CONTENT_WIDTH_TWIPS - 7400)
            else:
                label = " | ".join(item for item in (heading, subheading) if item)
                values = (label, date_range)
                widths = (CONTENT_WIDTH_TWIPS - 2500, 2500)
            add_record_header(document, values, widths)

        if not content:
            return
        if block_kind in {"detail", "paragraph", "summary"} or section_kind == "summary":
            add_detail(document, content)
        else:
            add_bullet(document, content)


__all__ = ["WorkbenchDocxRenderer"]
