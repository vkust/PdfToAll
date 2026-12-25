"""Native PDF ingest: pdfplumber -> Document model.

MIT-only dependency chain (pdfplumber -> pdfminer.six), no PyMuPDF, so the
default path stays safe for a commercial closed-source product.

Heuristics, deliberately simple and explainable:
  * words -> lines (same top, +/- tolerance)
  * lines -> blocks (small vertical gap, similar font size)
  * font size >= 1.18x body size, or bold short line  -> heading
  * leading bullet glyph / "- " / "1."                -> bullet
  * page.find_tables()                                 -> table blocks
"""

from __future__ import annotations

import io
import logging
import math
import re
import statistics
from dataclasses import dataclass, field, replace

import pdfplumber

from .model import (
    Block,
    Document,
    ImageAsset,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
    cell_visual_lines,
    sanitize_text,
)

BULLET_PREFIXES = ("•", "·", "●", "▪", "-", "*", "\u2014", "\u2013")
DASH_MARKERS = ("-", "\u2013", "\u2014")
# ZapfDingbats/Symbol bullets render as ordinary letters ("l", "n", "u") in the
# text layer; pdfplumber reports them as their own short line.
BULLET_GLYPHS = {"l", "n", "u", "m", "q", "¡", "Ø", "·", "•"}
# ZapfDingbats/Symbol bullet glyphs mapped to real Unicode symbols for Office output.
BULLET_GLYPH_MAP = {"l": "●", "n": "■", "u": "◆", "m": "□", "q": "❖", "¡": "●", "Ø": "◆"}
GAP_FACTOR = 1.55      # vertical gap / font size above which a new block starts
HEADING_RATIO = 1.18
EDGE_BAND = 0.08       # top/bottom page strip where running headers/footers live
NUMBERED_MARKER_RE = re.compile(r"^(\d{1,3}[.)])\s+")
# Require ")" so author initials like "A. B. Surname" are not lettered list items.
LETTERED_MARKER_RE = re.compile(r"^([а-яёa-z][)])\s+", re.IGNORECASE)  # noqa: RUF001
SUBSECTION_RE = re.compile(r"^(\d+(?:\.\d+)+)\.?\s+")
HEADING_ONE_WORDS = {
    "ВВЕДЕНИЕ",
    "ЗАКЛЮЧЕНИЕ",
    "СОДЕРЖАНИЕ",
    "ОГЛАВЛЕНИЕ",
    "БИБЛИОГРАФИЧЕСКИЙ СПИСОК",
    "СПИСОК ЛИТЕРАТУРЫ",
    "ПРИЛОЖЕНИЕ",
}
TOC_LEADER_RE = re.compile(r"(?:…{2,}|\.{4,}|(?:\.\s*){4,})")
TOC_ENTRY_END_RE = re.compile(r"[.…]{2,}[.…\s]*\d+\s*$")
PAGE_NUMBER_RE = re.compile(
    r"^(?:(?:page|стр\.?|страница)\s*)?\d+(?:\s*(?:/|of|из)\s*\d+)?$", re.IGNORECASE
)


def _clean_font_name(name: str) -> str:
    """Map common PDF PostScript font names to familiar Word font families."""
    raw = name.split("+", 1)[-1].strip()
    low = raw.lower()
    if not raw:
        return ""
    if any(token in low for token in ("times", "nimbusrom", "liberationserif", "freeserif", "tinos", "newton")):
        return "Times New Roman"
    if any(
        token in low
        for token in (
            "arial",
            "helvetica",
            "nimbussans",
            "liberationsans",
            "freesans",
            "arimo",
            "franklingothic",
            "sftt",
        )
    ):
        if any(token in low for token in ("narrow", "condensed", "-cn", "blkcn")):
            return "Arial Narrow"
        return "Arial"
    if any(token in low for token in ("segoeui", "segoe ui")):
        return "Segoe UI"
    if any(token in low for token in ("notosans", "noto sans", "opensans", "open sans")):
        return "Arial"
    if any(token in low for token in ("notoserif", "noto serif")):
        return "Times New Roman"
    if any(token in low for token in ("calibri",)):
        return "Calibri"
    if any(token in low for token in ("cambria",)):
        return "Cambria"
    if any(token in low for token in ("georgia",)):
        return "Georgia"
    if any(token in low for token in ("verdana",)):
        return "Verdana"
    if any(token in low for token in ("courier", "nimbusmono", "nimbusmonl", "liberationmono")):
        return "Courier New"
    if low.startswith(("cmsy", "cmmi", "cmr", "cmbx", "cmex", "cmsl", "cmtt")):
        return "Cambria Math"
    return raw.split("-")[0] or raw


