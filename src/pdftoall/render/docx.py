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

import copy
import math
import re
import statistics
from dataclasses import replace
from io import BytesIO

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from ..model import (
    Block,
    Document,
    TableCell,
    TextLine,
    TextRun,
    cell_visual_lines,
    sanitize_text,
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _page_layout(doc: Document) -> tuple[float, float, float, float, float, float]:
    """Return first page size and content-derived margins (points)."""
    first = doc.pages[0] if doc.pages else None
    page_w = float(first.width) if first and first.width > 0 else 595.0
    page_h = float(first.height) if first and first.height > 0 else 842.0
    lefts: list[float] = []
    rights: list[float] = []
    all_lefts: list[float] = []
    all_rights: list[float] = []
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
            all_lefts.append(_clamp(x0, 0.0, pw))
            all_rights.append(_clamp(pw - x1, 0.0, pw))
            if block.kind not in ("table", "image"):
                lefts.append(_clamp(x0, 0.0, pw))
                rights.append(_clamp(pw - x1, 0.0, pw))
            tops.append(_clamp(top, 0.0, ph))
            bottoms.append(_clamp(ph - bottom, 0.0, ph))
    default = 54.0
    if not lefts:
        lefts = all_lefts
    if not rights:
        rights = all_rights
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


def _hex_rgb(color: str) -> RGBColor:
    value = (color or "").strip().lstrip("#").upper()
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return RGBColor(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    return RGBColor(0, 0, 0)


def _hex6(color: str, fallback: str = "000000") -> str:
    value = (color or "").strip().lstrip("#").upper()
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return value
    return fallback


def _safe_size(value: float | None, fallback: float) -> float:
    return float(value) if value and 4.0 <= float(value) <= 72.0 else float(fallback)


def _alignment(block: Block, page_width: float, left_margin: float, right_margin: float) -> WD_ALIGN_PARAGRAPH:
    x0, _top, x1, _bottom = block.bbox
    if x1 <= x0:
        return WD_ALIGN_PARAGRAPH.LEFT
    explicit = (getattr(block, "align", "") or "").lower()
    if explicit == "center":
        return WD_ALIGN_PARAGRAPH.CENTER
    if explicit == "right":
        return WD_ALIGN_PARAGRAPH.RIGHT
    if explicit == "justify":
        return WD_ALIGN_PARAGRAPH.JUSTIFY
    if explicit == "left":
        return WD_ALIGN_PARAGRAPH.LEFT
    content_left = left_margin
    content_right = page_width - right_margin
    content_w = max(1.0, content_right - content_left)
    block_w = x1 - x0
    center = (x0 + x1) / 2.0
    content_center = (content_left + content_right) / 2.0
    if getattr(block, "tab_stop", 0.0) > 0.0:
        return WD_ALIGN_PARAGRAPH.LEFT
    if x1 >= content_right - 12.0 and x0 > content_left + 0.35 * content_w and center > content_center + 15.0:
        return WD_ALIGN_PARAGRAPH.RIGHT
    if abs(center - content_center) <= max(12.0, content_w * 0.035) and block_w < content_w * 0.88 and x0 > content_left + 12.0:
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


_OCR_BULLET_RE = re.compile(r"^\s*(\d{1,3}[.)]|[-\u2013\u2014\u2022\u25cf\u25aa\u25e6])\s*(.*)$", re.S)


def _cell_from_plain(text: str) -> TableCell:
    return TableCell(text=text)


def _insert_before_first(parent, child, tags: tuple[str, ...]) -> None:
    """Insert child before the first existing child with one of the OOXML tags."""
    for tag in tags:
        found = parent.find(qn(tag))
        if found is not None:
            found.addprevious(child)
            return
    parent.append(child)


def _set_flow_cell_margins(cell, left: float, right: float) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:tcMar"))
    if existing is not None:
        tc_pr.remove(existing)
    margins = OxmlElement("w:tcMar")
    for tag, value in (
        ("w:top", 0.0),
        ("w:left", left),
        ("w:bottom", 0.0),
        ("w:right", right),
    ):
        node = OxmlElement(tag)
        node.set(qn("w:w"), str(max(0, round(value * 20))))
        node.set(qn("w:type"), "dxa")
        margins.append(node)
    _insert_before_first(
        tc_pr,
        margins,
        ("w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark"),
    )


def _set_flow_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:shd"))
    if existing is not None:
        tc_pr.remove(existing)
    if not fill:
        return
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), _hex6(fill, "FFFFFF"))
    _insert_before_first(
        tc_pr,
        shd,
        ("w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark"),
    )


def _set_flow_table_borders(table, color: str, width: float) -> None:
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    if not color:
        return
    edges = OxmlElement("w:tblBorders")
    sz = max(2, min(48, round(max(width, 0.1) * 8)))
    for tag in ("w:top", "w:left", "w:bottom", "w:right", "w:insideH", "w:insideV"):
        edge = OxmlElement(tag)
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), str(sz))
        edge.set(qn("w:space"), "0")
        edge.set(qn("w:color"), _hex6(color, "000000"))
        edges.append(edge)
    _insert_before_first(tbl_pr, edges, ("w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"))


def _set_flow_table_width(table, width_pt: float) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        _insert_before_first(tbl_pr, tbl_w, ("w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"))
    tbl_w.set(qn("w:w"), str(max(1, round(width_pt * 20))))
    tbl_w.set(qn("w:type"), "dxa")


def _set_flow_table_indent(table, indent_pt: float) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_ind = tbl_pr.find(qn("w:tblInd"))
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        _insert_before_first(
            tbl_pr,
            tbl_ind,
            ("w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"),
        )
    tbl_ind.set(qn("w:w"), str(max(0, round(indent_pt * 20))))
    tbl_ind.set(qn("w:type"), "dxa")


def _cell_line_pitch(cell: TableCell, n_lines: int, size: float) -> float | None:
    """Exact line pitch (pt) matching how PDF table cells spread their lines."""
    if n_lines <= 1:
        return None
    engine_pitch = float(getattr(cell, "line_pitch", 0.0) or 0.0)
    if engine_pitch > 0.5 and size * 0.70 <= engine_pitch <= size * 4.0:
        return engine_pitch
    if cell.bbox and len(cell.bbox) == 4:
        cell_h = float(cell.bbox[3]) - float(cell.bbox[1])
        avail = cell_h - float(cell.pad_top or 0.0) - float(cell.pad_bottom or 0.0)
        if avail > 0:
            pitch = (avail - size) / (n_lines - 1)
            # Exact 1em leading still renders small table glyphs without
            # clipping; the old 1.05em floor fell back to 1.28em and
            # overflowed fixed rows (last visual line crossed the border).
            if size * 0.90 <= pitch <= size * 3.5:
                return pitch
    return round(size * 1.15, 2)


def _font_pt(size: float):
    """Word stores font sizes in half-points; round (not truncate) like Word's UI."""
    return Pt(round(float(size) * 2.0) / 2.0)


def _add_text_run(
    paragraph,
    text: str,
    *,
    font_name: str,
    font_size: float,
    bold: bool,
    italic: bool,
    underline: bool = False,
    color: str = "",
    char_spacing: int = 0,
    rise: float = 0.0,
):
    run = paragraph.add_run(text)
    run.font.size = _font_pt(font_size)
    run.font.name = font_name or "Arial"
    run.bold = bool(bold)
    run.italic = bool(italic)
    if underline:
        run.underline = True
    run.font.color.rgb = _hex_rgb(color)
    if char_spacing or abs(rise) > 0.05:
        rpr = run._r.get_or_add_rPr()
        if abs(rise) > 0.05:
            position = OxmlElement("w:position")
            position.set(qn("w:val"), str(round(rise * 2.0)))
            _insert_before_first(
                rpr,
                position,
                (
                    "w:sz",
                    "w:szCs",
                    "w:highlight",
                    "w:u",
                    "w:effect",
                    "w:bdr",
                    "w:shd",
                    "w:fitText",
                    "w:vertAlign",
                    "w:rtl",
                    "w:cs",
                    "w:em",
                    "w:lang",
                ),
            )
        if char_spacing:
            spacing = OxmlElement("w:spacing")
            spacing.set(qn("w:val"), str(int(char_spacing)))
            _insert_before_first(
                rpr,
                spacing,
                (
                    "w:position",
                    "w:sz",
                    "w:szCs",
                    "w:highlight",
                    "w:u",
                    "w:effect",
                    "w:bdr",
                    "w:shd",
                    "w:fitText",
                    "w:vertAlign",
                    "w:rtl",
                    "w:cs",
                    "w:em",
                    "w:lang",
                ),
            )
    return run


def _add_break(paragraph) -> None:
    paragraph.add_run().add_break()


def _add_tab(paragraph) -> None:
    tab_run = paragraph.add_run()
    tab_run._r.append(OxmlElement("w:tab"))


def _append_styled_specs(
    paragraph,
    specs: list[TextRun],
    *,
    fallback_font: str,
    fallback_size: float,
    fallback_color: str = "",
    use_block_size: bool = True,
    char_spacing: int = 0,
    space_spacing: int | None = None,
):
    """Append runs with per-run style; tabs/newlines become w:tab/w:br.

    ``space_spacing`` optionally gives whitespace its own tracking (used to
    reproduce PDF justification when Word treats a manual-break line as the
    last/right-ragged line).
    """
    first_run = None
    for spec in specs:
        for piece in re.split(r"([\t\n])", sanitize_text(spec.text or "")):
            if not piece:
                continue
            if piece == "\t":
                _add_tab(paragraph)
                continue
            if piece == "\n":
                _add_break(paragraph)
                continue
            size = spec.font_size
            if not (size and 4.0 <= size <= 72.0):
                size = fallback_size
            pieces = (
                re.split(r"(\s+)", piece)
                if space_spacing is not None
                and any(ch.isspace() for ch in piece)
                else [piece]
            )
            for sub in pieces:
                if not sub:
                    continue
                spacing = space_spacing if sub.isspace() else char_spacing
                run = _add_text_run(
                    paragraph,
                    sub,
                    font_name=spec.font_name or fallback_font,
                    font_size=size,
                    bold=bool(spec.bold),
                    italic=bool(spec.italic),
                    underline=spec.underline,
                    color=spec.color or fallback_color,
                    char_spacing=spacing or 0,
                    rise=spec.rise,
                )
                if first_run is None:
                    first_run = run
    return first_run


def _line_spacing_plan(
    line: TextLine,
    block: Block,
    specs: list[TextRun],
    default_font: str,
    body_size: float,
    *,
    target_width: float | None = None,
) -> tuple[int, int | None]:
    """Return (glyph tracking, space tracking) to match a PDF line box width.

    Small font-metric deltas are compensated with per-character tracking; large
    positive deltas are PDF stretched word gaps and are distributed over the
    whitespace runs instead of letter-spacing the whole line.
    """
    from .docx_layout import _measure_line_width

    text = "".join(spec.text or "" for spec in specs)
    text_len = len(text)
    if text_len < 2 or "\t" in text:
        return 0, None
    if target_width is None:
        target_width = float(line.bbox[2]) - float(line.bbox[0])
    if target_width <= 0.1:
        return 0, None
    measured = _measure_line_width(line, block, default_font, body_size)
    if measured is None:
        return 0, None
    delta = target_width - measured
    if abs(delta) < 0.25:
        return 0, None
    if delta > measured * 0.75:
        # A line box far wider than its text is not justification (synthetic
        # test payloads / broken bboxes); stretching spaces would split runs.
        return 0, None
    if delta < 0.0:
        spacing = min(-1, math.floor(delta * 20.0 / text_len))
        return max(-80, min(0, spacing)), None
    candidate = round(delta * 20.0 / text_len)
    if 0 < candidate <= 8:
        return candidate, None
    spaces = sum(1 for ch in text if ch.isspace())
    if spaces > 0:
        space_twips = round((delta - 0.25) * 20.0 / spaces)
        if 0 < space_twips <= 4000:
            return 0, space_twips
    return 0, None


def _exact_line_plan(
    line,
    block: Block,
    default_font: str,
    body_size: float,
    *,
    fallback_font: str | None = None,
    fallback_size: float | None = None,
):
    """Return ``[(chunk_text, spec, spacing_twips), ...]`` or None.

    The plan reproduces the PDF's per-token x positions: each token gets small
    glyph tracking to match its source width and each whitespace gap gets
    exactly the source gap width. Returns None when font metrics or token boxes
    are unavailable so callers can fall back to uniform layout.
    """
    from .docx_layout import _measure_word_width

    boxes = getattr(line, "word_boxes", None) or []
    text = sanitize_text(line.text or "")
    if not boxes or not text or "\t" in text or "\n" in text:
        return None
    matches = list(re.finditer(r"\S+", text))
    if len(matches) != len(boxes):
        return None
    specs = _line_specs(line, block)
    styled: list[tuple[str, TextRun]] = []
    for spec in specs:
        for char in sanitize_text(spec.text or ""):
            styled.append((char, spec))
    if "".join(char for char, _spec in styled) != text:
        return None
    if fallback_font is None:
        fallback_font = line.font_name or block.font_name or default_font
    if fallback_size is None:
        fallback_size = line.font_size or block.font_size or body_size
    fallback_size = _safe_size(fallback_size, body_size)

    def measure(a: int, b: int) -> float | None:
        total = 0.0
        pos = a
        while pos < b:
            spec = styled[pos][1]
            end = pos + 1
            while end < b and styled[end][1] == spec:
                end += 1
            chunk = "".join(char for char, _spec in styled[pos:end])
            width = _measure_word_width(
                chunk,
                spec.font_name or fallback_font,
                _safe_size(spec.font_size, fallback_size),
                bool(spec.bold),
                bool(spec.italic),
            )
            if width is None:
                return None
            total += width
            pos = end
        return total

    plan: list[tuple[int, int, int]] = []
    for index, match in enumerate(matches):
        x0, x1 = float(boxes[index][0]), float(boxes[index][1])
        measured = measure(match.start(), match.end())
        if measured is None:
            return None
        delta = (x1 - x0) - measured
        if abs(delta) < 0.1:
            spacing = 0
        else:
            spacing = round(delta * 20.0 / max(1, match.end() - match.start()))
            if spacing < -80 or spacing > 80:
                return None
        plan.append((match.start(), match.end(), spacing))
        if index + 1 < len(matches):
            gap_start, gap_end = match.end(), matches[index + 1].start()
            gap = text[gap_start:gap_end]
            if not gap or not gap.isspace():
                return None
            target_gap = float(boxes[index + 1][0]) - x1
            natural = measure(gap_start, gap_end)
            if natural is None:
                return None
            delta_gap = target_gap - natural
            gap_spacing = (
                0
                if abs(delta_gap) < 0.05
                else round(delta_gap * 20.0 / max(1, len(gap)))
            )
            if gap_spacing < -1000 or gap_spacing > 4000:
                return None
            plan.append((gap_start, gap_end, gap_spacing))
    chunks: list[tuple[str, TextRun, int]] = []
    for start, end, spacing in plan:
        pos = start
        while pos < end:
            spec = styled[pos][1]
            chunk_end = pos + 1
            while chunk_end < end and styled[chunk_end][1] == spec:
                chunk_end += 1
            chunks.append(
                (
                    "".join(char for char, _spec in styled[pos:chunk_end]),
                    spec,
                    spacing,
                )
            )
            pos = chunk_end
    return chunks


def _append_exact_plan(
    paragraph,
    plan,
    *,
    fallback_font: str,
    fallback_size: float,
    fallback_color: str = "",
) -> None:
    for chunk, spec, spacing in plan:
        size = _safe_size(spec.font_size, fallback_size)
        _add_text_run(
            paragraph,
            chunk,
            font_name=spec.font_name or fallback_font,
            font_size=size,
            bold=bool(spec.bold),
            italic=bool(spec.italic),
            underline=spec.underline,
            color=spec.color or fallback_color,
            char_spacing=spacing,
            rise=spec.rise,
        )


def _append_exact_line(
    paragraph,
    line,
    block: Block,
    default_font: str,
    body_size: float,
    *,
    fallback_font: str | None = None,
    fallback_size: float | None = None,
    fallback_color: str = "",
) -> bool:
    """Append one visual line with PDF word positions and exact word gaps."""
    if fallback_font is None:
        fallback_font = line.font_name or block.font_name or default_font
    if fallback_size is None:
        fallback_size = line.font_size or block.font_size or body_size
    fallback_size = _safe_size(fallback_size, body_size)
    plan = _exact_line_plan(
        line,
        block,
        default_font,
        body_size,
        fallback_font=fallback_font,
        fallback_size=fallback_size,
    )
    if plan is None:
        return False
    _append_exact_plan(
        paragraph,
        plan,
        fallback_font=fallback_font,
        fallback_size=fallback_size,
        fallback_color=fallback_color,
    )
    return True


