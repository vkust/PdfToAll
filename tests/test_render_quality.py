"""Regression tests for the defects confirmed on 17.12.2026.

Every test opens the produced Office file (or checks CLI/API behaviour) rather
than asserting that a file merely exists.
"""

from __future__ import annotations

import io
import subprocess
import sys
import zipfile
from io import BytesIO
from itertools import pairwise
from pathlib import Path

import pytest
from docx import Document as Docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from openpyxl import load_workbook
from PIL import Image as PILImage
from PIL import ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from pdftoall import (
    Block,
    Document,
    ImageAsset,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
    convert,
    parse,
)
from pdftoall.cli import main
from pdftoall.convert import PDFInputError
from pdftoall.ingest import _is_bullet
from pdftoall.render import render_docx, render_pptx, render_xlsx
from pdftoall.render.docx_layout import estimate_font_size
from pdftoall.render.pptx import _layout
from pdftoall.render.xlsx import DECIMAL_FORMAT, _parse_number


def _doc(blocks: list[Block], title: str = "", width: float = 595.0, height: float = 842.0) -> Document:
    return Document(pages=[Page(number=1, width=width, height=height, blocks=blocks)], title=title)


def _docx_text(d) -> str:
    """Every w:t in the DOCX, including text boxes and table cells."""
    return "".join(node.text or "" for node in d.element.body.iter(qn("w:t")))


def _anchors(d) -> list:
    return list(d.element.body.iter(qn("wp:anchor")))


# --------------------------------------------------------------------------- XLSX numbers


@pytest.mark.parametrize(
    ("raw", "expected", "number_format"),
    [
        ("1,234", 1234.0, DECIMAL_FORMAT),
        ("1,234.56", 1234.56, DECIMAL_FORMAT),
        ("1 234,56", 1234.56, DECIMAL_FORMAT),
        ("1.234,56", 1234.56, DECIMAL_FORMAT),
        ("1 234", 1234.0, DECIMAL_FORMAT),
        ("12 400", 12400.0, DECIMAL_FORMAT),
        ("1.234", 1.234, DECIMAL_FORMAT),
        ("1,234,567", 1234567.0, DECIMAL_FORMAT),
        ("0,125", 0.125, DECIMAL_FORMAT),
        ("-5", -5.0, DECIMAL_FORMAT),
        ("31%", 0.31, "0%"),
        ("2.5%", 0.025, "0.0%"),
    ],
)
def test_parse_number_both_locales(raw, expected, number_format):
    value, fmt = _parse_number(raw)
    assert value == pytest.approx(expected)
    assert fmt == number_format


@pytest.mark.parametrize("raw", ["4.1M", "1,23.45", "n/a", "", "12% lead"])
def test_parse_number_leaves_text(raw):
    value, fmt = _parse_number(raw)
    assert value == raw
    assert fmt is None


def test_xlsx_numbers_and_formats(tmp_path):
    table = Table(
        rows=[
            ["Region", "Plan", "Share"],
            ["A", "1,234", "31%"],
            ["B", "1 234,56", "2.5%"],
            ["C", "4.1M", "98%"],
        ]
    )
    out = tmp_path / "numbers.xlsx"
    render_xlsx(_doc([Block(kind="table", table=table, bbox=(10, 10, 500, 100))]), str(out))
    wb = load_workbook(out)
    ws = wb[wb.sheetnames[1]]
    assert ws["A1"].value == "Region"
    assert ws["B2"].value == 1234.0
    assert isinstance(ws["B2"].value, (int, float)) and not isinstance(ws["B2"].value, str)
    assert ws["C2"].value == pytest.approx(0.31)
    assert ws["C2"].number_format == "0%"
    assert ws["B3"].value == pytest.approx(1234.56)
    assert ws["C3"].value == pytest.approx(0.025)
    assert ws["C3"].number_format == "0.0%"
    assert ws["B4"].value == "4.1M"
    assert ws["C4"].value == pytest.approx(0.98)


# --------------------------------------------------------------------------- DOCX layout fidelity


def _png_bytes(width: int = 80, height: int = 40) -> bytes:
    buffer = BytesIO()
    PILImage.new("RGB", (width, height), "blue").save(buffer, format="PNG")
    return buffer.getvalue()


