from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from docx import Document
from docx.document import Document as DocumentObject
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor


PAGE_WIDTH_TWIPS = 11906
PAGE_HEIGHT_TWIPS = 16838
MARGIN_HORIZONTAL_TWIPS = 720
MARGIN_VERTICAL_TWIPS = 567
CONTENT_WIDTH_TWIPS = PAGE_WIDTH_TWIPS - (2 * MARGIN_HORIZONTAL_TWIPS)
HEADER_BAND_HEIGHT_MM = 14.8
BODY_TOP_MARGIN_MM = 18
FOOTER_BAND_HEIGHT_MM = 3.3
SECTION_LABEL_WIDTH_TWIPS = 1430
DARK = "262626"
WHITE = "FFFFFF"
RULE = "D8D8D8"
FONT = "Microsoft YaHei"
FONT_EAST_ASIA = "微软雅黑"
STYLE_BODY = "Resume Body"
STYLE_HEADER = "Resume Item Header"
STYLE_BULLET = "Resume Bullet"
STYLE_DETAIL = "Resume Detail"
STYLE_TARGET = "Resume Target Role"


def _set_attr(element: OxmlElement, name: str, value: str) -> None:
    element.set(qn(name), value)


def set_run_font(
    run: Any,
    *,
    size: float = 11,
    bold: bool = False,
    color: str = DARK,
    east_asia: str = FONT_EAST_ASIA,
) -> None:
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    run_properties = run._element.get_or_add_rPr()
    fonts = run_properties.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        run_properties.insert(0, fonts)
    for key, value in (
        ("w:ascii", FONT),
        ("w:hAnsi", FONT),
        ("w:eastAsia", east_asia),
        ("w:cs", FONT),
    ):
        _set_attr(fonts, key, value)


def set_run_character_spacing(run: Any, points: float) -> None:
    properties = run._element.get_or_add_rPr()
    spacing = properties.find(qn("w:spacing"))
    if spacing is None:
        spacing = OxmlElement("w:spacing")
        properties.append(spacing)
    _set_attr(spacing, "w:val", str(round(points * 20)))


def _set_exact_line_spacing(paragraph_format: Any, points: float) -> None:
    paragraph_format.line_spacing = Pt(points)
    paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY


def _set_style_font(style: Any, *, size: float, bold: bool = False, color: str = DARK) -> None:
    style.font.name = FONT
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string(color)
    run_properties = style.element.get_or_add_rPr()
    fonts = run_properties.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        run_properties.insert(0, fonts)
    for key, value in (
        ("w:ascii", FONT),
        ("w:hAnsi", FONT),
        ("w:eastAsia", FONT_EAST_ASIA),
        ("w:cs", FONT),
    ):
        _set_attr(fonts, key, value)


def _get_or_add_style(document: DocumentObject, name: str, base: str = "Normal") -> Any:
    if name in document.styles:
        style = document.styles[name]
    else:
        style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = document.styles[base]
    return style


def configure_styles(document: DocumentObject) -> None:
    normal = document.styles["Normal"]
    _set_style_font(normal, size=11)
    normal.paragraph_format.space_after = Pt(0.5)
    _set_exact_line_spacing(normal.paragraph_format, 20)

    body = _get_or_add_style(document, STYLE_BODY)
    _set_style_font(body, size=11)
    body.paragraph_format.space_before = Pt(0)
    body.paragraph_format.space_after = Pt(0.5)
    _set_exact_line_spacing(body.paragraph_format, 20)

    header = _get_or_add_style(document, STYLE_HEADER)
    _set_style_font(header, size=11, bold=True)
    header.paragraph_format.space_before = Pt(1)
    header.paragraph_format.space_after = Pt(0.5)
    _set_exact_line_spacing(header.paragraph_format, 20)
    header.paragraph_format.keep_with_next = True

    detail = _get_or_add_style(document, STYLE_DETAIL)
    _set_style_font(detail, size=11)
    detail.paragraph_format.left_indent = Mm(2)
    detail.paragraph_format.space_after = Pt(0.5)
    _set_exact_line_spacing(detail.paragraph_format, 20)

    target = _get_or_add_style(document, STYLE_TARGET)
    _set_style_font(target, size=10.5, bold=True)
    target.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    target.paragraph_format.space_before = Pt(1)
    target.paragraph_format.space_after = Pt(1)
    _set_exact_line_spacing(target.paragraph_format, 18)

    bullet = _get_or_add_style(document, STYLE_BULLET)
    _set_style_font(bullet, size=11)
    bullet.paragraph_format.left_indent = Mm(6.35)
    bullet.paragraph_format.first_line_indent = Mm(-4.23)
    bullet.paragraph_format.space_before = Pt(0)
    bullet.paragraph_format.space_after = Pt(0.5)
    _set_exact_line_spacing(bullet.paragraph_format, 20)
    bullet.paragraph_format.keep_together = True


