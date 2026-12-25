"""Regression tests for form-like digital PDFs with merged header tables."""

from __future__ import annotations

import pytest
from docx import Document as Docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from openpyxl import load_workbook

from pdftoall import detect, parse
from pdftoall.convert import convert
from pdftoall.model import Block, Document, Page, Table, TableCell, cell_visual_text
from pdftoall.render import render_xlsx
from pdftoall.render.xlsx import _pt_to_column_width


def _doc(blocks: list[Block]) -> Document:
    return Document(pages=[Page(number=1, width=720.0, height=420.0, blocks=blocks)])


def test_dominant_merged_table_routes_auto_to_native(merged_form_pdf, monkeypatch):
    import importlib

    from pdftoall import engines
    from pdftoall.engines import resolve_engine

    convert_mod = importlib.import_module("pdftoall.convert")
    info = detect(merged_form_pdf)
    assert info["recommended_engine"] == "native"
    assert info["scanned"] is False
    assert info["dominant_merged_table"] is True
    # Even if occupancy projection mistakes form columns for two text columns,
    # a page-dominating merged grid is better preserved by the native engine.
    monkeypatch.setattr(convert_mod, "_detect_column_count", lambda path, doc: 2)
    info = detect(merged_form_pdf)
    assert info["columns"] == 1
    assert info["multi_column"] is False
    assert info["dominant_merged_table"] is True
    assert info["recommended_engine"] == "native"
    # Forms keep routing to native even when UniDoc (and the neural engines) are available.
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    monkeypatch.setattr(
        engines,
        "available_engines",
        lambda: {"native": True, "docling": True, "marker": True, "unidoc": True},
    )
    assert resolve_engine("auto", merged_form_pdf) == "native"


def test_merged_form_ingest_keeps_form_text_and_table_metadata(merged_form_pdf):
    doc = parse(merged_form_pdf, engine="native")
    page = doc.pages[0]
    assert page.background is not None  # underlines live in the decoration layer
    assert not [block for block in page.blocks if block.kind == "image"]
    assert "KUSTOVSKY" in page.text
    assert "Employment" in page.text and "Centre" in page.text
    table = page.tables[0]
    assert table.border_color == "#000000"
    assert table.border_width == pytest.approx(0.75, abs=0.05)
    grid = table.cell_grid()
    assert grid[0][0].rowspan == 3
    assert grid[0][2].colspan == 4
    assert grid[4][1].colspan == 1
    assert "\n" in cell_visual_text(grid[4][1])
    assert cell_visual_text(grid[4][1]).startswith("Employment")


def test_flow_docx_preserves_form_positions_colors_and_table(merged_form_pdf, tmp_path):
    out = convert(merged_form_pdf, str(tmp_path), ("docx",), engine="native", docx_mode="flow")[
        "docx"
    ]
    d = Docx(out)
    xml = d.element.xml
    assert "txbxContent" not in xml
    title = next(p for p in d.paragraphs if "Employment record summary" in p.text)
    assert title.alignment == WD_ALIGN_PARAGRAPH.CENTER
    surname = next(p for p in d.paragraphs if p.text.startswith("Surname"))
    assert "\t" in surname.text and "KUSTOVSKY" in surname.text
    value_run = next(run for run in surname.runs if "KUSTOVSKY" in run.text)
    assert str(value_run.font.color.rgb) == "1D6FB6"
    app = next(p for p in d.paragraphs if p.text.startswith("Application"))
    assert "17.07.2023" in app.text
    assert len(d.tables) == 1
    table = d.tables[0]
    assert table.cell(0, 2).text == "Employment information"
    assert table.cell(0, 2)._tc is table.cell(0, 5)._tc
    assert table.cell(0, 0)._tc is table.cell(2, 0)._tc
    assert table.cell(4, 1).text == "Employment\nCentre"
    assert 'w:tblBorders' in xml and 'w:color="000000"' in xml and 'w:sz="6"' in xml
    assert 'w:hRule="exact"' in xml
    assert 'w:shd' not in xml  # no invented header fill when the PDF is white
    assert 'w:trHeight w:val="1200" w:hRule="exact"' in xml
    assert 'w:trHeight w:val="1600" w:hRule="exact"' in xml
    # Form underlines are native paragraph borders, not a background picture.
    assert "w:pBdr" in xml
    assert "wp:anchor" not in xml
    # Continuation cells of rowspan-merged header cells keep the real column width.
    grid_cols = [el.get(qn("w:w")) for el in table._tbl.iter(qn("w:gridCol"))]
    widths = [el.get(qn("w:w")) for el in table._tbl.iter(qn("w:tcW"))]
    assert widths.count(grid_cols[0]) >= 3  # origin row + 2 vertical continuations