def test_docx_layout_page_setup_textboxes_floating_table(tmp_path):
    image = ImageAsset(data=_png_bytes(), ext="png", width=80, height=40)
    table = Table(
        rows=[["Region", "Q1"], ["EMEA", "12400"]],
        bbox=(148, 300, 448, 350),
        col_edges=[148, 248, 448],
        row_edges=[300, 325, 350],
        cells=[
            [
                TableCell(
                    text="Region",
                    fill="#1F2937",
                    color="#FFFFFF",
                    bold=True,
                    align="left",
                    pad_left=4,
                    font_size=10,
                    font_name="Arial",
                ),
                TableCell(
                    text="Q1",
                    fill="#1F2937",
                    color="#FFFFFF",
                    bold=True,
                    align="left",
                    pad_left=4,
                    font_size=10,
                ),
            ],
            [
                TableCell(text="EMEA", align="left", pad_left=4, font_size=10),
                TableCell(text="12400", align="right", pad_right=4, font_size=10),
            ],
        ],
        border_color="#94A3B8",
        border_width=0.4,
    )
    heading_line = TextLine(
        text="Quarterly Operations Review",
        bbox=(197, 50, 398, 75),
        font_size=20.0,
        bold=True,
        font_name="Times New Roman",
        runs=[
            TextRun(
                text="Quarterly Operations Review",
                font_size=20.0,
                bold=True,
                font_name="Times New Roman",
            )
        ],
    )
    body_line = TextLine(
        text="Body paragraph that is long enough to dominate the body font size calculation.",
        bbox=(60, 100, 520, 112),
        font_size=10.0,
        font_name="Arial",
        runs=[
            TextRun(
                text="Body paragraph that is long enough to dominate the body font size calculation.",
                font_size=10.0,
                font_name="Arial",
            )
        ],
    )
    blocks = [
        Block(
            kind="heading",
            text="Quarterly Operations Review",
            bbox=(197, 50, 398, 75),
            level=1,
            font_size=20.0,
            bold=True,
            font_name="Times New Roman",
            lines=[heading_line],
        ),
        Block(
            kind="paragraph",
            text=body_line.text,
            bbox=(60, 100, 520, 112),
            font_size=10.0,
            font_name="Arial",
            lines=[body_line],
        ),
        Block(kind="image", bbox=(197, 150, 398, 250), image=image),
        Block(kind="table", table=table, bbox=(148, 300, 448, 350)),
    ]
    out = tmp_path / "layout.docx"
    render_docx(_doc(blocks), str(out))

    d = Docx(out)
    section = d.sections[0]
    assert section.page_width.pt == pytest.approx(595.0, abs=0.5)
    assert section.page_height.pt == pytest.approx(842.0, abs=0.5)
    assert section.left_margin.pt == pytest.approx(0.0, abs=0.1)

    xml = d.element.xml
    # Two positioned VML text boxes with real Word paragraphs/runs inside.
    assert xml.count("<w:txbxContent") == 2
    assert 'margin-left:197.00pt;margin-top:50.00pt' in xml
    assert 'margin-left:60.00pt;margin-top:100.00pt' in xml
    assert 'w:ascii="Times New Roman"' in xml
    assert '<w:b/>' in xml and '<w:sz w:val="40"/>' in xml
    assert 'w:ascii="Arial"' in xml and '<w:sz w:val="20"/>' in xml

    # Image is an anchored picture at its PDF bbox (not an inline flow shape).
    anchors = _anchors(d)
    assert len(anchors) == 1
    extent = anchors[0].find(qn("wp:extent"))
    assert int(extent.get("cx")) == pytest.approx(201 * 12700, abs=2)
    assert int(extent.get("cy")) == pytest.approx(100 * 12700, abs=2)
    pos_h = anchors[0].find(qn("wp:positionH")).find(qn("wp:posOffset"))
    pos_v = anchors[0].find(qn("wp:positionV")).find(qn("wp:posOffset"))
    assert int(pos_h.text) == pytest.approx(197 * 12700, abs=2)
    assert int(pos_v.text) == pytest.approx(150 * 12700, abs=2)
    assert len(d.inline_shapes) == 0

    # Floating table: page coordinates, fixed grid widths, fills, colors and borders.
    table_obj = d.tables[0]
    assert table_obj.cell(0, 0).text == "Region"
    assert table_obj.cell(1, 1).text == "12400"
    # Word positions the first cell content edge at tblpX; add the 4pt first-cell
    # padding and 0.34pt Word rounding calibration (148 + 4 + 0.34 = 152.34pt =
    # 3047 twips; tblpY uses the -0.26pt vertical calibration).
    assert 'w:tblpX="3047" w:tblpY="5995"' in xml
    assert '<w:gridCol w:w="2000"/>' in xml and '<w:gridCol w:w="4000"/>' in xml
    assert 'w:fill="1F2937"' in xml
    assert '<w:color w:val="FFFFFF"/>' in xml
    assert 'w:color="94A3B8"' in xml
    assert '<w:jc w:val="right"/>' in xml


def test_docx_flow_page_setup_fonts_alignment_and_sizes(tmp_path):
    image = ImageAsset(data=_png_bytes(), ext="png", width=80, height=40)
    table = Table(rows=[["Region", "Q1"], ["EMEA", "12400"]], bbox=(148, 300, 448, 350))
    blocks = [
        Block(
            kind="heading",
            text="Quarterly Operations Review",
            bbox=(197, 50, 398, 75),
            level=1,
            font_size=20.0,
            bold=True,
            font_name="Times New Roman",
        ),
        Block(
            kind="paragraph",
            text="Body paragraph that is long enough to dominate the body font size calculation on the page.",
            bbox=(60, 100, 520, 112),
            font_size=10.0,
            font_name="Arial",
        ),
        Block(kind="image", bbox=(197, 150, 398, 250), image=image),
        Block(kind="table", table=table, bbox=(148, 300, 448, 350)),
    ]
    out = tmp_path / "layout-flow.docx"
    render_docx(_doc(blocks), str(out), mode="flow")

    d = Docx(out)
    section = d.sections[0]
    assert section.page_width.pt == pytest.approx(595.0, abs=0.5)
    assert section.page_height.pt == pytest.approx(842.0, abs=0.5)
    assert section.left_margin.pt == pytest.approx(60.0, abs=1.0)
    assert section.right_margin.pt == pytest.approx(75.0, abs=1.0)
    assert d.styles["Normal"].font.size.pt == pytest.approx(10.0)
    assert d.styles["Normal"].font.name == "Arial"

    heading = next(p for p in d.paragraphs if p.text == "Quarterly Operations Review")
    assert heading.style.name == "Heading 1"
    assert heading.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert heading.runs[0].font.name == "Times New Roman"
    assert heading.runs[0].font.size.pt == pytest.approx(20.0)

    body = next(p for p in d.paragraphs if p.text.startswith("Body paragraph"))
    assert body.runs[0].font.name == "Arial"
    assert body.runs[0].font.size.pt == pytest.approx(10.0)
    assert body.alignment == WD_ALIGN_PARAGRAPH.LEFT

    image_par = next(p for p in d.paragraphs if p._p.xpath(".//w:drawing"))
    # Flow keeps the image at its PDF x position (197pt) with a left indent
    # instead of re-centering a synthetic paragraph.
    assert image_par.alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert image_par.paragraph_format.left_indent.pt == pytest.approx(137.0, abs=1.5)
    assert d.inline_shapes[0].width.pt == pytest.approx(201.0, abs=1.0)
    assert d.inline_shapes[0].height.pt == pytest.approx(100.0, abs=1.0)

    table_obj = d.tables[0]
    # Tables use explicit left indent from tblInd so Word honours their PDF x.
    assert table_obj.alignment == WD_TABLE_ALIGNMENT.LEFT
    assert table_obj.columns[0].width.pt == pytest.approx(150.0, abs=1.0)
    assert table_obj.cell(0, 0).text == "Region"


