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
import shutil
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


def _dir_stats(path: Path) -> tuple[int, float]:
    files = [p for p in path.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files) / 1024 / 1024


def compact_hf_cache(hf_root: Path) -> None:
    """Drop duplicated `blobs/` copies after HuggingFace populates snapshots.

    On Windows runners without symlink support huggingface_hub may keep the
    downloaded blob *and* copies inside `snapshots/`, tripling model weight
    size (1.8 GB instead of ~0.6 GB) and pushing the engine ZIP above GitHub's
    2 GiB release-asset limit. Materialize snapshots, then remove `blobs/`.
    """
    hub = hf_root / "hub"
    if not hub.is_dir():
        return
    for model_dir in sorted(hub.glob("models--*")):
        blobs = model_dir / "blobs"
        snapshots = model_dir / "snapshots"
        if not (blobs.is_dir() and snapshots.is_dir()):
            continue
        for entry in list(snapshots.rglob("*")):
            if not entry.is_symlink():
                continue
            try:
                target = entry.resolve()
                tmp = entry.with_name(entry.name + ".tmp")
                shutil.copy2(target, tmp)
                entry.unlink()
                tmp.replace(entry)
            except OSError as exc:
                print(f"  warning: cannot materialize {entry}: {exc}", flush=True)
                break
        if any(entry.is_symlink() for entry in snapshots.rglob("*")):
            print(f"  keeping blobs for {model_dir.name}: symlinks remain", flush=True)
            continue
        shutil.rmtree(blobs, ignore_errors=True)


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
        count, size_mb = _dir_stats(path)
        print(f"cache {label}: {count} files, {size_mb:.1f} MB", flush=True)
    hub = home / ".cache" / "huggingface" / "hub"
    if hub.is_dir():
        for model_dir in sorted(hub.glob("models--*")):
            count, size_mb = _dir_stats(model_dir)
            blobs = model_dir / "blobs"
            blob_count, blob_mb = _dir_stats(blobs) if blobs.is_dir() else (0, 0.0)
            print(
                f"  {model_dir.name}: {count} files, {size_mb:.1f} MB"
                f" (blobs: {blob_count} files, {blob_mb:.1f} MB)",
                flush=True,
            )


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
    compact_hf_cache(Path.home() / ".cache" / "huggingface")
    report_cache_sizes()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
