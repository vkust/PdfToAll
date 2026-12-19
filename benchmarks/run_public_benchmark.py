#!/usr/bin/env python3
# ruff: noqa: RUF001  (Russian report strings intentionally contain Cyrillic)
"""Engine benchmark on public PDFs from a corpus manifest (public_corpus/ocr_corpus).

Unlike run_benchmark.py (synthetic corpus with ground truth), public documents
have no word-level reference except derived scans generated from a downloadable
digital source; those get OCR text F1/order against the source pages. For every
document we measure pages/chars/tables/images/time, record `detect()` and
`resolve_engine("auto")`, and optionally compare the LibreOffice bridge. A
document's `ocr_lang` (e.g. "fr,en") is exported as PDFTOALL_OCR_LANG for the
duration of its parse so docling EasyOCR uses the right language models.

    python benchmarks/fetch_public_corpus.py
    python benchmarks/run_public_benchmark.py
    python benchmarks/run_public_benchmark.py --engines native,libreoffice
    STIRLING_URL=http://127.0.0.1:8080 python benchmarks/run_public_benchmark.py --engines native,stirling
    python benchmarks/fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json
    python benchmarks/run_public_benchmark.py --manifest benchmarks/ocr_corpus.json \
        --ids scan_udhr_en,scan_udhr_ru,scan_udhr_fr,scan_udhr_es \
        --max-pages 2 --no-warmup --title "Бенчмарк OCR на публичном корпусе сканов" \
        --markdown docs/ocr_benchmark.md --json benchmarks/ocr_results.json
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import platform
import sys
import tempfile
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "benchmarks"
for entry in (ROOT / "src", BENCHMARKS):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from run_benchmark import text_metrics  # noqa: E402

from pdftoall.convert import convert_with_libreoffice, detect, parse  # noqa: E402
from pdftoall.engines import EngineError, available_engines, resolve_engine  # noqa: E402

MANIFEST = BENCHMARKS / "public_corpus.json"
DEFAULT_CORPUS = BENCHMARKS / "public_corpus"


def _version(distribution: str) -> str | None:
    if distribution == "pdftoall":
        from pdftoall import __version__

        return __version__
    try:
        return md.version(distribution)
    except md.PackageNotFoundError:
        return None


def _load_manifest(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["documents"]


def _manifest_description(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    return str(data.get("description", ""))


def _limit_pages(source: Path, target: Path, max_pages: int) -> bool:
    """Copy the first `max_pages` pages when the source is longer; True if truncated."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(source))
    try:
        if max_pages <= 0 or len(pdf) <= max_pages:
            return False
        clipped = pdfium.PdfDocument.new()
        try:
            clipped.import_pages(pdf, pages=list(range(max_pages)))
            clipped.save(str(target))
        finally:
            clipped.close()
        return True
    finally:
        pdf.close()


def _docx_metrics(path: str) -> tuple[int, int, str]:
    import xml.etree.ElementTree as ET
    import zipfile

    from docx import Document as DocxDocument

    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        fallback = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
        parts: list[str] = []

        def walk(node, in_fallback: bool = False) -> None:
            inside = in_fallback or node.tag == fallback
            if not inside and node.tag == ns + "t":
                parts.append(node.text or "")
            for child in node:
                walk(child, inside)

        walk(root)
        return len("".join(parts)), len(DocxDocument(path).tables), "".join(parts)
    except Exception:
        doc = DocxDocument(path)
        text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
        return len(text), len(doc.tables), text


def _stirling_convert(src: Path, temp_dir: Path) -> dict:
    base = os.environ.get("STIRLING_URL", "http://127.0.0.1:8080").rstrip("/")
    url = f"{base}/api/v1/convert/pdf/word"
    boundary = "----pdftoall" + uuid.uuid4().hex
    payload = src.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="fileInput"; filename="{src.name}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + payload + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="outputFormat"\r\n\r\n'
        "docx"
        f"\r\n--{boundary}--\r\n"
    ).encode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/octet-stream",
            "User-Agent": "PdfToAll-benchmark/0.1",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(request, timeout=240) as response:
        result = response.read()
    elapsed = time.perf_counter() - t0
    if not result.startswith(b"PK"):
        raise RuntimeError(f"Stirling returned non-DOCX response ({len(result)} bytes)")
    out_dir = temp_dir / "stirling"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{src.stem}.docx"
    target.write_bytes(result)
    chars, tables, text = _docx_metrics(str(target))
    return {
        "seconds": round(elapsed, 3),
        "chars": chars,
        "tables": tables,
        "pages": None,
        "images": None,
        "scanned": None,
        "text": text,
    }