def _existing_number_ids(document: DocumentObject) -> set[int]:
    numbering = document.part.numbering_part.element
    ids: set[int] = set()
    for node in numbering.findall(qn("w:num")):
        value = node.get(qn("w:numId"))
        if value and value.isdigit():
            ids.add(int(value))
    return ids


def ensure_bullet_numbering(document: DocumentObject) -> int:
    numbering = document.part.numbering_part.element
    for node in numbering.findall(qn("w:abstractNum")):
        name = node.find(qn("w:name"))
        if name is not None and name.get(qn("w:val")) == "ResumeRoundBullet":
            abstract_id = node.get(qn("w:abstractNumId"))
            for num in numbering.findall(qn("w:num")):
                abstract_ref = num.find(qn("w:abstractNumId"))
                if abstract_ref is not None and abstract_ref.get(qn("w:val")) == abstract_id:
                    return int(num.get(qn("w:numId")))

    abstract_ids = {
        int(node.get(qn("w:abstractNumId")))
        for node in numbering.findall(qn("w:abstractNum"))
        if (node.get(qn("w:abstractNumId")) or "").isdigit()
    }
    abstract_id = max(abstract_ids, default=0) + 1
    num_id = max(_existing_number_ids(document), default=0) + 1

    abstract = OxmlElement("w:abstractNum")
    _set_attr(abstract, "w:abstractNumId", str(abstract_id))
    name = OxmlElement("w:name")
    _set_attr(name, "w:val", "ResumeRoundBullet")
    abstract.append(name)
    multi = OxmlElement("w:multiLevelType")
    _set_attr(multi, "w:val", "singleLevel")
    abstract.append(multi)
    level = OxmlElement("w:lvl")
    _set_attr(level, "w:ilvl", "0")
    start = OxmlElement("w:start")
    _set_attr(start, "w:val", "1")
    num_format = OxmlElement("w:numFmt")
    _set_attr(num_format, "w:val", "bullet")
    level_text = OxmlElement("w:lvlText")
    _set_attr(level_text, "w:val", "\uf06c")
    justification = OxmlElement("w:lvlJc")
    _set_attr(justification, "w:val", "left")
    paragraph_properties = OxmlElement("w:pPr")
    tabs = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    _set_attr(tab, "w:val", "num")
    _set_attr(tab, "w:pos", "360")
    tabs.append(tab)
    indent = OxmlElement("w:ind")
    _set_attr(indent, "w:left", "360")
    _set_attr(indent, "w:hanging", "240")
    paragraph_properties.extend((tabs, indent))
    run_properties = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    _set_attr(fonts, "w:ascii", "Wingdings")
    _set_attr(fonts, "w:hAnsi", "Wingdings")
    run_properties.append(fonts)
    level.extend((start, num_format, level_text, justification, paragraph_properties, run_properties))
    abstract.append(level)

    num = OxmlElement("w:num")
    _set_attr(num, "w:numId", str(num_id))
    abstract_ref = OxmlElement("w:abstractNumId")
    _set_attr(abstract_ref, "w:val", str(abstract_id))
    num.append(abstract_ref)
    numbering.append(abstract)
    numbering.append(num)

    style = document.styles[STYLE_BULLET]
    paragraph_properties = style.element.get_or_add_pPr()
    for old in paragraph_properties.findall(qn("w:numPr")):
        paragraph_properties.remove(old)
    num_properties = OxmlElement("w:numPr")
    level_ref = OxmlElement("w:ilvl")
    _set_attr(level_ref, "w:val", "0")
    num_ref = OxmlElement("w:numId")
    _set_attr(num_ref, "w:val", str(num_id))
    num_properties.extend((level_ref, num_ref))
    paragraph_properties.append(num_properties)
    return num_id


def configure_document(document: DocumentObject) -> None:
    section = document.sections[0]
    section.page_width = Mm(210.01)
    section.page_height = Mm(297)
    section.left_margin = Mm(12.7)
    section.right_margin = Mm(12.7)
    # The original reference uses a floating header over a 10 mm margin.  In a
    # flow document, an 18 mm body margin reserves the same visual area without
    # allowing the repeating header band to overlap second-page content.
    section.top_margin = Mm(BODY_TOP_MARGIN_MM)
    section.bottom_margin = Mm(10)
    section.header_distance = Mm(0)
    section.footer_distance = Mm(0)
    configure_styles(document)
    ensure_bullet_numbering(document)
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.title = "本地智能简历模板"
    document.core_properties.subject = "由固定模板和经过事实校验的内容生成"


