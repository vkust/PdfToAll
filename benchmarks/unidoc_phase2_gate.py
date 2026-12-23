#!/usr/bin/env python3
# ruff: noqa: RUF001  (Russian markdown report strings contain Cyrillic)
r"""Phase 2 quality gates for the experimental `unidoc` engine through PdfToAll.

This development script (not part of the shipped package) runs
`pdftoall.convert.parse(..., engine="unidoc")` on real scans and forms from
`benchmarks/public_corpus/` and compares the results against references:

  * dirty OCR scans  (`dirty_corpus.json`, 1 page, en/ru/fr/es):
        average text F1 and token order vs the source page parsed natively
        (avg >= --min-dirty-f1 / --min-dirty-order);
  * camera OCR scans (`camera_corpus.json`, 1 page, en/ru/fr/es):
        same metrics vs the source page (avg >= --min-camera-f1 / order);
  * handwriting (`handwriting_corpus.json`, Gettysburg Address, 3 pages):
        text F1 / order vs `benchmarks/gettysburg_address.txt`
        (--min-handwriting-f1 / --min-handwriting-order);
  * tables (`arxiv_attention`, `arxiv_resnet`, `arxiv_bert`, `irs_w9`,
    `un_udhr_ru`, `un_udhr_en`, `scan_udhr_ru`, first --arxiv-pages pages):
        total unidoc table count >= --min-table-recall * native table count,
        and every document where native finds zero tables must also have zero
        unidoc tables (no false positives).

Metrics are computed locally with the same tokenizer / bag-of-words F1 /
SequenceMatcher order ratio as `benchmarks/run_benchmark.py`; there is no
`pdftoall.metrics` module. Per-document parse errors are gate failures, not
crashes. Prints a JSON summary to stdout, optionally writes JSON/Markdown
reports, and exits 1 if any gate fails (0 only when all gates pass).

Run from the repository root in the PdfToAll venv:
    python benchmarks/unidoc_phase2_gate.py --bin <unidoc-engine.exe> \
        --json benchmarks/unidoc_phase2_baseline.json \
        --markdown docs/unidoc_phase2_baseline.md
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import json
import os
import platform
import re
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "benchmarks"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pdftoall import __version__  # noqa: E402
from pdftoall.convert import parse  # noqa: E402

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
DEFAULT_CORPUS = BENCHMARKS / "public_corpus"
DIRTY_MANIFEST = BENCHMARKS / "dirty_corpus.json"
CAMERA_MANIFEST = BENCHMARKS / "camera_corpus.json"
HANDWRITING_MANIFEST = BENCHMARKS / "handwriting_corpus.json"
TABLE_DOCUMENTS = (
    "arxiv_attention",
    "arxiv_resnet",
    "arxiv_bert",
    "irs_w9",
    "un_udhr_ru",
    "un_udhr_en",
    "scan_udhr_ru",
)
OCR_GATE_NAMES = ("dirty", "camera", "handwriting")


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.casefold())


def text_metrics(expected: str, actual: str) -> dict:
    """Bag-of-words F1 and token-sequence order ratio (as in run_benchmark.py)."""
    exp = tokens(expected)
    act = tokens(actual)
    if not exp:
        return {"text_f1": 0.0, "order": 0.0, "expected_words": 0, "actual_words": len(act)}
    exp_counter, act_counter = Counter(exp), Counter(act)
    overlap = sum((exp_counter & act_counter).values())
    precision = overlap / len(act) if act else 0.0
    recall = overlap / len(exp)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    order = difflib.SequenceMatcher(None, exp, act, autojunk=False).ratio() if act else 0.0
    return {
        "text_f1": round(f1, 4),
        "order": round(order, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "expected_words": len(exp),
        "actual_words": len(act),
    }


def document_text(document) -> str:
    return "\n".join(page.text for page in document.pages)


def load_manifest(path: Path | str) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    documents = data["documents"] if isinstance(data, dict) else data
    if not isinstance(documents, list):
        raise ValueError(f"unsupported manifest structure: {path}")
    return documents


def handwriting_reference(manifest: Path | str | None = None) -> str:
    """Read the reference transcription declared by the handwriting manifest."""
    path = Path(manifest) if manifest is not None else HANDWRITING_MANIFEST
    documents = load_manifest(path)
    if not documents:
        raise ValueError(f"handwriting manifest has no documents: {path}")
    reference_file = documents[0].get("reference_text_file")
    if not reference_file:
        raise KeyError(f"handwriting manifest has no reference_text_file: {path}")
    reference_path = Path(reference_file)
    if not reference_path.is_absolute():
        reference_path = path.parent / reference_path
    return reference_path.read_text(encoding="utf-8")


@contextlib.contextmanager
def _engine_bin(bin_path: str | os.PathLike[str] | None):
    """Temporarily point the unidoc adapter at `bin_path` (if given)."""
    if not bin_path:
        yield
        return
    previous = os.environ.get("UNIDOC_ENGINE_BIN")
    os.environ["UNIDOC_ENGINE_BIN"] = str(Path(bin_path).resolve())
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("UNIDOC_ENGINE_BIN", None)
        else:
            os.environ["UNIDOC_ENGINE_BIN"] = previous


def ocr_metrics_for_doc(
    bin: str | os.PathLike[str] | None,
    src: Path | str,
    ref_text: str,
) -> dict:
    """Parse `src` with the unidoc engine and compare its text to `ref_text`."""
    with _engine_bin(bin):
        t0 = time.perf_counter()
        document = parse(str(src), engine="unidoc")
        elapsed = time.perf_counter() - t0
    metrics = text_metrics(ref_text, document_text(document))
    return {
        "pages": document.page_count,
        "chars": document.char_count,
        "tables": len(document.tables),
        "seconds": round(elapsed, 3),
        **metrics,
    }


def ocr_gate(documents: dict[str, dict], *, min_f1: float, min_order: float) -> dict:
    """Average OCR F1/order across documents and enforce minimum thresholds."""
    valid = [item for item in documents.values() if "error" not in item]
    errors = [
        f"{doc_id}: {item['error']}"
        for doc_id, item in documents.items()
        if "error" in item
    ]
    avg_f1 = sum(float(item["text_f1"]) for item in valid) / len(valid) if valid else 0.0
    avg_order = sum(float(item["order"]) for item in valid) / len(valid) if valid else 0.0
    checks = {
        "avg_f1": bool(valid) and avg_f1 + 1e-9 >= min_f1,
        "avg_order": bool(valid) and avg_order + 1e-9 >= min_order,
        "no_errors": not errors,
    }
    failures = list(errors)
    if not valid:
        failures.append("no OCR documents succeeded")
    else:
        if not checks["avg_f1"]:
            failures.append(f"avg OCR text F1 {avg_f1:.4f} < {min_f1:.4f}")
        if not checks["avg_order"]:
            failures.append(f"avg OCR order {avg_order:.4f} < {min_order:.4f}")
    return {
        "ok": all(checks.values()),
        "avg_f1": round(avg_f1, 4),
        "avg_order": round(avg_order, 4),
        "min_f1": min_f1,
        "min_order": min_order,
        "documents_ok": len(valid),
        "documents_total": len(documents),
        "checks": checks,
        "failures": failures,
        "documents": documents,
    }


def table_gate(documents: dict[str, dict], *, min_recall: float) -> dict:
    """Compare unidoc vs native table counts and reject false positives.

    Recall is computed on totals over successfully parsed documents: unidoc
    tables must cover at least `min_recall` of the native total. Any document
    where native finds zero tables must also have zero unidoc tables.
    """
    valid = {doc_id: item for doc_id, item in documents.items() if "error" not in item}
    errors = [
        f"{doc_id}: {item['error']}"
        for doc_id, item in documents.items()
        if "error" in item
    ]
    native_total = sum(int(item["native_tables"]) for item in valid.values())
    unidoc_total = sum(int(item["unidoc_tables"]) for item in valid.values())
    if native_total > 0:
        recall = unidoc_total / native_total
        recall_ok = unidoc_total + 1e-9 >= min_recall * native_total
    else:
        recall = 1.0 if unidoc_total == 0 else 0.0
        recall_ok = unidoc_total == 0
    zero_native_documents = [
        doc_id for doc_id, item in valid.items() if int(item["native_tables"]) == 0
    ]
    false_positives = [
        doc_id
        for doc_id, item in valid.items()
        if int(item["native_tables"]) == 0 and int(item["unidoc_tables"]) > 0
    ]
    checks = {
        "recall": recall_ok,
        "no_false_positives": not false_positives,
        "no_errors": not errors,
    }
    failures = list(errors)
    if not recall_ok:
        failures.append(
            f"table recall {recall:.4f} (unidoc {unidoc_total} / native {native_total}) < {min_recall:.4f}"
        )
    for doc_id in false_positives:
        item = valid[doc_id]
        failures.append(
            f"false positive tables on native-zero doc '{doc_id}': "
            f"unidoc={item['unidoc_tables']} native=0"
        )
    return {
        "ok": all(checks.values()),
        "native_total": native_total,
        "unidoc_total": unidoc_total,
        "recall": round(recall, 4),
        "min_recall": min_recall,
        "recall_ok": recall_ok,
        "false_positive_ok": not false_positives,
        "false_positives": false_positives,
        "zero_native_documents": zero_native_documents,
        "checks": checks,
        "failures": failures,
        "documents": documents,
    }


def _failed_ocr_gate(message: str, *, min_f1: float, min_order: float) -> dict:
    gate = ocr_gate({}, min_f1=min_f1, min_order=min_order)
    gate["error"] = message
    gate["failures"] = [message, *gate["failures"]]
    return gate


def _native_reference(
    corpus: Path,
    doc: dict,
    by_id: dict[str, dict],
    cache: dict[tuple[str, int | None], str],
) -> str:
    source_id = doc["derived_from"]
    page_limit = int(doc.get("rasterize_pages", 0)) or None
    key = (source_id, page_limit)
    if key not in cache:
        source = corpus / by_id[source_id]["file"]
        parsed = parse(str(source), engine="native")
        cache[key] = "\n".join(page.text for page in parsed.pages[:page_limit])
    return cache[key]


def run_ocr_scan_gate(
    corpus: Path,
    manifest_path: Path,
    bin_path: str | os.PathLike[str] | None,
    *,
    min_f1: float,
    min_order: float,
) -> dict:
    """Run the dirty/camera OCR gate for degraded scans declared in a manifest."""
    try:
        entries = load_manifest(manifest_path)
    except Exception as exc:
        return _failed_ocr_gate(
            f"cannot read manifest {manifest_path}: {type(exc).__name__}: {exc}",
            min_f1=min_f1,
            min_order=min_order,
        )
    by_id = {entry["id"]: entry for entry in entries}
    selected = [
        entry for entry in entries if entry.get("derived_from") and "degrade" in entry
    ]
    if not selected:
        return _failed_ocr_gate(
            f"no degraded scans in manifest {manifest_path}",
            min_f1=min_f1,
            min_order=min_order,
        )
    cache: dict[tuple[str, int | None], str] = {}
    documents: dict[str, dict] = {}
    for entry in selected:
        doc_id = entry["id"]
        try:
            src = corpus / entry["file"]
            if not src.is_file():
                raise FileNotFoundError(
                    f"{src} (run benchmarks/fetch_public_corpus.py first)"
                )
            ref_text = _native_reference(corpus, entry, by_id, cache)
            documents[doc_id] = ocr_metrics_for_doc(bin_path, src, ref_text)
        except Exception as exc:
            documents[doc_id] = {"error": f"{type(exc).__name__}: {exc}"}
    return ocr_gate(documents, min_f1=min_f1, min_order=min_order)


def run_handwriting_gate(
    corpus: Path,
    manifest_path: Path,
    bin_path: str | os.PathLike[str] | None,
    *,
    min_f1: float,
    min_order: float,
) -> dict:
    try:
        entries = load_manifest(manifest_path)
        reference = handwriting_reference(manifest_path)
    except Exception as exc:
        return _failed_ocr_gate(
            f"cannot read handwriting manifest/reference: {type(exc).__name__}: {exc}",
            min_f1=min_f1,
            min_order=min_order,
        )
    documents: dict[str, dict] = {}
    for entry in entries:
        doc_id = entry["id"]
        try:
            src = corpus / entry["file"]
            if not src.is_file():
                raise FileNotFoundError(
                    f"{src} (run benchmarks/fetch_public_corpus.py first)"
                )
            documents[doc_id] = ocr_metrics_for_doc(bin_path, src, reference)
        except Exception as exc:
            documents[doc_id] = {"error": f"{type(exc).__name__}: {exc}"}
    return ocr_gate(documents, min_f1=min_f1, min_order=min_order)


def slice_pdf(source: Path, pages: int, target: Path) -> Path:
    """Write the first `pages` pages of `source` to `target` with pypdf."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(source))
    writer = PdfWriter()
    for page in reader.pages[:pages]:
        writer.add_page(page)
    with target.open("wb") as handle:
        writer.write(handle)
    return target


