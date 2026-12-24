"""Facade: one call, several target formats."""

from __future__ import annotations

import html
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

from .engines import (
    EngineError,
    available_engines,
    get_engine,
    resolve_engine,
    select_auto_ocr_engine,
    soffice_path,
    unoconvert_path,
)
from .image_input import (
    ImageInputError,
    image_as_pdf,
    image_page_count,
    image_to_document,
    is_image_file,
)
from .model import Document, clean_document
from .render.docx import render_docx
from .render.markdown import render_markdown
from .render.pptx import render_pptx
from .render.xlsx import render_xlsx

SUPPORTED = ("docx", "pptx", "xlsx", "md")
RENDERERS = {
    "docx": render_docx,
    "pptx": render_pptx,
    "xlsx": render_xlsx,
    "md": render_markdown,
}


def normalize_format(value: str) -> str:
    name = str(value or "").strip().lower().lstrip(".")
    return "md" if name in ("markdown", "mdown") else name


class PDFInputError(ValueError):
    """The input file is not a readable PDF (corrupt, truncated or encrypted)."""


class ConversionCancelled(RuntimeError):
    """Raised when a caller-provided cancel check asks to stop a conversion."""


ProgressCallback = Callable[[float, str], None]
CancelCheck = Callable[[], bool]


def _check_cancel(cancel: CancelCheck | None) -> None:
    if cancel is not None and cancel():
        raise ConversionCancelled()


def _report(progress: ProgressCallback | None, fraction: float, stage: str) -> None:
    if progress is not None:
        progress(max(0.0, min(1.0, fraction)), stage)

# LibreOffice PDF import filters. They are *input* filters, so they must be passed
# via `unoconvert --input-filter`; `soffice --convert-to ext:filter` would treat the
# name as an export filter and fail ("no export filter" / Draw-only output).
UNO_INPUT_FILTERS = {
    "docx": "writer_pdf_import",
    "odt": "writer_pdf_import",
    "rtf": "writer_pdf_import",
    "pptx": "impress_pdf_import",
    "odp": "impress_pdf_import",
}
# When LibreOffice's PDF import is broken/absent it silently writes an error
# document instead of failing. We detect that text and raise instead of shipping it.
# Note: the apostrophe arrives XML-escaped as &apos;, so match the prefix only.
IMPORT_ERROR_MARKER = "encrypted and can"


def _pdf_error_message(exc: Exception) -> str | None:
    """Recognise pdfminer family failures (via the exception chain) as bad input, not a crash."""
    chain: list[BaseException] = []
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__
    names = {type(item).__name__ for item in chain}
    if "PDFPasswordIncorrect" in names or "PDFEncryptionError" in names:
        return "PDF is password-protected; remove the password and try again"
    pdfminer = any(
        type(item).__name__ in ("PdfminerException", "MalformedPDFException")
        or type(item).__module__.startswith(("pdfminer.", "pdfplumber."))
        for item in chain
    )
    if not pdfminer:
        return None
    detail = next((str(item).strip() for item in chain if str(item).strip()), "")
    return f"cannot read PDF: {detail or 'file is corrupted or not a PDF'}"


def parse(src: str, engine: str = "native") -> Document:
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    if is_image_file(src):
        if engine == "auto":
            available = available_engines()
            selected = select_auto_ocr_engine(available)
            if not selected:
                raise EngineError(
                    "image OCR needs an OCR engine, but no OCR engine is installed; "
                    "install the OCR engine pack or the UniDoc engine package "
                    "(or choose native to embed the image as a picture)"
                )
            engine = selected
        if engine == "unidoc":
            # The Rust engine decodes images itself (EXIF, multi-frame, A4 layout);
            # wrapping into a temporary PDF would hide the original bytes.
            try:
                doc = get_engine("unidoc").parse(src)
            except EngineError:
                raise
            except Exception as exc:
                raise PDFInputError(str(exc)) from exc
            return clean_document(doc)
        try:
            if engine == "native":
                return clean_document(image_to_document(src))
            with image_as_pdf(src) as pdf_path:
                doc = get_engine(engine).parse(pdf_path)
            doc.source = src
            doc.title = ""
            return clean_document(doc)
        except ImageInputError as exc:
            raise PDFInputError(str(exc)) from exc
    try:
        doc = get_engine(resolve_engine(engine, src)).parse(src)  # type: ignore[misc]
    except EngineError:
        raise
    except Exception as exc:
        message = _pdf_error_message(exc)
        if message:
            raise PDFInputError(message) from exc
        raise
    return clean_document(doc)


