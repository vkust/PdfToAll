#!/usr/bin/env python3
r"""Quality gates for the experimental `unidoc` engine through the PdfToAll adapter.

This is a development script (not part of the shipped package). It calls
`pdftoall.convert.parse(..., engine="unidoc")` on a small set of real PDFs and
compares the extracted text with a reference engine (`native` or `docling`) on
the same input. Metrics are computed locally (the same tokenizer and
SequenceMatcher order ratio as `benchmarks/run_benchmark.py`); there is no
`pdftoall.metrics` module.

Gates:
  * samples/quarterly-review.pdf vs native:
        text_f1 >= 0.99, order >= 0.99, tables == 2;
  * benchmarks/public_corpus/arxiv_resnet.pdf and arxiv_bert.pdf, first 4 pages
    (pypdf slice) vs docling on the same slice:
        text_f1 >= 0.98, order >= 0.95;
  * arctic PDF (default C:/Users/vkust/Downloads/Условия полетов в арктике 2022 год.pdf
    if it exists, or --arctic) vs native: text_f1 >= 0.99, order >= 0.99,
    pages == 76, tables == 3. A missing optional default-path arctic PDF is
    reported as skipped and does not fail the gate; an explicitly passed
    --arctic path that does not exist is a gate failure.

The engine binary is taken from --bin (overrides UNIDOC_ENGINE_BIN); the OCR
models directory is passed through UNIDOC_MODELS_DIR. Prints a JSON summary and
exits with status 1 when any gate fails.

Run from the repository root in the PdfToAll venv:
    python benchmarks/unidoc_gate.py --bin "$env:TEMP\opencode\unidoc-target\release\unidoc-engine.exe"
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pdftoall.convert import parse  # noqa: E402

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
DEFAULT_ARCTIC = Path(r"C:\Users\vkust\Downloads\Условия полетов в арктике 2022 год.pdf")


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


def evaluate(
    name: str,
    reference_text: str,
    reference_label: str,
    unidoc_doc,
    *,
    min_f1: float,
    min_order: float,
    extra_checks: dict[str, bool] | None = None,
    extra_details: dict | None = None,
) -> dict:
    actual_text = document_text(unidoc_doc)
    metrics = text_metrics(reference_text, actual_text)
    checks = {
        f"text_f1>={min_f1}": metrics["text_f1"] >= min_f1,
        f"order>={min_order}": metrics["order"] >= min_order,
    }
    if extra_checks:
        checks.update(extra_checks)
    result = {
        "name": name,
        "ok": all(checks.values()),
        "reference": reference_label,
        "pages": len(unidoc_doc.pages),
        "tables": len(unidoc_doc.tables),
        "text_f1": metrics["text_f1"],
        "order": metrics["order"],
        "precision": metrics["precision"],
        "recall": metrics["recall"],
        "expected_words": metrics["expected_words"],
        "actual_words": metrics["actual_words"],
        "checks": checks,
    }
    if extra_details:
        result.update(extra_details)
    return result


def run_gate(name: str, func, results: list[dict]) -> None:
    try:
        entry = func()
    except Exception as exc:
        entry = {"name": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    results.append(entry)
    status = "PASS" if entry.get("ok") else "FAIL"
    print(f"[{status}] {name}: {entry.get('error') or ''}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bin", default=os.environ.get("UNIDOC_ENGINE_BIN", ""), help="path to unidoc-engine.exe")
    parser.add_argument(
        "--arctic",
        default=None,
        help=(
            "optional arctic PDF for the 76-page gate; a missing default path is "
            "skipped, but an explicit --arctic path that does not exist fails the gate"
        ),
    )
    parser.add_argument("--arxiv-pages", type=int, default=4, help="pages sliced from the arXiv two-column PDFs")
    args = parser.parse_args(argv)

    if args.bin:
        os.environ["UNIDOC_ENGINE_BIN"] = str(Path(args.bin).resolve())
    if not os.environ.get("UNIDOC_ENGINE_BIN"):
        parser.error("--bin or UNIDOC_ENGINE_BIN is required")

    results: list[dict] = []
    arxiv_pages = max(1, args.arxiv_pages)

    def quarterly_gate() -> dict:
        source = ROOT / "samples" / "quarterly-review.pdf"
        native = parse(str(source), engine="native")
        unidoc = parse(str(source), engine="unidoc")
        return evaluate(
            "quarterly-review",
            document_text(native),
            "native",
            unidoc,
            min_f1=0.99,
            min_order=0.99,
            extra_checks={"tables==2": len(unidoc.tables) == 2},
        )

    run_gate("quarterly-review", quarterly_gate, results)

    with tempfile.TemporaryDirectory(prefix="unidoc-gate-") as tmp:
        tmp_dir = Path(tmp)
        for stem in ("arxiv_resnet", "arxiv_bert"):
            def arxiv_gate(stem: str = stem, tmp_dir: Path = tmp_dir) -> dict:
                source = ROOT / "benchmarks" / "public_corpus" / f"{stem}.pdf"
                if not source.is_file():
                    raise FileNotFoundError(f"{source} (run benchmarks/fetch_public_corpus.py)")
                sliced = slice_pdf(source, arxiv_pages, tmp_dir / f"{stem}-first-{arxiv_pages}.pdf")
                reference = parse(str(sliced), engine="docling")
                unidoc = parse(str(sliced), engine="unidoc")
                return evaluate(
                    f"{stem} (first {arxiv_pages} pages)",
                    document_text(reference),
                    "docling",
                    unidoc,
                    min_f1=0.98,
                    min_order=0.95,
                    extra_checks={"pages>0": len(unidoc.pages) > 0},
                )

            run_gate(f"{stem} (first {arxiv_pages} pages)", arxiv_gate, results)

    arctic_explicit = args.arctic is not None
    arctic = Path(args.arctic) if arctic_explicit else Path(str(DEFAULT_ARCTIC))
    if not arctic.is_file():
        if arctic_explicit:
            reason = f"arctic PDF not found: {arctic} (explicit --arctic)"
            entry = {"name": "arctic", "ok": False, "error": reason}
            results.append(entry)
            print(f"[FAIL] arctic: {reason}", file=sys.stderr, flush=True)
        else:
            reason = f"arctic PDF not found: {arctic} (default path; skipped)"
            entry = {"name": "arctic", "ok": True, "skipped": True, "reason": reason}
            results.append(entry)
            print(f"[SKIP] arctic: {reason}", file=sys.stderr, flush=True)
    else:
        def arctic_gate() -> dict:
            native = parse(str(arctic), engine="native")
            unidoc = parse(str(arctic), engine="unidoc")
            return evaluate(
                "arctic",
                document_text(native),
                "native",
                unidoc,
                min_f1=0.99,
                min_order=0.99,
                extra_checks={
                    "pages==76": len(unidoc.pages) == 76,
                    "tables==3": len(unidoc.tables) == 3,
                },
            )

        run_gate("arctic", arctic_gate, results)

    failed = [entry for entry in results if not entry.get("ok")]
    skipped = [entry["name"] for entry in results if entry.get("skipped")]
    summary = {
        "engine": "unidoc",
        "binary": os.environ.get("UNIDOC_ENGINE_BIN"),
        "models_dir": os.environ.get("UNIDOC_MODELS_DIR"),
        "ok": not failed,
        "failed": [entry["name"] for entry in failed],
        "skipped": skipped,
        "results": results,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
