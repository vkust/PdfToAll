"""DOCX renderer: Document model -> .docx (python-docx, MIT).

Two modes:
  * layout (default) — page-by-page absolute geometry: positioned VML text
    boxes with real styled Word paragraphs/runs, floating tables (`w:tblpPr`)
    with cell widths/heights/fills/borders, anchored DrawingML pictures and a
    vector-only decoration layer behind content. This is the fidelity mode.
  * flow — classic linear editable stream of Word styles/paragraphs/tables
    whose page size/margins/fonts/alignment are derived from the PDF.

Both keep the document editable in Word/LibreOffice.
"""

from __future__ import annotations

from io import BytesIO

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from ..model import Block, Document, sanitize_text


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _page_layout(doc: Document) -> tuple[float, float, float, float, float, float]:
    """Return first page size and content-derived margins (points)."""
    first = doc.pages[0] if doc.pages else None
    page_w = float(first.width) if first and first.width > 0 else 595.0
    page_h = float(first.height) if first and first.height > 0 else 842.0
    lefts: list[float] = []
    rights: list[float] = []
    tops: list[float] = []
    bottoms: list[float] = []
    for page in doc.pages:
        pw = float(page.width) if page.width > 0 else page_w
        ph = float(page.height) if page.height > 0 else page_h
        page_area = max(1.0, pw * ph)
        for block in page.blocks:
            x0, top, x1, bottom = block.bbox
            if x1 <= x0 or bottom <= top:
                continue
            if block.kind == "image" and (x1 - x0) * (bottom - top) >= 0.85 * page_area:
                continue
            if x1 < 0 or bottom < 0 or x0 > pw or top > ph:
                continue
            lefts.append(_clamp(x0, 0.0, pw))
            rights.append(_clamp(pw - x1, 0.0, pw))
            tops.append(_clamp(top, 0.0, ph))
            bottoms.append(_clamp(ph - bottom, 0.0, ph))
    default = 54.0
    left = _clamp(min(lefts) if lefts else default, 18.0, min(126.0, page_w * 0.32))
    right = _clamp(min(rights) if rights else default, 18.0, min(126.0, page_w * 0.32))
    top = _clamp(min(tops) if tops else default, 18.0, min(110.0, page_h * 0.25))
    bottom = _clamp(min(bottoms) if bottoms else default, 18.0, min(110.0, page_h * 0.25))
    if left + right > page_w * 0.8:
        left = right = default
    if top + bottom > page_h * 0.7:
        top = bottom = default
    return page_w, page_h, left, right, top, bottom


def _body_style(doc: Document) -> tuple[float, str]:
    sizes: dict[float, int] = {}
    fonts: dict[str, int] = {}
    for page in doc.pages:
        for block in page.blocks:
            if block.kind in ("paragraph", "bullet", "caption") and block.text:
                if 5.0 <= block.font_size <= 36.0:
                    key = round(block.font_size, 1)
                    sizes[key] = sizes.get(key, 0) + len(block.text)
                if block.font_name:
                    fonts[block.font_name] = fonts.get(block.font_name, 0) + len(block.text)
    body_size = max(sizes, key=sizes.__getitem__) if sizes else 10.5
    default_font = max(fonts, key=fonts.__getitem__) if fonts else "Calibri"
    return body_size, default_font


def _alignment(block: Block, page_width: float, left_margin: float, right_margin: float) -> WD_ALIGN_PARAGRAPH:
    x0, _top, x1, _bottom = block.bbox
    if x1 <= x0:
        return WD_ALIGN_PARAGRAPH.LEFT
    content_left = left_margin
    content_right = page_width - right_margin
    content_w = max(1.0, content_right - content_left)
    block_w = x1 - x0
    center = (x0 + x1) / 2.0
    page_center = page_width / 2.0
    if x1 >= content_right - 12.0 and x0 > content_left + 0.35 * content_w and center > page_center + 15.0:
        return WD_ALIGN_PARAGRAPH.RIGHT
    if abs(center - page_center) <= 12.0 and block_w < content_w * 0.88 and x0 > content_left + 12.0:
        return WD_ALIGN_PARAGRAPH.CENTER
    return WD_ALIGN_PARAGRAPH.LEFT


def _table_alignment(alignment: WD_ALIGN_PARAGRAPH) -> WD_TABLE_ALIGNMENT:
    if alignment == WD_ALIGN_PARAGRAPH.CENTER:
        return WD_TABLE_ALIGNMENT.CENTER
    if alignment == WD_ALIGN_PARAGRAPH.RIGHT:
        return WD_TABLE_ALIGNMENT.RIGHT
    return WD_TABLE_ALIGNMENT.LEFT


def _style_run(run, block: Block, body_size: float, default_font: str, *, use_block_size: bool = True) -> None:
    if use_block_size and 5.0 <= block.font_size <= 72.0:
        run.font.size = Pt(block.font_size)
    elif use_block_size:
        run.font.size = Pt(body_size)
    run.font.name = block.font_name or default_font
    run.font.color.rgb = RGBColor(0, 0, 0)
    if block.bold:
        run.bold = True


def _configure_page(section, page_w: float, page_h: float, margins: tuple[float, float, float, float]) -> None:
    left, right, top, bottom = margins
    section.orientation = WD_ORIENT.LANDSCAPE if page_w > page_h else WD_ORIENT.PORTRAIT
    section.page_width = Pt(page_w)
    section.page_height = Pt(page_h)
    section.left_margin = Pt(left)
    section.right_margin = Pt(right)
    section.top_margin = Pt(top)
    section.bottom_margin = Pt(bottom)


