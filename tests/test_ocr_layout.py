"""Tests for OCR scan layout reconstruction (raw OCR lines + table rules)."""

# ruff: noqa: RUF001

from __future__ import annotations

from types import SimpleNamespace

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
