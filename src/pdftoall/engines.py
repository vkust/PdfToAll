"""Engine registry and adapters.

The native engine is always available and MIT-clean. The neural engines
(docling, marker, MinerU) and the LibreOffice bridge are optional: each adapter
reports `available()` and raises a clear EngineError with an install hint
otherwise. Nothing here downloads models at import time.

Both neural adapters are split into a thin optional-dependency wrapper and a
pure model-building step so the conversion rules stay unit-testable in CI
without installing multi-GB frameworks.
"""

from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .ingest import attach_digital_images, attach_page_decorations
from .model import (
    Block,
    Document,
    ImageAsset,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
    sanitize_text,
)
from .ocr_layout import estimate_scan_font_size, reconstruct_ocr_page

DEFAULT_PAGE = (595.0, 842.0)
LIST_MARKERS = "\u2022\u25cf\u25aa\u25e6"
LIST_ITEM_RE = re.compile(rf"^\s*([{LIST_MARKERS}]|\d{{1,3}}[.)])\s+(.*)$", re.S)
LIST_SPLIT_RE = re.compile(rf"(?=(?:[{LIST_MARKERS}]|\b\d{{1,3}}[.)])\s)")
_HTML_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "section"}


class EngineError(RuntimeError):
    """Raised when an engine is missing or fails."""


@dataclass(frozen=True)
class EngineInfo:
    name: str
    label: str
    license: str
    kind: str            # "native" | "neural" | "office-bridge"
    notes: str
    parse: Callable[[str], Document] | None = None


def _module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def available_engines() -> dict[str, bool]:
    return {
        "native": True,
        "docling": _module("docling"),
        "marker": _module("marker"),
        "unidoc": _unidoc_bin() is not None,
    }


def get_engine(name: str) -> EngineInfo:
    if name not in ENGINES:
        raise EngineError(f"unknown engine '{name}'; known: {', '.join(ENGINES)}, auto")
    return ENGINES[name]


def select_auto_ocr_engine(available: dict[str, bool]) -> str | None:
    """Pick the first installed OCR engine for `auto` scans/images: marker, unidoc, docling."""
    for candidate in ("marker", "unidoc", "docling"):
        if available.get(candidate):
            return candidate
    return None


def resolve_engine(name: str, src: str) -> str:
    """Resolve `auto` via detect().

    Simple digital PDFs go to `unidoc` when its package/binary is installed, else
    `native`. Dominant merged forms stay `native` regardless of engines. Multi-column
    digital layouts prefer docling, then marker, then unidoc, then native. Scans prefer
    marker, then unidoc, then docling; never silently fall back to an empty native
    result for a scan when no OCR engine is installed. Only availability is checked:
    `auto` never downloads or installs engines/models.
    """
    if name != "auto":
        return name
    from .convert import detect  # local import: convert imports this module

    info = detect(src)
    scanned = bool(info.get("scanned"))
    multi_column = bool(info.get("multi_column"))
    if scanned:
        available = available_engines()
        candidate = select_auto_ocr_engine(available)
        if candidate:
            return candidate
        raise EngineError(
            "scanned PDF or image detected, but no OCR engine is installed; "
            "install pdftoall[docling] or pdftoall[marker], or install the UniDoc engine package"
        )
    if bool(info.get("dominant_merged_table")):
        return "native"
    available = available_engines()
    if not multi_column:
        return "unidoc" if available.get("unidoc") else "native"
    for candidate in ("docling", "marker", "unidoc"):
        if available.get(candidate):
            return candidate
    return "native"


# ---------------------------------------------------------------- native
def _parse_native(path: str) -> Document:
    from .ingest import parse_pdf

    return parse_pdf(path, engine="native")


# ---------------------------------------------------------------- shared helpers
def _pdf_page_info(path: str) -> tuple[list[tuple[float, float]], str]:
    """Real PDF page sizes and document title; cheap fallback if pdfplumber fails."""
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            sizes = [(float(p.width), float(p.height)) for p in pdf.pages]
            meta = pdf.metadata or {}
            title = sanitize_text(str(meta.get("Title") or "").strip())
        return sizes, title
    except Exception:
        return [], ""


# ---------------------------------------------------------------- docling
DEFAULT_OCR_LANGS = ("ru", "en")


def ocr_languages() -> list[str]:
    """OCR languages for docling/EasyOCR from `PDFTOALL_OCR_LANG` (comma-separated)."""
    raw = os.environ.get("PDFTOALL_OCR_LANG", "")
    langs: list[str] = []
    for part in raw.split(","):
        code = part.strip()
        if code and code not in langs:
            langs.append(code)
    return langs or list(DEFAULT_OCR_LANGS)


def _docling_bbox(box, page_height: float) -> tuple[float, float, float, float]:
    """docling provenance bboxes use a bottom-left origin; our model uses top-left."""
    if box is None:
        return (0.0, 0.0, 0.0, 0.0)
    left = float(getattr(box, "l", 0.0) or 0.0)
    top = float(getattr(box, "t", 0.0) or 0.0)
    right = float(getattr(box, "r", 0.0) or 0.0)
    bottom = float(getattr(box, "b", 0.0) or 0.0)
    origin = getattr(box, "coord_origin", None)
    origin_value = getattr(origin, "value", origin)
    bottom_left = (origin_value is None and top > bottom) or str(origin_value).upper().endswith("BOTTOMLEFT")
    if bottom_left:
        return (left, page_height - top, right, page_height - bottom)
    return (left, top, right, bottom)


