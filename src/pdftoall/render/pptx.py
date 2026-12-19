"""PPTX renderer: Document model -> .pptx (python-pptx, MIT).

Layout strategy: geometry-preserving. Each PDF page is fitted into 16:9 with
ONE scale factor for both axes and centred, so page proportions never stretch.
Font sizes use the same scale (points -> slide points); text frames have zero
internal margins so rendered line height matches the PDF block. Native lines
are placed individually with their real font/size/colour runs; OCR blocks
without line geometry get a font size estimated from their bbox. Tables keep
cell fills/colours/alignment from the engine when available and the page's
vector decoration layer (form lines/table rules) sits behind the slide.
Long tables continue on new slides with the header row repeated; no truncation.
"""

from __future__ import annotations

from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from ..model import Block, Document, Page, Table, TextRun, sanitize_text
from .docx_layout import estimate_font_size

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
MAX_TABLE_ROWS = 12
DEFAULT_FONT_PT = 10.0
MIN_FONT_PT = 5.0
_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}


def _layout(page: Page) -> tuple[float, float, float]:
    """Uniform scale from page points to slide inches, plus centring offsets."""
    width = max(float(page.width), 1.0)
    height = max(float(page.height), 1.0)
    scale = min(SLIDE_W_IN / width, SLIDE_H_IN / height)
    offset_x = (SLIDE_W_IN - width * scale) / 2
    offset_y = (SLIDE_H_IN - height * scale) / 2
    return scale, offset_x, offset_y


def _rgb(hex_color: str) -> RGBColor | None:
    value = (hex_color or "").strip().lstrip("#").upper()
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return RGBColor.from_string(value)
    return None


def _style_run(
    run,
    text: str,
    *,
    size_pt: float,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    font_name: str = "",
    color: str = "",
) -> None:
    run.text = sanitize_text(text)
    run.font.size = Pt(max(MIN_FONT_PT, min(size_pt, 96.0)))
    run.font.bold = bool(bold)
    if italic:
        run.font.italic = True
    if underline:
        run.font.underline = True
    if font_name:
        run.font.name = font_name
    rgb = _rgb(color)
    if rgb is not None:
        run.font.color.rgb = rgb


def _add_textbox(slide, x: float, y: float, w: float, h: float, *, word_wrap: bool = True):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(max(w, 0.02)), Inches(max(h, 0.02)))
    tf = box.text_frame
    tf.word_wrap = word_wrap
    # Default frame margins (0.1 in sides, 0.05 in top/bottom) would shift and
    # clip text once the page is scaled down; geometry here must match the PDF.
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    return box, tf


def _add_run_line(tf, runs: list[TextRun], fallback_text: str, *, scale: float, fallback_pt: float) -> None:
    para = tf.paragraphs[0]
    if not runs:
        run = para.add_run()
        _style_run(run, fallback_text, size_pt=fallback_pt * scale * 72.0)
        return
    for item in runs:
        text = sanitize_text(item.text)
        if not text:
            continue
        run = para.add_run()
        size = item.font_size or fallback_pt
        _style_run(
            run,
            text,
            size_pt=size * scale * 72.0,
            bold=item.bold,
            italic=item.italic,
            underline=item.underline,
            font_name=item.font_name,
            color=item.color,
        )


def _add_text(slide, text: str, x: float, y: float, w: float, h: float, size: float, bold: bool = False):
    box, tf = _add_textbox(slide, x, y, w, h, word_wrap=True)
    run = tf.paragraphs[0].add_run()
    _style_run(run, text, size_pt=max(MIN_FONT_PT, size), bold=bold)
    return box


def _add_block_text(
    slide,
    block: Block,
    x: float,
    y: float,
    w: float,
    h: float,
    scale: float,
    fallback_pt: float,
) -> None:
    lines = [line for line in block.lines if line.text.strip()]
    if lines:
        # Place each PDF line separately: no reflow and exact PDF line boxes.
        for line in lines:
            lx0, ltop, lx1, lbottom = line.bbox
            line_x = x + (lx0 - block.bbox[0]) * scale
            line_y = y + (ltop - block.bbox[1]) * scale
            line_w = max((lx1 - lx0) * scale, 0.05)
            line_h = max((lbottom - ltop) * scale, 0.04)
            _, tf = _add_textbox(slide, line_x, line_y, line_w + 0.12, line_h + 0.03, word_wrap=False)
            size = line.font_size or block.font_size or fallback_pt
            runs = [
                run
                if run.text
                else TextRun(
                    text=run.text,
                    font_name=run.font_name,
                    font_size=run.font_size,
                    bold=run.bold,
                    italic=run.italic,
                    underline=run.underline,
                    color=run.color,
                )
                for run in line.runs
            ]
            _add_run_line(tf, runs, line.text, scale=scale, fallback_pt=size)
        return
    text = sanitize_text(block.text or "")
    if block.kind == "bullet":
        prefix = block.marker or "•"
        if text and not text.startswith(prefix):
            text = f"{prefix} {text}".strip()
        elif not text:
            text = prefix
    if not text:
        return
    size_pt = block.font_size if 5.0 <= block.font_size <= 72.0 else estimate_font_size(
        text, max(block.bbox[2] - block.bbox[0], 8.0), max(block.bbox[3] - block.bbox[1], 6.0), default=fallback_pt
    )
    _, tf = _add_textbox(slide, x, y, max(w, 0.2), max(h, 0.1), word_wrap=True)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    para = tf.paragraphs[0]
    if block.align in _ALIGN:
        para.alignment = _ALIGN[block.align]
    run = para.add_run()
    _style_run(
        run,
        text,
        size_pt=max(MIN_FONT_PT, size_pt * scale * 72.0),
        bold=block.bold or block.kind == "heading",
        italic=block.italic,
        font_name=block.font_name,
        color=block.color,
    )


