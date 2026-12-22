"""Tests for OCR scan layout reconstruction (raw OCR lines + table rules)."""

# ruff: noqa: RUF001

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pdftoall.ocr_layout import _Grid, _grid_to_table, estimate_scan_font_size


def _line(x0: float, y0: float, x1: float, y1: float, text: str):
    return SimpleNamespace(box=[x0, y0, x1, y1], text=text)


def test_grid_to_table_preserves_lines_merges_and_normalizes_headers():
    # 3 columns, 3 rows: header, full-span category row, normal row.
    grid = _Grid(
        x0=0,
        y0=0,
        x1=300,
        y1=120,
        hs=[0, 40, 80, 120],
        vs=[0, 100, 200, 300],
        present=[
            [True, True, True, True],
            [True, False, False, True],
            [True, True, True, True],
        ],
    )
    raw_lines = [
        _line(5, 5, 25, 16, "Ne"),
        _line(5, 20, 30, 32, "n/n"),
        _line(110, 5, 190, 16, "ФИ участника"),
        _line(230, 5, 270, 16, "Место"),
        _line(60, 45, 240, 56, "Возрастная категория"),
        _line(5, 85, 20, 97, "1"),
        _line(10, 101, 90, 112, "Денисов"),
        _line(10, 111, 80, 119, "Михаил"),
        _line(105, 85, 190, 97, "МАДОУ «Ягодка»,"),
        _line(105, 100, 190, 112, "г. Лабытнанги"),
        _line(260, 85, 270, 97, "1"),
    ]
    table = _grid_to_table(
        grid, raw_lines, orig_w=300, orig_h=120, img_w=300, img_h=120, scale_pt=1.0, body_size=12.0
    )
    assert len(table.rows) == 3
    assert table.col_edges == [0.0, 100.0, 200.0, 300.0]
    assert table.row_edges == [0.0, 40.0, 80.0, 120.0]
    assert table.rows[0][0] == "№\nп/п"
    assert table.rows[0][1] == "ФИ участника"
    assert table.rows[1][0] == "Возрастная категория"
    assert table.cells[1][0].colspan == 3
    assert table.cells[1][1] is None
    assert table.rows[2][1] == "МАДОУ «Ягодка»,\nг. Лабытнанги"
    # Fragment "Денисов" + "Михаил" on adjacent lines stays on two lines; the
    # cell above keeps an explicit line break from source geometry.
    assert "\n" in table.rows[2][1]
    assert table.border_color == "#000000" and table.border_width > 0


def test_grid_to_table_infers_column_alignment():
    # 3 columns, 3 rows: centered header, left name column, centered org/serial.
    grid = _Grid(
        x0=0,
        y0=0,
        x1=300,
        y1=60,
        hs=[0, 20, 40, 60],
        vs=[0, 100, 200, 300],
        present=[[True] * 4 for _ in range(3)],
    )
    raw_lines = [
        _line(40, 5, 60, 15, "№"),
        _line(140, 5, 160, 15, "ФИ"),
        _line(240, 5, 260, 15, "Орг"),
        _line(45, 25, 55, 35, "1"),
        _line(105, 25, 160, 35, "Денисов Михаил"),
        _line(235, 25, 265, 35, "МАДОУ"),
        _line(45, 45, 55, 55, "2"),
        _line(105, 45, 170, 55, "Фомина Алиса"),
        _line(220, 45, 280, 55, "МАДОУ Ягодка"),
    ]
    table = _grid_to_table(
        grid, raw_lines, orig_w=300, orig_h=60, img_w=300, img_h=60, scale_pt=1.0, body_size=12.0
    )
    # Header cells stay centered even though the name header text is left-ish.
    assert table.cells[0][1].align == "center"
    assert table.cells[0][2].align == "center"
    # Body alignment is inferred per column, not per noisy cell.
    assert table.cells[1][0].align == "center" and table.cells[2][0].align == "center"
    assert table.cells[1][1].align == "left" and table.cells[2][1].align == "left"
    assert table.cells[1][2].align == "center" and table.cells[2][2].align == "center"


def test_ocr_table_rows_keep_at_least_height(tmp_path):
    from docx import Document as Docx

    from pdftoall.model import Block, Document, Page, Table, TableCell
    from pdftoall.render import render_docx

    table = Table(
        rows=[["Заголовок", "Текст"], ["1", "Первая\nВторая"]],
        bbox=(20, 50, 300, 120),
        col_edges=[20, 120, 300],
        row_edges=[50, 70, 120],
        cells=[
            [
                TableCell(text="Заголовок", font_size=10, align="center", bold=True),
                TableCell(text="Текст", font_size=10, align="center", bold=True),
            ],
            [
                TableCell(text="1", font_size=10, align="center"),
                TableCell(text="Первая\nВторая", font_size=10, align="left"),
            ],
        ],
    )
    blocks = [Block(kind="table", table=table, bbox=(20, 50, 300, 120), ocr_line=True)]
    doc = Document(pages=[Page(number=1, width=337.0, height=200.0, blocks=blocks)])
    out = tmp_path / "ocr-table.docx"
    render_docx(doc, str(out), mode="flow")
    xml = Docx(out).element.xml
    assert 'w:hRule="atLeast"' in xml
    assert 'w:hRule="exact"' not in xml
    assert Docx(out).tables[0].cell(0, 0).text == "Заголовок"