def _docling_table_rows(item) -> list[list[str]]:
    data = getattr(item, "data", None)
    grid = getattr(data, "grid", None) or []
    rows: list[list[str]] = []
    for row in grid:
        cells = [sanitize_text(str(getattr(cell, "text", "") or "")) for cell in row]
        if any(cell.strip() for cell in cells):
            rows.append(cells)
    return rows


def _docling_block(
    item, label: str, bbox: tuple[float, float, float, float], dl_doc=None
) -> Block | None:
    if label in ("page_header", "page_footer", "chart", "form"):
        return None
    if label == "picture":
        if dl_doc is None:
            return None
        try:
            pil_image = item.get_image(dl_doc)
            if pil_image is None:
                return None
            buffer = io.BytesIO()
            pil_image.convert("RGB").save(buffer, format="PNG", optimize=True)
            data = buffer.getvalue()
            return Block(
                kind="image",
                bbox=bbox,
                image=ImageAsset(data=data, ext="png", width=int(pil_image.width), height=int(pil_image.height)),
            )
        except Exception:
            return None
    text = sanitize_text(str(getattr(item, "text", "") or "")).strip()
    if label == "table":
        rows = _docling_table_rows(item)
        if not rows:
            return None
        return Block(kind="table", bbox=bbox, table=Table(rows=rows, bbox=bbox))
    if label == "title":
        return Block(kind="heading", text=text, bbox=bbox, level=1) if text else None
    if label == "section_header":
        try:
            level = int(getattr(item, "level", 1) or 1)
        except (TypeError, ValueError):
            level = 1
        level = min(max(level, 1), 4)
        return Block(kind="heading", text=text, bbox=bbox, level=level) if text else None
    if label == "list_item":
        enumerated = bool(getattr(item, "enumerated", False))
        marker = sanitize_text(str(getattr(item, "marker", "") or "")).strip()
        if enumerated:
            if not marker or not marker[:1].isdigit():
                marker = "1."
        else:
            marker = marker or "\u2022"
        return Block(kind="bullet", text=text, bbox=bbox, marker=marker) if text else None
    if label == "caption":
        return Block(kind="caption", text=text, bbox=bbox) if text else None
    if text:
        return Block(kind="paragraph", text=text, bbox=bbox)
    return None


def _document_from_docling(
    dl_doc,
    path: str,
    page_sizes: list[tuple[float, float]] | None = None,
    title: str = "",
) -> Document:
    """Convert a docling `DoclingDocument` into our model (pure function, testable)."""
    page_sizes = page_sizes or []
    page_map: dict[int, tuple[float, float]] = {}
    for page_no, page_item in (getattr(dl_doc, "pages", None) or {}).items():
        size = getattr(page_item, "size", None)
        if size is not None:
            page_map[int(page_no)] = (float(size.width), float(size.height))
    for index, size in enumerate(page_sizes, start=1):
        page_map.setdefault(index, size)

    items = list(dl_doc.iterate_items())
    max_page = max([len(page_sizes), *page_map.keys()], default=0)
    for item, _ in items:
        prov = getattr(item, "prov", None) or []
        if prov:
            with contextlib.suppress(TypeError, ValueError):
                max_page = max(max_page, int(getattr(prov[0], "page_no", 1) or 1))
    max_page = max(max_page, 1)

    pages: list[Page] = []
    for number in range(1, max_page + 1):
        width, height = page_map.get(number, DEFAULT_PAGE)
        pages.append(Page(number=number, width=width, height=height))

    for item, _ in items:
        raw_label = getattr(item, "label", None)
        label = str(getattr(raw_label, "value", raw_label) or "text").lower()
        prov = getattr(item, "prov", None) or []
        page_no = 1
        bbox = (0.0, 0.0, 0.0, 0.0)
        if prov:
            try:
                page_no = max(1, int(getattr(prov[0], "page_no", 1) or 1))
            except (TypeError, ValueError):
                page_no = 1
            page_no = min(page_no, max_page)
            bbox = _docling_bbox(getattr(prov[0], "bbox", None), pages[page_no - 1].height)
        block = _docling_block(item, label, bbox, dl_doc)
        if block is not None:
            pages[page_no - 1].blocks.append(block)
        elif label in ("page_header", "page_footer"):
            text = sanitize_text(str(getattr(item, "text", "") or "")).strip()
            if text:
                pages[page_no - 1].furniture.append(
                    Block(kind="footer", text=text, bbox=bbox)
                )

    doc = Document(pages=pages, source=path, engine="docling", title=sanitize_text(title))
    doc.scanned = doc.char_count < 40 * max(1, doc.page_count)
    return doc


