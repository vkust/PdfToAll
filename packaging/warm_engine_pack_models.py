#!/usr/bin/env python3
"""Warm HuggingFace / EasyOCR / datalab caches before building the engine pack.

Run in the build venv that has `.[dev,api,docling,marker]` (see
`.github/workflows/engine-pack.yml`). `build_engine_pack.py` copies the local
model caches verbatim; this script downloads every model the pack needs:

  * docling layout/table models + EasyOCR recognition models (ru/en, then
    fr/en and es/en so `PDFTOALL_OCR_LANG` works offline for all four);
  * marker models (`create_model_dict()` + a run through Indra OCR);
  * HF cache layout expected by the desktop app (`HF_HOME=models/huggingface`).
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "samples" / "quarterly-review.pdf"


def make_scan_pdf(path: Path) -> None:
    from PIL import Image as PILImage
    from PIL import ImageDraw
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    image = PILImage.new("RGB", (1200, 900), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 1160, 860), outline=(30, 60, 120), width=4)
    draw.text((80, 90), "Quarterly Operations Review", fill=(0, 0, 0))
    draw.text((80, 180), "Order volume up 18 percent year over year.", fill=(0, 0, 0))
    draw.text((80, 260), "Average handling time down to 2.4 days.", fill=(0, 0, 0))
    draw.text((80, 340), "Returns stayed flat at 3.1 percent of shipped units.", fill=(0, 0, 0))
    png = path.with_suffix(".png")
    image.save(png)
    pdf = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    pdf.drawImage(str(png), 40, height - 40 - 420, width=width - 80, height=420)
    pdf.showPage()
    pdf.save()


def warm_easyocr() -> None:
    import easyocr

    for langs in (["ru", "en"], ["fr", "en"], ["es", "en"]):
        print(f"warming EasyOCR {langs}...", flush=True)
        easyocr.Reader(langs, gpu=False, download_enabled=True)


def warm_engines() -> None:
    from pdftoall import parse

    print(f"warming docling/marker on {SAMPLE}...", flush=True)
    for engine in ("docling", "marker"):
        doc = parse(str(SAMPLE), engine=engine)
        print(f"  {engine}: {doc.page_count} pages, {doc.char_count} chars", flush=True)

    with tempfile.TemporaryDirectory(prefix="pdftoall-warm-") as tmp:
        scan = Path(tmp) / "scan.pdf"
        make_scan_pdf(scan)
        print("warming docling/marker on image-only scan...", flush=True)
        for engine in ("docling", "marker"):
            doc = parse(str(scan), engine=engine)
            print(f"  {engine} scan: {doc.char_count} chars", flush=True)


def report_cache_sizes() -> None:
    home = Path.home()
    for label, path in (
        ("huggingface", home / ".cache" / "huggingface"),
        ("easyocr", home / ".EasyOCR"),
        ("datalab", home / ".cache" / "datalab"),
    ):
        if not path.is_dir():
            print(f"cache {label}: missing ({path})", flush=True)
            continue
        files = [p for p in path.rglob("*") if p.is_file()]
        size_mb = sum(p.stat().st_size for p in files) / 1024 / 1024
        print(f"cache {label}: {len(files)} files, {size_mb:.1f} MB", flush=True)


def main() -> int:
    # EasyOCR prints Unicode progress bars (block glyphs); cp1252 stdout on CI
    # would crash with UnicodeEncodeError without this.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    warm_engines()
    warm_easyocr()
    report_cache_sizes()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