def test_ocr_table_cell_line_breaks_emit_word_breaks():
    grid = _Grid(
        x0=0,
        y0=0,
        x1=200,
        y1=40,
        hs=[0, 40],
        vs=[0, 200],
        present=[[True, True]],
    )
    table = _grid_to_table(
        grid,
        [_line(10, 5, 90, 16, "Первая"), _line(10, 20, 90, 31, "Вторая")],
        orig_w=200,
        orig_h=40,
        img_w=200,
        img_h=40,
        scale_pt=1.0,
        body_size=12.0,
    )
    assert table.rows[0][0] == "Первая\nВторая"
    assert table.cells[0][0].text == "Первая\nВторая"


def test_estimate_scan_font_size_from_line_widths():
    page = SimpleNamespace(
        lines=[
            _line(0, 0, 300, 30, "Платонова Е.М., учитель-логопед МАДОУ «Едэйко»"),
            _line(0, 40, 300, 70, "Быстренко С.Е., педагог-организатор МАОУ ДО ЦТТ"),
        ]
    )
    size = estimate_scan_font_size([(page, 400.0, 600.0, None)])
    assert 6.0 <= size <= 24.0


def test_marker_cell_paragraph_emits_break_for_newline():
    from pdftoall.model import TableCell
    from pdftoall.render.docx_layout import _cell_paragraph_xml

    cell = TableCell(text="Первая\nВторая", font_size=12.16)
    xml = _cell_paragraph_xml(cell, "Arial", 12.0)
    assert "<w:br/>" in xml
    assert "Первая" in xml and "Вторая" in xml


def test_flow_mode_merges_ocr_lines_into_editable_paragraphs_and_table_cells(tmp_path):
    from docx import Document as Docx

    from pdftoall.model import Block, Document, Page, Table, TableCell, TextLine
    from pdftoall.render import render_docx

    def ocr_block(text: str, bbox, kind: str = "paragraph") -> Block:
        return Block(
            kind=kind,
            text=text,
            bbox=bbox,
            font_size=12.0,
            font_name="Arial",
            lines=[TextLine(text=text, bbox=bbox, font_size=12.0, font_name="Arial")],
            ocr_line=True,
        )

    table = Table(
        rows=[["Заголовок", "", ""], ["Первая", "", "Третья"]],
        bbox=(20, 100, 320, 150),
        col_edges=[20, 120, 220, 320],
        row_edges=[100, 125, 150],
        cells=[
            [
                TableCell(text="Заголовок", colspan=3, font_size=12.0, align="center", bold=True),
                None,
                None,
            ],
            [
                TableCell(text="Первая\nстрока", font_size=12.0),
                TableCell(text="", font_size=12.0),
                TableCell(text="Третья", font_size=12.0),
            ],
        ],
    )
    blocks = [
        ocr_block("Первая", (20, 20, 140, 30)),
        ocr_block("строка", (150, 20, 220, 30)),
        ocr_block("продолжение", (20, 34, 200, 44)),
        ocr_block("– пункт списка", (20, 55, 160, 65)),
        Block(kind="table", bbox=(20, 100, 320, 150), table=table),
    ]
    doc = Document(pages=[Page(number=1, width=595.0, height=842.0, blocks=blocks)])
    out = tmp_path / "flow-ocr.docx"
    render_docx(doc, str(out), mode="flow")
    d = Docx(out)
    assert "txbxContent" not in d.element.xml
    paragraph_texts = [p.text for p in d.paragraphs if p.text.strip()]
    assert paragraph_texts[0] == "Первая строка\nпродолжение"
    assert paragraph_texts[1] == "пункт списка"
    styles = {p.style.name for p in d.paragraphs}
    assert "List Bullet" in styles
    assert len(d.tables) == 1
    t = d.tables[0]
    assert len(t.rows) == 2
    assert t.cell(0, 0).text == "Заголовок"
    assert t.cell(1, 0).text == "Первая\nстрока"
    # The header cell is merged across all 3 columns.
    assert t.cell(0, 0)._tc is t.cell(0, 2)._tc
    assert t.cell(1, 0)._tc is not t.cell(1, 1)._tc
    # Linked character styles must not turn headings blue/theme-font in previews.
    for level in range(1, 5):
        char_style = d.styles[f"Heading {level} Char"]
        assert char_style.font.color.rgb is not None
        assert str(char_style.font.color.rgb) == "000000"