def test_docx_flow_background_layer_skips_table_graphics(tmp_path):
    def png_bytes(*, decoration: bool) -> bytes:
        image = PILImage.new("RGBA", (200, 200), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        if decoration:
            draw.rectangle([10, 150, 60, 156], fill=(200, 0, 0, 255))
        draw.rectangle([50, 50, 110, 90], fill=(31, 41, 55, 255))
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=True)
        return out.getvalue()

    def render(background: bytes, name: str) -> Path:
        table = Table(
            rows=[["A", "B"], ["C", "D"]],
            bbox=(40, 40, 120, 100),
            col_edges=[40, 80, 120],
            row_edges=[40, 70, 100],
        )
        page = Page(
            number=1,
            width=200,
            height=200,
            blocks=[Block(kind="table", bbox=(40, 40, 120, 100), table=table)],
            background=ImageAsset(data=background, ext="png", width=200, height=200),
        )
        out = tmp_path / name
        render_docx(Document(pages=[page]), str(out), mode="flow")
        return out

    table_only = render(png_bytes(decoration=False), "table-only.docx")
    with zipfile.ZipFile(table_only) as zf:
        assert not [n for n in zf.namelist() if n.startswith("word/media/")]

    with_decoration = render(png_bytes(decoration=True), "table-and-decoration.docx")
    with zipfile.ZipFile(with_decoration) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media) == 1
        masked = PILImage.open(io.BytesIO(zf.read(media[0]))).convert("RGBA")
    assert masked.getpixel((80, 70))[3] == 0
    assert masked.getpixel((30, 153))[3] > 0


def test_estimate_font_size_for_ocr_blocks():
    phrase = "The quick brown fox jumps over the lazy dog while regional teams review quarterly figures. "
    body = estimate_font_size(phrase * 5, 351.8, 89.7, default=10.0)
    assert body == pytest.approx(10.5, abs=1.0)
    title = estimate_font_size("QUARTERLY OPERATIONS REVIEW SUMMARY", 213.3, 8.5, default=10.0)
    assert title == pytest.approx(9.5, abs=1.0)


def test_docx_layout_native_fidelity_and_flow_mode(sample_pdf, tmp_path):
    path = convert(sample_pdf, str(tmp_path), ("docx",))["docx"]
    d = Docx(path)
    text = _docx_text(d)
    assert "Quarterly Operations Review" in text
    assert "Order volume up 18 percent year over year." in text
    assert "● Order volume" not in text  # symbol bullet is drawn as a VML oval
    assert len(d.tables) == 2
    assert d.tables[0].cell(0, 0).text.strip() == "Region"
    assert len(d.sections) == 3
    xml = d.element.xml
    assert xml.count("<w:txbxContent") >= 10
    assert xml.count("<v:oval") == 3
    # ZapfDingbats bullet ink geometry and text start after the marker.
    assert 'margin-left:63.33pt;margin-top:233.98pt;width:8.66pt;height:8.66pt' in xml
    assert 'margin-left:80.69pt;margin-top:232.76pt' in xml
    assert xml.count("<w:tblpPr ") == 2
    assert 'w:fill="1F2937"' in xml
    assert '<w:color w:val="FFFFFF"/>' in xml
    assert 'w:color="94A3B8"' in xml
    assert '<w:jc w:val="right"/>' in xml
    # Word positions cell content at tblpX: 99.21 + 6pt cell padding + 0.34pt calibration.
    assert 'w:tblpX="2111"' in xml and 'w:tblpY="6729"' in xml
    assert 'w:tblpX="3245"' in xml and 'w:tblpY="2489"' in xml
    assert d.styles["Normal"].font.name == "Arial"
    # Native tables render their own borders/fills; no duplicated decoration layer.
    assert len(_anchors(d)) == 0

    flow_path = convert(sample_pdf, str(tmp_path), ("docx",), stem="sample-flow", docx_mode="flow")["docx"]
    flow = Docx(flow_path)
    styles = {p.style.name for p in flow.paragraphs}
    assert any(s.startswith("Heading") for s in styles), styles
    assert "List Bullet" in styles
    assert len(flow.tables) == 2
    assert len(flow.inline_shapes) == 0


def test_docx_layout_keeps_furniture_while_text_api_filters_it(header_footer_pdf, tmp_path):
    doc = parse(header_footer_pdf)
    assert "Confidential" not in doc.pages[0].text
    assert any("Confidential" in block.text for block in doc.pages[0].furniture)
    path = convert(header_footer_pdf, str(tmp_path), ("docx",))["docx"]
    text = _docx_text(Docx(path))
    assert "Quarterly Report - Confidential" in text
    assert "Page 1" in text and "Page 2" in text
    flow_path = convert(header_footer_pdf, str(tmp_path), ("docx",), stem="flow", docx_mode="flow")["docx"]
    flow = Docx(flow_path)
    flow_text = _docx_text(flow)
    # Flow keeps headers/footers/page numbers as page-anchored shapes so the
    # rendered result still matches the original PDF.
    assert "Confidential" in flow_text
    assert "Page 1" in flow_text and "Page 2" in flow_text
    assert flow.element.xml.count("<w:txbxContent") >= 2


