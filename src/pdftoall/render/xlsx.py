"""XLSX renderer: Document model -> .xlsx (openpyxl, MIT).

One worksheet per detected table (plus an index sheet). Native table metadata
(column/row edges, merged cells, fonts, alignment, borders, fills) is mapped
onto Excel styles so the sheet keeps the source table's look while remaining
editable; engines without metadata get a readable header-styled fallback.
"""

from __future__ import annotations

import math
import re
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break

from ..model import (
    Block,
    Document,
    Table,
    TableCell,
    TextLine,
    TextRun,
    cell_visual_lines,
    sanitize_text,
)

HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(color="FFFFFF", bold=True)
_NUMBER_RE = re.compile(r"^[+-]?(?:\d[\d.,]*|[.,]\d+)$")
_SPACES_RE = re.compile(r"[\s\u00a0\u2009\u202f]+")
DECIMAL_FORMAT = "#,##0.##"
PX_PER_PT = 96.0 / 72.0


def _safe_title(name: str) -> str:
    name = re.sub(r"[\[\]:*?/\\]", "_", name).strip() or "Sheet"
    return name[:31]


def _is_thousands_groups(parts: list[str]) -> bool:
    """True for '1,234' / '1,234,567'-style grouping (never for 0,125 decimal)."""
    if len(parts) < 2 or not all(p.isdigit() for p in parts):
        return False
    if not 1 <= len(parts[0]) <= 3 or parts[0] == "0":
        return False
    return all(len(p) == 3 for p in parts[1:])


def _parse_number(v: str) -> tuple[float | str, str | None]:
    """Parse a table cell number in either English or continental notation.

    Returns (value, number_format); text cells are returned unchanged with None.
    Russian/French "1 234,56" -> 1234.56, English "1,234.56" -> 1234.56,
    "1,234" -> 1234 (thousands, not 1.234), "1.234" -> 1.234 (decimal),
    "31%" -> 0.31 with a percent format, "4.1M" stays text.
    """
    if not isinstance(v, str):
        return v, DECIMAL_FORMAT if isinstance(v, (int, float)) else None
    v = sanitize_text(v)
    raw = v.strip()
    if not raw or len(raw) > 32:
        return v, None
    token = _SPACES_RE.sub("", raw)
    percent = token.endswith("%")
    if percent:
        token = token[:-1]
    if not token or not _NUMBER_RE.fullmatch(token):
        return v, None

    sign = ""
    if token[0] in "+-":
        sign, token = token[0], token[1:]
    if not token:
        return v, None

    has_comma, has_dot = "," in token, "." in token
    if has_comma and has_dot:
        if token.rfind(",") > token.rfind("."):
            # 1.234,56 — dot groups thousands, comma is the decimal mark.
            int_part, _, frac = token.rpartition(",")
            groups = int_part.split(".")
            if not _is_thousands_groups(groups):
                return v, None
            number = "".join(groups) + "." + frac
        else:
            # 1,234.56 — comma groups thousands, dot is the decimal mark.
            int_part, _, frac = token.rpartition(".")
            groups = int_part.split(",")
            if not _is_thousands_groups(groups):
                return v, None
            number = "".join(groups) + "." + frac
        decimals = len(frac)
    elif has_comma:
        parts = token.split(",")
        if _is_thousands_groups(parts):
            number, decimals = "".join(parts), 0
        elif len(parts) == 2:
            number, decimals = parts[0] + "." + parts[1], len(parts[1])
        else:
            return v, None
    elif has_dot:
        parts = token.split(".")
        if len(parts) == 2:
            number, decimals = token, len(parts[1])
        elif _is_thousands_groups(parts):
            number, decimals = "".join(parts), 0
        else:
            return v, None
    else:
        number, decimals = token, 0

    try:
        value = float(sign + number)
    except ValueError:
        return v, None
    if percent:
        digits = ("." + "0" * decimals) if decimals else ""
        return value / 100.0, f"0{digits}%"
    return value, DECIMAL_FORMAT


def _cell_value(v: str):
    return _parse_number(v)[0]


def _hex6(color: str, fallback: str = "") -> str:
    value = (color or "").strip().lstrip("#").upper()
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return value
    return fallback


