"""Regression tests for geometry-faithful flow DOCX output."""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from pdftoall.model import (
    Block,
    Document,
    ImageAsset,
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


def test_flow_merges_same_row_fragments_across_blocks(tmp_path):
    item = Block(
        kind="bullet",
        text="Сайт ФГБУ «Авиаметтелеком Росгидромета» [Электронный ресурс] URL:",  # noqa: RUF001
        marker="20.",
        bbox=(50.3, 90.8, 369.6, 127.8),
        font_size=12.0,
        font_name="Times New Roman",
        align="justify",
        lines=[
            _line(
                "20. Сайт ФГБУ «Авиаметтелеком Росгидромета»",
                (71.6, 90.8, 369.6, 107.0),
                103.32,
            ),
            _line("[Электронный", (50.3, 111.6, 124.0, 127.8), 124.08),
        ],
    )
    tail = Block(
        kind="paragraph",
        text="ресурс] URL: http://www.aviamettelecom.ru/",  # noqa: RUF001
        bbox=(50.3, 111.6, 367.1, 148.4),
        font_size=12.0,
        font_name="Times New Roman",
        align="left",
        lines=[
            _line("ресурс]", (213.9, 111.6, 251.9, 127.8), 124.08),  # noqa: RUF001
            _line(
                "http://www.aviamettelecom.ru/",
                (50.3, 132.2, 367.1, 148.4),
                144.72,
            ),
        ],
    )
    url = Block(
        kind="paragraph",
        text="URL:",
        bbox=(342.0, 111.6, 369.2, 127.8),
        font_size=12.0,
        font_name="Times New Roman",
        align="right",
        lines=[_line("URL:", (342.0, 111.6, 369.2, 127.8), 124.08)],
    )
    page = Page(
        number=1,
        width=419.52,
        height=595.32,
        blocks=[_body_block(), item, tail, url],
    )
    d = _render_flow(tmp_path, "same-row.docx", page)
    matching = [p for p in d.paragraphs if "Электронный" in p.text]
    assert len(matching) == 1
    merged = matching[0]
    assert "ресурс]" in merged.text and "URL:" in merged.text  # noqa: RUF001
    assert (
        merged.text.index("Электронный")
        < merged.text.index("ресурс]")  # noqa: RUF001
        < merged.text.index("URL:")
    )


def _patch_measure(monkeypatch, width_per_char: float = 6.0):
    import pdftoall.render.docx_layout as docx_layout

    def fake_measure(text, font_name, size, bold, italic):
        return len(text or "") * width_per_char

    monkeypatch.setattr(docx_layout, "_measure_word_width", fake_measure)


def test_flow_exact_word_spacing_reproduces_uneven_source_gaps(tmp_path, monkeypatch):
    _patch_measure(monkeypatch, 6.0)
    line = _line("Alpha Beta Gamma", (50.0, 90.0, 260.0, 107.0), 103.0)
    line.word_boxes = [(50.0, 80.0), (120.0, 150.0), (220.0, 260.0)]
    block = Block(
        kind="paragraph",
        text=line.text,
        align="left",
        bbox=(50.0, 90.0, 260.0, 107.0),
        font_size=12.0,
        font_name="Times New Roman",
        lines=[line],
    )
    page = Page(number=1, width=411.02, height=581.10, blocks=[_body_block(), block])
    d = _render_flow(tmp_path, "exact-gaps.docx", page)
    paragraph = next(p for p in d.paragraphs if "Alpha" in p.text)
    assert paragraph.text == "Alpha Beta Gamma"
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.LEFT
    run_spacings = [
        int(spacing.get(qn("w:val")))
        for spacing in paragraph._p.iter(qn("w:spacing"))
        if spacing.getparent().tag == qn("w:rPr")
    ]
    # gap1: target 40pt - natural 6pt = 680 twips; gap2: 70pt - 6pt = 1280.
    assert 680 in run_spacings
    assert 1280 in run_spacings
    # The exact plan gives each word its own spacing instead of stretching
    # the whole line uniformly when a justification gap is uneven.
    assert 30 in run_spacings


def test_flow_numbered_bullet_does_not_duplicate_marker_without_dot(tmp_path):
    line = _line("12 Морозов В. Н.", (71.6, 136.4, 369.3, 152.6), 149.1)  # noqa: RUF001
    block = Block(
        kind="bullet",
        text=line.text,
        marker="12.",
        bbox=(71.6, 136.4, 369.3, 152.6),
        font_size=12.0,
        font_name="Times New Roman",
        lines=[line],
    )
    page = Page(number=1, width=419.52, height=595.32, blocks=[_body_block(), block])
    d = _render_flow(tmp_path, "marker-dedupe.docx", page)
    paragraph = next(p for p in d.paragraphs if "Морозов" in p.text)
    assert paragraph.text.startswith("12 Морозов")
    assert "12. 12" not in paragraph.text


def test_flow_superscript_run_gets_word_position_shift(tmp_path):
    line = TextLine(
        text="x2",
        bbox=(50.0, 90.0, 65.0, 103.0),
        baseline=100.0,
        font_size=12.0,
        font_name="Times New Roman",
        runs=[
            TextRun(text="x", font_name="Times New Roman", font_size=12.0),
            TextRun(text="2", font_name="Times New Roman", font_size=8.0, rise=5.0),
        ],
    )
    block = Block(
        kind="paragraph",
        text="x2",
        bbox=(50.0, 90.0, 65.0, 103.0),
        font_size=12.0,
        font_name="Times New Roman",
        lines=[line],
    )
    page = Page(number=1, width=411.02, height=581.10, blocks=[_body_block(), block])
    out = tmp_path / "rise.docx"
    render_docx(Document(pages=[page]), str(out), mode="flow")
    import zipfile

    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert '<w:position w:val="10"/>' in xml


def test_flow_variable_baselines_split_into_line_paragraphs(tmp_path, monkeypatch):
    _patch_measure(monkeypatch, 6.0)
    lines = []
    for index, baseline in enumerate([100.0, 121.0, 140.0, 160.0]):
        text = f"Line{index} alpha beta"
        line = _line(text, (50.0, baseline - 10.0, 200.0, baseline + 3.0), baseline)
        x = 50.0
        boxes = []
        for word in text.split():
            width = len(word) * 6.0
            boxes.append((x, x + width))
            x += width + 6.0
        line.word_boxes = boxes
        lines.append(line)
    block = Block(
        kind="paragraph",
        text=" ".join(line.text for line in lines),
        align="justify",
        bbox=(50.0, 90.0, 200.0, 163.0),
        font_size=12.0,
        font_name="Times New Roman",
        lines=lines,
    )
    page = Page(number=1, width=411.02, height=581.10, blocks=[_body_block(), block])
    d = _render_flow(tmp_path, "variable-baselines.docx", page)
    split_paragraphs = [p for p in d.paragraphs if p.text.startswith("Line")]
    assert [p.text for p in split_paragraphs] == [line.text for line in lines]


def test_flow_pure_horizontal_background_becomes_native_paragraph_border(tmp_path):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 20, 90, 20), fill=(0, 0, 0, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    background = ImageAsset(data=buffer.getvalue(), ext="png", width=100, height=50)
    page = Page(
        number=1,
        width=200.0,
        height=100.0,
        blocks=[_body_block(20.0, 180.0)],
        background=background,
    )
    out = tmp_path / "rules.docx"
    render_docx(Document(pages=[page]), str(out), mode="flow")
    import zipfile

    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "<w:pBdr>" in xml and "<w:bottom" in xml
    assert "<wp:anchor" not in xml
    assert "<w:drawing" not in xml
