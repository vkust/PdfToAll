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

import contextlib
import re
import statistics
from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Inches, Pt

from ..model import (
    Block,
    Document,
    Page,
    Table,
    TextRun,
    cell_visual_lines,
    sanitize_text,
)
from .docx_layout import estimate_font_size

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
MAX_TABLE_ROWS = 16
DEFAULT_FONT_PT = 10.0
MIN_FONT_PT = 5.0
_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
_TOC_LEADER_RE = re.compile(r"(?::{2,}|\.{4,}|(?:\.\s*){4,})")


def _line_specs(line, block: Block) -> list[TextRun]:
    if line.runs:
        specs = [run for run in line.runs if sanitize_text(run.text or "")]
        if specs:
            return specs
    return [
        TextRun(
            text=line.text,
            font_name=line.font_name or block.font_name,
            font_size=line.font_size or block.font_size,
            bold=line.bold or block.bold,
            italic=line.italic or block.italic,
            color=line.color or block.color,
        )
    ]


def _add_line_runs(
    paragraph,
    line,
    block: Block,
    specs: list[TextRun],
    *,
    scale: float,
    fallback_pt: float,
) -> None:
    for item in specs:
        text = sanitize_text(item.text or "")
        if not text:
            continue
        size = item.font_size or line.font_size or block.font_size or fallback_pt
        run = paragraph.add_run()
        _style_run(
            run,
            text,
            size_pt=size * scale * 72.0,
            bold=item.bold,
            italic=item.italic,
            underline=item.underline,
            font_name=item.font_name or line.font_name or block.font_name,
            color=item.color or line.color or block.color,
        )


def _set_paragraph_indent(paragraph, left_pt: float, indent_pt: float) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    if abs(left_pt) > 0.25:
        p_pr.set("marL", str(round(Pt(left_pt).emu)))
    if abs(indent_pt) > 0.25:
        p_pr.set("indent", str(round(Pt(indent_pt).emu)))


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


def _line_specs_with_marker(line, block: Block, first_line: bool) -> list[TextRun]:
    specs = _line_specs(line, block)
    if not first_line or block.kind != "bullet":
        return specs
    marker = sanitize_text(block.marker or "").strip()
    if not marker:
        return specs
    joined = "".join(sanitize_text(run.text or "") for run in specs).lstrip()
    if joined.startswith(marker):
        return specs
    base = specs[0] if specs else TextRun(
        text=line.text,
        font_name=line.font_name or block.font_name,
        font_size=line.font_size or block.font_size,
        bold=line.bold or block.bold,
        italic=line.italic or block.italic,
        color=line.color or block.color,
    )
    marker_run = TextRun(
        text=f"{marker} ",
        font_name=base.font_name,
        font_size=base.font_size,
        bold=base.bold,
        italic=base.italic,
        underline=base.underline,
        color=base.color,
    )
    return [marker_run, *specs]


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
    lines = [line for line in block.lines if sanitize_text(line.text or "").strip()]
    if lines:
        if len(lines) == 1:
            line = lines[0]
            lx0, ltop, lx1, lbottom = line.bbox
            line_x = x + (lx0 - block.bbox[0]) * scale
            line_y = y + (ltop - block.bbox[1]) * scale
            line_w = max((lx1 - lx0) * scale, 0.05)
            line_h = max((lbottom - ltop) * scale, 0.04)
            _, tf = _add_textbox(slide, line_x, line_y, line_w + 0.12, line_h + 0.03, word_wrap=False)
            _add_line_runs(
                tf.paragraphs[0],
                line,
                block,
                _line_specs_with_marker(line, block, True),
                scale=scale,
                fallback_pt=fallback_pt,
            )
            return
        toc = bool(_TOC_LEADER_RE.search(sanitize_text(block.text or "")))
        pitches = [
            float(lines[i].bbox[1]) - float(lines[i - 1].bbox[1])
            for i in range(1, len(lines))
            if float(lines[i].bbox[1]) > float(lines[i - 1].bbox[1])
        ]
        pitch_pt = statistics.median(pitches) * scale * 72.0 if pitches else 0.0
        continuation = [float(line.bbox[0]) for line in lines[1:]]
        base_x = statistics.median(continuation)
        uniform_continuation = not toc and all(abs(x0 - base_x) <= 0.75 for x0 in continuation)
        if toc:
            base_x = float(lines[0].bbox[0])
        align = block.align if block.align in ("center", "right") else "left"
        if block.kind in ("paragraph", "bullet") and block.align == "justify" and not toc:
            align = "justify"
        # One editable text block per PDF paragraph/heading instead of a
        # separate textbox per visual line. PDF line breaks are kept as soft
        # line breaks inside one paragraph, so editing selects the whole block
        # while the original line layout never reflows or overlaps neighbours.
        _, tf = _add_textbox(slide, x, y, max(w + 0.02, 0.2), max(h, 0.1), word_wrap=False)
        if uniform_continuation:
            para = tf.paragraphs[0]
            para.alignment = _ALIGN[align]
            para.space_before = Pt(0)
            para.space_after = Pt(0)
            if pitch_pt > 0:
                para.line_spacing = Pt(round(pitch_pt, 2))
            if align in ("left", "justify"):
                _set_paragraph_indent(
                    para,
                    (base_x - float(block.bbox[0])) * scale * 72.0,
                    (float(lines[0].bbox[0]) - base_x) * scale * 72.0,
                )
            for index, line in enumerate(lines):
                if index:
                    para.add_line_break()
                _add_line_runs(
                    para,
                    line,
                    block,
                    _line_specs_with_marker(line, block, index == 0),
                    scale=scale,
                    fallback_pt=fallback_pt,
                )
            return
        for index, line in enumerate(lines):
            para = tf.paragraphs[0] if index == 0 else tf.add_paragraph()
            para.alignment = _ALIGN[align]
            para.space_before = Pt(0)
            para.space_after = Pt(0)
            if pitch_pt > 0:
                para.line_spacing = Pt(round(pitch_pt, 2))
            if align in ("left", "justify"):
                left_pt = (float(line.bbox[0]) - float(block.bbox[0])) * scale * 72.0
                if abs(left_pt) > 0.25:
                    _set_paragraph_indent(para, left_pt, 0.0)
            _add_line_runs(
                para,
                line,
                block,
                _line_specs_with_marker(line, block, index == 0),
                scale=scale,
                fallback_pt=fallback_pt,
            )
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