def _merge_flow_row_fragments(blocks: list[Block]) -> list[Block]:
    """Merge same-baseline line fragments split across adjacent blocks.

    Wide justified word gaps can make the engine split one visual row into
    separate blocks (for example ``[word`` / ``part]`` / ``URL:``).
    Flow mode keeps the reading order but joins such fragments back into one
    line using tab stops, so Word lays them out on the same visual row.
    """
    eligible_kinds = ("paragraph", "bullet", "heading", "caption")
    eligible: dict[tuple[int, int], Block] = {}
    for block_index, block in enumerate(blocks):
        if (
            block.kind not in eligible_kinds
            or getattr(block, "ocr_line", False)
            or block.kind in ("table", "image")
            or not block.lines
            or TOC_LEADER_RE.search(block.text or "")
            or (block.kind == "paragraph" and _is_prose_block(block))
        ):
            continue
        for line_index, line in enumerate(block.lines):
            if not line.text or not line.text.strip():
                continue
            eligible[(block_index, line_index)] = block

    if len(eligible) < 2:
        return blocks

    def row_key(block_index: int, line_index: int) -> tuple[float, float]:
        line = eligible[(block_index, line_index)].lines[line_index]
        baseline = float(getattr(line, "baseline", 0.0) or 0.0)
        if baseline <= 0.0:
            baseline = (float(line.bbox[1]) + float(line.bbox[3])) / 2.0
        return baseline, float(line.bbox[0])

    ordered = sorted(eligible.keys(), key=lambda key: row_key(*key))
    groups: list[list[tuple[int, int]]] = []
    group_base: list[float] = []
    for key in ordered:
        base, _x = row_key(*key)
        if groups and abs(base - group_base[-1]) <= 2.5:
            groups[-1].append(key)
        else:
            groups.append([key])
            group_base.append(base)

    removed: set[tuple[int, int]] = set()
    replacements: dict[tuple[int, int], TextLine] = {}
    for group in groups:
        if len(group) < 2:
            continue
        # Only join fragments that are actually separated horizontally; two
        # stacked lines that accidentally share a baseline are left alone.
        fragments = sorted(
            group,
            key=lambda key: (
                float(eligible[key].lines[key[1]].bbox[0]),
                key[0],
                key[1],
            ),
        )
        lines = [eligible[key].lines[key[1]] for key in fragments]
        if any(
            float(lines[i + 1].bbox[0]) < float(lines[i].bbox[2]) - 2.0
            for i in range(len(lines) - 1)
        ):
            continue
        owner_key = group[0]
        owner_line = eligible[owner_key].lines[owner_key[1]]
        merged_runs: list[TextRun] = []
        for index, line in enumerate(lines):
            if index:
                merged_runs.append(
                    TextRun(
                        text="\t",
                        font_name=owner_line.font_name,
                        font_size=owner_line.font_size,
                        color=owner_line.color,
                    )
                )
            if line.runs:
                merged_runs.extend(replace(run) for run in line.runs if run.text)
            else:
                merged_runs.append(
                    TextRun(
                        text=line.text,
                        font_name=line.font_name or owner_line.font_name,
                        font_size=line.font_size or owner_line.font_size,
                        bold=line.bold or owner_line.bold,
                        italic=line.italic or owner_line.italic,
                        color=line.color or owner_line.color,
                    )
                )
        baselines = [
            float(line.baseline)
            for line in lines
            if float(getattr(line, "baseline", 0.0) or 0.0) > 0.0
        ]
        merged = replace(
            owner_line,
            text="\t".join(line.text for line in lines),
            bbox=(
                min(float(line.bbox[0]) for line in lines),
                min(float(line.bbox[1]) for line in lines),
                max(float(line.bbox[2]) for line in lines),
                max(float(line.bbox[3]) for line in lines),
            ),
            baseline=statistics.median(baselines) if baselines else 0.0,
            runs=merged_runs,
            tab_stops=[float(line.bbox[0]) for line in lines[1:]],
        )
        replacements[owner_key] = merged
        for key in group:
            if key != owner_key:
                removed.add(key)

    result: list[Block] = []
    for block_index, block in enumerate(blocks):
        keys = [
            key
            for key in replacements
            if key[0] == block_index
        ] + [
            key
            for key in removed
            if key[0] == block_index
        ]
        if (
            not keys
            and (block_index, -1) not in replacements
            and not any(k[0] == block_index for k in list(replacements) + list(removed))
        ):
            # Cheap check: only touched blocks need a shallow copy.
            result.append(block)
            continue
        new_lines = []
        original_lines = block.lines or []
        for line_index, line in enumerate(original_lines):
            key = (block_index, line_index)
            if key in removed:
                continue
            new_lines.append(replacements.get(key, line))
        if not new_lines and original_lines and keys:
            continue
        if new_lines == original_lines:
            result.append(block)
        else:
            copy_block = copy.copy(block)
            copy_block.lines = new_lines
            result.append(copy_block)
    return result


def _add_line_tab_stops(paragraph, line, left: float, added: set[float]) -> None:
    for stop_abs in getattr(line, "tab_stops", None) or []:
        stop = round(float(stop_abs) - left, 2)
        if stop > 0.25 and stop not in added:
            paragraph.paragraph_format.tab_stops.add_tab_stop(
                Pt(stop), WD_TAB_ALIGNMENT.LEFT
            )
            added.add(stop)


def _line_has_uneven_gaps(line) -> bool:
    boxes = getattr(line, "word_boxes", None) or []
    if len(boxes) < 2:
        return False
    gaps = [
        max(0.0, float(boxes[index + 1][0]) - float(boxes[index][1]))
        for index in range(len(boxes) - 1)
    ]
    return max(gaps) - min(gaps) > 1.0


def _flow_lines_need_split(lines: list) -> bool:
    """True when PDF baselines vary too much for one Word paragraph.

    Word uses one exact line height for every soft-broken line of a paragraph.
    Source PDFs occasionally have variable baseline pitch (different line
    heights inside one block); Word would accumulate 1-3pt drift. Such blocks
    are rendered as one paragraph per visual line instead.
    """
    if len(lines) < 2:
        return False
    baselines = [float(getattr(line, "baseline", 0.0) or 0.0) for line in lines]
    if any(value <= 0.0 for value in baselines):
        return False
    pitches = [
        baselines[index] - baselines[index - 1] for index in range(1, len(baselines))
    ]
    if any(pitch <= 0.5 for pitch in pitches):
        return False
    median = statistics.median(pitches)
    cumulative = max(
        abs(baselines[index] - (baselines[0] + index * median))
        for index in range(len(baselines))
    )
    return cumulative > 0.9


def _dedupe_tab_stops(stops: list[float], tolerance: float = 0.25) -> list[float]:
    result: list[float] = []
    for stop in sorted(stops):
        if stop <= 0.25:
            continue
        if result and abs(stop - result[-1]) <= tolerance:
            continue
        result.append(round(stop, 2))
    return result


def _add_tab_stops(paragraph, stops: list[float]) -> None:
    for stop in stops:
        paragraph.paragraph_format.tab_stops.add_tab_stop(
            Pt(stop), WD_TAB_ALIGNMENT.LEFT
        )


def _add_tabs_to_target(
    paragraph, target: float, cursor_rel: float, stops: list[float]
) -> None:
    """Insert enough tab characters to jump over earlier stops to ``target``."""
    if target <= cursor_rel + 0.05:
        return
    count = sum(
        1
        for stop in stops
        if stop > cursor_rel + 0.01 and stop <= target + 0.26
    )
    if count <= 0:
        count = 1
    for _ in range(count):
        _add_tab(paragraph)


def _block_line_has_marker(current: str, marker: str) -> bool:
    current = (current or "").lstrip()
    marker = (marker or "").strip()
    if not current:
        return True
    if marker and current.startswith(marker):
        return True
    core = marker.rstrip(".)")
    if core and re.match(rf"^{re.escape(core)}(?=$|[\s])", current):
        return True
    return _line_has_list_marker(current)


def _justify_spaces_twips(
    line: TextLine,
    block: Block,
    default_font: str,
    body_size: float,
    *,
    target_width: float | None = None,
    specs: list[TextRun] | None = None,
) -> int:
    """Per-space w:spacing twips to make a full justified line reach its PDF width."""
    from .docx_layout import _measure_line_width

    if specs is None:
        specs = _line_specs(line, block)
    text = "".join(spec.text or "" for spec in specs)
    spaces = sum(1 for ch in text if ch.isspace())
    if spaces <= 0 or "\t" in text:
        return 0
    if target_width is None:
        target_width = float(line.bbox[2]) - float(line.bbox[0])
    if target_width <= 1.0:
        return 0
    measured = _measure_line_width(line, block, default_font, body_size)
    if measured is None:
        return 0
    delta = target_width - measured
    if delta <= 0.35:
        return 0
    twips = round((delta - 0.25) * 20.0 / spaces)
    return max(0, min(twips, 4000))


def _flow_line_char_spacing(
    line,
    block: Block,
    default_font: str,
    body_size: float,
    *,
    allow_positive: bool = False,
) -> int:
    """Rough per-char spacing (twips) so Win font metrics match the PDF line width."""
    try:
        from .docx_layout import _measure_line_width

        target = float(line.bbox[2]) - float(line.bbox[0])
        text_len = len(line.text or "")
        if target <= 0.0 or text_len < 2:
            return 0
        measured = _measure_line_width(line, block, default_font, body_size)
        if measured is None:
            return 0
        delta = target - measured
        if abs(delta) < 0.05:
            return 0
        if delta >= 0:
            # Justified paragraphs get their word spacing from Word itself;
            # positive tracking there would fight justification. Centered and
            # left-aligned lines inherit wider PDF font metrics (e.g. Newton
            # vs Times New Roman) and need a small positive track to match.
            if not allow_positive:
                return 0
            spacing = round(delta * 20.0 / text_len)
            if spacing <= 0 or spacing > 8:
                return 0
            return min(8, spacing)
        spacing = min(-1, math.floor(delta * 20.0 / text_len))
        return max(-80, min(0, spacing))
    except Exception:
        return 0


_BULLET_MARKERS = "•●■◆□❖▪◦"
_LIST_MARKER_RE = re.compile(
    r"^\s*(?:[\u2022\u25cf\u25a0\u25c6\u25a1\u2756\u25aa\u25e6\-\u2013\u2014*]"
    r"|\d+[.)]|[A-Za-z\u0410-\u044f\u0401\u0451][.)])\s*"
)


def _line_has_list_marker(text: str) -> bool:
    """True when a line already starts with its visible list marker glyph.

    UniDoc normalizes dash markers to ``block.marker == "•"`` while keeping
    the original dash in the line runs; renderers must not prepend a second
    bullet in front of such a line.
    """
    return bool(_LIST_MARKER_RE.match(text or ""))


def _split_bullet_runs(line, block: Block, default_font: str, body_size: float):
    """Split a list line starting with a bullet glyph into marker + body runs.

    Returns (marker_run, body_runs) or None. Uses the source body x stored on
    the line to later place an exact tab stop instead of relying on a single
    collapsed space.
    """
    body_x = float(getattr(line, "marker_body_x", 0.0) or 0.0)
    if body_x <= 0.0:
        return None
    runs = [replace(run) for run in (line.runs or []) if run.text]
    if not runs:
        runs = [
            TextRun(
                text=line.text,
                font_name=line.font_name or block.font_name,
                font_size=line.font_size or block.font_size,
                bold=line.bold or block.bold,
                italic=line.italic or block.italic,
                color=line.color or block.color,
            )
        ]
    first = runs[0]
    stripped = first.text.lstrip()
    if not stripped or stripped[0] not in _BULLET_MARKERS:
        return None
    marker = stripped[0]
    first_rest = stripped[1:]
    rest_specs: list[TextRun] = []
    if first_rest:
        rest_specs.append(replace(first, text=first_rest))
    rest_specs.extend(runs[1:])
    # Strip whitespace between the marker and the first body glyph.
    cleaned: list[TextRun] = []
    trimming = True
    for run in rest_specs:
        text = run.text or ""
        if trimming:
            text = text.lstrip()
            if not text:
                continue
            trimming = False
        cleaned.append(replace(run, text=text))
    if not cleaned:
        return None
    marker_run = replace(
        first,
        text=marker,
        font_name=first.font_name or line.font_name or default_font,
        font_size=first.font_size or line.font_size or body_size,
        bold=first.bold,
        italic=first.italic,
        underline=first.underline,
        color=first.color or line.color or block.color,
    )
    return marker_run, cleaned


def _line_specs(line, block: Block) -> list[TextRun]:
    if line.runs:
        specs = [run for run in line.runs if run.text]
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


def _add_line_runs(paragraph, line, block: Block, default_font: str, body_size: float) -> None:
    fallback_size = _safe_size(
        line.font_size or block.font_size,
        body_size,
    )
    fallback_font = line.font_name or block.font_name or default_font
    specs = _line_specs(line, block)
    for spec in specs:
        text = sanitize_text(spec.text or "")
        if not text:
            continue
        _add_text_run(
            paragraph,
            text,
            font_name=spec.font_name or fallback_font,
            font_size=_safe_size(spec.font_size or line.font_size or block.font_size, fallback_size),
            bold=spec.bold,
            italic=spec.italic,
            underline=spec.underline,
            color=spec.color or line.color or block.color,
            rise=spec.rise,
        )


def _set_flow_cell_text_direction(cell_obj, rotation: float) -> None:
    if abs((rotation or 0.0) - 90.0) <= 5.0:
        direction = "btLr"
    elif abs((rotation or 0.0) - 270.0) <= 5.0:
        direction = "tbRl"
    else:
        return
    tc_pr = cell_obj._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:textDirection"))
    if existing is not None:
        existing.set(qn("w:val"), direction)
        return
    text_dir = OxmlElement("w:textDirection")
    text_dir.set(qn("w:val"), direction)
    v_align = tc_pr.find(qn("w:vAlign"))
    if v_align is not None:
        v_align.addprevious(text_dir)
    else:
        tc_pr.append(text_dir)


def _fill_flow_cell(
    cell_obj,
    cell: TableCell,
    *,
    fallback_font: str,
    fallback_size: float,
    header_bold: bool = False,
    font_scale: float = 1.0,
    max_width: float | None = None,
    content_left: float | None = None,
) -> None:
    paragraphs = list(cell_obj.paragraphs)
    paragraph = paragraphs[0]
    for extra in paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    for run in list(paragraph.runs):
        run._element.getparent().remove(run._element)
    align = cell.align if cell.align in ("left", "center", "right", "justify") else "left"
    rotated = abs(float(cell.rotation or 0.0)) >= 1.0
    if rotated:
        align = "left"
    paragraph.alignment = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }[align]
    paragraph.paragraph_format.space_after = Pt(0)
    size = _safe_size(cell.font_size, fallback_size) * font_scale
    fit_limit = None
    if max_width is not None and font_scale == 1.0 and abs(float(cell.rotation or 0.0)) < 1.0:
        from .docx_layout import _fit_cell_font_size

        fitted = _fit_cell_font_size(
            cell, cell.font_name or fallback_font, size, max_width
        )
        if fitted is not None and fitted < size:
            fit_limit = fitted
            size = fitted
    lines = cell_visual_lines(cell)
    pitch = _cell_line_pitch(cell, len(lines), size)
    top_shift = 0.0
    if not rotated and cell.text_top_offset > 0.0:
        # Word top-aligned cells place glyphs at a line-height dependent offset
        # (~2pt for auto spacing). Source PDFs often start cell text lower
        # (vertically centered or merged blocks), so shift the paragraph by the
        # difference between the source text top and Word's natural top.
        exact_h = None
        if font_scale < 1.0:
            exact_h = round(size * 1.16, 1)
        elif pitch is not None:
            exact_h = round(pitch, 2)
        font_lower = (cell.font_name or fallback_font or "").lower()
        if exact_h is not None:
            if "times" in font_lower:
                glyph_ratio = 0.738
            elif "arial" in font_lower:
                glyph_ratio = 0.662
            else:
                glyph_ratio = 0.70
            natural_offset = 0.787 * exact_h + 0.2 - glyph_ratio * size
        else:
            natural_offset = 0.18 * size
        top_shift = max(0.0, float(cell.text_top_offset) - natural_offset)
    paragraph.paragraph_format.space_before = Pt(round(top_shift, 2))
    exact_plans: list = []
    if (
        not rotated
        and content_left is not None
        and len(cell.line_word_boxes) == len(lines)
        and lines
    ):
        dummy = Block(
            kind="paragraph",
            font_name=cell.font_name or fallback_font,
            font_size=size,
        )
        first_xs: list[float] = []
        for line_runs, boxes in zip(lines, cell.line_word_boxes, strict=True):
            line_text = "".join(run.text or "" for run in line_runs)
            if not boxes or len(boxes) != len(line_text.split()):
                exact_plans = []
                break
            temp_line = TextLine(
                text=line_text,
                bbox=(float(boxes[0][0]), 0.0, float(boxes[-1][1]), 1.0),
                font_size=size,
                font_name=cell.font_name or fallback_font,
                runs=[replace(run) for run in line_runs],
                word_boxes=list(boxes),
            )
            plan = _exact_line_plan(
                temp_line,
                dummy,
                fallback_font,
                size,
                fallback_font=cell.font_name or fallback_font,
                fallback_size=size,
            )
            if plan is None:
                exact_plans = []
                break
            exact_plans.append(plan)
            first_xs.append(float(boxes[0][0]))
        if exact_plans and max(first_xs) - min(first_xs) > 1.0:
            exact_plans = []
    if rotated:
        if pitch is None:
            pitch = round(size * 1.15, 2)
        paragraph.paragraph_format.line_spacing = Pt(round(pitch, 2))
        paragraph.paragraph_format.left_indent = Pt(_clamp(cell.pad_bottom or 0.0, 0.0, 20.0))
    elif font_scale < 1.0:
        # OCR tables have grid-derived cell heights, not typographic line
        # pitch; keep a compact fixed leading and let atLeast rows expand.
        paragraph.paragraph_format.line_spacing = Pt(round(size * 1.16, 1))
    elif pitch is not None:
        paragraph.paragraph_format.line_spacing = Pt(round(pitch, 2))
    else:
        paragraph.paragraph_format.line_spacing = 1.0
    if exact_plans:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        left_delta = max(0.0, min(first_xs) - content_left)
        if left_delta > 0.01:
            paragraph.paragraph_format.left_indent = Pt(left_delta)
        # Exact token/gap widths fill the source cell line fully; allow a tiny
        # overflow into the cell's right padding so Word's rounding cannot wrap
        # the final word.
        paragraph.paragraph_format.right_indent = Pt(-2.5)
        for index, plan in enumerate(exact_plans):
            if index:
                _add_break(paragraph)
            _append_exact_plan(
                paragraph,
                plan,
                fallback_font=cell.font_name or fallback_font,
                fallback_size=size,
                fallback_color=cell.color or "#000000",
            )
    else:
        for index, line_runs in enumerate(lines):
            if index:
                _add_break(paragraph)
            for spec in line_runs:
                text = sanitize_text(spec.text or "")
                if not text:
                    continue
                # Native cell runs carry their own bold/italic; synthesized runs
                # inherit the cell metadata (and header fallback for plain tables).
                # OCR cells use a slightly reduced global font scale.
                has_native_runs = bool(cell.runs)
                bold = spec.bold if has_native_runs else bool(spec.bold or cell.bold or header_bold)
                italic = spec.italic if has_native_runs else bool(spec.italic or cell.italic)
                run_size = _safe_size(spec.font_size, size) if has_native_runs else size
                if fit_limit is not None and has_native_runs and run_size > fit_limit:
                    run_size = fit_limit
                _add_text_run(
                    paragraph,
                    text,
                    font_name=spec.font_name or cell.font_name or fallback_font,
                    font_size=run_size,
                    bold=bold,
                    italic=italic,
                    underline=spec.underline,
                    color=spec.color or cell.color or "#000000",
                    rise=spec.rise,
                )
    cell_obj.vertical_alignment = WD_ALIGN_VERTICAL.TOP