def test_native_lines_and_table_styles_extracted(sample_pdf):
    doc = parse(sample_pdf)
    heading = next(b for b in doc.pages[0].blocks if b.kind == "heading" and b.text.startswith("Quarterly"))
    assert heading.font_name == "Arial" and heading.font_size == pytest.approx(20.0)
    assert heading.bold and heading.color == "#000000"
    assert len(heading.lines) == 1 and heading.lines[0].runs[0].text == "Quarterly Operations Review"
    assert heading.lines[0].runs[0].bold and heading.lines[0].runs[0].font_size == pytest.approx(20.0)

    table = next(b.table for b in doc.pages[0].blocks if b.kind == "table")
    assert table.border_color == "#94A3B8" and table.border_width == pytest.approx(0.4, abs=0.05)
    assert table.col_edges == pytest.approx([99.21, 212.6, 283.46, 354.33, 425.2, 496.06], abs=0.2)
    assert table.row_edges == pytest.approx([336.69, 354.69, 372.69, 390.69, 408.69], abs=0.2)
    header = table.cells[0][0]
    assert header and header.fill == "#1F2937" and header.color == "#FFFFFF"
    assert header.bold and header.font_size == pytest.approx(9.0)
    assert header.align == "left" and header.text == "Region"
    data = table.cells[1][1]
    assert data and data.align == "right" and data.color == "#000000"
    assert data.text == "12 400" and 0.0 <= data.pad_right < 8.0
    # Native table borders/fills live in the table itself, not in a background layer.
    assert doc.pages[0].background is None
    bullet = next(b for b in doc.pages[0].blocks if b.kind == "bullet")
    assert bullet.marker == "●" and bullet.marker_font == "ZapfDingbats"
    assert bullet.marker_size == pytest.approx(12.0)
    assert bullet.marker_bbox == pytest.approx((62.69, 230.69, 71.81, 242.69), abs=0.1)
    assert bullet.marker_body_bbox == pytest.approx((80.69, 232.76, 274.66, 242.76), abs=0.1)


def test_docx_native_font_names_extracted(sample_pdf):
    doc = parse(sample_pdf, engine="native")
    text_blocks = [block for page in doc.pages for block in page.blocks if block.text]
    assert any(block.font_name for block in text_blocks)
    assert all(block.font_name in ("Arial", "Times New Roman", "Helvetica", "") for block in text_blocks)


# --------------------------------------------------------------------------- PPTX geometry


def test_pptx_uniform_scale_and_font_sizes(tmp_path):
    blocks = [
        Block(kind="heading", text="Quarterly Operations Review", bbox=(63, 66.8, 337, 86.8), font_size=20.0),
        Block(kind="paragraph", text="Prepared by the operations team.", bbox=(63, 98.8, 361, 108.8), font_size=10.0),
        Block(kind="paragraph", text="Next line of the body.", bbox=(63, 112.8, 361, 122.8), font_size=10.0),
    ]
    page = _doc(blocks).pages[0]
    out = tmp_path / "geometry.pptx"
    render_pptx(_doc(blocks), str(out))

    scale, offset_x, offset_y = _layout(page)
    assert page.width * scale <= 13.333 + 1e-6
    assert page.height * scale <= 7.5 + 1e-6
    assert offset_x == pytest.approx((13.333 - page.width * scale) / 2)
    assert offset_y == pytest.approx((7.5 - page.height * scale) / 2)

    prs = Presentation(out)
    slide = prs.slides[0]
    shapes = sorted((sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text), key=lambda sh: sh.top)
    assert len(shapes) == 3
    assert shapes[0].top / 914400 == pytest.approx(offset_y + 66.8 * scale, abs=0.002)
    assert shapes[0].left / 914400 == pytest.approx(offset_x + 63 * scale, abs=0.002)
    assert shapes[0].width / 914400 == pytest.approx((337 - 63) * scale, abs=0.002)
    sizes = [sh.text_frame.paragraphs[0].runs[0].font.size.pt for sh in shapes]
    assert sizes[0] == pytest.approx(20.0 * scale * 72.0, abs=0.05)
    assert sizes[1] == pytest.approx(10.0 * scale * 72.0, abs=0.05)
    assert sizes[2] == pytest.approx(10.0 * scale * 72.0, abs=0.05)
    # With the old anisotropic scale the first line (12.8pt -> 0.21in) overlapped the next block.
    for upper, lower in pairwise(shapes):
        font_pt = upper.text_frame.paragraphs[0].runs[0].font.size.pt
        assert upper.top / 914400 + font_pt * 1.2 / 72 <= lower.top / 914400 + 1e-3


def test_pptx_keeps_list_markers(tmp_path):
    blocks = [
        Block(kind="bullet", text="First bullet", marker="•", bbox=(63, 100, 300, 112), font_size=10),
        Block(kind="bullet", text="Step one", marker="1.", bbox=(63, 114, 300, 126), font_size=10),
    ]
    out = tmp_path / "lists.pptx"
    render_pptx(_doc(blocks), str(out))
    slide = Presentation(out).slides[0]
    texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
    assert "• First bullet" in texts
    assert "1. Step one" in texts


