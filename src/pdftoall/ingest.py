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
import re
import statistics
from dataclasses import dataclass

import pdfplumber

from .model import Block, Document, ImageAsset, Page, Table, sanitize_text

BULLET_PREFIXES = ("•", "·", "●", "▪", "-", "*", "\u2014", "\u2013")
DASH_MARKERS = ("-", "\u2013", "\u2014")
# ZapfDingbats/Symbol bullets render as ordinary letters ("l", "n", "u") in the
# text layer; pdfplumber reports them as their own short line.
BULLET_GLYPHS = {"l", "n", "u", "m", "q", "¡", "Ø", "·", "•"}
GAP_FACTOR = 1.55      # vertical gap / font size above which a new block starts
HEADING_RATIO = 1.18
EDGE_BAND = 0.08       # top/bottom page strip where running headers/footers live
NUMBERED_MARKER_RE = re.compile(r"^(\d{1,3}[.)])\s+")
PAGE_NUMBER_RE = re.compile(
    r"^(?:(?:page|стр\.?|страница)\s*)?\d+(?:\s*(?:/|of|из)\s*\d+)?$", re.IGNORECASE
)


def _clean_font_name(name: str) -> str:
    """Map common PDF PostScript font names to familiar Word font families."""
    raw = name.split("+")[-1].strip()
    low = raw.lower()
    if not raw:
        return ""
    if "times" in low:
        return "Times New Roman"
    if "arial" in low or "helvetica" in low:
        return "Arial"
    if "calibri" in low:
        return "Calibri"
    if "cambria" in low:
        return "Cambria"
    if "georgia" in low:
        return "Georgia"
    if "verdana" in low:
        return "Verdana"
    if "courier" in low:
        return "Courier New"
    return raw.split("-")[0] or raw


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
    font_name: str = ""


def _lines_from_chars(chars: list[dict], y_tol: float = 2.0) -> list[_Line]:
    """Group characters into visual lines, keeping font size and weight."""
    rows: list[list[dict]] = []
    for ch in sorted(chars, key=lambda c: (round(c["top"], 1), c["x0"])):
        if not ch.get("text", "").strip():
            continue
        for row in rows:
            if abs(row[-1]["top"] - ch["top"]) <= y_tol:
                row.append(ch)
                break
        else:
            rows.append([ch])

    lines: list[_Line] = []
    for row in rows:
        row.sort(key=lambda c: c["x0"])
        # rebuild text respecting spaces implied by gaps
        buf: list[str] = []
        for i, ch in enumerate(row):
            if i:
                prev = row[i - 1]
                gap = ch["x0"] - prev["x1"]
                if gap > max(1.0, ch["size"] * 0.22) and not buf[-1].endswith(" "):
                    buf.append(" ")
            buf.append(ch["text"])
        text = sanitize_text("".join(buf).strip())
        if not text:
            continue
        sizes = [c["size"] for c in row]
        fonts = [c.get("fontname", "") for c in row]
        font_counts: dict[str, int] = {}
        for font in fonts:
            cleaned = _clean_font_name(str(font or ""))
            if cleaned:
                font_counts[cleaned] = font_counts.get(cleaned, 0) + 1
        font_name = max(font_counts, key=font_counts.__getitem__) if font_counts else ""
        lines.append(
            _Line(
                text=text,
                x0=min(c["x0"] for c in row),
                x1=max(c["x1"] for c in row),
                top=min(c["top"] for c in row),
                bottom=max(c["bottom"] for c in row),
                size=round(statistics.median(sizes), 1),
                bold=sum("bold" in f.lower() for f in fonts) > len(fonts) / 2,
                font_name=font_name,
            )
        )
    lines.sort(key=lambda ln: (ln.top, ln.x0))
    for line in lines:
        if len(line.text) <= 2 and (line.text in BULLET_GLYPHS or "dingbat" in line.text.lower()):
            line.marker = True
    return _merge_markers(lines)


def _merge_markers(lines: list[_Line]) -> list[_Line]:
    """Fold a standalone bullet glyph into the text line that follows it."""
    out: list[_Line] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if line.marker and nxt is not None and abs(nxt.top - line.top) <= max(line.size, nxt.size) * 0.9:
            marker = line.text if line.text in BULLET_PREFIXES else "•"
            nxt.text = f"{marker} {nxt.text}"
            nxt.x0 = min(nxt.x0, line.x0)
            nxt.top = min(nxt.top, line.top)
            nxt.bottom = max(nxt.bottom, line.bottom)
            i += 2 if not nxt.marker else 1
            out.append(nxt)
            continue
        if line.marker:
            line.text = "•"
        out.append(line)
        i += 1
    return out


def _body_size(lines: list[_Line]) -> float:
    """Most common font size weighted by how much text it carries."""
    weight: dict[float, int] = {}
    for line in lines:
        if line.marker:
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
    ch = t[0]
    if ch not in BULLET_PREFIXES:
        return None
    rest = t[1:]
    if ch in DASH_MARKERS:
        # "-5 градусов" is a negative number, not a bullet.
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