def _render_flow_table(
    d,
    block: Block,
    page_pw: float,
    left: float,
    right: float,
    page_content_w: float,
    body_size: float,
    default_font: str,
) -> None:
    table_data = block.table
    if table_data is None or not table_data.rows:
        return
    rows = table_data.normalized()
    n_rows = len(rows)
    n_cols = max(1, max(len(row) for row in rows))
    meta = table_data.cell_grid()
    native_meta = bool(meta)
    if meta:
        meta = [
            (list(row[:n_cols]) + [None] * max(0, n_cols - len(row)))
            for row in meta
        ]
    else:
        meta = [[_cell_from_plain(rows[r][c] if c < len(rows[r]) else "") for c in range(n_cols)] for r in range(n_rows)]

    # Column widths from layout metadata; fall back to equal widths.
    table_w = float(block.bbox[2] - block.bbox[0]) if block.bbox[2] > block.bbox[0] else page_content_w
    table_w = _clamp(table_w, 36.0, page_content_w)
    col_ws: list[float] = []
    edges = [float(v) for v in table_data.col_edges] if len(table_data.col_edges) == n_cols + 1 else []
    if edges and all(edges[i + 1] > edges[i] for i in range(n_cols)):
        col_ws = [edges[i + 1] - edges[i] for i in range(n_cols)]
    else:
        col_ws = [table_w / n_cols] * n_cols
    total_w = sum(col_ws)
    indent_pt = max(0.0, float(block.bbox[0]) - left)
    if total_w > page_content_w and total_w > 0:
        scale = page_content_w / total_w
        col_ws = [w * scale for w in col_ws]
        total_w = page_content_w

    table = d.add_table(rows=n_rows, cols=n_cols)
    table.style = "Table Grid"
    table.autofit = False
    # Keep every flow table left-aligned with an explicit tblInd from the
    # source bbox: Word ignores tblInd for centered tables, which shifted
    # slightly off-centre tables (e.g. p51 of the arctic book) leftwards.
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    _set_flow_table_width(table, total_w)
    if native_meta and table_data.border_color:
        _set_flow_table_borders(table, table_data.border_color, table_data.border_width or 0.5)
    for column, width in zip(table.columns, col_ws, strict=True):
        column.width = Pt(width)

    # Merge spans first and remember owners.
    owner: list[list[tuple[int, int]]] = [[(r, c) for c in range(n_cols)] for r in range(n_rows)]
    for r in range(n_rows):
        for c in range(n_cols):
            cell = meta[r][c]
            if cell is None:
                continue
            rs = max(1, int(cell.rowspan or 1))
            cs = max(1, int(cell.colspan or 1))
            if rs == 1 and cs == 1:
                continue
            for rr in range(r, min(n_rows, r + rs)):
                for cc in range(c, min(n_cols, c + cs)):
                    owner[rr][cc] = (r, c)
    merged_origins: set[tuple[int, int]] = set()
    for r in range(n_rows):
        for c in range(n_cols):
            cell = meta[r][c]
            if cell is None:
                continue
            rs = max(1, int(cell.rowspan or 1))
            cs = max(1, int(cell.colspan or 1))
            if (rs > 1 or cs > 1) and (r, c) not in merged_origins:
                table.cell(r, c).merge(table.cell(min(n_rows - 1, r + rs - 1), min(n_cols - 1, c + cs - 1)))
                merged_origins.add((r, c))

    first_cell_left_pad = 0.0
    for r in range(n_rows):
        row_obj = table.rows[r]
        tr_pr = row_obj._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(OxmlElement("w:cantSplit"))
        row_edges = (
            [float(v) for v in table_data.row_edges]
            if len(table_data.row_edges) == n_rows + 1
            else []
        )
        if row_edges and all(row_edges[i + 1] > row_edges[i] for i in range(n_rows)):
            row_h = row_edges[r + 1] - row_edges[r]
            if getattr(block, "ocr_line", False):
                row_h = max(4.0, row_h - 0.8)
            if row_h > 4.0:
                tr_height = OxmlElement("w:trHeight")
                tr_height.set(qn("w:val"), str(round(row_h * 20)))
                is_ocr = bool(getattr(block, "ocr_line", False))
                tr_height.set(qn("w:hRule"), "exact" if native_meta and not is_ocr else "atLeast")
                tr_pr.append(tr_height)
        for c in range(n_cols):
            if owner[r][c] != (r, c):
                continue
            cell = meta[r][c]
            if cell is None:
                cell = _cell_from_plain(rows[r][c] if c < len(rows[r]) else "")
            if not cell.text and c < len(rows[r]):
                cell.text = rows[r][c]
            cell_obj = table.cell(r, c)
            span_cols = max(1, int(cell.colspan or 1))
            cell_width = sum(col_ws[c : c + span_cols])
            cell_obj.width = Pt(cell_width)
            fallback_size = (
                cell.font_size
                if 4.0 <= (cell.font_size or 0.0) <= 72.0
                else (block.font_size if 4.0 <= (block.font_size or 0.0) <= 72.0 else body_size)
            )
            align = cell.align if cell.align in ("left", "center", "right", "justify") else "left"
            rotated_cell = abs(float(cell.rotation or 0.0)) >= 1.0
            cell_left = (
                float(cell.bbox[0])
                if cell.bbox and len(cell.bbox) == 4
                else (edges[c] if edges and c < len(edges) else float(block.bbox[0]))
            )
            if rotated_cell:
                n_lines = len(cell_visual_lines(cell))
                if n_lines > 1:
                    pitch = _cell_line_pitch(cell, n_lines, fallback_size)
                    if pitch is None:
                        pitch = round(fallback_size * 1.15, 2)
                else:
                    pitch = round(fallback_size * 1.15, 2)
                target_x = (
                    cell_left
                    + float(cell.pad_left or 0.0)
                    + fallback_size * 1.04
                )
                b_off = 0.787 * pitch + 0.63
                left_pad = _clamp(target_x - cell_left - b_off, 0.0, cell_width)
                right_pad = 0.0
            elif native_meta:
                if align == "right":
                    left_pad = 0.0
                    right_pad = _clamp(cell.pad_right or 0.0, 0.0, 14.0)
                elif align == "center":
                    left_pad = right_pad = 0.0
                elif align == "justify":
                    left_pad = _clamp(cell.pad_left or 0.0, 0.0, 16.0)
                    right_pad = _clamp(cell.pad_right or 0.0, 0.0, 16.0)
                else:
                    left_pad = _clamp(cell.pad_left or 0.0, 0.0, 16.0)
                    right_pad = 0.0
            else:
                left_pad = right_pad = 2.0
                if align == "center":
                    left_pad = right_pad = 2.0
            if r == 0 and c == 0:
                first_cell_left_pad = left_pad
            _fill_flow_cell(
                cell_obj,
                cell,
                fallback_font=cell.font_name or block.font_name or default_font,
                fallback_size=fallback_size,
                header_bold=(r == 0 and not native_meta),
                font_scale=0.90 if getattr(block, "ocr_line", False) else 1.0,
                max_width=max(1.0, cell_width - left_pad - right_pad - 0.8),
                content_left=cell_left + left_pad,
            )
            _set_flow_cell_text_direction(cell_obj, cell.rotation)
            _set_flow_cell_margins(cell_obj, left_pad, right_pad)
            if cell.fill:
                _set_flow_cell_shading(cell_obj, cell.fill)
            elif not native_meta and r == 0:
                _set_flow_cell_shading(cell_obj, "1F2937")
    # Word places a left-aligned table's outer border at
    # margin + tblInd - first_cell_left_margin (the cell padding extends the
    # border left of the text origin). Add that first cell's left padding so
    # the border lands on the source table bbox edge.
    _set_flow_table_indent(table, indent_pt + first_cell_left_pad)
    _set_flow_table_cell_widths(table, col_ws)


def _set_flow_table_cell_widths(table, col_ws: list[float]) -> None:
    """Give every tc (including vMerge/hMerge continuation slots) its grid width.

    python-docx merge() leaves continuation cells with the default equal
    table width; Word uses tblGrid for fixed layout, but other viewers and
    copy/paste can rely on tcW and mis-place the merged header.
    """
    for tr in table._tbl.findall(qn("w:tr")):
        col = 0
        for tc in tr.findall(qn("w:tc")):
            tc_pr = tc.get_or_add_tcPr()
            span_el = tc_pr.find(qn("w:gridSpan"))
            span = max(1, int(span_el.get(qn("w:val")) or 1)) if span_el is not None else 1
            width_pt = sum(col_ws[col : col + span]) if col < len(col_ws) else 0.0
            if width_pt > 0:
                tc_w = tc_pr.find(qn("w:tcW"))
                if tc_w is None:
                    tc_w = OxmlElement("w:tcW")
                    tc_pr.insert(0, tc_w)
                tc_w.set(qn("w:w"), str(max(1, round(width_pt * 20))))
                tc_w.set(qn("w:type"), "dxa")
            col += span


def _runs_of(block: Block) -> list[TextRun]:
    if block.runs:
        return [replace(run) for run in block.runs if run.text]
    return [
        TextRun(
            text=block.text,
            font_name=block.font_name,
            font_size=block.font_size,
            bold=block.bold,
            italic=block.italic,
        )
    ]


def _concat_runs(
    first: list[TextRun], second: list[TextRun], separator: str = " "
) -> list[TextRun]:
    out = [replace(run) for run in first if run.text]
    right = [replace(run) for run in second if run.text]
    if not out:
        out = right
        return out
    if separator:
        if separator == " " and out[-1].text.endswith(" "):
            pass
        else:
            if out[-1].bold == (right[0].bold if right else False) and out[-1].italic == (
                right[0].italic if right else False
            ) and out[-1].font_name == (right[0].font_name if right else out[-1].font_name):
                out[-1].text += separator
            else:
                out.append(replace(out[-1], text=separator))
    out.extend(right)
    return out


def _group_ocr_lines(run: list[Block], content_w: float) -> list[Block]:
    """Merge reconstructed OCR line fragments into editable paragraphs/lists."""
    if not run:
        return []
    heights = [max(1.0, b.bbox[3] - b.bbox[1]) for b in run]
    med_h = statistics.median(heights)
    row_tol = max(2.0, med_h * 0.45)
    # Cluster into visual rows first so tiny baseline height differences do not
    # scramble left-to-right fragments of the same line.
    remaining = sorted(run, key=lambda b: (b.bbox[1] + b.bbox[3]) / 2.0)
    row_groups: list[list[Block]] = []
    for block in remaining:
        center = (block.bbox[1] + block.bbox[3]) / 2.0
        if row_groups:
            last = row_groups[-1]
            last_center = sum((b.bbox[1] + b.bbox[3]) / 2.0 for b in last) / len(last)
            if abs(center - last_center) <= row_tol:
                last.append(block)
                continue
        row_groups.append([block])

    merged: list[Block] = []
    for row_group in row_groups:
        row_group.sort(key=lambda b: b.bbox[0])
        fragments: list[Block] = []
        for block in row_group:
            if fragments:
                prev = fragments[-1]
                gap = block.bbox[0] - prev.bbox[2]
                if gap <= max(48.0, med_h * 5.0):
                    bbox = (
                        min(prev.bbox[0], block.bbox[0]),
                        min(prev.bbox[1], block.bbox[1]),
                        max(prev.bbox[2], block.bbox[2]),
                        max(prev.bbox[3], block.bbox[3]),
                    )
                    merged_runs = _concat_runs(_runs_of(prev), _runs_of(block), " ")
                    fragments[-1] = replace(
                        prev,
                        text=f"{prev.text.rstrip()} {block.text.lstrip()}",
                        bbox=bbox,
                        runs=merged_runs,
                        bold=all(r.bold for r in merged_runs if r.text.strip()),
                        italic=all(r.italic for r in merged_runs if r.text.strip()),
                    )
                    continue
            fragments.append(block)
        # Two distant fragments on one visual row (date / number, signature
        # columns) become one editable line with a tab stop instead of two
        # stacked lines.
        if len(fragments) == 2:
            left, right = fragments
            if (
                left.kind == right.kind == "paragraph"
                and bool(left.bold) == bool(right.bold)
                and bool(left.italic) == bool(right.italic)
                and abs((left.font_size or 0.0) - (right.font_size or 0.0)) <= 1.0
                and not _OCR_BULLET_RE.match(left.text)
                and not _OCR_BULLET_RE.match(right.text)
            ):
                bbox = (
                    min(left.bbox[0], right.bbox[0]),
                    min(left.bbox[1], right.bbox[1]),
                    max(left.bbox[2], right.bbox[2]),
                    max(left.bbox[3], right.bbox[3]),
                )
                tab_runs = _concat_runs(_runs_of(left), _runs_of(right), "\t")
                merged.append(
                    replace(
                        left,
                        text=f"{left.text.rstrip()}\t{right.text.lstrip()}",
                        bbox=bbox,
                        tab_stop=right.bbox[0],
                        runs=tab_runs,
                        bold=all(r.bold for r in tab_runs if r.text.strip()),
                        italic=all(r.italic for r in tab_runs if r.text.strip()),
                    )
                )
                continue
        merged.extend(fragments)

    if not merged:
        return []
    x_tol = max(22.0, 0.055 * content_w)
    out: list[Block] = []
    index = 0
    while index < len(merged):
        first = merged[index]
        if first.kind == "heading" or "\t" in first.text:
            out.append(first)
            index += 1
            continue
        bullet_match = _OCR_BULLET_RE.match(first.text) if first.text else None
        bullet_body = bullet_match.group(2).strip() if bullet_match else ""
        is_bullet = bool(bullet_match and bullet_body)
        group = [first]
        j = index + 1
        while j < len(merged):
            nxt = merged[j]
            prev = group[-1]
            if group[0].bbox[0] > 0.55 * content_w:
                break
            if nxt.kind == "heading" or (nxt.text and _OCR_BULLET_RE.match(nxt.text)):
                break
            if "\t" in prev.text or "\t" in nxt.text:
                break
            if bool(prev.bold) != bool(nxt.bold) or bool(prev.italic) != bool(nxt.italic):
                break
            if abs((prev.font_size or 0.0) - (nxt.font_size or 0.0)) > 1.0:
                break
            prev_cy = (prev.bbox[1] + prev.bbox[3]) / 2.0
            nxt_cy = (nxt.bbox[1] + nxt.bbox[3]) / 2.0
            pitch = nxt_cy - prev_cy
            line_h = max(prev.bbox[3] - prev.bbox[1], nxt.bbox[3] - nxt.bbox[1])
            if pitch < line_h * 0.4 or pitch > max(line_h * 2.4, 28.0):
                break
            if nxt.bbox[0] > prev.bbox[0] + x_tol:
                break
            if prev.bbox[0] - nxt.bbox[0] > max(60.0, 0.15 * content_w):
                break
            if re.search(r"[.;:!?]\s*$", prev.text.strip()):
                break
            group.append(nxt)
            j += 1

        bbox = (
            min(b.bbox[0] for b in group),
            min(b.bbox[1] for b in group),
            max(b.bbox[2] for b in group),
            max(b.bbox[3] for b in group),
        )
        if is_bullet:
            marker_raw = bullet_match.group(1) if bullet_match else "•"
            marker = "•" if not marker_raw[:1].isdigit() else marker_raw
            text = bullet_body
            if marker_raw[:1].isdigit():
                text = re.sub(r"^[-\u2013\u2014]\s*", "", text)
            for nxt in group[1:]:
                text += " " + nxt.text.strip()
            bullet_runs = [
                TextRun(
                    text=text.strip(),
                    font_name=first.font_name,
                    font_size=first.font_size,
                    bold=bool(first.bold),
                    italic=bool(first.italic),
                )
            ]
            out.append(
                replace(
                    first,
                    kind="bullet",
                    text=text.strip(),
                    bbox=bbox,
                    marker=marker,
                    runs=bullet_runs,
                )
            )
        else:
            text = first.text.strip()
            combined_runs = _runs_of(first)
            for nxt in group[1:]:
                part = nxt.text.strip()
                if text.endswith("-") and part[:1].islower():
                    text = text[:-1] + part
                    if combined_runs and combined_runs[-1].text.rstrip().endswith("-"):
                        combined_runs[-1].text = combined_runs[-1].text.rstrip()[:-1]
                        combined_runs = _concat_runs(combined_runs, _runs_of(nxt), "")
                    else:
                        combined_runs = _concat_runs(combined_runs, _runs_of(nxt), "")
                else:
                    text += "\n" + part
                    combined_runs = _concat_runs(combined_runs, _runs_of(nxt), "\n")
            first_line_indent = 0.0
            if len(group) > 1:
                first_x = group[0].bbox[0]
                continuation_x = min(b.bbox[0] for b in group[1:])
                indent = first_x - continuation_x
                if 4.0 <= indent <= 72.0:
                    first_line_indent = indent
            align = ""
            if (
                len(group) > 1
                and (group[0].bbox[2] - group[0].bbox[0]) >= 0.70 * content_w
                and not is_bullet
            ):
                align = "justify"
            out.append(
                replace(
                    first,
                    text=text,
                    bbox=bbox,
                    runs=combined_runs,
                    bold=all(r.bold for r in combined_runs if r.text.strip()),
                    italic=all(r.italic for r in combined_runs if r.text.strip()),
                    align=align,
                    first_line_indent=first_line_indent,
                    space_before=0.0,
                    space_after=0.0,
                )
            )
        index = j
    return out