def _set_cell_border(tc_pr, side: str, color: str, width_emu: int) -> None:
    tag = f"a:ln{side}"
    existing = tc_pr.find(qn(tag))
    if existing is not None:
        tc_pr.remove(existing)
    line = OxmlElement(tag)
    line.set("w", str(max(9525, width_emu)))
    solid = OxmlElement("a:solidFill")
    clr = OxmlElement("a:srgbClr")
    clr.set("val", color)
    solid.append(clr)
    line.append(solid)
    dash = OxmlElement("a:prstDash")
    dash.set("val", "solid")
    line.append(dash)
    successor_tags = {
        "lnL",
        "lnR",
        "lnT",
        "lnB",
        "lnTlToBr",
        "lnBlToTr",
        "cell3D",
        "noFill",
        "solidFill",
        "gradFill",
        "blipFill",
        "pattFill",
        "grpFill",
        "headers",
        "extLst",
    }
    order = {"L": 0, "R": 1, "T": 2, "B": 3}
    successor = None
    for child in tc_pr:
        local = etree_local(child)
        if local in successor_tags and (local not in ("lnL", "lnR", "lnT", "lnB") or order[local[2]] > order[side]):
            successor = child
            break
    if successor is not None:
        successor.addprevious(line)
    else:
        tc_pr.append(line)


