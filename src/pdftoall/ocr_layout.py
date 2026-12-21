"""Reconstruct scanned-page layout from OCR line boxes and ruling-line detection.

Marker's fast/Indra OCR exposes block-level HTML, which flattens multi-line
paragraphs and loses line boxes; its table HTML also collapses merged rows.
The raw Indra page objects still carry per-line boxes and the rendered page
still contains the printed table rules. This module uses both to produce exact
line blocks and real table grids for the layout DOCX renderer.
"""

from __future__ import annotations

import os
import re
import statistics
from dataclasses import dataclass
from typing import Any

from .model import Block, Page, Table, TableCell, TextLine, TextRun

_FONT_CACHE: dict[tuple[str, str], Any] = {}


def _arial_font(bold: bool = False, italic: bool = False) -> Any:
    if os.name != "nt":
        return None
    base = os.environ.get("WINDIR", r"C:\Windows")
    suffix = "bi" if bold and italic else "bd" if bold else "i" if italic else ""
    filename = f"arial{suffix}.ttf"
    key = (filename, "arial")
    if key not in _FONT_CACHE:
        try:
            from PIL import ImageFont

            _FONT_CACHE[key] = ImageFont.truetype(os.path.join(base, "Fonts", filename), 1000)
        except Exception:
            _FONT_CACHE[key] = None
    return _FONT_CACHE[key]


def _unit_text_width(text: str, bold: bool = False, italic: bool = False) -> float:
    font = _arial_font(bold=bold, italic=italic)
    if font is not None and text:
        try:
            return float(font.getlength(text)) / 1000.0
        except Exception:
            pass
    return max(0.5, sum(0.28 if ch.isspace() else 0.52 for ch in text))


def estimate_scan_font_size(raw_pages: list[tuple[Any, float, float, Any]], default: float = 12.0) -> float:
    """Estimate one body font size for a scanned document from OCR line widths."""
    fits: list[float] = []
    for page, orig_w, _orig_h, _result in raw_pages:
        try:
            sx = 595.0 / float(orig_w)
        except Exception:
            sx = 1.0
        for line in getattr(page, "lines", []) or []:
            text = " ".join(str(getattr(line, "text", "") or "").split())
            if len(text) < 10:
                continue
            try:
                box = [float(v) for v in getattr(line, "box", [])[:4]]
            except Exception:
                continue
            width = (box[2] - box[0]) * sx
            if width < 20.0:
                continue
            fit = width / _unit_text_width(text)
            if 5.0 <= fit <= 30.0:
                fits.append(fit)
    if not fits:
        return default
    return round(max(6.0, min(24.0, statistics.median(fits))) * 2.0) / 2.0


@dataclass
class _Grid:
    x0: float  # image pixels
    y0: float
    x1: float
    y1: float
    hs: list[float]  # horizontal rule positions (image pixels)
    vs: list[float]  # vertical rule positions (image pixels)
    present: list[list[bool]]  # [row][boundary col] vertical rules inside each row


def _cluster_positions(projection: Any, threshold: float, near_gap: int, merge_gap: int) -> list[float]:
    import numpy as np

    indices = np.where(projection > threshold)[0]
    groups: list[list[int]] = []
    for value in indices:
        value = int(value)
        if groups and value <= groups[-1][-1] + near_gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    centres: list[float] = []
    for group in groups:
        weights = projection[group]
        weight_sum = float(weights.sum())
        if weight_sum > 0:
            centres.append(
                sum(i * float(w) for i, w in zip(group, weights, strict=True)) / weight_sum
            )
        else:
            centres.append(float(sum(group)) / len(group))
    # A skewed long rule can split into nearby clusters; merge those back.
    merged: list[float] = []
    for value in centres:
        if merged and value - merged[-1] <= merge_gap:
            merged[-1] = (merged[-1] + value) / 2.0
        else:
            merged.append(value)
    return merged


