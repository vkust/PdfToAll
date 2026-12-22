"""Markdown renderer: Document model -> .md (UTF-8, CommonMark/GFM + HTML).

Keeps the document structure and visual formatting where Markdown can express
it: ATX headings, paragraphs, bullet/ordered/numbered lists, inline bold,
italic, underline, colour, monospace code, base64-embedded images (so a single
.md file stays self-contained), pipe tables for simple grids and HTML tables
with rowspan/colspan/fills for complex PDF tables. Centred/right-aligned
headings and short paragraphs use inline HTML alignment; page breaks between
PDF pages are emitted as print page-break divs.
"""

from __future__ import annotations

import base64
import re
from dataclasses import replace
from pathlib import Path

from ..model import Block, Document, Table, TableCell, TextRun, cell_visual_lines, sanitize_text
from .docx import _prepare_flow_blocks

_TOC_LEADER_RE = re.compile(r"(?::{2,}|\.{4,}|(?:\.\s*){4,})")
_MONO_FONT_RE = re.compile(r"(?i)(courier|consolas|monaco|menlo|mono|code|fixed)")
_MARKER_TEXT_RE = re.compile(r"^(\s*)([•●○◦▪▫■□❖◆◇·➢➤])\s*")
_MARKER_LETTER_RE = re.compile(r"^[A-Za-z\u0410-\u044f]\)$|^[A-Za-z\u0410-\u044f]\.$")
_MARKER_DIGIT_RE = re.compile(r"^\d+[.)]$")
_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}


def _hex(color: str) -> str:
    value = (color or "").strip().lstrip("#").upper()
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return f"#{value}"
    return ""


def _visible_color(color: str, *, on_fill: bool = False) -> str:
    value = _hex(color)
    if not value:
        return ""
    r, g, b = (int(value[i : i + 2], 16) for i in (1, 3, 5))
    if max(r, g, b) < 0x38:  # black / near-black (#121212 etc.) is default text
        return ""
    if not on_fill and min(r, g, b) > 0xE6:  # white text only makes sense on a fill
        return ""
    return value


def _effective_fill(fill: str) -> str:
    value = _hex(fill)
    return "" if value in ("", "#FFFFFF") else value


def _escape_md(text: str, *, table: bool = False) -> str:
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    escaped = re.sub(r"([\\`*_\[\]<>~])", r"\\\1", text)
    if table:
        escaped = escaped.replace("|", "\\|")
    return escaped


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\t", " ")
    )


def _normalize_run(run: TextRun, block: Block, *, line=None, cell: TableCell | None = None) -> TextRun:
    base = line if line is not None else cell
    text = sanitize_text(run.text or "")
    font_name = run.font_name or (getattr(base, "font_name", "") if base else "") or block.font_name
    font_size = (
        run.font_size
        or (getattr(base, "font_size", 0.0) if base else 0.0)
        or block.font_size
    )
    bold = bool(run.bold or (getattr(base, "bold", False) if base else False) or block.bold)
    italic = bool(run.italic or (getattr(base, "italic", False) if base else False) or block.italic)
    underline = bool(run.underline)
    color = run.color or (getattr(base, "color", "") if base else "") or block.color
    return TextRun(
        text=text,
        font_name=font_name,
        font_size=font_size,
        bold=bold,
        italic=italic,
        underline=underline,
        color=color,
    )


def _line_runs(line, block: Block) -> list[TextRun]:
    if line.runs:
        return [_normalize_run(run, block, line=line) for run in line.runs if sanitize_text(run.text or "")]
    return [_normalize_run(TextRun(text=line.text), block, line=line)]


def _strip_leading_marker(runs: list[TextRun], marker: str) -> list[TextRun]:
    if not runs:
        return runs
    marker = (marker or "").strip()
    first_index = next((i for i, run in enumerate(runs) if run.text), None)
    if first_index is None:
        return runs
    first = runs[first_index]
    text = first.text
    leading = text[: len(text) - len(text.lstrip())]
    stripped = text.lstrip()
    consumed = False
    if marker and stripped.startswith(marker):
        rest = stripped[len(marker) :].lstrip(" \t\u00a0")
        consumed = True
        text = leading + rest
    elif marker and _MARKER_TEXT_RE.match(stripped):
        # Glyph variance (● vs •, ZapfDingbats vs text bullet).
        text = _MARKER_TEXT_RE.sub(leading, stripped, count=1)
        consumed = True
    elif (
        marker
        and (_MARKER_DIGIT_RE.match(marker) or _MARKER_LETTER_RE.match(marker))
        and re.match(rf"^{re.escape(marker)}\s+", stripped)
    ):
        rest = re.sub(rf"^{re.escape(marker)}\s+", "", stripped, count=1)
        text = leading + rest
        consumed = True
    if consumed:
        new_runs = list(runs)
        if text:
            new_runs[first_index] = TextRun(
                text=text,
                font_name=first.font_name,
                font_size=first.font_size,
                bold=first.bold,
                italic=first.italic,
                underline=first.underline,
                color=first.color,
            )
        else:
            new_runs.pop(first_index)
        return new_runs
    return runs