def test_xlsx_print_sheet_groups_ocr_runs_and_avoids_excel_breaking_rich_text(tmp_path):
    from openpyxl import load_workbook
    from openpyxl.cell.rich_text import CellRichText

    from pdftoall.model import Block, Document, Page, TextRun
    from pdftoall.render import render_xlsx

    runs = [
        TextRun(text="Секретарь:", font_name="Arial", font_size=12.0, bold=True, italic=True),
        # A standalone bold/italic space with the same style as the label and
        # same-style duplicate body runs: Excel refuses to open such inline
        # runs, while openpyxl writes them without complaint.
        TextRun(text=" ", font_name="Arial", font_size=12.0, bold=True, italic=True),
        TextRun(text="Харламова О.А.", font_name="Arial", font_size=12.0),
        TextRun(text=" педагог – организатор", font_name="Arial", font_size=12.0),
    ]
    block = Block(
        kind="paragraph",
        text="Секретарь: Харламова О.А. педагог – организатор",
        bbox=(70, 100, 500, 112),
        font_size=12.0,
        font_name="Arial",
        runs=runs,
        ocr_line=True,
    )
    doc = Document(pages=[Page(number=1, width=595.0, height=842.0, blocks=[block])])
    out = tmp_path / "print-sheet.xlsx"
    render_xlsx(doc, str(out))

    wb = load_workbook(out, rich_text=True)
    assert wb.sheetnames[0] == "Документ"
    ws = wb["Документ"]
    cell = next(
        c for row in ws.iter_rows() for c in row if c.value and "Секретарь:" in str(c.value)
    )
    assert isinstance(cell.value, CellRichText)
    assert str(cell.value) == "Секретарь: Харламова О.А. педагог – организатор"
    texts = [str(part) for part in cell.value]
    assert texts == ["Секретарь: ", "Харламова О.А. педагог – организатор"]
    assert all(part.strip() for part in texts)

    import zipfile

    with zipfile.ZipFile(out) as zf:
        xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<t> </t>" not in xml
    assert "inlineStr" in xml


def test_style_stats_detects_bold_and_italic():
    pytest.importorskip("cv2")
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from pdftoall.ocr_layout import _style_stats

    image = Image.new("L", (520, 170), 255)
    draw = ImageDraw.Draw(image)
    regular = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 30)
    bold = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 30)
    bold_italic = ImageFont.truetype(r"C:\Windows\Fonts\arialbi.ttf", 30)
    draw.text((10, 10), "Председатель нормальный", font=regular, fill=0)
    draw.text((10, 60), "Председатель жирный", font=bold, fill=0)
    draw.text((10, 110), "Председатель курсив", font=bold_italic, fill=0)
    arr = np.asarray(image)
    regular_stats = _style_stats(arr, (10, 10, 430, 46))
    bold_stats = _style_stats(arr, (10, 60, 390, 96))
    italic_stats = _style_stats(arr, (10, 110, 400, 146))
    assert regular_stats and bold_stats and italic_stats
    assert bold_stats["e1"] > regular_stats["e1"] + 0.08
    assert italic_stats["shear"] > 0.08


def test_flow_renders_inline_styled_runs(tmp_path):
    from docx import Document as Docx

    from pdftoall.model import Block, Document, Page, TextRun
    from pdftoall.render import render_docx

    runs = [
        TextRun(text="Председатель:", font_name="Arial", font_size=12.0, bold=True, italic=True),
        TextRun(text=" Мамаева Н.В.", font_name="Arial", font_size=12.0),
    ]
    block = Block(
        kind="paragraph",
        text="Председатель: Мамаева Н.В.",
        bbox=(80, 100, 400, 112),
        font_size=12.0,
        font_name="Arial",
        runs=runs,
        ocr_line=True,
        align="justify",
    )
    doc = Document(pages=[Page(number=1, width=595.0, height=842.0, blocks=[block])])
    out = tmp_path / "inline-runs.docx"
    render_docx(doc, str(out), mode="flow")
    d = Docx(out)
    p = next(p for p in d.paragraphs if "Председатель" in p.text)
    assert p.runs[0].bold and p.runs[0].italic
    assert not p.runs[-1].bold and not p.runs[-1].italic


def test_processed_scan_pdf_keeps_pages_and_cleans_blue_stamp(tmp_path):
    """Blue-channel preprocessing turns a blue stamp bright and keeps text dark."""
    from PIL import Image, ImageDraw

    from pdftoall.engines import _prepare_scan_pdf

    images = []
    for _ in range(2):
        image = Image.new("RGB", (300, 420), "white")
        draw = ImageDraw.Draw(image)
        draw.text((20, 30), "Black text", fill=(0, 0, 0))
        draw.ellipse((150, 20, 280, 140), outline=(20, 40, 220), width=8)
        images.append(image)
    pdf = tmp_path / "scan.pdf"
    images[0].save(pdf, "PDF", save_all=True, append_images=images[1:], resolution=72.0)

    input_path, temp_path = _prepare_scan_pdf(str(pdf))
    try:
        assert temp_path is not None
        assert input_path == temp_path
        # pypdfium2 sanity: preprocessed PDF has the same page count.
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(input_path) as processed:
            assert len(processed) == 2
            rendered = processed[0].render(scale=2).to_pil().convert("L")
            # The stamp at the right side becomes bright after blue-channel cleaning.
            stamp_area = rendered.crop((320, 50, 560, 260))
            assert stamp_area.getextrema()[0] > 80
            mean = sum(stamp_area.getdata()) / (stamp_area.width * stamp_area.height)
            assert mean > 200
    finally:
        if temp_path:
            import os

            os.unlink(temp_path)