def render_docx(doc: Document, out_path: str, mode: str = "layout") -> str:
    """Render DOCX.

    mode="layout" (default) reproduces each PDF page with absolute geometry
    (positioned text boxes, floating tables, anchored images). mode="flow"
    produces the classic linear editable stream of paragraphs/headings/lists.
    """
    mode = (mode or "layout").lower()
    if mode not in ("layout", "flow"):
        raise ValueError(f"unknown DOCX layout mode '{mode}'; supported: layout, flow")
    if mode == "layout":
        from .docx_layout import render_layout_docx

        return render_layout_docx(doc, out_path)
    return _render_flow_docx(doc, out_path)


def _render_flow_docx(doc: Document, out_path: str) -> str:
    d = DocxDocument()
    body_size, default_font = _body_style(doc)
    page_w, page_h, left, right, top, bottom = _page_layout(doc)
    content_w = max(72.0, page_w - left - right)
    content_h = max(72.0, page_h - top - bottom)

    normal = d.styles["Normal"]
    normal.font.name = default_font
    normal.font.size = Pt(body_size)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(3)
    normal.paragraph_format.line_spacing = 1.0
    for level in range(1, 5):
        style = d.styles[f"Heading {level}"]
        style.font.name = default_font
        style.font.color.rgb = RGBColor(0, 0, 0)

    first_section = d.sections[0]
    _configure_page(first_section, page_w, page_h, (left, right, top, bottom))
    current_size = (page_w, page_h)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"

    for page_index, page in enumerate(doc.pages):
        page_pw = float(page.width) if page.width > 0 else page_w
        page_ph = float(page.height) if page.height > 0 else page_h
        if page_index > 0:
            if abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0:
                section = d.add_section(WD_SECTION.NEW_PAGE)
                _configure_page(section, page_pw, page_ph, (left, right, top, bottom))
                current_size = (page_pw, page_ph)
            else:
                d.add_page_break()
        page_content_w = max(72.0, page_pw - left - right)
        page_content_h = max(72.0, page_ph - top - bottom)
        page_content_w = min(content_w, page_content_w)
        page_content_h = min(content_h, page_content_h)
        for block in page.blocks:
            text = sanitize_text(block.text)
            alignment = _alignment(block, page_pw, left, right)
            if block.kind == "heading":
                level = min(max(block.level or 1, 1), 4)
                p = d.add_paragraph(style=f"Heading {level}")
                p.alignment = alignment
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.space_before = Pt(6)
                p.paragraph_format.space_after = Pt(3)
                run = p.add_run(text)
                _style_run(run, block, body_size, default_font, use_block_size=5.0 <= block.font_size <= 72.0)
            elif block.kind == "bullet":
                style = "List Number" if block.marker[:1].isdigit() else "List Bullet"
                p = d.add_paragraph(style=style)
                p.alignment = alignment
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(text)
                _style_run(run, block, body_size, default_font)
            elif block.kind == "caption":
                p = d.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_after = Pt(4)
                run = p.add_run(text)
                run.italic = True
                _style_run(run, block, max(8.0, body_size - 1.0), default_font)
            elif block.kind == "image" and block.image and block.image.data:
                width_pt = block.bbox[2] - block.bbox[0] or float(block.image.width or 200)
                height_pt = block.bbox[3] - block.bbox[1] or float(block.image.height or 120)
                scale = min(1.0, page_content_w / max(width_pt, 1.0), page_content_h / max(height_pt, 1.0))
                paragraph = d.add_paragraph()
                paragraph.alignment = _alignment(block, page_pw, left, right)
                paragraph.paragraph_format.space_before = Pt(3)
                paragraph.paragraph_format.space_after = Pt(4)
                paragraph.add_run().add_picture(
                    BytesIO(block.image.data), width=Pt(width_pt * scale), height=Pt(height_pt * scale)
                )
            elif block.kind == "table" and block.table and block.table.rows:
                rows = block.table.normalized()
                table_w = float(block.bbox[2] - block.bbox[0]) if block.bbox[2] > block.bbox[0] else page_content_w
                table_w = _clamp(table_w, 36.0, page_content_w)
                cols = max(1, len(rows[0]))
                col_w = table_w / cols
                table = d.add_table(rows=len(rows), cols=cols)
                table.style = "Table Grid"
                table.autofit = False
                table.alignment = _table_alignment(_alignment(block, page_pw, left, right))
                for column in table.columns:
                    column.width = Pt(col_w)
                cell_size = block.font_size if 5.0 <= block.font_size <= 72.0 else body_size
                for r, row in enumerate(rows):
                    for c, cell in enumerate(row):
                        cell_obj = table.cell(r, c)
                        cell_obj.width = Pt(col_w)
                        cell_par = cell_obj.paragraphs[0]
                        cell_par.paragraph_format.space_before = Pt(0)
                        cell_par.paragraph_format.space_after = Pt(0)
                        run = cell_par.add_run(sanitize_text(cell))
                        run.font.size = Pt(cell_size)
                        run.font.name = block.font_name or default_font
                        if r == 0:
                            run.bold = True
            elif text:
                p = d.add_paragraph()
                p.alignment = alignment
                run = p.add_run(text)
                _style_run(run, block, body_size, default_font)

    d.save(out_path)
    return out_path