def _docling_pipeline_options():
    from docling.datamodel.pipeline_options import PdfPipelineOptions

    opts = PdfPipelineOptions()
    opts.do_ocr = True
    opts.generate_picture_images = True
    opts.images_scale = 1.0
    langs = ocr_languages()
    if _module("easyocr"):
        from docling.datamodel.pipeline_options import EasyOcrOptions

        opts.ocr_options = EasyOcrOptions(lang=langs)
    elif _module("rapidocr"):
        from docling.datamodel.pipeline_options import RapidOcrOptions

        opts.ocr_options = RapidOcrOptions(lang=["cyrillic"], backend="torch")
    return opts


def _parse_docling(path: str) -> Document:
    """docling -> Document: reading order, tables, headings/lists, geometry (Y flipped)."""
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except Exception as exc:  # pragma: no cover - optional dep
        raise EngineError("docling not installed: pip install 'pdftoall[docling]'") from exc

    try:
        page_sizes, title = _pdf_page_info(path)
        opts = _docling_pipeline_options()
        converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        result = converter.convert(path)
        doc = _document_from_docling(result.document, path, page_sizes, title)
        skip = [
            [block.bbox for block in page.blocks if block.kind == "image" and block.bbox]
            for page in doc.pages
        ]
        return attach_page_decorations(doc, path, skip_boxes_by_page=skip)
    except EngineError:
        raise
    except Exception as exc:
        raise EngineError(f"docling failed to parse PDF: {exc}") from exc


# ---------------------------------------------------------------- marker
class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip += 1
        elif self.skip == 0 and tag in _HTML_BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif self.skip == 0 and tag in _HTML_BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self.skip == 0:
            self.parts.append(data)


def _html_text(html: str) -> str:
    parser = _TextHTMLParser()
    parser.feed(html or "")
    parser.close()
    return sanitize_text(" ".join("".join(parser.parts).split()))


class _TableHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.span = 1

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            if self.row is None:
                self.row = []
            self.cell = []
            attr_map = {key.lower(): value for key, value in attrs}
            try:
                self.span = max(1, int(attr_map.get("colspan") or 1))
            except (TypeError, ValueError):
                self.span = 1
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            text = " ".join("".join(self.cell).split())
            self.row.append(sanitize_text(text))
            self.row.extend([""] * (self.span - 1))
            self.cell = None
            self.span = 1
        elif tag == "tr" and self.row is not None:
            if any(cell.strip() for cell in self.row):
                self.rows.append(self.row)
            self.row = None

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell.append(data)


def _html_table_rows(html: str) -> list[list[str]]:
    parser = _TableHTMLParser()
    parser.feed(html or "")
    parser.close()
    return parser.rows


def _marker_list_items(html: str) -> list[tuple[str, str]]:
    li_chunks = re.findall(r"<li[^>]*>(.*?)</li>", html or "", flags=re.I | re.S)
    if li_chunks:
        raw_items = [_html_text(chunk) for chunk in li_chunks]
    else:
        text = _html_text(html)
        raw_items = [part.strip() for part in LIST_SPLIT_RE.split(text) if part.strip()] if text else []
    items: list[tuple[str, str]] = []
    for raw in raw_items:
        match = LIST_ITEM_RE.match(raw)
        if match:
            marker_raw, body = match.group(1), match.group(2)
            marker = "\u2022" if marker_raw in LIST_MARKERS else marker_raw
            body = " ".join(body.split())
        else:
            marker, body = "\u2022", " ".join(raw.split())
        if body:
            items.append((marker, sanitize_text(body)))
    return items


def _marker_bbox(raw, sx: float, sy: float, ox: float = 0.0, oy: float = 0.0) -> tuple[float, float, float, float]:
    if not raw or len(raw) < 4:
        return (0.0, 0.0, 0.0, 0.0)
    try:
        x0, y0, x1, y1 = (float(value) for value in raw[:4])
    except (TypeError, ValueError):
        return (0.0, 0.0, 0.0, 0.0)
    return ((x0 - ox) * sx, (y0 - oy) * sy, (x1 - ox) * sx, (y1 - oy) * sy)


def _marker_blocks(block: dict, sx: float, sy: float, ox: float, oy: float) -> list[Block]:
    btype = str(block.get("block_type") or "").lower()
    html = str(block.get("html") or "")
    bbox = _marker_bbox(block.get("bbox"), sx, sy, ox, oy)
    if btype in ("picture", "figure", "diagram", "image"):
        return []
    if btype in ("listgroup", "list_group", "list"):
        items = _marker_list_items(html)
        if not items:
            text = _html_text(html)
            return [Block(kind="paragraph", text=text, bbox=bbox)] if text else []
        x0, y0, x1, y1 = bbox
        item_h = (y1 - y0) / len(items)
        return [
            Block(kind="bullet", text=text, bbox=(x0, y0 + i * item_h, x1, y0 + (i + 1) * item_h), marker=marker)
            for i, (marker, text) in enumerate(items)
        ]
    if btype in ("listitem", "list_item"):
        text = _html_text(html)
        return [Block(kind="bullet", text=text, bbox=bbox, marker="\u2022")] if text else []
    if btype == "table":
        rows = _html_table_rows(html)
        if rows:
            return [Block(kind="table", bbox=bbox, table=Table(rows=rows, bbox=bbox))]
        text = _html_text(html)
        return [Block(kind="paragraph", text=text, bbox=bbox)] if text else []
    if btype in ("sectionheader", "section_header", "title"):
        text = _html_text(html)
        if not text:
            return []
        match = re.search(r"<h([1-6])\b", html, flags=re.I)
        level = min(max(int(match.group(1)) if match else 1, 1), 4)
        return [Block(kind="heading", text=text, bbox=bbox, level=level)]
    if btype == "caption":
        text = _html_text(html)
        return [Block(kind="caption", text=text, bbox=bbox)] if text else []
    text = _html_text(html)
    return [Block(kind="paragraph", text=text, bbox=bbox)] if text else []