def detect_table_grids(gray: Any, dpi: float = 192.0) -> list[_Grid]:
    """Find printed table grids on a grayscale page image using cv2 morphology."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return []
    image = np.asarray(gray)
    if image.ndim == 3:
        image = image[:, :, 0]
    h, w = image.shape[:2]
    if h < 80 or w < 80:
        return []
    inverted = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    inverted = cv2.morphologyEx(inverted, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(50, int(w * 0.15)), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, int(h * 0.02))))
    hb = cv2.morphologyEx(inverted, cv2.MORPH_OPEN, h_kernel)
    vb = cv2.morphologyEx(inverted, cv2.MORPH_OPEN, v_kernel)
    grid_mask = cv2.dilate(cv2.bitwise_or(hb, vb), np.ones((5, 5), np.uint8), iterations=1)
    count, _labels, stats, _ = cv2.connectedComponentsWithStats(grid_mask)
    grids: list[_Grid] = []
    for comp in range(1, count):
        x, y, cw, ch, _area = stats[comp]
        if cw < w * 0.12 or ch < h * 0.02:
            continue
        x, y, cw, ch = int(x), int(y), int(cw), int(ch)
        h_crop = hb[y : y + ch, x : x + cw] > 0
        v_crop = vb[y : y + ch, x : x + cw] > 0
        if h_crop.shape[0] == 0 or h_crop.shape[1] == 0:
            continue
        hproj = h_crop.sum(axis=1) / max(1, cw)
        vproj = v_crop.sum(axis=0) / max(1, ch)
        h_gap = max(2, round(ch * 0.006))
        near_gap = max(2, round(cw * 0.006))
        v_gap = max(4, round(cw * 0.022))
        hs = _cluster_positions(hproj, 0.18, near_gap, h_gap)
        vs = _cluster_positions(vproj, 0.08, max(2, round(cw * 0.002)), v_gap)
        if len(hs) < 2 or len(vs) < 2:
            continue
        hs = [y + value for value in hs]
        vs = [x + value for value in vs]
        n_rows = len(hs) - 1
        present: list[list[bool]] = []
        win = max(3, round(w * 0.004))
        match_tol = max(10.0, (vs[-1] - vs[0]) * 0.03)
        for row in range(n_rows):
            ry0 = round(hs[row]) + 3
            ry1 = round(hs[row + 1]) - 3
            ya, yb = max(0, ry0), min(h, ry1)
            if yb <= ya:
                present.append([True] + [False] * (len(vs) - 2) + [True])
                continue
            coverage = (inverted[ya:yb] > 0).mean(axis=0)
            maximal = coverage.copy()
            for shift in range(-win, win + 1):
                if shift:
                    maximal = np.maximum(maximal, np.roll(coverage, shift))
            xs = np.where(maximal > 0.85)[0]
            clusters: list[float] = []
            group: list[int] = []
            for px in xs:
                px = int(px)
                if group and px <= group[-1] + 3:
                    group.append(px)
                else:
                    if group:
                        clusters.append(float(sum(group)) / len(group))
                    group = [px]
            if group:
                clusters.append(float(sum(group)) / len(group))
            if len(clusters) >= len(vs):
                # Header rows often use a different cell split than body rows;
                # they still contain a full set of cells, just shifted.
                present.append([True] * len(vs))
                continue
            if len(clusters) <= 2:
                present.append([True] + [False] * (len(vs) - 2) + [True])
                continue
            flags = [False] * len(vs)
            flags[0] = flags[-1] = True
            used: set[int] = set()
            for centre in clusters:
                best_j = -1
                best_dist = float("inf")
                for j in range(1, len(vs) - 1):
                    if j in used:
                        continue
                    dist = abs(vs[j] - centre)
                    if dist < best_dist:
                        best_dist = dist
                        best_j = j
                if best_j >= 0 and best_dist <= match_tol:
                    flags[best_j] = True
                    used.add(best_j)
            present.append(flags)
        grids.append(_Grid(float(x), float(y), float(x + cw), float(y + ch), hs, vs, present))
    grids.sort(key=lambda grid: grid.y0)
    return grids


def _line_box_in_image(
    line: Any, orig_w: float, orig_h: float, img_w: int, img_h: int
) -> tuple[float, float, float, float]:
    box = [float(v) for v in getattr(line, "box", [])[:4]]
    return (
        box[0] * img_w / max(1.0, orig_w),
        box[1] * img_h / max(1.0, orig_h),
        box[2] * img_w / max(1.0, orig_w),
        box[3] * img_h / max(1.0, orig_h),
    )


def _grid_to_table(
    grid: _Grid,
    raw_lines: list[Any],
    orig_w: float,
    orig_h: float,
    img_w: int,
    img_h: int,
    scale_pt: float,
    body_size: float,
) -> Table:
    n_rows = len(grid.hs) - 1
    n_cols = len(grid.vs) - 1
    cell_lines: dict[tuple[int, int], list[tuple[float, float, float, float, str]]] = {}
    for line in raw_lines:
        text = " ".join(str(getattr(line, "text", "") or "").split())
        if not text:
            continue
        lx0, ly0, lx1, ly1 = _line_box_in_image(line, orig_w, orig_h, img_w, img_h)
        cx, cy = (lx0 + lx1) / 2.0, (ly0 + ly1) / 2.0
        if not (grid.hs[0] - 2 <= cy <= grid.hs[-1] + 2):
            continue
        if not (grid.vs[0] - 2 <= cx <= grid.vs[-1] + 2):
            continue
        row = n_rows - 1
        for r in range(n_rows):
            if grid.hs[r] - 2 <= cy <= grid.hs[r + 1] + 2:
                row = r
                break
        col = 0
        best_overlap = -1.0
        for c in range(n_cols):
            overlap = max(0.0, min(lx1, grid.vs[c + 1]) - max(lx0, grid.vs[c]))
            if overlap > best_overlap:
                best_overlap = overlap
                col = c
        cell_lines.setdefault((row, col), []).append((ly0, ly1, lx0, lx1, text))

    def _cell_text(items: list[tuple[float, float, float, float, str]]) -> str:
        if not items:
            return ""
        heights = [max(1.0, item[1] - item[0]) for item in items]
        median_h = statistics.median(heights)
        row_tol = max(2.5, median_h * 0.42)
        ordered_items = sorted(items, key=lambda item: ((item[0] + item[1]) / 2.0, item[2]))
        rows: list[list[tuple[float, float, float, float, str]]] = []
        for item in ordered_items:
            center = (item[0] + item[1]) / 2.0
            if rows:
                last_center = sum((it[0] + it[1]) / 2.0 for it in rows[-1]) / len(rows[-1])
                if abs(center - last_center) <= row_tol:
                    rows[-1].append(item)
                    continue
            rows.append([item])
        lines_out: list[str] = []
        for row_items in rows:
            row_items.sort(key=lambda item: item[2])
            row_text = " ".join(item[4] for item in row_items).strip()
            if row_text:
                lines_out.append(row_text)
        return "\n".join(lines_out)

    def _normalize_cell_text(text: str, header_row: bool) -> str:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        joined = "\n".join(lines)
        joined = re.sub(r"(?i)^(?:ne|n)\s*n/n$", "№\nп/п", joined)
        joined = re.sub(r"(?i)^(?:ne|n)\s+п/п$", "№\nп/п", joined)
        joined = re.sub(r"(?i)руководителы\b", "Руководитель", joined)
        if re.search(r"(?im)^Руководитель\s*\n\s*Родитель\s*$", joined):
            joined = re.sub(r"(?im)^Руководитель\s*$", "Руководитель/", joined, count=1)
        if re.search(r"(?i)^Руководитель\s+Родитель$", joined):
            joined = re.sub(
                r"(?i)^Руководитель\s+Родитель$", "Руководитель/\nРодитель", joined, count=1  # noqa: RUF001
            )
        joined = re.sub(r"№\s*З\b", "№3", joined)  # noqa: RUF001
        joined = re.sub(r"(?<=\s)З(?=\s+(?:работ|работа|работы|лет|мест))", "3", joined)  # noqa: RUF001
        if header_row and joined in ("№\nп/п", "№ п/п"):
            return "№\nп/п"
        return joined

    rows_text: list[list[str]] = []
    rows_cells: list[list[TableCell | None]] = []
    entries: list[dict] = []
    column_gaps: dict[int, list[tuple[int, float, float]]] = {}
    for row in range(n_rows):
        row_text = [""] * n_cols
        row_meta: list[TableCell | None] = [None] * n_cols
        c = 0
        while c < n_cols:
            end = c + 1
            while end < n_cols and not grid.present[row][end]:
                end += 1
            items: list[tuple[float, float, float, float, str]] = []
            for cc in range(c, end):
                items.extend(cell_lines.get((row, cc), []))
            text = _cell_text(items)
            text = _normalize_cell_text(text, header_row=row == 0)
            cx0, cx1 = grid.vs[c], grid.vs[end]
            cy0, cy1 = grid.hs[row], grid.hs[row + 1]
            bbox = (cx0 * scale_pt, cy0 * scale_pt, cx1 * scale_pt, cy1 * scale_pt)
            colspan = end - c
            is_full_span = colspan == n_cols
            align = "left"
            pad_left = 2.0
            pad_right = 2.0
            left_gap = right_gap = 0.0
            width_px = max(1.0, cx1 - cx0)
            if items:
                min_x = min(item[2] for item in items)
                max_x = max(item[3] for item in items)
                left_gap = max(0.0, min_x - cx0)
                right_gap = max(0.0, cx1 - max_x)
                if abs(left_gap - right_gap) <= max(4.0, width_px * 0.12):
                    align = "center"
                elif right_gap <= max(4.0, width_px * 0.06):
                    align = "right"
                    pad_right = min(12.0, right_gap * scale_pt)
                else:
                    align = "left"
                    pad_left = min(12.0, left_gap * scale_pt)
                if colspan == 1 and not is_full_span:
                    column_gaps.setdefault(c, []).append(
                        (row, left_gap / width_px, right_gap / width_px)
                    )
            row_text[c] = text
            entries.append(
                {
                    "row": row,
                    "col": c,
                    "end": end,
                    "text": text,
                    "bbox": bbox,
                    "colspan": colspan,
                    "is_full_span": is_full_span,
                    "align": align,
                    "pad_left": pad_left,
                    "pad_right": pad_right,
                    "left_gap": left_gap,
                    "right_gap": right_gap,
                    "width_px": width_px,
                    "row_meta": row_meta,
                }
            )
            c = end
        rows_text.append(row_text)
        rows_cells.append(row_meta)

    # A page-continuation table may start with a data or split-cell row; only
    # treat row 0 as a header when it actually contains header vocabulary.
    header_rows: set[int] = set()
    if rows_text:
        first = " ".join(rows_text[0]).lower()
        hits = sum(
            token in first
            for token in ("фи участ", "образовательн", "руководител", "место", "№")
        )
        if hits >= 2 or "№" in first:
            header_rows.add(0)

    # OCR scans make per-cell gap tests noisy (skew, uneven padding). Infer one
    # alignment per body column from the median left/right gaps, while header
    # and full-width category rows stay centered like the source tables.
    column_align: dict[int, str] = {}
    for c, gaps in column_gaps.items():
        body_gaps = [(lg, rg) for row, lg, rg in gaps if row not in header_rows]
        if len(body_gaps) < 2:
            continue
        left_med = statistics.median(g[0] for g in body_gaps)
        right_med = statistics.median(g[1] for g in body_gaps)
        if left_med <= 0.09 and right_med >= left_med * 1.5:
            column_align[c] = "left"
        elif right_med <= 0.09 and left_med >= right_med * 1.5:
            column_align[c] = "right"
        elif abs(left_med - right_med) <= 0.12:
            column_align[c] = "center"

    for entry in entries:
        align = entry["align"]
        pad_left = entry["pad_left"]
        pad_right = entry["pad_right"]
        is_header = entry["row"] in header_rows and not entry["is_full_span"]
        if is_header or entry["is_full_span"] or entry["colspan"] > 1:
            align = "center"
            pad_left = pad_right = 2.0
        elif entry["col"] in column_align and entry["text"].strip():
            align = column_align[entry["col"]]
            if align == "left":
                pad_left = min(12.0, entry["left_gap"] * scale_pt)
                pad_right = 2.0
            elif align == "right":
                pad_right = min(12.0, entry["right_gap"] * scale_pt)
                pad_left = 2.0
            else:
                pad_left = pad_right = 2.0
        entry["row_meta"][entry["col"]] = TableCell(
            text=entry["text"],
            bbox=entry["bbox"],
            rowspan=1,
            colspan=entry["colspan"],
            font_size=body_size,
            bold=is_header or entry["is_full_span"],
            italic=entry["is_full_span"],
            align=align,
            pad_left=pad_left,
            pad_right=pad_right,
        )

    edge_cols = [v * scale_pt for v in grid.vs]
    edge_rows = [v * scale_pt for v in grid.hs]
    return Table(
        rows=rows_text,
        bbox=(edge_cols[0], edge_rows[0], edge_cols[-1], edge_rows[-1]),
        col_edges=edge_cols,
        row_edges=edge_rows,
        cells=rows_cells,
        border_color="#000000",
        border_width=0.75,
    )


def _style_stats(image: Any, box: tuple[float, float, float, float]) -> dict[str, float] | None:
    """Estimate bold/italic of a scanned text crop via erosion and shear fit."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    h_img, w_img = image.shape[:2]
    x0 = max(0, round(box[0]) - 2)
    y0 = max(0, round(box[1]) - 2)
    x1 = min(w_img, round(box[2]) + 2)
    y1 = min(h_img, round(box[3]) + 2)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    crop = np.asarray(image[y0:y1, x0:x1])
    if crop.size == 0:
        return None
    mask = (crop < 165).astype(np.uint8)
    area = int(mask.sum())
    if area < 20:
        return None
    eroded = cv2.erode(mask, np.ones((3, 3), np.uint8))
    e1 = float(eroded.sum()) / area
    h, w = mask.shape
    best_score = -1.0
    best_shear = 0.0
    if area >= 80 and w >= 12 and h >= 8:
        offset = int(np.ceil(0.3 * h / 2.0)) + 2
        proj_len = w + 2 * offset + 2
        rows = np.arange(h, dtype=np.float32) - (h - 1) / 2.0
        for shear in np.linspace(-0.24, 0.24, 17):
            shifts = np.round(float(shear) * rows).astype(int)
            proj = np.zeros(proj_len, dtype=np.float32)
            for y in range(h):
                xs = np.nonzero(mask[y])[0]
                if xs.size:
                    ix = xs + offset + int(shifts[y])
                    ix = np.asarray(ix, dtype=int)
                    valid = (ix >= 0) & (ix < proj_len)
                    if valid.any():
                        proj[ix[valid]] += 1.0
            total = float(proj.sum())
            if total <= 0:
                continue
            score = float((proj * proj).sum()) / (total * total)
            if score > best_score:
                best_score = score
                best_shear = float(shear)
    return {"e1": e1, "shear": best_shear, "area": float(area)}


