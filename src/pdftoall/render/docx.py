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

import re
import statistics
from dataclasses import replace
from io import BytesIO

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from ..model import Block, Document, TableCell, TextRun, sanitize_text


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


def _alignment(block: Block, page_width: float, left_margin: float, right_margin: float) -> WD_ALIGN_PARAGRAPH:
    x0, _top, x1, _bottom = block.bbox
    if x1 <= x0:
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


def _set_flow_cell_margins(cell, left: float, right: float) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:tcMar"))
    if existing is not None:
        tc_pr.remove(existing)
    margins = OxmlElement("w:tcMar")
    for tag, value in (("w:top", 0.0), ("w:left", left), ("w:bottom", 0.0), ("w:right", right)):
        node = OxmlElement(tag)
        node.set(qn("w:w"), str(max(0, round(value * 20))))
        node.set(qn("w:type"), "dxa")
        margins.append(node)
    tc_pr.append(margins)


def _fill_flow_cell(
    cell_obj,
    cell: TableCell,
    *,
    fallback_font: str,
    fallback_size: float,
    header_bold: bool = False,
    font_scale: float = 1.0,
) -> None:
    paragraphs = list(cell_obj.paragraphs)
    paragraph = paragraphs[0]
    for extra in paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    for run in list(paragraph.runs):
        run._element.getparent().remove(run._element)
    align = cell.align if cell.align in ("left", "center", "right") else "left"
    paragraph.alignment = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
    }[align]
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    size = (
        cell.font_size if 4.0 <= (cell.font_size or 0.0) <= 72.0 else fallback_size
    ) * font_scale
    if font_scale < 1.0:
        paragraph.paragraph_format.line_spacing = Pt(round(size * 1.16, 1))
    else:
        paragraph.paragraph_format.line_spacing = 1.0
    parts = sanitize_text(cell.text or "").split("\n")
    for index, part in enumerate(parts):
        run = paragraph.add_run(part)
        run.font.size = Pt(size)
        run.font.name = cell.font_name or fallback_font
        run.bold = bool(cell.bold or header_bold)
        run.italic = bool(cell.italic)
        run.font.color.rgb = RGBColor(0, 0, 0)
        if index < len(parts) - 1:
            run.add_break()
    cell_obj.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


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
    if total_w > page_content_w and total_w > 0:
        scale = page_content_w / total_w
        col_ws = [w * scale for w in col_ws]
        total_w = page_content_w

    table = d.add_table(rows=n_rows, cols=n_cols)
    table.style = "Table Grid"
    table.autofit = False
    table.alignment = _table_alignment(_alignment(block, page_pw, left, right))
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
                tr_height.set(qn("w:hRule"), "atLeast")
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
            cell_obj.width = Pt(sum(col_ws[c : c + span_cols]))
            fallback_size = (
                cell.font_size
                if 4.0 <= (cell.font_size or 0.0) <= 72.0
                else (block.font_size if 4.0 <= (block.font_size or 0.0) <= 72.0 else body_size)
            )
            _fill_flow_cell(
                cell_obj,
                cell,
                fallback_font=cell.font_name or block.font_name or default_font,
                fallback_size=fallback_size,
                header_bold=(r == 0 and not native_meta),
                font_scale=0.90 if getattr(block, "ocr_line", False) else 1.0,
            )
            left_pad = cell.pad_left if native_meta and cell.pad_left > 0 else 2.0
            right_pad = cell.pad_right if native_meta and cell.pad_right > 0 else 2.0
            if cell.align == "center":
                left_pad = right_pad = 2.0
            _set_flow_cell_margins(cell_obj, min(12.0, left_pad), min(12.0, right_pad))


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
                tab_run = paragraph.add_run()
                tab_run._r.append(OxmlElement("w:tab"))
                continue
            if piece == "\n":
                break_run = paragraph.add_run()
                break_run._r.append(OxmlElement("w:br"))
                continue
            run = paragraph.add_run(piece)
            font_name = spec.font_name or block.font_name or default_font
            if use_block_size and 5.0 <= (spec.font_size or block.font_size) <= 72.0:
                font_size = spec.font_size or block.font_size
            else:
                font_size = spec.font_size or body_size
            run.font.size = Pt(font_size)
            run.font.name = font_name
            run.bold = bool(spec.bold)
            run.italic = (
                bool(italic)
                if italic is not None
                else bool(spec.italic)
            )
            color = spec.color or block.color
            if color:
                run.font.color.rgb = RGBColor(0, 0, 0)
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
    _configure_page(first_section, page_w, page_h, (left, right, top, bottom))
    current_size = (page_w, page_h)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"

    for page_index, page in enumerate(doc.pages):
        page_pw = float(page.width) if page.width > 0 else page_w
        page_ph = float(page.height) if page.height > 0 else page_h
        page_content_w = max(72.0, page_pw - left - right)
        page_content_h = max(72.0, page_ph - top - bottom)
        page_content_w = min(content_w, page_content_w)
        page_content_h = min(content_h, page_content_h)
        prepared_blocks = _prepare_flow_blocks(page, page_content_w)
        if page_index > 0 and (
            abs(page_pw - current_size[0]) > 2.0 or abs(page_ph - current_size[1]) > 2.0
        ):
            section = d.add_section(WD_SECTION.NEW_PAGE)
            _configure_page(section, page_pw, page_ph, (left, right, top, bottom))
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
