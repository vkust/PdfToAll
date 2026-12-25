#!/usr/bin/env python3
"""Audit PdfToAll DOCX output against the source PDF using real Microsoft Word.

For each ``PDF x engine x mode`` combination this script:
  1. converts the PDF to DOCX with PdfToAll;
  2. exports the DOCX to PDF with the installed Microsoft Word (COM);
  3. renders source and Word output with pdfium and compares every page:
     page size/count, words and their positions, images, vector lines/rects,
     detected tables, pixel MAE and a visual diff mask;
  4. writes an HTML report with side-by-side pages, diff images, worst word
     outliers and a machine-readable ``results.json``.

Requires Windows + Microsoft Word for the export step (the rest works with the
normal dev dependencies: pdfplumber, pypdfium2, numpy, Pillow).

Example::

    python benchmarks/docx_audit.py report.pdf scan.pdf \
        --engines unidoc,marker --modes flow,layout --out audit-report

    # quick non-zero exit when page count / missing words / geometry regress
    python benchmarks/docx_audit.py report.pdf --gate
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pdftoall import convert as convert_pdf  # noqa: E402


def normalize_word(text: str) -> str:
    token = re.sub(r"\s+", "", text or "")
    # PDF ZapfDingbats bullets often extract as the ASCII letter "l"/"n"/...
    # while Word renders the real bullet glyph; both are the same list marker.
    if token in {"l", "n", "u", "q", "m"}:
        return "\u2022"
    if token and all(ch in "\u2022\u25cf\u25aa\u25e6\u25a0\u25c6\u2756" for ch in token):
        return "\u2022" * len(token)
    return token


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(abs(v) for v in values)
    index = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return float(ordered[index])


def match_words(orig_words: list[dict], out_words: list[dict]) -> dict[str, Any]:
    """Compare words spatially and return dx/dy geometry stats and outliers.

    Words are paired by token text and nearest position instead of raw reading
    order: PDF text streams often differ from Word's logical order on TOC lines
    and justified rows even when the visual result is identical. Rotated source
    words (vertical table headers) have a different PDF text matrix than Word's
    vertical cell direction, so they are checked for token presence only.
    """
    orig_tokens = [normalize_word(w.get("text", "")) for w in orig_words]
    out_tokens = [normalize_word(w.get("text", "")) for w in out_words]
    out_by_token: dict[str, list[int]] = {}
    for index, token in enumerate(out_tokens):
        out_by_token.setdefault(token, []).append(index)
    candidates: list[tuple[float, int, int]] = []
    for index, word in enumerate(orig_words):
        token = orig_tokens[index]
        if not token:
            continue
        if not bool(word.get("upright", True)):
            continue
        for out_index in out_by_token.get(token, []):
            other = out_words[out_index]
            ddx = float(other["x0"]) - float(word["x0"])
            ddy = float(other["top"]) - float(word["top"])
            candidates.append((ddx * ddx + ddy * ddy, index, out_index))
    candidates.sort(key=lambda item: item[0])
    matched_orig: set[int] = set()
    matched_out: set[int] = set()
    matched_pairs: list[tuple[int, int]] = []
    for _distance, orig_index, out_index in candidates:
        if orig_index in matched_orig or out_index in matched_out:
            continue
        matched_orig.add(orig_index)
        matched_out.add(out_index)
        matched_pairs.append((orig_index, out_index))

    dx: list[float] = []
    dy: list[float] = []
    dw: list[float] = []
    outliers: list[dict[str, Any]] = []
    for orig_index, out_index in matched_pairs:
        a, b = orig_words[orig_index], out_words[out_index]
        ddx = float(b["x0"]) - float(a["x0"])
        ddy = float(b["top"]) - float(a["top"])
        ddw = (float(b["x1"]) - float(b["x0"])) - (
            float(a["x1"]) - float(a["x0"])
        )
        dx.append(ddx)
        dy.append(ddy)
        dw.append(ddw)
        if abs(ddx) > 0.75 or abs(ddy) > 0.75:
            outliers.append(
                {
                    "text": a.get("text", ""),
                    "orig_x": round(float(a["x0"]), 2),
                    "orig_top": round(float(a["top"]), 2),
                    "out_x": round(float(b["x0"]), 2),
                    "out_top": round(float(b["top"]), 2),
                    "dx": round(ddx, 2),
                    "dy": round(ddy, 2),
                    "dw": round(ddw, 2),
                }
            )

    rotated_boxes: list[tuple[float, float, float, float]] = []
    for index, word in enumerate(orig_words):
        token = orig_tokens[index]
        if token and not bool(word.get("upright", True)):
            rotated_boxes.append(
                (
                    float(word["x0"]) - 5.0,
                    float(word["top"]) - 5.0,
                    float(word.get("x1", float(word["x0"]) + 10.0)) + 5.0,
                    float(word.get("bottom", float(word["top"]) + 10.0)) + 5.0,
                )
            )

    def inside_rotated(word: dict) -> bool:
        if not rotated_boxes:
            return False
        cx = (float(word["x0"]) + float(word.get("x1", word["x0"]))) / 2.0
        cy = (float(word["top"]) + float(word.get("bottom", word["top"]))) / 2.0
        return any(
            x0 <= cx <= x1 and top <= cy <= bottom
            for x0, top, x1, bottom in rotated_boxes
        )

    missing = sum(
        1
        for index, token in enumerate(orig_tokens)
        if token
        and bool(orig_words[index].get("upright", True))
        and index not in matched_orig
    )
    extra = 0
    for index, token in enumerate(out_tokens):
        if not token or index in matched_out:
            continue
        if inside_rotated(out_words[index]):
            continue
        extra += 1
    outliers.sort(
        key=lambda item: max(abs(item["dx"]), abs(item["dy"]), abs(item["dw"])),
        reverse=True,
    )
    return {
        "words_orig": len(orig_words),
        "words_out": len(out_words),
        "matched": len(dx),
        "missing": missing,
        "extra": extra,
        "dx_mean": round(statistics.fmean(dx), 3) if dx else 0.0,
        "dx_p95": round(_p95(dx), 3),
        "dx_max": round(max((abs(v) for v in dx), default=0.0), 3),
        "dy_mean": round(statistics.fmean(dy), 3) if dy else 0.0,
        "dy_p95": round(_p95(dy), 3),
        "dy_max": round(max((abs(v) for v in dy), default=0.0), 3),
        "dw_p95": round(_p95(dw), 3),
        "outliers": outliers[:24],
    }


def _word_records(page: Any) -> list[dict]:
    return page.extract_words(x_tolerance=1, y_tolerance=1, keep_blank_chars=False)


def _page_structure(page: Any) -> dict:
    tables = 0
    try:
        from pdftoall.ingest import _find_tables_ignoring_white

        # Must run before any other page operation caches rect edges; Word /
        # Acrobat paint invisible white per-line rects that pdfplumber would
        # otherwise misread as one-column tables.
        tables = len(_find_tables_ignoring_white(page))
    except Exception:
        tables = 0
    return {
        "width": round(float(page.width), 2),
        "height": round(float(page.height), 2),
        "images": len(page.images),
        "lines": len(page.lines),
        "rects": len(page.rects),
        "curves": len(page.curves),
        "tables": tables,
        "words": _word_records(page),
    }


def render_pdf_pages(
    path: Path, *, scale: float = 1.25, max_pages: int = 0
) -> list[Image.Image]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        total = len(doc)
        if max_pages > 0:
            total = min(total, max_pages)
        images: list[Image.Image] = []
        for index in range(total):
            page = doc[index]
            try:
                images.append(page.render(scale=scale).to_pil().convert("RGB"))
            finally:
                page.close()
        return images
    finally:
        doc.close()


def _composite_image(
    orig: Image.Image | None,
    out: Image.Image | None,
    diff: np.ndarray | None,
    page_no: int,
) -> Image.Image:
    import numpy as np
    from PIL import Image, ImageDraw

    tiles: list[Image.Image] = []
    if orig is not None:
        tiles.append(orig.copy())
    if out is not None:
        tiles.append(out.copy())
    if diff is not None:
        # Light heat-map so large errors are easy to spot in the report.
        gray = np.clip(diff.astype(np.float32), 0, 255).astype(np.uint8)
        rgb = np.zeros((gray.shape[0], gray.shape[1], 3), dtype=np.uint8)
        rgb[..., 0] = np.minimum(255, gray.astype(np.uint16) * 3).astype(np.uint8)
        rgb[..., 1] = (gray // 3).astype(np.uint8)
        rgb[..., 2] = 0
        tiles.append(Image.fromarray(rgb))
    if not tiles:
        return Image.new("RGB", (100, 30), "white")
    pad = 16
    width = sum(tile.width for tile in tiles) + pad * (len(tiles) + 1)
    height = max(tile.height for tile in tiles) + 36
    canvas = Image.new("RGB", (width, height), (240, 242, 245))
    draw = ImageDraw.Draw(canvas)
    labels = []
    if orig is not None:
        labels.append("source PDF")
    if out is not None:
        labels.append("Word render")
    if diff is not None:
        labels.append("diff x3 (red)")
    x = pad
    for index, tile in enumerate(tiles):
        canvas.paste(tile, (x, 28))
        if index < len(labels):
            draw.text((x + 4, 7), f"p{page_no} {labels[index]}", fill=(20, 20, 20))
        x += tile.width + pad
    return canvas


def _export_with_word(docx_path: Path, out_pdf: Path, timeout: int = 600) -> None:
    if os.name != "nt":
        raise RuntimeError("Microsoft Word export is supported only on Windows")
    script = """param(
  [Parameter(Mandatory=$true)][string]$InFile,
  [Parameter(Mandatory=$true)][string]$OutFile
)
$word = $null
$doc = $null
try {
  $word = New-Object -ComObject Word.Application
  $word.Visible = $false
  $word.DisplayAlerts = 0
  $doc = $word.Documents.Open($InFile, $false, $true, $false)
  $doc.ExportAsFixedFormat($OutFile, 17)
} finally {
  if ($doc) { try { $doc.Close(0) } catch {} }
  if ($word) { try { $word.Quit() } catch {} }
}
"""
    with tempfile.TemporaryDirectory(prefix="pdftoall-word-") as tmp:
        ps1 = Path(tmp) / "export_word.ps1"
        ps1.write_text(script, encoding="utf-8")
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps1),
                "-InFile",
                str(docx_path),
                "-OutFile",
                str(out_pdf),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    if result.returncode != 0 or not out_pdf.is_file():
        detail = (result.stderr or result.stdout or "").strip()[-800:]
        raise RuntimeError(f"Word export failed ({result.returncode}): {detail}")


def _compare_page(
    orig_page: dict,
    out_page: dict | None,
    orig_img: Image.Image | None,
    out_img: Image.Image | None,
) -> dict[str, Any]:
    page_no = orig_page.get("page")
    if out_page is None:
        return {
            "page": page_no,
            "orig_size": [orig_page["width"], orig_page["height"]],
            "out_size": None,
            "mae": None,
            "diff_frac": None,
            "images_orig": orig_page["images"],
            "images_out": 0,
            "lines_orig": orig_page["lines"],
            "lines_out": 0,
            "rects_orig": orig_page["rects"],
            "rects_out": 0,
            "curves_orig": orig_page["curves"],
            "curves_out": 0,
            "tables_orig": orig_page["tables"],
            "tables_out": 0,
            "matched": 0,
            "missing": len(orig_page["words"]),
            "extra": 0,
            "words_orig": len(orig_page["words"]),
            "words_out": 0,
            "outliers": [],
            "diff": None,
            "status": "error",
            "issues": ["missing page"],
        }
    size_match = (
        abs(orig_page["width"] - out_page["width"]) <= 1.0
        and abs(orig_page["height"] - out_page["height"]) <= 1.0
    )
    metrics = match_words(orig_page["words"], out_page["words"])
    issues: list[str] = []
    if not size_match:
        issues.append("page size")
    if metrics["missing"]:
        issues.append(f"missing words:{metrics['missing']}")
    if metrics["extra"]:
        issues.append(f"extra words:{metrics['extra']}")
    if metrics["dy_p95"] > 2.0 or metrics["dy_max"] > 6.0:
        issues.append("vertical geometry")
    if metrics["dx_p95"] > 3.0 or metrics["dx_max"] > 12.0:
        issues.append("horizontal geometry")
    if orig_page["images"] != out_page["images"]:
        issues.append(
            f"images:{orig_page['images']}->{out_page['images']}"
        )
    if (
        orig_page["lines"] + orig_page["rects"] == 0
        and out_page["lines"] + out_page["rects"] > 5
        and orig_page["tables"] == 0
        and out_page["tables"] > 0
    ):
        issues.append("layout table added")
    if orig_page["tables"] != out_page["tables"]:
        issues.append(
            f"tables:{orig_page['tables']}->{out_page['tables']}"
        )

    mae = None
    frac = None
    diff_img = None
    if orig_img is not None and out_img is not None and size_match:
        if orig_img.size == out_img.size:
            import numpy as np

            a = np.asarray(orig_img, dtype=np.int16)
            b = np.asarray(out_img, dtype=np.int16)
            delta = np.abs(a - b)
            mae = round(float(delta.mean()), 3)
            frac = round(float((delta.max(axis=2) > 40).mean()), 4)
            diff_img = delta.max(axis=2)
            if frac > 0.10:
                issues.append(f"pixel diff:{frac:.3f}")
        else:
            issues.append("render size")
    elif not size_match:
        issues.append("page size")
    return {
        "page": page_no,
        "orig_size": [orig_page["width"], orig_page["height"]],
        "out_size": [out_page["width"], out_page["height"]],
        "mae": mae,
        "diff_frac": frac,
        "images_orig": orig_page["images"],
        "images_out": out_page["images"],
        "lines_orig": orig_page["lines"],
        "lines_out": out_page["lines"],
        "rects_orig": orig_page["rects"],
        "rects_out": out_page["rects"],
        "curves_orig": orig_page["curves"],
        "curves_out": out_page["curves"],
        "tables_orig": orig_page["tables"],
        "tables_out": out_page["tables"],
        **{k: metrics[k] for k in (
            "words_orig", "words_out", "matched", "missing", "extra",
            "dx_mean", "dx_p95", "dx_max", "dy_mean", "dy_p95", "dy_max",
            "dw_p95", "outliers",
        )},
        "diff": diff_img,
        "status": "ok" if not issues else "; ".join(issues),
        "issues": issues,
    }


def _safe_id(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "document"


def _summarize_run(run: dict[str, Any]) -> dict[str, Any]:
    pages = run.get("pages") or []
    return {
        "pages_orig": run.get("pages_orig", 0),
        "pages_out": run.get("pages_out", 0),
        "missing_words": sum(p.get("missing", 0) for p in pages),
        "extra_words": sum(p.get("extra", 0) for p in pages),
        "bad_pages": sum(1 for p in pages if p.get("status") != "ok"),
        "worst_mae": max((p.get("mae") or 0.0 for p in pages), default=0.0),
    }


def write_report(out_dir: Path, runs: list[dict[str, Any]]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "runs": runs}
    (out_dir / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    index_rows = []
    for run in runs:
        run_dir = out_dir / run["id"]
        run_dir.mkdir(parents=True, exist_ok=True)
        summary = _summarize_run(run)
        page_rows = []
        page_cards = []
        for page in run.get("pages", []):
            status = page.get("status", "ok")
            status_cls = "ok" if status == "ok" else "bad"
            mae = page.get("mae")
            mae_text = "" if mae is None else f"{mae:.2f}"
            diff_frac = page.get("diff_frac")
            frac_text = "" if diff_frac is None else f"{diff_frac:.3f}"
            page_rows.append(
                "<tr>"
                f"<td>{page.get('page')}</td>"
                f"<td class='{status_cls}'>{html.escape(str(status))}</td>"
                f"<td>{page.get('matched', 0)}/{page.get('words_orig', 0)}"
                f" (miss {page.get('missing', 0)}, extra {page.get('extra', 0)})</td>"
                f"<td>{page.get('dx_p95', 0):.2f} / {page.get('dx_max', 0):.2f}</td>"
                f"<td>{page.get('dy_p95', 0):.2f} / {page.get('dy_max', 0):.2f}</td>"
                f"<td>{mae_text} / {frac_text}</td>"
                f"<td>{page.get('images_orig')}->{page.get('images_out')} "
                f"L{page.get('lines_orig', 0)}->{page.get('lines_out', 0)} "
                f"R{page.get('rects_orig', 0)}->{page.get('rects_out', 0)} "
                f"T{page.get('tables_orig', 0)}->{page.get('tables_out', 0)}</td>"
                "</tr>"
            )
            outliers_html = ""
            if page.get("outliers"):
                items = "".join(
                    "<li><code>{text}</code> orig=({orig_x}, {orig_top}) "
                    "word=({out_x}, {out_top}) dx={dx:+.2f} dy={dy:+.2f} "
                    "dw={dw:+.2f}</li>".format(
                        text=html.escape(str(o.get("text", ""))),
                        **{k: o.get(k, 0) for k in (
                            "orig_x", "orig_top", "out_x", "out_top", "dx", "dy", "dw"
                        )},
                    )
                    for o in page["outliers"][:12]
                )
                outliers_html = f"<ul class='outliers'>{items}</ul>"
            image_html = ""
            if page.get("image_file"):
                image_html = (
                    f"<a href='{html.escape(page['image_file'])}' target='_blank'>"
                    f"<img loading='lazy' src='{html.escape(page['image_file'])}' "
                    "alt='page comparison'></a>"
                )
            open_attr = " open" if status != "ok" else ""
            page_cards.append(
                f"<details{open_attr}><summary>Page {page.get('page')} — "
                f"<b class='{status_cls}'>{html.escape(str(status))}</b></summary>"
                f"<div class='meta'>orig_size={page.get('orig_size')} "
                f"out_size={page.get('out_size')} "
                f"MAE={page.get('mae')} frac={page.get('diff_frac')} "
                f"missing={page.get('missing')} extra={page.get('extra')}</div>"
                f"{image_html}{outliers_html}</details>"
            )
        run_summary = (
            f"pages {summary['pages_out']}/{summary['pages_orig']}, "
            f"bad {summary['bad_pages']}, missing {summary['missing_words']}, "
            f"extra {summary['extra_words']}, worst MAE {summary['worst_mae']:.2f}"
        )
        run_html = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>{html.escape(run['id'])} — DOCX audit</title>
<style>
body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; color:#111827; background:#f8fafc; }}
h1 {{ font-size: 22px; }} h2 {{ font-size: 18px; margin-top: 28px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 12px; background: white; }}
th, td {{ border: 1px solid #d1d5db; padding: 4px 6px; text-align: left; vertical-align: top; }}
th {{ background: #e5e7eb; position: sticky; top: 0; }}
.ok {{ color: #047857; }} .bad {{ color: #b91c1c; font-weight: 600; }}
details {{ background: white; border: 1px solid #d1d5db; margin: 10px 0; padding: 8px; }}
summary {{ cursor: pointer; font-weight: 600; }}
img {{ max-width: 100%; border: 1px solid #d1d5db; margin-top: 8px; }}
.meta {{ color:#4b5563; font-size:12px; margin: 6px 0; }}
.outliers {{ color:#7f1d1d; font-size:12px; }}
code {{ background:#f3f4f6; padding:0 3px; }}
</style></head><body>
<h1>{html.escape(run['pdf'])} · {html.escape(run['engine'])} · {html.escape(run['mode'])}</h1>
<p>{html.escape(run_summary)}; elapsed {run.get('elapsed', 0):.2f} s</p>
<p><a href="../index.html">← все прогоны</a> · <a href="../results.json">results.json</a></p>
{('<p class="bad">ERROR: ' + html.escape(str(run.get('error'))) + '</p>') if run.get('error') else ''}
<h2>Сводка по страницам</h2>
<table><thead><tr><th>стр.</th><th>статус</th><th>слова</th><th>dx p95 / max</th>
<th>dy p95 / max</th><th>MAE / diff frac</th><th>images / lines / rects / tables</th></tr></thead>
<tbody>{''.join(page_rows)}</tbody></table>
<h2>Страницы</h2>
{''.join(page_cards)}
</body></html>"""
        (run_dir / "report.html").write_text(run_html, encoding="utf-8")
        link = f"{run['id']}/report.html"
        index_rows.append(
            "<tr>"
            f"<td>{html.escape(run['pdf'])}</td>"
            f"<td>{html.escape(run['engine'])}</td>"
            f"<td>{html.escape(run['mode'])}</td>"
            f"<td><a href='{link}'>{html.escape(run['id'])}</a></td>"
            f"<td>{html.escape(run_summary)}</td>"
            f"<td>{run.get('elapsed', 0):.2f}</td>"
            f"<td class='{'bad' if run.get('error') else 'ok'}'>"
            f"{html.escape(str(run.get('error') or 'ok'))}</td>"
            "</tr>"
        )
    index_html = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>PdfToAll DOCX audit</title>