def _append_marker_json_page(page_raw: dict, page: Page) -> None:
    if not isinstance(page_raw, dict):
        return
    raw_bbox = page_raw.get("bbox") or [0.0, 0.0, page.width, page.height]
    try:
        bw = float(raw_bbox[2]) - float(raw_bbox[0])
        bh = float(raw_bbox[3]) - float(raw_bbox[1])
        ox, oy = float(raw_bbox[0]), float(raw_bbox[1])
    except (TypeError, ValueError, IndexError):
        bw, bh, ox, oy = page.width, page.height, 0.0, 0.0
    sx = page.width / bw if bw > 0 else 1.0
    sy = page.height / bh if bh > 0 else 1.0
    for block_raw in page_raw.get("children") or []:
        if isinstance(block_raw, dict):
            page.blocks.extend(_marker_blocks(block_raw, sx, sy, ox, oy))


def _document_from_marker_pages(
    page_dicts: list[dict],
    path: str,
    page_sizes: list[tuple[float, float]] | None = None,
    title: str = "",
) -> Document:
    """Convert marker JSON-renderer pages (top-left bboxes) into our model."""
    page_sizes = page_sizes or []
    page_count = max(len(page_dicts), len(page_sizes), 1)
    pages: list[Page] = []
    for index in range(page_count):
        if index < len(page_sizes):
            width, height = page_sizes[index]
        else:
            raw_bbox = (page_dicts[index].get("bbox") if index < len(page_dicts) else None) or [0, 0, *DEFAULT_PAGE]
            width = float(raw_bbox[2]) - float(raw_bbox[0]) if len(raw_bbox) >= 4 else DEFAULT_PAGE[0]
            height = float(raw_bbox[3]) - float(raw_bbox[1]) if len(raw_bbox) >= 4 else DEFAULT_PAGE[1]
        pages.append(Page(number=index + 1, width=width, height=height))

    for index, page_raw in enumerate(page_dicts):
        if index < len(pages):
            _append_marker_json_page(page_raw, pages[index])

    doc = Document(pages=pages, source=path, engine="marker", title=sanitize_text(title))
    doc.scanned = doc.char_count < 40 * max(1, doc.page_count)
    return doc


def _document_from_marker_capture(
    page_dicts: list[dict],
    captured: list[tuple[object, float, float, object]],
    path: str,
    page_sizes: list[tuple[float, float]] | None,
    title: str,
    work_path: str | None = None,
) -> Document:
    """Rebuild OCR pages from raw Indra lines + detected table rules."""
    page_sizes = page_sizes or []
    page_count = max(len(page_dicts), len(page_sizes), 1)
    pages: list[Page] = []
    for index in range(page_count):
        if index < len(page_sizes):
            width, height = page_sizes[index]
        else:
            raw_bbox = (page_dicts[index].get("bbox") if index < len(page_dicts) else None) or [0, 0, *DEFAULT_PAGE]
            width = float(raw_bbox[2]) - float(raw_bbox[0]) if len(raw_bbox) >= 4 else DEFAULT_PAGE[0]
            height = float(raw_bbox[3]) - float(raw_bbox[1]) if len(raw_bbox) >= 4 else DEFAULT_PAGE[1]
        pages.append(Page(number=index + 1, width=width, height=height))

    body_size = estimate_scan_font_size(captured)
    pdf_doc = None
    try:
        import numpy as np  # type: ignore
        import pypdfium2 as pdfium  # type: ignore

        pdf_doc = pdfium.PdfDocument(str(work_path or path))
    except Exception:
        np = None  # type: ignore[assignment]
        pdf_doc = None

    try:
        for index in range(page_count):
            page = pages[index]
            used_ocr = False
            if index < len(captured):
                raw_page, orig_w, orig_h, _result = captured[index]
                source = str(getattr(raw_page, "source", "") or "").lower()
                if source and source not in ("text", "hybrid"):
                    gray = None
                    if pdf_doc is not None and np is not None and index < len(pdf_doc):
                        try:
                            rendered = pdf_doc[index].render(scale=192.0 / 72.0).to_pil().convert("L")
                            gray = np.asarray(rendered)
                        except Exception:
                            gray = None
                    blocks = reconstruct_ocr_page(
                        raw_page,
                        float(orig_w),
                        float(orig_h),
                        page,
                        gray,
                        dpi=192.0,
                        body_size=body_size,
                    )
                    if blocks is not None:
                        page.blocks.extend(blocks)
                        used_ocr = True
            if not used_ocr and index < len(page_dicts):
                _append_marker_json_page(page_dicts[index], page)
    finally:
        if pdf_doc is not None:
            with contextlib.suppress(Exception):
                pdf_doc.close()

    doc = Document(pages=pages, source=path, engine="marker", title=sanitize_text(title))
    doc.scanned = doc.char_count < 40 * max(1, doc.page_count)
    return doc


