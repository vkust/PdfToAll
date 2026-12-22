"""Regression tests for native formatting detection (justified text, tables, TOC)."""

# ruff: noqa: RUF001

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook
from reportlab.lib import colors
from reportlab.pdfgen import canvas as rl_canvas


def _char(
    text: str,
    x0: float,
    width: float,
    *,
    top: float = 100.0,
    bottom: float = 112.0,
    size: float = 12.0,
    font: str = "TimesNewRomanPSMT",
    upright: bool = True,
    matrix: tuple[float, ...] | None = None,
):
    return {
        "text": text,
        "x0": x0,
        "x1": x0 + width,
        "top": top,
        "bottom": bottom,
        "size": size,
        "fontname": font,
        "upright": upright,
        "matrix": matrix or (size, 0.0, 0.0, size, x0, bottom),
        "non_stroking_color": (0.0,),
    }


def _words_chars(words: list[tuple[str, float]], *, top: float = 100.0, font: str = "TimesNewRomanPSMT"):
    chars = []
    for text, x0 in words:
        x = x0
        for ch in text:
            width = 3.0 if ch == " " else 5.5
            chars.append(_char(ch, x, width, top=top, font=font))
            x += width
    return chars


def _line(text: str, x0: float, x1: float, top: float, *, bold: bool = False, runs=None):
    from pdftoall.ingest import _Line

    return _Line(
        text=text,
        x0=x0,
        x1=x1,
        top=top,
        bottom=top + 12.0,
        size=12.0,
        bold=bold,
        font_name="Times New Roman",
        runs=runs or [],
    )


def test_justified_word_spaces_with_space_glyph_are_not_split():
    from pdftoall.ingest import _lines_from_chars

    # Wide justified gaps after real space glyphs: these are word spaces, not
    # separate columns. Earlier 1.25em splitting tore such lines into blocks.
    chars = [
        _char("А", 40.0, 6.0),
        _char(" ", 46.0, 3.0),
        _char("Б", 86.0, 6.0),
        _char(" ", 92.0, 3.0),
        _char("В", 132.0, 6.0),
        _char(" ", 138.0, 3.0),
        _char("Г", 178.0, 6.0),
    ]
    lines = _lines_from_chars(chars)
    assert len(lines) == 1
    assert lines[0].text == "А Б В Г"

    # Leading spaces of a right-hand column must not hide the column break.
    chars = [
        _char("ISBN", 40.0, 24.0),
        _char(" ", 100.0, 3.0),
        _char(" ", 103.0, 3.0),
        _char("2022", 106.0, 20.0),
    ]
    lines = _lines_from_chars(chars)
    assert len(lines) == 2
    assert [line.text for line in lines] == ["ISBN", "2022"]


def test_justified_paragraph_indent_split_and_inline_bold_start():
    from pdftoall.ingest import _blocks_from_lines
    from pdftoall.model import TextRun

    mixed_runs = [
        TextRun(text="В зимний период", bold=True, font_size=12.0, font_name="Times New Roman"),
        TextRun(text=" отмечается повторяемость явлений", bold=False, font_size=12.0, font_name="Times New Roman"),
    ]
    lines = [
        _line("Первый абзац начинается", 71.0, 369.0, 100.0),
        _line("и продолжается", 50.0, 369.0, 120.0),
        _line("до конца.", 50.0, 180.0, 140.0),
        _line("В зимний период отмечается повторяемость явлений", 71.0, 369.0, 170.0, bold=True, runs=mixed_runs),
        _line("второй строкой абзаца", 50.0, 369.0, 190.0),
        _line("и третьей строкой.", 50.0, 220.0, 210.0),
    ]
    blocks = _blocks_from_lines(lines, 12.0, 419.0)
    assert len(blocks) == 2
    first, second = blocks
    assert first.kind == "paragraph" and first.align == "justify"
    assert first.first_line_indent == pytest.approx(21.0)
    assert not first.bold
    assert second.kind == "paragraph", "inline bold sentence start must not become a heading"
    assert second.bold is False
    assert second.align == "justify"
    assert second.runs[0].bold if second.runs else second.lines[0].runs[0].bold


def test_toc_dot_leader_entries_group_lines_and_stay_left_aligned():
    from pdftoall.ingest import _blocks_from_lines

    lines = [
        _line("ОГЛАВЛЕНИЕ", 50.0, 136.0, 50.0, bold=True),
        _line("ВВЕДЕНИЕ…………………………………………...... 5", 61.0, 363.0, 70.0),
        _line("Глава 1 АРКТИКА — ОСОБЫЙ РЕГИОН", 61.0, 335.0, 84.0),
        _line("РОССИЙСКОЙ ФЕДЕРАЦИИ ………………………. 9", 61.0, 363.0, 98.0),
        _line("1.1 Раздел ………………………………… 15", 78.0, 363.0, 112.0),
    ]
    blocks = _blocks_from_lines(lines, 12.0, 419.5)
    assert [block.kind for block in blocks] == ["heading", "paragraph", "paragraph", "paragraph"]
    assert all(block.align == "left" for block in blocks[1:])
    assert len(blocks[2].lines) == 2
    assert "Глава 1" in blocks[2].text and "9" in blocks[2].text
    assert blocks[3].lines[0].text.startswith("1.1 Раздел")