def test_pptx_groups_multiline_blocks_into_one_textbox(tmp_path):
    import zipfile

    from pptx.enum.text import PP_ALIGN

    paragraph = Block(
        kind="paragraph",
        text="First visual line Second visual line Third visual line",
        bbox=(50, 100, 360, 152),
        font_size=12.0,
        font_name="Times New Roman",
        align="justify",
        first_line_indent=20.0,
        lines=[
            TextLine(
                text="First visual line",
                bbox=(70, 100, 360, 112),
                font_size=12.0,
                font_name="Times New Roman",
                runs=[
                    TextRun(text="First ", bold=True),
                    TextRun(text="visual line"),
                ],
            ),
            TextLine(
                text="Second visual line",
                bbox=(50, 120, 360, 132),
                font_size=12.0,
                font_name="Times New Roman",
            ),
            TextLine(
                text="Third visual line",
                bbox=(50, 140, 240, 152),
                font_size=12.0,
                font_name="Times New Roman",
            ),
        ],
    )
    heading = Block(
        kind="heading",
        text="Centered Heading",
        bbox=(205, 40, 295, 72),
        font_size=16.0,
        font_name="Times New Roman",
        align="center",
        lines=[
            TextLine(text="Centered", bbox=(205, 40, 295, 52), font_size=16.0),
            TextLine(text="Heading", bbox=(210, 58, 290, 70), font_size=16.0),
        ],
    )
    out = tmp_path / "grouped-lines.pptx"
    render_pptx(_doc([paragraph, heading]), str(out), title_slides=False)
    slide = Presentation(out).slides[0]
    text_shapes = [sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text]
    assert len(text_shapes) == 2, "each logical paragraph/heading must be one textbox, not one per line"
    para_shape = next(sh for sh in text_shapes if "First visual line" in sh.text_frame.text)
    para = para_shape.text_frame.paragraphs[0]
    assert len(para_shape.text_frame.paragraphs) == 1
    assert "Second visual line" in para_shape.text_frame.text
    assert "Third visual line" in para_shape.text_frame.text
    assert para.alignment == PP_ALIGN.JUSTIFY
    assert para.line_spacing is not None
    assert para.runs[0].font.bold is True
    heading_shape = next(sh for sh in text_shapes if "Centered" in sh.text_frame.text)
    assert len(heading_shape.text_frame.paragraphs) == 1
    assert heading_shape.text_frame.paragraphs[0].alignment == PP_ALIGN.CENTER
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
    assert xml.count("<a:br/>") == 3
    assert 'algn="just"' in xml and 'algn="ctr"' in xml
    assert 'indent="' in xml


def test_pptx_long_table_continues_without_truncation(tmp_path):
    header = [f"Header {c}" for c in range(10)]
    body = [[f"r{r}c{c}" for c in range(10)] for r in range(1, 20)]
    table = Table(rows=[header, *body])
    out = tmp_path / "long-table.pptx"
    render_pptx(_doc([Block(kind="table", table=table, bbox=(30, 60, 560, 780))]), str(out))

    prs = Presentation(out)
    tables = [sh.table for s in prs.slides for sh in s.shapes if sh.has_table]
    assert len(prs.slides) == 2
    assert len(tables) == 2
    assert all(len(t.columns) == 10 for t in tables)
    assert sum(len(t.rows) for t in tables) == len(body) + 2  # header repeated on the continuation slide
    cells = [t.cell(r, c).text for t in tables for r in range(len(t.rows)) for c in range(len(t.columns))]
    assert cells.count("Header 9") == 2
    assert "r1c0" in cells and "r19c9" in cells
    assert "r12c9" in cells  # row 12 used to be silently dropped by MAX_TABLE_ROWS


# --------------------------------------------------------------------------- text safety


def test_control_characters_are_stripped_in_all_renderers(tmp_path):
    blocks = [
        Block(kind="paragraph", text="Hello\x00World\x0b!", bbox=(50, 50, 400, 70), font_size=10),
        Block(
            kind="table",
            table=Table(rows=[["A\x00", "B"], ["C\x07", "D\x1f"]]),
            bbox=(50, 80, 400, 140),
        ),
    ]
    doc = _doc(blocks, title="Ti\x00tle")
    docx_path, flow_path, pptx_path, xlsx_path = (
        tmp_path / "s.docx",
        tmp_path / "flow.docx",
        tmp_path / "s.pptx",
        tmp_path / "s.xlsx",
    )
    render_docx(doc, str(docx_path))
    render_docx(doc, str(flow_path), mode="flow")
    render_pptx(doc, str(pptx_path))
    render_xlsx(doc, str(xlsx_path))

    d = Docx(docx_path)
    assert d.core_properties.title == "Title"
    layout_text = _docx_text(d)
    assert "HelloWorld!" in layout_text and "A" in layout_text and "\x00" not in layout_text
    assert d.tables[0].cell(0, 0).text == "A"
    d_flow = Docx(flow_path)
    paragraphs = "\n".join(p.text for p in d_flow.paragraphs) + d_flow.tables[0].cell(0, 0).text
    assert "HelloWorld!" in paragraphs and "A" in paragraphs and "\x00" not in paragraphs

    prs = Presentation(pptx_path)
    slide_text = " ".join(
        sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame
    )
    assert "HelloWorld!" in slide_text
    assert all("\x00" not in sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)

    wb = load_workbook(xlsx_path)
    ws = wb[wb.sheetnames[1]]
    assert ws["A1"].value == "A"
    assert ws["A2"].value == "C"