def _merge_runs(runs: list[TextRun]) -> list[TextRun]:
    merged: list[TextRun] = []
    for run in runs:
        if not run.text:
            continue
        if merged:
            prev = merged[-1]
            if (
                prev.bold == run.bold
                and prev.italic == run.italic
                and prev.underline == run.underline
                and prev.color == run.color
                and prev.font_name == run.font_name
            ):
                merged[-1] = replace(prev, text=prev.text + run.text)
                continue
        merged.append(run)
    return merged


def _split_newlines(runs: list[TextRun]) -> list[list[TextRun]]:
    groups: list[list[TextRun]] = [[]]
    for run in runs:
        parts = (run.text or "").split("\n")
        for index, part in enumerate(parts):
            if index:
                groups.append([])
            if part:
                groups[-1].append(replace(run, text=part))
    return [group for group in groups if group]


def _block_line_groups(block: Block) -> list[list[TextRun]]:
    if block.runs:
        base = [_normalize_run(run, block) for run in block.runs if sanitize_text(run.text or "")]
        groups = _split_newlines(base)
    elif block.lines:
        groups = []
        for line in block.lines:
            if sanitize_text(line.text or "").strip() or line.runs:
                groups.append(_line_runs(line, block))
    else:
        base = [_normalize_run(TextRun(text=block.text), block)]
        groups = _split_newlines(base)
    if block.kind in ("bullet", "heading") and groups:
        groups[0] = _strip_leading_marker(
            groups[0],
            block.marker or "",
        )
    return [_merge_runs(group) for group in groups if group]


def _block_runs(block: Block) -> list[TextRun]:
    groups = _block_line_groups(block)
    runs: list[TextRun] = []
    previous_group: list[TextRun] = []
    for index, group in enumerate(groups):
        if index and previous_group:
            previous_text = "".join(run.text for run in previous_group)
            if not previous_text.rstrip().endswith(("-", "\u00ad")):
                style = previous_group[-1]
                runs.append(
                    TextRun(
                        text=" ",
                        font_name=style.font_name,
                        font_size=style.font_size,
                        bold=style.bold,
                        italic=style.italic,
                        color=style.color,
                    )
                )
        runs.extend(group)
        previous_group = group
    return _merge_runs(runs)


def _wrap_emphasis(
    text: str, run: TextRun, *, suppress_bold: bool = False, table: bool = False
) -> str:
    if not text:
        return ""
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    core = text.strip()
    if not core:
        return leading + trailing
    color = _visible_color(run.color)
    bold = run.bold and not suppress_bold
    italic = run.italic
    if _MONO_FONT_RE.search(run.font_name or ""):
        ticks = "``" if "`" in core else "`"
        inner = f"{ticks}{core}{ticks}"
        if bold:
            inner = f"<strong>{inner}</strong>"
        if italic:
            inner = f"<em>{inner}</em>"
    else:
        inner = _escape_md(core, table=table)
        if bold and italic:
            inner = f"***{inner}***"
        elif bold:
            inner = f"**{inner}**"
        elif italic:
            inner = f"*{inner}*"
    if run.underline:
        inner = f"<u>{inner}</u>"
    if color:
        inner = f'<span style="color:{color}">{inner}</span>'
    return leading + inner + trailing


def _inline_md(runs: list[TextRun], *, suppress_bold: bool = False, table: bool = False) -> str:
    parts: list[str] = []
    for run in runs:
        text = sanitize_text(run.text or "")
        if text:
            parts.append(_wrap_emphasis(text, run, suppress_bold=suppress_bold, table=table))
    return "".join(parts)