def _native_number_format(raw: str, parsed_format: str | None) -> str | None:
    """Keep the PDF's displayed decimals (2522.4, not 2,522.4) for native cells."""
    if parsed_format is None or parsed_format != DECIMAL_FORMAT:
        return parsed_format
    text = raw.strip()
    if not text:
        return parsed_format
    if any(ch in text for ch in ", \u00a0\u2009\u202f") or text.count(".") > 1:
        return parsed_format
    if "." in text:
        decimals = len(text.rsplit(".", 1)[1])
        return "0" if decimals <= 0 else "0." + "0" * decimals
    return "0"


def _pt_to_column_width(points: float) -> float:
    """Excel column width (chars) equivalent to a PDF width in points.

    Excel renders a stored column width of w characters at ~5.4*w points
    (Calibri 11 default), so a 21.05pt grid column needs width 3.9.
    """
    return round(max(0.7, float(points) / 5.4), 2)


def _border_side(color: str, width: float) -> Side:
    style = "thin" if width <= 0.9 else "medium"
    return Side(style=style, color=color)


def _metadata_cell_text(cell: TableCell | None, fallback: str) -> str:
    if cell is not None and (cell.runs or cell.text):
        lines = cell_visual_lines(cell)
        if lines:
            return "\n".join("".join(run.text for run in line) for line in lines)
        return sanitize_text(cell.text or "")
    return sanitize_text(fallback or "")