def test_image_extracted_and_placed(image_pdf, tmp_path):
    doc = parse(image_pdf)
    images = [block for page in doc.pages for block in page.blocks if block.kind == "image"]
    assert len(images) == 1 and images[0].image is not None
    asset = images[0].image
    assert asset.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert asset.width >= 300 and asset.height >= 150
    x0, top, x1, bottom = images[0].bbox
    assert x0 == pytest.approx(60, abs=2) and x1 == pytest.approx(360, abs=2)
    assert top == pytest.approx(231.9, abs=2) and bottom == pytest.approx(391.9, abs=2)

    out = convert(image_pdf, str(tmp_path), ("docx", "pptx", "xlsx"))
    d = Docx(out["docx"])
    anchors = _anchors(d)
    assert len(anchors) == 1
    extent = anchors[0].find(qn("wp:extent"))
    assert int(extent.get("cx")) == pytest.approx((360 - 60) * 12700, abs=900)
    assert int(extent.get("cy")) == pytest.approx((391.9 - 231.9) * 12700, abs=900)
    flow = convert(image_pdf, str(tmp_path), ("docx",), stem="image-flow", docx_mode="flow")["docx"]
    assert len(Docx(flow).inline_shapes) == 1
    prs = Presentation(out["pptx"])
    pictures = [
        shape
        for slide in prs.slides
        for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) == 1
    wb = load_workbook(out["xlsx"])
    index_values = [str(cell.value) for row in wb["Index"].iter_rows() for cell in row if cell.value is not None]
    assert any(value.startswith("image ") for value in index_values)


def test_vector_chart_extracted_and_placed(vector_chart_pdf, tmp_path):
    doc = parse(vector_chart_pdf)
    images = [block for page in doc.pages for block in page.blocks if block.kind == "image"]
    assert len(images) == 1
    block = images[0]
    assert block.image is not None
    assert block.image.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert block.image.width >= 600 and block.image.height >= 350
    # chart labels are inside the rendered image and must not duplicate as text
    assert "Q1" not in doc.pages[0].text
    assert "Quarterly Sales Chart" in doc.pages[0].text
    assert "Sales grew steadily" in doc.pages[0].text

    out = convert(vector_chart_pdf, str(tmp_path), ("docx", "pptx", "xlsx"))
    chart_docx = Docx(out["docx"])
    assert len(_anchors(chart_docx)) == 1
    assert "Quarterly Sales Chart" in _docx_text(chart_docx)
    flow = convert(vector_chart_pdf, str(tmp_path), ("docx",), stem="chart-flow", docx_mode="flow")["docx"]
    assert len(Docx(flow).inline_shapes) == 1
    prs = Presentation(out["pptx"])
    pictures = [
        shape
        for slide in prs.slides
        for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) == 1
    wb = load_workbook(out["xlsx"])
    index_values = [str(cell.value) for row in wb["Index"].iter_rows() for cell in row if cell.value is not None]
    assert any(value.startswith("image ") for value in index_values)


def test_table_borders_are_not_vector_images(sample_pdf):
    doc = parse(sample_pdf)
    images = [block for page in doc.pages for block in page.blocks if block.kind == "image"]
    assert images == []


def test_native_font_aliases_and_cid_bullets():
    from pdftoall.ingest import _char_text, _clean_font_name, _is_bold_font, _is_italic_font

    assert _clean_font_name("ABCDEF+NimbusRomNo9L-Regu") == "Times New Roman"
    assert _clean_font_name("ABCDEF+HelveticaNeueLTStd-Roman") == "Arial"
    assert _clean_font_name("ABCDEF+HelveticaNeueLTStd-BlkCn") == "Arial Narrow"
    assert _clean_font_name("ABCDEF+ITCFranklinGothicStd-Demi") == "Arial"
    assert _clean_font_name("XEXHSJ+SFTT1000") == "Arial"
    assert _clean_font_name("BAAAAA+SegoeUI") == "Segoe UI"
    assert _clean_font_name("NPFFIL+ArialUnicodeMS+1") == "Arial"
    assert _clean_font_name("ABCDEF+CMSY7") == "Cambria Math"
    assert _is_bold_font("NimbusRomNo9L-Medi") and _is_bold_font("HelveticaNeueLTStd-Bd")
    assert _is_italic_font("NimbusRomNo9L-ReguItal") and _is_italic_font("HelveticaNeueLTStd-It")
    assert _is_italic_font("HelveticaNeueLTStd-BdIt")
    assert _char_text("(cid:127)") == "\u2022"
    assert _char_text("\u2217") == "*"


def test_corpus_cid_bullets_and_chromium_thin_rect_table_borders(tmp_path):
    corpus = Path(__file__).resolve().parent.parent / "benchmarks" / "corpus"
    report = parse(str(corpus / "01_digital_report.pdf"), engine="native")
    bullets = [block for block in report.pages[0].blocks if block.kind == "bullet"]
    assert len(bullets) == 3
    assert all(block.marker == "\u2022" and block.marker_body_bbox for block in bullets)
    out = convert(str(corpus / "01_digital_report.pdf"), str(tmp_path), ("docx",))["docx"]
    xml = Docx(out).element.xml
    assert "<w:tab/>" in xml and "<w:tabs>" in xml

    cyr = parse(str(corpus / "04_cyrillic_digital.pdf"), engine="native")
    table = cyr.pages[0].tables[0]
    assert table.border_color == "#475569"
    assert table.border_width == pytest.approx(0.8, abs=0.2)
    assert cyr.pages[0].background is None