def run_table_gate(
    corpus: Path,
    bin_path: str | os.PathLike[str] | None,
    *,
    pages: int = 4,
    min_recall: float = 0.80,
    doc_ids: tuple[str, ...] = TABLE_DOCUMENTS,
) -> dict:
    pages = max(1, int(pages))
    documents: dict[str, dict] = {}
    with _engine_bin(bin_path), tempfile.TemporaryDirectory(prefix="unidoc-phase2-tables-") as tmp:
        temp_dir = Path(tmp)
        for doc_id in doc_ids:
            src = corpus / f"{doc_id}.pdf"
            try:
                if not src.is_file():
                    raise FileNotFoundError(
                        f"{src} (run benchmarks/fetch_public_corpus.py first)"
                    )
                sliced = slice_pdf(src, pages, temp_dir / f"{doc_id}-first-{pages}.pdf")
                t0 = time.perf_counter()
                native = parse(str(sliced), engine="native")
                native_seconds = time.perf_counter() - t0
                t1 = time.perf_counter()
                unidoc = parse(str(sliced), engine="unidoc")
                unidoc_seconds = time.perf_counter() - t1
                documents[doc_id] = {
                    "native_tables": len(native.tables),
                    "unidoc_tables": len(unidoc.tables),
                    "native_pages": native.page_count,
                    "unidoc_pages": unidoc.page_count,
                    "native_seconds": round(native_seconds, 3),
                    "unidoc_seconds": round(unidoc_seconds, 3),
                }
            except Exception as exc:
                documents[doc_id] = {"error": f"{type(exc).__name__}: {exc}"}
    return table_gate(documents, min_recall=min_recall)