def _write_table_sheet(ws, table: Table) -> None:
    rows = table.normalized()
    n_rows = len(rows)
    n_cols = max(1, max((len(row) for row in rows), default=0))
    meta = table.cell_grid()
    native_meta = bool(meta)
    meta = (
        [list(row[:n_cols]) + [None] * max(0, n_cols - len(row)) for row in meta]
        if native_meta
        else []
    )

    # Values (only origins / unmerged cells; merged pair read from origin).
    for r in range(n_rows):
        for c in range(n_cols):
            origin_cell = meta[r][c] if meta else None
            if native_meta and origin_cell is None and table.cells and r < len(table.cells) and c < len(table.cells[r]):
                continue
            if native_meta and origin_cell is None:
                continue
            raw = (
                _metadata_cell_text(origin_cell, rows[r][c] if c < len(rows[r]) else "")
                if native_meta
                else (rows[r][c] if c < len(rows[r]) else "")
            )
            if raw == "":
                continue
            value, number_format = _parse_number(raw)
            cell = ws.cell(row=r + 1, column=c + 1)
            cell.value = value
            if isinstance(value, (int, float)) and number_format is not None:
                if native_meta:
                    cell.number_format = _native_number_format(raw, number_format) or number_format
                else:
                    cell.number_format = number_format

    # Merged ranges from grid metadata.
    merged_ranges: list[tuple[int, int, int, int]] = []
    if native_meta:
        for r in range(n_rows):
            for c in range(n_cols):
                cell_info = meta[r][c]
                if cell_info is None:
                    continue
                rs = max(1, int(cell_info.rowspan or 1))
                cs = max(1, int(cell_info.colspan or 1))
                if rs == 1 and cs == 1:
                    continue
                end_r = min(n_rows - 1, r + rs - 1)
                end_c = min(n_cols - 1, c + cs - 1)
                if end_r == r and end_c == c:
                    continue
                merged_ranges.append((r, c, end_r, end_c))
                ws.merge_cells(
                    start_row=r + 1,
                    start_column=c + 1,
                    end_row=end_r + 1,
                    end_column=end_c + 1,
                )

    # Geometry: column widths and row heights from PDF edges.
    col_edges = [float(v) for v in table.col_edges] if len(table.col_edges) == n_cols + 1 else []
    if col_edges and all(col_edges[i + 1] > col_edges[i] for i in range(n_cols)):
        for c in range(n_cols):
            width = _pt_to_column_width(col_edges[c + 1] - col_edges[c])
            ws.column_dimensions[get_column_letter(c + 1)].width = min(width, 255.0)
    else:
        for c in range(n_cols):
            width = max(
                (
                    max((len(part) for part in str(ws.cell(row=r, column=c + 1).value or "").split("\n")), default=0)
                    for r in range(1, n_rows + 1)
                ),
                default=8,
            )
            ws.column_dimensions[get_column_letter(c + 1)].width = min(max(width + 2, 10), 60)
    row_edges = [float(v) for v in table.row_edges] if len(table.row_edges) == n_rows + 1 else []
    if row_edges and all(row_edges[i + 1] > row_edges[i] for i in range(n_rows)):
        for r in range(n_rows):
            height = row_edges[r + 1] - row_edges[r]
            if height >= 1.0:
                ws.row_dimensions[r + 1].height = round(min(height, 409.5), 2)

    # Styles.
    border_color = _hex6(table.border_color, "000000" if native_meta else "")
    border_width = float(table.border_width or 0.5)
    side = _border_side(border_color, border_width) if border_color else None
    border = Border(left=side, right=side, top=side, bottom=side) if side else None
    covered: set[tuple[int, int]] = set()
    for r0, c0, r1, c1 in merged_ranges:
        for rr in range(r0, r1 + 1):
            for cc in range(c0, c1 + 1):
                if (rr, cc) != (r0, c0):
                    covered.add((rr, cc))

    for r in range(n_rows):
        for c in range(n_cols):
            cell = ws.cell(row=r + 1, column=c + 1)
            info = meta[r][c] if meta else None
            is_origin = (r, c) not in covered
            if native_meta:
                if info is not None:
                    horizontal = info.align if info.align in ("left", "center", "right") else "center"
                    align_kwargs = {
                        "horizontal": horizontal,
                        "vertical": "center",
                        "wrap_text": True,
                    }
                    if abs((info.rotation or 0.0) - 90.0) <= 5.0:
                        align_kwargs["text_rotation"] = 90
                    elif abs((info.rotation or 0.0) - 270.0) <= 5.0:
                        align_kwargs["text_rotation"] = -90
                    cell.alignment = Alignment(**align_kwargs)
                    fill = _hex6(info.fill)
                    if fill:
                        cell.fill = PatternFill("solid", fgColor=fill)
                    if is_origin or info.text:
                        size = info.font_size if 4.0 <= (info.font_size or 0.0) <= 72.0 else 10.0
                        font_kwargs = {
                            "name": info.font_name or "Arial",
                            "size": size,
                            "bold": bool(info.bold),
                            "italic": bool(info.italic),
                        }
                        color = _hex6(info.color)
                        if color:
                            font_kwargs["color"] = color
                        cell.font = Font(**font_kwargs)
                # Borders on every slot make merged ranges render complete
                # in Excel; fonts/values stay on the origin cell.
                if border is not None and (is_origin or (r, c) in covered):
                    cell.border = border
            else:
                if r == 0:
                    cell.fill = HEADER_FILL
                    cell.font = HEADER_FONT
                elif isinstance(cell.value, (int, float)) and cell.number_format:
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                if border is not None:
                    cell.border = border

    if native_meta:
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = None
        ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.4, bottom=0.4)
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0


# --------------------------------------------------------------------------- printable document sheet
DOC_GRID_COLS = 40


def _doc_col_start(x: float, page_w: float, cols: int = DOC_GRID_COLS) -> int:
    if page_w <= 0:
        return 1
    return max(1, min(cols, math.floor(float(x) / page_w * cols) + 1))


def _doc_col_end(x: float, page_w: float, cols: int = DOC_GRID_COLS) -> int:
    if page_w <= 0:
        return 1
    return max(1, min(cols, math.ceil(float(x) / page_w * cols)))


def _doc_font_size(value: float | None, fallback: float) -> float:
    return float(value) if value and 4.0 <= float(value) <= 72.0 else float(fallback)


def _doc_font_color(value: str) -> str:
    return _hex6(value, "000000")


