from __future__ import annotations

import re
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_LINE_SPACING
from docx.oxml.ns import qn

from app.models import CandidateProfile, ResumeDocument
from renderers.docx_components import (
    DARK,
    FONT_EAST_ASIA,
    MARGIN_HORIZONTAL_TWIPS,
    PAGE_HEIGHT_TWIPS,
    PAGE_WIDTH_TWIPS,
    SECTION_LABEL_WIDTH_TWIPS,
    STYLE_BODY,
    STYLE_BULLET,
    STYLE_DETAIL,
)
from renderers.docx_renderer import DocxRenderer
from tests.conftest import candidate_payload, resume_payload


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = PROJECT_ROOT / "templates" / "base_resume.docx"


def _table_property(table, name: str):
    return table._tbl.tblPr.find(qn(name))


def _table_width(table) -> int:
    return int(_table_property(table, "w:tblW").get(qn("w:w")))


def _table_indent(table) -> int:
    return int(_table_property(table, "w:tblInd").get(qn("w:w")))


def _grid_widths(table) -> list[int]:
    return [int(node.get(qn("w:w"))) for node in table._tbl.tblGrid.gridCol_lst]


def _row_cannot_split(row) -> bool:
    properties = row._tr.get_or_add_trPr()
    return properties.find(qn("w:cantSplit")) is not None


def _cell_fill(cell) -> str | None:
    shading = cell._tc.get_or_add_tcPr().find(qn("w:shd"))
    return shading.get(qn("w:fill")) if shading is not None else None


def _find_run(document: Document, text: str):
    paragraphs = list(document.paragraphs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    for section in document.sections:
        for story in (section.header, section.footer):
            paragraphs.extend(story.paragraphs)
            for table in story.tables:
                for row in table.rows:
                    for cell in row.cells:
                        paragraphs.extend(cell.paragraphs)
    for paragraph in paragraphs:
        for run in paragraph.runs:
            if run.text == text:
                return run
    raise AssertionError(f"run not found: {text}")


def test_base_template_has_repeatable_full_width_page_chrome() -> None:
    document = Document(TEMPLATE)
    section = document.sections[0]

    assert section.page_width.twips == PAGE_WIDTH_TWIPS
    assert section.page_height.twips == PAGE_HEIGHT_TWIPS
    assert section.different_first_page_header_footer is False

    header_table = section.header.tables[0]
    footer_table = section.footer.tables[0]
    for table in (header_table, footer_table):
        assert _table_width(table) == PAGE_WIDTH_TWIPS
        assert _table_indent(table) == -MARGIN_HORIZONTAL_TWIPS
        assert all(_row_cannot_split(row) for row in table.rows)

    assert sum(_grid_widths(header_table)) == PAGE_WIDTH_TWIPS
    assert _grid_widths(footer_table) == [PAGE_WIDTH_TWIPS]
    assert all(_cell_fill(cell) == DARK for cell in header_table.rows[0].cells)
    assert _cell_fill(footer_table.cell(0, 0)) == DARK

    title_run = _find_run(document, "个人简历")
    assert title_run._element.rPr.find(qn("w:spacing")).get(qn("w:val")) == "20"


def test_section_tables_reach_left_edge_and_keep_content_together() -> None:
    document = Document(TEMPLATE)
    section_tables = [table for table in document.tables if _cell_fill(table.cell(0, 0)) == DARK]

    assert section_tables
    for table in section_tables:
        assert _table_indent(table) == -MARGIN_HORIZONTAL_TWIPS
        assert _grid_widths(table)[0] == SECTION_LABEL_WIDTH_TWIPS
        assert all(_row_cannot_split(row) for row in table.rows)
        assert all(
            paragraph.paragraph_format.keep_with_next is True
            for cell in table.rows[0].cells
            for paragraph in cell.paragraphs
        )

    for table in document.tables:
        assert all(_row_cannot_split(row) for row in table.rows)
        grid = _grid_widths(table)
        assert _table_width(table) == sum(grid)
        assert all(
            [int(cell._tc.tcPr.tcW.get(qn("w:w"))) for cell in row.cells] == grid
            for row in table.rows
        )

    section_run = _find_run(document, "基本信息")
    assert section_run._element.rPr.find(qn("w:spacing")).get(qn("w:val")) == "10"


def test_styles_fonts_lists_and_basic_labels_are_stable() -> None:
    document = Document(TEMPLATE)

    for style_name in ("Normal", STYLE_BODY, STYLE_DETAIL, STYLE_BULLET):
        style = document.styles[style_name]
        fonts = style.element.rPr.rFonts
        assert fonts.get(qn("w:eastAsia")) == FONT_EAST_ASIA
        assert style.paragraph_format.line_spacing_rule == WD_LINE_SPACING.EXACTLY
        assert style.paragraph_format.line_spacing.pt == 20

    numbering = document.part.numbering_part.element
    abstract = next(
        node
        for node in numbering.findall(qn("w:abstractNum"))
        if (name := node.find(qn("w:name"))) is not None
        and name.get(qn("w:val")) == "ResumeRoundBullet"
    )
    level = abstract.find(qn("w:lvl"))
    assert level.find(qn("w:numFmt")).get(qn("w:val")) == "bullet"
    assert level.find(qn("w:lvlText")).get(qn("w:val")) == "\uf06c"
    bullet_fonts = level.find(qn("w:rPr")).find(qn("w:rFonts"))
    assert bullet_fonts.get(qn("w:ascii")) == "Wingdings"

    name_paragraph = next(
        paragraph
        for table in document.tables
        for row in table.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
        if paragraph.text.startswith("姓名：")
    )
    assert name_paragraph.runs[0].font.bold is False


def test_template_has_no_reference_personal_data_or_photo() -> None:
    with zipfile.ZipFile(TEMPLATE) as package:
        xml = "\n".join(
            package.read(name).decode("utf-8", "ignore")
            for name in package.namelist()
            if name.endswith(".xml")
        )
        assert not [name for name in package.namelist() if name.startswith("word/media/")]

    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", xml)
    assert not re.search(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d(?:[- ]?\d){8}(?!\d)", xml)
    assert not re.search(r"(?<!\d)\d{17}[0-9Xx](?!\d)", xml)


def test_renderer_preserves_chrome_and_pagination_guards(tmp_path: Path) -> None:
    output = tmp_path / "rendered.docx"
    DocxRenderer(TEMPLATE).render(
        CandidateProfile.model_validate(candidate_payload()),
        ResumeDocument.model_validate(resume_payload()),
        output,
    )
    document = Document(output)

    assert document.sections[0].header.tables
    assert document.sections[0].footer.tables
    assert all(
        _row_cannot_split(row)
        for table in document.tables
        for row in table.rows
    )
    record_tables = [
        table
        for table in document.tables
        if any(
            paragraph.style.name == "Resume Item Header"
            for row in table.rows
            for cell in row.cells
            for paragraph in cell.paragraphs
        )
    ]
    assert record_tables
    assert all(
        paragraph.paragraph_format.keep_with_next is True
        for table in record_tables
        for row in table.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
    )
