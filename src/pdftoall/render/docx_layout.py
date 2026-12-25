"""Layout-faithful DOCX renderer: each PDF page is reproduced with absolute geometry.

Text blocks become positioned text boxes (VML shapes with real w:txbxContent
paragraphs and styled runs), tables become floating tables anchored to the page
(`w:tblpPr`) with per-cell widths/heights, fills, borders and alignment, and
images become anchored DrawingML pictures. Page size and orientation match the
source; every PDF page is its own Word section.

All text remains editable in Word/LibreOffice: text boxes contain ordinary
paragraphs/runs and tables are real Word tables. Engines that do not provide
line geometry (docling/marker) still work: font size is estimated from the
block bbox and text wraps inside a box of the original bbox size.
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import statistics
from dataclasses import replace
from io import BytesIO
from xml.sax.saxutils import escape

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, nsmap, qn
from docx.shared import Pt, RGBColor

from ..model import (
    Block,
    Document,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
    cell_visual_lines,
    is_visual_line_break,
    sanitize_text,
)

EMU_PER_PT = 12700
TWIPS_PER_PT = 20.0
_XMLNS = {
    "w": nsmap["w"],
    "wp": nsmap["wp"],
    "a": nsmap["a"],
    "pic": nsmap["pic"],
    "r": nsmap["r"],
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "w10": "urn:schemas-microsoft-com:office:word",
}
XML_NS = " ".join(f'xmlns:{prefix}="{uri}"' for prefix, uri in _XMLNS.items())


def _twips(points: float) -> int:
    return round(float(points) * TWIPS_PER_PT)


def _emu(points: float) -> int:
    return round(float(points) * EMU_PER_PT)


def _hex(color: str, fallback: str = "000000") -> str:
    value = (color or "").strip().lstrip("#").upper()
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) == 6 and all(ch in "0123456789ABCDEF" for ch in value):
        return value
    return fallback


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _style_defaults(doc: Document) -> tuple[float, str]:
    sizes: dict[float, int] = {}
    fonts: dict[str, int] = {}
    for page in doc.pages:
        for block in page.blocks:
            if block.kind in ("paragraph", "bullet", "caption", "heading") and block.text:
                if 5.0 <= block.font_size <= 72.0:
                    key = round(block.font_size, 1)
                    sizes[key] = sizes.get(key, 0) + len(block.text)
                if block.font_name:
                    fonts[block.font_name] = fonts.get(block.font_name, 0) + len(block.text)
    body_size = max(sizes, key=sizes.__getitem__) if sizes else 10.0
    default_font = max(fonts, key=fonts.__getitem__) if fonts else "Arial"
    return body_size, default_font


def _wrap_line_count(text: str, font_size: float, width: float) -> int:
    """Approximate how many lines Word will wrap `text` into at `font_size`."""
    width = max(width, font_size * 0.6)
    capacity = width / max(font_size * 0.5, 0.1)
    lines = 1
    used = 0.0
    for word in str(text).split():
        word_len = float(len(word))
        if used == 0.0:
            if word_len > capacity:
                extra = math.ceil(word_len / capacity) - 1
                lines += extra
                used = word_len - extra * capacity
            else:
                used = word_len
        elif used + 1.15 + word_len <= capacity:
            used += 1.15 + word_len
        else:
            lines += 1
            if word_len > capacity:
                extra = math.ceil(word_len / capacity) - 1
                lines += extra
                used = word_len - extra * capacity
            else:
                used = word_len
    return max(1, lines)


def estimate_font_size(text: str, width: float, height: float, default: float = 10.0) -> float:
    """Estimate a PDF font size from an OCR engine's tight block bbox.

    OCR engines (docling/marker) return paragraph/line bboxes without font size.
    Tight bboxes measure cap-height rather than the full em square, so for one
    line size ≈ height / 0.78 and for wrapped text total height (lines-1)*1.2*size + 0.78*size.
    """
    clean = " ".join(sanitize_text(text or "").split())
    if not clean or width <= 1.0 or height <= 1.0:
        return default
    best = _clamp(default, 6.0, 36.0)
    best_error = float("inf")
    size = 5.0
    while size <= 42.0:
        lines = _wrap_line_count(clean, size, width)
        expected_height = (lines - 1) * size * 1.15 + size * 0.89
        # Prefer solutions whose wrapped line count also matches the box height.
        error = abs(expected_height - height)
        if error < best_error:
            best_error = error
            best = size
        size += 0.25
    return round(_clamp(best, 5.0, 42.0), 1)


# --------------------------------------------------------------------------- runs/paragraphs
def _run_xml(
    text: str,
    *,
    font: str,
    size: float,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    color: str = "",
    char_spacing: int = 0,
    rise: float = 0.0,
) -> str:
    text = sanitize_text(text)
    if not text:
        return ""
    props: list[str] = []
    if font:
        family = escape(font, {'"': "&quot;"})
        props.append(
            f'<w:rFonts w:ascii="{family}" w:hAnsi="{family}" w:cs="{family}" w:eastAsia="{family}"/>'
        )
    if bold:
        props.append("<w:b/><w:bCs/>")
    if italic:
        props.append("<w:i/><w:iCs/>")
    if color:
        props.append(f'<w:color w:val="{_hex(color)}"/>')
    if char_spacing:
        props.append(f'<w:spacing w:val="{int(char_spacing)}"/>')
    if abs(rise) > 0.05:
        props.append(f'<w:position w:val="{round(rise * 2.0)}"/>')
    sz = max(2, round(max(size, 1.0) * 2))
    props.append(f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>')
    if underline:
        props.append('<w:u w:val="single"/>')
    return (
        "<w:r><w:rPr>"
        + "".join(props)
        + '</w:rPr><w:t xml:space="preserve">'
        + escape(text)
        + "</w:t></w:r>"
    )


def _styled_runs_xml(
    runs: list[TextRun],
    *,
    fallback_text: str,
    fallback_font: str,
    fallback_size: float,
    fallback_bold: bool = False,
    fallback_italic: bool = False,
    fallback_color: str = "",
    char_spacing: int = 0,
) -> str:
    if not runs:
        return _run_xml(
            fallback_text,
            font=fallback_font,
            size=fallback_size,
            bold=fallback_bold,
            italic=fallback_italic,
            color=fallback_color,
            char_spacing=char_spacing,
        )
    pieces: list[str] = []
    for run in runs:
        if is_visual_line_break(run):
            pieces.append("<w:r><w:br/></w:r>")
            continue
        pieces.append(
            _run_xml(
                run.text,
                font=run.font_name or fallback_font,
                size=run.font_size or fallback_size,
                bold=run.bold,
                italic=run.italic,
                underline=run.underline,
                color=run.color or fallback_color,
                char_spacing=char_spacing,
                rise=run.rise,
            )
        )
    return "".join(pieces)


def _word_baseline_offset(line_height: float) -> float:
    """Distance (pt) from a word-processor paragraph top to its first baseline.

    Word places the baseline at a constant fraction of an exact line height;
    calibrated against Microsoft Word 16 PDF exports for Times New Roman and
    Arial across 5.5-12pt. Keeping source baselines aligned avoids the ~1pt
    vertical drift of bbox-top positioning (and the variable drift caused by
    glyph-dependent ink boxes).
    """
    return 0.787 * float(line_height) + 0.2


def _paragraph_xml(
    runs_xml: str,
    *,
    align: str = "left",
    line_height: float = 0.0,
    line_rule: str = "exact",
    space_before: float = 0.0,
    space_after: float = 0.0,
    left_indent: float = 0.0,
    right_indent: float = 0.0,
    first_line_indent: float = 0.0,
    tab_stop: float = 0.0,
    tab_stops: list[tuple[float, str]] | None = None,
    text_direction: str = "",
) -> str:
    jc = {"left": "left", "center": "center", "right": "right", "justify": "both"}.get(align, "left")
    spacing = [f'w:after="{_twips(space_after)}"']
    if space_before > 0:
        spacing.insert(0, f'w:before="{_twips(space_before)}"')
    else:
        spacing.insert(0, 'w:before="0"')
    if line_height > 0:
        spacing.append(f'w:line="{max(1, _twips(line_height))}" w:lineRule="{line_rule}"')
    stops = list(tab_stops or [])
    if tab_stop > 0:
        stops.append((tab_stop, "left"))
    tabs_xml = ""
    if stops:
        tabs_xml = (
            "<w:tabs>"
            + "".join(
                f'<w:tab w:val="{kind}" w:pos="{_twips(position)}"/>'
                for position, kind in stops
            )
            + "</w:tabs>"
        )
    ppr = (
        "<w:pPr>"
        '<w:snapToGrid w:val="0"/>'
        f"{tabs_xml}"
        f'<w:spacing {" ".join(spacing)}/>'
        f'<w:ind w:left="{_twips(left_indent)}" w:right="{_twips(right_indent)}" '
        f'w:firstLine="{_twips(first_line_indent)}"/>'
        '<w:contextualSpacing w:val="0"/>'
        f'<w:jc w:val="{jc}"/>'
        + (f'<w:textDirection w:val="{text_direction}"/>' if text_direction else "")
        + "</w:pPr>"
    )
    return f"<w:p>{ppr}{runs_xml}</w:p>"


# --------------------------------------------------------------------------- text boxes
_SHAPETYPE = (
    '<v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" '
    'path="m,l,21600r21600,l21600,xe">'
    '<v:stroke joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/>'
    "</v:shapetype>"
)


def _textbox_run_xml(
    shape_id: int,
    x: float,
    y: float,
    width: float,
    height: float,
    paragraphs_xml: str,
    *,
    fill: str = "",
    z_index: int = 10,
    rotation: float = 0.0,
    include_shapetype: bool = False,
) -> str:
    width = max(width, 1.0)
    height = max(height, 1.0)
    rotation_css = f"rotation:{rotation:.0f};" if rotation else ""
    style = (
        f"position:absolute;margin-left:{x:.2f}pt;margin-top:{y:.2f}pt;"
        f"width:{width:.2f}pt;height:{height:.2f}pt;z-index:{z_index};{rotation_css}"
        "mso-wrap-style:none;mso-position-horizontal-relative:page;"
        "mso-position-vertical-relative:page;mso-fit-shape-to-text:f"
    )
    fill_attrs = f'fillcolor="#{_hex(fill)}" filled="t"' if fill else 'filled="f"'
    shape = (
        f'<v:shape id="PdfToAllTextBox{shape_id}" o:spid="_x0000_s{1024 + shape_id}" '
        f'type="#_x0000_t202" style="{style}" {fill_attrs} stroked="f">'
        '<v:textbox inset="0,0,0,0"><w:txbxContent>'
        + paragraphs_xml
        + "</w:txbxContent></v:textbox>"
        '<w10:wrap type="none"/></v:shape>'
    )
    inner = (_SHAPETYPE if include_shapetype else "") + shape
    return (
        f"<w:r {XML_NS}><w:pict>"
        + inner
        + "</w:pict></w:r>"
    )


def _display_text(block: Block) -> str:
    text = " ".join(sanitize_text(block.text or "").split())
    if block.kind == "bullet":
        marker = sanitize_text(block.marker or "•").strip() or "•"
        if text and not text.startswith(marker):
            return f"{marker} {text}".strip()
        if not text:
            return marker
    return text


_BULLET_MARKERS = "•●■◆□❖▪◦"


def _split_bullet_runs(line: TextLine, block: Block, default_font: str, body_size: float):
    """Split a list line starting with a bullet into marker + body runs."""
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


def _line_run_xml(
    line: TextLine,
    block: Block,
    default_font: str,
    body_size: float,
    *,
    char_spacing: int = 0,
) -> str:
    return _styled_runs_xml(
        line.runs,
        fallback_text=line.text,
        fallback_font=line.font_name or block.font_name or default_font,
        fallback_size=line.font_size or block.font_size or body_size,
        fallback_bold=line.bold or block.bold,
        fallback_italic=line.italic or block.italic,
        fallback_color=line.color or block.color,
        char_spacing=char_spacing,
    )


_FONT_MEASURE_CACHE: dict[tuple[str, bool, bool], object | None] = {}


def _measure_word_width(text: str, font_name: str, size: float, bold: bool, italic: bool) -> float | None:
    """Best-effort text width in points for the installed Windows Word font."""
    if not text or os.name != "nt":
        return None
    base = os.environ.get("WINDIR", r"C:\Windows")
    family = (font_name or "").lower()
    low = family.strip()
    if "times new roman" in low:
        filename = "timesbi.ttf" if bold and italic else "timesbd.ttf" if bold else "timesi.ttf" if italic else "times.ttf"
    elif "arial narrow" in low:
        filename = "arialnbi.ttf" if bold and italic else "arialnb.ttf" if bold else "arialni.ttf" if italic else "arialn.ttf"
    elif "arial" in low:
        filename = "arialbi.ttf" if bold and italic else "arialbd.ttf" if bold else "ariali.ttf" if italic else "arial.ttf"
    elif "courier new" in low:
        filename = "courbi.ttf" if bold and italic else "courbd.ttf" if bold else "couri.ttf" if italic else "cour.ttf"
    elif "calibri" in low:
        filename = "calibriz.ttf" if bold and italic else "calibrib.ttf" if bold else "calibrii.ttf" if italic else "calibri.ttf"
    elif "segoe ui" in low or "segoeui" in low:
        filename = "segoeuiz.ttf" if bold and italic else "segoeuib.ttf" if bold else "segoeuii.ttf" if italic else "segoeui.ttf"
    elif "georgia" in low:
        filename = "georgiaz.ttf" if bold and italic else "georgiab.ttf" if bold else "georgiai.ttf" if italic else "georgia.ttf"
    else:
        return None
    key = (filename, bold, italic)
    if key not in _FONT_MEASURE_CACHE:
        try:
            from PIL import ImageFont

            path = os.path.join(base, "Fonts", filename)
            _FONT_MEASURE_CACHE[key] = ImageFont.truetype(path, 1000)
        except Exception:
            _FONT_MEASURE_CACHE[key] = None
    font = _FONT_MEASURE_CACHE[key]
    if font is None:
        return None
    try:
        # Word stores font sizes in half-points; measuring the raw PDF size
        # (e.g. 9.8pt for Arial 10) underestimates its real advances and makes
        # exact per-word spacing drift.
        word_size = round(float(size) * 2.0) / 2.0
        return float(font.getlength(text)) * word_size / 1000.0
    except Exception:
        return None


def _measure_line_width(line: TextLine, block: Block, default_font: str, body_size: float) -> float | None:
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
    total = 0.0
    for run in runs:
        if not run.text:
            continue
        measured = _measure_word_width(
            run.text,
            run.font_name or line.font_name or block.font_name or default_font,
            run.font_size or line.font_size or block.font_size or body_size,
            run.bold or line.bold or block.bold,
            run.italic or line.italic or block.italic,
        )
        if measured is None:
            # Unknown font (e.g. a math symbol run): approximate its advance so
            # the surrounding measurable text can still be width-fitted.
            fallback_size = run.font_size or line.font_size or block.font_size or body_size
            measured = sum(0.25 if ch.isspace() else 0.5 for ch in run.text) * fallback_size
        total += measured
    return total


def _fit_line_spacing(
    line: TextLine,
    block: Block,
    default_font: str,
    body_size: float,
    target_width: float,
) -> int:
    """Compensate PDF-vs-Windows font advance differences via character spacing.

    PDF fonts (Helvetica Neue, Nimbus, Computer Modern) have slightly different
    metrics than their Word aliases. Matching each source line's width keeps
    words, table cells and right edges aligned instead of drifting.
    """
    text_len = sum(len(run.text) for run in line.runs) if line.runs else len(line.text)
    if text_len < 2 or target_width <= 0.0:
        return 0
    measured = _measure_line_width(line, block, default_font, body_size)
    if measured is None:
        return 0
    delta = target_width - measured
    if abs(delta) < 0.25:
        return 0
    spacing = round(delta * 20.0 / text_len)
    if spacing > 8:
        # Large positive deltas come from source word gaps (form fields,
        # justified lines, TOC leaders), not from font metric mismatch.
        # Spreading them across every character letter-spaces the word.
        return 0
    return max(-80, min(8, spacing))


def _fit_cell_font_size(
    cell: TableCell,
    fallback_font: str,
    fallback_size: float,
    max_width: float | None,
) -> float | None:
    """Largest Word half-point size whose visual cell lines fit max_width.

    Word cannot store arbitrary point sizes: 5.8pt becomes 6.0pt and can push
    a tight table line onto an extra wrapped row (clipping fixed-height rows).
    Returns None when measurement is unavailable.
    """
    if max_width is None or max_width <= 0.0:
        return None
    lines = cell_visual_lines(cell)
    if not lines:
        return None
    run_sizes = [run.font_size for line in lines for run in line if run.font_size > 0.0]
    base = cell.font_size or (max(run_sizes) if run_sizes else fallback_size)
    if base <= 0.0:
        return None
    start_half = max(8, math.ceil(base * 2.0))
    floor_half = max(8, math.floor(base * 1.3))
    text = "".join(run.text for line in lines for run in line if run.text)
    if not text.strip():
        return None
    for half in range(start_half, floor_half - 1, -1):
        size = half / 2.0
        widest = 0.0
        measurable = True
        for line in lines:
            line_width = 0.0
            for run in line:
                if is_visual_line_break(run) or not run.text:
                    continue
                width = _measure_word_width(
                    run.text,
                    run.font_name or cell.font_name or fallback_font,
                    size,
                    run.bold or cell.bold,
                    run.italic or cell.italic,
                )
                if width is None:
                    measurable = False
                    break
                line_width += width
            if not measurable:
                break
            widest = max(widest, line_width)
        if not measurable:
            return None
        if widest <= max_width - 0.5:
            return size
    return floor_half / 2.0


def _bullet_marker_shape(block: Block) -> tuple[float, float, float, float] | None:
    """Page-space oval (x, top, width, height) for native symbol-font circle bullets.

    ZapfDingbats `l` is a black circle. Word's Arial substitute for U+25CF is
    smaller, so draw the original glyph geometry as a filled VML oval instead.
    """
    if block.kind != "bullet" or not block.marker_bbox or not block.marker_body_bbox:
        return None
    if block.marker not in ("\u25cf", "\u2022"):
        return None
    font = (block.marker_font or "").lower()
    if "dingbat" not in font and "symbol" not in font:
        return None
    size = block.marker_size or 12.0
    x0, top, _x1, _bottom = block.marker_bbox
    diameter = 0.722 * size
    return (x0 + 0.053 * size, top + 0.274 * size, diameter, diameter)


def _bullet_marker_xml(block: Block, shape_id: int) -> str:
    shape = _bullet_marker_shape(block)
    if shape is None:
        return ""
    x, y, width, height = shape
    style = (
        f"position:absolute;margin-left:{x:.2f}pt;margin-top:{y:.2f}pt;"
        f"width:{width:.2f}pt;height:{height:.2f}pt;z-index:50;"
        "mso-wrap-style:none;mso-position-horizontal-relative:page;"
        "mso-position-vertical-relative:page"
    )
    return (
        f"<w:r {XML_NS}><w:pict>"
        f'<v:oval id="PdfToAllBullet{shape_id}" o:spid="_x0000_s{4096 + shape_id}" '
        f'style="{style}" filled="t" fillcolor="#000000" stroked="f"/>'
        "</w:pict></w:r>"
    )


def _strip_marker_from_line(line: TextLine, block: Block) -> TextLine:
    """Return the line without its synthetic bullet text (the marker is a shape)."""
    marker = sanitize_text(block.marker or "\u25cf").strip() or "\u25cf"
    runs: list[TextRun] = []
    removed = False
    for run in line.runs:
        text = run.text
        if not removed:
            stripped = text.lstrip()
            if stripped.startswith(marker):
                removed = True
                text = stripped[len(marker):].lstrip()
            elif not stripped:
                continue
        if not text:
            continue
        runs.append(
            TextRun(
                text=text,
                font_name=run.font_name,
                font_size=run.font_size,
                bold=run.bold,
                italic=run.italic,
                underline=run.underline,
                color=run.color,
            )
        )
    body_text = "".join(run.text for run in runs).strip()
    if not body_text:
        body_text = sanitize_text(block.text or "")
    return TextLine(
        text=body_text,
        bbox=block.marker_body_bbox or line.bbox,
        font_size=line.font_size,
        font_name=line.font_name,
        bold=line.bold,
        italic=line.italic,
        color=line.color,
        runs=runs,
    )


def _line_baseline(line: TextLine, block: Block, body_size: float) -> float | None:
    """Source baseline y for a line, or None for engines without baselines."""
    baseline = float(getattr(line, "baseline", 0.0) or 0.0)
    if baseline > 0.0:
        return baseline
    return None


def _line_stretch_amount(line: TextLine, block: Block, default_font: str, body_size: float) -> float:
    """How much wider the PDF line is than its natural Word text width (pt)."""
    width = float(line.bbox[2]) - float(line.bbox[0])
    measured = _measure_line_width(line, block, default_font, body_size)
    if measured is None:
        return 0.0
    return width - measured


TOC_LEADER_RE = re.compile(r"(?:…{2,}|\.{4,}|(?:\.\s*){4,})")
_TOC_TRAILING_NUMBER_RE = re.compile(r"^(.*?)(\s+)(\d{1,3})\s*$")


def _split_trailing_number_runs(
    line: TextLine, block: Block
) -> tuple[list[TextRun], TextRun] | None:
    """Split a TOC leader line into text runs and the trailing page-number run."""
    text = line.text or ""
    if not TOC_LEADER_RE.search(text):
        return None
    match = _TOC_TRAILING_NUMBER_RE.match(text)
    if not match:
        return None
    number = match.group(3)
    keep_len = len(match.group(1))
    runs = line.runs or [
        TextRun(
            text=text,
            font_name=line.font_name or block.font_name,
            font_size=line.font_size or block.font_size,
            bold=line.bold or block.bold,
            italic=line.italic or block.italic,
            color=line.color or block.color,
        )
    ]
    kept: list[TextRun] = []
    consumed = 0
    number_style = runs[-1]
    for run in runs:
        run_text = run.text or ""
        run_start = consumed
        run_end = consumed + len(run_text)
        consumed = run_end
        if run_start >= keep_len:
            if number_style is run:
                continue
            continue
        take = max(0, min(len(run_text), keep_len - run_start))
        piece = run_text[:take]
        if piece:
            kept.append(replace(run, text=piece))
    if not kept:
        return None
    kept = _trim_trailing_whitespace_runs(kept)
    number_run = replace(
        number_style,
        text=number,
        font_name=number_style.font_name or line.font_name or block.font_name,
        font_size=number_style.font_size or line.font_size or block.font_size,
        bold=number_style.bold,
        italic=number_style.italic,
        underline=number_style.underline,
        color=number_style.color or line.color or block.color,
    )
    return kept, number_run


def _trim_trailing_whitespace_runs(runs: list[TextRun]) -> list[TextRun]:
    out = [replace(run) for run in runs if run.text]
    while out:
        trimmed = out[-1].text.rstrip()
        if trimmed:
            out[-1].text = trimmed
            break
        out.pop()
    return out


def _toc_line_runs_xml(
    line: TextLine,
    block: Block,
    default_font: str,
    body_size: float,
    split: tuple[list[TextRun], TextRun],
    *,
    char_spacing: int = 0,
) -> str:
    kept, number_run = split
    text_xml = _styled_runs_xml(
        kept,
        fallback_text=line.text,
        fallback_font=line.font_name or block.font_name or default_font,
        fallback_size=line.font_size or block.font_size or body_size,
        fallback_color=line.color or block.color,
        char_spacing=char_spacing,
    )
    number_xml = _styled_runs_xml(
        [number_run],
        fallback_text=number_run.text,
        fallback_font=line.font_name or block.font_name or default_font,
        fallback_size=line.font_size or block.font_size or body_size,
        fallback_color=line.color or block.color,
        char_spacing=char_spacing,
    )
    return text_xml + f"<w:r {XML_NS}><w:tab/></w:r>" + number_xml


def _block_textbox_xml(
    block: Block,
    page_width: float,
    body_size: float,
    default_font: str,
    shape_id: int,
    *,
    include_shapetype: bool,
) -> tuple[str, float, float, float, float] | None:
    x0, top, x1, bottom = (float(v) for v in block.bbox)
    marker_shape = _bullet_marker_shape(block)
    marker_tab = (
        marker_shape is None
        and block.kind == "bullet"
        and block.marker_bbox is not None
        and block.marker_body_bbox is not None
    )
    text_lines = [line for line in block.lines if line.text.strip()]
    if marker_shape is not None and text_lines:
        text_lines = [_strip_marker_from_line(text_lines[0], block), *text_lines[1:]]
    if text_lines and abs(float(block.rotation)) >= 1.0:
        line = text_lines[0]
        bx0, btop, bx1, bbottom = (float(v) for v in block.bbox)
        if bx1 > bx0 and bbottom > btop:
            angle = float(block.rotation) % 360.0
            length = bbottom - btop
            thickness = bx1 - bx0
            size = line.font_size or block.font_size or body_size
            runs_xml = _line_run_xml(line, block, default_font, body_size)
            direction = "btLr" if angle == 90.0 else "tbRl" if angle == 270.0 else "lrTb"
            para = _paragraph_xml(
                runs_xml,
                align="left",
                line_height=max(thickness, size * 1.02),
                line_rule="exact",
                space_before=0.0,
                text_direction=direction,
            )
            xml = _textbox_run_xml(
                shape_id,
                bx0,
                btop,
                thickness,
                length,
                para,
                fill=block.background,
                z_index=100 + shape_id,
                include_shapetype=include_shapetype,
            )
            return xml, bx0, btop, thickness, length
    if text_lines:
        lines = text_lines
        first_top = min(line.bbox[1] for line in lines)
        last_bottom = max(line.bbox[3] for line in lines)
        left = min(line.bbox[0] for line in lines)
        right = max(line.bbox[2] for line in lines)
        if bottom <= top:
            top, bottom = first_top, last_bottom
        baseline_values = [
            (float(line.baseline) if getattr(line, "baseline", 0.0) else None) for line in lines
        ]
        all_baselines = all(value is not None and value > 0.0 for value in baseline_values)
        toc_block = bool(TOC_LEADER_RE.search(block.text or ""))
        # Wide box + explicit PDF line breaks => lines never reflow unexpectedly.
        if marker_shape is not None:
            # The marker is a separate shape; the text box starts at the body text.
            box_x = left
            box_y = first_top
        else:
            box_x = min(x0 if x1 > x0 else left, left)
            box_y = min(top, first_top)
        natural_w = max(right - box_x, 1.0)
        box_w = max(page_width - box_x + 12.0, natural_w * 1.18 + 12.0)
        box_h = max(bottom - box_y, last_bottom - box_y + lines[-1].font_size * 0.35)
        paragraphs: list[str] = []
        prev_top = box_y
        prev_height = 0.0
        if toc_block and marker_shape is None and all_baselines and len(lines) >= 2:
            base_left = min(line.bbox[0] for line in lines[1:])
            cont_ok = all(abs(line.bbox[0] - base_left) <= 2.0 for line in lines[1:])
            baseline_pitches = [
                float(baseline_values[i]) - float(baseline_values[i - 1])
                for i in range(1, len(lines))
            ]
            if cont_ok and all(pitch > 0.5 for pitch in baseline_pitches):
                pitch = statistics.median(baseline_pitches)
                right_edge = statistics.median(
                    [line.bbox[2] for line in lines[:-1]]
                )
                splits = [_split_trailing_number_runs(line, block) for line in lines]
                joined: list[str] = []
                tab_positions: list[float] = []
                for index, line in enumerate(lines):
                    if index:
                        joined.append("<w:br/>")
                    split = splits[index]
                    if split is not None:
                        tab_positions.append(max(1.0, float(line.bbox[2]) - box_x))
                        joined.append(
                            _toc_line_runs_xml(
                                line, block, default_font, body_size, split
                            )
                        )
                    else:
                        joined.append(
                            _line_run_xml(
                                line, block, default_font, body_size, char_spacing=0
                            )
                        )
                left_indent = max(0.0, base_left - box_x)
                first_indent = lines[0].bbox[0] - base_left
                right_indent = max(0.0, box_x + page_width - (right_edge + 0.4))
                text_y = float(baseline_values[0]) - _word_baseline_offset(pitch)
                tab_stops = (
                    [(statistics.median(tab_positions), "right")]
                    if tab_positions
                    else []
                )
                box_h = max(
                    bottom - text_y,
                    float(baseline_values[-1])
                    + (lines[-1].font_size or block.font_size or body_size) * 0.5
                    - text_y,
                    len(lines) * pitch,
                )
                paragraph = _paragraph_xml(
                    "".join(joined),
                    align="justify",
                    line_height=pitch,
                    line_rule="exact",
                    space_before=0.0,
                    left_indent=left_indent,
                    right_indent=right_indent,
                    first_line_indent=first_indent,
                    tab_stops=tab_stops,
                )
                xml = _textbox_run_xml(
                    shape_id,
                    box_x,
                    text_y,
                    max(box_w, 1.0),
                    max(box_h, 1.0),
                    paragraph,
                    fill=block.background,
                    z_index=100 + shape_id,
                    include_shapetype=include_shapetype,
                )
                return xml, box_x, text_y, max(box_w, 1.0), max(box_h, 1.0)
        justified = block.align == "justify"
        if justified and len(lines) >= 2 and marker_shape is None:
            base_left = min(line.bbox[0] for line in lines[1:])
            cont_ok = all(abs(line.bbox[0] - base_left) <= 2.0 for line in lines[1:])
            pitches = [
                lines[i].bbox[1] - lines[i - 1].bbox[1] for i in range(1, len(lines))
            ]
            if all_baselines:
                baseline_pitches = [
                    float(baseline_values[i]) - float(baseline_values[i - 1])
                    for i in range(1, len(lines))
                ]
                if any(p > 0.5 for p in baseline_pitches):
                    pitches = baseline_pitches
            if cont_ok and all(pitch > 0.5 for pitch in pitches):
                # Word justifies every line of a paragraph except the last one;
                # each PDF line was a separate paragraph before, so 'both' never
                # stretched them. One paragraph with soft line breaks restores
                # real justification for every non-final PDF line.
                pitch = statistics.median(pitches)
                right_edge = statistics.median([line.bbox[2] for line in lines[:-1]]) if len(lines) > 1 else lines[-1].bbox[2]
                joined: list[str] = []
                tab_stops: list[tuple[float, str]] = []
                for index, line in enumerate(lines):
                    if index:
                        joined.append("<w:br/>")
                    char_spacing = 0
                    bullet_split = (
                        _split_bullet_runs(line, block, default_font, body_size)
                        if index == 0 and block.kind == "bullet"
                        else None
                    )
                    if bullet_split is not None:
                        marker_run, body_specs = bullet_split
                        marker_xml = _styled_runs_xml(
                            [marker_run],
                            fallback_text=marker_run.text,
                            fallback_font=marker_run.font_name or default_font,
                            fallback_size=marker_run.font_size or body_size,
                            fallback_color=marker_run.color,
                        )
                        body_text = "".join(run.text or "" for run in body_specs)
                        body_target = float(line.bbox[2]) - float(line.marker_body_x)
                        body_font = line.font_name or block.font_name or default_font
                        body_size = line.font_size or block.font_size or body_size
                        body_measured = _measure_word_width(
                            body_text,
                            body_font,
                            body_size,
                            line.bold or block.bold,
                            line.italic or block.italic,
                        )
                        body_spacing = 0
                        if (
                            body_measured is not None
                            and body_target > 0.0
                            and body_measured > body_target + 0.05
                            and body_text
                        ):
                            body_spacing = max(
                                -80,
                                min(
                                    -1,
                                    math.floor(
                                        (body_target - body_measured)
                                        * 20.0
                                        / max(len(body_text), 1)
                                    ),
                                ),
                            )
                        body_xml = _styled_runs_xml(
                            body_specs,
                            fallback_text=line.text,
                            fallback_font=body_font,
                            fallback_size=body_size,
                            fallback_color=line.color or block.color,
                            char_spacing=body_spacing,
                        )
                        joined.append(marker_xml + f"<w:r {XML_NS}><w:tab/></w:r>" + body_xml)
                        if line.marker_body_x > box_x:
                            tab_stops.append((float(line.marker_body_x) - box_x, "left"))
                        continue
                    target_w = right_edge - line.bbox[0]
                    measured = _measure_word_width(
                        line.text,
                        line.font_name or block.font_name or default_font,
                        line.font_size or block.font_size or body_size,
                        line.bold or block.bold,
                        line.italic or block.italic,
                    )
                    if measured is not None and measured > target_w + 0.2 and line.text:
                        excess = measured - target_w + 0.25
                        char_spacing = min(-1, math.floor(-excess * 20.0 / len(line.text)))
                    joined.append(
                        _line_run_xml(
                            line, block, default_font, body_size, char_spacing=char_spacing
                        )
                    )
                left_indent = max(0.0, base_left - box_x)
                first_indent = lines[0].bbox[0] - base_left
                # Word lays out a VML text box's lines against the page width;
                # right indent must therefore be relative to page_width from box_x.
                right_indent = max(0.0, box_x + page_width - (right_edge + 0.4))
                if all_baselines:
                    text_y = float(baseline_values[0]) - _word_baseline_offset(pitch)
                    box_h = max(
                        bottom - text_y,
                        float(baseline_values[-1])
                        + (lines[-1].font_size or block.font_size or body_size) * 0.5
                        - text_y,
                        len(lines) * pitch,
                    )
                else:
                    base_line_h = max(lines[0].bbox[3] - lines[0].bbox[1], (lines[0].font_size or block.font_size or body_size) * 1.02)
                    extra_top = max(0.0, pitch - base_line_h)
                    text_y = box_y - extra_top
                    box_h = max(box_h + extra_top, 1.0)
                paragraphs = [
                    _paragraph_xml(
                        "".join(joined),
                        align="justify",
                        line_height=pitch,
                        line_rule="exact",
                        space_before=0.0,
                        left_indent=left_indent,
                        right_indent=right_indent,
                        first_line_indent=first_indent,
                        tab_stops=tab_stops,
                    )
                ]
                fill = block.background
                box_w = max(box_w, 1.0)
                box_h = max(box_h, 1.0)
                xml = _textbox_run_xml(
                    shape_id,
                    box_x,
                    text_y,
                    box_w,
                    box_h,
                    "".join(paragraphs),
                    fill=fill,
                    z_index=100 + shape_id,
                    include_shapetype=include_shapetype,
                )
                return xml, box_x, text_y, box_w, box_h
        if all_baselines:
            line_heights: list[float] = []
            desired_tops: list[float] = []
            for index, line in enumerate(lines):
                size = line.font_size or block.font_size or body_size
                height = round(size * 1.15, 2)
                if index < len(lines) - 1:
                    gap = float(baseline_values[index + 1]) - float(baseline_values[index])
                    if gap > 0.5:
                        height = min(height, max(size * 0.95, gap - 0.05))
                line_heights.append(height)
                desired_tops.append(
                    float(baseline_values[index]) - _word_baseline_offset(height)
                )
            box_y = desired_tops[0]
            box_h = max(
                bottom - box_y,
                last_bottom - box_y + lines[-1].font_size * 0.35,
                max(
                    desired_tops[i] + line_heights[i] for i in range(len(lines))
                )
                - box_y
                + lines[-1].font_size * 0.35,
            )
        for index, line in enumerate(lines):
            size = line.font_size or block.font_size or body_size
            lx0, ltop, lx1, lbottom = line.bbox
            if all_baselines:
                line_h = line_heights[index]
                if index == 0:
                    before = 0.0
                else:
                    before = max(
                        0.0,
                        desired_tops[index]
                        - (desired_tops[index - 1] + line_heights[index - 1]),
                    )
            else:
                line_h = max(lbottom - ltop, size * 1.02)
                before = max(0.0, ltop - box_y) if index == 0 else max(0.0, ltop - prev_top - prev_height)
            # Ensure baseline spacing never collapses below the natural line.
            indent = max(0.0, lx0 - box_x)
            right_indent = 0.0
            align = "left"
            if justified and index < len(lines) - 1:
                align = "justify"
                # Fill exactly to the original PDF line's right edge (VML text
                # box lines use page_width as their horizontal container width).
                right_indent = max(0.0, box_x + page_width - (lx1 + 0.4))
            char_spacing = 0
            if not (marker_tab and index == 0):
                char_spacing = _fit_line_spacing(
                    line, block, default_font, body_size, lx1 - lx0
                )
            runs_xml = _line_run_xml(
                line, block, default_font, body_size, char_spacing=char_spacing
            )
            tab_stop = 0.0
            tab_stops: list[tuple[float, str]] = []
            bullet_split = (
                _split_bullet_runs(line, block, default_font, body_size)
                if index == 0 and block.kind == "bullet"
                else None
            )
            if bullet_split is not None:
                marker_run, body_specs = bullet_split
                marker_xml = _styled_runs_xml(
                    [marker_run],
                    fallback_text=marker_run.text,
                    fallback_font=marker_run.font_name or default_font,
                    fallback_size=marker_run.font_size or body_size,
                    fallback_color=marker_run.color,
                )
                body_text = "".join(run.text or "" for run in body_specs)
                body_target = float(line.bbox[2]) - float(line.marker_body_x)
                body_font = line.font_name or block.font_name or default_font
                body_size = line.font_size or block.font_size or body_size
                body_measured = _measure_word_width(
                    body_text,
                    body_font,
                    body_size,
                    line.bold or block.bold,
                    line.italic or block.italic,
                )
                body_spacing = 0
                if (
                    body_measured is not None
                    and body_target > 0.0
                    and body_measured > body_target + 0.05
                    and body_text
                ):
                    body_spacing = max(
                        -80,
                        min(
                            -1,
                            math.floor(
                                (body_target - body_measured)
                                * 20.0
                                / max(len(body_text), 1)
                            ),
                        ),
                    )
                body_xml = _styled_runs_xml(
                    body_specs,
                    fallback_text=line.text,
                    fallback_font=body_font,
                    fallback_size=body_size,
                    fallback_color=line.color or block.color,
                    char_spacing=body_spacing,
                )
                runs_xml = marker_xml + f"<w:r {XML_NS}><w:tab/></w:r>" + body_xml
                if line.marker_body_x > box_x:
                    tab_stops.append((float(line.marker_body_x) - box_x, "left"))
            if toc_block:
                toc_split = _split_trailing_number_runs(line, block)
                if toc_split is not None:
                    runs_xml = _toc_line_runs_xml(
                        line, block, default_font, body_size, toc_split
                    )
                    tab_stops.append((max(1.0, lx1 - box_x), "right"))
                    align = "left"
                    right_indent = 0.0
                elif _line_stretch_amount(line, block, default_font, body_size) > 2.0:
                    align = "justify"
                    right_indent = max(0.0, box_x + page_width - (lx1 + 0.2))
                    char_spacing = 0
                    runs_xml = _line_run_xml(
                        line, block, default_font, body_size, char_spacing=0
                    )
            if marker_tab and index == 0:
                marker_body_x = block.marker_body_bbox[0] if block.marker_body_bbox else lx0
                tab_stop = max(1.0, marker_body_x - box_x)
                runs = list(line.runs)
                if runs and runs[0].text.strip().startswith(block.marker):
                    marker_run = TextRun(
                        text=runs[0].text.strip(),
                        font_name=runs[0].font_name,
                        font_size=runs[0].font_size,
                        bold=runs[0].bold,
                        italic=runs[0].italic,
                        underline=runs[0].underline,
                        color=runs[0].color,
                    )
                    marker_xml = _styled_runs_xml(
                        [marker_run],
                        fallback_text=block.marker,
                        fallback_font=default_font,
                        fallback_size=marker_run.font_size or body_size,
                        fallback_color=marker_run.color,
                    )
                    body_runs = runs[1:]
                    body_xml = _styled_runs_xml(
                        body_runs,
                        fallback_text=block.text,
                        fallback_font=block.font_name or default_font,
                        fallback_size=block.font_size or body_size,
                        fallback_bold=block.bold,
                        fallback_italic=block.italic,
                        fallback_color=block.color,
                    )
                    runs_xml = marker_xml + f"<w:r {XML_NS}><w:tab/></w:r>" + body_xml
            paragraphs.append(
                _paragraph_xml(
                    runs_xml,
                    align=align,
                    line_height=line_h,
                    line_rule="exact",
                    space_before=before,
                    left_indent=indent,
                    right_indent=right_indent,
                    tab_stop=tab_stop,
                    tab_stops=tab_stops,
                )
            )
            prev_top = ltop
            prev_height = line_h
        fill = block.background
    else:
        text = _display_text(block)
        if not text:
            return None
        if x1 <= x0 or bottom <= top:
            box_w = max(page_width - max(x0, 0.0), 72.0)
            box_h = max(body_size * 1.5, 12.0)
            box_x, box_y = max(x0, 0.0), max(top, 0.0)
        else:
            box_x, box_y = x0, top
            box_w = max(x1 - x0, 8.0)
            box_h = max(bottom - top, 4.0)
        slack = max(3.0, box_w * 0.06)
        if 5.0 <= block.font_size <= 72.0:
            size = block.font_size
        else:
            # Leave width slack for OCR blocks: tight OCR boxes and a wider
            # substituted font must not force an extra wrapped line. Estimate
            # the font size for the effective width so height still matches.
            size = estimate_font_size(text, box_w + slack, box_h, default=body_size)
        estimated_lines = _wrap_line_count(text, size, box_w + slack)
        align = block.align if block.align in ("left", "center", "right") else ""
        if not align and estimated_lines == 1 and box_w < page_width * 0.8:
            center = (x0 + x1) / 2.0
            if abs(center - page_width / 2.0) <= max(6.0, page_width * 0.025):
                align = "center"
                box_x = center - (box_w + slack) / 2.0
                box_w += slack
            elif page_width - x1 <= max(18.0, page_width * 0.12) and box_w < page_width * 0.55:
                align = "right"
                box_x = x0 - slack
                box_w += slack
            else:
                align = "left"
                box_w += slack
        else:
            align = align or "left"
            box_w += slack
        runs_xml = _styled_runs_xml(
            [],
            fallback_text=text,
            fallback_font=block.font_name or default_font,
            fallback_size=size,
            fallback_bold=block.bold,
            fallback_italic=block.italic,
            fallback_color=block.color,
        )
        line_h = max(size * 1.15, 1.0)
        paragraphs = [
            _paragraph_xml(
                runs_xml,
                align=align,
                line_height=line_h,
                line_rule="exact",
                space_before=0.0,
            )
        ]
        fill = block.background
    box_w = max(box_w, 1.0)
    box_h = max(box_h, 1.0)
    xml = _textbox_run_xml(
        shape_id,
        box_x,
        box_y,
        box_w,
        box_h,
        "".join(paragraphs),
        fill=fill,
        z_index=100 + shape_id,
        include_shapetype=include_shapetype,
    )
    return xml, box_x, box_y, box_w, box_h


def _toc_block_shapes(
    block: Block,
    page_width: float,
    body_size: float,
    default_font: str,
    shape_id: int,
    *,
    include_shapetype: bool,
) -> list[str] | None:
    """Render a multi-line TOC block as one justified paragraph plus
    separately positioned page-number boxes.

    A single Word paragraph can justify every wrapped TOC title line to the
    title column width, but page numbers sit in a right-hand column beyond that
    width. Putting them into the same paragraph with a tab stop causes Word to
    wrap the tab to the next line, so numbers are drawn in their own tiny VML
    boxes at the exact source baseline/x while the paragraph keeps the
    justified title/dot-leader lines.
    """
    lines = [line for line in block.lines if line.text.strip()]
    if len(lines) < 2 or any(not getattr(line, "baseline", 0.0) for line in lines):
        return None
    if not TOC_LEADER_RE.search(block.text or ""):
        return None
    if abs(float(block.rotation or 0.0)) >= 1.0:
        return None
    shapes: list[str] = []
    next_id = shape_id - 1
    for line in lines:
        next_id += 1
        size = line.font_size or block.font_size or body_size
        line_height = round(size * 1.15, 2)
        line_y = float(line.baseline) - _word_baseline_offset(line_height)
        split = _split_trailing_number_runs(line, block)
        if split is not None:
            kept, number_run = split
            runs_xml = _styled_runs_xml(
                kept,
                fallback_text=line.text,
                fallback_font=line.font_name or block.font_name or default_font,
                fallback_size=size,
                fallback_color=line.color or block.color,
                char_spacing=0,
            )
        else:
            runs_xml = _line_run_xml(
                line, block, default_font, body_size, char_spacing=0
            )
        stretched = split is None and _line_stretch_amount(
            line, block, default_font, body_size
        ) > 2.0
        line_x = float(line.bbox[0])
        line_w = max(page_width - line_x + 12.0, 24.0)
        if stretched:
            right_indent = max(0.0, line_x + page_width - (float(line.bbox[2]) + 0.4))
            para = _paragraph_xml(
                runs_xml + f"<w:r {XML_NS}><w:br/></w:r>",
                align="justify",
                line_height=line_height,
                line_rule="exact",
                space_before=0.0,
                right_indent=right_indent,
            )
            height = max(line_height * 2.0, 2.0)
        else:
            para = _paragraph_xml(
                runs_xml,
                align="left",
                line_height=line_height,
                line_rule="exact",
                space_before=0.0,
            )
            height = max(size * 1.6, line_height + size * 0.5)
        shapes.append(
            _textbox_run_xml(
                next_id,
                line_x,
                line_y,
                line_w,
                height,
                para,
                fill=block.background,
                z_index=100 + next_id,
                include_shapetype=include_shapetype and not shapes,
            )
        )
        if split is not None:
            next_id += 1
            number_size = (
                number_run.font_size or size
            )
            font = number_run.font_name or line.font_name or block.font_name or default_font
            numbered = number_run.text or ""
            measured = _measure_word_width(
                numbered, font, number_size, number_run.bold, number_run.italic
            )
            if measured is None:
                measured = max(number_size * 0.5 * len(numbered), number_size * 0.5)
            number_height = round(number_size * 1.15, 2)
            number_x = max(0.0, float(line.bbox[2]) - measured)
            number_y = float(line.baseline) - _word_baseline_offset(number_height)
            number_para = _paragraph_xml(
                _styled_runs_xml(
                    [number_run],
                    fallback_text=numbered,
                    fallback_font=font,
                    fallback_size=number_size,
                    fallback_color=line.color or block.color,
                    char_spacing=0,
                ),
                align="left",
                line_height=number_height,
                line_rule="exact",
                space_before=0.0,
            )
            shapes.append(
                _textbox_run_xml(
                    next_id,
                    number_x,
                    number_y,
                    measured + 6.0,
                    max(number_size * 2.0, number_height),
                    number_para,
                    z_index=100 + next_id,
                    include_shapetype=False,
                )
            )
    return shapes


# --------------------------------------------------------------------------- floating tables
def _layout_cell_line_pitch(cell: TableCell, n_lines: int, size: float) -> float | None:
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
            # Exact 1em leading (or slightly below when a cell's padding is
            # generous) still renders 5.8-12pt glyphs without clipping; the
            # old 1.05em floor fell back to 1.28em and overflowed fixed rows
            # (last visual line cut by the cell border).
            if size * 0.90 <= pitch <= size * 3.5:
                return pitch
    return round(size * 1.15, 2)


def _cell_paragraph_xml(
    cell: TableCell,
    fallback_font: str,
    fallback_size: float,
    *,
    use_line_pitch: bool = True,
    font_size_limit: float | None = None,
) -> str:
    align = cell.align if cell.align in ("left", "center", "right", "justify") else "left"
    if abs(float(cell.rotation or 0.0)) >= 1.0:
        align = "left"
    runs = cell.runs
    if font_size_limit is not None and runs:
        runs = [
            run
            if is_visual_line_break(run)
            else replace(
                run,
                font_size=min(run.font_size, font_size_limit) if run.font_size > 0 else run.font_size,
            )
            for run in runs
        ]
    fallback_size = (
        min(fallback_size, font_size_limit) if font_size_limit is not None else fallback_size
    )
    runs_xml = _styled_runs_xml(
        runs,
        fallback_text=cell.text,
        fallback_font=cell.font_name or fallback_font,
        fallback_size=cell.font_size or fallback_size,
        fallback_bold=cell.bold,
        fallback_italic=cell.italic,
        fallback_color=cell.color,
    )
    if "\n" in (cell.text or "") and not cell.runs:
        # OCR-reconstructed table cells keep original visual line breaks.
        pieces = []
        for part in sanitize_text(cell.text).split("\n"):
            piece = _run_xml(
                part,
                font=cell.font_name or fallback_font,
                size=cell.font_size or fallback_size,
                bold=cell.bold,
                italic=cell.italic,
                color=cell.color,
            )
            pieces.append(piece)
        runs_xml = "<w:r><w:br/></w:r>".join(pieces)
    if not cell.text and not runs_xml:
        runs_xml = ""
    size = cell.font_size or fallback_size
    if font_size_limit is not None:
        size = min(size, font_size_limit)
    n_lines = len(cell_visual_lines(cell))
    rotated = abs(float(cell.rotation or 0.0)) >= 1.0
    if rotated:
        pitch = _layout_cell_line_pitch(cell, n_lines, size) if use_line_pitch else None
        if pitch is None:
            pitch = round(size * 1.15, 2)
        return _paragraph_xml(
            runs_xml,
            align=align,
            line_height=pitch,
            line_rule="exact",
            left_indent=_clamp(cell.pad_bottom or 0.0, 0.0, 20.0),
        )
    pitch = _layout_cell_line_pitch(cell, n_lines, size) if use_line_pitch else None
    if pitch is not None:
        return _paragraph_xml(runs_xml, align=align, line_height=pitch, line_rule="exact")
    return _paragraph_xml(runs_xml, align=align, line_height=0.0, line_rule="auto")


def _table_xml(block: Block, body_size: float, default_font: str, *, page_has_background: bool = False) -> str | None:
    table: Table = block.table  # type: ignore[assignment]
    rows = table.normalized()
    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)
    if not n_rows or not n_cols:
        return None
    bbox = table.bbox or block.bbox
    if not bbox or len(bbox) != 4:
        return None
    bx0, btop, bx1, bbottom = (float(v) for v in bbox)
    if bx1 <= bx0 or bbottom <= btop:
        return None
    col_edges = [float(v) for v in table.col_edges] if len(table.col_edges) == n_cols + 1 else []
    row_edges = [float(v) for v in table.row_edges] if len(table.row_edges) == n_rows + 1 else []
    if not col_edges or any(col_edges[i + 1] <= col_edges[i] for i in range(n_cols)):
        col_edges = [bx0 + (bx1 - bx0) * i / n_cols for i in range(n_cols + 1)]
    if not row_edges or any(row_edges[i + 1] <= row_edges[i] for i in range(n_rows)):
        row_edges = [btop + (bbottom - btop) * i / n_rows for i in range(n_rows + 1)]
    col_ws = [max(1.0, col_edges[i + 1] - col_edges[i]) for i in range(n_cols)]
    row_hs = [max(1.0, row_edges[i + 1] - row_edges[i]) for i in range(n_rows)]
    table_x, table_y = col_edges[0], row_edges[0]
    table_w = sum(col_ws)
    total_twips = _twips(table_w)

    meta = table.cell_grid()
    native_meta = bool(meta)
    if meta:
        for r in range(n_rows):
            row_meta = meta[r]
            for c in range(n_cols):
                if row_meta[c] is None:
                    continue
                if not row_meta[c].text and c < len(rows[r]) and rows[r][c]:
                    row_meta[c].text = rows[r][c]
    else:
        meta = [
            [TableCell(text=rows[r][c] if c < len(rows[r]) else "") for c in range(n_cols)]
            for r in range(n_rows)
        ]

    # Map every grid slot to the cell origin that owns it (for merges).
    owner: list[list[tuple[int, int] | None]] = [[None] * n_cols for _ in range(n_rows)]
    for r in range(n_rows):
        for c in range(n_cols):
            cell = meta[r][c]
            if cell is None:
                continue
            rs = max(1, int(cell.rowspan or 1))
            cs = max(1, int(cell.colspan or 1))
            for rr in range(r, min(n_rows, r + rs)):
                for cc in range(c, min(n_cols, c + cs)):
                    owner[rr][cc] = (r, c)

    border_color = table.border_color
    if not native_meta and page_has_background:
        # The vector decoration layer already contains the original table
        # borders/fills from the PDF; adding default borders would double them.
        border_color = ""
    elif not border_color:
        border_color = "808080" if not native_meta else ""
    border_width = table.border_width or 0.5
    border_sz = max(2, min(48, round(border_width * 8)))
    if border_color:
        edge = (
            f'w:val="single" w:sz="{border_sz}" w:space="0" '
            f'w:color="{_hex(border_color, "808080")}"'
        )
        borders_xml = (
            f"<w:tblBorders><w:top {edge}/><w:left {edge}/><w:bottom {edge}/>"
            f"<w:right {edge}/><w:insideH {edge}/><w:insideV {edge}/></w:tblBorders>"
        )
    else:
        no_edge = 'w:val="nil" w:sz="0" w:space="0" w:color="auto"'
        borders_xml = (
            f"<w:tblBorders><w:top {no_edge}/><w:left {no_edge}/><w:bottom {no_edge}/>"
            f"<w:right {no_edge}/><w:insideH {no_edge}/><w:insideV {no_edge}/></w:tblBorders>"
        )

    rows_xml: list[str] = []
    first_left_mar: float | None = None
    for r in range(n_rows):
        cells_xml: list[str] = []
        c = 0
        while c < n_cols:
            origin = owner[r][c]
            if origin is None:
                origin = (r, c)
                cell = meta[r][c] or TableCell(text=rows[r][c] if c < len(rows[r]) else "")
                cell = meta[r][c] or cell
            else:
                cell = meta[origin[0]][origin[1]]
            if cell is None:
                cell = TableCell(text=rows[r][c] if c < len(rows[r]) else "")
                origin = (r, c)
            orow, ocol = origin
            colspan = max(1, int(cell.colspan or 1))
            rowspan = max(1, int(cell.rowspan or 1))
            if ocol < c:
                # Covered by a colspan originating left of this slot.
                c += 1
                continue
            if orow < r:
                # Vertical continuation of a merged cell.
                cell_w = sum(col_ws[c:c + colspan])
                tc_width = _twips(cell_w)
                span_xml = f'<w:gridSpan w:val="{colspan}"/>' if colspan > 1 else ""
                tcpr = (
                    f'<w:tcPr><w:tcW w:w="{tc_width}" w:type="dxa"/>{span_xml}'
                    '<w:vMerge/><w:tcMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
                    '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tcMar>'
                    '<w:vAlign w:val="center"/></w:tcPr>'
                )
                cells_xml.append(f"<w:tc>{tcpr}<w:p/></w:tc>")
                c += colspan
                continue

            cell_w = sum(col_ws[c:c + colspan])
            tc_width = _twips(cell_w)
            span_xml = f'<w:gridSpan w:val="{colspan}"/>' if colspan > 1 else ""
            vmerge_xml = '<w:vMerge w:val="restart"/>' if rowspan > 1 else ""
            fill = cell.fill
            shd_xml = (
                f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(fill)}"/>'
                if fill
                else ""
            )
            align = cell.align if cell.align in ("left", "center", "right", "justify") else "left"
            rotated_cell = abs(float(cell.rotation or 0.0)) >= 1.0
            bottom_mar = 0.0
            if native_meta:
                if rotated_cell:
                    # Rotated text: Word aligns the paragraph along the
                    # reading direction (bottom-to-top for btLr) and places
                    # the line box across the cell width from the left cell
                    # margin. Match the source baseline: the first line
                    # baseline sits B_rot(H) after the content edge, and the
                    # loose glyph box starts one ascender before it.
                    align = "left"
                    fallback_size = (
                        cell.font_size
                        if 4.0 <= (cell.font_size or 0.0) <= 72.0
                        else (
                            block.font_size
                            if 4.0 <= (block.font_size or 0.0) <= 72.0
                            else body_size
                        )
                    )
                    n_lines = len(cell_visual_lines(cell))
                    if n_lines > 1:
                        pitch = _layout_cell_line_pitch(cell, n_lines, fallback_size)
                        if pitch is None:
                            pitch = round(fallback_size * 1.15, 2)
                    else:
                        pitch = round(fallback_size * 1.15, 2)
                    target_x = (
                        float(cell.bbox[0]) if cell.bbox else float(col_edges[c])
                    ) + float(cell.pad_left or 0.0) + fallback_size * 1.04
                    b_off = 0.787 * pitch + 0.63
                    cell_left = float(cell.bbox[0]) if cell.bbox else float(col_edges[c])
                    left_mar = _clamp(
                        target_x - cell_left - b_off, 0.0, max(0.0, cell_w)
                    )
                    right_mar = 0.0
                    bottom_mar = 0.0
                elif align == "right":
                    left_mar = 0.0
                    right_mar = _clamp(cell.pad_right or 0.0, 0.0, 14.0)
                elif align == "center":
                    left_mar = right_mar = 0.0
                elif align == "justify":
                    left_mar = _clamp(cell.pad_left or 0.0, 0.0, 16.0)
                    right_mar = _clamp(cell.pad_right or 0.0, 0.0, 16.0)
                else:
                    left_mar = _clamp(cell.pad_left or 0.0, 0.0, 16.0)
                    right_mar = 0.0
            else:
                left_mar = right_mar = 2.0
            if r == 0 and c == 0:
                first_left_mar = left_mar
            tc_mar = (
                '<w:tcMar><w:top w:w="0" w:type="dxa"/>'
                f'<w:left w:w="{_twips(left_mar)}" w:type="dxa"/>'
                f'<w:bottom w:w="{_twips(bottom_mar)}" w:type="dxa"/>'
                f'<w:right w:w="{_twips(right_mar)}" w:type="dxa"/></w:tcMar>'
            )
            text_dir_xml = ""
            if abs((cell.rotation or 0.0) - 90.0) <= 5.0:
                text_dir_xml = '<w:textDirection w:val="btLr"/>'
            elif abs((cell.rotation or 0.0) - 270.0) <= 5.0:
                text_dir_xml = '<w:textDirection w:val="tbRl"/>'
            v_align = (
                "top"
                if rotated_cell
                else (cell.valign if cell.valign in ("top", "center", "bottom") else "center")
            )
            tcpr = (
                f'<w:tcPr><w:tcW w:w="{tc_width}" w:type="dxa"/>{span_xml}{vmerge_xml}'
                f"{shd_xml}{tc_mar}{text_dir_xml}<w:vAlign w:val=\"{v_align}\"/></w:tcPr>"
            )
            fallback_size = (
                cell.font_size
                if 4.0 <= (cell.font_size or 0.0) <= 72.0
                else (block.font_size if 4.0 <= (block.font_size or 0.0) <= 72.0 else body_size)
            )
            if not cell.text and not cell.runs and r < len(rows) and c < len(rows[r]):
                cell.text = rows[r][c]
            if not cell.font_size:
                cell.font_size = fallback_size
            cell_fit = None if abs(float(cell.rotation or 0.0)) >= 1.0 else _fit_cell_font_size(
                cell,
                cell.font_name or default_font,
                fallback_size,
                max(1.0, cell_w - left_mar - right_mar - 0.8),
            )
            p_xml = _cell_paragraph_xml(
                cell,
                default_font,
                fallback_size,
                use_line_pitch=not getattr(block, "ocr_line", False),
                font_size_limit=(
                    cell_fit if cell_fit is not None and cell_fit < (cell.font_size or fallback_size) else None
                ),
            )
            cells_xml.append(f"<w:tc>{tcpr}{p_xml}</w:tc>")
            c += colspan
        row_h = row_hs[r]
        rows_xml.append(
            '<w:tr><w:trPr>'
            f'<w:trHeight w:val="{_twips(row_h)}" w:hRule="exact"/>'
            '<w:cantSplit/></w:trPr>'
            + "".join(cells_xml)
            + "</w:tr>"
        )

    # Word places the first cell's content edge at tblpX (the left border sits
    # one cell margin further left); compensate the first cell's left padding
    # plus a measured 0.6pt rounding bias so Word/PDF coordinates agree.
    word_table_x = table_x + (first_left_mar or 0.0) + 0.34
    table_xml = (
        f'<w:tbl {nsdecls("w")}>'
        "<w:tblPr>"
        '<w:tblStyle w:val="TableGrid"/>'
        f'<w:tblpPr w:leftFromText="0" w:rightFromText="0" w:topFromText="0" '
        f'w:bottomFromText="0" w:vertAnchor="page" w:horzAnchor="page" '
        f'w:tblpX="{_twips(word_table_x)}" w:tblpY="{_twips(table_y - 0.26)}"/>'
        '<w:tblOverlap w:val="overlap"/>'
        f'<w:tblW w:w="{total_twips}" w:type="dxa"/>'
        '<w:jc w:val="left"/>'
        f"{borders_xml}"
        '<w:tblLayout w:type="fixed"/>'
        '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
        '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar>'
        '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="1" '
        'w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>'
        "</w:tblPr>"
        "<w:tblGrid>"
        + "".join(f'<w:gridCol w:w="{_twips(w)}"/>' for w in col_ws)
        + "</w:tblGrid>"
        + "".join(rows_xml)
        + "</w:tbl>"
    )
    return table_xml


# --------------------------------------------------------------------------- anchored pictures
def _anchor_picture(run, x: float, y: float, width: float, height: float, rel_height: int) -> None:
    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return
    anchor = parse_xml(
        (
            f'<wp:anchor {nsdecls("wp", "a", "pic", "r")} distT="0" distB="0" distL="0" distR="0" '
            'simplePos="0" relativeHeight="{rel}" behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1"/>'
        ).format(rel=rel_height)
    )
    simple_pos = parse_xml(f'<wp:simplePos {nsdecls("wp")} x="0" y="0"/>')
    anchor.append(simple_pos)
    pos_h = parse_xml(
        f'<wp:positionH {nsdecls("wp")} relativeFrom="page"><wp:posOffset>{_emu(x)}</wp:posOffset></wp:positionH>'
    )
    pos_v = parse_xml(
        f'<wp:positionV {nsdecls("wp")} relativeFrom="page"><wp:posOffset>{_emu(y)}</wp:posOffset></wp:positionV>'
    )
    anchor.append(pos_h)
    anchor.append(pos_v)
    extent = inline.find(qn("wp:extent"))
    if extent is not None:
        extent.set("cx", str(_emu(width)))
        extent.set("cy", str(_emu(height)))
        anchor.append(extent)
    effect = inline.find(qn("wp:effectExtent"))
    if effect is not None:
        anchor.append(effect)
    anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
    for tag in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
        child = inline.find(qn(tag))
        if child is not None:
            anchor.append(child)
    drawing.replace(inline, anchor)


def _picture_size(block: Block, page: Page) -> tuple[float, float, float, float]:
    x0, top, x1, bottom = (float(v) for v in block.bbox)
    page_w = float(page.width) if page.width > 0 else 595.0
    page_h = float(page.height) if page.height > 0 else 842.0
    if x1 <= x0 or bottom <= top:
        img = block.image
        w = float(img.width) if img and img.width else 200.0
        h = float(img.height) if img and img.height else 120.0
        scale = min(1.0, page_w / max(w, 1.0), page_h / max(h, 1.0))
        return 0.0, 0.0, w * scale, h * scale
    width = min(x1, page_w) - max(x0, 0.0)
    height = min(bottom, page_h) - max(top, 0.0)
    if width <= 1.0 or height <= 1.0:
        width, height = x1 - x0, bottom - top
    return max(0.0, x0), max(0.0, top), max(width, 1.0), max(height, 1.0)


# --------------------------------------------------------------------------- main
def render_layout_docx(doc: Document, out_path: str) -> str:
    d = DocxDocument()
    body_size, default_font = _style_defaults(doc)

    normal = d.styles["Normal"]
    normal.font.name = default_font
    normal.font.size = Pt(body_size)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    for level in range(1, 5):
        style = d.styles[f"Heading {level}"]
        style.font.name = default_font
        style.font.color.rgb = RGBColor(0, 0, 0)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine}, layout: exact)"
    d.core_properties.category = "PdfToAll DOCX layout"

    shape_id = 0
    shapetype_done = False

    def configure_section(section, page_w: float, page_h: float) -> None:
        section.orientation = WD_ORIENT.LANDSCAPE if page_w > page_h else WD_ORIENT.PORTRAIT
        section.page_width = Pt(page_w)
        section.page_height = Pt(page_h)
        section.left_margin = Pt(0)
        section.right_margin = Pt(0)
        section.top_margin = Pt(0)
        section.bottom_margin = Pt(0)
        section.header_distance = Pt(0)
        section.footer_distance = Pt(0)

    def append_table_element(element) -> None:
        body = d.element.body
        sect_pr = body.find(qn("w:sectPr"))
        if sect_pr is not None:
            sect_pr.addprevious(element)
        else:
            body.append(element)

    page_list = list(doc.pages) or [Page(number=1, width=595.0, height=842.0)]
    configure_section(d.sections[0], float(page_list[0].width) or 595.0, float(page_list[0].height) or 842.0)
    for index, page in enumerate(page_list):
        page_w = float(page.width) if page.width > 0 else 595.0
        page_h = float(page.height) if page.height > 0 else 842.0
        if index > 0:
            section = d.add_section(WD_SECTION.NEW_PAGE)
            configure_section(section, page_w, page_h)

        anchor_par = d.add_paragraph()
        anchor_par.paragraph_format.space_before = Pt(0)
        anchor_par.paragraph_format.space_after = Pt(0)
        anchor_par.paragraph_format.line_spacing = Pt(1)
        anchor_par.paragraph_format.left_indent = Pt(0)
        anchor_par.paragraph_format.right_indent = Pt(0)
        page_blocks = [*page.blocks, *page.furniture]

        # 0) Vector-only decoration layer (form lines, fills, table rules).
        if page.background is not None and page.background.data:
            run = anchor_par.add_run()
            run.add_picture(BytesIO(page.background.data), width=Pt(page_w), height=Pt(page_h))
            _anchor_picture(run, 0.0, 0.0, page_w, page_h, rel_height=1 + index * 1000)

        # 1) Images (behind text, page-relative).
        for block in page_blocks:
            if block.kind != "image" or not block.image or not block.image.data:
                continue
            x, y, width, height = _picture_size(block, page)
            run = anchor_par.add_run()
            run.add_picture(BytesIO(block.image.data), width=Pt(width), height=Pt(height))
            _anchor_picture(run, x, y, width, height, rel_height=100 + index * 1000 + shape_id)

        # 2) Text boxes.
        for block in page_blocks:
            if block.kind in ("table", "image"):
                continue
            if not (block.text or block.lines):
                continue
            shape_id += 1
            marker_xml = _bullet_marker_xml(block, shape_id)
            if marker_xml:
                with contextlib.suppress(Exception):
                    anchor_par._p.append(parse_xml(marker_xml))
            toc_shapes = _toc_block_shapes(
                block,
                page_w,
                body_size,
                default_font,
                shape_id,
                include_shapetype=not shapetype_done,
            )
            if toc_shapes:
                for offset, shape_xml in enumerate(toc_shapes):
                    try:
                        anchor_par._p.append(parse_xml(shape_xml))
                        shapetype_done = True
                    except Exception:
                        continue
                    if offset:
                        shape_id += 1
                continue
            result = _block_textbox_xml(
                block,
                page_w,
                body_size,
                default_font,
                shape_id,
                include_shapetype=not shapetype_done,
            )
            if result is None:
                continue
            xml, *_ = result
            shapetype_done = True
            try:
                anchor_par._p.append(parse_xml(xml))
            except Exception:
                continue

        # 3) Floating tables (kept as real tables).
        for block in page_blocks:
            if block.kind != "table" or not block.table or not block.table.rows:
                continue
            xml = _table_xml(
                block,
                body_size,
                default_font,
                page_has_background=page.background is not None and bool(page.background.data),
            )
            if not xml:
                continue
            try:
                append_table_element(parse_xml(xml))
            except Exception:
                continue

    d.save(out_path)
    return out_path