def _doc_line_horizontal(block: Block, line: TextLine, page_w: float) -> str:
    explicit = (getattr(block, "align", "") or "").lower()
    if explicit == "justify":
        return "justify"
    if explicit == "center":
        return "center"
    if explicit == "right":
        return "right"
    x0, _top, x1, _bottom = (float(v) for v in line.bbox)
    line_center = (x0 + x1) / 2.0
    line_w = x1 - x0
    block_w = float(block.bbox[2]) - float(block.bbox[0])
    block_center = (float(block.bbox[0]) + float(block.bbox[2])) / 2.0
    if block_w > line_w + 12.0 and abs(line_center - block_center) <= max(4.0, 0.05 * block_w):
        return "center"
    if (
        line_w < page_w * 0.8
        and x0 > page_w * 0.05
        and abs(line_center - page_w / 2.0) <= max(8.0, page_w * 0.03)
    ):
        return "center"
    return "left"


def _doc_rich_blocks(
    runs: list[TextRun],
    line: TextLine,
    block: Block,
) -> list[TextBlock]:
    """Build inclusive inline runs for Excel print sheet.

    openpyxl/Excel rejects some rich-text inline strings that are valid XML:
    adjacent runs with identical formatting and standalone whitespace runs
    (``<t> </t>`` without xml:space) make Excel refuse to open the workbook.
    Merge identical neighbors and fold whitespace-only pieces into an adjacent
    run; the preview still reads the normal inline runs afterwards.
    """
    merged: list[tuple[tuple, str]] = []
    for run in runs:
        if not run.text:
            continue
        style = (
            run.font_name or line.font_name or block.font_name or "Arial",
            _doc_font_size(run.font_size or line.font_size or block.font_size, 10.0),
            bool(run.bold),
            bool(run.italic),
            f"FF{_doc_font_color(run.color or line.color or block.color)}",
        )
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + run.text)
        else:
            merged.append((style, run.text))
    clean: list[tuple[tuple, str]] = []
    pending = ""
    for style, text in merged:
        text = pending + text
        pending = ""
        if not text.strip():
            if clean:
                prev_style, prev_text = clean[-1]
                clean[-1] = (prev_style, prev_text + text)
            else:
                pending = text
        else:
            clean.append((style, text))
    if pending and clean:
        prev_style, prev_text = clean[-1]
        clean[-1] = (prev_style, prev_text + pending)
    blocks: list[TextBlock] = []
    for (font, size, bold, italic, color), text in clean:
        if not text.strip():
            continue
        blocks.append(
            TextBlock(
                InlineFont(
                    rFont=font,
                    sz=size,
                    b=bold,
                    i=italic,
                    color=Color(rgb=color),
                ),
                text,
            )
        )
    return blocks


def _doc_split_run_lines(
    runs: list[TextRun],
    block: Block,
) -> list[list[TextRun]]:
    lines: list[list[TextRun]] = [[]]
    for run in runs:
        text = sanitize_text(run.text or "")
        if not text:
            continue
        parts = text.split("\n")
        for index, part in enumerate(parts):
            if index:
                lines.append([])
            if part:
                lines[-1].append(
                    TextRun(
                        text=part,
                        font_name=run.font_name or block.font_name,
                        font_size=run.font_size or block.font_size,
                        bold=run.bold,
                        italic=run.italic,
                        underline=run.underline,
                        color=run.color or block.color,
                    )
                )
    return lines