def _bbox_valid(block: Block) -> bool:
    return (
        len(block.bbox) == 4
        and block.bbox[2] > block.bbox[0]
        and block.bbox[3] > block.bbox[1]
    )


def _prepare_flow_blocks(page, content_w: float) -> list[Block]:
    result: list[Block] = []
    ocr_run: list[Block] = []

    def flush() -> None:
        nonlocal ocr_run
        if ocr_run:
            result.extend(_group_ocr_lines(ocr_run, content_w))
            ocr_run = []

    for block in page.blocks:
        if getattr(block, "ocr_line", False) and block.kind == "paragraph":
            ocr_run.append(block)
        else:
            flush()
            if (
                getattr(block, "ocr_line", False)
                and block.kind == "heading"
                and result
                and getattr(result[-1], "ocr_line", False)
                and result[-1].kind in ("paragraph", "bullet")
                and _bbox_valid(block)
                and _bbox_valid(result[-1])
            ):
                prev = result[-1]
                prev_cy = (prev.bbox[1] + prev.bbox[3]) / 2.0
                nxt_cy = (block.bbox[1] + block.bbox[3]) / 2.0
                pitch = nxt_cy - prev_cy
                line_h = max(prev.bbox[3] - prev.bbox[1], block.bbox[3] - block.bbox[1])
                if (
                    0.4 * line_h <= pitch <= max(2.4 * line_h, 28.0)
                    and block.bbox[0] <= prev.bbox[0] + max(22.0, 0.055 * content_w)
                    and prev.bbox[0] - block.bbox[0] <= max(60.0, 0.15 * content_w)
                    and not re.search(r"[.;:!?]\s*$", prev.text.strip())
                ):
                    bbox = (
                        min(prev.bbox[0], block.bbox[0]),
                        min(prev.bbox[1], block.bbox[1]),
                        max(prev.bbox[2], block.bbox[2]),
                        max(prev.bbox[3], block.bbox[3]),
                    )
                    result[-1] = replace(
                        prev,
                        text=f"{prev.text.rstrip()} {block.text.strip()}",
                        bbox=bbox,
                        bold=bool(prev.bold or block.bold),
                        italic=bool(prev.italic or block.italic),
                        runs=_concat_runs(_runs_of(prev), _runs_of(block), " "),
                    )
                    continue
            result.append(block)
    flush()

    # Preserve source vertical rhythm and paragraph indents for editable OCR
    # blocks while still letting Word reflow the text normally.
    annotated: list[Block] = []
    for index, block in enumerate(result):
        if getattr(block, "ocr_line", False) and block.kind in (
            "paragraph",
            "heading",
            "bullet",
            "caption",
        ):
            before = 0.0
            after = 0.0
            if index > 0 and _bbox_valid(block) and _bbox_valid(result[index - 1]):
                gap = block.bbox[1] - result[index - 1].bbox[3]
                if 0.0 < gap < 120.0:
                    before = max(0.0, min(48.0, gap - 2.2))
            if (
                index + 1 < len(result)
                and result[index + 1].kind in ("table", "image")
                and _bbox_valid(block)
                and _bbox_valid(result[index + 1])
            ):
                gap = result[index + 1].bbox[1] - block.bbox[3]
                if 0.0 < gap < 120.0:
                    after = max(0.0, min(36.0, gap - 2.2))
            if before or after or getattr(block, "first_line_indent", 0.0):
                block = replace(block, space_before=before, space_after=after)
        annotated.append(block)
    return annotated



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


def _add_styled_text(
    paragraph,
    text: str,
    block: Block,
    body_size: float,
    default_font: str,
    *,
    use_block_size: bool = True,
    italic: bool | None = None,
):
    if block.runs:
        run_specs = block.runs
    else:
        run_specs = [
            TextRun(
                text=text,
                font_name=block.font_name,
                font_size=block.font_size,
                bold=block.bold,
                italic=block.italic,
                color=block.color,
            )
        ]
    first_run = None
    for spec in run_specs:
        for piece in re.split(r"([\t\n])", sanitize_text(spec.text or "")):
            if not piece:
                continue
            if piece == "\t":
                _add_tab(paragraph)
                continue
            if piece == "\n":
                _add_break(paragraph)
                continue
            font_name = spec.font_name or block.font_name or default_font
            if use_block_size and 5.0 <= (spec.font_size or block.font_size) <= 72.0:
                font_size = spec.font_size or block.font_size
            else:
                font_size = spec.font_size or body_size
            run = _add_text_run(
                paragraph,
                piece,
                font_name=font_name,
                font_size=font_size,
                bold=bool(spec.bold),
                italic=bool(italic) if italic is not None else bool(spec.italic),
                underline=spec.underline,
                color=spec.color or block.color,
                rise=spec.rise,
            )
            if first_run is None:
                first_run = run
    return first_run


def _apply_ocr_flow_format(block: Block, paragraph, left: float, alignment) -> bool:
    if not getattr(block, "ocr_line", False):
        return False
    paragraph.paragraph_format.space_before = Pt(max(0.0, block.space_before))
    paragraph.paragraph_format.space_after = Pt(max(0.0, block.space_after))
    if block.first_line_indent > 0.5:
        paragraph.paragraph_format.first_line_indent = Pt(block.first_line_indent)
    elif (
        alignment == WD_ALIGN_PARAGRAPH.LEFT
        and block.kind != "bullet"
        and block.align != "justify"
    ):
        shift = float(block.bbox[0]) - left
        if shift >= 8.0:
            paragraph.paragraph_format.left_indent = Pt(shift)
    if block.tab_stop > 0.0:
        stop = max(10.0, block.tab_stop - left)
        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(stop))
    return True


def _render_flow_docx_ocr(doc: Document, out_path: str) -> str:
    d = DocxDocument()
    body_size, default_font = _body_style(doc)
    page_w, page_h, left, right, top, bottom = _page_layout(doc)
    flow_bottom = max(18.0, min(bottom, 36.0))
    content_w = max(72.0, page_w - left - right)
    content_h = max(72.0, page_h - top - flow_bottom)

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
        # docx-preview merges the linked character style into heading runs;
        # keep it in sync so previews do not turn headings blue/Calibri.
        try:
            char_style = d.styles[f"Heading {level} Char"]
        except KeyError:
            continue
        char_style.font.name = default_font
        char_style.font.color.rgb = RGBColor(0, 0, 0)
        char_style.font.bold = True

    first_section = d.sections[0]
    _configure_page(first_section, page_w, page_h, (left, right, top, flow_bottom))
    current_size = (page_w, page_h)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"
    d.core_properties.category = "PdfToAll DOCX flow"

    for page_index, page in enumerate(doc.pages):
        page_pw = float(page.width) if page.width > 0 else page_w
        page_ph = float(page.height) if page.height > 0 else page_h
        page_content_w = max(72.0, page_pw - left - right)
        page_content_h = max(72.0, page_ph - top - flow_bottom)
        page_content_w = min(content_w, page_content_w)
        page_content_h = min(content_h, page_content_h)
        prepared_blocks = _prepare_flow_blocks(page, page_content_w)
        if page_index > 0 and (
            abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0
        ):
            section = d.add_section(WD_SECTION.NEW_PAGE)
            _configure_page(section, page_pw, page_ph, (left, right, top, flow_bottom))
            current_size = (page_pw, page_ph)
        elif page_index > 0 and prepared_blocks:
            # Break before the page's first block without a full-height empty
            # paragraph (which can create an extra blank page after a table).
            break_paragraph = d.add_paragraph()
            break_paragraph.paragraph_format.page_break_before = True
            break_paragraph.paragraph_format.space_before = Pt(0)
            break_paragraph.paragraph_format.space_after = Pt(0)
            break_paragraph.paragraph_format.line_spacing = Pt(1)
        for block in prepared_blocks:
            text = sanitize_text(block.text)
            alignment = _alignment(block, page_pw, left, right)
            if block.align == "justify" and block.kind == "paragraph":
                alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            if block.kind == "heading":
                level = min(max(block.level or 1, 1), 4)
                p = d.add_paragraph(style=f"Heading {level}")
                p.alignment = alignment
                p.paragraph_format.keep_with_next = True
                if not _apply_ocr_flow_format(block, p, left, alignment):
                    p.paragraph_format.space_before = Pt(6)
                    p.paragraph_format.space_after = Pt(3)
                _add_styled_text(
                    p,
                    text,
                    block,
                    body_size,
                    default_font,
                    use_block_size=5.0 <= block.font_size <= 72.0,
                )
            elif block.kind == "bullet":
                style = "List Number" if block.marker[:1].isdigit() else "List Bullet"
                p = d.add_paragraph(style=style)
                p.alignment = alignment
                if not _apply_ocr_flow_format(block, p, left, alignment):
                    p.paragraph_format.space_after = Pt(2)
                elif getattr(block, "ocr_line", False) and style == "List Bullet":
                    shift = max(0.0, float(block.bbox[0]) - left)
                    p.paragraph_format.left_indent = Pt(shift + 11.5)
                    p.paragraph_format.first_line_indent = Pt(-12.0)
                _add_styled_text(p, text, block, body_size, default_font)
            elif block.kind == "caption":
                p = d.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if not _apply_ocr_flow_format(block, p, left, WD_ALIGN_PARAGRAPH.CENTER):
                    p.paragraph_format.space_after = Pt(4)
                _add_styled_text(
                    p,
                    text,
                    block,
                    max(8.0, body_size - 1.0),
                    default_font,
                    italic=True,
                )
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
                _render_flow_table(
                    d, block, page_pw, left, right, page_content_w, body_size, default_font
                )
            elif text:
                p = d.add_paragraph()
                p.alignment = alignment
                if not _apply_ocr_flow_format(block, p, left, alignment):
                    p.paragraph_format.space_after = Pt(3)
                _add_styled_text(p, text, block, body_size, default_font)

    d.save(out_path)
    return out_path


# --------------------------------------------------------------------------- native flow DOCX
TOC_LEADER_RE = re.compile(r"(?:…{2,}|\.{4,}|(?:\.\s*){4,})")


def _is_prose_block(block: Block) -> bool:
    lines = [line for line in (block.lines or []) if line.text.strip()]
    if block.kind != "paragraph" or not lines:
        return False
    if TOC_LEADER_RE.search(block.text or ""):
        return True
    if len(lines) < 2:
        return False
    # Two-line justified paragraphs are usually signature labels / form lines
    # whose explicit line breaks must be kept; reflowing can wrap them into a
    # third stretched line. Our geometry-aware prose renderer keeps explicit
    # PDF soft breaks itself, so two-line justified paragraphs are safe.
    if block.align == "justify":
        return len(lines) >= 2
    xs = [float(line.bbox[0]) for line in lines]
    # Allow a paragraph's first-line indent when continuation lines align.
    if len(xs) > 2 and block.first_line_indent > 0.5:
        xs = xs[1:]
    if max(xs) - min(xs) > 6.0:
        return False
    if not re.search(r'[.!?…»"]\s*$', lines[-1].text.strip()):
        return False
    average_words = sum(len(line.text.split()) for line in lines) / len(lines)
    total_chars = sum(len(line.text) for line in lines)
    return average_words >= 4.0 and total_chars >= 80


def _is_visual_heading_block(block: Block, body_size: float) -> bool:
    """Headings classified by ingest must keep semantic Word heading styles.

    This includes bold body-sized chapter/section headings (12pt bold), not
    only display titles larger than the body font.
    """
    return block.kind == "heading"


def _is_lettered_marker(marker: str) -> bool:
    marker = (marker or "").strip()
    return len(marker) >= 2 and marker[0].isalpha() and marker[1] in ".)"


def _new_numbered_list(d, start: int = 1) -> int:
    """Create a new w:num cloning List Number's abstractNum with startOverride."""
    numbering = d.part.numbering_part.element
    style_el = d.styles["List Number"].element
    num_id_el = style_el.find(qn("w:pPr")).find(qn("w:numPr")).find(qn("w:numId"))
    base_id = num_id_el.get(qn("w:val"))
    nums = numbering.findall(qn("w:num"))
    base_num = next((n for n in nums if n.get(qn("w:numId")) == base_id), None)
    if base_num is None:
        return 0
    next_id = max((int(n.get(qn("w:numId"))) for n in nums), default=0) + 1
    num = copy.deepcopy(base_num)
    num.set(qn("w:numId"), str(next_id))
    for override in num.findall(qn("w:lvlOverride")):
        num.remove(override)
    lvl_override = OxmlElement("w:lvlOverride")
    lvl_override.set(qn("w:ilvl"), "0")
    start_override = OxmlElement("w:startOverride")
    start_override.set(qn("w:val"), str(max(1, start)))
    lvl_override.append(start_override)
    num.append(lvl_override)
    numbering.append(num)
    return next_id


def _set_paragraph_numbering(paragraph, num_id: int) -> None:
    if not num_id:
        return
    num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val = 0
    num_pr.get_or_add_numId().val = num_id