def test_white_background_rects_do_not_create_tables_or_images(tmp_path):
    from pdftoall.ingest import parse_pdf

    pdf = tmp_path / "white-rects.pdf"
    c = rl_canvas.Canvas(str(pdf), pagesize=(420, 595))
    lines = [
        "First ordinary text line",
        "Second ordinary text line",
        "Third ordinary text line",
        "Fourth ordinary text line",
        "Fifth ordinary text line",
        "Sixth ordinary text line",
    ]
    c.setFont("Times-Roman", 12)
    y = 520
    for text in lines:
        c.setFillColor(colors.white)
        c.rect(40, y - 3, 340, 15, stroke=0, fill=1)
        c.setFillColor(colors.black)
        c.drawString(50, y, text)
        y -= 20
    c.save()

    doc = parse_pdf(str(pdf))
    page = doc.pages[0]
    assert not page.tables
    assert not [block for block in page.blocks if block.kind in ("table", "image")]
    text = page.text
    assert all(line in text for line in lines)


def test_rotated_table_cell_direction_and_xlsx_rotation(tmp_path):
    from pdftoall.model import Block, Document, Page, Table, TableCell
    from pdftoall.render import render_docx, render_pptx, render_xlsx

    table = Table(
        rows=[["Месяц", "Отмены"], ["I", "1"]],
        bbox=(20.0, 40.0, 220.0, 160.0),
        col_edges=[20.0, 120.0, 220.0],
        row_edges=[40.0, 130.0, 160.0],
        cells=[
            [
                TableCell(text="Месяц", rotation=90.0, font_name="Times New Roman", font_size=12.0),
                TableCell(text="Отмены", rotation=90.0, font_name="Times New Roman", font_size=12.0),
            ],
            [
                TableCell(text="I", font_name="Times New Roman", font_size=12.0),
                TableCell(text="1", font_name="Times New Roman", font_size=12.0),
            ],
        ],
        border_color="#000000",
        border_width=0.75,
    )
    doc = Document(
        pages=[
            Page(
                number=1,
                width=419.52,
                height=595.32,
                blocks=[Block(kind="table", bbox=(20.0, 40.0, 220.0, 160.0), table=table)],
            )
        ]
    )
    flow = tmp_path / "rotated-flow.docx"
    layout = tmp_path / "rotated-layout.docx"
    render_docx(doc, str(flow), mode="flow")
    render_docx(doc, str(layout), mode="layout")
    for path in (flow, layout):
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
        assert '<w:textDirection w:val="btLr"/>' in xml

    xlsx = tmp_path / "rotated.xlsx"
    render_xlsx(doc, str(xlsx))
    wb = load_workbook(xlsx)
    ws = wb["P1_T1"]
    assert ws["A1"].alignment.text_rotation == 90
    assert ws["B1"].alignment.text_rotation == 90
    assert ws["A2"].alignment.text_rotation == 0

    pptx = tmp_path / "rotated.pptx"
    render_pptx(doc, str(pptx), title_slides=False)
    from pptx import Presentation

    with zipfile.ZipFile(pptx) as zf:
        slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
    assert 'vert="vert270"' in slide_xml
    assert "<a:lnL" in slide_xml
    cells = [
        [cell.text for cell in shape.table.rows[0].cells]
        for shape in Presentation(pptx).slides[0].shapes
        if shape.has_table
    ]
    assert cells and cells[0][0] == "Месяц"