def _color_hex(value) -> str:
    """Convert a pdfplumber colour (gray/RGB/CMYK, 0..1) to '#RRGGBB'."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        values = [float(value)]
    elif isinstance(value, (list, tuple)):
        values = [float(v) for v in value if isinstance(v, (int, float))]
    else:
        return ""
    if not values:
        return ""
    if len(values) == 1:
        r = g = b = values[0]
    elif len(values) == 3:
        r, g, b = values
    elif len(values) == 4:
        c, m, y, k = values
        r, g, b = (1 - min(1.0, c + k), 1 - min(1.0, m + k), 1 - min(1.0, y + k))
    else:
        return ""
    if max(r, g, b, 1.0) > 1.5:
        r, g, b = r / 255.0, g / 255.0, b / 255.0
    rgb = tuple(max(0, min(255, round(v * 255))) for v in (r, g, b))
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _is_white_fill_rect(item: dict) -> bool:
    """True for a translucent/opaque pure-white filled rectangle with no stroke.

    Word/Acrobat PDFs often paint invisible white text-line backgrounds and cell
    backdrops as filled rects. pdfplumber mistakes them for table cells and our
    vector-graphics extractor mistakes them for charts; they must be ignored for
    structure detection (they remain harmless in the decoration layer).
    """
    if not item.get("fill") or item.get("stroke"):
        return False
    color = _color_hex(item.get("non_stroking_color"))
    if len(color) != 7 or not color.startswith("#"):
        return False
    return min(int(color[i : i + 2], 16) for i in (1, 3, 5)) >= 245


def _is_bold_font(font: str) -> bool:
    low = font.lower()
    return any(
        token in low
        for token in ("bold", "black", "heavy", "semibold", "demi", "medi", "-bd", "bdit", "blk")
    )


def _is_italic_font(font: str) -> bool:
    low = font.lower()
    return any(token in low for token in ("italic", "oblique", "ital", "-it", "bdit"))


def _dominant(values: list[str]) -> str:
    """Most frequent non-empty value, weighted by occurrences."""
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = counts.get(value, 0) + 1
    return max(counts, key=counts.__getitem__) if counts else ""


@dataclass
class _Line:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    bold: bool
    marker: bool = False
    baseline: float = 0.0
    font_name: str = ""
    italic: bool = False
    color: str = ""
    runs: list[TextRun] = field(default_factory=list)
    marker_bbox: tuple[float, float, float, float] | None = None
    marker_body_bbox: tuple[float, float, float, float] | None = None
    marker_font: str = ""
    marker_size: float = 0.0
    rotation: float = 0.0
    # (token_text, x0, x1) for whitespace-separated tokens of `text`.
    words: list[tuple[str, float, float]] = field(default_factory=list)


def _trim_runs(runs: list[TextRun]) -> tuple[str, list[TextRun], bool, bool, str, bool]:
    """Drop boundary whitespace from runs; return text and aggregate line style."""
    text = "".join(run.text for run in runs).strip()
    if not text:
        return "", [], False, False, "", False
    runs = [TextRun(**{**run.__dict__, "text": run.text}) for run in runs if run.text]
    while runs and not runs[0].text.strip():
        runs.pop(0)
    if runs:
        runs[0].text = runs[0].text.lstrip()
    while runs and not runs[-1].text.strip():
        runs.pop()
    if runs:
        runs[-1].text = runs[-1].text.rstrip()
    runs = [run for run in runs if run.text]
    text = "".join(run.text for run in runs)
    weight_total = max(1, sum(len(run.text) for run in runs))
    font_name = _dominant([run.font_name for run in runs for _ in range(len(run.text))])
    color = _dominant([run.color for run in runs for _ in range(len(run.text))])
    bold = sum(len(run.text) for run in runs if run.bold) > weight_total / 2
    italic = sum(len(run.text) for run in runs if run.italic) > weight_total / 2
    return text, runs, bold, italic, color, font_name


def _char_text(value) -> str:
    """Normalize PDF glyph placeholders we can map to visible Unicode."""
    text = str(value if value is not None else "")
    if text in ("(cid:127)", "\x7f"):
        return "\u2022"
    if text == "\u2217":
        return "*"
    return text


def _has_space_glyph_between(
    prev: dict, ch: dict, space_chars: list[dict]
) -> bool:
    """True when a real PDF space glyph occupies the visual gap prev..ch.

    Some justified lines compress the space so its advance overlaps the next
    glyph; relying on the geometric gap alone then merges two words
    (``предупрежденияоб``). The whitespace glyph itself is the reliable signal.
    """
    if not space_chars:
        return False
    size = min(
        float(prev.get("size", 0.0) or 0.0),
        float(ch.get("size", 0.0) or 0.0),
    ) or 1.0
    tol = max(1.2, size * 0.25)
    mid_y = (
        float(prev.get("top", 0.0))
        + float(prev.get("bottom", 0.0))
        + float(ch.get("top", 0.0))
        + float(ch.get("bottom", 0.0))
    ) / 4.0
    px1 = float(prev.get("x1", 0.0))
    cx0 = float(ch.get("x0", 0.0))
    for sp in space_chars:
        if abs((float(sp["top"]) + float(sp["bottom"])) / 2.0 - mid_y) > max(
            3.0, size * 0.8
        ):
            continue
        sx0, sx1 = float(sp["x0"]), float(sp["x1"])
        if abs(sx0 - px1) <= tol and sx1 <= cx0 + tol:
            return True
    return False


def _line_from_chars(
    row: list[dict], space_chars: list[dict] | None = None
) -> _Line | None:
    row = [c for c in row if str(c.get("text", "")).strip()]
    if not row:
        return None
    row.sort(key=lambda c: c["x0"])
    baseline = statistics.median(
        float(c["bottom"]) - 0.2 * float(c.get("size", 0.0) or 0.0) for c in row
    )
    spaces = space_chars or []
    runs: list[TextRun] = []
    words: list[tuple[str, float, float]] = []
    word_parts: list[str] = []
    word_x0 = word_x1 = 0.0

    def close_word() -> None:
        nonlocal word_parts, word_x0, word_x1
        token = "".join(word_parts)
        if token:
            words.append((token, word_x0, word_x1))
        word_parts = []
        word_x0 = word_x1 = 0.0

    for i, ch in enumerate(row):
        mapped = sanitize_text(_char_text(ch.get("text", "")))
        if not mapped.strip():
            close_word()
            continue
        if i:
            prev = row[i - 1]
            gap = ch["x0"] - prev["x1"]
            needs_space = gap > max(0.8, ch["size"] * 0.16) or _has_space_glyph_between(
                prev, ch, spaces
            )
            if needs_space:
                close_word()
                if runs and not runs[-1].text.endswith(" "):
                    runs[-1].text += " "
        if not word_parts:
            word_x0 = float(ch["x0"])
        word_x1 = float(ch["x1"])
        word_parts.append(mapped)
        raw_font = str(ch.get("fontname", "") or "")
        char_size = float(ch.get("size", 0.0) or 0.0)
        char_baseline = float(ch["bottom"]) - 0.2 * char_size
        rise = baseline - char_baseline
        if abs(rise) < 0.5:
            rise = 0.0
        style = TextRun(
            text=mapped,
            font_name=_clean_font_name(raw_font),
            font_size=round(char_size, 1),
            bold=_is_bold_font(raw_font),
            italic=_is_italic_font(raw_font),
            color=_color_hex(ch.get("non_stroking_color")),
            rise=round(rise, 1) if rise else 0.0,
        )
        if runs and (
            runs[-1].font_name == style.font_name
            and runs[-1].font_size == style.font_size
            and runs[-1].bold == style.bold
            and runs[-1].italic == style.italic
            and runs[-1].color == style.color
            and runs[-1].rise == style.rise
        ):
            runs[-1].text += style.text
        else:
            runs.append(style)
    close_word()
    text, runs, bold, italic, color, font_name = _trim_runs(runs)
    if not text:
        return None
    sizes = [c["size"] for c in row]
    return _Line(
        text=text,
        x0=min(c["x0"] for c in row),
        x1=max(c["x1"] for c in row),
        top=min(c["top"] for c in row),
        bottom=max(c["bottom"] for c in row),
        size=round(statistics.median(sizes), 1),
        bold=bold,
        baseline=baseline,
        font_name=font_name,
        italic=italic,
        color=color,
        runs=runs,
        words=words,
    )


def _char_rotation(ch: dict) -> float:
    """Return the snapped visual rotation (0/90/180/270) of a PDF character."""
    if ch.get("upright", True):
        return 0.0
    matrix = ch.get("matrix") or ()
    try:
        a, b = float(matrix[0]), float(matrix[1])
    except (TypeError, ValueError, IndexError):
        return 90.0
    if abs(a) < 1e-6 and abs(b) < 1e-6:
        return 90.0
    deg = math.degrees(math.atan2(b, a))
    snapped = round(deg / 90.0) * 90.0
    if abs(deg - snapped) <= 20.0:
        return float(snapped % 360)
    return 90.0


def _rotated_lines_from_chars(chars: list[dict]) -> list[_Line]:
    """Build vertical/rotated text lines (90 or 270 degrees) with font size from glyph thickness."""
    if not chars:
        return []
    groups: list[tuple[float, list[dict]]] = []
    for ch in sorted(chars, key=lambda c: (c["x0"], c["x1"], c["top"])):
        width = float(ch["x1"]) - float(ch["x0"])
        font_size = width if width > 1.0 else float(ch.get("size", 10.0) or 10.0)
        center = (float(ch["x0"]) + float(ch["x1"])) / 2.0
        for index, (group_center, items) in enumerate(groups):
            if abs(center - group_center) <= max(3.0, font_size * 0.55):
                items.append(ch)
                groups[index] = (
                    (group_center * len(items) + center) / (len(items) + 1),
                    items,
                )
                break
        else:
            groups.append((center, [ch]))
    out: list[_Line] = []
    for _center, items in groups:
        angle = float(round(statistics.median([_char_rotation(c) for c in items]) / 90.0) * 90 % 360)
        if angle == 90.0:
            items.sort(key=lambda c: (float(c["top"]) + float(c["bottom"])) / 2.0, reverse=True)
            gap_fn = lambda prev, nxt: float(prev["top"]) - float(nxt["bottom"])  # noqa: E731
        else:
            items.sort(key=lambda c: (float(c["top"]) + float(c["bottom"])) / 2.0)
            gap_fn = lambda prev, nxt: float(nxt["top"]) - float(prev["bottom"])  # noqa: E731
        runs: list[TextRun] = []
        sizes: list[float] = []
        for index, ch in enumerate(items):
            width = float(ch["x1"]) - float(ch["x0"])
            font_size = round(width if width > 1.0 else float(ch.get("size", 0.0) or 0.0), 1)
            raw_font = str(ch.get("fontname", "") or "")
            if index:
                gap = gap_fn(items[index - 1], ch)
                if gap > max(0.8, font_size * 0.16) and runs and not runs[-1].text.endswith(" "):
                    runs[-1].text += " "
            style = TextRun(
                text=sanitize_text(_char_text(ch.get("text", ""))),
                font_name=_clean_font_name(raw_font),
                font_size=font_size,
                bold=_is_bold_font(raw_font),
                italic=_is_italic_font(raw_font),
                color=_color_hex(ch.get("non_stroking_color")),
            )
            if (
                runs
                and runs[-1].font_name == style.font_name
                and runs[-1].font_size == style.font_size
                and runs[-1].bold == style.bold
                and runs[-1].italic == style.italic
                and runs[-1].color == style.color
            ):
                runs[-1].text += style.text
            else:
                runs.append(style)
            if font_size > 0:
                sizes.append(font_size)
        text, runs, bold, italic, color, font_name = _trim_runs(runs)
        if not text:
            continue
        out.append(
            _Line(
                text=text,
                x0=min(float(c["x0"]) for c in items),
                x1=max(float(c["x1"]) for c in items),
                top=min(float(c["top"]) for c in items),
                bottom=max(float(c["bottom"]) for c in items),
                size=round(statistics.median(sizes), 1) if sizes else 10.0,
                bold=bold,
                font_name=font_name,
                italic=italic,
                color=color,
                runs=runs,
                rotation=angle,
            )
        )
    return out


def _lines_from_chars(chars: list[dict], y_tol: float = 4.5) -> list[_Line]:
    """Group characters into visual lines, splitting columns/far segments."""
    upright = [ch for ch in chars if _char_rotation(ch) == 0.0]
    space_chars = [ch for ch in upright if not str(ch.get("text", "")).strip()]
    rotated = [ch for ch in chars if _char_rotation(ch) != 0.0]
    rows: list[list[dict]] = []
    for ch in sorted((c for c in upright if str(c.get("text", "")).strip()), key=lambda c: (round(c["top"], 1), c["x0"])):
        for row in rows:
            if abs(row[-1]["top"] - ch["top"]) <= y_tol:
                row.append(ch)
                break
        else:
            rows.append([ch])

    lines: list[_Line] = []
    for row in rows:
        row.sort(key=lambda c: c["x0"])
        segments: list[list[dict]] = [[row[0]]]
        for ch in row[1:]:
            prev = segments[-1][-1]
            gap = ch["x0"] - prev["x1"]
            # Word spaces can be stretched to 1-2em (justified paragraphs);
            # only a wide gap without whitespace glyphs is a column/field break.
            split_gap = max(18.0, max(ch["size"], prev["size"]) * 2.8)
            marker_text = _char_text(prev.get("text", ""))
            prev_font = str(prev.get("fontname", "") or "").lower()
            # Dashes stay attached to their item text (a wide dash gap is just a
            # normal space); only symbol bullets need to become standalone lines
            # so _merge_markers can record their glyph bbox.
            standalone_marker = (
                len(segments[-1]) == 1
                and (
                    marker_text in {"•", "●", "▪", "■", "◆", "□", "❖"}
                    or marker_text in ("(cid:127)", "\x7f")
                    or (
                        marker_text in BULLET_GLYPHS
                        and ("dingbat" in prev_font or "symbol" in prev_font)
                    )
                )
            )
            marker_split = standalone_marker and gap > max(
                4.0, max(ch["size"], prev["size"]) * 0.6
            )
            column_split = gap > split_gap and not _has_space_glyph_between(
                prev, ch, space_chars
            )
            if marker_split or column_split:
                segments.append([ch])
            else:
                segments[-1].append(ch)
        for segment in segments:
            line = _line_from_chars(segment, space_chars)
            if line is not None:
                lines.append(line)
    lines.extend(_rotated_lines_from_chars(rotated))
    for line in lines:
        if line.rotation == 0.0 and len(line.text) <= 2 and (
            line.text in BULLET_GLYPHS or "dingbat" in line.text.lower()
        ):
            line.marker = True
    return _merge_markers(lines)


def _merge_markers(lines: list[_Line]) -> list[_Line]:
    """Fold a standalone bullet glyph into the text line that follows it."""
    out: list[_Line] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if (
            line.rotation == 0.0
            and line.marker
            and nxt is not None
            and nxt.rotation == 0.0
            and abs(nxt.top - line.top) <= max(line.size, nxt.size) * 0.9
        ):
            raw_marker = line.text.strip()
            marker = BULLET_GLYPH_MAP.get(raw_marker, raw_marker if raw_marker in BULLET_PREFIXES else "•")
            if marker in ("-", "*", "\u2014", "\u2013"):
                marker = "•"
            nxt.marker_bbox = (line.x0, line.top, line.x1, line.bottom)
            nxt.marker_body_bbox = (nxt.x0, nxt.top, nxt.x1, nxt.bottom)
            nxt.marker_font = line.font_name
            nxt.marker_size = line.size
            nxt.text = f"{marker} {nxt.text}"
            nxt.words = [(marker, line.x0, line.x1), *nxt.words]
            nxt.x0 = min(nxt.x0, line.x0)
            nxt.top = min(nxt.top, line.top)
            nxt.bottom = max(nxt.bottom, line.bottom)
            prefix_font = line.font_name
            if "dingbat" in prefix_font.lower() or "symbol" in prefix_font.lower():
                prefix_font = "Arial"
            nxt.runs = [
                TextRun(
                    text=f"{marker} ",
                    font_name=prefix_font,
                    font_size=line.size,
                    bold=line.bold,
                    italic=False,
                    color=line.color,
                ),
                *nxt.runs,
            ]
            i += 2 if not nxt.marker else 1
            out.append(nxt)
            continue
        if line.marker:
            raw_marker = line.text.strip()
            marker = BULLET_GLYPH_MAP.get(raw_marker, raw_marker if raw_marker in BULLET_PREFIXES else "•")
            line.text = marker
            line.words = [(marker, line.x0, line.x1)]
            if line.runs:
                line.runs = [TextRun(text=marker, font_size=line.size, font_name=line.font_name, color=line.color)]
        out.append(line)
        i += 1
    return out


def _body_size(lines: list[_Line]) -> float:
    """Most common font size weighted by how much text it carries."""
    weight: dict[float, int] = {}
    for line in lines:
        if line.marker or line.rotation != 0.0:
            continue
        weight[round(line.size, 1)] = weight.get(round(line.size, 1), 0) + len(line.text)
    return max(weight.items(), key=lambda kv: kv[1])[0] if weight else 10.0


def _match_list_marker(text: str) -> tuple[str, str] | None:
    """Return (marker, item_text) when a line opens like a list item."""
    t = text.lstrip()
    if not t:
        return None
    numbered = NUMBERED_MARKER_RE.match(t)
    if numbered:
        return numbered.group(1), t[numbered.end():].strip()
    lettered = LETTERED_MARKER_RE.match(t)
    if lettered:
        return lettered.group(1), t[lettered.end():].strip()
    ch = t[0]
    if ch not in BULLET_PREFIXES:
        return None
    rest = t[1:]
    if ch in DASH_MARKERS or ch == "*":
        # "-5 градусов" is a negative number and "*Equal contribution" is a
        # footnote marker, not a list item, unless whitespace follows.
        if not rest[:1].isspace():
            return None
        rest = rest.lstrip()
        # Russian dialogue prose opens with an em dash ("— Привет, — сказал он");
        # a list item that has a second em dash after text is rare.
        if ch == "\u2014" and "\u2014" in rest:
            return None
    else:
        rest = rest.lstrip()
    if not rest:
        return None
    return ("•" if ch in DASH_MARKERS else ch), rest


def _is_bullet(text: str) -> bool:
    return _match_list_marker(text) is not None


def _is_edge_line(line: _Line, page_height: float) -> bool:
    band = page_height * EDGE_BAND
    return line.top <= band or line.bottom >= page_height - band


def _furniture_key(text: str) -> str:
    """Running headers/footers repeat across pages; digits usually change."""
    return re.sub(r"\d+", "#", " ".join(text.lower().split()))


def _strip_furniture(
    page_lines: list[list[_Line]], page_heights: list[float]
) -> tuple[list[list[_Line]], list[list[_Line]]]:
    """Split running headers/footers: page numbers, repeated edge text and tiny edge lines.

    Returns (cleaned_lines_per_page, removed_furniture_lines_per_page); the
    layout DOCX renderer puts removed lines back as positioned text boxes so
    the visual copy matches the original page.
    """
    key_pages: dict[str, set[int]] = {}
    for index, lines in enumerate(page_lines):
        height = page_heights[index]
        for line in lines:
            if _is_edge_line(line, height):
                key_pages.setdefault(_furniture_key(line.text), set()).add(index)

    cleaned: list[list[_Line]] = []
    removed: list[list[_Line]] = []
    for index, lines in enumerate(page_lines):
        height = page_heights[index]
        kept: list[_Line] = []
        dropped: list[_Line] = []
        for line in lines:
            stripped = line.text.strip()
            near_page_edge = line.top <= height * 0.12 or line.bottom >= height * 0.88
            page_digits = re.findall(r"\d+", stripped)
            if (
                PAGE_NUMBER_RE.match(stripped)
                and page_digits
                and all(len(d) <= 3 for d in page_digits)
                and near_page_edge
            ):
                dropped.append(line)
                continue
            if _is_edge_line(line, height):
                key = _furniture_key(line.text)
                if len(key_pages.get(key, ())) >= 2:
                    dropped.append(line)
                    continue
            kept.append(line)
        cleaned.append(kept)
        removed.append(dropped)
    return cleaned, removed


def _inside(x: float, y: float, bbox: tuple[float, float, float, float], pad: float = 1.0) -> bool:
    x0, top, x1, bottom = bbox
    return x0 - pad <= x <= x1 + pad and top - pad <= y <= bottom + pad


def _extract_images(page, text_chars: int) -> list[Block]:
    """Render embedded raster images (and their clip box) to PNG blocks.

    A full-page image with a real text layer is a scan background/watermark; skip it so
    text isn't duplicated. Image-only scans keep their page image.
    """
    blocks: list[Block] = []
    try:
        images = page.images or []
    except Exception:
        return blocks
    width, height = float(page.width), float(page.height)
    page_area = max(1.0, width * height)
    for item in images:
        try:
            x0 = max(0.0, float(item.get("x0", 0.0)))
            top = max(0.0, float(item.get("top", 0.0)))
            x1 = min(width, float(item.get("x1", 0.0)))
            bottom = min(height, float(item.get("bottom", 0.0)))
        except (TypeError, ValueError):
            continue
        if x1 - x0 < 8.0 or bottom - top < 8.0:
            continue
        area = (x1 - x0) * (bottom - top)
        if text_chars >= 40 and area >= 0.85 * page_area:
            continue
        resolution = 120
        srcsize = item.get("srcsize")
        if srcsize and len(srcsize) == 2 and srcsize[0]:
            try:
                resolution = round(float(srcsize[0]) * 72.0 / max(1e-6, x1 - x0))
            except (TypeError, ValueError):
                resolution = 120
            resolution = max(72, min(200, resolution))
        try:
            rendered = page.crop((x0, top, x1, bottom)).to_image(resolution=resolution)
            pil_image = rendered.original
            buffer = io.BytesIO()
            pil_image.save(buffer, format="PNG", optimize=True)
            data = buffer.getvalue()
        except Exception as exc:
            logging.getLogger(__name__).debug("image extraction failed: %s", exc)
            continue
        if not data:
            continue
        blocks.append(
            Block(
                kind="image",
                bbox=(x0, top, x1, bottom),
                image=ImageAsset(data=data, ext="png", width=int(pil_image.width), height=int(pil_image.height)),
            )
        )
    return blocks


def _line_alignment_hint(line: _Line, page_width: float) -> str:
    """Guess centered/right alignment for a single visual line from page geometry."""
    if page_width <= 0:
        return ""
    width = float(line.x1) - float(line.x0)
    if width <= 1.0:
        return ""
    center = (float(line.x0) + float(line.x1)) / 2.0
    # Only narrow/indented lines can be centered; full body-width lines are
    # paragraphs even though their center equals the page center.
    if (
        width < page_width * 0.74
        and float(line.x0) >= page_width * 0.135
        and abs(center - page_width / 2.0) <= max(3.0, page_width * 0.015)
    ):
        return "center"
    if (
        float(line.x0) > page_width * 0.55
        and float(line.x1) >= page_width * 0.82
        and width < page_width * 0.34
        and center > page_width / 2.0
    ):
        return "right"
    return ""


def _block_alignment(lines: list[_Line], page_width: float = 0.0) -> str:
    if not lines:
        return "left"
    if len(lines) == 1:
        return _line_alignment_hint(lines[0], page_width) or "left"
    centers = [(ln.x0 + ln.x1) / 2.0 for ln in lines]
    lefts = [ln.x0 for ln in lines]
    rights = [ln.x1 for ln in lines]
    widths = [ln.x1 - ln.x0 for ln in lines]
    if max(centers) - min(centers) <= 3.0 and max(widths) - min(widths) > 4.0:
        return "center"
    # Justified paragraphs (and left-aligned indented paragraphs) share a stable
    # left edge on continuation lines. Full non-last lines share the right edge;
    # the final line may be short or full width.
    continuation_lefts = lefts[1:]
    cont_left = min(continuation_lefts)
    continuation_stable = max(continuation_lefts) - cont_left <= 2.5
    near_left_margin = page_width <= 0 or cont_left <= page_width * 0.38
    nonlast_rights = rights[:-1]
    nonlast_aligned = max(nonlast_rights) - min(nonlast_rights) <= 2.5
    if (
        continuation_stable
        and near_left_margin
        and nonlast_aligned
        and rights[-1] <= max(nonlast_rights) + 2.5
    ):
        return "justify"
    if (
        max(rights) - min(rights) <= 2.5
        and max(widths) - min(widths) > 4.0
        and max(lefts) - min(lefts) > 4.0
    ):
        return "right"
    return "left"


def _word_boxes_for_line(line: _Line) -> list[tuple[float, float]]:
    tokens = (line.text or "").split()
    if len(tokens) != len(line.words):
        return []
    if any(token != word[0] for token, word in zip(tokens, line.words, strict=True)):
        return []
    return [(word[1], word[2]) for word in line.words]


def _text_lines_from(cur: list[_Line]) -> list[TextLine]:
    return [
        TextLine(
            text=sanitize_text(ln.text),
            bbox=(ln.x0, ln.top, ln.x1, ln.bottom),
            baseline=round(ln.baseline, 2),
            marker_body_x=(
                round(ln.marker_body_bbox[0], 2)
                if ln.marker_body_bbox is not None
                else 0.0
            ),
            font_size=round(ln.size, 1),
            font_name=ln.font_name,
            bold=ln.bold,
            italic=ln.italic,
            color=ln.color,
            runs=[
                TextRun(
                    text=run.text,
                    font_name=run.font_name,
                    font_size=run.font_size,
                    bold=run.bold,
                    italic=run.italic,
                    underline=run.underline,
                    color=run.color,
                    rise=run.rise,
                )
                for run in ln.runs
            ],
            word_boxes=_word_boxes_for_line(ln),
        )
        for ln in cur
    ]


METADATA_LINE_RE = re.compile(r"^(?:УДК|ББК|ISBN|ISSN|UDC)\b", re.IGNORECASE)


def _line_all_bold(line: _Line) -> bool:
    runs = [run for run in (line.runs or []) if run.text.strip()]
    return all(run.bold for run in runs) if runs else bool(line.bold)


def _heading_level(text: str, default_level: int) -> int:
    stripped = " ".join(text.split())
    if not stripped:
        return default_level
    sub = SUBSECTION_RE.match(stripped)
    if sub:
        return min(4, 1 + sub.group(1).count("."))
    if re.match(r"^(?:ГЛАВА|CHAPTER)\b", stripped, re.IGNORECASE):
        return 1
    if stripped.upper() in HEADING_ONE_WORDS:
        return 1
    if (
        stripped == stripped.upper()
        and any(ch.isalpha() for ch in stripped)
        and len(stripped) >= 16
        and len(stripped.split()) >= 2
        and not re.search(r"\b[А-ЯЁA-Z]\.", stripped)  # noqa: RUF001
    ):
        return 1
    return default_level if default_level in (1, 2, 3, 4) else 3


def _blocks_from_lines(
    lines: list[_Line], body_size: float, page_width: float = 0.0
) -> list[Block]:
    blocks: list[Block] = []
    content_left = min((ln.x0 for ln in lines), default=0.0)

    # Keep separate open blocks so parallel columns / same-row segments (author
    # grids, headers, footers, two-column pages) never get stacked as one
    # paragraph's sequential lines.
    def flush(cur: list[_Line], *, toc: bool = False) -> None:
        if not cur:
            return
        parts: list[str] = []
        for ln in cur:
            piece = " ".join(ln.text.split()).strip()
            if not piece:
                continue
            if parts and not parts[-1].endswith(("-", "\u00ad")):
                parts.append(" ")
            parts.append(piece)
        text = "".join(parts).strip()
        size = statistics.median([ln.size for ln in cur])
        bold = all(_line_all_bold(ln) for ln in cur)
        marker = ""
        marker_bbox = None
        marker_body_bbox = None
        marker_font = ""
        marker_size = 0.0
        marked = _match_list_marker(text)
        if not marked and blocks:
            prev_block = blocks[-1]
            missing_dot = re.match(r"^(\d{1,3})\s+(.+)$", text, re.S)
            if (
                missing_dot
                and prev_block.kind == "bullet"
                and prev_block.marker
                and prev_block.marker.rstrip(".)").isdigit()
                and int(prev_block.marker.rstrip(".)")) + 1 == int(missing_dot.group(1))
                and cur[0].x0 > content_left + max(6.0, size * 0.5)
            ):
                marked = (f"{missing_dot.group(1)}.", missing_dot.group(2).strip())
        if size >= body_size * HEADING_RATIO:
            ratio = size / body_size
            kind, level = "heading", (1 if ratio >= 1.55 else 2 if ratio >= 1.32 else 3)
        elif marked:
            marker, text = marked
            kind, level = "bullet", 0
            first = cur[0]
            marker_bbox = first.marker_bbox
            marker_body_bbox = first.marker_body_bbox
            marker_font = first.marker_font
            marker_size = first.marker_size
        elif size < body_size * 0.9 and len(text) < 80 and text.lower().startswith(("figure", "fig.", "table", "рис", "табл")):
            kind, level = "caption", 0
        else:
            kind, level = "paragraph", 0
        if (
            bold
            and kind == "paragraph"
            and not METADATA_LINE_RE.match(text)
            and len(text) < 140
            and not text.endswith((".", "-", "\u2013", "\u2014"))
        ):
            kind, level = "heading", 3
        if kind == "heading":
            level = _heading_level(text, level)
        align = _block_alignment(cur, page_width)
        if kind == "bullet" and len(cur) == 1:
            align = "left"
        first_line_indent = 0.0
        if kind == "paragraph" and len(cur) >= 2 and align in ("justify", "left"):
            base_left = statistics.median(ln.x0 for ln in cur[1:])
            indent = cur[0].x0 - base_left
            if indent > max(4.0, size * 0.4):
                first_line_indent = round(indent, 2)
        if toc:
            kind, level, marker = "paragraph", 0, ""
            align = "left"
            first_line_indent = 0.0
            if len(cur) >= 2:
                base_left = statistics.median(ln.x0 for ln in cur[1:])
                indent = cur[0].x0 - base_left
                if indent > max(4.0, size * 0.4):
                    first_line_indent = round(indent, 2)
        font_counts: dict[str, int] = {}
        for ln in cur:
            if ln.font_name:
                font_counts[ln.font_name] = font_counts.get(ln.font_name, 0) + 1
        font_name = max(font_counts, key=font_counts.__getitem__) if font_counts else ""
        text_lines = _text_lines_from(cur)
        color_weights: list[str] = []
        for ln in cur:
            for run in ln.runs or [TextRun(text=ln.text, color=ln.color)]:
                color_weights.extend([run.color] * len(run.text))
        block_color = _dominant(color_weights)
        total_chars = max(1, sum(len(ln.text) for ln in cur))
        italic = sum(len(ln.text) for ln in cur if ln.italic) > total_chars / 2
        blocks.append(
            Block(
                kind=kind,
                text=text,
                bbox=(min(ln.x0 for ln in cur), cur[0].top, max(ln.x1 for ln in cur), cur[-1].bottom),
                level=level,
                font_size=round(size, 1),
                bold=bold,
                marker=marker,
                font_name=font_name,
                italic=italic,
                color=block_color,
                align=align,
                lines=text_lines,
                marker_bbox=marker_bbox,
                marker_body_bbox=marker_body_bbox,
                marker_font=marker_font,
                marker_size=marker_size,
                first_line_indent=first_line_indent,
                rotation=cur[0].rotation
                if cur and all(abs(ln.rotation - cur[0].rotation) < 1.0 for ln in cur)
                else 0.0,
            )
        )

    def starts_new_paragraph(group: list[_Line], line: _Line) -> bool:
        if not group or page_width <= 0:
            return False
        if METADATA_LINE_RE.match(group[-1].text.strip()):
            return True
        align = _block_alignment(group, page_width)
        if align in ("center", "right"):
            return False
        indent_limit = max(6.0, line.size * 0.5)
        if len(group) >= 2:
            base = statistics.median(ln.x0 for ln in group[1:])
            if line.x0 > base + indent_limit:
                return True
        # A new indented paragraph can follow a one-line bullet/paragraph whose
        # own first line shares the same indent; look at the page's left margin.
        return bool(
            line.x0 > content_left + indent_limit
            and line.x0 <= content_left + max(30.0, page_width * 0.10)
            and re.search(r"[.!?…]\s*$", group[-1].text.strip())
            and line.text[:1].isupper()
        )

    leader_lines = sum(1 for line in lines if TOC_LEADER_RE.search(line.text))
    if leader_lines >= 3:
        # Table of contents: keep each entry (including wrapped title lines)
        # intact and left-aligned. Prose grouping would merge adjacent entries
        # and justify their dot leaders into huge gaps.
        groups: list[tuple[list[_Line], bool]] = []
        current: list[_Line] = []
        for line in lines:
            stripped = line.text.strip()
            standalone_heading = (
                stripped.upper() in HEADING_ONE_WORDS and not TOC_LEADER_RE.search(stripped)
            )
            if standalone_heading:
                if current:
                    groups.append((current, True))
                    current = []
                groups.append(([line], False))
                continue
            if current and TOC_ENTRY_END_RE.search(current[-1].text.strip()):
                groups.append((current, True))
                current = []
            current.append(line)
        if current:
            groups.append((current, True))
        for group, is_toc in groups:
            flush(group, toc=is_toc)
        return blocks

    open_blocks: list[list[_Line]] = []
    for line in lines:
        target: list[_Line] | None = None
        for group in reversed(open_blocks):
            prev = group[-1]
            if line.top - prev.top <= max(0.5, min(prev.size, line.size) * 0.4):
                continue
            gap = line.top - prev.bottom
            if gap > max(prev.size, line.size) * 0.95:
                continue
            # Continuation lines must share a horizontal column; disjoint
            # segments on the same/other columns start their own blocks.
            overlap = min(line.x1, prev.x1) - max(line.x0, prev.x0)
            narrower = max(1.0, min(line.x1 - line.x0, prev.x1 - prev.x0))
            prev_indented = prev.x0 > content_left + max(6.0, prev.size * 0.5)
            line_at_margin = abs(line.x0 - content_left) <= max(3.0, line.size * 0.25)
            if overlap < 0.35 * narrower and not (prev_indented and line_at_margin):
                continue
            if abs(line.size - prev.size) > 0.6:
                continue
            hyphen_continuation = prev.text.rstrip().endswith(("-", "\u00ad"))
            if _line_all_bold(line) != _line_all_bold(prev) and not hyphen_continuation:
                continue
            if METADATA_LINE_RE.match(line.text.strip()):
                continue
            if page_width > 0:
                prev_hint = _line_alignment_hint(prev, page_width)
                line_hint = _line_alignment_hint(line, page_width)
                if prev_hint != line_hint and (prev_hint or line_hint):
                    continue
            if _is_bullet(line.text) and not prev.text.rstrip().endswith(("№", "No", "N")):
                continue
            if prev.text.endswith(("!", "?")):
                continue
            if starts_new_paragraph(group, line):
                continue
            target = group
            break
        if target is None:
            open_blocks.append([line])
        else:
            target.append(line)
    for group in open_blocks:
        flush(group)
    return blocks


VECTOR_PAD = 24.0
VECTOR_MIN_OBJECTS = 5
VECTOR_MIN_WIDTH = 24.0
VECTOR_MIN_HEIGHT = 12.0


def _extract_vector_graphics(
    page,
    table_boxes: list[tuple[float, float, float, float]],
    image_boxes: list[tuple[float, float, float, float]],
) -> tuple[list[Block], list[tuple[float, float, float, float]]]:
    """Render clusters of vector paths (charts, diagrams) to PNG image blocks.

    Form borders and table frames are excluded: objects inside detected tables
    are skipped, line-only clusters (no rect/curve) and text-heavy rectangular
    frames with few shapes are rejected. Text whose centre falls inside a kept
    graphic is removed later so chart labels are not duplicated in the output.
    """
    width, height = float(page.width), float(page.height)
    if width <= 0 or height <= 0:
        return [], []
    shapes: list[tuple[float, float, float, float, str]] = []
    try:
        groups = (
            ("line", page.lines or []),
            ("rect", page.rects or []),
            ("curve", page.curves or []),
        )
    except Exception:
        return [], []
    for kind, items in groups:
        for item in items:
            try:
                x0 = max(0.0, float(item["x0"]))
                top = max(0.0, float(item["top"]))
                x1 = min(width, float(item["x1"]))
                bottom = min(height, float(item["bottom"]))
            except (KeyError, TypeError, ValueError):
                continue
            if x1 < x0 or bottom < top:
                continue
            box_w, box_h = x1 - x0, bottom - top
            if box_w <= 0 and box_h <= 0:
                continue
            # Thin filled strips are underlines/form rules/table borders, not
            # chart graphics: leave them to the decoration layer so the text
            # above them stays editable instead of being baked into a PNG.
            if kind == "rect" and min(box_w, box_h) <= 3.0:
                continue
            # Invisible white text-line/cell backgrounds are not graphics.
            if kind == "rect" and _is_white_fill_rect(item):
                continue
            # Page backgrounds and full-width/height rules are furniture, not graphics.
            if box_w >= 0.85 * width and box_h >= 0.85 * height:
                continue
            if (box_w >= 0.75 * width and box_h <= 3.0) or (box_h >= 0.75 * height and box_w <= 3.0):
                continue
            cx, cy = (x0 + x1) / 2, (top + bottom) / 2
            if any(bx0 - 2 <= cx <= bx1 + 2 and by0 - 2 <= cy <= by1 + 2 for bx0, by0, bx1, by1 in table_boxes):
                continue
            if any(bx0 - 1 <= cx <= bx1 + 1 and by0 - 1 <= cy <= by1 + 1 for bx0, by0, bx1, by1 in image_boxes):
                continue
            shapes.append((x0, top, x1, bottom, kind))

    clusters: list[tuple[float, float, float, float, int, dict[str, int]]] = []
    for x0, top, x1, bottom, kind in shapes:
        merged = [x0, top, x1, bottom]
        kinds = {"line": 0, "rect": 0, "curve": 0}
        kinds[kind] += 1
        count = 1
        changed = True
        while changed:
            changed = False
            rest = []
            for cx0, ctop, cx1, cbottom, ccount, ckinds in clusters:
                if not (
                    merged[2] + VECTOR_PAD < cx0
                    or cx1 + VECTOR_PAD < merged[0]
                    or merged[3] + VECTOR_PAD < ctop
                    or cbottom + VECTOR_PAD < merged[1]
                ):
                    merged = [
                        min(merged[0], cx0),
                        min(merged[1], ctop),
                        max(merged[2], cx1),
                        max(merged[3], cbottom),
                    ]
                    count += ccount
                    for key in kinds:
                        kinds[key] += ckinds[key]
                    changed = True
                else:
                    rest.append((cx0, ctop, cx1, cbottom, ccount, ckinds))
            clusters = rest
        clusters.append((merged[0], merged[1], merged[2], merged[3], count, kinds))

    chars = page.chars or []
    blocks: list[Block] = []
    boxes: list[tuple[float, float, float, float]] = []
    for x0, top, x1, bottom, count, kinds in clusters:
        box_w, box_h = x1 - x0, bottom - top
        if count < VECTOR_MIN_OBJECTS or box_w < VECTOR_MIN_WIDTH or box_h < VECTOR_MIN_HEIGHT:
            continue
        if box_w >= 0.9 * width and box_h >= 0.6 * height:
            continue
        if kinds["rect"] + kinds["curve"] == 0:
            continue
        text_chars = sum(
            1
            for ch in chars
            if str(ch.get("text", "")).strip()
            and x0 <= (ch["x0"] + ch["x1"]) / 2 <= x1
            and top <= (ch["top"] + ch["bottom"]) / 2 <= bottom
        )
        if text_chars >= 80 and (kinds["rect"] + kinds["curve"]) < 4 and count < 12:
            continue
        pad = 2.0
        cx0, ctop = max(0.0, x0 - pad), max(0.0, top - pad)
        cx1, cbottom = min(width, x1 + pad), min(height, bottom + pad)
        if cx1 - cx0 < 8.0 or cbottom - ctop < 8.0:
            continue
        try:
            rendered = page.crop((cx0, ctop, cx1, cbottom)).to_image(resolution=150)
            pil_image = rendered.original
            buffer = io.BytesIO()
            pil_image.save(buffer, format="PNG", optimize=True)
            data = buffer.getvalue()
        except Exception as exc:
            logging.getLogger(__name__).debug("vector graphic extraction failed: %s", exc)
            continue
        if not data:
            continue
        boxes.append((cx0, ctop, cx1, cbottom))
        blocks.append(
            Block(
                kind="image",
                bbox=(cx0, ctop, cx1, cbottom),
                image=ImageAsset(data=data, ext="png", width=int(pil_image.width), height=int(pil_image.height)),
            )
        )
    return blocks, boxes


def _cluster_edges(values: list[float], tolerance: float = 1.0) -> list[float]:
    vals = sorted(float(v) for v in values)
    out: list[float] = []
    for value in vals:
        if not out or value - out[-1] > tolerance:
            out.append(value)
        else:
            out[-1] = (out[-1] + value) / 2.0
    return out


def _nearest_edge(edges: list[float], value: float) -> int | None:
    best: int | None = None
    best_delta = 3.0
    for index, edge in enumerate(edges):
        delta = abs(edge - value)
        if delta <= best_delta:
            best, best_delta = index, delta
    return best


def _cell_alignment(chars: list[dict], box: tuple[float, float, float, float]) -> str:
    if not chars:
        return ""
    x0, _top, x1, _bottom = box
    left = min(float(c["x0"]) for c in chars)
    right = max(float(c["x1"]) for c in chars)
    width = max(1.0, float(x1) - float(x0))
    left_gap = max(0.0, left - x0)
    right_gap = max(0.0, x1 - right)
    if left_gap > 4.0 and right_gap > 4.0 and abs(left_gap - right_gap) <= 3.0:
        return "center"
    if left_gap > 6.0 and right_gap < max(3.0, left_gap * 0.45) and (right - left) < width * 0.85:
        return "right"
    return "left"


def _extract_table(page, found, rows: list[list[str]]) -> Table:
    """Build a styled Table: grid geometry from pdfplumber cells, fills, runs, borders."""
    raw_bbox = tuple(float(v) for v in found.bbox)
    bbox = (round(raw_bbox[0], 2), round(raw_bbox[1], 2), round(raw_bbox[2], 2), round(raw_bbox[3], 2))
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)
    raw_cells = [tuple(float(v) for v in c) for c in (found.cells or []) if c and len(c) == 4]
    xs_raw = [c[0] for c in raw_cells] + [c[2] for c in raw_cells] + [bbox[0], bbox[2]]
    ys_raw = [c[1] for c in raw_cells] + [c[3] for c in raw_cells] + [bbox[1], bbox[3]]
    x_edges = _cluster_edges(xs_raw)
    y_edges = _cluster_edges(ys_raw)
    if len(x_edges) - 1 != n_cols or len(y_edges) - 1 != n_rows:
        x_edges = [bbox[0] + (bbox[2] - bbox[0]) * i / max(1, n_cols) for i in range(n_cols + 1)]
        y_edges = [bbox[1] + (bbox[3] - bbox[1]) * j / max(1, n_rows) for j in range(n_rows + 1)]
    meta: list[list[TableCell | None]] = [[None] * n_cols for _ in range(n_rows)]
    covered: set[tuple[int, int]] = set()
    for cell_box in raw_cells:
        c0 = _nearest_edge(x_edges, cell_box[0])
        c1 = _nearest_edge(x_edges, cell_box[2])
        r0 = _nearest_edge(y_edges, cell_box[1])
        r1 = _nearest_edge(y_edges, cell_box[3])
        if None in (c0, c1, r0, r1) or c1 <= c0 or r1 <= r0:
            continue
        if r0 >= n_rows or c0 >= n_cols:
            continue
        c1, r1 = min(c1, n_cols), min(r1, n_rows)
        span_slots = [(rr, cc) for rr in range(r0, r1) for cc in range(c0, c1)]
        if any(meta[rr][cc] is not None or (rr, cc) in covered for rr, cc in span_slots):
            # Nested/overlapping cells from the PDF grid would make Office
            # merges invalid (MergedCell is read-only for openpyxl); first
            # valid non-overlapping cell wins.
            continue
        meta[r0][c0] = TableCell(
            bbox=(round(cell_box[0], 2), round(cell_box[1], 2), round(cell_box[2], 2), round(cell_box[3], 2)),
            rowspan=r1 - r0,
            colspan=c1 - c0,
        )
        for rr in range(r0, r1):
            for cc in range(c0, c1):
                if (rr, cc) != (r0, c0):
                    covered.add((rr, cc))
    for r in range(n_rows):
        for c in range(n_cols):
            if meta[r][c] is None and (r, c) not in covered:
                meta[r][c] = TableCell(
                    bbox=(round(x_edges[c], 2), round(y_edges[r], 2), round(x_edges[c + 1], 2), round(y_edges[r + 1], 2))
                )

    chars_all = page.chars or []
    rects = page.rects or []
    filled_rects: list[tuple[tuple[float, float, float, float], str]] = []
    for rect in rects:
        try:
            rx0, rtop, rx1, rbottom = float(rect["x0"]), float(rect["top"]), float(rect["x1"]), float(rect["bottom"])
        except (KeyError, TypeError, ValueError):
            continue
        if not rect.get("fill"):
            continue
        color = _color_hex(rect.get("non_stroking_color"))
        if not color:
            continue
        if rx1 < bbox[0] - 1 or rx0 > bbox[2] + 1 or rbottom < bbox[1] - 1 or rtop > bbox[3] + 1:
            continue
        filled_rects.append(((rx0, rtop, rx1, rbottom), color))

    for r in range(n_rows):
        for c in range(n_cols):
            cell = meta[r][c]
            if cell is None or cell.bbox is None:
                continue
            if r < len(rows) and c < len(rows[r]):
                cell.text = sanitize_text(rows[r][c])
            cx0, ctop, cx1, cbottom = cell.bbox
            chars = [
                ch
                for ch in chars_all
                if str(ch.get("text", "")).strip()
                and cx0 - 0.5 <= (float(ch["x0"]) + float(ch["x1"])) / 2.0 <= cx1 + 0.5
                and ctop - 0.5 <= (float(ch["top"]) + float(ch["bottom"])) / 2.0 <= cbottom + 0.5
            ]
            if chars:
                cell_runs: list[TextRun] = []
                for line in _lines_from_chars(chars):
                    if cell_runs:
                        cell_runs.append(TextRun(text=" "))
                    cell_runs.extend(line.runs or [TextRun(text=line.text, font_size=line.size, font_name=line.font_name, bold=line.bold, italic=line.italic, color=line.color)])
                cell.runs = cell_runs
                sizes = [float(ch.get("size", 0.0) or 0.0) for ch in chars]
                cell.font_size = round(statistics.median(sizes), 1) if sizes else 0.0
                cell.font_name = _dominant([_clean_font_name(str(ch.get("fontname", "") or "")) for ch in chars])
                cell.bold = sum(_is_bold_font(str(ch.get("fontname", "") or "")) for ch in chars) > len(chars) / 2
                cell.italic = sum(_is_italic_font(str(ch.get("fontname", "") or "")) for ch in chars) > len(chars) / 2
                cell.color = _dominant([_color_hex(ch.get("non_stroking_color")) for ch in chars])
                cell.align = _cell_alignment(chars, (cx0, ctop, cx1, cbottom))
                rotations = [
                    _char_rotation(ch)
                    for ch in chars
                    if str(ch.get("text", "")).strip()
                ]
                rotated = [r for r in rotations if r != 0.0]
                if rotated and len(rotated) > len(rotations) / 2:
                    cell.rotation = _dominant([str(r) for r in rotated])
                    cell.rotation = float(cell.rotation) if cell.rotation else 0.0
                cell.pad_left = max(0.0, min(float(ch["x0"]) for ch in chars) - cx0)
                cell.pad_right = max(0.0, cx1 - max(float(ch["x1"]) for ch in chars))
                cell.pad_top = max(0.0, min(float(ch["top"]) for ch in chars) - ctop)
                cell.pad_bottom = max(0.0, cbottom - max(float(ch["bottom"]) for ch in chars))
            cell_area = max(1.0, (cx1 - cx0) * (cbottom - ctop))
            for (rx0, rtop, rx1, rbottom), color in filled_rects:
                ix = max(0.0, min(cx1, rx1) - max(cx0, rx0))
                iy = max(0.0, min(cbottom, rbottom) - max(ctop, rtop))
                if ix * iy >= 0.6 * cell_area:
                    cell.fill = color
                    break

    border_colors: list[str] = []
    border_widths: list[float] = []
    for kind, items in (("line", page.lines or []), ("rect", page.rects or []), ("curve", page.curves or [])):
        for item in items:
            try:
                ix0, itop, ix1, ibottom = float(item["x0"]), float(item["top"]), float(item["x1"]), float(item["bottom"])
            except (KeyError, TypeError, ValueError):
                continue
            if ix0 < bbox[0] - 3 or ix1 > bbox[2] + 3 or itop < bbox[1] - 3 or ibottom > bbox[3] + 3:
                continue
            if kind == "line":
                color = _color_hex(item.get("stroking_color"))
                width = item.get("linewidth")
                if isinstance(width, (int, float)) and width > 0:
                    border_widths.append(float(width))
            elif kind == "rect" and not item.get("stroke") and _color_hex(item.get("non_stroking_color")):
                # Chromium/Word-style PDFs paint thin table rules as filled
                # strips (0.5-1pt wide rects) with no stroking color.
                rw, rh = ix1 - ix0, ibottom - itop
                if min(rw, rh) > 3.0:
                    continue
                color = _color_hex(item.get("non_stroking_color"))
                border_widths.append(min(rw, rh))
            else:
                if kind != "line" and not item.get("stroke"):
                    continue
                color = _color_hex(item.get("stroking_color"))
                width = item.get("linewidth")
                if isinstance(width, (int, float)) and width > 0:
                    border_widths.append(float(width))
            if not color:
                continue
            border_colors.append(color)
    border_color = _dominant(border_colors)
    border_width = statistics.median(border_widths) if border_widths else 0.0
    # Rebuild rows from rotation-aware visual lines: pdfplumber's extract()
    # returns vertically rotated headers reversed ("цясеМ" instead of
    # "Месяц"). cell.runs already contain correctly ordered text.
    plain_rows: list[list[str]] = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    for r in range(n_rows):
        for c in range(n_cols):
            cell = meta[r][c]
            if cell is None:
                continue
            visual = cell_visual_lines(cell)
            text = " ".join(
                "".join(run.text for run in line).strip() for line in visual if line
            )
            text = " ".join(sanitize_text(text).split())
            if text:
                cell.text = text
                plain_rows[r][c] = text
            elif r < len(rows) and c < len(rows[r]):
                fallback = sanitize_text(rows[r][c])
                cell.text = fallback
                plain_rows[r][c] = fallback
    return Table(
        rows=plain_rows,
        bbox=bbox,
        col_edges=[round(v, 2) for v in x_edges],
        row_edges=[round(v, 2) for v in y_edges],
        cells=meta,
        border_color=border_color,
        border_width=round(border_width, 2) if border_width else 0.0,
    )


def _inside_any(x: float, y: float, boxes: list[tuple[float, float, float, float]], pad: float = 2.0) -> bool:
    return any(bx0 - pad <= x <= bx1 + pad and by0 - pad <= y <= by1 + pad for bx0, by0, bx1, by1 in boxes)


def _region_image(page, bbox: tuple[float, float, float, float]) -> ImageAsset | None:
    """Render one PDF region to PNG (used for rotated text Word cannot orient in VML)."""
    try:
        x0, top, x1, bottom = (float(v) for v in bbox)
        if x1 - x0 < 1.0 or bottom - top < 1.0:
            return None
        resolution = 300 if max(x1 - x0, bottom - top) <= 400.0 else 200
        rendered = page.crop((x0, top, x1, bottom)).to_image(resolution=resolution).original
        buffer = io.BytesIO()
        rendered.save(buffer, format="PNG", optimize=True)
        data = buffer.getvalue()
        if not data:
            return None
        return ImageAsset(data=data, ext="png", width=int(rendered.width), height=int(rendered.height))
    except Exception:
        return None


def _rotated_line_blocks(page, lines: list[_Line]) -> list[Block]:
    """Convert rotated text lines to image blocks so Word shows them in correct orientation."""
    blocks: list[Block] = []
    for line in lines:
        if line.rotation == 0.0:
            continue
        pad = 0.5
        bbox = (line.x0 - pad, line.top - pad, line.x1 + pad, line.bottom + pad)
        asset = _region_image(page, bbox)
        if asset is not None:
            blocks.append(Block(kind="image", bbox=bbox, image=asset))
    return blocks


def _extract_page_decorations(page, skip_boxes: list[tuple[float, float, float, float]]):
    """Render vector shapes (form lines, boxes, fills, underlines) as transparent PNG.

    Text and raster pictures are not drawn; shapes whose center lies in a
    skipped table/image/kept-vector area are ignored so the original table
    renderer / picture block owns that region.
    """
    width, height = float(page.width), float(page.height)
    if width <= 0 or height <= 0:
        return None
    lines = list(getattr(page, "lines", None) or [])
    rects = list(getattr(page, "rects", None) or [])
    curves = list(getattr(page, "curves", None) or [])
    if not lines and not rects and not curves:
        return None
    from PIL import Image as PILImage
    from PIL import ImageDraw

    resolution = 200
    scale = resolution / 72.0
    canvas = PILImage.new("RGBA", (max(1, round(width * scale)), max(1, round(height * scale))), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    drew = False

    def color_of(value) -> tuple[int, int, int, int] | None:
        hex_color = _color_hex(value)
        if not hex_color:
            return None
        return (int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16), 255)

    def skipped(x0: float, top: float, x1: float, bottom: float) -> bool:
        return _inside_any((x0 + x1) / 2.0, (top + bottom) / 2.0, skip_boxes)

    # Filled shapes first (banners/background rows), then strokes.
    for item in rects:
        try:
            x0, top, x1, bottom = (float(item[k]) for k in ("x0", "top", "x1", "bottom"))
        except (KeyError, TypeError, ValueError):
            continue
        if x1 < x0 or bottom < top or skipped(x0, top, x1, bottom):
            continue
        if item.get("fill"):
            fill = color_of(item.get("non_stroking_color"))
            if fill:
                draw.rectangle([x0 * scale, top * scale, x1 * scale, bottom * scale], fill=fill)
                drew = True
    for item in curves:
        try:
            pts = [(float(px) * scale, float(py) * scale) for px, py in (item.get("pts") or [])]
        except (TypeError, ValueError):
            pts = []
        if len(pts) < 2:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if skipped(min(xs) / scale, min(ys) / scale, max(xs) / scale, max(ys) / scale):
            continue
        if item.get("fill"):
            fill = color_of(item.get("non_stroking_color"))
            if fill and len(pts) >= 3:
                draw.polygon(pts, fill=fill)
                drew = True
        if item.get("stroke"):
            stroke = color_of(item.get("stroking_color"))
            if stroke:
                width_px = max(1, round(float(item.get("linewidth") or 0.5) * scale))
                draw.line(pts, fill=stroke, width=width_px, joint="curve")
                drew = True

    for item in lines:
        try:
            x0, top, x1, bottom = (float(item[k]) for k in ("x0", "top", "x1", "bottom"))
        except (KeyError, TypeError, ValueError):
            continue
        if skipped(x0, top, x1, bottom):
            continue
        stroke = color_of(item.get("stroking_color"))
        if not stroke:
            continue
        pts_raw = item.get("pts") or [(x0, top), (x1, bottom)]
        try:
            pts = [(float(px) * scale, float(py) * scale) for px, py in pts_raw]
        except (TypeError, ValueError):
            continue
        if len(pts) < 2:
            continue
        width_px = max(1, round(float(item.get("linewidth") or 0.5) * scale))
        draw.line(pts, fill=stroke, width=width_px)
        drew = True

    for item in rects:
        if not item.get("stroke"):
            continue
        try:
            x0, top, x1, bottom = (float(item[k]) for k in ("x0", "top", "x1", "bottom"))
        except (KeyError, TypeError, ValueError):
            continue
        if x1 < x0 or bottom < top or skipped(x0, top, x1, bottom):
            continue
        stroke = color_of(item.get("stroking_color"))
        if not stroke:
            continue
        width_px = max(1, round(float(item.get("linewidth") or 0.5) * scale))
        draw.rectangle([x0 * scale, top * scale, x1 * scale, bottom * scale], outline=stroke, width=width_px)
        drew = True

    if not drew:
        return None
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=True)
    data = buffer.getvalue()
    if not data:
        return None
    return ImageAsset(data=data, ext="png", width=canvas.width, height=canvas.height)


def attach_page_decorations(
    doc: Document,
    path: str,
    *,
    skip_boxes_by_page: list[list[tuple[float, float, float, float]]] | None = None,
) -> Document:
    """Attach vector-only background layers (form lines, fills) from the PDF to doc pages."""
    try:
        import pdfplumber
    except Exception:
        return doc
    try:
        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages):
                if index >= len(doc.pages):
                    break
                target = doc.pages[index]
                # Enrich neural-engine blocks with the PDF's real text layer when
                # present (digital PDFs): exact fonts/sizes/colors/line breaks.
                try:
                    native_lines = _lines_from_chars(page.chars or [])
                except Exception:
                    native_lines = []
                rotated_lines = [ln for ln in native_lines if ln.rotation != 0.0]
                native_lines = [ln for ln in native_lines if ln.rotation == 0.0]
                if rotated_lines:
                    rotated_blocks: list[Block] = []
                    for line in rotated_lines:
                        pad = 0.5
                        bbox = (line.x0 - pad, line.top - pad, line.x1 + pad, line.bottom + pad)
                        asset = _region_image(page, bbox)
                        if asset is None:
                            continue
                        rotated_blocks.append(Block(kind="image", bbox=bbox, image=asset))
                        rx0, rtop, rx1, rbottom = bbox
                        r_area = max(1.0, (rx1 - rx0) * (rbottom - rtop))
                        kept: list[Block] = []
                        for block in target.blocks:
                            bx0, btop, bx1, bbottom = block.bbox
                            ix = max(0.0, min(bx1, rx1) - max(bx0, rx0))
                            iy = max(0.0, min(bbottom, rbottom) - max(btop, rtop))
                            if ix * iy >= 0.25 * min(
                                r_area, max(1.0, (bx1 - bx0) * (bbottom - btop))
                            ):
                                continue
                            kept.append(block)
                        target.blocks = kept
                    target.blocks.extend(rotated_blocks)
                if native_lines:
                    for block in target.blocks:
                        if block.kind in ("image", "table") or block.lines:
                            continue
                        x0, top, x1, bottom = block.bbox
                        if x1 <= x0 or bottom <= top:
                            continue
                        matched = [
                            ln
                            for ln in native_lines
                            if x0 - 2.0 <= (ln.x0 + ln.x1) / 2.0 <= x1 + 2.0
                            and top - 2.0 <= (ln.top + ln.bottom) / 2.0 <= bottom + 2.0
                        ]
                        if not matched:
                            continue
                        matched.sort(key=lambda ln: (ln.top, ln.x0))
                        block.lines = _text_lines_from(matched)
                        if matched and all(abs(ln.rotation - matched[0].rotation) < 1.0 for ln in matched):
                            block.rotation = matched[0].rotation
                        sizes = [ln.size for ln in matched]
                        if sizes:
                            block.font_size = round(statistics.median(sizes), 1)
                        block.font_name = _dominant([ln.font_name for ln in matched])
                        block.bold = sum(ln.bold for ln in matched) > len(matched) / 2
                        block.italic = sum(ln.italic for ln in matched) > len(matched) / 2
                        color_weights: list[str] = []
                        for ln in matched:
                            for run in ln.runs or [TextRun(text=ln.text, color=ln.color)]:
                                color_weights.extend([run.color] * len(run.text))
                        block.color = _dominant(color_weights)
                        if len(matched) > 1:
                            block.align = _block_alignment(matched)
                if target.background is not None:
                    continue
                skip = skip_boxes_by_page[index] if skip_boxes_by_page and index < len(skip_boxes_by_page) else []
                asset = _extract_page_decorations(page, skip)
                if asset is not None:
                    target.background = asset
    except Exception:
        logging.getLogger(__name__).debug("page decoration extraction failed", exc_info=True)
    return doc


def attach_digital_images(doc: Document, path: str) -> Document:
    """Add raster images from the PDF for digital pages when the engine omitted them.

    Marker's JSON renderer returns no picture blocks; on born-digital PDFs the
    embedded images can be extracted with pdfplumber and placed at their real
    bboxes. Scanned pages (no text layer) are skipped so a full-page scan
    backdrop does not double the OCR text.
    """
    try:
        import pdfplumber
    except Exception:
        return doc
    try:
        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages):
                if index >= len(doc.pages):
                    break
                text_chars = sum(1 for c in (page.chars or []) if str(c.get("text", "")).strip())
                if text_chars < 40:
                    continue
                target = doc.pages[index]
                existing = [block.bbox for block in target.blocks if block.kind == "image"]
                tables = [block.bbox for block in target.blocks if block.kind == "table"]
                added = []
                for block in _extract_images(page, text_chars):
                    x0, top, x1, bottom = block.bbox
                    cx, cy = (x0 + x1) / 2, (top + bottom) / 2
                    if any(
                        ox0 - 2 <= cx <= ox1 + 2 and otop - 2 <= cy <= obottom + 2
                        for ox0, otop, ox1, obottom in existing + tables
                    ):
                        continue
                    added.append(block)
                if added:
                    target.blocks.extend(added)
                    target.blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))
    except Exception:
        logging.getLogger(__name__).debug("digital image attachment failed", exc_info=True)
    return doc


def _line_space_flags(text: str, compact_len: int) -> list[bool]:
    """For every non-whitespace character in ``text``, was whitespace before it?"""
    flags: list[bool] = []
    had_space = False
    for char in text:
        if char.isspace():
            if flags:
                had_space = True
        else:
            flags.append(had_space)
            had_space = False
    if len(flags) != compact_len:
        return []
    return flags


def _run_style(run: TextRun) -> TextRun:
    return TextRun(
        font_name=run.font_name,
        font_size=run.font_size,
        bold=run.bold,
        italic=run.italic,
        underline=run.underline,
        color=run.color,
        rise=run.rise,
    )


def _apply_char_rises_to_runs(
    line: TextLine, non_space: list[dict], char_texts: list[str]
) -> None:
    """Attach superscript/subscript baseline shifts from PDF glyph positions."""
    if not line.runs or not non_space:
        return
    baselines = [
        float(c["bottom"]) - 0.2 * float(c.get("size", 0.0) or 0.0) for c in non_space
    ]
    baseline = statistics.median(baselines)
    expanded: list[float] = []
    for ch, text in zip(non_space, char_texts, strict=True):
        rise = baseline - (float(ch["bottom"]) - 0.2 * float(ch.get("size", 0.0) or 0.0))
        rise = round(rise, 1) if abs(rise) >= 0.5 else 0.0
        expanded.extend([rise] * len(text))
    compact_chars = "".join(
        ch for run in line.runs for ch in (run.text or "") if not ch.isspace()
    )
    if len(compact_chars) != len(expanded) or compact_chars != "".join(char_texts):
        return
    rebuilt: list[TextRun] = []
    rise_index = 0
    for run in line.runs:
        style = _run_style(run)
        for char in run.text or "":
            if char.isspace():
                rise = 0.0
            else:
                rise = expanded[rise_index]
                rise_index += 1
            item = replace(style, rise=rise)
            if rebuilt and _run_style(rebuilt[-1]) == item and (
                rebuilt[-1].text or ""
            ):
                rebuilt[-1].text += char
            else:
                rebuilt.append(replace(item, text=char))
    if rise_index == len(expanded):
        line.runs = rebuilt


def _rebuild_line_runs_with_spaces(line: TextLine, compact: str, new_text: str) -> bool:
    """Rebuild runs after inserting missing word spaces, preserving styles."""
    runs = line.runs or [
        TextRun(
            text=line.text,
            font_name=line.font_name,
            font_size=line.font_size,
            bold=line.bold,
            italic=line.italic,
            color=line.color,
        )
    ]
    styles: list[TextRun] = []
    chars: list[str] = []
    for run in runs:
        style = _run_style(run)
        for char in run.text or "":
            if char.isspace():
                continue
            chars.append(char)
            styles.append(style)
    if "".join(chars) != compact:
        return False
    rebuilt: list[TextRun] = []
    index = 0
    prev_style = styles[0] if styles else _run_style(runs[0])
    for char in new_text:
        if char.isspace():
            style = prev_style
        else:
            if index >= len(styles):
                return False
            style = styles[index]
            prev_style = style
            index += 1
        if rebuilt and _run_style(rebuilt[-1]) == style:
            rebuilt[-1].text += char
        else:
            item = _run_style(style)
            item.text = char
            rebuilt.append(item)
    if index != len(styles):
        return False
    line.text = new_text
    line.runs = rebuilt
    return True


def _enrich_line_from_chars(line: TextLine, chars: list[dict], spaces: list[dict]) -> bool:
    non_space = [
        c
        for c in chars
        if str(c.get("text", "")).strip() and _char_rotation(c) == 0.0
    ]
    if not non_space:
        return False
    non_space.sort(key=lambda c: (float(c["x0"]), float(c["top"])))
    char_texts = [sanitize_text(_char_text(c.get("text", ""))) for c in non_space]
    compact = "".join(char_texts)
    original_compact = "".join((line.text or "").split())
    if not compact or compact != original_compact:
        return False
    space_flags = _line_space_flags(line.text or "", len(char_texts))
    if not space_flags:
        return False
    local_spaces = [
        sp
        for sp in chars
        if not str(sp.get("text", "")).strip() and _char_rotation(sp) == 0.0
    ]
    space_chars = local_spaces or [
        sp for sp in spaces if _char_rotation(sp) == 0.0
    ]
    tokens: list[tuple[str, float, float]] = []
    start = 0
    for i in range(1, len(non_space)):
        prev, cur = non_space[i - 1], non_space[i]
        split = space_flags[i] or _has_space_glyph_between(prev, cur, space_chars)
        if not split:
            continue
        token_text = "".join(char_texts[start:i])
        if token_text:
            tokens.append((token_text, float(non_space[start]["x0"]), float(prev["x1"])))
        start = i
    token_text = "".join(char_texts[start:])
    if token_text:
        tokens.append((token_text, float(non_space[start]["x0"]), float(non_space[-1]["x1"])))
    if not tokens or "".join(t[0] for t in tokens) != compact:
        return False
    token_texts = [t[0] for t in tokens]
    if token_texts != (line.text or "").split():
        new_text = " ".join(token_texts)
        if not _rebuild_line_runs_with_spaces(line, compact, new_text):
            return False
    if (line.text or "").split() != token_texts:
        return False
    line.word_boxes = [(t[1], t[2]) for t in tokens]
    _apply_char_rises_to_runs(line, non_space, char_texts)
    return True


def attach_word_positions(doc: Document, path: str) -> Document:
    """Attach source-PDF token x-extents to model lines (and restore lost spaces).

    UniDoc does not expose per-word geometry; matching its lines with the PDF
    text layer lets the flow renderer reproduce uneven justification gaps and
    recover spaces that were visually compressed into the next glyph.
    """
    if not path:
        return doc
    try:
        import pdfplumber
    except Exception:
        return doc
    try:
        with pdfplumber.open(path) as pdf:
            for index, pdf_page in enumerate(pdf.pages):
                if index >= len(doc.pages):
                    break
                all_chars = list(pdf_page.chars or [])
                if not all_chars:
                    continue
                target = doc.pages[index]
                entries: list[tuple[TextLine, Block]] = []
                for block in [*target.blocks, *target.furniture]:
                    if block.kind in ("table", "image"):
                        continue
                    if getattr(block, "rotation", 0.0):
                        continue
                    for line in block.lines or []:
                        if line.text and line.text.strip():
                            entries.append((line, block))
                if not entries:
                    continue
                spaces = [c for c in all_chars if not str(c.get("text", "")).strip()]
                per_line_chars: dict[int, list[dict]] = {
                    id(line): [] for line, _block in entries
                }
                for ch in all_chars:
                    if _char_rotation(ch) != 0.0:
                        continue
                    cx = (float(ch["x0"]) + float(ch["x1"])) / 2.0
                    cy = (float(ch["top"]) + float(ch["bottom"])) / 2.0
                    best_line: TextLine | None = None
                    best_dist = 1e9
                    for line, _block in entries:
                        x0, top, x1, bottom = line.bbox
                        if x1 <= x0 or bottom <= top:
                            continue
                        if not (x0 - 2.0 <= cx <= x1 + 2.0):
                            continue
                        if not (top - 1.0 <= cy <= bottom + 1.0):
                            continue
                        dist = abs(cy - (top + bottom) / 2.0)
                        if dist < best_dist:
                            best_dist = dist
                            best_line = line
                    if best_line is not None:
                        per_line_chars[id(best_line)].append(ch)
                for line, _block in entries:
                    chars = per_line_chars.get(id(line)) or []
                    if chars:
                        _enrich_line_from_chars(line, chars, spaces)
                for block in target.blocks:
                    if block.kind != "table" or block.table is None:
                        continue
                    for row in block.table.cell_grid():
                        for cell in row:
                            if (
                                cell is None
                                or not cell.bbox
                            ):
                                continue
                            cx0, ctop, cx1, cbottom = cell.bbox
                            cell_chars = [
                                ch
                                for ch in all_chars
                                if cx0 + 0.2
                                <= (float(ch["x0"]) + float(ch["x1"])) / 2.0
                                <= cx1 - 0.2
                                and ctop + 0.2
                                <= (float(ch["top"]) + float(ch["bottom"])) / 2.0
                                <= cbottom - 0.2
                            ]
                            if not cell_chars:
                                continue
                            visual = cell_visual_lines(cell)
                            raw_all = _lines_from_chars(cell_chars)
                            if abs(float(cell.rotation or 0.0)) < 1.0:
                                text_chars = [
                                    ch
                                    for ch in cell_chars
                                    if str(ch.get("text", "")).strip()
                                ]
                                if text_chars:
                                    cell.text_top_offset = round(
                                        min(float(ch["top"]) for ch in text_chars)
                                        - ctop,
                                        2,
                                    )
                            if abs(float(cell.rotation or 0.0)) >= 1.0:
                                rotated_lines = sorted(
                                    (ln for ln in raw_all if ln.rotation != 0.0),
                                    key=lambda line: (line.top, line.x0),
                                )
                                if len(rotated_lines) != len(visual):
                                    continue
                                changed = False
                                for raw_line, line_runs in zip(
                                    rotated_lines, visual, strict=True
                                ):
                                    model_text = "".join(
                                        run.text or "" for run in line_runs
                                    )
                                    raw_compact = "".join(raw_line.text.split())
                                    if not raw_compact or model_text.replace(" ", "") != raw_compact:
                                        continue
                                    if (
                                        len(line_runs) == 1
                                        and "".join(line_runs[0].text.split()) == raw_compact
                                        and line_runs[0].text != raw_line.text
                                    ):
                                        line_runs[0].text = raw_line.text
                                        changed = True
                                if changed:
                                    cell.text = "\n".join(
                                        "".join(run.text or "" for run in line_runs)
                                        for line_runs in visual
                                    )
                                continue
                            cell_lines = [
                                line
                                for line in raw_all
                                if line.rotation == 0.0 and line.text.strip()
                            ]
                            cell_lines.sort(key=lambda line: (line.top, line.x0))
                            if len(cell_lines) != len(visual):
                                continue
                            boxes: list[list[tuple[float, float]]] = []
                            matched = True
                            for line, line_runs in zip(
                                cell_lines, visual, strict=True
                            ):
                                line_text = "".join(run.text or "" for run in line_runs)
                                if [w[0] for w in line.words] != line_text.split():
                                    matched = False
                                    break
                                boxes.append([(w[1], w[2]) for w in line.words])
                            if matched and all(boxes):
                                cell.line_word_boxes = boxes
    except Exception:
        logging.getLogger(__name__).debug("word position attachment failed", exc_info=True)
    return doc


def _find_tables_ignoring_white(page):
    """page.find_tables() without invisible white background rectangles.

    Acrobat PDFMaker paints white per-line/background fills; pdfplumber treats
    every filled rect as a table cell, producing phantom one-column tables on
    prose pages and nested overlapping tables around real tables.
    """
    rects = list(page.objects.get("rect", []))
    filtered = [rect for rect in rects if not _is_white_fill_rect(rect)]
    if len(filtered) == len(rects):
        return page.find_tables()
    page.objects["rect"] = filtered
    try:
        return page.find_tables()
    finally:
        page.objects["rect"] = rects


def parse_pdf(path: str, engine: str = "native") -> Document:
    """Parse a born-digital PDF into the unified model."""
    raw_pages: list[tuple[int, float, float, list[_Line], list[Table], list[Block], ImageAsset | None]] = []
    with pdfplumber.open(path) as pdf:
        meta_title = (pdf.metadata or {}).get("Title") or ""
        for pno, page in enumerate(pdf.pages, start=1):
            text_chars = sum(1 for c in page.chars if str(c.get("text", "")).strip())
            words = page.chars
            tables: list[Table] = []
            table_boxes: list[tuple[float, float, float, float]] = []
            try:
                for found in _find_tables_ignoring_white(page):
                    rows = [
                        [
                            sanitize_text(" ".join(str(c or "").split()))
                            for c in row
                        ]
                        for row in found.extract()
                    ]
                    if not rows:
                        continue
                    bbox = tuple(round(v, 2) for v in found.bbox)
                    try:
                        table = _extract_table(page, found, rows)
                    except Exception as exc:
                        logging.getLogger(__name__).debug("table styling failed on page %s: %s", pno, exc)
                        table = Table(rows=rows, bbox=bbox)
                    tables.append(table)
                    table_boxes.append(found.bbox)
            except Exception as exc:  # table detection is best-effort; text still parses
                logging.getLogger(__name__).debug("table detection failed on page %s: %s", pno, exc)

            if table_boxes:
                words = [
                    c for c in words
                    if not any(_inside((c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2, b) for b in table_boxes)
                ]
            images = _extract_images(page, text_chars)
            vector_blocks, vector_boxes = _extract_vector_graphics(
                page,
                table_boxes,
                [block.bbox for block in images],
            )
            if vector_boxes:
                words = [
                    c for c in words
                    if not any(_inside((c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2, b) for b in vector_boxes)
                ]

            decoration = _extract_page_decorations(
                page,
                [
                    tuple(float(v) for v in b)
                    for b in [*[block.bbox for block in images], *vector_boxes]
                ]
                + [
                    (float(b[0]) - 1.0, float(b[1]) - 1.0, float(b[2]) + 1.0, float(b[3]) + 1.0)
                    for b in table_boxes
                ],
            )
            all_lines = _lines_from_chars(words)
            rotated_blocks = _rotated_line_blocks(page, all_lines)
            lines_for_blocks = [line for line in all_lines if line.rotation == 0.0]
            raw_pages.append(
                (
                    pno,
                    float(page.width),
                    float(page.height),
                    lines_for_blocks,
                    tables,
                    images + vector_blocks + rotated_blocks,
                    decoration,
                )
            )

    cleaned_lines, removed_lines = _strip_furniture([r[3] for r in raw_pages], [r[2] for r in raw_pages])

    pages: list[Page] = []
    for (pno, width, height, _, tables, images, decoration), lines, furniture_lines in zip(
        raw_pages, cleaned_lines, removed_lines, strict=True
    ):
        body = _body_size(lines)
        blocks = _blocks_from_lines(lines, body, width)
        for t in tables:
            blocks.append(Block(kind="table", bbox=t.bbox or (0.0, 0.0, 0.0, 0.0), table=t))
        blocks.extend(images)
        blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))
        furniture_blocks = [
            Block(**{**block.__dict__, "kind": "footer"})
            for block in _blocks_from_lines(furniture_lines, body, width)
        ]
        pages.append(
            Page(
                number=pno,
                width=width,
                height=height,
                blocks=blocks,
                furniture=furniture_blocks,
                background=decoration,
            )
        )

    doc = Document(pages=pages, source=path, engine=engine, title=sanitize_text(meta_title))
    chars = doc.char_count
    doc.scanned = chars < 40 * max(1, doc.page_count)
    return doc