def _html_run(run: TextRun, *, suppress_bold: bool = False, on_fill: bool = False) -> str:
    text = _escape_html(sanitize_text(run.text or ""))
    if not text:
        return ""
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    core = text.strip()
    if not core:
        return leading + trailing
    if _MONO_FONT_RE.search(run.font_name or ""):
        core = f"<code>{core}</code>"
    if run.underline:
        core = f"<u>{core}</u>"
    color = _visible_color(run.color, on_fill=on_fill)
    if color:
        core = f'<span style="color:{color}">{core}</span>'
    if run.italic:
        core = f"<em>{core}</em>"
    if run.bold and not suppress_bold:
        core = f"<strong>{core}</strong>"
    return leading + core + trailing


def _inline_html(runs: list[TextRun], *, suppress_bold: bool = False, on_fill: bool = False) -> str:
    return "".join(_html_run(run, suppress_bold=suppress_bold, on_fill=on_fill) for run in runs)


def _escape_line_start(text: str) -> str:
    if not text:
        return text
    text = re.sub(r"^(\s*)([#>+-])(?=\s|$)", r"\1\\\2", text)
    text = re.sub(r"^(\s*)(\d+)([.)])(?=\s|$)", r"\1\2\\\3", text)
    return text


def _toc_line_runs(block: Block) -> list[list[TextRun]] | None:
    groups = _block_line_groups(block)
    if len(groups) < 2:
        return None
    texts = ["".join(run.text for run in group) for group in groups]
    if not any(_TOC_LEADER_RE.search(text) for text in texts):
        return None
    return groups


def _heading_markdown(block: Block) -> str:
    groups = _block_line_groups(block)
    if not groups:
        return ""
    level = max(1, min(6, block.level or 1))
    align = block.align if block.align in ("center", "right") else ""
    if align:
        if len(groups) > 1:
            inner = "<br>".join(_inline_html(group, suppress_bold=True) for group in groups)
        else:
            inner = _inline_html(groups[0], suppress_bold=True)
        return f'<h{level} align="{align}">{inner}</h{level}>'
    runs = _block_runs(block)
    text = _inline_md(runs, suppress_bold=True)
    return f"{'#' * level} {text}".strip()


def _paragraph_markdown(block: Block) -> str:
    toc = _toc_line_runs(block)
    if toc:
        lines = [_inline_md(runs) for runs in toc]
        return "  \n".join(lines)
    align = block.align if block.align in ("center", "right") else ""
    if align:
        groups = _block_line_groups(block)
        if not groups:
            return ""
        inner = (
            "<br>".join(_inline_html(group) for group in groups)
            if len(groups) > 1
            else _inline_html(groups[0])
        )
        return f'<p align="{align}">{inner}</p>'
    runs = _block_runs(block)
    if not runs:
        return ""
    return _escape_line_start(_inline_md(runs))


def _caption_markdown(block: Block) -> str:
    groups = _block_line_groups(block)
    if not groups:
        return ""
    runs = _block_runs(block)
    align = block.align if block.align in ("center", "right") else ""
    if align:
        inner = "<br>".join(_inline_html(group) for group in groups)
        return f'<p align="{align}">{inner}</p>'
    text = _inline_md(runs)
    if not block.italic and not any(run.italic for run in runs):
        text = f"*{text}*"
    return text


def _list_markdown(block: Block) -> tuple[str, str]:
    runs = _block_runs(block)
    content = _inline_md(runs)
    marker = (block.marker or "").strip()
    if not content and not marker:
        return "", ""
    if _MARKER_DIGIT_RE.match(marker):
        return f"{marker} {content}".rstrip(), "ordered"
    if _MARKER_LETTER_RE.match(marker):
        # Markdown has no lettered lists; keep the original marker visible.
        return f"{marker} {content}".rstrip(), "lettered"
    return f"- {content}".rstrip(), "bullet"


def _cell_lines(cell: TableCell | None, fallback: str) -> list[list[TextRun]]:
    if cell is not None:
        lines = cell_visual_lines(cell)
        if not lines and fallback:
            lines = [[TextRun(text=fallback, bold=cell.bold, italic=cell.italic, color=cell.color, font_name=cell.font_name)]]
        if lines:
            normalized = []
            for line in lines:
                normalized.append(
                    [
                        _normalize_run(run, Block(kind="paragraph"), cell=cell)
                        for run in line
                        if sanitize_text(run.text or "")
                    ]
                )
            return normalized
    text = sanitize_text(fallback or "")
    if not text:
        return [[]]
    return [[TextRun(text=part)] for part in text.split("\n")]