def test_docx_layout_justified_indented_paragraph(tmp_path):
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    pdf = tmp_path / "justified.pdf"
    style = ParagraphStyle(
        "Justified",
        fontName="Helvetica",
        fontSize=10,
        leading=12,
        alignment=TA_JUSTIFY,
        firstLineIndent=24,
    )
    text = (
        "Throughput grew in every region for the fourth consecutive quarter while regional teams "
        "reviewed capacity plans and resolved open incidents without delaying any scheduled delivery. "
        "The next period focuses on maintaining service levels and improving response times across "
        "all support queues and warehouse locations. "
        "Final short line."
    )
    SimpleDocTemplate(str(pdf), pagesize=(400, 400), leftMargin=30, rightMargin=30, topMargin=30).build(
        [Paragraph(text, style)]
    )
    doc = parse(str(pdf), engine="native")
    block = next(block for block in doc.pages[0].blocks if block.kind == "paragraph")
    assert block.align == "justify" and len(block.lines) >= 3
    assert block.lines[0].bbox[0] > block.lines[1].bbox[0] + 10
    out = convert(str(pdf), str(tmp_path), ("docx",))["docx"]
    xml = Docx(out).element.xml
    assert '<w:jc w:val="both"/>' in xml
    assert "<w:br/>" in xml
    assert 'w:firstLine="480"' in xml  # 24pt first-line indent in twips


def test_docx_layout_rotated_text_becomes_anchored_image(tmp_path):
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "rotated.pdf"
    c = canvas.Canvas(str(pdf), pagesize=(300, 300))
    c.setFont("Helvetica", 12)
    c.saveState()
    c.translate(40, 60)
    c.rotate(90)
    c.drawString(0, 0, "Vertical stamp 123")
    c.restoreState()
    c.drawString(100, 240, "Normal body text")
    c.save()
    doc = parse(str(pdf), engine="native")
    page = doc.pages[0]
    rotated_images = [block for block in page.blocks if block.kind == "image"]
    assert len(rotated_images) == 1
    image = rotated_images[0]
    assert image.bbox[3] - image.bbox[1] > image.bbox[2] - image.bbox[0]
    assert image.image is not None and image.image.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert "Normal body text" in page.text
    assert not any(block.rotation for block in page.blocks)
    out = convert(str(pdf), str(tmp_path), ("docx",))["docx"]
    d = Docx(out)
    assert len(_anchors(d)) == 1
    assert "Normal body text" in _docx_text(d)


def test_docx_layout_line_width_fit_and_star_footnote(monkeypatch, tmp_path):
    from reportlab.pdfgen import canvas

    from pdftoall.ingest import _match_list_marker
    from pdftoall.render import docx as docx_render
    from pdftoall.render import docx_layout

    # A footnote star glued to text is not a list bullet; "* item" still is.
    assert _match_list_marker("*Equal contribution.") is None
    assert _match_list_marker("* item") is not None

    line = TextLine(
        text="Wide measured line",
        bbox=(20.0, 20.0, 100.0, 30.0),
        font_name="Arial",
        font_size=10.0,
        runs=[TextRun(text="Wide measured line", font_name="Arial", font_size=10.0)],
    )
    block = Block(kind="paragraph", bbox=(20.0, 20.0, 100.0, 30.0), lines=[line])
    monkeypatch.setattr(docx_layout, "_measure_line_width", lambda *args: 120.0)
    spacing = docx_layout._fit_line_spacing(line, block, "Arial", 10.0, 80.0)
    assert spacing == round((80.0 - 120.0) * 20.0 / len(line.text))
    assert spacing < 0
    # Large positive deltas come from PDF word gaps (form fields/TOC), not
    # font metric mismatch: never letter-space the entire line.
    monkeypatch.setattr(docx_layout, "_measure_line_width", lambda *args: 40.0)
    assert docx_layout._fit_line_spacing(line, block, "Arial", 10.0, 80.0) == 0
    # Small positive metric corrections still apply.
    assert docx_layout._fit_line_spacing(line, block, "Arial", 10.0, 42.0) > 0
    monkeypatch.setattr(docx_layout, "_measure_line_width", lambda *args: 40.0)
    assert docx_render._flow_line_char_spacing(line, block, "Arial", 10.0) == 0

    cell = TableCell(
        text="one\ntwo",
        bbox=(0.0, 0.0, 100.0, 41.88),
        pad_top=2.93,
        pad_bottom=2.96,
        font_name="Arial",
        font_size=12.0,
    )
    # 3 lines in 41.88pt with ~6pt padding -> 12pt pitch (old 1.05em floor
    # rejected it and fell back to 15.36pt, clipping the last line).
    assert docx_layout._layout_cell_line_pitch(cell, 3, 12.0) == pytest.approx(12.0, abs=0.2)
    assert docx_render._cell_line_pitch(cell, 3, 12.0) == pytest.approx(12.0, abs=0.2)

    # A tight 5.8pt cell line: Word rounds 5.8 up to 6.0pt and wraps; fit the
    # cell to 5.5pt instead.
    with monkeypatch.context() as patch:
        patch.setattr(
            docx_layout,
            "_measure_word_width",
            lambda text, font, size, bold, italic: len(text) * size * 0.57,
        )
        tight = TableCell(
            text="СРЕДНЯЯ ОБЩЕОБРАЗОВАТЕЛЬНАЯ ШКОЛА №",
            font_name="Arial",
            font_size=5.8,
        )
        fitted = docx_layout._fit_cell_font_size(tight, "Arial", 5.8, 111.0)
        assert fitted == 5.5
    # Restore the wide-measure stub for the real conversion check.
    monkeypatch.setattr(docx_layout, "_measure_line_width", lambda *args: 120.0)

    pdf = tmp_path / "fit.pdf"
    c = canvas.Canvas(str(pdf), pagesize=(300, 120))
    c.setFont("Helvetica", 10)
    c.drawString(20, 80, "Wide measured line")
    c.save()
    out = convert(str(pdf), str(tmp_path), ("docx",))["docx"]
    d = Docx(out)
    run_spacings = [
        node.get(qn("w:val"))
        for node in d.element.body.iter(qn("w:spacing"))
        if node.get(qn("w:val")) is not None
    ]
    assert any(int(value) < 0 for value in run_spacings)
    assert "Wide measured line" in _docx_text(d)