def _run_engine(src: Path, engine: str, temp_dir: Path | None = None) -> dict:
    if engine == "stirling":
        assert temp_dir is not None
        return _stirling_convert(src, temp_dir)
    if engine == "libreoffice":
        from pdftoall.convert import validate_libreoffice_output

        assert temp_dir is not None
        out_dir = temp_dir / "libreoffice"
        t0 = time.perf_counter()
        path = convert_with_libreoffice(str(src), "docx", str(out_dir))
        validate_libreoffice_output(path)
        elapsed = time.perf_counter() - t0
        chars, tables, text = _docx_metrics(path)
        return {
            "seconds": round(elapsed, 3),
            "chars": chars,
            "tables": tables,
            "pages": None,
            "images": None,
            "scanned": None,
            "text": text,
        }
    t0 = time.perf_counter()
    parsed = parse(str(src), engine=engine)
    elapsed = time.perf_counter() - t0
    text = "\n".join(page.text for page in parsed.pages)
    return {
        "seconds": round(elapsed, 3),
        "chars": parsed.char_count,
        "tables": len(parsed.tables),
        "pages": parsed.page_count,
        "images": sum(
            1 for page in parsed.pages for block in page.blocks if block.image is not None
        ),
        "scanned": parsed.scanned,
        "text": text,
    }