def _background_horizontal_rules(page) -> list[dict] | None:
    """Return simple horizontal rules from a vector background layer.

    Pages like imprints have a decoration layer made only of a few straight
    horizontal lines. Keeping that layer as a picture looks wrong in Word and
    preview; these rules can be native paragraph borders instead. Returns
    None when the background contains any other shape (keep the image layer).
    """
    background = getattr(page, "background", None)
    if background is None or not background.data:
        return []
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        image = Image.open(BytesIO(background.data)).convert("RGBA")
    except Exception:
        return None
    width, height = image.size
    if width <= 0 or height <= 0:
        return []
    alpha = image.getchannel("A")
    histogram = alpha.histogram()
    strong = sum(histogram[33:])
    if strong <= 0:
        return []
    if strong > 40000:
        return None
    bbox = alpha.point(lambda value: 255 if value > 32 else 0).getbbox()
    if bbox is None:
        return []
    left, top, right, bottom = bbox
    px = alpha.load()
    rgb = image.load()
    components: list[dict] = []
    active: list[dict] = []
    covered = 0
    for y in range(top, bottom):
        runs: list[tuple[int, int]] = []
        x = left
        while x < right:
            if px[x, y] > 32:
                x0 = x
                while x + 1 < right and px[x + 1, y] > 32:
                    x += 1
                runs.append((x0, x))
                covered += x - x0 + 1
            x += 1
        next_active: list[dict] = []
        for x0, x1 in runs:
            match = None
            for comp in active:
                if comp["y1"] == y - 1 and comp["x0"] <= x1 + 1 and x0 <= comp["x1"] + 1:
                    match = comp
                    break
            if match is not None:
                match["x0"] = min(match["x0"], x0)
                match["x1"] = max(match["x1"], x1)
                match["y1"] = y
                match["count"] += x1 - x0 + 1
            else:
                match = {
                    "x0": x0,
                    "x1": x1,
                    "y0": y,
                    "y1": y,
                    "count": x1 - x0 + 1,
                }
                components.append(match)
            next_active.append(match)
        active = next_active
    if covered != strong:
        return None
    rules: list[dict] = []
    for comp in components:
        x0, x1 = comp["x0"], comp["x1"]
        y0, y1 = comp["y0"], comp["y1"]
        line_height = y1 - y0 + 1
        line_width = x1 - x0 + 1
        if line_height > 4:
            return None
        if line_width < max(20, line_height * 5):
            return None
        if comp["count"] < 0.85 * line_width * line_height:
            return None
        red = green = blue = total = 0
        for yy in range(y0, y1 + 1):
            for xx in range(x0, x1 + 1):
                if px[xx, yy] > 32:
                    r, g, b, _a = rgb[xx, yy]
                    red += r
                    green += g
                    blue += b
                    total += 1
        if not total:
            return None
        page_w = float(page.width or width)
        page_h = float(page.height or height)
        rules.append(
            {
                "x0": x0 * page_w / width,
                "x1": (x1 + 1) * page_w / width,
                "y": ((y0 + y1 + 1) / 2.0) * page_h / height,
                "thickness": max(0.25, line_height * page_h / height),
                "color": f"{red // total:02X}{green // total:02X}{blue // total:02X}",
            }
        )
    rules.sort(key=lambda rule: rule["y"])
    return rules


def _flow_background_png(page) -> bytes | None:
    """Erase table regions from the vector layer used behind flow content.

    Flow tables are laid out in the text stream, not at their PDF coordinates;
    table fills/grids baked into the page background would ghost behind the
    editable table. Decorations outside table boxes stay untouched.
    """
    background = getattr(page, "background", None)
    if background is None or not getattr(background, "data", b""):
        return None
    page_w = float(getattr(page, "width", 0.0) or 0.0)
    page_h = float(getattr(page, "height", 0.0) or 0.0)
    tables: list[tuple[float, float, float, float]] = []
    for block in getattr(page, "blocks", None) or []:
        if getattr(block, "kind", "") != "table":
            continue
        bbox = getattr(block, "bbox", None) or ()
        if len(bbox) != 4:
            continue
        x0, top, x1, bottom = (float(v) for v in bbox)
        if x1 > x0 and bottom > top:
            tables.append((x0, top, x1, bottom))
    if not tables or page_w <= 0.0 or page_h <= 0.0:
        return background.data
    try:
        from PIL import Image, ImageDraw

        with Image.open(BytesIO(background.data)) as source:
            img = source.convert("RGBA")
    except Exception:
        return background.data
    sx = img.width / page_w
    sy = img.height / page_h
    draw = ImageDraw.Draw(img)
    for x0, top, x1, bottom in tables:
        left = max(0, math.floor((x0 - 1.0) * sx))
        upper = max(0, math.floor((top - 1.0) * sy))
        right = min(img.width, math.ceil((x1 + 1.0) * sx))
        lower = min(img.height, math.ceil((bottom + 1.0) * sy))
        if right > left and lower > upper:
            draw.rectangle((left, upper, right - 1, lower - 1), fill=(0, 0, 0, 0))
    if img.getchannel("A").getbbox() is None:
        return None
    out = BytesIO()
    try:
        img.save(out, format="PNG", optimize=True)
    except Exception:
        return background.data
    return out.getvalue() or background.data


def _add_page_background_anchor(paragraph, page, page_w: float, page_h: float, rel_height: int) -> bool:
    """Anchor the transparent vector decoration layer behind flow text."""
    data = _flow_background_png(page)
    if not data:
        return False
    try:
        run = paragraph.add_run()
        run.add_picture(BytesIO(data), width=Pt(page_w), height=Pt(page_h))
        from .docx_layout import _anchor_picture

        _anchor_picture(run, 0.0, 0.0, page_w, page_h, rel_height=rel_height)
        return True
    except Exception:
        return False


def _group_flow_rows(items: list[tuple[Block, object]]) -> list[dict]:
    rows: list[dict] = []
    ordered = sorted(items, key=lambda item: (float(item[1].bbox[1]), float(item[1].bbox[0])))
    for block, line in ordered:
        top = float(line.bbox[1])
        bottom = float(line.bbox[3])
        height = max(1.0, bottom - top)
        center = (top + bottom) / 2.0
        placed = False
        for row in rows:
            tolerance = max(2.5, 0.35 * min(height, row["height"]))
            if abs(center - row["center"]) <= tolerance:
                row["items"].append((block, line))
                row["top"] = min(row["top"], top)
                row["bottom"] = max(row["bottom"], bottom)
                row["height"] = max(1.0, row["bottom"] - row["top"])
                row["center"] = (row["top"] + row["bottom"]) / 2.0
                placed = True
                break
        if not placed:
            rows.append(
                {
                    "items": [(block, line)],
                    "top": top,
                    "bottom": bottom,
                    "height": height,
                    "center": center,
                }
            )
    for row in rows:
        row["items"].sort(key=lambda item: float(item[1].bbox[0]))
    rows.sort(key=lambda row: (row["top"], float(row["items"][0][1].bbox[0])))
    return rows