def convert(
    src: str,
    out_dir: str | None = None,
    formats: tuple[str, ...] = SUPPORTED,
    engine: str = "native",
    stem: str | None = None,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | None = None,
    docx_mode: str = "layout",
) -> dict[str, str]:
    """PDF -> {format: output_path}. Returns only formats actually produced.

    `progress(fraction, stage)` is called between phases (0..1); `cancel()` is
    polled before/after parsing and around every renderer, so CLI batch and API
    jobs can stop without producing partial results. `docx_mode` is "layout"
    (default: absolute PDF geometry) or "flow" (linear editable Word paragraphs).
    """
    fmt_list = tuple(normalize_format(fmt) for fmt in formats)
    if not fmt_list:
        raise ValueError("no target formats requested")
    for fmt in fmt_list:
        if fmt not in RENDERERS:
            raise ValueError(f"unsupported target '{fmt}'; supported: {', '.join(SUPPORTED)}")
    docx_mode = (docx_mode or "layout").strip().lower()
    if docx_mode not in ("layout", "flow"):
        raise ValueError(f"unknown DOCX layout mode '{docx_mode}'; supported: layout, flow")
    _check_cancel(cancel)
    _report(progress, 0.0, "parse")
    doc = parse(src, engine=engine)
    _check_cancel(cancel)
    _report(progress, 0.4, "parsed")
    out_dir = out_dir or os.path.dirname(os.path.abspath(src))
    os.makedirs(out_dir, exist_ok=True)
    stem = stem or Path(src).stem
    results: dict[str, str] = {}
    total = len(fmt_list)
    for index, fmt in enumerate(fmt_list):
        _check_cancel(cancel)
        _report(progress, 0.4 + 0.6 * index / total, f"render {fmt}")
        path = os.path.join(out_dir, f"{stem}.{fmt}")
        if fmt == "docx":
            render_docx(doc, path, mode=docx_mode)
        else:
            RENDERERS[fmt](doc, path)
        results[fmt] = path
        _check_cancel(cancel)
        _report(progress, 0.4 + 0.6 * (index + 1) / total, f"rendered {fmt}")
    _report(progress, 1.0, "done")
    return results


