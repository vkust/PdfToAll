"""XLSX renderer: Document model -> .xlsx (openpyxl, MIT).

One worksheet per detected table (plus an index sheet). Native table metadata
(column/row edges, merged cells, fonts, alignment, borders, fills) is mapped
onto Excel styles so the sheet keeps the source table's look while remaining
editable; engines without metadata get a readable header-styled fallback.
"""

from __future__ import annotations

import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from ..model import Document, Table, TableCell, cell_visual_lines, sanitize_text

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
    """Excel column width (chars) equivalent to a PDF width in points."""
    pixels = max(1.0, points * PX_PER_PT)
    # Excel: pixel width = width_chars * 7 + 5 (Calibri 11 default).
    return round(max(0.7, (pixels - 5.0) / 7.0), 2)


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
                    cell.alignment = Alignment(
                        horizontal=horizontal,
                        vertical="center",
                        wrap_text=True,
                    )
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


def render_xlsx(doc: Document, out_path: str) -> str:
    wb = Workbook()
    index = wb.active
    index.title = "Index"
    index.append(["Page", "Block", "Type", "Text / Table size"])
    for cell in index[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT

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
            index.append([page.number, bi, block.kind, label])

    for c, width in zip("ABCD", (8, 8, 14, 90), strict=False):
        index.column_dimensions[c].width = width
    for row in index.iter_rows(min_row=2, max_col=4):
        row[3].alignment = Alignment(wrap_text=False, vertical="top")
    index.freeze_panes = "A2"

    wb.save(out_path)
    return out_path