def test_form_lines_still_render_as_background_decoration(tmp_path):
    from reportlab.lib import colors
    from reportlab.pdfgen import canvas

    path = tmp_path / "form-lines.pdf"
    c = canvas.Canvas(str(path), pagesize=(595.0, 842.0))
    c.setStrokeColor(colors.HexColor("#1F2937"))
    c.setLineWidth(0.8)
    c.rect(60, 500, 300, 80, stroke=1, fill=0)
    c.line(60, 450, 360, 450)
    c.save()
    doc = parse(str(path), engine="native")
    assert doc.pages[0].background is not None
    assert doc.pages[0].background.width >= 100


def test_image_only_scan_keeps_image_and_scanned_flag(image_only_pdf, tmp_path):
    doc = parse(image_only_pdf)
    assert doc.scanned is True
    assert doc.char_count == 0
    assert sum(1 for page in doc.pages for block in page.blocks if block.kind == "image") == 1
    out = convert(image_only_pdf, str(tmp_path), ("docx",))
    layout_doc = Docx(out["docx"])
    anchors = _anchors(layout_doc)
    assert len(anchors) == 1
    extent = anchors[0].find(qn("wp:extent"))
    assert int(extent.get("cx")) == pytest.approx(300 * 12700, abs=50)
    assert int(extent.get("cy")) == pytest.approx(160 * 12700, abs=50)
    flow = convert(image_only_pdf, str(tmp_path), ("docx",), stem="scan-flow", docx_mode="flow")["docx"]
    assert len(Docx(flow).inline_shapes) == 1


def test_cyrillic_ttf_font_pdf_converts_without_crashing(cyrillic_ttf_pdf, tmp_path):
    doc = parse(cyrillic_ttf_pdf)
    assert doc.page_count == 1 and "\x00" not in doc.pages[0].text
    out = convert(cyrillic_ttf_pdf, str(tmp_path), ("docx", "pptx", "xlsx"))
    d = Docx(out["docx"])
    assert "\x00" not in "\n".join(p.text for p in d.paragraphs)
    wb = load_workbook(out["xlsx"])
    values = [cell.value for name in wb.sheetnames for row in wb[name].iter_rows() for cell in row]
    assert all("\x00" not in str(v) for v in values if v is not None)
    assert Presentation(out["pptx"]).slides


# --------------------------------------------------------------------------- lists & furniture


def test_list_marker_heuristics():
    assert _is_bullet("1. First step")
    assert _is_bullet("2) Second step")
    assert _is_bullet("10. Tenth step")
    assert _is_bullet("• item")
    assert _is_bullet("- item")
    assert _is_bullet("— list item")
    assert not _is_bullet("— Привет, — сказал он")
    assert not _is_bullet("-5 градусов ниже нуля")
    assert not _is_bullet("Normal text")


def test_numbered_list_pdf_is_recognised(numbered_pdf, tmp_path):
    doc = parse(numbered_pdf)
    bullets = [b for b in doc.pages[0].blocks if b.kind == "bullet"]
    assert [b.marker for b in bullets[:3]] == ["1.", "2.", "3."]
    assert [b.text for b in bullets[:3]] == [
        "Step number one of the procedure.",
        "Step number two of the procedure.",
        "Step number three of the procedure.",
    ]
    out = convert(numbered_pdf, str(tmp_path), ("docx", "pptx"))
    layout_text = _docx_text(Docx(out["docx"]))
    assert "1. Step number one of the procedure." in layout_text
    assert "3. Step number three of the procedure." in layout_text
    flow = convert(numbered_pdf, str(tmp_path), ("docx",), stem="numbered-flow", docx_mode="flow")["docx"]
    styles = [p.style.name for p in Docx(flow).paragraphs]
    assert styles.count("List Number") == 3
    pptx_text = " ".join(
        sh.text_frame.text
        for s in Presentation(out["pptx"]).slides
        for sh in s.shapes
        if sh.has_text_frame
    )
    assert "1. Step number one of the procedure." in pptx_text
    assert "3. Step number three of the procedure." in pptx_text


def test_header_footer_are_filtered(header_footer_pdf):
    doc = parse(header_footer_pdf)
    text = "\n".join(b.text for p in doc.pages for b in p.blocks)
    assert "Confidential" not in text
    assert "Page 1" not in text and "Page 2" not in text
    assert "Section one" in text and "Section two" in text
    assert "Body text of the first page" in text
    assert "Body text of the second page" in text


# --------------------------------------------------------------------------- broken input & CLI


def test_corrupt_pdf_raises_input_error(tmp_path):
    bad = tmp_path / "corrupt.pdf"
    bad.write_bytes(b"this is not a pdf at all\n" * 30)
    with pytest.raises(PDFInputError, match="cannot read PDF"):
        parse(str(bad))
    with pytest.raises(PDFInputError, match="cannot read PDF"):
        convert(str(bad), str(tmp_path), ("docx",))


def test_cli_corrupt_and_encrypted_report_error_without_traceback(tmp_path, encrypted_pdf, capsys):
    bad = tmp_path / "corrupt.pdf"
    bad.write_bytes(b"this is not a pdf at all\n" * 30)
    assert main(["info", str(bad)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: cannot read PDF") and "Traceback" not in err

    assert main(["convert", encrypted_pdf, "-o", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "password-protected" in err and "Traceback" not in err

    assert main(["info", encrypted_pdf]) == 2
    assert "password-protected" in capsys.readouterr().err


def test_python_m_pdftoall_version():
    proc = subprocess.run([sys.executable, "-m", "pdftoall", "--version"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "pdftoall" in proc.stdout
