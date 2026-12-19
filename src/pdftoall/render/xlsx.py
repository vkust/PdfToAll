"""XLSX renderer: Document model -> .xlsx (openpyxl, MIT).

One worksheet per detected table (plus an index sheet), so numeric data stays
usable for further work instead of being flattened into text.
"""

from __future__ import annotations

import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..model import Document, sanitize_text

HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(color="FFFFFF", bold=True)
_NUMBER_RE = re.compile(r"^[+-]?(?:\d[\d.,]*|[.,]\d+)$")
_SPACES_RE = re.compile(r"[\s\u00a0\u2009\u202f]+")
DECIMAL_FORMAT = "#,##0.##"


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
                normalized = table.normalized()
                for row in normalized:
                    parsed = [_parse_number(c) for c in row]
                    ws.append([value for value, _ in parsed])
                    for column, (_, number_format) in enumerate(parsed, start=1):
                        if number_format is not None:
                            ws.cell(row=ws.max_row, column=column).number_format = number_format
                meta = table.cell_grid()
                for r, row in enumerate(normalized, start=1):
                    for c in range(1, len(row) + 1):
                        cell = ws.cell(row=r, column=c)
                        info = meta[r - 1][c - 1] if meta and r - 1 < len(meta) and c - 1 < len(meta[r - 1]) else None
                        if info is not None:
                            if info.fill:
                                cell.fill = PatternFill("solid", fgColor=info.fill.lstrip("#").upper())
                            elif r == 1:
                                cell.fill = HEADER_FILL
                            if info.font_size or info.font_name or info.bold or info.italic or info.color:
                                cell.font = Font(
                                    name=info.font_name or None,
                                    size=info.font_size or None,
                                    bold=info.bold or (r == 1 and not info.font_size),
                                    italic=info.italic,
                                    color=(info.color or "").lstrip("#").upper() or None,
                                )
                            elif r == 1:
                                cell.font = HEADER_FONT
                            if info.align in ("left", "center", "right"):
                                cell.alignment = Alignment(horizontal=info.align, vertical="center", wrap_text=False)
                        elif r == 1:
                            cell.fill, cell.font = HEADER_FILL, HEADER_FONT
                for c in range(1, ws.max_column + 1):
                    width = max((len(str(ws.cell(row=r, column=c).value or "")) for r in range(1, ws.max_row + 1)), default=8)
                    ws.column_dimensions[get_column_letter(c)].width = min(max(width + 2, 10), 60)
                ws.freeze_panes = "A2"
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