def _render_flow_docx(doc: Document, out_path: str) -> str:
    """Geometry-faithful linear flow DOCX.

    Text remains ordinary editable Word paragraphs/tables (no positioned text
    boxes for body content), but line breaks, baselines, indents, bullets, TOC
    leaders/page numbers and tables follow the PDF geometry. Page furniture
    (headers/footers/page numbers) is kept as page-anchored shapes so the
    rendered pages match the source.
    """
    if any(getattr(block, "ocr_line", False) for page in doc.pages for block in page.blocks):
        return _render_flow_docx_ocr(doc, out_path)
    if doc.engine != "native" and doc.source:
        try:
            from pathlib import Path

            if Path(doc.source).is_file() and any(
                not line.word_boxes
                for page in doc.pages
                for block in page.blocks
                for line in (block.lines or [])
                if line.text and line.text.strip()
            ):
                from ..ingest import attach_word_positions

                attach_word_positions(doc, doc.source)
        except Exception:
            pass

    from .docx_layout import (
        TOC_LEADER_RE,
        _block_textbox_xml,
        _line_stretch_amount,
        _measure_word_width,
        _split_trailing_number_runs,
        _word_baseline_offset,
    )

    d = DocxDocument()
    body_size, default_font = _body_style(doc)
    page_w, page_h, left, right, _layout_top, _layout_bottom = _page_layout(doc)
    # Word's real font rasterization/kerning can be a fraction of a point wider
    # than our Pillow measurements. Manual-layout paragraphs use a small
    # negative right indent as wrap slack while section margins stay exact.
    top_margin = 18.0
    bottom_margin = 18.0

    normal = d.styles["Normal"]
    normal.font.name = default_font
    normal.font.size = Pt(body_size)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    for level in range(1, 5):
        style = d.styles[f"Heading {level}"]
        style.font.name = default_font
        style.font.color.rgb = RGBColor(0, 0, 0)
        try:
            char_style = d.styles[f"Heading {level} Char"]
        except KeyError:
            continue
        char_style.font.name = default_font
        char_style.font.color.rgb = RGBColor(0, 0, 0)
        char_style.font.bold = True

    first_section = d.sections[0]
    _configure_page(
        first_section,
        page_w,
        page_h,
        (left, right, top_margin, bottom_margin),
    )
    current_size = (page_w, page_h)
    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"
    d.core_properties.category = "PdfToAll DOCX flow"

    shape_id = 0
    shapetype_done = False

    for page_index, page in enumerate(doc.pages):
        page_pw = float(page.width) if page.width > 0 else page_w
        page_ph = float(page.height) if page.height > 0 else page_h
        page_right = page_pw - right
        if page_index > 0 and (
            abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0
        ):
            section = d.add_section(WD_SECTION.NEW_PAGE)
            _configure_page(section, page_pw, page_ph, (left, right, top_margin, bottom_margin))
            current_size = (page_pw, page_ph)

        anchor_par = d.add_paragraph()
        anchor_par.paragraph_format.space_before = Pt(0)
        anchor_par.paragraph_format.space_after = Pt(0)
        anchor_par.paragraph_format.line_spacing = Pt(1)
        anchor_par.paragraph_format.left_indent = Pt(0)
        anchor_par.paragraph_format.right_indent = Pt(0)
        if page_index > 0 and not (
            abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0
        ):
            anchor_par.paragraph_format.page_break_before = True
        elif page_index > 0:
            # New section already breaks the page; no page break needed.
            anchor_par.paragraph_format.page_break_before = False
        cursor = top_margin + 1.0
        prev_paragraph = None
        active_number_num_id = 0
        last_numbered_item = 0
        last_was_numbered = False

        raw_background = getattr(page, "background", None)
        background_rules = (
            _background_horizontal_rules(page)
            if raw_background is not None and raw_background.data
            else None
        )
        pending_rules = list(background_rules or [])
        if (
            raw_background is not None
            and raw_background.data
            and background_rules is None
        ):
            _add_page_background_anchor(
                anchor_par, page, page_pw, page_ph, 1 + page_index * 1000
            )

        def add_rule_paragraph(rule: dict, *, _page_right: float = page_right):
            nonlocal cursor
            paragraph = d.add_paragraph()
            ppr = paragraph._p.get_or_add_pPr()
            borders = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), str(max(2, min(48, round(rule["thickness"] * 8)))))
            bottom.set(qn("w:space"), "0")
            bottom.set(qn("w:color"), _hex6(rule["color"], "000000"))
            borders.append(bottom)
            ppr.append(borders)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            left_indent = max(0.0, float(rule["x0"]) - left)
            right_indent = max(0.0, _page_right - float(rule["x1"]))
            if left_indent > 0.01:
                paragraph.paragraph_format.left_indent = Pt(left_indent)
            if right_indent > 0.01:
                paragraph.paragraph_format.right_indent = Pt(right_indent)
            paragraph.paragraph_format.first_line_indent = Pt(0)
            target_top = float(rule["y"]) - 0.5
            gap = target_top - cursor
            if gap > 0.01:
                paragraph.paragraph_format.space_before = Pt(round(gap, 2))
                actual_top = target_top
            else:
                paragraph.paragraph_format.space_before = Pt(0)
                actual_top = cursor
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = Pt(1.0)
            cursor = actual_top + 1.0
            return paragraph

        # Headers, footers and page numbers: positioned page-anchored text
        # boxes inside the page anchor paragraph.
        for furniture in getattr(page, "furniture", None) or []:
            if not (furniture.text or furniture.lines):
                continue
            shape_id += 1
            result = _block_textbox_xml(
                furniture,
                page_pw,
                body_size,
                default_font,
                shape_id,
                include_shapetype=not shapetype_done,
            )
            if result is None:
                continue
            xml = result[0]
            try:
                anchor_par._p.append(parse_xml(xml))
                shapetype_done = True
            except Exception:
                continue

        positional: list[tuple[Block, object]] = []

        def place_paragraph(
            paragraph,
            desired_top: float,
            line_h: float,
            nlines: int = 1,
            *,
            set_line_spacing: bool = True,
            _pending_rules: list = pending_rules,
        ) -> float:
            nonlocal cursor
            while _pending_rules and _pending_rules[0]["y"] < desired_top:
                rule_par = add_rule_paragraph(_pending_rules.pop(0))
                paragraph._p.addprevious(rule_par._p)
            gap = desired_top - cursor
            if gap > 0.01:
                paragraph.paragraph_format.space_before = Pt(round(gap, 2))
                actual_top = desired_top
            else:
                paragraph.paragraph_format.space_before = Pt(0)
                actual_top = cursor
            paragraph.paragraph_format.space_after = Pt(0)
            ppr = paragraph._p.get_or_add_pPr()
            if ppr.find(qn("w:contextualSpacing")) is None:
                contextual = OxmlElement("w:contextualSpacing")
                contextual.set(qn("w:val"), "0")
                jc_el = ppr.find(qn("w:jc"))
                if jc_el is not None:
                    jc_el.addprevious(contextual)
                else:
                    ppr.append(contextual)
            if set_line_spacing:
                paragraph.paragraph_format.line_spacing = Pt(round(max(line_h, 0.5), 2))
            cursor = actual_top + nlines * line_h
            return actual_top

        def render_split_block_lines(block: Block, lines: list) -> bool:
            """Render a block as one paragraph per line with exact baselines.

            Used for blocks whose PDF baseline pitch varies (Word only has one
            exact line height per paragraph, which would accumulate drift).
            """
            nonlocal prev_paragraph
            if not lines:
                return False
            if block.kind == "bullet" and (block.marker or "").strip():
                first_text = "".join(spec.text or "" for spec in _line_specs(lines[0], block))
                if not _block_line_has_marker(first_text.lstrip(), block.marker):
                    return False
            plans = []
            for line in lines:
                fallback_size = line.font_size or block.font_size or body_size
                fallback_font = line.font_name or block.font_name or default_font
                plan = _exact_line_plan(
                    line,
                    block,
                    default_font,
                    body_size,
                    fallback_font=fallback_font,
                    fallback_size=fallback_size,
                )
                if plan is None:
                    return False
                plans.append((line, plan, fallback_font, fallback_size))
            baselines = [float(getattr(line, "baseline", 0.0) or 0.0) for line in lines]
            sizes = [line.font_size or block.font_size or body_size for line in lines]
            pitches = [
                baselines[index] - baselines[index - 1]
                for index in range(1, len(baselines))
                if baselines[index] > baselines[index - 1]
            ]
            if pitches:
                line_h = max(4.0, min(max(sizes) * 1.15, min(pitches)))
            else:
                line_h = max(4.0, round(max(sizes) * 1.15, 2))
            for line, plan, fallback_font, fallback_size in plans:
                baseline = float(getattr(line, "baseline", 0.0) or 0.0)
                desired_top = (
                    baseline - _word_baseline_offset(line_h)
                    if baseline > 0.0
                    else float(line.bbox[1])
                )
                if block.kind == "heading":
                    level = min(max(block.level or 1, 1), 4)
                    paragraph = d.add_paragraph(style=f"Heading {level}")
                elif block.kind == "bullet":
                    marker = (block.marker or "").strip()
                    style_name = (
                        "List Number" if marker[:1].isdigit() else "List Bullet"
                    )
                    paragraph = d.add_paragraph(style=style_name)
                    num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                    num_pr.get_or_add_ilvl().val = 0
                    num_pr.get_or_add_numId().val = 0
                else:
                    paragraph = d.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                paragraph.paragraph_format.left_indent = Pt(
                    max(0.0, float(line.bbox[0]) - left)
                )
                paragraph.paragraph_format.right_indent = Pt(-2.0)
                paragraph.paragraph_format.first_line_indent = Pt(0)
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                _append_exact_plan(
                    paragraph,
                    plan,
                    fallback_font=fallback_font,
                    fallback_size=fallback_size,
                    fallback_color=line.color or block.color,
                )
                place_paragraph(paragraph, desired_top, line_h, 1)
                prev_paragraph = paragraph
            return True

        def add_toc_line(block: Block, line, *, first_baseline: float | None = None) -> None:
            nonlocal cursor, prev_paragraph
            size = line.font_size or block.font_size or body_size
            font = line.font_name or block.font_name or default_font
            line_h = round(size * 1.15, 2)
            baseline = float(getattr(line, "baseline", 0.0) or 0.0)
            desired_top = (
                baseline - _word_baseline_offset(line_h)
                if baseline > 0.0
                else float(line.bbox[1])
            )
            paragraph = d.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.left_indent = Pt(0)
            paragraph.paragraph_format.right_indent = Pt(0)
            paragraph.paragraph_format.first_line_indent = Pt(0)
            split = _split_trailing_number_runs(line, block)
            if split is not None:
                kept, number_run = split
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                left_stop = max(0.0, float(line.bbox[0]) - left)
                right_stop = max(0.0, float(line.bbox[2]) - left)
                leading_tab = left_stop > 0.25
                if leading_tab:
                    paragraph.paragraph_format.tab_stops.add_tab_stop(
                        Pt(left_stop), WD_TAB_ALIGNMENT.LEFT
                    )
                    _add_tab(paragraph)
                if leading_tab and right_stop > left_stop + 0.5:
                    paragraph.paragraph_format.tab_stops.add_tab_stop(
                        Pt(right_stop), WD_TAB_ALIGNMENT.RIGHT
                    )
                _append_styled_specs(
                    paragraph,
                    kept,
                    fallback_font=font,
                    fallback_size=size,
                    fallback_color=line.color or block.color,
                    char_spacing=0,
                )
                _add_tab(paragraph)
                _add_text_run(
                    paragraph,
                    number_run.text,
                    font_name=number_run.font_name or font,
                    font_size=number_run.font_size or size,
                    bold=bool(number_run.bold),
                    italic=bool(number_run.italic),
                    underline=number_run.underline,
                    color=number_run.color or line.color or block.color,
                    rise=number_run.rise,
                )
            else:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                stretch = _line_stretch_amount(line, block, default_font, body_size)
                left_indent = max(0.0, float(line.bbox[0]) - left)
                if left_indent > 0.25:
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                if stretch > 2.0:
                    specs = _line_specs(line, block)
                    spaces = sum((spec.text or "").count(" ") for spec in specs)
                    extra = 0
                    if spaces:
                        measured = _measure_word_width(
                            line.text,
                            font,
                            size,
                            line.bold or block.bold,
                            line.italic or block.italic,
                        )
                        if measured is not None:
                            width = float(line.bbox[2]) - float(line.bbox[0])
                            extra = round((width - measured) * 20.0 / spaces)
                    for spec in specs:
                        text = sanitize_text(spec.text or "")
                        if not text:
                            continue
                        color = spec.color or line.color or block.color
                        rfont = spec.font_name or font
                        rsize = spec.font_size or size
                        for piece in re.split(r"(\s+)", text):
                            if not piece:
                                continue
                            spacing = extra if piece.isspace() else 0
                            _add_text_run(
                                paragraph,
                                piece,
                                font_name=rfont,
                                font_size=rsize,
                                bold=bool(spec.bold),
                                italic=bool(spec.italic),
                                underline=spec.underline,
                                color=color,
                                char_spacing=spacing,
                                rise=spec.rise,
                            )
                else:
                    _append_styled_specs(
                        paragraph,
                        _line_specs(line, block),
                        fallback_font=font,
                        fallback_size=size,
                        fallback_color=line.color or block.color,
                        char_spacing=0,
                    )
            place_paragraph(paragraph, desired_top, line_h, 1)
            prev_paragraph = paragraph

        def render_toc_block(block: Block, lines: list) -> None:
            for line in lines:
                add_toc_line(block, line)

        def render_prose(
            block: Block,
            lines: list,
            *,
            page_pw: float = page_pw,
            page_right: float = page_right,
        ) -> None:
            nonlocal prev_paragraph
            alignment = (
                WD_ALIGN_PARAGRAPH.JUSTIFY
                if block.align == "justify"
                else _alignment(block, page_pw, left, right)
            )
            plans: list = [None] * len(lines)
            manual_layout = False
            if alignment in (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY):
                for index, line in enumerate(lines):
                    line_fallback_size = line.font_size or block.font_size or body_size
                    line_fallback_font = line.font_name or block.font_name or default_font
                    plan = _exact_line_plan(
                        line,
                        block,
                        default_font,
                        body_size,
                        fallback_font=line_fallback_font,
                        fallback_size=line_fallback_size,
                    )
                    plans[index] = plan
                    if plan is not None:
                        manual_layout = True
            paragraph = d.add_paragraph()
            paragraph.alignment = (
                WD_ALIGN_PARAGRAPH.LEFT if manual_layout else alignment
            )
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.left_indent = Pt(0)
            paragraph.paragraph_format.right_indent = Pt(0)
            paragraph.paragraph_format.first_line_indent = Pt(0)
            baselines = [
                float(line.baseline) if getattr(line, "baseline", 0.0) else 0.0
                for line in lines
            ]
            has_baselines = all(value > 0.0 for value in baselines)
            sizes = [
                line.font_size or block.font_size or body_size for line in lines
            ]
            if len(lines) > 1:
                if has_baselines:
                    pitches = [
                        baselines[i] - baselines[i - 1] for i in range(1, len(lines))
                    ]
                    pitches = [p for p in pitches if p > 0.5]
                else:
                    pitches = [
                        float(lines[i].bbox[1]) - float(lines[i - 1].bbox[1])
                        for i in range(1, len(lines))
                        if float(lines[i].bbox[1]) > float(lines[i - 1].bbox[1])
                    ]
                line_h = (
                    statistics.median(pitches)
                    if pitches
                    else round(max(sizes) * 1.15, 2)
                )
            else:
                line_h = round(sizes[0] * 1.15, 2)
            desired_top = (
                baselines[0] - _word_baseline_offset(line_h)
                if has_baselines
                else float(block.bbox[1])
            )
            if len(lines) > 1:
                base_left = min(float(line.bbox[0]) for line in lines[1:])
                first_indent = float(lines[0].bbox[0]) - base_left
            else:
                base_left = float(lines[0].bbox[0])
                first_indent = 0.0
            left_indent = max(0.0, base_left - left)
            right_x = max(float(line.bbox[2]) for line in lines)
            is_justified = alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
            is_right = alignment == WD_ALIGN_PARAGRAPH.RIGHT
            is_centered = alignment == WD_ALIGN_PARAGRAPH.CENTER
            right_indent = 0.0
            if manual_layout:
                left_indent = max(0.0, left_indent)
            elif is_justified:
                left_indent = max(0.0, left_indent)
                right_indent = max(0.0, page_right - right_x - 0.75)
            elif is_right:
                left_indent = 0.0
                right_indent = max(0.0, page_right - right_x - 0.75)
            elif is_centered:
                center_slack = 2.0
                left_indent = max(0.0, left_indent - center_slack)
                right_indent = max(0.0, page_right - right_x - center_slack)
            if left_indent > 0.25:
                paragraph.paragraph_format.left_indent = Pt(left_indent)
            if abs(first_indent) > 0.2:
                paragraph.paragraph_format.first_line_indent = Pt(first_indent)
            if right_indent > 0.25:
                paragraph.paragraph_format.right_indent = Pt(right_indent)
            if manual_layout:
                paragraph.paragraph_format.right_indent = Pt(-2.0)
            if manual_layout:
                stops: list[float] = []
                for line in lines:
                    for stop_abs in getattr(line, "tab_stops", None) or []:
                        stops.append(float(stop_abs) - left)
                for index, line in enumerate(lines):
                    if index > 0 and float(line.bbox[0]) > base_left + 0.3:
                        stops.append(float(line.bbox[0]) - left)
                stops = _dedupe_tab_stops(stops)
                _add_tab_stops(paragraph, stops)
                cursor_rel = max(0.0, base_left - left)
                for index, line in enumerate(lines):
                    if index:
                        _add_break(paragraph)
                    if (
                        index > 0
                        and float(line.bbox[0]) > base_left + 0.3
                    ):
                        _add_tabs_to_target(
                            paragraph,
                            float(line.bbox[0]) - left,
                            cursor_rel,
                            stops,
                        )
                    fallback_size = line.font_size or block.font_size or body_size
                    fallback_font = line.font_name or block.font_name or default_font
                    plan = plans[index]
                    if plan is not None:
                        _append_exact_plan(
                            paragraph,
                            plan,
                            fallback_font=fallback_font,
                            fallback_size=fallback_size,
                            fallback_color=line.color or block.color,
                        )
                        continue
                    specs = _line_specs(line, block)
                    char_spacing, space_spacing = _line_spacing_plan(
                        line,
                        block,
                        specs,
                        default_font,
                        body_size,
                    )
                    _append_styled_specs(
                        paragraph,
                        specs,
                        fallback_font=fallback_font,
                        fallback_size=fallback_size,
                        fallback_color=line.color or block.color,
                        char_spacing=char_spacing,
                        space_spacing=space_spacing,
                    )
                place_paragraph(paragraph, desired_top, line_h, len(lines))
                prev_paragraph = paragraph
                return
            added_tabs: set[float] = set()
            for index, line in enumerate(lines):
                if index:
                    _add_break(paragraph)
                _add_line_tab_stops(paragraph, line, left, added_tabs)
                specs = _line_specs(line, block)
                if (
                    index > 0
                    and alignment == WD_ALIGN_PARAGRAPH.LEFT
                    and float(line.bbox[0]) > base_left + 0.3
                ):
                    stop = round(float(line.bbox[0]) - left, 2)
                    if stop > 0.25:
                        if stop not in added_tabs:
                            paragraph.paragraph_format.tab_stops.add_tab_stop(
                                Pt(stop), WD_TAB_ALIGNMENT.LEFT
                            )
                            added_tabs.add(stop)
                        _add_tab(paragraph)
                fallback_size = line.font_size or block.font_size or body_size
                fallback_font = line.font_name or block.font_name or default_font
                if is_justified and index < len(lines) - 1:
                    # Word justifies every line ending in a manual line break
                    # of a JUSTIFY paragraph; only compress glyph-metric excess.
                    char_spacing = _flow_line_char_spacing(
                        line,
                        block,
                        default_font,
                        body_size,
                        allow_positive=False,
                    )
                    space_spacing = None
                else:
                    char_spacing, space_spacing = _line_spacing_plan(
                        line,
                        block,
                        specs,
                        default_font,
                        body_size,
                    )
                _append_styled_specs(
                    paragraph,
                    specs,
                    fallback_font=fallback_font,
                    fallback_size=fallback_size,
                    fallback_color=line.color or block.color,
                    char_spacing=char_spacing,
                    space_spacing=space_spacing,
                )
            place_paragraph(paragraph, desired_top, line_h, len(lines))
            prev_paragraph = paragraph

        def render_bullet(
            block: Block,
            lines: list,
            *,
            page_pw: float = page_pw,
            page_right: float = page_right,
        ) -> None:
            nonlocal prev_paragraph
            marker = (block.marker or "").strip()
            alignment = (
                WD_ALIGN_PARAGRAPH.JUSTIFY
                if block.align == "justify"
                else _alignment(block, page_pw, left, right)
            )
            first_specs = _line_specs(lines[0], block)
            first_current = "".join(spec.text or "" for spec in first_specs).lstrip()
            needs_prepend = bool(marker) and not _block_line_has_marker(
                first_current, marker
            )
            plans: list = [None] * len(lines)
            manual_layout = False
            if alignment in (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY):
                for index, line in enumerate(lines):
                    if index == 0 and needs_prepend:
                        continue
                    line_fallback_size = line.font_size or block.font_size or body_size
                    line_fallback_font = line.font_name or block.font_name or default_font
                    plan = _exact_line_plan(
                        line,
                        block,
                        default_font,
                        body_size,
                        fallback_font=line_fallback_font,
                        fallback_size=line_fallback_size,
                    )
                    plans[index] = plan
                    if plan is not None:
                        manual_layout = True
            style_name = "List Number" if marker[:1].isdigit() else "List Bullet"
            paragraph = d.add_paragraph(style=style_name)
            # Suppress the automatic list glyph: the source marker is rendered
            # explicitly so its indentation/font matches the PDF.
            num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
            num_pr.get_or_add_ilvl().val = 0
            num_pr.get_or_add_numId().val = 0
            paragraph.alignment = (
                WD_ALIGN_PARAGRAPH.LEFT if manual_layout else alignment
            )
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.left_indent = Pt(0)
            paragraph.paragraph_format.right_indent = Pt(0)
            paragraph.paragraph_format.first_line_indent = Pt(0)
            baselines = [
                float(line.baseline) if getattr(line, "baseline", 0.0) else 0.0
                for line in lines
            ]
            has_baselines = all(value > 0.0 for value in baselines)
            sizes = [line.font_size or block.font_size or body_size for line in lines]
            if len(lines) > 1:
                if has_baselines:
                    pitches = [
                        baselines[i] - baselines[i - 1] for i in range(1, len(lines))
                    ]
                    pitches = [p for p in pitches if p > 0.5]
                else:
                    pitches = [
                        float(lines[i].bbox[1]) - float(lines[i - 1].bbox[1])
                        for i in range(1, len(lines))
                        if float(lines[i].bbox[1]) > float(lines[i - 1].bbox[1])
                    ]
                line_h = (
                    statistics.median(pitches)
                    if pitches
                    else round(max(sizes) * 1.15, 2)
                )
            else:
                line_h = round(sizes[0] * 1.15, 2)
            desired_top = (
                baselines[0] - _word_baseline_offset(line_h)
                if has_baselines
                else float(block.bbox[1])
            )
            if len(lines) > 1:
                base_left = min(float(line.bbox[0]) for line in lines[1:])
                first_indent = float(lines[0].bbox[0]) - base_left
            else:
                base_left = float(lines[0].bbox[0])
                first_indent = 0.0
            left_indent = max(0.0, base_left - left)
            right_x = max(float(line.bbox[2]) for line in lines)
            is_justified = alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
            is_right = alignment == WD_ALIGN_PARAGRAPH.RIGHT
            is_centered = alignment == WD_ALIGN_PARAGRAPH.CENTER
            right_indent = 0.0
            if manual_layout:
                left_indent = max(0.0, left_indent)
            elif is_justified:
                right_indent = max(0.0, page_right - right_x - 0.75)
            elif is_right:
                left_indent = 0.0
                right_indent = max(0.0, page_right - right_x - 0.75)
            elif is_centered:
                center_slack = 2.0
                left_indent = max(0.0, left_indent - center_slack)
                right_indent = max(0.0, page_right - right_x - center_slack)
            if left_indent > 0.25:
                paragraph.paragraph_format.left_indent = Pt(left_indent)
            if abs(first_indent) > 0.2:
                paragraph.paragraph_format.first_line_indent = Pt(first_indent)
            if right_indent > 0.25:
                paragraph.paragraph_format.right_indent = Pt(right_indent)
            if manual_layout:
                paragraph.paragraph_format.right_indent = Pt(-2.0)
            manual_stops: list[float] = []

            def append_bullet_fallback(index, line, specs, added_tabs, manual):
                bullet_split = (
                    _split_bullet_runs(line, block, default_font, body_size)
                    if index == 0 and block.kind == "bullet"
                    else None
                )
                if index == 0 and marker:
                    current = "".join(spec.text or "" for spec in specs).lstrip()
                    if not _block_line_has_marker(current, marker):
                        proto = specs[0] if specs else TextRun(
                            font_name=line.font_name or block.font_name,
                            font_size=line.font_size or block.font_size,
                            bold=line.bold or block.bold,
                            italic=line.italic or block.italic,
                            color=line.color or block.color,
                        )
                        specs = [replace(proto, text=marker + " "), *specs]
                fallback_size = line.font_size or block.font_size or body_size
                fallback_font = line.font_name or block.font_name or default_font
                if bullet_split is not None:
                    marker_run, body_specs = bullet_split
                    tab_pos = max(1.0, float(line.marker_body_x) - left)
                    rounded_tab = round(tab_pos, 2)
                    if rounded_tab not in added_tabs:
                        paragraph.paragraph_format.tab_stops.add_tab_stop(
                            Pt(tab_pos), WD_TAB_ALIGNMENT.LEFT
                        )
                        added_tabs.add(rounded_tab)
                    body_text = "".join(run.text or "" for run in body_specs)
                    body_target = float(line.bbox[2]) - float(line.marker_body_x)
                    body_measured = _measure_word_width(
                        body_text,
                        fallback_font,
                        fallback_size,
                        line.bold or block.bold,
                        line.italic or block.italic,
                    )
                    body_spacing = 0
                    body_space_spacing: int | None = None
                    if body_measured is not None and body_target > 0.0 and body_text:
                        delta = body_target - body_measured
                        allow_space_plan = (not is_justified) or (
                            index == len(lines) - 1
                        ) or manual
                        if abs(delta) >= 0.25:
                            body_spaces = sum(
                                1 for ch in body_text if ch.isspace()
                            )
                            if delta < 0.0:
                                candidate = min(
                                    -1,
                                    math.floor(
                                        delta * 20.0 / max(len(body_text), 1)
                                    ),
                                )
                                body_spacing = max(-80, candidate)
                            elif allow_space_plan:
                                candidate = round(
                                    delta * 20.0 / max(len(body_text), 1)
                                )
                                if 0 < candidate <= 8:
                                    body_spacing = candidate
                                elif body_spaces > 0:
                                    candidate = round(
                                        (delta - 0.25) * 20.0 / body_spaces
                                    )
                                    if 0 < candidate <= 4000:
                                        body_space_spacing = candidate
                    _append_styled_specs(
                        paragraph,
                        [marker_run],
                        fallback_font=fallback_font,
                        fallback_size=fallback_size,
                        fallback_color=line.color or block.color,
                        char_spacing=0,
                    )
                    if manual:
                        marker_width = _measure_word_width(
                            marker_run.text or "",
                            marker_run.font_name or fallback_font,
                            marker_run.font_size or fallback_size,
                            bool(marker_run.bold),
                            bool(marker_run.italic),
                        ) or 0.0
                        _add_tabs_to_target(
                            paragraph,
                            tab_pos,
                            max(0.0, float(line.bbox[0]) - left + marker_width),
                            manual_stops,
                        )
                    else:
                        _add_tab(paragraph)
                    _append_styled_specs(
                        paragraph,
                        body_specs,
                        fallback_font=fallback_font,
                        fallback_size=fallback_size,
                        fallback_color=line.color or block.color,
                        char_spacing=body_spacing,
                        space_spacing=body_space_spacing,
                    )
                else:
                    if is_justified and index < len(lines) - 1 and not manual:
                        char_spacing = _flow_line_char_spacing(
                            line,
                            block,
                            default_font,
                            body_size,
                            allow_positive=False,
                        )
                        space_spacing = None
                    else:
                        char_spacing, space_spacing = _line_spacing_plan(
                            line,
                            block,
                            specs,
                            default_font,
                            body_size,
                        )
                    _append_styled_specs(
                        paragraph,
                        specs,
                        fallback_font=fallback_font,
                        fallback_size=fallback_size,
                        fallback_color=line.color or block.color,
                        char_spacing=char_spacing,
                        space_spacing=space_spacing,
                    )

            if manual_layout:
                stops: list[float] = []
                for line in lines:
                    for stop_abs in getattr(line, "tab_stops", None) or []:
                        stops.append(float(stop_abs) - left)
                for index, line in enumerate(lines):
                    if index > 0 and float(line.bbox[0]) > base_left + 0.3:
                        stops.append(float(line.bbox[0]) - left)
                if (
                    plans[0] is None
                    and block.kind == "bullet"
                    and float(getattr(lines[0], "marker_body_x", 0.0) or 0.0) > 0
                ):
                    stops.append(float(lines[0].marker_body_x) - left)
                manual_stops = _dedupe_tab_stops(stops)
                _add_tab_stops(paragraph, manual_stops)
                cursor_rel = max(0.0, base_left - left)
                for index, line in enumerate(lines):
                    if index:
                        _add_break(paragraph)
                    if index > 0 and float(line.bbox[0]) > base_left + 0.3:
                        _add_tabs_to_target(
                            paragraph,
                            float(line.bbox[0]) - left,
                            cursor_rel,
                            manual_stops,
                        )
                    plan = plans[index]
                    if plan is not None:
                        fallback_size = line.font_size or block.font_size or body_size
                        fallback_font = line.font_name or block.font_name or default_font
                        _append_exact_plan(
                            paragraph,
                            plan,
                            fallback_font=fallback_font,
                            fallback_size=fallback_size,
                            fallback_color=line.color or block.color,
                        )
                        continue
                    specs = _line_specs(line, block)
                    append_bullet_fallback(
                        index, line, specs, set(manual_stops), True
                    )
                place_paragraph(paragraph, desired_top, line_h, len(lines))
                prev_paragraph = paragraph
                return
            added_tabs: set[float] = set()
            for index, line in enumerate(lines):
                if index:
                    _add_break(paragraph)
                _add_line_tab_stops(paragraph, line, left, added_tabs)
                if (
                    index > 0
                    and alignment == WD_ALIGN_PARAGRAPH.LEFT
                    and float(line.bbox[0]) > base_left + 0.3
                ):
                    stop = round(float(line.bbox[0]) - left, 2)
                    if stop > 0.25:
                        if stop not in added_tabs:
                            paragraph.paragraph_format.tab_stops.add_tab_stop(
                                Pt(stop), WD_TAB_ALIGNMENT.LEFT
                            )
                            added_tabs.add(stop)
                        _add_tab(paragraph)
                specs = _line_specs(line, block)
                append_bullet_fallback(index, line, specs, added_tabs, False)
            place_paragraph(paragraph, desired_top, line_h, len(lines))
            prev_paragraph = paragraph

        def render_positional(
            *,
            positional: list[tuple[Block, object]] = positional,
            page_pw: float = page_pw,
            page_right: float = page_right,
        ) -> None:
            nonlocal prev_paragraph
            if not positional:
                return
            rows = _group_flow_rows(positional)
            positional.clear()
            row_plans: list[dict] = []
            for row in rows:
                fragments = row["items"]
                first_block, first_line = fragments[0]
                max_font = max(
                    _safe_size(line.font_size or block.font_size, body_size)
                    for block, line in fragments
                )
                baselines = [
                    float(line.baseline) if getattr(line, "baseline", 0.0) else 0.0
                    for _, line in fragments
                ]
                baseline = (
                    statistics.median(baselines)
                    if baselines and all(value > 0.0 for value in baselines)
                    else 0.0
                )
                row_plans.append(
                    {
                        "row": row,
                        "fragments": fragments,
                        "first_block": first_block,
                        "first_line": first_line,
                        "row_top": float(row["top"]),
                        "row_bottom": float(row["bottom"]),
                        "max_font": max_font,
                        "baseline": baseline,
                        "default_h": round(max_font * 1.15, 2),
                    }
                )
            # The paragraph line height is also the vertical advance Word uses
            # between consecutive paragraphs. Using 1.15*font for tightly set
            # lines (e.g. imprint 10pt on a 10pt leading) makes each following
            # row drift down. Cap it by the neighbouring baseline gaps so the
            # cursor never gets ahead of the next exact PDF baseline.
            for plan_index, plan in enumerate(row_plans):
                row = plan["row"]
                fragments = plan["fragments"]
                first_block = plan["first_block"]
                first_line = plan["first_line"]
                row_top = plan["row_top"]
                row_bottom = plan["row_bottom"]
                max_font = plan["max_font"]
                baseline = plan["baseline"]
                if baseline > 0.0:
                    line_h = plan["default_h"]
                    neighbor_gaps: list[float] = []
                    if plan_index > 0:
                        prev_base = row_plans[plan_index - 1]["baseline"]
                        if prev_base > 0.0:
                            neighbor_gaps.append(baseline - prev_base)
                    if plan_index + 1 < len(row_plans):
                        next_base = row_plans[plan_index + 1]["baseline"]
                        if next_base > 0.0:
                            neighbor_gaps.append(next_base - baseline)
                    for gap in neighbor_gaps:
                        if gap > 0.5:
                            line_h = min(line_h, gap)
                    line_h = max(4.0, round(line_h, 2))
                    desired_top = baseline - _word_baseline_offset(line_h)
                else:
                    line_h = max(row_bottom - row_top, max_font * 1.02)
                    desired_top = row_top
                leading_tab = False
                centered = False
                visual_heading = (
                    len(fragments) == 1
                    and _is_visual_heading_block(first_block, body_size)
                )
                single_plan = None
                if len(fragments) == 1:
                    fb_size = first_line.font_size or first_block.font_size or body_size
                    fb_font = (
                        first_line.font_name or first_block.font_name or default_font
                    )
                    single_plan = _exact_line_plan(
                        first_line,
                        first_block,
                        default_font,
                        body_size,
                        fallback_font=fb_font,
                        fallback_size=fb_size,
                    )
                    if single_plan is not None and not (
                        first_block.align in ("left", "justify")
                        or _line_has_uneven_gaps(first_line)
                    ):
                        # Keep Word's semantic CENTER/RIGHT alignment for
                        # uniform lines; exact spacing is only needed for
                        # explicit left text or uneven source word gaps.
                        single_plan = None
                explicit_left = first_block.align in ("left", "justify")
                if len(fragments) == 1 and not explicit_left and single_plan is None:
                    block_w = float(first_block.bbox[2]) - float(first_block.bbox[0])
                    line_w = float(first_line.bbox[2]) - float(first_line.bbox[0])
                    block_center = (
                        float(first_block.bbox[0]) + float(first_block.bbox[2])
                    ) / 2.0
                    line_center = (
                        float(first_line.bbox[0]) + float(first_line.bbox[2])
                    ) / 2.0
                    if (
                        first_block.align == "center"
                        and block_w >= line_w - 1.0
                        and abs(line_center - block_center)
                        <= max(4.0, 0.06 * max(block_w, line_w))
                    ) or (
                        block_w > line_w + 12.0
                        and abs(line_center - block_center) <= max(4.0, 0.05 * block_w)
                    ):
                        centered = True
                    else:
                        content_width = max(1.0, page_right - left)
                        page_center = page_pw / 2.0
                        if (
                            block_w >= line_w - 1.0
                            and block_w < content_width * 0.80
                            and float(first_line.bbox[0]) > left + 12.0
                            and abs(line_center - page_center)
                            <= max(8.0, page_pw * 0.03)
                        ):
                            centered = True
                if visual_heading:
                    level = min(max(first_block.level or 1, 1), 4)
                    paragraph = d.add_paragraph(style=f"Heading {level}")
                else:
                    paragraph = d.add_paragraph()
                if single_plan is not None:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    left_indent = max(0.0, float(first_line.bbox[0]) - left)
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                    paragraph.paragraph_format.right_indent = Pt(-2.0)
                elif centered:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    left_indent = max(0.0, float(first_block.bbox[0]) - left - 6.0)
                    right_indent = max(0.0, page_right - float(first_block.bbox[2]) - 6.0)
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                    paragraph.paragraph_format.right_indent = Pt(right_indent)
                else:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    row_x0 = min(float(line.bbox[0]) for _, line in fragments)
                    left_indent = max(0.0, row_x0 - left)
                    if len(fragments) > 1:
                        if left_indent > 0.25:
                            leading_tab = True
                            paragraph.paragraph_format.tab_stops.add_tab_stop(
                                Pt(max(1.0, left_indent))
                            )
                        last_stop = left_indent if leading_tab else 0.0
                        for _, line in fragments[1:]:
                            stop = max(1.0, float(line.bbox[0]) - left)
                            if stop > last_stop + 0.25:
                                paragraph.paragraph_format.tab_stops.add_tab_stop(
                                    Pt(stop)
                                )
                                last_stop = stop
                    elif getattr(first_line, "tab_stops", None):
                        # Same-row fragments merged across blocks: keep the
                        # leading tab + explicit tab stops (no paragraph indent).
                        if left_indent > 0.25:
                            leading_tab = True
                            paragraph.paragraph_format.tab_stops.add_tab_stop(
                                Pt(max(1.0, left_indent))
                            )
                    elif left_indent > 0.25:
                        paragraph.paragraph_format.left_indent = Pt(left_indent)
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.first_line_indent = Pt(0)
                paragraph.paragraph_format.line_spacing = Pt(round(line_h, 2))
                paragraph.paragraph_format.keep_with_next = False
                if single_plan is not None:
                    _append_exact_plan(
                        paragraph,
                        single_plan,
                        fallback_font=first_line.font_name
                        or first_block.font_name
                        or default_font,
                        fallback_size=_safe_size(
                            first_line.font_size or first_block.font_size, body_size
                        ),
                        fallback_color=first_line.color or first_block.color,
                    )
                else:
                    for index, (block, line) in enumerate(fragments):
                        if index or (index == 0 and leading_tab):
                            _add_tab(paragraph)
                        _add_line_tab_stops(paragraph, line, left, set())
                        specs = _line_specs(line, block)
                        fallback_size = _safe_size(
                            line.font_size or block.font_size, body_size
                        )
                        char_spacing, space_spacing = _line_spacing_plan(
                            line,
                            block,
                            specs,
                            default_font,
                            body_size,
                        )
                        _append_styled_specs(
                            paragraph,
                            specs,
                            fallback_font=line.font_name
                            or block.font_name
                            or default_font,
                            fallback_size=fallback_size,
                            fallback_color=line.color or block.color,
                            char_spacing=char_spacing,
                            space_spacing=space_spacing,
                        )
                place_paragraph(paragraph, desired_top, line_h, 1)
                prev_paragraph = paragraph

        page_blocks = _merge_flow_row_fragments(page.blocks)
        for block in page_blocks:
            text = sanitize_text(block.text)
            if not (
                block.kind == "bullet" and (block.marker or "")[:1].isdigit()
            ):
                last_was_numbered = False
            clean_lines = [
                line
                for line in (block.lines or [])
                if line.text and line.text.strip()
            ]
            has_lines = bool(clean_lines)
            toc_block = bool(TOC_LEADER_RE.search(block.text or ""))
            is_positional = (
                has_lines
                and not getattr(block, "ocr_line", False)
                and not toc_block
                and block.kind in ("paragraph", "heading", "caption")
                and not (block.kind == "paragraph" and _is_prose_block(block))
            )
            if is_positional:
                positional.extend((block, line) for line in clean_lines)
                continue
            render_positional()

            if block.kind == "image" and block.image and block.image.data:
                width_pt = (
                    float(block.bbox[2]) - float(block.bbox[0])
                    or float(block.image.width or 200)
                )
                height_pt = (
                    float(block.bbox[3]) - float(block.bbox[1])
                    or float(block.image.height or 120)
                )
                desired_top = float(block.bbox[1])
                paragraph = d.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                left_indent = max(0.0, float(block.bbox[0]) - left)
                if left_indent > 0.25:
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                paragraph.paragraph_format.right_indent = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.0
                paragraph.add_run().add_picture(
                    BytesIO(block.image.data),
                    width=Pt(width_pt),
                    height=Pt(height_pt),
                )
                place_paragraph(paragraph, desired_top, height_pt, 1, set_line_spacing=False)
                prev_paragraph = paragraph
                continue

            if block.kind == "table" and block.table and block.table.rows:
                table_top = float(block.bbox[1]) if block.bbox[3] > block.bbox[1] else cursor
                table_bottom = float(block.bbox[3]) if block.bbox[3] > block.bbox[1] else cursor
                row_edges = [float(v) for v in block.table.row_edges]
                if len(row_edges) >= 2:
                    table_top = row_edges[0]
                    table_bottom = row_edges[-1]
                gap = table_top - cursor
                if gap > 0.05:
                    if prev_paragraph is not None:
                        prev_paragraph.paragraph_format.space_after = Pt(round(gap, 2))
                    else:
                        anchor_par.paragraph_format.space_after = Pt(round(gap, 2))
                actual_top = table_top if gap > 0.01 else cursor
                _render_flow_table(
                    d,
                    block,
                    page_pw,
                    left,
                    right,
                    max(72.0, page_pw - left - right),
                    body_size,
                    default_font,
                )
                cursor = actual_top + max(1.0, table_bottom - table_top)
                prev_paragraph = None
                continue

            if toc_block and has_lines:
                render_toc_block(block, clean_lines)
                continue
            if (
                has_lines
                and block.kind in ("paragraph", "bullet", "heading")
                and _flow_lines_need_split(clean_lines)
                and render_split_block_lines(block, clean_lines)
            ):
                continue
            if block.kind == "bullet" and has_lines:
                render_bullet(block, clean_lines)
                continue
            if block.kind == "paragraph" and has_lines and _is_prose_block(block):
                render_prose(block, clean_lines)
                continue
            if block.kind == "heading" and has_lines:
                # Single-line headings that were not grouped into rows.
                paragraph = d.add_paragraph()
                level = min(max(block.level or 1, 1), 4)
                paragraph.style = d.styles[f"Heading {level}"]
                paragraph.alignment = _alignment(block, page_pw, left, right)
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                line = clean_lines[0]
                size = line.font_size or block.font_size or body_size
                line_h = round(size * 1.15, 2)
                baseline = float(getattr(line, "baseline", 0.0) or 0.0)
                desired_top = (
                    baseline - _word_baseline_offset(line_h)
                    if baseline > 0.0
                    else float(block.bbox[1])
                )
                left_indent = max(0.0, float(line.bbox[0]) - left)
                if left_indent > 0.25:
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                heading_specs = _line_specs(line, block)
                heading_char_spacing, heading_space_spacing = _line_spacing_plan(
                    line,
                    block,
                    heading_specs,
                    default_font,
                    body_size,
                )
                _append_styled_specs(
                    paragraph,
                    heading_specs,
                    fallback_font=line.font_name or block.font_name or default_font,
                    fallback_size=size,
                    fallback_color=line.color or block.color,
                    char_spacing=heading_char_spacing,
                    space_spacing=heading_space_spacing,
                )
                place_paragraph(paragraph, desired_top, line_h, 1)
                prev_paragraph = paragraph
                continue
            if block.kind == "bullet" and not has_lines:
                marker = (block.marker or "").strip()
                if _is_lettered_marker(marker):
                    paragraph = d.add_paragraph()
                    paragraph.alignment = _alignment(block, page_pw, left, right)
                    paragraph.paragraph_format.space_before = Pt(0)
                    paragraph.paragraph_format.space_after = Pt(0)
                    _add_styled_text(
                        paragraph,
                        f"{marker} {text}".strip(),
                        block,
                        body_size,
                        default_font,
                    )
                else:
                    style = "List Number" if marker[:1].isdigit() else "List Bullet"
                    paragraph = d.add_paragraph(style=style)
                    paragraph.alignment = _alignment(block, page_pw, left, right)
                    paragraph.paragraph_format.space_before = Pt(0)
                    paragraph.paragraph_format.space_after = Pt(0)
                    _add_styled_text(
                        paragraph, text, block, body_size, default_font
                    )
                    if marker[:1].isdigit():
                        digits = re.match(r"(\d+)", marker)
                        number = (
                            int(digits.group(1))
                            if digits
                            else last_numbered_item + 1
                        )
                        if (
                            not last_was_numbered
                            or number != last_numbered_item + 1
                        ):
                            active_number_num_id = _new_numbered_list(d, number)
                        _set_paragraph_numbering(paragraph, active_number_num_id)
                        last_numbered_item = number
                        last_was_numbered = True
                size = _safe_size(block.font_size, body_size)
                line_h = round(size * 1.15, 2)
                place_paragraph(paragraph, float(block.bbox[1]), line_h, 1)
                prev_paragraph = paragraph
                continue
            if text:
                if block.kind == "heading":
                    level = min(max(block.level or 1, 1), 4)
                    paragraph = d.add_paragraph(style=f"Heading {level}")
                else:
                    paragraph = d.add_paragraph()
                paragraph.alignment = _alignment(block, page_pw, left, right)
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                size = _safe_size(block.font_size, body_size)
                line_h = round(size * 1.15, 2)
                desired_top = float(block.bbox[1])
                _add_styled_text(
                    paragraph,
                    text,
                    block,
                    body_size,
                    default_font,
                )
                place_paragraph(paragraph, desired_top, line_h, 1)
                prev_paragraph = paragraph
                continue

        render_positional()
        while pending_rules:
            rule_par = add_rule_paragraph(pending_rules.pop(0))
            prev_paragraph = rule_par

    d.save(out_path)
    return out_path