def _strip_furniture(page_lines: list[list[_Line]], page_heights: list[float]) -> list[list[_Line]]:
    """Drop running headers/footers: page numbers, repeated edge text and tiny edge lines."""
    key_pages: dict[str, set[int]] = {}
    for index, lines in enumerate(page_lines):
        height = page_heights[index]
        for line in lines:
            if _is_edge_line(line, height):
                key_pages.setdefault(_furniture_key(line.text), set()).add(index)

    cleaned: list[list[_Line]] = []
    for index, lines in enumerate(page_lines):
        height = page_heights[index]
        inside = [ln for ln in lines if not _is_edge_line(ln, height)]
        body = _body_size(inside or lines)
        kept = []
        for line in lines:
            if _is_edge_line(line, height):
                key = _furniture_key(line.text)
                if len(key_pages.get(key, ())) >= 2:
                    continue
                if PAGE_NUMBER_RE.match(line.text.strip()):
                    continue
                if line.size < body * 0.95:
                    continue
            kept.append(line)
        cleaned.append(kept)
    return cleaned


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


def _blocks_from_lines(lines: list[_Line], body_size: float) -> list[Block]:
    blocks: list[Block] = []
    cur: list[_Line] = []

    def flush() -> None:
        if not cur:
            return
        text = " ".join(ln.text for ln in cur).strip()
        text = " ".join(text.split())
        size = statistics.median([ln.size for ln in cur])
        bold = all(ln.bold for ln in cur)
        marker = ""
        marked = _match_list_marker(text)
        if size >= body_size * HEADING_RATIO:
            ratio = size / body_size
            kind, level = "heading", (1 if ratio >= 1.65 else 2 if ratio >= 1.35 else 3)
        elif marked:
            marker, text = marked
            kind, level = "bullet", 0
        elif size < body_size * 0.9 and len(text) < 80 and text.lower().startswith(("figure", "fig.", "table", "рис", "табл")):
            kind, level = "caption", 0
        else:
            kind, level = "paragraph", 0
        if bold and kind == "paragraph" and len(text) < 90 and not text.endswith("."):
            kind, level = "heading", 3
        font_counts: dict[str, int] = {}
        for ln in cur:
            if ln.font_name:
                font_counts[ln.font_name] = font_counts.get(ln.font_name, 0) + 1
        font_name = max(font_counts, key=font_counts.__getitem__) if font_counts else ""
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
            )
        )

    for line in lines:
        if not cur:
            cur = [line]
            continue
        prev = cur[-1]
        gap = line.top - prev.bottom
        line_gap_ok = gap <= max(prev.size, line.size) * 0.95
        same_style = abs(line.size - prev.size) <= 0.6
        same_para = (
            line_gap_ok
            and same_style
            and not _is_bullet(line.text)
            and not prev.text.endswith(("!", "?"))
        )
        if same_para:
            cur.append(line)
        else:
            flush()
            cur = [line]
    flush()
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


def parse_pdf(path: str, engine: str = "native") -> Document:
    """Parse a born-digital PDF into the unified model."""
    raw_pages: list[tuple[int, float, float, list[_Line], list[Table], list[Block]]] = []
    with pdfplumber.open(path) as pdf:
        meta_title = (pdf.metadata or {}).get("Title") or ""
        for pno, page in enumerate(pdf.pages, start=1):
            text_chars = sum(1 for c in page.chars if str(c.get("text", "")).strip())
            words = page.chars
            tables: list[Table] = []
            table_boxes: list[tuple[float, float, float, float]] = []
            try:
                for found in page.find_tables():
                    rows = [
                        [sanitize_text(" ".join((c or "").split())) for c in row]
                        for row in found.extract()
                    ]
                    rows = [r for r in rows if any(cell for cell in r)]
                    if not rows:
                        continue
                    bbox = tuple(round(v, 2) for v in found.bbox)
                    tables.append(Table(rows=rows, bbox=bbox))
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

            raw_pages.append(
                (pno, float(page.width), float(page.height), _lines_from_chars(words), tables, images + vector_blocks)
            )

    cleaned_lines = _strip_furniture([r[3] for r in raw_pages], [r[2] for r in raw_pages])

    pages: list[Page] = []
    for (pno, width, height, _, tables, images), lines in zip(raw_pages, cleaned_lines, strict=True):
        body = _body_size(lines)
        blocks = _blocks_from_lines(lines, body)
        for t in tables:
            blocks.append(Block(kind="table", bbox=t.bbox or (0.0, 0.0, 0.0, 0.0), table=t))
        blocks.extend(images)
        blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))
        pages.append(Page(number=pno, width=width, height=height, blocks=blocks))

    doc = Document(pages=pages, source=path, engine=engine, title=sanitize_text(meta_title))
    chars = doc.char_count
    doc.scanned = chars < 40 * max(1, doc.page_count)
    return doc