def _pdf_scan_flags(path: str) -> list[bool]:
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            return [len(p.chars or []) < 40 for p in pdf.pages]
    except Exception:
        return []


def _prepare_scan_pdf(path: str) -> tuple[str, str | None]:
    """Preprocess fully scanned PDFs for OCR and return (input_path, temp_path).

    The blue channel suppresses blue ink stamps/signatures while keeping black
    text dark; autocontrast cleans the scanned paper background. Marker then
    sees a clean scan instead of a colored stamp overlapping the header text.
    """
    flags = _pdf_scan_flags(path)
    if not flags or not all(flags) or len(flags) > 100:
        return path, None
    temp_path: str | None = None
    try:
        import tempfile

        import pypdfium2 as pdfium  # type: ignore
        from PIL import ImageOps  # type: ignore

        pdf = pdfium.PdfDocument(str(path))
        pages = []
        try:
            for index in range(len(pdf)):
                rendered = pdf[index].render(scale=300.0 / 72.0).to_pil().convert("RGB")
                _red, _green, blue = rendered.split()
                pages.append(ImageOps.autocontrast(blue))
        finally:
            pdf.close()
        if not pages:
            return path, None
        with tempfile.NamedTemporaryFile(prefix="pdftoall-scan-", suffix=".pdf", delete=False) as tmp:
            temp_path = tmp.name
        pages[0].save(
            temp_path,
            "PDF",
            save_all=True,
            append_images=pages[1:],
            resolution=300.0,
        )
        return temp_path, temp_path
    except Exception:
        if temp_path:
            with contextlib.suppress(Exception):
                os.unlink(temp_path)
        return path, None


def _parse_marker(path: str) -> Document:
    """marker -> Document: JSON renderer keeps per-block geometry and HTML tables."""
    try:
        from marker.converters.pdf import PdfConverter  # type: ignore
        from marker.models import create_model_dict  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dep
        raise EngineError("marker not installed: pip install 'pdftoall[marker]'") from exc

    captured: list[tuple[object, float, float, object]] = []
    patched_cls = None
    original_method = None
    try:
        from marker.ocr.indra import IndraRecognitionPredictor  # type: ignore

        original_method = IndraRecognitionPredictor._page_to_ocr_result

        def _capture_method(self, page, orig_w, orig_h):
            result = original_method(self, page, orig_w, orig_h)
            captured.append((page, float(orig_w), float(orig_h), result))
            return result

        IndraRecognitionPredictor._page_to_ocr_result = _capture_method
        patched_cls = IndraRecognitionPredictor
    except Exception:
        captured = []
        patched_cls = None
        original_method = None

    input_path, temp_path = _prepare_scan_pdf(path)
    try:
        page_sizes, title = _pdf_page_info(path)
        converter = PdfConverter(artifact_dict=create_model_dict(), renderer="marker.renderers.json.JSONRenderer")
        try:
            rendered = converter(input_path)
        finally:
            if patched_cls is not None and original_method is not None:
                patched_cls._page_to_ocr_result = original_method
        pages_raw = getattr(rendered, "children", None) or []
        page_dicts = [page.model_dump() if hasattr(page, "model_dump") else page for page in pages_raw]
        if not page_dicts:
            raise EngineError("marker returned no pages")
        if captured and len(captured) == len(page_dicts):
            doc = _document_from_marker_capture(
                page_dicts, captured, path, page_sizes, title, work_path=input_path
            )
        else:
            doc = _document_from_marker_pages(page_dicts, path, page_sizes, title)
        attach_digital_images(doc, path)
        skip = [
            [block.bbox for block in page.blocks if block.kind == "image" and block.bbox]
            for page in doc.pages
        ]
        return attach_page_decorations(doc, path, skip_boxes_by_page=skip)
    except EngineError:
        raise
    except Exception as exc:
        raise EngineError(f"marker failed to parse PDF: {exc}") from exc
    finally:
        if temp_path:
            with contextlib.suppress(Exception):
                os.unlink(temp_path)


# ---------------------------------------------------------------- unidoc
UNIDOC_SCHEMA = "pdftoall-document/1"
UNIDOC_TIMEOUT_DEFAULT = 600.0
_BLOCK_KINDS = {"heading", "paragraph", "bullet", "table", "caption", "image", "footer"}


def _unidoc_timeout() -> float:
    """Subprocess timeout in seconds from `UNIDOC_TIMEOUT` (default 600).

    A malformed/non-positive value falls back to the default instead of
    breaking conversion on a typo in the environment.
    """
    raw = os.environ.get("UNIDOC_TIMEOUT", "").strip()
    if not raw:
        return UNIDOC_TIMEOUT_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        return UNIDOC_TIMEOUT_DEFAULT
    if not math.isfinite(value) or value <= 0:
        return UNIDOC_TIMEOUT_DEFAULT
    return value