def etree_local(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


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
    native_meta = bool(meta)
    if meta:
        meta = [
            (list(row[:col_count]) + [None] * max(0, col_count - len(row)))
            for row in meta
        ]
    tbl_pr = shape._element.graphic.graphicData.tbl.tblPr
    if table_model and table_model.col_edges and len(table_model.col_edges) == col_count + 1:
        edges = table_model.col_edges
        total = max(edges[-1] - edges[0], 1.0)
        for c in range(col_count):
            fraction = (edges[c + 1] - edges[c]) / total
            table.columns[c].width = Emu(int(Inches(width).emu * fraction))
    if table_model and table_model.row_edges and len(table_model.row_edges) == row_count + 1:
        row_edges = table_model.row_edges
        total = max(row_edges[-1] - row_edges[0], 1.0)
        for r in range(row_count):
            h_frac = (row_edges[r + 1] - row_edges[r]) / total
            table.rows[r].height = Emu(int(Inches(total_h).emu * h_frac))

    owner: list[list[tuple[int, int]]] = [[(r, c) for c in range(col_count)] for r in range(row_count)]
    spans: list[tuple[int, int, int, int]] = []
    if native_meta:
        for r in range(row_count):
            for c in range(col_count):
                info = meta[r][c]
                if info is None:
                    continue
                rs = max(1, int(info.rowspan or 1))
                cs = max(1, int(info.colspan or 1))
                if rs == 1 and cs == 1:
                    continue
                end_r = min(row_count - 1, r + rs - 1)
                end_c = min(col_count - 1, c + cs - 1)
                spans.append((r, c, end_r, end_c))
                for rr in range(r, end_r + 1):
                    for cc in range(c, end_c + 1):
                        owner[rr][cc] = (r, c)
        for r, c, end_r, end_c in spans:
            if end_r > r or end_c > c:
                with contextlib.suppress(Exception):
                    table.cell(r, c).merge(table.cell(end_r, end_c))
    has_explicit_borders = bool(table_model and table_model.border_color)
    if has_explicit_borders:
        for child in list(tbl_pr):
            if etree_local(child) == "tableStyleId":
                tbl_pr.remove(child)
        style_el = OxmlElement("a:tableStyleId")
        style_el.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
        tbl_pr.append(style_el)
    tbl_pr.set("firstRow", "0")
    tbl_pr.set("bandRow", "0")
    border_hex = (
        (table_model.border_color or "").strip().lstrip("#").upper()
        if has_explicit_borders
        else ""
    )
    has_border_color = len(border_hex) == 6 and all(ch in "0123456789ABCDEF" for ch in border_hex)
    border_width = float(table_model.border_width or 0.5) if table_model else 0.5
    border_emu = int(Pt(max(0.5, border_width * scale * 72.0)).emu)

    for r in range(row_count):
        for c in range(col_count):
            if native_meta and owner[r][c] != (r, c):
                continue
            cell = table.cell(r, c)
            cell_meta = meta[r][c] if meta and r < len(meta) and c < len(meta[r]) else None
            cell.text = ""
            tf = cell.text_frame
            tf.word_wrap = True
            # PowerPoint table cells take padding from tcPr@marL/marR/marT/marB
            # (cell.margin_*), NOT from the text-frame bodyPr insets. Default
            # 0.1in side margins squeezed narrow columns, wrapping numbers and
            # growing rows past the slide bottom.
            cell.margin_left = Inches(0.02)
            cell.margin_right = Inches(0.02)
            cell.margin_top = Inches(0.01)
            cell.margin_bottom = Inches(0.01)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            para = tf.paragraphs[0]
            para.space_before = Pt(0)
            para.space_after = Pt(0)
            if cell_meta and cell_meta.align in _ALIGN:
                para.alignment = _ALIGN[cell_meta.align]
            elif r > 0 and table_model and table_model.border_color:
                para.alignment = PP_ALIGN.LEFT

            visual_lines = cell_visual_lines(cell_meta) if cell_meta and cell_meta.runs else []
            fallback_text = (
                sanitize_text(rows[r][c]) if c < len(rows[r]) else ""
            )
            if not visual_lines and fallback_text:
                visual_lines = [
                    [TextRun(text=part, font_size=cell_meta.font_size if cell_meta else font_pt)]
                    for part in fallback_text.split("\n")
                ]
            if len(visual_lines) > 1:
                para.line_spacing = 0.95
            for line_index, line_runs in enumerate(visual_lines):
                if line_index:
                    para.add_line_break()
                for item in line_runs:
                    text = sanitize_text(item.text or "")
                    if not text:
                        continue
                    run = para.add_run()
                    item_size = item.font_size or (cell_meta.font_size if cell_meta else 0.0) or font_pt
                    style_bold = item.bold or (
                        bool(cell_meta and cell_meta.bold)
                    ) or (r == 0 and not (cell_meta and cell_meta.font_size))
                    style_italic = item.italic or bool(cell_meta and cell_meta.italic)
                    _style_run(
                        run,
                        text,
                        size_pt=max(MIN_FONT_PT, item_size * scale * 72.0),
                        bold=style_bold,
                        italic=style_italic,
                        underline=item.underline,
                        font_name=item.font_name or (cell_meta.font_name if cell_meta else ""),
                        color=item.color or (cell_meta.color if cell_meta else ""),
                    )
            fill = cell_meta.fill if cell_meta else ""
            if fill and _rgb(fill) is not None:
                cell.fill.solid()
                cell.fill.fore_color.rgb = _rgb(fill)
            elif page_has_background or meta:
                cell.fill.background()
            if cell_meta and abs((cell_meta.rotation or 0.0) - 90.0) <= 5.0:
                cell._tc.get_or_add_tcPr().set("vert", "vert270")
            elif cell_meta and abs((cell_meta.rotation or 0.0) - 270.0) <= 5.0:
                cell._tc.get_or_add_tcPr().set("vert", "vert")
            if has_border_color:
                tc_pr = cell._tc.get_or_add_tcPr()
                for side in ("L", "R", "T", "B"):
                    _set_cell_border(tc_pr, side, border_hex, border_emu)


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
        cover = prs.slides.add_slide(blank)
        _box, tf = _add_textbox(cover, 0.9, 2.2, SLIDE_W_IN - 1.8, 1.8)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = tf.paragraphs[0]
        para.alignment = PP_ALIGN.CENTER
        run = para.add_run()
        _style_run(
            run,
            sanitize_text(doc.title),
            size_pt=36,
            bold=True,
            font_name="Arial",
            color="#1F2937",
        )
        _sub_box, sub_tf = _add_textbox(cover, 0.9, 4.35, SLIDE_W_IN - 1.8, 0.8)
        sub_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        sub_para = sub_tf.paragraphs[0]
        sub_para.alignment = PP_ALIGN.CENTER
        sub_run = sub_para.add_run()
        _style_run(
            sub_run,
            f"Converted from PDF · {doc.page_count} pages",
            size_pt=16,
            font_name="Arial",
            color="#64748B",
        )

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