# --------------------------------------------------------------------------- #
# LibreOffice bridge (experimental)
# --------------------------------------------------------------------------- #
def uno_port() -> int:
    return int(os.environ.get("PDFTOALL_UNO_PORT", "2003"))


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def ensure_unoserver(port: int | None = None, wait_s: float = 30.0) -> subprocess.Popen | None:
    """Start unoserver if no listener is up. Returns the process we started, if any."""
    port = port or uno_port()
    if _port_open(port):
        return None
    conv = unoconvert_path()
    server = str(Path(conv).with_name("unoserver")) if conv else "unoserver"
    fd, log_path = tempfile.mkstemp(prefix="unoserver-", suffix=".log")
    os.close(fd)
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(  # fixed argv, no shell
            [server, "--port", str(port)],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if _port_open(port):
            return proc
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    proc.terminate()
    try:
        tail = Path(log_path).read_text(errors="ignore").strip().splitlines()[-4:]
    except OSError:
        tail = []
    raise EngineError(
        "unoserver did not start on port "
        f"{port}: {' / '.join(tail) or 'no output'}. Start it manually: unoserver --port {port}"
    )


def _extracted_text(path: str) -> str:
    """Best-effort text of an OOXML/ODF file, for sanity checks."""
    try:
        with zipfile.ZipFile(path) as zf:
            chunks = []
            for name in zf.namelist():
                if name.endswith((".xml", ".rtf")) and any(part in name for part in ("document", "slide", "content")):
                    chunks.append(zf.read(name).decode("utf-8", "ignore"))
            return html.unescape(re.sub(r"<[^>]+>", " ", " ".join(chunks)))
    except (zipfile.BadZipFile, OSError):
        try:
            return Path(path).read_bytes()[:20000].decode("latin-1", "ignore")
        except OSError:
            return ""


def validate_libreoffice_output(path: str) -> None:
    if not os.path.exists(path) or os.path.getsize(path) < 200:
        raise EngineError(f"LibreOffice produced no usable file at {path}")
    if IMPORT_ERROR_MARKER in _extracted_text(path).lower():
        raise EngineError(
            "LibreOffice PDF import is not working here: it returned its "
            "'PDF file is encrypted and can't be opened' error document. "
            "Install a desktop LibreOffice with the PDF import filter "
            "(libreoffice-draw + writer/impress), or use the native engine."
        )


def _run_libreoffice_bridge(
    pdf_src: str,
    fmt: str,
    out_dir: str,
    output_stem: str,
    conv: str | None,
    soffice: str | None,
) -> str:
    target = os.path.join(out_dir, f"{output_stem}.{fmt}")
    if os.path.exists(target):
        os.remove(target)

    if conv:
        started = ensure_unoserver()
        try:
            cmd = [
                conv,
                "--input-filter", UNO_INPUT_FILTERS[fmt],
                "--convert-to", fmt,
                os.path.abspath(pdf_src),
                target,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
        finally:
            if started is not None:
                started.terminate()
    else:
        # Direct CLI path (verified with LibreOffice 26.8 on Windows):
        # --infilter forces the PDF *import* filter while --convert-to names
        # the export target, unlike `--convert-to ext:import_filter`.
        profile = tempfile.mkdtemp(prefix="pdftoall-lo-profile-")
        try:
            cmd = [
                soffice,
                "--headless",
                "--nologo",
                "--nodefault",
                "--norestore",
                f"-env:UserInstallation={Path(profile).as_uri()}",
                f"--infilter={UNO_INPUT_FILTERS[fmt]}",
                "--convert-to", fmt,
                "--outdir", out_dir,
                os.path.abspath(pdf_src),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
        finally:
            shutil.rmtree(profile, ignore_errors=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise EngineError(f"LibreOffice conversion failed: {detail[:400]}")
    validate_libreoffice_output(target)
    return target


def convert_with_libreoffice(src: str, fmt: str, out_dir: str | None = None) -> str:
    """Layout-preserving fallback through LibreOffice's PDF import filters.

    Experimental: quality is 'what LibreOffice makes of the page' — visual
    fidelity at the cost of editability. Requires `unoconvert` (pip install
    unoserver) or a LibreOffice CLI (`soffice`/`soffice.com`; auto-detected,
    or set PDFTOALL_SOFFICE). Both need a LibreOffice build whose PDF import
    filter actually works.
    """
    fmt = fmt.lower().strip(".")
    if fmt not in UNO_INPUT_FILTERS:
        raise ValueError(
            f"LibreOffice path supports {', '.join(UNO_INPUT_FILTERS)}; "
            "use the native engine for XLSX"
        )
    conv = unoconvert_path()
    soffice = None if conv else soffice_path()
    if not conv and not soffice:
        raise EngineError(
            "LibreOffice bridge not found: install LibreOffice (soffice) and/or unoconvert "
            "(apt install libreoffice unoconvert python3-uno && pip install unoserver), "
            "or set PDFTOALL_SOFFICE to soffice.com/soffice"
        )

    out_dir = out_dir or os.path.dirname(os.path.abspath(src))
    os.makedirs(out_dir, exist_ok=True)
    output_stem = Path(src).stem
    if is_image_file(src):
        try:
            with image_as_pdf(src, stem=output_stem) as pdf_src:
                return _run_libreoffice_bridge(pdf_src, fmt, out_dir, output_stem, conv, soffice)
        except ImageInputError as exc:
            raise PDFInputError(str(exc)) from exc
    return _run_libreoffice_bridge(src, fmt, out_dir, output_stem, conv, soffice)


def _detect_column_count(path: str, doc: Document) -> int:
    """Count text columns from vertical whitespace valleys in word occupancy.

    Body words outside detected tables are projected onto 100 x-bins (1% of page
    width). Runs above 25% of the page peak are column candidates; runs narrower
    than 3 bins, with fewer than 5 words, or with fewer than 30% of the largest
    run's word count are discarded. A page with 2+ remaining runs votes its run
    count and the document maximum wins. Unlike per-row gap counting, a full-width
    figure/heading crossing the gutter does not hide a real column split.
    """
    table_boxes = [
        [block.bbox for block in page.blocks if block.kind == "table" and block.bbox]
        for page in doc.pages
    ]
    best_columns = 1
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages):
                width = float(page.width)
                height = float(page.height)
                if width <= 0 or height <= 0:
                    continue
                boxes = table_boxes[index] if index < len(table_boxes) else []
                words = page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
                body = []
                for word in words:
                    cx = (word["x0"] + word["x1"]) / 2
                    cy = (word["top"] + word["bottom"]) / 2
                    if not (0.08 * height <= cy <= 0.92 * height):
                        continue
                    if any(box[0] - 1 <= cx <= box[2] + 1 and box[1] - 1 <= cy <= box[3] + 1 for box in boxes):
                        continue
                    body.append(word)
                if len(body) < 20:
                    continue
                bins = 100
                occupancy = [0] * bins
                centers = []
                for word in body:
                    start_bin = max(0, int(word["x0"] / width * bins))
                    end_bin = min(bins - 1, int(word["x1"] / width * bins))
                    for position in range(start_bin, end_bin + 1):
                        occupancy[position] += 1
                    centers.append((word["x0"] + word["x1"]) / 2)
                peak = max(occupancy)
                threshold = max(2.0, 0.25 * peak)
                runs: list[tuple[int, int]] = []
                start: int | None = None
                for position in range(bins + 1):
                    value = occupancy[position] if position < bins else 0
                    if value >= threshold and start is None:
                        start = position
                    elif value < threshold and start is not None:
                        runs.append((start, position - 1))
                        start = None
                column_counts = []
                for start_bin, end_bin in runs:
                    if end_bin - start_bin + 1 < 3:
                        continue
                    count = sum(
                        1 for center in centers if start_bin <= center / width * bins <= end_bin
                    )
                    if count >= 5:
                        column_counts.append(count)
                if len(column_counts) >= 2:
                    largest = max(column_counts)
                    kept = [count for count in column_counts if count >= 0.3 * largest]
                    if len(kept) >= 2:
                        best_columns = max(best_columns, len(kept))
    except Exception:
        return 1
    return best_columns


def _has_dominant_merged_table(doc: Document) -> bool:
    """True for born-digital form/table pages whose layout is a big merged grid.

    Vertical form labels and right-side values look like two columns to the
    occupancy projection, but `native` preserves the merged table geometry
    while column-oriented engines rebuild (and break) the header grid.
    """
    for page in doc.pages:
        page_w = float(page.width)
        page_h = float(page.height)
        if page_w <= 0 or page_h <= 0:
            continue
        for block in page.blocks:
            if block.kind != "table" or block.table is None or not block.table.rows:
                continue
            table = block.table
            bbox = table.bbox or block.bbox
            if not bbox or len(bbox) != 4:
                continue
            width = float(bbox[2]) - float(bbox[0])
            height = float(bbox[3]) - float(bbox[1])
            if width < 0.80 * page_w or height < 0.25 * page_h:
                continue
            merged = any(
                cell is not None
                and ((cell.rowspan or 1) > 1 or (cell.colspan or 1) > 1)
                for row in table.cells
                for cell in row
            )
            if merged:
                return True
    return False


def detect(path: str) -> dict:
    """Cheap pre-flight: scan/image (needs OCR), multi-column layout or simple digital PDF."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if is_image_file(path):
        try:
            pages = image_page_count(path)
        except ImageInputError as exc:
            raise PDFInputError(str(exc)) from exc
        return {
            "pages": pages,
            "chars": 0,
            "tables": 0,
            "scanned": True,
            "columns": 1,
            "multi_column": False,
            "dominant_merged_table": False,
            "recommended_engine": "marker",
        }
    doc = parse(path, engine="native")
    dominant_merged_table = (not doc.scanned) and _has_dominant_merged_table(doc)
    columns = 1 if doc.scanned else _detect_column_count(path, doc)
    if dominant_merged_table:
        columns = 1
    multi_column = columns >= 2
    recommended = "marker" if doc.scanned else ("docling" if multi_column else "native")
    return {
        "pages": doc.page_count,
        "chars": doc.char_count,
        "tables": len(doc.tables),
        "scanned": doc.scanned,
        "columns": columns,
        "multi_column": multi_column,
        "dominant_merged_table": dominant_merged_table,
        "recommended_engine": recommended,
    }