def _unidoc_float(value, default: float = 0.0, what: str = "number") -> float:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise EngineError(f"invalid unidoc {what}: {value!r}") from exc
    if not math.isfinite(number):
        raise EngineError(f"invalid unidoc {what}: non-finite value")
    return number


def _unidoc_int(value, default: int = 0, what: str = "integer", minimum: int | None = None) -> int:
    if value is None or value == "":
        number = default
    else:
        try:
            as_float = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise EngineError(f"invalid unidoc {what}: {value!r}") from exc
        if not math.isfinite(as_float):
            raise EngineError(f"invalid unidoc {what}: non-finite value")
        try:
            number = int(as_float)
        except (OverflowError, ValueError) as exc:
            raise EngineError(f"invalid unidoc {what}: out of range") from exc
    if minimum is not None and number < minimum:
        number = minimum
    return number


def _unidoc_json_constant(token: str):
    raise ValueError(f"non-finite JSON number: {token}")


def _unidoc_error_text(raw_err) -> str:
    stderr = raw_err.decode("utf-8", "replace") if isinstance(raw_err, (bytes, bytearray)) else str(raw_err or "")
    text = stderr.strip()
    if text.startswith("error:"):
        text = text[len("error:"):].strip()
    return text


def _unidoc_bin() -> str | None:
    """Locate the standalone Rust `unidoc-engine` binary.

    Order: explicit `UNIDOC_ENGINE_BIN`, the app-installed UniDoc pack directory
    (`%LOCALAPPDATA%\\PdfToAll\\unidoc` or `PDFTOALL_UNIDOC_DIR`), PATH, then
    next to the running Python/sidecar executable.
    """
    explicit = os.environ.get("UNIDOC_ENGINE_BIN", "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    from .unidoc_pack import unidoc_engine_path

    installed = unidoc_engine_path()
    if installed and os.path.isfile(installed):
        return installed
    for name in ("unidoc-engine", "unidoc-engine.exe"):
        found = shutil.which(name)
        if found:
            return found
    if sys.executable:
        base = Path(sys.executable).parent
        for name in ("unidoc-engine.exe", "unidoc-engine"):
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
    return None


def _unidoc_bbox(value, default: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)):
    if value is None:
        return default
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise EngineError(f"invalid unidoc bbox: {value!r}")
    try:
        coords = tuple(float(item) for item in value)
    except (TypeError, ValueError) as exc:
        raise EngineError(f"invalid unidoc bbox: {value!r}") from exc
    if not all(math.isfinite(coord) for coord in coords):
        raise EngineError("invalid unidoc bbox: non-finite value")
    return coords


def _unidoc_optional_bbox(value):
    if value is None:
        return None
    return _unidoc_bbox(value)


def _unidoc_run(raw: dict) -> TextRun:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc text run")
    return TextRun(
        text=sanitize_text(str(raw.get("text", "") or "")),
        font_name=sanitize_text(str(raw.get("font_name", "") or "")),
        font_size=_unidoc_float(raw.get("font_size"), what="font_size"),
        bold=bool(raw.get("bold", False)),
        italic=bool(raw.get("italic", False)),
        underline=bool(raw.get("underline", False)),
        color=sanitize_text(str(raw.get("color", "") or "")),
    )


def _unidoc_line(raw: dict) -> TextLine:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc text line")
    return TextLine(
        text=sanitize_text(str(raw.get("text", "") or "")),
        bbox=_unidoc_bbox(raw.get("bbox")),
        baseline=_unidoc_float(raw.get("baseline"), what="baseline"),
        marker_body_x=_unidoc_float(raw.get("marker_body_x"), what="marker_body_x"),
        font_size=_unidoc_float(raw.get("font_size"), what="font_size"),
        font_name=sanitize_text(str(raw.get("font_name", "") or "")),
        bold=bool(raw.get("bold", False)),
        italic=bool(raw.get("italic", False)),
        color=sanitize_text(str(raw.get("color", "") or "")),
        runs=[_unidoc_run(run) for run in (raw.get("runs") or [])],
    )


def _unidoc_image(raw: dict) -> ImageAsset:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc image")
    encoded = raw.get("data_b64", "")
    if not isinstance(encoded, str):
        raise EngineError("invalid unidoc image data: expected a base64 string")
    try:
        data = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise EngineError(f"invalid unidoc image data: {exc}") from exc
    return ImageAsset(
        data=data,
        ext=sanitize_text(str(raw.get("ext", "") or "png")),
        width=_unidoc_int(raw.get("width", 0) or 0, what="image width"),
        height=_unidoc_int(raw.get("height", 0) or 0, what="image height"),
    )