def _display_path(path: Path | str) -> str:
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(resolved)


def _write_text(path: Path | str, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _write_json(path: Path | str, payload: dict) -> None:
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def _number(value, digits: int = 4) -> str:
    if isinstance(value, int | float):
        return f"{value:.{digits}f}"
    return "—"


def to_markdown(summary: dict, title: str = "UniDoc Phase 2 gate") -> str:
    thresholds = summary["thresholds"]
    gates = summary["gates"]
    lines = [
        f"# {title}",
        "",
        f"Сгенерировано: {summary['generated_at']} на `{summary.get('platform', '')}`, "
        f"Python {summary.get('python', '')}. Версия pdftoall: {summary.get('pdftoall_version', '')}.",
        "",
        f"Движок: `unidoc`; бинарь: `{summary.get('binary') or '—'}`; "
        f"модели: `{summary.get('models_dir') or '—'}`; корпус: `{summary.get('corpus')}`.",
        "",
        "Итог: **"
        + ("PASS" if summary["ok"] else "FAIL")
        + "**"
        + (
            " (провалены: " + ", ".join(f"`{name}`" for name in summary["failed"]) + ")"
            if summary["failed"]
            else ""
        )
        + ".",
        "",
        "## Пороги",
        "",
        "| Гейт | Метрика | Порог |",
        "|---|---|---|",
        f"| `dirty` | avg OCR text F1 / order | {thresholds['min_dirty_f1']:.2f} / {thresholds['min_dirty_order']:.2f} |",
        f"| `camera` | avg OCR text F1 / order | {thresholds['min_camera_f1']:.2f} / {thresholds['min_camera_order']:.2f} |",
        f"| `handwriting` | text F1 / order | {thresholds['min_handwriting_f1']:.2f} / {thresholds['min_handwriting_order']:.2f} |",
        f"| `tables` | recall от native / ложные на native=0 | ≥ {thresholds['min_table_recall']:.2f} / 0 таблиц |",
        "",
        f"Срезы таблиц: первые {thresholds['arxiv_pages']} стр. каждого PDF (pypdf).",
        "",
        "## Гейты",
        "",
        "| Гейт | Статус | Значения |",
        "|---|---|---|",
    ]
    for name in ("dirty", "camera", "handwriting"):
        gate = gates.get(name) or {}
        status = "PASS" if gate.get("ok") else "FAIL"
        values = (
            f"avg F1 {_number(gate.get('avg_f1'))}, avg order {_number(gate.get('avg_order'))}, "
            f"документов OK {gate.get('documents_ok', 0)}/{gate.get('documents_total', 0)}"
        )
        if gate.get("error"):
            values += f", error: `{gate['error']}`"
        lines.append(f"| `{name}` | {status} | {values} |")
    tables = gates.get("tables") or {}
    table_status = "PASS" if tables.get("ok") else "FAIL"
    table_values = (
        f"native {tables.get('native_total', 0)}, unidoc {tables.get('unidoc_total', 0)}, "
        f"recall {_number(tables.get('recall'))}, ложных таблиц: {len(tables.get('false_positives') or [])}"
    )
    lines.append(f"| `tables` | {table_status} | {table_values} |")

    lines += [
        "",
        "## OCR по документам",
        "",
        "| Гейт | Документ | F1 | order | chars | pages | seconds | Ошибка |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in OCR_GATE_NAMES:
        documents = (gates.get(name) or {}).get("documents") or {}
        for doc_id, item in documents.items():
            if "error" in item:
                lines.append(f"| `{name}` | `{doc_id}` | — | — | — | — | — | `{item['error']}` |")
                continue
            lines.append(
                f"| `{name}` | `{doc_id}` | {_number(item.get('text_f1'))} | {_number(item.get('order'))} | "
                f"{item.get('chars', '—')} | {item.get('pages', '—')} | {_number(item.get('seconds'), 2)} | — |"
            )

    lines += [
        "",
        "## Таблицы по документам",
        "",
        "| Документ | native | unidoc | страниц native/unidoc | native, с | unidoc, с | Ошибка |",
        "|---|---|---|---|---|---|---|",
    ]
    table_documents = tables.get("documents") or {}
    for doc_id, item in table_documents.items():
        if "error" in item:
            lines.append(f"| `{doc_id}` | — | — | — | — | — | `{item['error']}` |")
            continue
        lines.append(
            f"| `{doc_id}` | {item.get('native_tables', '—')} | {item.get('unidoc_tables', '—')} | "
            f"{item.get('native_pages', '—')}/{item.get('unidoc_pages', '—')} | "
            f"{_number(item.get('native_seconds'), 2)} | {_number(item.get('unidoc_seconds'), 2)} | — |"
        )
    zero_native = tables.get("zero_native_documents") or []
    if zero_native:
        lines += [
            "",
            "Документы без таблиц в native (ложные таблицы запрещены): "
            + ", ".join(f"`{doc_id}`" for doc_id in zero_native)
            + ".",
        ]
    false_positives = tables.get("false_positives") or []
    if false_positives:
        lines += [
            "",
            "Ложные таблицы: " + ", ".join(f"`{doc_id}`" for doc_id in false_positives) + ".",
        ]

    lines += ["", "## Провалы", ""]
    if summary["failures"]:
        lines += [f"- {failure}" for failure in summary["failures"]]
    else:
        lines.append("Провалов нет.")
    lines += [
        "",
        "## Как воспроизвести",
        "",
        "```bash",
        "python benchmarks/unidoc_phase2_gate.py --bin <unidoc-engine.exe> \\",
        "    --json benchmarks/unidoc_phase2_baseline.json \\",
        "    --markdown docs/unidoc_phase2_baseline.md",
        "```",
        "",
    ]
    return "\n".join(lines)


def _safe_gate(name: str, runner) -> dict:
    try:
        return runner()
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        print(f"[FAIL] {name}: {message}", file=sys.stderr, flush=True)
        return {"ok": False, "error": message, "failures": [message]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--bin",
        default=None,
        help="path to unidoc-engine executable (defaults to UNIDOC_ENGINE_BIN / adapter discovery)",
    )
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="public corpus directory")
    parser.add_argument("--ocr-json", default=None, help="optional OCR gates JSON output path")
    parser.add_argument("--tables-json", default=None, help="optional table gate JSON output path")
    parser.add_argument("--json", default=None, help="optional full summary JSON output path")
    parser.add_argument("--markdown", default=None, help="optional Markdown report output path")
    parser.add_argument("--min-dirty-f1", type=float, default=0.85)
    parser.add_argument("--min-dirty-order", type=float, default=0.85)
    parser.add_argument("--min-camera-f1", type=float, default=0.85)
    parser.add_argument("--min-camera-order", type=float, default=0.85)
    parser.add_argument("--min-handwriting-f1", type=float, default=0.55)
    parser.add_argument("--min-handwriting-order", type=float, default=0.50)
    parser.add_argument("--min-table-recall", type=float, default=0.80)
    parser.add_argument("--arxiv-pages", type=int, default=4, help="pages sliced for the table gate")
    args = parser.parse_args(argv)

    corpus = Path(args.corpus)
    bin_path = args.bin or os.environ.get("UNIDOC_ENGINE_BIN") or None
    table_pages = max(1, args.arxiv_pages)
    thresholds = {
        "min_dirty_f1": args.min_dirty_f1,
        "min_dirty_order": args.min_dirty_order,
        "min_camera_f1": args.min_camera_f1,
        "min_camera_order": args.min_camera_order,
        "min_handwriting_f1": args.min_handwriting_f1,
        "min_handwriting_order": args.min_handwriting_order,
        "min_table_recall": args.min_table_recall,
        "arxiv_pages": table_pages,
    }

    gates = {
        "dirty": _safe_gate(
            "dirty",
            lambda: run_ocr_scan_gate(
                corpus,
                DIRTY_MANIFEST,
                bin_path,
                min_f1=args.min_dirty_f1,
                min_order=args.min_dirty_order,
            ),
        ),
        "camera": _safe_gate(
            "camera",
            lambda: run_ocr_scan_gate(
                corpus,
                CAMERA_MANIFEST,
                bin_path,
                min_f1=args.min_camera_f1,
                min_order=args.min_camera_order,
            ),
        ),
        "handwriting": _safe_gate(
            "handwriting",
            lambda: run_handwriting_gate(
                corpus,
                HANDWRITING_MANIFEST,
                bin_path,
                min_f1=args.min_handwriting_f1,
                min_order=args.min_handwriting_order,
            ),
        ),
        "tables": _safe_gate(
            "tables",
            lambda: run_table_gate(
                corpus,
                bin_path,
                pages=table_pages,
                min_recall=args.min_table_recall,
            ),
        ),
    }
    failed = [name for name, gate in gates.items() if not gate.get("ok")]
    failures = [
        f"{name}: {failure}"
        for name, gate in gates.items()
        if not gate.get("ok")
        for failure in (gate.get("failures") or ["gate failed"])
    ]
    summary = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "engine": "unidoc",
        "binary": str(Path(bin_path).resolve()) if bin_path else None,
        "models_dir": os.environ.get("UNIDOC_MODELS_DIR"),
        "corpus": _display_path(corpus),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "pdftoall_version": __version__,
        "thresholds": thresholds,
        "ok": not failed,
        "failed": failed,
        "failures": failures,
        "gates": gates,
    }

    for name, gate in gates.items():
        status = "PASS" if gate.get("ok") else "FAIL"
        detail = gate.get("error") or (gate.get("failures") or [""])[0]
        print(f"[{status}] {name}: {detail}", file=sys.stderr, flush=True)

    if args.ocr_json:
        ocr_gates = {name: gates[name] for name in OCR_GATE_NAMES}
        ocr_failed = [name for name, gate in ocr_gates.items() if not gate.get("ok")]
        _write_json(
            args.ocr_json,
            {
                "generated_at": summary["generated_at"],
                "engine": "unidoc",
                "binary": summary["binary"],
                "models_dir": summary["models_dir"],
                "corpus": summary["corpus"],
                "thresholds": {
                    key: thresholds[key]
                    for key in (
                        "min_dirty_f1",
                        "min_dirty_order",
                        "min_camera_f1",
                        "min_camera_order",
                        "min_handwriting_f1",
                        "min_handwriting_order",
                    )
                },
                "ok": not ocr_failed,
                "failed": ocr_failed,
                "gates": ocr_gates,
            },
        )
    if args.tables_json:
        _write_json(
            args.tables_json,
            {
                "generated_at": summary["generated_at"],
                "engine": "unidoc",
                "binary": summary["binary"],
                "models_dir": summary["models_dir"],
                "corpus": summary["corpus"],
                "thresholds": {
                    "min_table_recall": args.min_table_recall,
                    "arxiv_pages": table_pages,
                },
                "ok": gates["tables"].get("ok", False),
                "failed": [] if gates["tables"].get("ok") else ["tables"],
                "gates": {"tables": gates["tables"]},
            },
        )
    if args.json:
        _write_json(args.json, summary)
    if args.markdown:
        _write_text(args.markdown, to_markdown(summary))

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