def _add_table(
    slide,
    rows: list[list[str]],
    x: float,
    y: float,
    w: float,
    h: float,
    font_pt: float,
    table_model: Table | None = None,
    scale: float = 1.0,
    page_has_background: bool = False,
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
    meta = table_model.cell_grid() if table_model else []
    # Column widths / row heights from PDF geometry when present.
    if table_model and len(table_model.col_edges) == col_count + 1:
        edges = table_model.col_edges
        total = max(edges[-1] - edges[0], 1.0)
        for c in range(col_count):
            fraction = (edges[c + 1] - edges[c]) / total
            table.columns[c].width = Emu(int(Inches(width).emu * fraction))
    if table_model and len(table_model.row_edges) == row_count + 1:
        edges = table_model.row_edges
        for r in range(row_count):
            h_frac = (edges[r + 1] - edges[r]) / max(edges[-1] - edges[0], 1.0)
            table.rows[r].height = Emu(int(Inches(total_h).emu * h_frac))
    for r, row in enumerate(rows):
        for c in range(col_count):
            cell = table.cell(r, c)
            cell_meta = meta[r][c] if meta and r < len(meta) and c < len(meta[r]) else None
            cell.text = ""
            tf = cell.text_frame
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = Inches(0.04)
            tf.margin_top = tf.margin_bottom = Inches(0.01)
            para = tf.paragraphs[0]
            if cell_meta and cell_meta.align in _ALIGN:
                para.alignment = _ALIGN[cell_meta.align]
            elif r > 0 and table_model and table_model.border_color:
                para.alignment = PP_ALIGN.LEFT
            text = sanitize_text(row[c]) if c < len(row) else ""
            if cell_meta and cell_meta.runs:
                for item in cell_meta.runs:
                    if not item.text:
                        continue
                    run = para.add_run()
                    item_size = item.font_size or cell_meta.font_size or font_pt
                    _style_run(
                        run,
                        item.text,
                        size_pt=max(MIN_FONT_PT, item_size * scale * 72.0),
                        bold=item.bold or (r == 0 and not cell_meta.font_size),
                        italic=item.italic,
                        underline=item.underline,
                        font_name=item.font_name or cell_meta.font_name,
                        color=item.color or cell_meta.color,
                    )
            elif text:
                run = para.add_run()
                size = (cell_meta.font_size if cell_meta and cell_meta.font_size else font_pt)
                _style_run(
                    run,
                    text,
                    size_pt=max(MIN_FONT_PT, size * scale * 72.0),
                    bold=bool((cell_meta and cell_meta.bold) or (r == 0 and not (cell_meta and cell_meta.font_size))),
                    italic=bool(cell_meta and cell_meta.italic),
                    font_name=cell_meta.font_name if cell_meta else "",
                    color=cell_meta.color if cell_meta else "",
                )
            fill = cell_meta.fill if cell_meta else ""
            if fill:
                rgb = _rgb(fill)
                if rgb is not None:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = rgb
            elif page_has_background or meta:
                # Let the PDF decoration layer (exact fills/rules) show through.
                cell.fill.background()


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
        has_bg = page.background is not None and bool(page.background.data)
        if has_bg:
            _add_picture(
                slide,
                page.background,
                offset_x,
                offset_y,
                float(page.width) * scale,
                float(page.height) * scale,
            )
        page_blocks = [*page.blocks, *page.furniture]
        for block in page_blocks:
            x0, top, x1, bottom = block.bbox
            x = offset_x + x0 * scale
            y = offset_y + top * scale
            w = max((x1 - x0) * scale, 0.2)
            h = max((bottom - top) * scale, 0.1)
            if block.kind == "table" and block.table and block.table.rows:
                rows = block.table.normalized()
                chunks = _table_chunks(rows)
                for index, chunk in enumerate(chunks):
                    target = slide if index == 0 else prs.slides.add_slide(blank)
                    chunk_y = y if index == 0 else 0.35
                    _add_table(
                        target,
                        chunk,
                        x,
                        chunk_y,
                        w,
                        h,
                        DEFAULT_FONT_PT,
                        table_model=block.table if index == 0 else None,
                        scale=scale,
                        page_has_background=has_bg,
                    )
            elif block.kind == "image":
                _add_picture(slide, block.image, x, y, w, h)
            elif block.text or block.lines:
                _add_block_text(slide, block, x, y, w, h, scale, DEFAULT_FONT_PT)

    prs.save(out_path)
    return out_path