def _unidoc_cell(raw: dict) -> TableCell:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc table cell")
    return TableCell(
        text=sanitize_text(str(raw.get("text", "") or "")),
        bbox=_unidoc_optional_bbox(raw.get("bbox")),
        rowspan=_unidoc_int(raw.get("rowspan", 1) or 1, 1, "rowspan", minimum=1),
        colspan=_unidoc_int(raw.get("colspan", 1) or 1, 1, "colspan", minimum=1),
        fill=sanitize_text(str(raw.get("fill", "") or "")),
        color=sanitize_text(str(raw.get("color", "") or "")),
        font_name=sanitize_text(str(raw.get("font_name", "") or "")),
        font_size=_unidoc_float(raw.get("font_size"), what="font_size"),
        bold=bool(raw.get("bold", False)),
        italic=bool(raw.get("italic", False)),
        align=sanitize_text(str(raw.get("align", "") or "")),
        pad_left=_unidoc_float(raw.get("pad_left"), what="pad_left"),
        pad_right=_unidoc_float(raw.get("pad_right"), what="pad_right"),
        pad_top=_unidoc_float(raw.get("pad_top"), what="pad_top"),
        pad_bottom=_unidoc_float(raw.get("pad_bottom"), what="pad_bottom"),
        valign=sanitize_text(str(raw.get("valign", "") or "")),
        line_pitch=_unidoc_float(raw.get("line_pitch"), what="line_pitch"),
        rotation=_unidoc_float(raw.get("rotation"), what="rotation"),
        runs=[_unidoc_run(run) for run in (raw.get("runs") or [])],
    )


def _unidoc_table(raw: dict) -> Table:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc table")
    cells = [
        [None if cell is None else _unidoc_cell(cell) for cell in row]
        for row in (raw.get("cells") or [])
    ]
    return Table(
        rows=[[sanitize_text(str(cell)) for cell in row] for row in (raw.get("rows") or [])],
        bbox=_unidoc_optional_bbox(raw.get("bbox")),
        col_edges=[_unidoc_float(edge, what="col_edges") for edge in (raw.get("col_edges") or [])],
        row_edges=[_unidoc_float(edge, what="row_edges") for edge in (raw.get("row_edges") or [])],
        cells=cells,
        border_color=sanitize_text(str(raw.get("border_color", "") or "")),
        border_width=_unidoc_float(raw.get("border_width"), what="border_width"),
    )


def _unidoc_block(raw: dict) -> Block:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc block")
    if "kind" not in raw:
        raise EngineError("invalid unidoc block: missing kind")
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in _BLOCK_KINDS:
        raise EngineError(f"unsupported unidoc block kind '{kind}'")
    raw_ocr_line = raw.get("ocr_line", False)
    if raw_ocr_line is True:
        raise EngineError("invalid unidoc contract: block.ocr_line must never be true")
    if raw_ocr_line is not False and raw_ocr_line is not None:
        raise EngineError(f"invalid unidoc ocr_line: {raw_ocr_line!r}")
    raw_table = raw.get("table")
    raw_image = raw.get("image")
    return Block(
        kind=kind,
        text=sanitize_text(str(raw.get("text", "") or "")),
        bbox=_unidoc_bbox(raw.get("bbox")),
        level=_unidoc_int(raw.get("level", 0) or 0, 0, "level"),
        font_size=_unidoc_float(raw.get("font_size"), what="font_size"),
        bold=bool(raw.get("bold", False)),
        table=_unidoc_table(raw_table) if isinstance(raw_table, dict) else None,
        marker=sanitize_text(str(raw.get("marker", "") or "")),
        image=_unidoc_image(raw_image) if isinstance(raw_image, dict) else None,
        font_name=sanitize_text(str(raw.get("font_name", "") or "")),
        italic=bool(raw.get("italic", False)),
        color=sanitize_text(str(raw.get("color", "") or "")),
        align=sanitize_text(str(raw.get("align", "") or "")),
        background=sanitize_text(str(raw.get("background", "") or "")),
        lines=[_unidoc_line(line) for line in (raw.get("lines") or [])],
        runs=[_unidoc_run(run) for run in (raw.get("runs") or [])],
        marker_bbox=_unidoc_optional_bbox(raw.get("marker_bbox")),
        marker_body_bbox=_unidoc_optional_bbox(raw.get("marker_body_bbox")),
        marker_font=sanitize_text(str(raw.get("marker_font", "") or "")),
        marker_size=_unidoc_float(raw.get("marker_size"), what="marker_size"),
        rotation=_unidoc_float(raw.get("rotation"), what="rotation"),
        ocr_line=False,
        space_before=_unidoc_float(raw.get("space_before"), what="space_before"),
        space_after=_unidoc_float(raw.get("space_after"), what="space_after"),
        first_line_indent=_unidoc_float(raw.get("first_line_indent"), what="first_line_indent"),
        tab_stop=_unidoc_float(raw.get("tab_stop"), what="tab_stop"),
    )


def _unidoc_page(raw: dict, fallback_number: int) -> Page:
    if not isinstance(raw, dict):
        raise EngineError("invalid unidoc page")
    raw_background = raw.get("background")
    return Page(
        number=_unidoc_int(raw.get("number") or fallback_number, fallback_number, "page number"),
        width=_unidoc_float(raw.get("width"), what="page width"),
        height=_unidoc_float(raw.get("height"), what="page height"),
        blocks=[_unidoc_block(block) for block in (raw.get("blocks") or [])],
        furniture=[_unidoc_block(block) for block in (raw.get("furniture") or [])],
        background=_unidoc_image(raw_background) if isinstance(raw_background, dict) else None,
    )