def test_pptx_table_preserves_merges_lines_and_restarts_title_layout(tmp_path):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    from pdftoall.model import Block, Document, Page, Table, TableCell
    from pdftoall.render import render_pptx

    table = Table(
        rows=[["Заголовок", ""], ["Первая\nВторая", "1"]],
        bbox=(20.0, 40.0, 220.0, 140.0),
        col_edges=[20.0, 120.0, 220.0],
        row_edges=[40.0, 70.0, 100.0],
        cells=[
            [
                TableCell(text="Заголовок", colspan=2, font_size=10.0, align="center"),
                None,
            ],
            [
                TableCell(text="Первая\nВторая", font_size=10.0),
                TableCell(text="1", font_size=10.0, align="center"),
            ],
        ],
        border_color="#000000",
        border_width=0.5,
    )
    doc = Document(
        title="Название",
        pages=[
            Page(
                number=1,
                width=419.52,
                height=595.32,
                blocks=[Block(kind="table", bbox=(20.0, 40.0, 220.0, 140.0), table=table)],
            )
        ],
    )
    out = tmp_path / "merged-table.pptx"
    render_pptx(doc, str(out))
    prs = Presentation(out)
    assert len(prs.slides) == 2
    cover = prs.slides[0]
    texts = [shape.text_frame.text for shape in cover.shapes if shape.has_text_frame]
    assert texts[0] == "Название" and "Converted from PDF · 1 pages" in texts[1]
    assert all(shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX for shape in cover.shapes)
    slide = prs.slides[1]
    table_shape = next(shape for shape in slide.shapes if shape.has_table)
    ppt_table = table_shape.table
    assert ppt_table.cell(0, 0).is_merge_origin
    assert ppt_table.cell(0, 1).is_spanned
    assert ppt_table.cell(1, 0).text in ("Первая\nВторая", "Первая\vВторая")
    with zipfile.ZipFile(out) as zf:
        slide_xml = zf.read("ppt/slides/slide2.xml").decode("utf-8")
    assert 'gridSpan="2"' in slide_xml
    assert "<a:br/>" in slide_xml
    assert "<a:lnL w=" in slide_xml
    assert "tableStyleId" in slide_xml


def test_pptx_table_split_threshold_keeps_14_rows_and_repeats_header():
    from pdftoall.render.pptx import MAX_TABLE_ROWS, _table_chunks

    assert MAX_TABLE_ROWS == 16
    fourteen = [["Заголовок", "Значение"], *[[f"Строка {i}", str(i)] for i in range(1, 14)]]
    assert len(fourteen) == 14
    assert _table_chunks(fourteen) == [fourteen]

    eighteen = [["Заголовок", "Значение"], *[[f"Строка {i}", str(i)] for i in range(1, 18)]]
    chunks = _table_chunks(eighteen)
    assert [len(chunk) for chunk in chunks] == [16, 3]
    assert all(chunk[0] == ["Заголовок", "Значение"] for chunk in chunks)
    assert chunks[0][1][0] == "Строка 1"
    assert chunks[1][1][0] == "Строка 16"


def test_desktop_pptx_preview_is_wired_before_text_fallback():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "desktop" / "web" / "app.js").read_text(encoding="utf-8")
    preview_js = (root / "desktop" / "web" / "pptx-preview.js").read_text(encoding="utf-8")
    styles_css = (root / "desktop" / "web" / "styles.css").read_text(encoding="utf-8")
    assert "import { tryRenderPptxPreview } from './pptx-preview.js';" in app_js
    assert app_js.index("tryRenderPptxPreview(bytes, container)") < app_js.index(
        "window.fflate.unzipSync(data)"
    )
    assert "gridSpan" in preview_js and "rowSpan" in preview_js
    assert 'vert270' in preview_js and "vertical-rl" in preview_js
    assert "pptx-canvas" in styles_css and "pp-vtext" in styles_css


def test_flow_numbered_lists_restart_per_list(tmp_path):
    from docx import Document as DocxDocument

    from pdftoall.model import Block, Document, Page
    from pdftoall.render import render_docx

    def bullet(marker: str, text: str, top: float) -> Block:
        return Block(
            kind="bullet",
            text=text,
            marker=marker,
            bbox=(50.0, top, 350.0, top + 12.0),
            font_size=12.0,
            font_name="Times New Roman",
        )

    blocks = [
        bullet("1.", "First question", 60.0),
        bullet("2.", "Second question", 80.0),
        Block(
            kind="paragraph",
            text="A separating paragraph.",
            bbox=(50.0, 110.0, 350.0, 122.0),
            font_size=12.0,
            font_name="Times New Roman",
        ),
        bullet("1.", "Another first item", 140.0),
        bullet("2.", "Another second item", 160.0),
    ]
    doc = Document(pages=[Page(number=1, width=419.52, height=595.32, blocks=blocks)])
    out = tmp_path / "restart.docx"
    render_docx(doc, str(out), mode="flow")
    d = DocxDocument(out)
    numbered = [p for p in d.paragraphs if p.style.name == "List Number"]
    assert len(numbered) == 4
    num_ids = [p._p.xml.split("<w:numId")[1].split("/>")[0] for p in numbered]
    assert num_ids[0] != num_ids[2], "separate numbered lists must use different w:num ids"
    assert num_ids[0] == num_ids[1] and num_ids[2] == num_ids[3]
    with zipfile.ZipFile(out) as zf:
        numbering = zf.read("word/numbering.xml").decode("utf-8")
    assert numbering.count("<w:startOverride") >= 2