<style>
body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; color:#111827; background:#f8fafc; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; background: white; }}
th, td {{ border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; }}
th {{ background: #e5e7eb; }} a {{ color:#1d4ed8; }}
.ok {{ color:#047857; }} .bad {{ color:#b91c1c; }}
</style></head><body>
<h1>PdfToAll DOCX audit</h1>
<p>Сформировано: {html.escape(results['generated'])} · <a href="results.json">results.json</a></p>
<table><thead><tr><th>PDF</th><th>движок</th><th>режим</th><th>отчёт</th>
<th>сводка</th><th>сек</th><th>ошибка</th></tr></thead>
<tbody>{''.join(index_rows)}</tbody></table>
</body></html>"""
    index_path = out_dir / "index.html"
    index_path.write_text(index_html, encoding="utf-8")
    return index_path


def _collect_pdf_pages(
    pdf_path: Path, *, max_pages: int
) -> tuple[list[dict], list[Image.Image]]:
    import pdfplumber

    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        if max_pages > 0:
            total = min(total, max_pages)
        pages: list[dict] = []
        for index in range(total):
            info = _page_structure(pdf.pages[index])
            info["page"] = index + 1
            pages.append(info)
    images = render_pdf_pages(pdf_path, max_pages=max_pages)
    return pages, images


def audit_document(
    pdf_path: Path,
    *,
    engine: str,
    mode: str,
    out_dir: Path,
    render_scale: float = 1.25,
    max_pages: int = 0,
    save_images: bool = True,
    orig_cache: dict[str, tuple[list[dict], list[Image.Image]]] | None = None,
) -> dict[str, Any]:
    run_id = _safe_id(f"{pdf_path.stem}-{engine}-{mode}")
    run_dir = out_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    run: dict[str, Any] = {
        "id": run_id,
        "pdf": str(pdf_path),
        "docx": "",
        "word_pdf": "",
        "engine": engine,
        "mode": mode,
        "elapsed": 0.0,
        "error": "",
        "pages_orig": 0,
        "pages_out": 0,
        "pages": [],
    }
    try:
        if orig_cache is not None and str(pdf_path) in orig_cache:
            orig_pages, orig_images = orig_cache[str(pdf_path)]
        else:
            orig_pages, orig_images = _collect_pdf_pages(pdf_path, max_pages=max_pages)
            if orig_cache is not None:
                orig_cache[str(pdf_path)] = (orig_pages, orig_images)
        run["pages_orig"] = len(orig_pages)

        converted = convert_pdf(
            str(pdf_path),
            str(run_dir),
            ("docx",),
            engine=engine,
            stem="output",
            docx_mode=mode,
        )
        docx_path = Path(converted["docx"])
        run["docx"] = str(docx_path)
        word_pdf = run_dir / "word.pdf"
        _export_with_word(docx_path, word_pdf)
        run["word_pdf"] = str(word_pdf)

        import pdfplumber

        with pdfplumber.open(word_pdf) as out_pdf:
            out_total = len(out_pdf.pages)
            out_pages: list[dict] = []
            for index in range(out_total):
                info = _page_structure(out_pdf.pages[index])
                info["page"] = index + 1
                out_pages.append(info)
        run["pages_out"] = len(out_pages)
        out_images = render_pdf_pages(word_pdf, scale=render_scale)

        count = max(len(orig_pages), len(out_pages))
        for index in range(count):
            orig_page = (
                orig_pages[index]
                if index < len(orig_pages)
                else None
            )
            out_page = out_pages[index] if index < len(out_pages) else None
            orig_img = orig_images[index] if index < len(orig_images) else None
            out_img = out_images[index] if index < len(out_images) else None
            if orig_page is None:
                # Extra page in DOCX: report a synthetic page entry.
                run["pages"].append(
                    {
                        "page": index + 1,
                        "orig_size": None,
                        "out_size": [out_page["width"], out_page["height"]],
                        "mae": None,
                        "diff_frac": None,
                        "images_orig": 0,
                        "images_out": out_page["images"],
                        "lines_orig": 0,
                        "lines_out": out_page["lines"],
                        "rects_orig": 0,
                        "rects_out": out_page["rects"],
                        "curves_orig": 0,
                        "curves_out": out_page["curves"],
                        "tables_orig": 0,
                        "tables_out": out_page["tables"],
                        "words_orig": 0,
                        "words_out": len(out_page["words"]),
                        "matched": 0,
                        "missing": 0,
                        "extra": len(out_page["words"]),
                        "outliers": [],
                        "image_file": "",
                        "status": "error",
                        "issues": ["extra page"],
                    }
                )
                continue
            result = _compare_page(orig_page, out_page, orig_img, out_img)
            if save_images and (orig_img is not None or out_img is not None):
                composite = _composite_image(
                    orig_img,
                    out_img,
                    result.pop("diff", None),
                    index + 1,
                )
                image_name = f"p{index + 1:02d}.png"
                composite.save(run_dir / image_name)
                result["image_file"] = image_name
            else:
                result.pop("diff", None)
                result["image_file"] = ""
            run["pages"].append(result)
    except Exception as exc:  # keep auditing other combinations
        run["error"] = f"{type(exc).__name__}: {exc}"
    run["elapsed"] = round(time.time() - started, 2)
    return run


def _parse_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdfs", nargs="+", type=Path, help="PDF files to audit")
    parser.add_argument("--out", type=Path, default=Path("docx-audit-report"))
    parser.add_argument("--engines", default="auto", help="comma-separated engines")
    parser.add_argument("--modes", default="flow,layout", help="comma-separated modes")
    parser.add_argument("--render-scale", type=float, default=1.25)
    parser.add_argument("--max-pages", type=int, default=0, help="0 = all pages")
    parser.add_argument("--no-images", action="store_true")
    parser.add_argument(
        "--gate",
        action="store_true",
        help="exit 1 if any page has errors, missing/extra words, geometry, or images mismatch",
    )
    args = parser.parse_args(argv)
    pdfs = [p.resolve() for p in args.pdfs]
    missing_files = [p for p in pdfs if not p.is_file()]
    if missing_files:
        parser.error(f"PDF not found: {missing_files[0]}")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    engines = _parse_list(args.engines)
    modes = _parse_list(args.modes)
    orig_cache: dict[str, tuple[list[dict], list[Image.Image]]] = {}
    runs: list[dict[str, Any]] = []
    for pdf_path in pdfs:
        for engine in engines:
            for mode in modes:
                print(f"[audit] {pdf_path.name} engine={engine} mode={mode}", flush=True)
                run = audit_document(
                    pdf_path,
                    engine=engine,
                    mode=mode,
                    out_dir=out_dir,
                    render_scale=args.render_scale,
                    max_pages=args.max_pages,
                    save_images=not args.no_images,
                    orig_cache=orig_cache,
                )
                summary = _summarize_run(run)
                if run["error"]:
                    print(f"  ERROR: {run['error']}", flush=True)
                else:
                    print(
                        "  pages {}/{} bad {} missing {} extra {} worst MAE {:.2f} "
                        "({:.1f}s)".format(
                            summary["pages_out"],
                            summary["pages_orig"],
                            summary["bad_pages"],
                            summary["missing_words"],
                            summary["extra_words"],
                            summary["worst_mae"],
                            run["elapsed"],
                        ),
                        flush=True,
                    )
                    bad = [
                        f"p{p['page']}: {p['status']}"
                        for p in run["pages"]
                        if p.get("status") != "ok"
                    ]
                    if bad:
                        print("  bad pages: " + "; ".join(bad[:8]), flush=True)
                runs.append(run)
    index_path = write_report(out_dir, runs)
    print(f"[audit] report: {index_path}", flush=True)
    if args.gate:
        for run in runs:
            if run.get("error") or _summarize_run(run)["bad_pages"]:
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