def _document_from_unidoc_payload(payload: dict) -> Document:
    """Map the `pdftoall-document/1` JSON contract from unidoc-engine to our model."""
    if not isinstance(payload, dict):
        raise EngineError("unsupported unidoc schema: payload is not an object")
    schema = payload.get("schema")
    if schema != UNIDOC_SCHEMA:
        raise EngineError(f"unsupported unidoc schema '{schema}'")
    pages = [
        _unidoc_page(page, index)
        for index, page in enumerate(payload.get("pages") or [], start=1)
    ]
    return Document(
        pages=pages,
        source=str(payload.get("source", "") or ""),
        engine="unidoc",
        title=sanitize_text(str(payload.get("title", "") or "")),
        scanned=bool(payload.get("scanned", False)),
    )


def _parse_unidoc(path: str) -> Document:
    """Run `unidoc-engine parse <path> --json` and decode the JSON contract."""
    binary = _unidoc_bin()
    if not binary:
        raise EngineError(
            "unidoc engine binary not found: set UNIDOC_ENGINE_BIN or add unidoc-engine to PATH"
        )
    timeout = _unidoc_timeout()
    cmd = [binary, "parse", path, "--json"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineError(f"unidoc engine timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise EngineError(f"unidoc engine failed to start: {exc}") from exc
    if proc.returncode != 0:
        stderr = _unidoc_error_text(proc.stderr)
        if proc.returncode == 2:
            # Exit code 2 is the CLI contract for a bad input file (corrupt or
            # encrypted PDF, unsupported/broken image): report it like native's
            # PDFInputError so the API returns 422 and the UI can localize it.
            from .convert import PDFInputError

            detail = stderr[-800:] if stderr else "unidoc rejected the input file (exit 2)"
            raise PDFInputError(detail)
        raise EngineError(f"unidoc failed (exit {proc.returncode}): {stderr[-800:]}")
    raw_out = proc.stdout or b""
    stdout = raw_out.decode("utf-8", "replace") if isinstance(raw_out, bytes) else str(raw_out)
    try:
        payload = json.loads(stdout, parse_constant=_unidoc_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise EngineError(f"unidoc returned invalid JSON: {exc}") from exc
    try:
        document = _document_from_unidoc_payload(payload)
    except EngineError:
        raise
    except (TypeError, ValueError, KeyError) as exc:
        raise EngineError(f"invalid unidoc payload: {exc}") from exc
    if not document.source or not os.path.isfile(document.source):
        document.source = path
    return document


# ---------------------------------------------------------------- registry
ENGINES: dict[str, EngineInfo] = {
    "native": EngineInfo(
        name="native",
        label="Native (pdfplumber)",
        license="MIT",
        kind="native",
        notes="Zero model downloads, ~50 ms/page, best for born-digital PDFs with simple layout.",
        parse=_parse_native,
    ),
    "docling": EngineInfo(
        name="docling",
        label="docling (IBM)",
        license="MIT",
        kind="neural",
        notes="Layout, reading order, table structure, formulas, OCR. ~0.5 GB models, needs ~2-4 GB RAM.",
        parse=_parse_docling,
    ),
    "marker": EngineInfo(
        name="marker",
        label="marker (Datalab)",
        license="Apache-2.0 code / OpenRAIL-M weights",
        kind="neural",
        notes="Highest accuracy, CPU or GPU. ~1.5 GB models, needs ~4 GB RAM.",
        parse=_parse_marker,
    ),
    "unidoc": EngineInfo(
        name="unidoc",
        label="UniDoc (Rust, experimental)",
        license="MIT",
        kind="hybrid",
        notes="Experimental in-repo Rust engine: digital PDFs, scans and images with compact ONNX OCR; no engine pack required.",
        parse=_parse_unidoc,
    ),
}


def unoconvert_path() -> str | None:
    """unoconvert (from unoserver) drives UNO with an explicit PDF import filter."""
    return shutil.which("unoconvert")


def soffice_path() -> str | None:
    """Locate LibreOffice CLI (soffice.com is preferred on Windows for captured I/O)."""
    candidates: list[str] = []
    explicit = os.environ.get("PDFTOALL_SOFFICE", "").strip()
    if explicit:
        candidates.append(explicit)
    names = ("soffice.com", "soffice") if os.name == "nt" else ("soffice",)
    for name in names:
        found = shutil.which(name)
        if found:
            candidates.append(found)
    if os.name == "nt":
        for base in (
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ):
            if base:
                candidates.append(os.path.join(base, "LibreOffice", "program", "soffice.com"))
                candidates.append(os.path.join(base, "Programs", "LibreOffice", "program", "soffice.com"))
    for candidate in candidates:
        if not candidate or not os.path.isfile(candidate):
            continue
        if os.name == "nt" and candidate.lower().endswith(".exe"):
            com = candidate[:-4] + ".com"
            if os.path.isfile(com):
                return com
        return candidate
    return None