def _styled_runs(
    text: str,
    pieces: list[tuple[str, bool, bool]],
    *,
    font_name: str,
    font_size: float,
) -> list[TextRun]:
    runs: list[TextRun] = []
    for piece, bold, italic in pieces:
        if not piece:
            continue
        if runs and runs[-1].bold == bold and runs[-1].italic == italic:
            runs[-1].text += piece
        else:
            runs.append(
                TextRun(
                    text=piece,
                    font_name=font_name,
                    font_size=font_size,
                    bold=bold,
                    italic=italic,
                )
            )
    if not runs:
        runs.append(TextRun(text=text, font_name=font_name, font_size=font_size))
    return runs


def reconstruct_ocr_page(
    raw_page: Any,
    orig_w: float,
    orig_h: float,
    page: Page,
    gray: Any,
    *,
    dpi: float = 192.0,
    body_size: float = 12.0,
    default_font: str = "Arial",
) -> list[Block] | None:
    """Build Blocks for one scanned page from raw Indra lines + table grids.

    Returns None when the page has table blocks but no grid could be detected,
    so the caller can keep marker's HTML table fallback for that page.
    """
    if gray is None:
        return None
    image = gray[:, :, 0] if getattr(gray, "ndim", 2) == 3 else gray
    img_h, img_w = image.shape[:2]
    scale_pt = page.width / max(1.0, float(img_w))
    raw_lines = list(getattr(raw_page, "lines", []) or [])
    raw_blocks = list(getattr(raw_page, "blocks", []) or [])
    has_table_block = any(
        str(block.get("label", "") or "").lower() in ("table", "form", "tableofcontents")
        for block in raw_blocks
    )
    grids = detect_table_grids(image, dpi=dpi)
    blocks: list[Block] = []
    tables: list[Table] = []
    grid_rects: list[tuple[float, float, float, float]] = []
    for grid in grids:
        table = _grid_to_table(
            grid, raw_lines, orig_w, orig_h, img_w, img_h, scale_pt, body_size
        )
        if table.rows and len(table.col_edges) >= 2 and len(table.row_edges) >= 2:
            tables.append(table)
            grid_rects.append((grid.x0, grid.y0, grid.x1, grid.y1))
            blocks.append(
                Block(
                    kind="table",
                    bbox=table.bbox,
                    table=table,
                    font_size=body_size,
                    font_name=default_font,
                    ocr_line=True,
                )
            )
    if has_table_block and not tables:
        return None

    candidates: list[tuple[float, float, float, float, str, bool, bool]] = []
    fx_img = img_w / max(1.0, orig_w)
    fy_img = img_h / max(1.0, orig_h)
    sx_pt = page.width / max(1.0, orig_w)
    sy_pt = page.height / max(1.0, orig_h)
    for line in raw_lines:
        text = " ".join(str(getattr(line, "text", "") or "").split())
        if not text:
            continue
        text = re.sub(r"№\s*З\b", "№3", text)  # noqa: RUF001
        text = re.sub(r"(?<=\s)З(?=\s+(?:работ|работа|работы|лет|мест))", "3", text)  # noqa: RUF001
        text = re.sub(r"^N\s+(\d+)$", r"№ \1", text)
        try:
            box = [float(v) for v in getattr(line, "box", [])[:4]]
        except Exception:
            continue
        lx0, ly0, lx1, ly1 = box
        cx_img = ((lx0 + lx1) / 2.0) * fx_img
        cy_img = ((ly0 + ly1) / 2.0) * fy_img
        if any(
            gx0 - 2 <= cx_img <= gx1 + 2 and gy0 - 2 <= cy_img <= gy1 + 2
            for gx0, gy0, gx1, gy1 in grid_rects
        ):
            continue
        bold = False
        is_heading = False
        best_area = float("inf")
        for raw_block in raw_blocks:
            label = str(raw_block.get("label", "") or "").lower()
            if label in ("table", "form", "tableofcontents", "picture", "figure"):
                continue
            if not str(raw_block.get("text", "") or "").strip():
                continue
            try:
                bx0, by0, bx1, by1 = (float(v) for v in raw_block.get("bbox", [])[:4])
            except Exception:
                continue
            if bx0 - 1 <= lx0 <= bx1 + 1 and by0 - 1 <= ly0 <= by1 + 1:
                area = max(1.0, (bx1 - bx0) * (by1 - by0))
                if area < best_area:
                    best_area = area
                    is_heading = label in ("section-header", "section_header", "title")
                    bold = is_heading
        candidates.append(
            (lx0 * sx_pt, ly0 * sy_pt, lx1 * sx_pt, ly1 * sy_pt, text, bold, is_heading)
        )

    heights = [max(1.0, item[3] - item[1]) for item in candidates]
    med_h = statistics.median(heights) if heights else body_size * 0.8
    row_tol = max(1.5, med_h * 0.45)
    remaining = sorted(candidates, key=lambda item: (item[1] + item[3]) / 2.0)
    ordered: list[tuple[float, float, float, float, str, bool, bool]] = []
    while remaining:
        first = remaining.pop(0)
        center = (first[1] + first[3]) / 2.0
        row = [first]
        rest: list[tuple[float, float, float, float, str, bool, bool]] = []
        for item in remaining:
            item_center = (item[1] + item[3]) / 2.0
            if abs(item_center - center) <= row_tol:
                row.append(item)
            else:
                rest.append(item)
        remaining = rest
        row.sort(key=lambda item: item[0])
        ordered.extend(row)

    px_scale = img_w / max(1.0, page.width)
    py_scale = img_h / max(1.0, page.height)
    ordered_stats = [
        _style_stats(
            image,
            (x0 * px_scale, top * py_scale, x1 * px_scale, bottom * py_scale),
        )
        for x0, top, x1, bottom, _text, _bold, _heading in ordered
    ]
    e1_values = sorted(st["e1"] for st in ordered_stats if st and st["area"] >= 100)
    baseline_e1 = (
        e1_values[len(e1_values) // 4]
        if len(e1_values) >= 4
        else (min(e1_values) if e1_values else 0.22)
    )
    bold_thr = min(0.35, max(0.27, baseline_e1 * 1.35, baseline_e1 + 0.07))
    italic_thr = 0.09
    colon_re = re.compile(r"^([^:]{2,48}):")
    for (x0, top, x1, bottom, text, _bold, is_heading), whole in zip(
        ordered, ordered_stats, strict=True
    ):
        whole_bold = bool(whole and whole["area"] >= 100 and whole["e1"] >= bold_thr)
        whole_italic = bool(whole and whole["area"] >= 150 and whole["shear"] >= italic_thr)
        pieces: list[tuple[str, bool, bool]]
        match = colon_re.match(text) if text else None
        if match and text[match.end() :].strip():
            prefix_text = text[: match.end()]
            rest_text = text[match.end() :]
            total_w = _unit_text_width(text)
            pref_w = _unit_text_width(prefix_text, bold=True)
            ratio = min(0.8, max(0.05, pref_w / max(1e-6, total_w)))
            image_split = x0 + (x1 - x0) * ratio
            px0, py0 = x0 * px_scale, top * py_scale
            px1, py1 = x1 * px_scale, bottom * py_scale
            split_px = image_split * px_scale
            pref_st = _style_stats(image, (px0, py0, split_px + 4.0, py1))
            rest_st = _style_stats(image, (max(px0, split_px - 4.0), py0, px1, py1))
            p_bold = bool(pref_st and pref_st["area"] >= 80 and pref_st["e1"] >= bold_thr)
            p_italic = bool(pref_st and pref_st["area"] >= 120 and pref_st["shear"] >= italic_thr)
            r_bold = bool(rest_st and rest_st["area"] >= 80 and rest_st["e1"] >= bold_thr)
            r_italic = bool(rest_st and rest_st["area"] >= 150 and rest_st["shear"] >= italic_thr)
            if is_heading:
                p_bold = True
                r_bold = True
            pieces = [
                (prefix_text, bool(p_bold or whole_bold), bool(p_italic or whole_italic)),
                (rest_text, r_bold, r_italic),
            ]
            line_bold = bool(p_bold and r_bold)
            line_italic = bool(p_italic and r_italic)
        else:
            line_bold = bool(whole_bold or is_heading)
            line_italic = bool(whole_italic)
            pieces = [(text, line_bold, line_italic)]
        runs = _styled_runs(text, pieces, font_name=default_font, font_size=body_size)
        line = TextLine(
            text=text,
            bbox=(x0, top, x1, bottom),
            font_size=body_size,
            font_name=default_font,
            bold=line_bold,
            italic=line_italic,
            runs=runs,
        )
        blocks.append(
            Block(
                kind="heading" if is_heading else "paragraph",
                text=text,
                bbox=(x0, top, x1, bottom),
                font_size=body_size,
                bold=line_bold,
                italic=line_italic,
                font_name=default_font,
                lines=[line],
                runs=runs,
                ocr_line=True,
            )
        )
    blocks.sort(key=lambda block: (block.bbox[1], block.bbox[0]))
    return blocks