def test_layout_docx_form_decoration_and_cell_line_breaks(merged_form_pdf, tmp_path):
    out = convert(merged_form_pdf, str(tmp_path), ("docx",), engine="native", docx_mode="layout")[
        "docx"
    ]
    d = Docx(out)
    xml = d.element.xml
    assert xml.count("<w:txbxContent") >= 2
    assert "KUSTOVSKY" in "".join(t.text or "" for t in d.element.body.iter(qn("w:t")))
    assert 'w:tblpPr' in xml
    assert 'w:gridSpan w:val="4"' in xml
    assert 'w:vMerge w:val="restart"' in xml
    assert "<w:br/>" in xml
    assert xml.count("wp:anchor") >= 1  # decoration underlines behind text
    assert 'w:color w:val="1D6FB6"' in xml


def test_flow_docx_rows_right_of_margin_use_leading_tab(tmp_path):
    from pdftoall.model import Document, Page, TextLine
    from pdftoall.render import render_docx

    title = Block(
        kind="paragraph",
        text="Title",
        bbox=(30, 50, 120, 60),
        font_size=10,
        font_name="Arial",
        lines=[TextLine(text="Title", bbox=(30, 50, 120, 60), font_size=10, font_name="Arial")],
    )
    left = Block(
        kind="paragraph",
        text="Left",
        bbox=(120, 100, 180, 110),
        font_size=10,
        font_name="Arial",
        lines=[TextLine(text="Left", bbox=(120, 100, 180, 110), font_size=10, font_name="Arial")],
    )
    right = Block(
        kind="paragraph",
        text="Right",
        bbox=(300, 100, 380, 110),
        font_size=10,
        font_name="Arial",
        lines=[TextLine(text="Right", bbox=(300, 100, 380, 110), font_size=10, font_name="Arial")],
    )
    doc = Document(
        pages=[Page(number=1, width=595.0, height=200.0, blocks=[title, left, right])]
    )
    out = tmp_path / "tabs.docx"
    render_docx(doc, str(out), mode="flow")
    d = Docx(out)
    paragraph = next(p for p in d.paragraphs if "Left" in p.text and "Right" in p.text)
    xml = paragraph._p.xml
    assert paragraph.paragraph_format.left_indent is None  # leading tab, not indent
    assert xml.count("<w:tab/>") == 2  # leading tab + tab between fragments
    assert len(paragraph._p.xpath("./w:pPr/w:tabs/w:tab")) == 2


def test_xlsx_native_table_keeps_merges_geometry_fonts_and_fills(tmp_path):
    table = Table(
        rows=[
            ["Header", "", "Right"],
            ["A", "12.5", "multi\nline"],
            ["B", "2", ""],
        ],
        bbox=(10, 10, 210, 130),
        col_edges=[10, 50, 110, 210],
        row_edges=[10, 50, 90, 130],
        cells=[
            [
                TableCell(
                    text="Header",
                    colspan=2,
                    font_name="Arial",
                    font_size=9,
                    bold=True,
                    color="#FFFFFF",
                    fill="#1F2937",
                    align="center",
                ),
                None,
                TableCell(
                    text="Right",
                    font_name="Arial",
                    font_size=9,
                    align="right",
                    color="#000000",
                ),
            ],
            [
                TableCell(text="A", font_name="Arial", font_size=8, align="left"),
                TableCell(text="12.5", font_name="Times New Roman", font_size=9, align="center"),
                TableCell(text="multi\nline", font_name="Arial", font_size=8, align="center"),
            ],
            [
                TableCell(text="B", font_name="Arial", font_size=8, align="center"),
                TableCell(text="2", font_name="Arial", font_size=8, align="center"),
                TableCell(text="", font_name="Arial", font_size=8, align="center"),
            ],
        ],
        border_color="#000000",
        border_width=0.75,
    )
    out = tmp_path / "styled.xlsx"
    render_xlsx(_doc([Block(kind="table", table=table, bbox=(10, 10, 210, 130))]), str(out))
    wb = load_workbook(out)
    ws = wb["P1_T1"]
    assert {str(r) for r in ws.merged_cells.ranges} == {"A1:B1"}
    assert ws["A1"].value == "Header"
    assert ws["A1"].font.name == "Arial" and ws["A1"].font.size == pytest.approx(9)
    assert ws["A1"].font.bold and str(ws["A1"].font.color.rgb).endswith("FFFFFF")
    assert ws["A1"].fill.fgColor.rgb.endswith("1F2937")
    assert ws["A1"].alignment.horizontal == "center"
    assert ws["A1"].alignment.vertical == "center"
    assert ws["A1"].alignment.wrap_text is True
    assert ws["A1"].border.left.style == "thin"
    assert str(ws["A1"].border.left.color.rgb).endswith("000000")
    assert ws["B2"].value == pytest.approx(12.5)
    assert ws["B2"].number_format == "0.0"
    assert ws["C2"].value == "multi\nline"
    assert ws["C2"].alignment.wrap_text is True
    assert ws.column_dimensions["A"].width == pytest.approx(_pt_to_column_width(40), abs=0.05)
    assert ws.column_dimensions["B"].width == pytest.approx(_pt_to_column_width(60), abs=0.05)
    assert ws.column_dimensions["C"].width == pytest.approx(_pt_to_column_width(100), abs=0.05)
    assert ws.row_dimensions[1].height == pytest.approx(40.0, abs=0.05)
    assert ws.row_dimensions[2].height == pytest.approx(40.0, abs=0.05)
    assert ws.row_dimensions[3].height == pytest.approx(40.0, abs=0.05)
    assert ws.sheet_view.showGridLines is False