def _doc_ocr_block_items(block: Block) -> list[tuple[Block, TextLine, str]]:
    """Rebuild flow-grouped OCR paragraphs as full-width printable lines.

    Raw OCR fragments are separate boxes with visual x positions; writing each
    fragment into its own cell leaves artificial holes ("Секретарь: ...   ...
    организатор"). Flow grouping already joins them into logical paragraphs for
    the editable DOCX; the print sheet should use the same paragraphs.
    """
    runs = block.runs
    if runs:
        lines = _doc_split_run_lines(runs, block)
        lines = [line for line in lines if any(run.text.strip() for run in line)]
    else:
        lines = []
        text = sanitize_text(block.text or "")
        for part in text.split("\n"):
            if not part.strip():
                continue
            lines.append(
                [
                    TextRun(
                        text=part,
                        font_name=block.font_name,
                        font_size=block.font_size,
                        bold=block.bold,
                        italic=block.italic,
                        color=block.color,
                    )
                ]
            )
    if not lines:
        return []
    if block.kind == "bullet":
        marker = sanitize_text(block.marker or "\u2022").strip() or "\u2022"
        first = lines[0]
        first_text = "".join(run.text for run in first).lstrip()
        if not first_text.startswith(marker):
            style_run = first[0] if first else None
            first.insert(
                0,
                TextRun(
                    text=f"{marker} ",
                    font_name=(style_run.font_name if style_run else "") or block.font_name,
                    font_size=(style_run.font_size if style_run else 0.0) or block.font_size,
                    bold=style_run.bold if style_run else block.bold,
                    italic=style_run.italic if style_run else block.italic,
                    color=(style_run.color if style_run else "") or block.color,
                ),
            )
    bbox = block.bbox if len(block.bbox) == 4 else (0.0, 0.0, 1.0, 1.0)
    bx0, by0, bx1, by1 = (float(v) for v in bbox)
    n_lines = len(lines)
    pitch = max(1.0, (by1 - by0) / n_lines)
    items: list[tuple[Block, TextLine, str]] = []
    for index, line_runs in enumerate(lines):
        text = "".join(run.text for run in line_runs).strip()
        if not text:
            continue
        x0 = bx0 + (float(block.first_line_indent or 0.0) if index == 0 else 0.0)
        top = by0 + index * pitch
        bottom = top + pitch if index < n_lines - 1 else by1
        line = TextLine(
            text=text,
            bbox=(x0, top, max(x0 + 1.0, bx1), max(bottom, top + 1.0)),
            font_size=block.font_size,
            font_name=block.font_name,
            bold=block.bold,
            italic=block.italic,
            color=block.color,
            runs=line_runs,
        )
        items.append((block, line, text))
    return items


def _doc_collect_items(blocks: list[Block]) -> list[tuple[Block, TextLine, str]]:
    items: list[tuple[Block, TextLine, str]] = []
    for block in blocks:
        if block.kind in ("table", "image"):
            continue
        if getattr(block, "ocr_line", False):
            items.extend(_doc_ocr_block_items(block))
            continue
        lines = [line for line in (block.lines or []) if (line.text or "").strip()]
        if lines:
            for index, line in enumerate(lines):
                text = sanitize_text(line.text)
                if block.kind == "bullet" and index == 0:
                    marker = sanitize_text(block.marker or "\u2022").strip() or "\u2022"
                    if text and not text.lstrip().startswith(marker):
                        text = f"{marker} {text}"
                items.append((block, line, text))
        elif block.text and block.text.strip():
            text = sanitize_text(block.text)
            if block.kind == "bullet":
                marker = sanitize_text(block.marker or "\u2022").strip() or "\u2022"
                if not text.lstrip().startswith(marker):
                    text = f"{marker} {text}"
            line = TextLine(
                text=text,
                bbox=block.bbox,
                font_size=block.font_size,
                font_name=block.font_name,
                bold=block.bold,
                italic=block.italic,
                color=block.color,
                runs=list(block.runs),
            )
            items.append((block, line, text))
    return items