def run(
    manifest_path: Path,
    corpus_dir: Path,
    engines: list[str],
    warmup: bool = True,
    max_pages: int = 4,
    ids: list[str] | None = None,
) -> dict:
    all_documents = _load_manifest(manifest_path)
    by_id = {doc["id"]: doc for doc in all_documents}
    documents = [doc for doc in all_documents if not ids or doc["id"] in ids]
    if not documents:
        raise ValueError("no documents selected")
    try:
        manifest_display = str(manifest_path.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        manifest_display = manifest_path.name
    for doc in documents:
        path = corpus_dir / doc["file"]
        if not path.exists():
            raise FileNotFoundError(
                f"{path} is missing; run `python benchmarks/fetch_public_corpus.py` first"
            )
    available = available_engines()
    reference_cache: dict[str, str] = {}

    def reference_text(doc: dict) -> str | None:
        if doc.get("reference_text_file"):
            return (manifest_path.parent / doc["reference_text_file"]).read_text(encoding="utf-8")
        if doc.get("reference_text"):
            return str(doc["reference_text"])
        source_id = doc.get("derived_from")
        if not source_id:
            return None
        if source_id not in reference_cache:
            source = corpus_dir / by_id[source_id]["file"]
            parsed = parse(str(source), engine="native")
            page_limit = int(doc.get("rasterize_pages", 0)) or None
            reference_cache[source_id] = "\n".join(
                page.text for page in parsed.pages[:page_limit]
            )
        return reference_cache[source_id]

    warmup_seconds: dict[str, float] = {}
    if warmup:
        candidates = [doc for doc in documents if "url" in doc] or documents
        smallest = min(candidates, key=lambda doc: doc.get("bytes", 10**12))
        warmup_src = corpus_dir / smallest["file"]
        for engine in engines:
            if engine in ("libreoffice", "stirling"):
                continue
            t0 = time.perf_counter()
            try:
                parse(str(warmup_src), engine=engine)
                warmup_seconds[engine] = round(time.perf_counter() - t0, 3)
            except Exception as exc:  # warmup failures show up as per-doc errors later
                warmup_seconds[engine] = round(time.perf_counter() - t0, 3)
                print(f"warmup failed for {engine}: {type(exc).__name__}: {exc}", file=sys.stderr)

    auto_info: dict[str, dict] = {}
    for doc in documents:
        path = corpus_dir / doc["file"]
        info = detect(str(path))
        try:
            auto_choice = resolve_engine("auto", str(path))
        except EngineError as exc:
            auto_choice = f"error: {exc}"
        auto_info[doc["id"]] = {
            "pages_full": info["pages"],
            "columns": info["columns"],
            "scanned": info["scanned"],
            "multi_column": info["multi_column"],
            "auto_choice": auto_choice,
            "expected_engine": doc.get("expected_engine"),
        }

    results: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="pdftoall-public-") as tmp:
        temp_dir = Path(tmp)
        bench_sources: dict[str, Path] = {}
        truncated: dict[str, bool] = {}
        for doc in documents:
            src = corpus_dir / doc["file"]
            if max_pages > 0:
                clipped = temp_dir / "slices" / doc["file"]
                clipped.parent.mkdir(parents=True, exist_ok=True)
                if _limit_pages(src, clipped, max_pages):
                    bench_sources[doc["id"]] = clipped
                    truncated[doc["id"]] = True
                    continue
            bench_sources[doc["id"]] = src
            truncated[doc["id"]] = False
        for engine in engines:
            per_doc: dict[str, dict] = {}
            for doc in documents:
                path = bench_sources[doc["id"]]
                item: dict = {}
                print(f"[{engine}] {doc['id']} ...", file=sys.stderr, flush=True)
                ocr_lang = doc.get("ocr_lang")
                previous_lang = os.environ.get("PDFTOALL_OCR_LANG")
                if ocr_lang:
                    os.environ["PDFTOALL_OCR_LANG"] = str(ocr_lang)
                try:
                    measured = _run_engine(path, engine, temp_dir)
                    text = measured.pop("text", None)
                    item.update(measured)
                    ref = reference_text(doc)
                    if text is not None and ref:
                        metrics = text_metrics(ref, text)
                        item["ocr_text_f1"] = metrics["text_f1"]
                        item["ocr_order"] = metrics["order"]
                    print(
                        f"[{engine}] {doc['id']} ok {item.get('seconds')}s chars={item.get('chars')}",
                        file=sys.stderr,
                        flush=True,
                    )
                except Exception as exc:
                    item = {"seconds": None, "error": f"{type(exc).__name__}: {exc}"}
                    print(f"[{engine}] {doc['id']} ERROR {item['error']}", file=sys.stderr, flush=True)
                finally:
                    if ocr_lang:
                        if previous_lang is None:
                            os.environ.pop("PDFTOALL_OCR_LANG", None)
                        else:
                            os.environ["PDFTOALL_OCR_LANG"] = previous_lang
                per_doc[doc["id"]] = item
            results[engine] = per_doc

    summary: dict[str, dict] = {}
    for engine, per_doc in results.items():
        ok = [item for item in per_doc.values() if "error" not in item]
        times = [item["seconds"] for item in ok if item.get("seconds") is not None]
        summary[engine] = {
            "documents_ok": len(ok),
            "documents_total": len(per_doc),
            "total_seconds": round(sum(times), 3),
            "avg_seconds": round(sum(times) / len(times), 3) if times else None,
            "total_chars": sum(item.get("chars", 0) for item in ok),
            "total_tables": sum(item.get("tables", 0) for item in ok),
            "total_images": sum(item.get("images") or 0 for item in ok),
        }

    auto_matches = sum(
        1
        for info in auto_info.values()
        if info["expected_engine"] and info["auto_choice"] == info["expected_engine"]
    )
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "versions": {
                name: _version(name) for name in ("pdftoall", "docling", "marker-pdf", "easyocr")
            },
            "engines_available": available,
        },
        "warmup_seconds": warmup_seconds,
        "manifest": manifest_display,
        "description": _manifest_description(manifest_path),
        "engines": engines,
        "ids": ids or [],
        "max_pages": max_pages,
        "truncated": truncated,
        "documents": documents,
        "auto_routing": {
            "matched": auto_matches,
            "total": sum(1 for info in auto_info.values() if info["expected_engine"]),
            "items": auto_info,
        },
        "summary": summary,
        "results": results,
    }


