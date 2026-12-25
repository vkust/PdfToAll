"""Regression tests for geometry-faithful flow DOCX output."""

from __future__ import annotations

from docx import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH

from pdftoall.model import (
    Block,
    Document,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
)
from pdftoall.render import render_docx


def _render_flow(tmp_path, name: str, page: Page):
    out = tmp_path / name
    render_docx(Document(pages=[page]), str(out), mode="flow")
    return DocxDocument(out)


def _line(text: str, bbox, baseline: float, *, size: float = 12.0, font: str = "Times New Roman"):
    return TextLine(
        text=text,
        bbox=bbox,
        baseline=baseline,
        font_size=size,
        font_name=font,
        runs=[TextRun(text=text, font_name=font, font_size=size)],
    )


def _body_block(x0: float = 42.5, x1: float = 368.5) -> Block:
    return Block(
        kind="paragraph",
        text="Body text for margins and body style. " * 4,
        bbox=(x0, 20.0, x1, 32.0),
        font_size=10.0,
        font_name="Times New Roman",
    )


def test_flow_dash_bullet_keeps_source_marker(tmp_path):
    line = _line("- анализа и прогноза состояния", (80.5, 49.4, 330.8, 65.6), 61.92)
    bullet = Block(
        kind="bullet",
        text="анализа и прогноза состояния",
        marker="•",
        bbox=(80.5, 49.4, 330.8, 65.6),
        font_size=12.0,
        font_name="Times New Roman",
        lines=[line],
    )
    page = Page(number=1, width=411.02, height=581.10, blocks=[_body_block(), bullet])
    d = _render_flow(tmp_path, "dash-bullet.docx", page)
    paragraphs = [p for p in d.paragraphs if "анализа" in p.text]
    assert len(paragraphs) == 1
    assert paragraphs[0].text.startswith("- анализа")
    assert "• -" not in paragraphs[0].text
    assert paragraphs[0].style.name == "List Bullet"


def test_flow_positional_rows_cap_line_height_by_pdf_leading(tmp_path):
    first = Block(
        kind="paragraph",
        text="Line one",
        align="center",
        bbox=(94.6, 96.7, 316.5, 109.8),
        font_size=10.0,
        font_name="Times New Roman",
        lines=[_line("Line one", (94.6, 96.7, 316.5, 109.8), 106.57, size=10.0)],
    )
    second = Block(
        kind="paragraph",
        text="Line two",
        align="center",
        bbox=(140.1, 106.7, 270.9, 119.8),
        font_size=10.0,
        font_name="Times New Roman",
        lines=[_line("Line two", (140.1, 106.7, 270.9, 119.8), 116.57, size=10.0)],
    )
    page = Page(
        number=1, width=411.02, height=581.10, blocks=[_body_block(), first, second]
    )
    d = _render_flow(tmp_path, "tight-leading.docx", page)
    p1 = next(p for p in d.paragraphs if p.text == "Line one")
    p2 = next(p for p in d.paragraphs if p.text == "Line two")
    # 10pt PDF leading must stay 10pt, not expand to 1.15*font (11.5pt) and
    # drift the following rows downward.
    assert p1.paragraph_format.line_spacing.pt <= 10.05
    assert p2.paragraph_format.line_spacing.pt <= 10.05
    assert p2.paragraph_format.space_before.pt <= 0.05


def test_flow_centered_heading_uses_symmetric_indents(tmp_path):
    title = "страхования Российской Федерации"
    heading = Block(
        kind="heading",
        text=title,
        level=1,
        align="center",
        bbox=(310.17, 28.69, 531.93, 44.19),
        font_size=11.4,
        bold=True,
        font_name="Arial",
        lines=[_line(title, (310.17, 28.69, 531.93, 44.19), 40.86, size=11.4, font="Arial")],
    )
    body = Block(
        kind="paragraph",
        text="Body",
        bbox=(30.6, 500.0, 813.6, 512.0),
        font_size=10.0,
        font_name="Arial",
    )
    page = Page(number=1, width=842.0, height=595.0, blocks=[heading, body])
    d = _render_flow(tmp_path, "centered-heading.docx", page)
    paragraph = next(p for p in d.paragraphs if p.text == title)
    assert paragraph.style.name.startswith("Heading")
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
    left = paragraph.paragraph_format.left_indent.pt
    right = paragraph.paragraph_format.right_indent.pt
    assert left > 200.0
    # The old bug set only the left indent, shifting a centered heading to the
    # right by half the indent. Both indents must keep the block centered.
    assert right > 200.0
    content_left = 30.6 + left
    content_right = 842.0 - 28.4 - right
    assert abs((content_left + content_right) / 2.0 - (310.17 + 531.93) / 2.0) <= 0.5


def test_flow_table_indent_compensates_first_cell_left_padding(tmp_path):
    first = TableCell(
        text="Месяц",
        bbox=(50.52, 100.0, 80.28, 150.0),
        rotation=90.0,
        font_size=11.0,
        font_name="Times New Roman",
        align="left",
        valign="center",
        pad_left=6.0,
        runs=[TextRun(text="Месяц", font_name="Times New Roman", font_size=11.0)],
    )
    second = TableCell(
        text="Данные",
        bbox=(80.28, 100.0, 160.28, 150.0),
        font_size=11.0,
        font_name="Times New Roman",
        align="left",
        valign="center",
        runs=[TextRun(text="Данные", font_name="Times New Roman", font_size=11.0)],
    )
    table = Table(
        rows=[["Месяц", "Данные"]],
        bbox=(50.52, 100.0, 160.28, 150.0),
        col_edges=[50.52, 80.28, 160.28],
        row_edges=[100.0, 150.0],
        cells=[[first, second]],
    )
    body = _body_block(50.52, 369.24)
    block = Block(kind="table", table=table, bbox=(50.52, 100.0, 160.28, 150.0))
    page = Page(
        number=1,
        width=419.52,
        height=595.32,
        blocks=[body, block],
    )
    d = _render_flow(tmp_path, "table-indent.docx", page)
    assert d.tables[0].alignment == WD_TABLE_ALIGNMENT.LEFT
    tbl_pr = d.tables[0]._tbl.tblPr
    ind = tbl_pr.find(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tblInd"
    )
    assert ind is not None
    # The first cell's rotated left padding (~6.9pt = 137 twips) must be added
    # to tblInd: Word places the table border at margin + tblInd - first pad.
    assert 120 <= int(ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}w")) <= 150
