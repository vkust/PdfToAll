"""Facade: one call, several target formats."""

from __future__ import annotations

import html
import os
import re
import socket
import subprocess
import tempfile
import time
import zipfile
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

from .engines import EngineError, get_engine, resolve_engine, unoconvert_path
from .model import Document, clean_document
from .render.docx import render_docx
from .render.pptx import render_pptx
from .render.xlsx import render_xlsx

SUPPORTED = ("docx", "pptx", "xlsx")
RENDERERS = {"docx": render_docx, "pptx": render_pptx, "xlsx": render_xlsx}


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
) -> dict[str, str]:
    """PDF -> {format: output_path}. Returns only formats actually produced.

    `progress(fraction, stage)` is called between phases (0..1); `cancel()` is
    polled before/after parsing and around every renderer, so CLI batch and API
    jobs can stop without producing partial results.
    """
    fmt_list = tuple(fmt.lower().strip(".") for fmt in formats)
    if not fmt_list:
        raise ValueError("no target formats requested")
    for fmt in fmt_list:
        if fmt not in RENDERERS:
            raise ValueError(f"unsupported target '{fmt}'; supported: {', '.join(SUPPORTED)}")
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


def convert_with_libreoffice(src: str, fmt: str, out_dir: str | None = None) -> str:
    """Layout-preserving fallback through LibreOffice's PDF import filters.

    Experimental: quality is 'what LibreOffice makes of the page' — visual
    fidelity at the cost of editability. Requires `unoconvert` (pip install
    unoserver) plus a LibreOffice build whose PDF import actually works.
    """
    fmt = fmt.lower().strip(".")
    if fmt not in UNO_INPUT_FILTERS:
        raise ValueError(
            f"LibreOffice path supports {', '.join(UNO_INPUT_FILTERS)}; "
            "use the native engine for XLSX"
        )
    conv = unoconvert_path()
    if not conv:
        raise EngineError(
            "unoconvert not found. Install: apt install libreoffice libuno-python3 (python3-uno) "
            "&& python3 -m pip install unoserver"
        )

    out_dir = out_dir or os.path.dirname(os.path.abspath(src))
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, f"{Path(src).stem}.{fmt}")
    if os.path.exists(target):
        os.remove(target)

    started = ensure_unoserver()
    try:
        cmd = [
            conv,
            "--input-filter", UNO_INPUT_FILTERS[fmt],
            "--convert-to", fmt,
            os.path.abspath(src),
            target,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
    finally:
        if started is not None:
            started.terminate()
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise EngineError(f"unoconvert failed: {detail[:400]}")
    validate_libreoffice_output(target)
    return target


def _detect_column_count(path: str, doc: Document) -> int:
    """Estimate the page column count from inter-word gaps on text rows.

    Rows are built from words outside detected tables; a gap of >=4% of page
    width splits a row into column segments. If >=5 rows split and they are at
    least 60% of multi-word rows, the most common segment count (>=2) wins.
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
                if width <= 0:
                    continue
                boxes = table_boxes[index] if index < len(table_boxes) else []
                words = page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
                filtered = []
                for word in words:
                    cx = (word["x0"] + word["x1"]) / 2
                    cy = (word["top"] + word["bottom"]) / 2
                    if any(box[0] - 1 <= cx <= box[2] + 1 and box[1] - 1 <= cy <= box[3] + 1 for box in boxes):
                        continue
                    filtered.append(word)
                rows: list[dict] = []
                for word in sorted(filtered, key=lambda item: ((item["top"] + item["bottom"]) / 2, item["x0"])):
                    cy = (word["top"] + word["bottom"]) / 2
                    if rows and abs(rows[-1]["cy"] - cy) <= 3.0:
                        rows[-1]["words"].append(word)
                    else:
                        rows.append({"cy": cy, "words": [word]})
                total_rows = 0
                segment_counts: list[int] = []
                for row in rows:
                    row_words = sorted(row["words"], key=lambda item: item["x0"])
                    if len(row_words) < 2:
                        continue
                    total_rows += 1
                    segments = 1
                    for previous, current in pairwise(row_words):
                        if current["x0"] - previous["x1"] >= 0.04 * width:
                            segments += 1
                    if segments >= 2:
                        segment_counts.append(segments)
                if len(segment_counts) >= 5 and len(segment_counts) >= 0.6 * max(1, total_rows):
                    frequency: dict[int, int] = {}
                    for count in segment_counts:
                        frequency[count] = frequency.get(count, 0) + 1
                    columns = max(frequency, key=lambda key: (frequency[key], key))
                    best_columns = max(best_columns, columns)
    except Exception:
        return 1
    return best_columns


def detect(path: str) -> dict:
    """Cheap pre-flight: scan (needs OCR), multi-column layout or simple digital PDF."""
    doc = parse(path, engine="native")
    columns = 1 if doc.scanned else _detect_column_count(path, doc)
    multi_column = columns >= 2
    recommended = "marker" if doc.scanned else ("docling" if multi_column else "native")
    return {
        "pages": doc.page_count,
        "chars": doc.char_count,
        "tables": len(doc.tables),
        "scanned": doc.scanned,
        "columns": columns,
        "multi_column": multi_column,
        "recommended_engine": recommended,
    }