def _cell_is_header(cell: TableCell | None) -> bool:
    if cell is None:
        return False
    return bool(cell.bold) or bool(_effective_fill(cell.fill))


def _cell_has_spans(cell: TableCell | None) -> bool:
    return bool(cell and ((cell.rowspan or 1) > 1 or (cell.colspan or 1) > 1))


def _table_needs_html(table: Table) -> bool:
    grid = table.cell_grid()
    if not grid:
        return False
    for row in grid:
        for cell in row:
            if cell is None:
                continue
            if _cell_has_spans(cell) or _effective_fill(cell.fill):
                return True
    return False


def _table_column_aligns(table: Table, cols: int) -> list[str]:
    grid = table.cell_grid()
    aligns: list[str] = []
    for c in range(cols):
        votes: dict[str, int] = {}
        if grid:
            for row in grid:
                cell = row[c] if c < len(row) else None
                if cell and cell.align in ("left", "center", "right"):
                    votes[cell.align] = votes.get(cell.align, 0) + 1
        if votes:
            aligns.append(max(votes, key=votes.__getitem__))
        else:
            aligns.append("left")
    return aligns


def _pipe_table(table: Table) -> str:
    rows = table.normalized()
    if not rows:
        return ""
    cols = len(rows[0])
    grid = table.cell_grid()

    def cell_md(r: int, c: int) -> str:
        cell = grid[r][c] if grid and r < len(grid) and c < len(grid[r]) else None
        fallback = rows[r][c] if c < len(rows[r]) else ""
        lines = _cell_lines(cell, fallback)
        parts = [
            _inline_md(line, table=True, suppress_bold=(r == 0 and _cell_is_header(cell)))
            for line in lines
        ]
        return "<br>".join(parts)

    aligns = _table_column_aligns(table, cols)
    header = [cell_md(0, c) for c in range(cols)]
    separators: list[str] = []
    for align in aligns:
        if align == "center":
            separators.append(":---:")
        elif align == "right":
            separators.append("---:")
        else:
            separators.append("---")
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separators) + " |",
    ]
    for r in range(1, len(rows)):
        lines.append("| " + " | ".join(cell_md(r, c) for c in range(cols)) + " |")
    return "\n".join(lines)


def _html_cell(cell: TableCell | None, fallback: str, *, header: bool, on_fill: bool) -> str:
    tag = "th" if header else "td"
    attrs: list[str] = []
    align = cell.align if cell and cell.align in ("left", "center", "right") else ""
    if align:
        attrs.append(f'align="{align}"')
    if cell is not None:
        if (cell.colspan or 1) > 1:
            attrs.append(f'colspan="{int(cell.colspan)}"')
        if (cell.rowspan or 1) > 1:
            attrs.append(f'rowspan="{int(cell.rowspan)}"')
        fill = _effective_fill(cell.fill) if cell.fill else ""
        if fill:
            attrs.append(f'style="background-color:{fill}"')
    lines = _cell_lines(cell, fallback)
    parts: list[str] = []
    for line in lines:
        # Runs may carry the source text colour; keep white text readable on fills.
        html_runs: list[str] = []
        for run in line:
            color = run.color
            if run.color in ("", "#000000") and cell is not None and cell.color:
                color = cell.color
            if color:
                run = TextRun(
                    text=run.text,
                    font_name=run.font_name,
                    font_size=run.font_size,
                    bold=run.bold,
                    italic=run.italic,
                    underline=run.underline,
                    color=color,
                )
            html_runs.append(_html_run(run, suppress_bold=header, on_fill=on_fill))
        parts.append("".join(html_runs))
    inner = "<br>".join(parts)
    if not inner:
        inner = "&nbsp;"
    attr_text = (" " + " ".join(attrs)) if attrs else ""
    return f"<{tag}{attr_text}>{inner}</{tag}>"