def _render_flow_docx_legacy(doc: Document, out_path: str) -> str:
    """Flow DOCX for natively parsed pages: editable paragraphs that still keep
    the PDF's visual line breaks, form-field/tab positions, colors and tables."""
    if any(getattr(block, "ocr_line", False) for page in doc.pages for block in page.blocks):
        return _render_flow_docx_ocr(doc, out_path)
    d = DocxDocument()
    body_size, default_font = _body_style(doc)
    page_w, page_h, left, right, top, bottom = _page_layout(doc)
    flow_bottom = max(18.0, min(bottom, 18.0))
    content_w = max(72.0, page_w - left - right)
    content_h = max(72.0, page_h - top - flow_bottom)

    normal = d.styles["Normal"]
    normal.font.name = default_font
    normal.font.size = Pt(body_size)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    for level in range(1, 5):
        style = d.styles[f"Heading {level}"]
        style.font.name = default_font
        style.font.color.rgb = RGBColor(0, 0, 0)
        try:
            char_style = d.styles[f"Heading {level} Char"]
        except KeyError:
            continue
        char_style.font.name = default_font
        char_style.font.color.rgb = RGBColor(0, 0, 0)
        char_style.font.bold = True

    first_section = d.sections[0]
    _configure_page(first_section, page_w, page_h, (left, right, top, flow_bottom))
    current_size = (page_w, page_h)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"
    d.core_properties.category = "PdfToAll DOCX flow"

    for page_index, page in enumerate(doc.pages):
        page_pw = float(page.width) if page.width > 0 else page_w
        page_ph = float(page.height) if page.height > 0 else page_h
        page_content_w = min(content_w, max(72.0, page_pw - left - right))
        page_content_h = min(content_h, max(72.0, page_ph - top - flow_bottom - 36.0))
        page_right = page_pw - right
        anchor_paragraph = None
        page_pre_offset = 0.0
        if page_index > 0 and (
            abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0
        ):
            section = d.add_section(WD_SECTION.NEW_PAGE)
            _configure_page(section, page_pw, page_ph, (left, right, top, flow_bottom))
            current_size = (page_pw, page_ph)
        elif page_index > 0 and page.blocks:
            break_paragraph = d.add_paragraph()
            break_paragraph.paragraph_format.page_break_before = True
            break_paragraph.paragraph_format.space_before = Pt(0)
            break_paragraph.paragraph_format.space_after = Pt(0)
            break_paragraph.paragraph_format.line_spacing = Pt(1)
            anchor_paragraph = break_paragraph
            page_pre_offset = 1.0
        if getattr(page, "background", None) and page.background.data:
            if anchor_paragraph is None:
                anchor_paragraph = d.add_paragraph()
                anchor_paragraph.paragraph_format.space_before = Pt(0)
                anchor_paragraph.paragraph_format.space_after = Pt(0)
                anchor_paragraph.paragraph_format.line_spacing = Pt(1)
                page_pre_offset = 1.0
            _add_page_background_anchor(
                anchor_paragraph, page, page_pw, page_ph, 1 + page_index * 1000
            )

        prev_bottom = float(top) + page_pre_offset
        prev_paragraph = None
        positional: list[tuple[Block, object]] = []
        active_number_num_id = 0
        last_numbered_item = 0
        last_was_numbered = False

        def render_positional(
            positional=positional,
            page_pw=page_pw,
            page_right=page_right,
        ) -> None:
            nonlocal prev_bottom, prev_paragraph
            if not positional:
                return
            rows = _group_flow_rows(positional)
            positional.clear()
            for row in rows:
                fragments = row["items"]
                first_block, first_line = fragments[0]
                row_top = float(row["top"])
                row_bottom = float(row["bottom"])
                max_font = max(
                    _safe_size(line.font_size or block.font_size, body_size)
                    for block, line in fragments
                )
                line_h = max(row_bottom - row_top, max_font * 1.02)
                centered = False
                if len(fragments) == 1:
                    block_w = float(first_block.bbox[2]) - float(first_block.bbox[0])
                    line_w = float(first_line.bbox[2]) - float(first_line.bbox[0])
                    block_center = (float(first_block.bbox[0]) + float(first_block.bbox[2])) / 2.0
                    line_center = (float(first_line.bbox[0]) + float(first_line.bbox[2])) / 2.0
                    if (
                        first_block.align == "center"
                        and block_w >= line_w - 1.0
                        and abs(line_center - block_center)
                        <= max(4.0, 0.06 * max(block_w, line_w))
                    ) or (
                        block_w > line_w + 12.0
                        and abs(line_center - block_center) <= max(4.0, 0.05 * block_w)
                    ):
                        centered = True
                    else:
                        # Ingest marks single-line blocks "left" (no second line
                        # to infer alignment); if it sits centered on the page it
                        # is a centered title/caption, not a left-aligned form row.
                        content_width = max(1.0, page_right - left)
                        page_center = page_pw / 2.0
                        if (
                            block_w >= line_w - 1.0
                            and block_w < content_width * 0.80
                            and float(first_line.bbox[0]) > left + 12.0
                            and abs(line_center - page_center)
                            <= max(8.0, page_pw * 0.03)
                        ):
                            centered = True
                visual_heading = (
                    len(fragments) == 1
                    and _is_visual_heading_block(first_block, body_size)
                )
                if visual_heading:
                    level = min(max(first_block.level or 1, 1), 4)
                    paragraph = d.add_paragraph(style=f"Heading {level}")
                else:
                    paragraph = d.add_paragraph()
                leading_tab = False
                if centered:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    # A couple of points of slack absorb half-point font rounding
                    # and char-spacing rounding so Word does not wrap the last
                    # word of a fitted PDF line.
                    left_indent = max(0.0, float(first_block.bbox[0]) - left - 6.0)
                    right_indent = max(0.0, page_right - float(first_block.bbox[2]) - 6.0)
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                    paragraph.paragraph_format.right_indent = Pt(right_indent)
                else:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    row_x0 = min(float(line.bbox[0]) for _, line in fragments)
                    left_indent = max(0.0, row_x0 - left)
                    leading_tab = False
                    if len(fragments) > 1:
                        # Tab stops are page-margin relative in Word. Keep the
                        # paragraph indent at zero and reach the first fragment
                        # with a leading tab so docx-preview (which measures
                        # custom stops from the paragraph indent) matches Word.
                        if left_indent > 0.25:
                            leading_tab = True
                            paragraph.paragraph_format.tab_stops.add_tab_stop(
                                Pt(max(1.0, left_indent))
                            )
                        last_stop = left_indent if leading_tab else 0.0
                        for _, line in fragments[1:]:
                            stop = max(1.0, float(line.bbox[0]) - left)
                            if stop > last_stop + 0.25:
                                paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(stop))
                                last_stop = stop
                    elif left_indent > 0.25:
                        paragraph.paragraph_format.left_indent = Pt(left_indent)
                gap = max(0.0, row_top - prev_bottom)
                paragraph.paragraph_format.space_before = Pt(round(gap, 2))
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = Pt(round(line_h, 2))
                paragraph.paragraph_format.keep_with_next = False
                for index, (block, line) in enumerate(fragments):
                    if index or (index == 0 and leading_tab):
                        _add_tab(paragraph)
                    specs = _line_specs(line, block)
                    fallback_size = _safe_size(line.font_size or block.font_size, body_size)
                    _append_styled_specs(
                        paragraph,
                        specs,
                        fallback_font=line.font_name or block.font_name or default_font,
                        fallback_size=fallback_size,
                        fallback_color=line.color or block.color,
                        char_spacing=_flow_line_char_spacing(
                            line, block, default_font, body_size
                        ),
                    )
                prev_bottom = row_top + line_h
                prev_paragraph = paragraph

        def render_prose(block: Block, page_pw=page_pw, page_right=page_right) -> None:
            nonlocal prev_bottom, prev_paragraph
            alignment = (
                WD_ALIGN_PARAGRAPH.JUSTIFY
                if block.align == "justify" and block.kind == "paragraph"
                else _alignment(block, page_pw, left, right)
            )
            paragraph = d.add_paragraph()
            paragraph.alignment = alignment
            gap = max(0.0, float(block.bbox[1]) - prev_bottom)
            paragraph.paragraph_format.space_before = Pt(round(gap, 2))
            paragraph.paragraph_format.space_after = Pt(0)
            lines = [line for line in (block.lines or []) if line.text.strip()]
            if len(lines) > 1:
                pitches = [
                    float(lines[i].bbox[1]) - float(lines[i - 1].bbox[1])
                    for i in range(1, len(lines))
                    if float(lines[i].bbox[1]) > float(lines[i - 1].bbox[1])
                ]
                if pitches:
                    paragraph.paragraph_format.line_spacing = Pt(
                        round(statistics.median(pitches), 2)
                    )
            else:
                paragraph.paragraph_format.line_spacing = Pt(
                    round(_safe_size(block.font_size, body_size) * 1.15, 2)
                )
            if block.bbox[2] > block.bbox[0]:
                left_indent = max(0.0, float(block.bbox[0]) - left)
                right_indent = max(0.0, page_right - float(block.bbox[2]))
                if TOC_LEADER_RE.search(block.text or ""):
                    # Leave metric slack so dot leaders + page numbers stay on
                    # their source line instead of wrapping by a couple of points.
                    right_indent = max(0.0, right_indent - 14.0)
                else:
                    # Windows Times/Arial runs a few points wider than embedded
                    # PDF subsets; a small slack avoids premature wraps (and
                    # the huge word gaps Word creates when justifying them).
                    right_indent = max(0.0, right_indent - 4.0)
                if left_indent > 0.25:
                    paragraph.paragraph_format.left_indent = Pt(left_indent)
                if right_indent > 0.25:
                    paragraph.paragraph_format.right_indent = Pt(right_indent)
            if getattr(block, "first_line_indent", 0.0) > 0.5:
                paragraph.paragraph_format.first_line_indent = Pt(block.first_line_indent)
            specs: list[TextRun] = []
            toc_block = bool(TOC_LEADER_RE.search(block.text or ""))
            for index, line in enumerate(lines):
                if index and toc_block:
                    specs.append(
                        TextRun(
                            text="\n",
                            font_name=line.font_name or block.font_name,
                            font_size=line.font_size or block.font_size,
                            bold=line.bold or block.bold,
                            italic=line.italic or block.italic,
                            color=line.color or block.color,
                        )
                    )
                elif index and not lines[index - 1].text.rstrip().endswith(("-", "\u00ad")):
                    specs.append(
                        TextRun(
                            text=" ",
                            font_name=line.font_name or block.font_name,
                            font_size=line.font_size or block.font_size,
                            bold=line.bold or block.bold,
                            italic=line.italic or block.italic,
                            color=line.color or block.color,
                        )
                    )
                specs.extend(replace(run) for run in _line_specs(line, block) if run.text)
            if specs:
                spacings = [0] if toc_block else [
                    _flow_line_char_spacing(line, block, default_font, body_size)
                    for line in lines
                ]
                spacing = round(statistics.median(spacings)) if spacings else 0
                _append_styled_specs(
                    paragraph,
                    specs,
                    fallback_font=block.font_name or default_font,
                    fallback_size=_safe_size(block.font_size, body_size),
                    fallback_color=block.color,
                    char_spacing=spacing,
                )
            else:
                _add_styled_text(
                    paragraph,
                    sanitize_text(block.text),
                    block,
                    body_size,
                    default_font,
                )
            prev_paragraph = paragraph
            if lines and paragraph.paragraph_format.line_spacing is not None:
                pitch = paragraph.paragraph_format.line_spacing.pt
                prev_bottom = float(block.bbox[1]) + len(lines) * pitch
            elif block.bbox[3] > block.bbox[1]:
                prev_bottom = float(block.bbox[3])

        for block in page.blocks:
            text = sanitize_text(block.text)
            has_lines = bool(block.lines) and any(line.text.strip() for line in block.lines)
            is_numbered_bullet = block.kind == "bullet" and (block.marker or "")[:1].isdigit()
            if not is_numbered_bullet:
                last_was_numbered = False
            is_positional = (
                has_lines
                and not getattr(block, "ocr_line", False)
                and block.kind in ("paragraph", "heading", "caption")
                and not _is_prose_block(block)
            )
            if is_positional:
                positional.extend((block, line) for line in block.lines if line.text.strip())
                continue
            render_positional()
            alignment = _alignment(block, page_pw, left, right)
            if block.kind == "paragraph" and has_lines and _is_prose_block(block):
                render_prose(block)
                continue
            if block.kind == "heading":
                level = min(max(block.level or 1, 1), 4)
                paragraph = d.add_paragraph(style=f"Heading {level}")
                paragraph.alignment = alignment
                paragraph.paragraph_format.keep_with_next = True
                paragraph.paragraph_format.space_before = Pt(6)
                paragraph.paragraph_format.space_after = Pt(3)
                _add_styled_text(
                    paragraph,
                    text,
                    block,
                    body_size,
                    default_font,
                    use_block_size=5.0 <= block.font_size <= 72.0,
                )
                prev_paragraph = paragraph
                prev_bottom = max(prev_bottom, float(block.bbox[3]))
            elif block.kind == "bullet":
                if _is_lettered_marker(block.marker):
                    paragraph = d.add_paragraph()
                    paragraph.alignment = alignment
                    paragraph.paragraph_format.space_after = Pt(2)
                    marker = (block.marker or "").strip()
                    _add_styled_text(
                        paragraph, f"{marker} {text}", block, body_size, default_font
                    )
                else:
                    style = "List Number" if block.marker[:1].isdigit() else "List Bullet"
                    paragraph = d.add_paragraph(style=style)
                    paragraph.alignment = alignment
                    paragraph.paragraph_format.space_after = Pt(2)
                    _add_styled_text(paragraph, text, block, body_size, default_font)
                    if block.marker[:1].isdigit():
                        digits = re.match(r"(\d+)", block.marker)
                        number = int(digits.group(1)) if digits else last_numbered_item + 1
                        if not last_was_numbered or number != last_numbered_item + 1:
                            active_number_num_id = _new_numbered_list(d, number)
                        _set_paragraph_numbering(paragraph, active_number_num_id)
                        last_numbered_item = number
                        last_was_numbered = True
                prev_paragraph = paragraph
                prev_bottom = max(prev_bottom, float(block.bbox[3]))
            elif block.kind == "caption":
                paragraph = d.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.space_after = Pt(4)
                _add_styled_text(
                    paragraph,
                    text,
                    block,
                    max(8.0, body_size - 1.0),
                    default_font,
                    italic=True,
                )
                prev_paragraph = paragraph
                prev_bottom = max(prev_bottom, float(block.bbox[3]))
            elif block.kind == "image" and block.image and block.image.data:
                width_pt = block.bbox[2] - block.bbox[0] or float(block.image.width or 200)
                height_pt = block.bbox[3] - block.bbox[1] or float(block.image.height or 120)
                scale = min(
                    1.0,
                    page_content_w / max(width_pt, 1.0),
                    page_content_h / max(height_pt, 1.0),
                )
                paragraph = d.add_paragraph()
                paragraph.alignment = alignment
                paragraph.paragraph_format.space_before = Pt(3)
                paragraph.paragraph_format.space_after = Pt(4)
                paragraph.add_run().add_picture(
                    BytesIO(block.image.data),
                    width=Pt(width_pt * scale),
                    height=Pt(height_pt * scale),
                )
                prev_paragraph = paragraph
                prev_bottom = max(prev_bottom, float(block.bbox[3]))
            elif block.kind == "table" and block.table and block.table.rows:
                gap = max(0.0, float(block.bbox[1]) - prev_bottom)
                if gap > 0.2 and prev_paragraph is not None:
                    prev_paragraph.paragraph_format.space_after = Pt(round(gap, 2))
                _render_flow_table(
                    d,
                    block,
                    page_pw,
                    left,
                    right,
                    page_content_w,
                    body_size,
                    default_font,
                )
                prev_paragraph = None
                prev_bottom = float(block.bbox[3]) if block.bbox[3] > block.bbox[1] else prev_bottom
            elif text:
                paragraph = d.add_paragraph()
                paragraph.alignment = alignment
                paragraph.paragraph_format.space_after = Pt(3)
                _add_styled_text(paragraph, text, block, body_size, default_font)
                prev_paragraph = paragraph
                prev_bottom = max(prev_bottom, float(block.bbox[3]))
        render_positional()

    d.save(out_path)
    return out_path
