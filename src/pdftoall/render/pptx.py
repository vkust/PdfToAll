"""PPTX renderer: Document model -> .pptx (python-pptx, MIT).

Layout strategy: geometry-preserving first. Each PDF page is fitted into 16:9
with ONE scale factor for both axes and centred, so page proportions never
stretch. Font sizes use the same scale (points -> slide points); text frames
have zero internal margins so the rendered line height matches the PDF block.
Long tables continue on new slides with the header row repeated; no truncation.
"""

from __future__ import annotations

from io import BytesIO

from pptx import Presentation
from pptx.util import Emu, Inches, Pt

from ..model import Document, Page, sanitize_text

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
MAX_TABLE_ROWS = 12
DEFAULT_FONT_PT = 10.0
MIN_FONT_PT = 5.0


def _layout(page: Page) -> tuple[float, float, float]:
    """Uniform scale from page points to slide inches, plus centring offsets."""
    width = max(float(page.width), 1.0)
    height = max(float(page.height), 1.0)
    scale = min(SLIDE_W_IN / width, SLIDE_H_IN / height)
    offset_x = (SLIDE_W_IN - width * scale) / 2
    offset_y = (SLIDE_H_IN - height * scale) / 2
    return scale, offset_x, offset_y


def _add_text(slide, text: str, x: float, y: float, w: float, h: float, size: float, bold: bool = False):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(max(w, 0.2)), Inches(max(h, 0.1)))
    tf = box.text_frame
    tf.word_wrap = True
    # Default frame margins (0.1 in sides, 0.05 in top/bottom) would shift and
    # clip text once the page is scaled down; geometry here must match the PDF.
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    para = tf.paragraphs[0]
    run = para.add_run()
    run.text = sanitize_text(text)
    run.font.size = Pt(max(MIN_FONT_PT, min(size, 40.0)))
    run.font.bold = bold
    return box


def _add_table(
    slide,
    rows: list[list[str]],
    x: float,
    y: float,
    w: float,
    h: float,
    font_pt: float,
) -> None:
    row_count = len(rows)
    col_count = max((len(r) for r in rows), default=0)
    if not row_count or not col_count:
        return
    width = max(min(w, SLIDE_W_IN - x - 0.05), 0.5)
    row_h = max(h / row_count, 0.12)
    total_h = row_h * row_count
    shape = slide.shapes.add_table(row_count, col_count, Inches(x), Inches(y), Inches(width), Inches(total_h))
    table = shape.table
    for r, row in enumerate(rows):
        for c in range(col_count):
            cell = table.cell(r, c)
            cell.text = sanitize_text(row[c]) if c < len(row) else ""
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(max(MIN_FONT_PT, min(font_pt, 32.0)))
                    run.font.bold = r == 0


def _add_picture(slide, image, x: float, y: float, w: float, h: float) -> None:
    if image is None or not getattr(image, "data", b""):
        return
    slide.shapes.add_picture(
        BytesIO(image.data), Inches(x), Inches(y), Inches(max(w, 0.1)), Inches(max(h, 0.1))
    )


def _table_chunks(rows: list[list[str]]) -> list[list[list[str]]]:
    """Split a table vertically; every slide keeps the header row."""
    if len(rows) <= MAX_TABLE_ROWS:
        return [rows]
    header, body = rows[0], rows[1:]
    per_slide = MAX_TABLE_ROWS - 1
    return [[header, *body[i:i + per_slide]] for i in range(0, len(body), per_slide)]


def render_pptx(doc: Document, out_path: str, title_slides: bool = True) -> str:
    prs = Presentation()
    prs.slide_width = Emu(int(SLIDE_W_IN * 914400))
    prs.slide_height = Emu(int(SLIDE_H_IN * 914400))
    blank = prs.slide_layouts[6]

    if title_slides and doc.title:
        cover = prs.slides.add_slide(prs.slide_layouts[0])
        cover.shapes.title.text = sanitize_text(doc.title)
        cover.placeholders[1].text = f"Converted from PDF · {doc.page_count} pages"

    for page in doc.pages:
        slide = prs.slides.add_slide(blank)
        scale, offset_x, offset_y = _layout(page)
        for block in page.blocks:
            x0, top, x1, bottom = block.bbox
            x = offset_x + x0 * scale
            y = offset_y + top * scale
            w = max((x1 - x0) * scale, 0.2)
            h = max((bottom - top) * scale, 0.1)
            font_pt = (block.font_size or DEFAULT_FONT_PT) * scale * 72.0
            if block.kind == "table" and block.table and block.table.rows:
                rows = block.table.normalized()
                chunks = _table_chunks(rows)
                for index, chunk in enumerate(chunks):
                    target = slide if index == 0 else prs.slides.add_slide(blank)
                    chunk_y = y if index == 0 else 0.35
                    _add_table(target, chunk, x, chunk_y, w, h, font_pt)
            elif block.kind == "image":
                _add_picture(slide, block.image, x, y, w, h)
            elif block.text:
                text = sanitize_text(block.text)
                if block.kind == "bullet":
                    prefix = block.marker or "•"
                    if not text.startswith(prefix):
                        text = f"{prefix} {text}".strip()
                _add_text(slide, text, x, y, w, h, font_pt, bold=block.bold or block.kind == "heading")

    prs.save(out_path)
    return out_path