def to_markdown(data: dict, title: str = "Бенчмарк на публичном корпусе PDF") -> str:
    manifest = data.get("manifest", "benchmarks/public_corpus.json")
    if manifest == "benchmarks/public_corpus.json":
        corpus_line = (
            "Корпус: `benchmarks/public_corpus.json` — реальные публичные PDF разных макетов (статьи arXiv, "
            "форма IRS, документы ООН на английском и русском, производный скан). Сами PDF не коммитятся; "
            "URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py`."
        )
    else:
        description = data.get("description") or "реальные публичные PDF"
        corpus_line = (
            f"Корпус: `{manifest}` — {description} Сами PDF не коммитятся; URL, размеры и SHA-256 "
            f"зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest {manifest}`."
        )
    lines = [
        f"# {title}",
        "",
        f"Сгенерировано: {data['generated_at']} на `{data['machine']['platform']}`, "
        f"Python {data['machine']['python']}. Версии: "
        + ", ".join(f"{key} {value}" for key, value in data["machine"]["versions"].items() if value),
        "",
        corpus_line,
        "",
        "## Документы",
        "",
        "| ID | Тип | Источник | Лицензия |",
        "|---|---|---|---|",
    ]
    url_by_id = {doc["id"]: doc.get("url") or f"derived from `{doc.get('derived_from')}`" for doc in data["documents"]}
    for doc in data["documents"]:
        url = url_by_id[doc["id"]]
        link = f"[{doc.get('source', doc['id'])}]({url})" if url.startswith("https://") else f"{doc.get('source', doc['id'])} ({url})"
        lines.append(f"| `{doc['id']}` | {', '.join(doc.get('kind', []))} | {link} | {doc.get('license', '')} |")

    routing = data["auto_routing"]
    lines += [
        "",
        "## Авто-роутинг (`detect()` + `resolve_engine(\"auto\")`)" ,
        "",
        f"Совпадений с ожидаемым движком: **{routing['matched']}/{routing['total']}**.",
        "",
        "| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |",
        "|---|---|---|---|---|---|",
    ]
    for doc in data["documents"]:
        info = routing["items"][doc["id"]]
        match = "да" if info["expected_engine"] == info["auto_choice"] else "нет"
        lines.append(
            f"| `{doc['id']}` | {info['columns']} | {'да' if info['scanned'] else 'нет'} | "
            f"{info['expected_engine'] or '—'} | {info['auto_choice']} | {match} |"
        )

    lines += [
        "",
        "## Сводка по движкам",
        "",
        "| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |",
        "|---|---|---|---|---|---|---|",
    ]
    for engine, row in data["summary"].items():
        avg = f"{row['avg_seconds']:.2f}" if row["avg_seconds"] is not None else "—"
        lines.append(
            f"| {engine} | {row['documents_ok']}/{row['documents_total']} | {row['total_seconds']:.2f} | "
            f"{avg} | {row['total_chars']} | {row['total_tables']} | {row['total_images']} |"
        )
    if data.get("warmup_seconds"):
        lines += ["", "Прогрев (не входит в итоги): " + ", ".join(
            f"{engine} — {seconds:.1f} с" for engine, seconds in data["warmup_seconds"].items()
        ) + "."]

    ocr_rows: list[tuple[str, int, float, float]] = []
    for engine, per_doc in data["results"].items():
        values = [item for item in per_doc.values() if "ocr_text_f1" in item]
        if values:
            ocr_rows.append(
                (
                    engine,
                    len(values),
                    sum(item["ocr_text_f1"] for item in values) / len(values),
                    sum(item["ocr_order"] for item in values) / len(values),
                )
            )
    if len(ocr_rows) and sum(row[1] for row in ocr_rows) >= 4:
        lines += [
            "",
            "## Качество OCR на производных сканах",
            "",
            "| Движок | Сканов | Avg OCR text F1 | Avg OCR order |",
            "|---|---|---|---|",
        ]
        for engine, count, f1, order in ocr_rows:
            lines.append(f"| {engine} | {count} | {f1:.3f} | {order:.3f} |")

    if data.get("max_pages"):
        clipped = [doc_id for doc_id, flag in data.get("truncated", {}).items() if flag]
        note = (
            f"Движки сравнивались на первых {data['max_pages']} страницах каждого документа "
            "(`--max-pages`); `detect()` и `auto` считались по полному файлу."
        )
        if clipped:
            note += " Усечены: " + ", ".join(f"`{doc_id}`" for doc_id in clipped) + "."
        lines += ["", note]
    lines += [
        "",
        "## По документам",
        "",
        "| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for doc in data["documents"]:
        doc_id = doc["id"]
        for engine, per_doc in data["results"].items():
            item = per_doc[doc_id]
            if "error" in item:
                lines.append(f"| `{doc_id}` | {engine} | — | — | — | — | — | — | error: `{item['error']}` |")
                continue
            pages = item.get("pages") if item.get("pages") is not None else "—"
            images = item.get("images") if item.get("images") is not None else "—"
            f1 = f"{item['ocr_text_f1']:.3f}" if "ocr_text_f1" in item else "—"
            order = f"{item['ocr_order']:.3f}" if "ocr_order" in item else "—"
            lines.append(
                f"| `{doc_id}` | {engine} | {item['seconds']:.2f} | {pages} | {item['chars']} | "
                f"{item['tables']} | {images} | {f1} | {order} |"
            )

    lines += [
        "",
        "## Сравнение с LibreOffice / Stirling",
        "",
        "- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой "
        "`soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.",
        "- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере "
        "(`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями "
        "`fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.",
        "",
        "## Как воспроизвести",
        "",
        "```bash",
        (
            "python benchmarks/fetch_public_corpus.py"
            + ("" if manifest == "benchmarks/public_corpus.json" else f" --manifest {manifest}")
        ),
        (
            "python benchmarks/run_public_benchmark.py --markdown docs/public_benchmark.md "
            "--json benchmarks/public_results.json"
            if manifest == "benchmarks/public_corpus.json"
            else "python benchmarks/run_public_benchmark.py "
            + " ".join(
                [f"--manifest {manifest}"]
                + ([f"--ids {','.join(data['ids'])}"] if data.get("ids") else [])
                + ([f"--engines {','.join(data['engines'])}"] if data.get("engines") else [])
                + ([f"--max-pages {data['max_pages']}"] if data.get("max_pages") else [])
            )
        ),
        "# при наличии LibreOffice/unoconvert:",
        "python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice",
        "```",
        "",
    ]
    return "\n".join(lines)


def quality_gate(
    data: dict,
    *,
    min_f1: float | None = None,
    min_order: float | None = None,
    engines: list[str] | None = None,
) -> list[str]:
    """Return human-readable quality issues for a benchmark result dict.

    Checks auto-routing against each manifest document's expected engine,
    engine errors, and (when thresholds are given) per-document OCR text F1 /
    order for the selected engines. An empty list means the run passed.
    """
    issues: list[str] = []
    routing = data.get("auto_routing") or {}
    for doc_id, info in (routing.get("items") or {}).items():
        expected = info.get("expected_engine")
        actual = info.get("auto_choice")
        if expected and actual != expected:
            issues.append(f"auto routed '{doc_id}' to {actual}, expected {expected}")
    selected = set(engines) if engines else None
    for engine, per_doc in (data.get("results") or {}).items():
        if selected is not None and engine not in selected:
            continue
        for doc_id, item in (per_doc or {}).items():
            if "error" in item:
                issues.append(f"{engine} failed on '{doc_id}': {item['error']}")
            if min_f1 is not None and "ocr_text_f1" in item and item["ocr_text_f1"] < min_f1:
                issues.append(
                    f"{engine} '{doc_id}': OCR text F1 {item['ocr_text_f1']:.3f} < {min_f1:.3f}"
                )
            if min_order is not None and "ocr_order" in item and item["ocr_order"] < min_order:
                issues.append(
                    f"{engine} '{doc_id}': OCR order {item['ocr_order']:.3f} < {min_order:.3f}"
                )
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--engines", default="native,docling,marker")
    parser.add_argument("--ids", default="", help="comma-separated document ids to run")
    parser.add_argument("--max-pages", type=int, default=4, help="page limit per document (0 = all pages)")
    parser.add_argument("--no-warmup", action="store_true")
    parser.add_argument("--title", default="Бенчмарк на публичном корпусе PDF")
    parser.add_argument("--markdown", default=str(ROOT / "docs" / "public_benchmark.md"))
    parser.add_argument("--json", default=str(ROOT / "benchmarks" / "public_results.json"))
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when auto-routing mismatches, engines fail, or OCR quality is below thresholds",
    )
    parser.add_argument("--min-f1", type=float, default=0.90, help="minimum OCR text F1 with --check")
    parser.add_argument("--min-order", type=float, default=0.90, help="minimum OCR order with --check")
    parser.add_argument(
        "--check-engines",
        default="marker",
        help="comma-separated engines whose OCR thresholds are enforced by --check",
    )
    args = parser.parse_args(argv)
    engines = [item.strip() for item in args.engines.split(",") if item.strip()]
    ids = [item.strip() for item in args.ids.split(",") if item.strip()] or None
    data = run(
        Path(args.manifest),
        Path(args.corpus),
        engines,
        warmup=not args.no_warmup,
        max_pages=args.max_pages,
        ids=ids,
    )
    markdown = to_markdown(data, title=args.title)
    Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
    Path(args.markdown).write_text(markdown, encoding="utf-8")
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(markdown)
    if args.check:
        check_engines = [item.strip() for item in args.check_engines.split(",") if item.strip()]
        issues = quality_gate(
            data,
            min_f1=args.min_f1,
            min_order=args.min_order,
            engines=check_engines,
        )
        if issues:
            for issue in issues:
                print(f"QUALITY: {issue}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