def test_merged_form_xlsx_keeps_original_merges_and_sizes(merged_form_pdf, tmp_path):
    out = convert(merged_form_pdf, str(tmp_path), ("xlsx",), engine="native")["xlsx"]
    wb = load_workbook(out)
    ws = wb["P1_T1"]
    ranges = {str(r) for r in ws.merged_cells.ranges}
    assert "A1:A3" in ranges
    assert "C1:F1" in ranges
    assert "G1:G3" in ranges
    assert ws["A1"].value == "No"
    assert ws["C1"].value == "Employment information"
    assert ws["A1"].alignment.horizontal == "center"
    assert ws["A1"].font.size == pytest.approx(6.0, abs=0.1)
    assert ws["A1"].border.left.style == "thin"
    assert ws.row_dimensions[3].height == pytest.approx(60.0, abs=1.5)
    assert ws.column_dimensions["C"].width == pytest.approx(_pt_to_column_width(150), abs=0.2)
    data_cell = ws["B5"]
    assert "Employment" in data_cell.value and "\n" in data_cell.value
    assert ws["A5"].value == 1
    assert "Employer" in ws["B1"].value and "\n" in ws["B1"].value
    assert "registration" in ws["B1"].value


def test_xlsx_printable_document_sheet_has_all_pages_text_and_tables(
    sample_pdf, merged_form_pdf, tmp_path
):
    sample_xlsx = convert(sample_pdf, str(tmp_path), ("xlsx",), engine="native", stem="sample-x")[
        "xlsx"
    ]
    wb = load_workbook(sample_xlsx)
    assert wb.sheetnames[0] == "Документ"
    assert wb.sheetnames[-1] == "Index"
    assert all(name.startswith("P") for name in wb.sheetnames[1:-1])
    ws = wb["Документ"]
    text = "\n".join(
        str(cell.value)
        for row in ws.iter_rows()
        for cell in row
        if cell.value not in (None, "")
    )
    assert "Quarterly Operations Review" in text
    assert "Region" in text and "EMEA" in text
    assert "Appendix" in text
    assert len(ws.row_breaks.brk) == 2  # three PDF pages -> two print page breaks
    assert ws.page_setup.orientation == "portrait"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.sheet_view.showGridLines is False
    assert ws.print_area and "$A$1" in ws.print_area
    assert ws.merged_cells.ranges

    form_xlsx = convert(
        merged_form_pdf, str(tmp_path), ("xlsx",), engine="native", stem="form-x"
    )["xlsx"]
    wb = load_workbook(form_xlsx)
    assert wb.sheetnames[0] == "Документ"
    assert wb.sheetnames[-1] == "Index"
    ws = wb["Документ"]
    values = [
        str(cell.value)
        for row in ws.iter_rows()
        for cell in row
        if cell.value not in (None, "")
    ]
    joined = "\n".join(values)
    assert "Employment record summary" in joined
    assert "KUSTOVSKY" in joined
    assert "Employment information" in joined
    assert "Employment\nCentre" in joined
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1
    assert "$A$1" in ws.print_area
    assert len(ws.row_breaks.brk) == 0
    blue_cells = [c for row in ws.iter_rows() for c in row if "KUSTOVSKY" in str(c.value)]
    assert blue_cells and str(blue_cells[0].font.color.rgb).endswith("1D6FB6")