def clear_document_body(document: DocumentObject) -> None:
    body = document._element.body
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)


def _set_cell_shading(cell: Any, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = properties.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        properties.append(shading)
    _set_attr(shading, "w:fill", fill)
    _set_attr(shading, "w:val", "clear")


def _set_cell_margins(cell: Any, *, top: int, start: int, bottom: int, end: int) -> None:
    properties = cell._tc.get_or_add_tcPr()
    margins = properties.first_child_found_in("w:tcMar")
    if margins is None:
        margins = OxmlElement("w:tcMar")
        properties.append(margins)
    for edge, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = margins.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            margins.append(node)
        _set_attr(node, "w:w", str(value))
        _set_attr(node, "w:type", "dxa")


def _set_cell_border(cell: Any, **edges: dict[str, str]) -> None:
    properties = cell._tc.get_or_add_tcPr()
    borders = properties.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        properties.append(borders)
    for edge, values in edges.items():
        node = borders.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            borders.append(node)
        for key, value in values.items():
            _set_attr(node, f"w:{key}", value)


def _set_row_cant_split(row: Any) -> None:
    properties = row._tr.get_or_add_trPr()
    if properties.find(qn("w:cantSplit")) is None:
        properties.append(OxmlElement("w:cantSplit"))


def _set_row_keep_with_next(row: Any) -> None:
    for cell in row.cells:
        for paragraph in cell.paragraphs:
            paragraph.paragraph_format.keep_with_next = True


def _clear_story(story: Any) -> None:
    for child in list(story._element):
        story._element.remove(child)


def _set_table_geometry(table: Any, widths: Sequence[int], indent: int = 0) -> None:
    total = sum(widths)
    table.autofit = False
    properties = table._tbl.tblPr
    width_node = properties.first_child_found_in("w:tblW")
    _set_attr(width_node, "w:w", str(total))
    _set_attr(width_node, "w:type", "dxa")
    layout = properties.first_child_found_in("w:tblLayout")
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        properties.append(layout)
    _set_attr(layout, "w:type", "fixed")
    indent_node = properties.first_child_found_in("w:tblInd")
    if indent_node is None:
        indent_node = OxmlElement("w:tblInd")
        properties.append(indent_node)
    _set_attr(indent_node, "w:w", str(indent))
    _set_attr(indent_node, "w:type", "dxa")

    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths:
        column = OxmlElement("w:gridCol")
        _set_attr(column, "w:w", str(width))
        grid.append(column)
    for row in table.rows:
        _set_row_cant_split(row)
        for cell, width in zip(row.cells, widths):
            cell.width = Mm(width / 56.6929)
            cell_properties = cell._tc.get_or_add_tcPr()
            cell_width = cell_properties.first_child_found_in("w:tcW")
            _set_attr(cell_width, "w:w", str(width))
            _set_attr(cell_width, "w:type", "dxa")


def _remove_all_borders(table: Any) -> None:
    for row in table.rows:
        for cell in row.cells:
            none = {"val": "nil", "sz": "0", "space": "0", "color": "auto"}
            _set_cell_border(cell, top=none, left=none, bottom=none, right=none, insideH=none, insideV=none)


def add_title_band(document: DocumentObject, target_role: str | None = None) -> None:
    header = document.sections[0].header
    _clear_story(header)
    table = header.add_table(rows=1, cols=2, width=Mm(210.01))
    _set_table_geometry(
        table,
        (5800, PAGE_WIDTH_TWIPS - 5800),
        indent=-MARGIN_HORIZONTAL_TWIPS,
    )
    _remove_all_borders(table)
    table.rows[0].height = Mm(HEADER_BAND_HEIGHT_MM)
    table.rows[0].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    for cell in table.rows[0].cells:
        _set_cell_shading(cell, DARK)
        _set_cell_margins(cell, top=30, start=110, bottom=30, end=110)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    left, right = table.rows[0].cells
    left_paragraph = left.paragraphs[0]
    left_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    left_paragraph.paragraph_format.space_after = Pt(0)
    run = left_paragraph.add_run("个人简历")
    set_run_font(run, size=22, bold=True, color=WHITE)
    set_run_character_spacing(run, 1)
    right_paragraph = right.paragraphs[0]
    right_paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    right_paragraph.paragraph_format.space_after = Pt(0)
    run = right_paragraph.add_run("Personal Resume")
    set_run_font(run, size=16, color=WHITE)
    if target_role:
        paragraph = document.add_paragraph(style=STYLE_TARGET)
        paragraph.add_run(f"求职方向 / Target Role: {target_role}")


def add_section_header(document: DocumentObject, chinese: str, english: str) -> None:
    table = document.add_table(rows=1, cols=2)
    _set_table_geometry(
        table,
        (SECTION_LABEL_WIDTH_TWIPS, CONTENT_WIDTH_TWIPS - SECTION_LABEL_WIDTH_TWIPS),
        indent=-MARGIN_HORIZONTAL_TWIPS,
    )
    _remove_all_borders(table)
    table.rows[0].height = Mm(10)
    table.rows[0].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    left, right = table.rows[0].cells
    _set_cell_shading(left, DARK)
    _set_cell_margins(left, top=45, start=80, bottom=45, end=80)
    _set_cell_margins(right, top=45, start=160, bottom=45, end=40)
    _set_cell_border(right, bottom={"val": "single", "sz": "10", "space": "0", "color": RULE})
    left.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    right.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    p_left = left.paragraphs[0]
    p_left.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_left.paragraph_format.space_after = Pt(0)
    chinese_run = p_left.add_run(chinese)
    set_run_font(chinese_run, size=12, bold=True, color=WHITE)
    set_run_character_spacing(chinese_run, 0.5)
    p_right = right.paragraphs[0]
    p_right.paragraph_format.space_after = Pt(0)
    set_run_font(p_right.add_run(english), size=11)
    _set_row_keep_with_next(table.rows[0])


def add_basic_info(document: DocumentObject, pairs: Sequence[tuple[str, str]]) -> None:
    rows = max(1, (len(pairs) + 1) // 2)
    table = document.add_table(rows=rows, cols=2)
    _set_table_geometry(table, (CONTENT_WIDTH_TWIPS // 2, CONTENT_WIDTH_TWIPS - CONTENT_WIDTH_TWIPS // 2))
    _remove_all_borders(table)
    for row_index in range(rows):
        for column_index in range(2):
            cell = table.cell(row_index, column_index)
            _set_cell_margins(cell, top=35, start=180, bottom=35, end=120)
            index = row_index + (column_index * rows)
            paragraph = cell.paragraphs[0]
            paragraph.style = document.styles[STYLE_BODY]
            paragraph.paragraph_format.space_after = Pt(0)
            if index < len(pairs):
                label, value = pairs[index]
                set_run_font(paragraph.add_run(f"{label}："))
                set_run_font(paragraph.add_run(value))


def add_record_header(document: DocumentObject, values: Sequence[str | None], widths: Sequence[int]) -> None:
    table = document.add_table(rows=1, cols=len(widths))
    _set_table_geometry(table, widths)
    _remove_all_borders(table)
    for cell, value in zip(table.rows[0].cells, values):
        _set_cell_margins(cell, top=25, start=100, bottom=20, end=80)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.style = document.styles[STYLE_HEADER]
        paragraph.paragraph_format.space_after = Pt(0)
        if value:
            set_run_font(paragraph.add_run(value), bold=True)
    _set_row_keep_with_next(table.rows[0])


def add_detail(document: DocumentObject, text: str) -> None:
    paragraph = document.add_paragraph(style=STYLE_DETAIL)
    set_run_font(paragraph.add_run(text))


def add_bullet(document: DocumentObject, text: str) -> None:
    paragraph = document.add_paragraph(style=STYLE_BULLET)
    set_run_font(paragraph.add_run(text))


def add_bottom_rule(document: DocumentObject) -> None:
    footer = document.sections[0].footer
    _clear_story(footer)
    table = footer.add_table(rows=1, cols=1, width=Mm(210.01))
    _set_table_geometry(table, (PAGE_WIDTH_TWIPS,), indent=-MARGIN_HORIZONTAL_TWIPS)
    _remove_all_borders(table)
    row = table.rows[0]
    row.height = Mm(FOOTER_BAND_HEIGHT_MM)
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    cell = row.cells[0]
    _set_cell_shading(cell, DARK)
    _set_cell_margins(cell, top=0, start=0, bottom=0, end=0)
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = Pt(1)


def new_base_document() -> DocumentObject:
    document = Document()
    configure_document(document)
    clear_document_body(document)
    return document