def _html_table(table: Table) -> str:
    rows = table.normalized()
    if not rows:
        return ""
    cols = len(rows[0])
    grid = table.cell_grid()
    covered: set[tuple[int, int]] = set()
    if grid:
        for r, row in enumerate(grid):
            for c, cell in enumerate(row):
                if not cell:
                    continue
                rs = max(1, int(cell.rowspan or 1))
                cs = max(1, int(cell.colspan or 1))
                for rr in range(r, min(len(rows), r + rs)):
                    for cc in range(c, min(cols, c + cs)):
                        if (rr, cc) != (r, c):
                            covered.add((rr, cc))
    first_row = grid[0] if grid else []
    header = bool(first_row and any(_cell_is_header(cell) for cell in first_row if cell))

    def row_html(r: int) -> str:
        row_cells: list[str] = []
        for c in range(cols):
            cell = grid[r][c] if grid and r < len(grid) and c < len(grid[r]) else None
            if cell is None and (r, c) in covered:
                continue
            fallback = rows[r][c] if c < len(rows[r]) else ""
            is_header = header and r == 0
            row_cells.append(
                _html_cell(
                    cell,
                    fallback,
                    header=is_header,
                    on_fill=bool(cell and _effective_fill(cell.fill)),
                )
            )
        return "<tr>" + "".join(row_cells) + "</tr>"

    lines = ['<table border="1" cellspacing="0" cellpadding="4" style="border-collapse: collapse;">']
    if table.col_edges and len(table.col_edges) == cols + 1:
        total = max(float(table.col_edges[-1]) - float(table.col_edges[0]), 1.0)
        widths = []
        for c in range(cols):
            width = (float(table.col_edges[c + 1]) - float(table.col_edges[c])) / total * 100.0
            widths.append(f'<col style="width: {width:.1f}%;">')
        lines.append("<colgroup>" + "".join(widths) + "</colgroup>")
    if header:
        lines.append("<thead>")
        lines.append(row_html(0))
        lines.append("</thead>")
        if len(rows) > 1:
            lines.append("<tbody>")
            for r in range(1, len(rows)):
                lines.append(row_html(r))
            lines.append("</tbody>")
    else:
        for r in range(len(rows)):
            lines.append(row_html(r))
    lines.append("</table>")
    return "\n".join(lines)


def _table_markdown(table: Table | None) -> str:
    if table is None or not table.rows:
        return ""
    if _table_needs_html(table):
        return _html_table(table)
    return _pipe_table(table)


def _image_markdown(block: Block, index: int) -> str:
    image = block.image
    if image is None or not image.data:
        return ""
    ext = (image.ext or "png").lower().lstrip(".")
    mime = _MIME_BY_EXT.get(ext, f"image/{ext}")
    encoded = base64.b64encode(image.data).decode("ascii")
    alt = "image" if index <= 0 else f"image {index}"
    return f"![{alt}](data:{mime};base64,{encoded})"


def _render_page(page, image_counter: list[int]) -> str:
    blocks = page.blocks
    try:
        blocks = _prepare_flow_blocks(page, max(72.0, float(page.width or 595.0) * 0.82))
    except Exception:
        blocks = page.blocks
    chunks: list[str] = []
    previous_kind = ""
    for block in blocks:
        kind = block.kind
        markdown = ""
        list_kind = ""
        if kind == "heading":
            markdown = _heading_markdown(block)
        elif kind == "bullet":
            markdown, list_kind = _list_markdown(block)
            kind = list_kind or kind
        elif kind == "caption":
            markdown = _caption_markdown(block)
        elif kind == "paragraph":
            markdown = _paragraph_markdown(block)
        elif kind == "table":
            markdown = _table_markdown(block.table)
        elif kind == "image":
            image_counter[0] += 1
            markdown = _image_markdown(block, image_counter[0])
        elif block.text and kind != "footer":
            runs = _block_runs(block)
            markdown = _inline_md(runs) if runs else ""
        if not markdown.strip():
            continue
        if chunks:
            if previous_kind in ("bullet", "ordered") and kind == previous_kind:
                chunks.append(("\n" if previous_kind in ("bullet", "ordered") else "  \n") + markdown)
            elif previous_kind == "lettered" and kind == "lettered":
                chunks.append("  \n" + markdown)
            else:
                chunks.append("\n\n" + markdown)
        else:
            chunks.append(markdown)
        previous_kind = kind
    return "".join(chunks)


def render_markdown(doc: Document, out_path: str) -> str:
    """Write a self-contained UTF-8 Markdown document and return its path."""
    pages = list(doc.pages)
    image_counter = [0]
    page_texts = [_render_page(page, image_counter) for page in pages]
    parts: list[str] = []
    for page_text in page_texts:
        if not page_text.strip():
            continue
        if parts:
            parts.append('<div class="md-page-break" style="page-break-after: always;"></div>')
        parts.append(page_text)
    body = "\n\n".join(parts)
    output = body.rstrip() + ("\n" if body else "")
    Path(out_path).write_text(output, encoding="utf-8")
    return out_path