def _doc_group_rows(items: list[tuple[Block, TextLine, str]]) -> list[dict]:
    rows: list[dict] = []
    ordered = sorted(items, key=lambda item: (float(item[1].bbox[1]), float(item[1].bbox[0])))
    for block, line, text in ordered:
        top = float(line.bbox[1])
        bottom = float(line.bbox[3])
        height = max(1.0, bottom - top)
        center = (top + bottom) / 2.0
        for row in rows:
            if abs(center - row["center"]) <= max(2.5, 0.35 * min(height, row["height"])):
                row["items"].append((block, line, text))
                row["top"] = min(row["top"], top)
                row["bottom"] = max(row["bottom"], bottom)
                row["height"] = max(1.0, row["bottom"] - row["top"])
                row["center"] = (row["top"] + row["bottom"]) / 2.0
                break
        else:
            rows.append(
                {
                    "items": [(block, line, text)],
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


def _doc_align_y(ws, state: dict, target_y: float) -> None:
    gap = target_y - state["y"]
    while gap > 1.0:
        height = min(gap, 400.0)
        row = state["row"]
        ws.row_dimensions[row].height = round(height, 2)
        state["row"] += 1
        state["y"] += height
        gap -= height


def _doc_write_text_rows(
    ws,
    state: dict,
    items: list[tuple[Block, TextLine, str]],
    page_w: float,
) -> None:
    if not items:
        return
    for row in _doc_group_rows(items):
        row_top = float(row["top"])
        row_bottom = float(row["bottom"])
        max_font = max(
            _doc_font_size(line.font_size or block.font_size, 10.0)
            for block, line, _text in row["items"]
        )
        height = max(row_bottom - row_top, max_font * 1.22, 8.0)
        _doc_align_y(ws, state, row_top)
        excel_row = state["row"]
        ws.row_dimensions[excel_row].height = round(height, 2)
        last_end = 0
        for block, line, text in row["items"]:
            x0, _top, x1, _bottom = (float(v) for v in line.bbox)
            c0 = _doc_col_start(x0, page_w)
            c1 = _doc_col_end(x1, page_w)
            c0 = max(c0, last_end + 1)
            if c0 > DOC_GRID_COLS:
                continue
            c1 = min(DOC_GRID_COLS, max(c0, c1))
            cell = ws.cell(row=excel_row, column=c0)
            rich_runs = (
                line.runs
                if getattr(block, "ocr_line", False) and line.runs and len(line.runs) > 1
                else []
            )
            if rich_runs:
                blocks = _doc_rich_blocks(rich_runs, line, block)
                cell.value = CellRichText(blocks) if blocks else text
            else:
                cell.value = text
            if c1 > c0:
                ws.merge_cells(
                    start_row=excel_row,
                    start_column=c0,
                    end_row=excel_row,
                    end_column=c1,
                )
            font_name = line.font_name or block.font_name or "Arial"
            size = _doc_font_size(line.font_size or block.font_size, 10.0)
            font_kwargs = {
                "name": font_name,
                "size": size,
                "bold": bool(line.bold or block.bold),
                "italic": bool(line.italic or block.italic),
                "color": _doc_font_color(line.color or block.color),
            }
            cell.font = Font(**font_kwargs)
            cell.alignment = Alignment(
                horizontal=_doc_line_horizontal(block, line, page_w),
                vertical="center",
                wrap_text=True,
            )
            fill = _hex6(block.background)
            if fill:
                cell.fill = PatternFill("solid", fgColor=fill)
            last_end = c1
        state["row"] += 1
        state["y"] += height


def _doc_table_boundaries(table: Table, page_w: float, n_cols: int) -> list[int]:
    edges = [float(v) for v in table.col_edges] if len(table.col_edges) == n_cols + 1 else []
    if not edges or any(edges[i + 1] <= edges[i] for i in range(n_cols)):
        bbox = table.bbox or (0.0, 0.0, page_w, 1.0)
        edges = [float(bbox[0]) + (float(bbox[2]) - float(bbox[0])) * i / n_cols for i in range(n_cols + 1)]
    boundaries: list[int] = []
    for index, edge in enumerate(edges):
        target = round(edge / max(page_w, 1.0) * DOC_GRID_COLS)
        if index == 0:
            col = max(0, min(DOC_GRID_COLS - n_cols, target))
        else:
            col = max(boundaries[-1] + 1, target)
            col = min(DOC_GRID_COLS - (n_cols - index), col)
        boundaries.append(col)
    return boundaries


def _doc_write_table(ws, state: dict, table: Table, page_w: float) -> None:
    rows = table.normalized()
    n_rows = len(rows)
    n_cols = max(1, max((len(row) for row in rows), default=0))
    if not n_rows:
        return
    meta = table.cell_grid()
    native_meta = bool(meta)
    meta = (
        [list(row[:n_cols]) + [None] * max(0, n_cols - len(row)) for row in meta]
        if native_meta
        else []
    )
    bbox = table.bbox or (0.0, 0.0, page_w, 1.0)
    table_top = float(bbox[1])
    _doc_align_y(ws, state, table_top)
    start_y = state["y"]
    row_base = state["row"]
    boundaries = _doc_table_boundaries(table, page_w, n_cols)
    row_edges = [float(v) for v in table.row_edges] if len(table.row_edges) == n_rows + 1 else []
    if not row_edges or any(row_edges[i + 1] <= row_edges[i] for i in range(n_rows)):
        row_edges = [
            float(bbox[1]) + (float(bbox[3]) - float(bbox[1])) * i / n_rows for i in range(n_rows + 1)
        ]
    heights = [max(1.0, row_edges[r + 1] - row_edges[r]) for r in range(n_rows)]
    for r, height in enumerate(heights):
        ws.row_dimensions[row_base + r].height = round(height, 2)

    border_color = _hex6(table.border_color, "000000" if native_meta else "")
    side = _border_side(border_color, float(table.border_width or 0.5)) if border_color else None
    border = Border(left=side, right=side, top=side, bottom=side) if side else None
    cell_grid: list[list[TableCell | None]] = []
    if native_meta:
        cell_grid = meta
    else:
        cell_grid = [
            [TableCell(text=rows[r][c] if c < len(rows[r]) else "") for c in range(n_cols)]
            for r in range(n_rows)
        ]

    owner: list[list[tuple[int, int]]] = [[(r, c) for c in range(n_cols)] for r in range(n_rows)]
    for r in range(n_rows):
        for c in range(n_cols):
            info = cell_grid[r][c]
            if info is None:
                continue
            rs = max(1, int(info.rowspan or 1))
            cs = max(1, int(info.colspan or 1))
            for rr in range(r, min(n_rows, r + rs)):
                for cc in range(c, min(n_cols, c + cs)):
                    owner[rr][cc] = (r, c)

    for r in range(n_rows):
        for c in range(n_cols):
            if owner[r][c] != (r, c):
                continue
            info = cell_grid[r][c]
            if info is None:
                info = TableCell(text=rows[r][c] if c < len(rows[r]) else "")
            rs = max(1, int(info.rowspan or 1))
            cs = max(1, int(info.colspan or 1))
            end_r = min(n_rows - 1, r + rs - 1)
            end_c = min(n_cols - 1, c + cs - 1)
            x_start = boundaries[c] + 1
            x_end = boundaries[end_c + 1]
            raw = _metadata_cell_text(info, rows[r][c] if c < len(rows[r]) else "")
            excel_row = row_base + r
            cell = ws.cell(row=excel_row, column=x_start)
            if raw:
                cell.value = raw
            if end_r > r or x_end > x_start:
                ws.merge_cells(
                    start_row=excel_row,
                    start_column=x_start,
                    end_row=row_base + end_r,
                    end_column=x_end,
                )
            horizontal = info.align if info.align in ("left", "center", "right") else "center"
            if not native_meta and r == 0:
                horizontal = "center"
            size = _doc_font_size(info.font_size, 9.0)
            bold = bool(info.bold or (not native_meta and r == 0))
            color = _doc_font_color(info.color if info.color else ("#FFFFFF" if not native_meta and r == 0 else ""))
            font_name = info.font_name or "Arial"
            for rr in range(r, end_r + 1):
                for cc in range(boundaries[c] + 1, boundaries[end_c + 1] + 1):
                    target = ws.cell(row=row_base + rr, column=cc)
                    if border is not None:
                        target.border = border
                    fill = _hex6(info.fill)
                    if not native_meta and r == 0:
                        fill = "1F2937"
                    if fill:
                        target.fill = PatternFill("solid", fgColor=fill)
                    if rr == r and cc == boundaries[c] + 1:
                        target.font = Font(
                            name=font_name,
                            size=size,
                            bold=bold,
                            italic=bool(info.italic),
                            color=color,
                        )
                        target.alignment = Alignment(
                            horizontal=horizontal,
                            vertical="center",
                            wrap_text=True,
                        )
    state["row"] = row_base + n_rows
    state["y"] = start_y + sum(heights)


def _doc_write_image(ws, state: dict, block: Block, page_w: float) -> None:
    image = block.image
    if image is None or not image.data:
        return
    bbox = block.bbox
    y0 = float(bbox[1])
    _doc_align_y(ws, state, y0)
    row = state["row"]
    height = max(8.0, float(bbox[3]) - y0)
    width = max(8.0, float(bbox[2]) - float(bbox[0]))
    ws.row_dimensions[row].height = round(min(height, 409.0), 2)
    c0 = _doc_col_start(float(bbox[0]), page_w)
    try:
        picture = XLImage(BytesIO(image.data))
        picture.width = max(8, round(width * PX_PER_PT))
        picture.height = max(8, round(height * PX_PER_PT))
        ws.add_image(picture, f"{get_column_letter(c0)}{row}")
    except Exception:
        pass
    state["row"] += 1
    state["y"] += min(height, 409.0)


def _write_document_sheet(ws, doc: Document) -> None:
    pages = [page for page in doc.pages if page.width > 0 and page.height > 0] or list(doc.pages)
    if not pages:
        return
    page_w_grid = max(float(page.width) for page in pages)
    col_pt = page_w_grid / DOC_GRID_COLS
    col_width = _pt_to_column_width(col_pt)
    for c in range(1, DOC_GRID_COLS + 1):
        ws.column_dimensions[get_column_letter(c)].width = col_width

    state = {"row": 1, "y": 0.0}
    for page_index, page in enumerate(pages):
        if page_index > 0:
            ws.row_breaks.append(Break(id=max(1, state["row"] - 1)))
        page_w = float(page.width) or page_w_grid
        state["y"] = 0.0
        blocks = list(page.blocks)
        if any(getattr(block, "ocr_line", False) for block in blocks):
            # Use the same paragraph/bullet grouping as editable flow DOCX so
            # the print sheet reads as text, not as scattered OCR fragments.
            from .docx import _prepare_flow_blocks

            blocks = _prepare_flow_blocks(page, max(72.0, page_w * 0.82))
        pending: list[tuple[Block, TextLine, str]] = []

        def flush(page_w: float = page_w) -> None:
            nonlocal pending
            if pending:
                _doc_write_text_rows(ws, state, pending, page_w)
                pending = []

        for block in blocks:
            if block.kind == "table" and block.table and block.table.rows:
                flush()
                _doc_write_table(ws, state, block.table, page_w)
            elif block.kind == "image" and block.image and block.image.data:
                flush()
                _doc_write_image(ws, state, block, page_w)
            else:
                pending.extend(_doc_collect_items([block]))
        flush()
        if page.furniture:
            _doc_write_text_rows(ws, state, _doc_collect_items(page.furniture), page_w)

    ws.sheet_view.showGridLines = False
    ws.freeze_panes = None
    landscape = any(float(page.width) > float(page.height) for page in pages)
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_margins = PageMargins(left=0.1, right=0.1, top=0.1, bottom=0.1, header=0, footer=0)
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_options.horizontalCentered = True
    last_row = max(1, state["row"] - 1)
    ws.print_area = f"A1:{get_column_letter(DOC_GRID_COLS)}{last_row}"


def render_xlsx(doc: Document, out_path: str) -> str:
    wb = Workbook()
    # The printable whole-document sheet is first; tables follow; Index is
    # reference data at the end.
    document_ws = wb.active
    document_ws.title = "Документ"
    _write_document_sheet(document_ws, doc)

    index_rows: list[list[object]] = [["Page", "Block", "Type", "Text / Table size"]]
    table_no = 0
    for page in doc.pages:
        for bi, block in enumerate(page.blocks, start=1):
            label = ""
            if block.kind == "table" and block.table and block.table.rows:
                table_no += 1
                ws = wb.create_sheet(_safe_title(f"P{page.number}_T{table_no}"))
                table = block.table
                _write_table_sheet(ws, table)
                if page.width >= page.height:
                    ws.page_setup.orientation = "landscape"
                else:
                    ws.page_setup.orientation = "portrait"
                label = f"{len(table.rows)}x{table.n_cols} table"
            elif block.kind == "image" and block.image:
                label = f"image {block.image.width}x{block.image.height}"
            else:
                label = sanitize_text(block.text or "")[:120]
            index_rows.append([page.number, bi, block.kind, label])

    index = wb.create_sheet("Index")
    for row in index_rows:
        index.append(row)
    for cell in index[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
    for c, width in zip("ABCD", (8, 8, 14, 90), strict=False):
        index.column_dimensions[c].width = width
    for row in index.iter_rows(min_row=2, max_col=4):
        row[3].alignment = Alignment(wrap_text=False, vertical="top")
    index.freeze_panes = "A2"
    wb.active = 0

    wb.save(out_path)
    return out_path
