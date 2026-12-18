#!/usr/bin/env python3
# ruff: noqa: RUF001  (Russian report strings intentionally contain Cyrillic)
"""Quality/speed benchmark of PdfToAll engines on benchmarks/corpus.

Metrics:
  * text F1     - bag-of-words F1 between expected and extracted tokens;
  * order       - SequenceMatcher ratio on token sequences (catches column mixing);
  * table recall / cell accuracy - expected tables matched to predicted tables, cells compared by coordinates;
  * time        - wall seconds for `parse()` after one warm-up call per engine.

Run from repo root in the venv with docling/marker installed:
    python benchmarks/run_benchmark.py --markdown docs/benchmark.md --json benchmarks/results.json
"""

from __future__ import annotations

import argparse
import difflib
import importlib.metadata as md
import json
import platform
import re
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pdftoall.convert import parse  # noqa: E402
from pdftoall.engines import EngineError, resolve_engine  # noqa: E402

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.casefold())


def norm_cell(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def text_metrics(expected: str, actual: str) -> dict[str, float]:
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


def table_metrics(expected_tables: list[list[list[str]]], predicted_tables) -> dict[str, float]:
    if not expected_tables:
        return {"table_recall": 1.0, "table_cell_accuracy": 1.0, "tables_expected": 0, "tables_predicted": 0}
    preds = [[[norm_cell(cell) for cell in row] for row in table.rows] for table in predicted_tables]
    used: set[int] = set()
    cell_scores: list[float] = []
    detected = 0
    for expected in expected_tables:
        exp_joined = " ".join(" ".join(row) for row in expected)
        exp_tokens = Counter(tokens(exp_joined))
        best_index, best_score = -1, -1.0
        for index, pred in enumerate(preds):
            if index in used:
                continue
            pred_tokens = Counter(tokens(" ".join(" ".join(row) for row in pred)))
            overlap = sum((exp_tokens & pred_tokens).values())
            score = overlap / max(1, sum(exp_tokens.values()) + sum(pred_tokens.values()) - overlap)
            if score > best_score:
                best_index, best_score = index, score
        if best_index < 0 or best_score <= 0:
            cell_scores.append(0.0)
            continue
        used.add(best_index)
        detected += 1
        pred = preds[best_index]
        exact = 0
        total = sum(len(row) for row in expected)
        for r, row in enumerate(expected):
            for c, cell in enumerate(row):
                if r < len(pred) and c < len(pred[r]) and norm_cell(cell) == pred[r][c]:
                    exact += 1
        cell_scores.append(exact / total if total else 0.0)
    return {
        "table_recall": round(detected / len(expected_tables), 4),
        "table_cell_accuracy": round(sum(cell_scores) / len(cell_scores), 4),
        "tables_expected": len(expected_tables),
        "tables_predicted": len(preds),
    }


def _version(distribution: str) -> str | None:
    if distribution == "pdftoall":
        from pdftoall import __version__

        return __version__
    try:
        return md.version(distribution)
    except md.PackageNotFoundError:
        return None


def run(corpus_dir: Path, engines: list[str], warmup: bool = True) -> dict:
    ground = json.loads((corpus_dir / "ground_truth.json").read_text(encoding="utf-8"))
    documents = ground["documents"]
    results: dict[str, dict] = {}
    warmup_seconds: dict[str, float] = {}
    if warmup and documents:
        warmup_doc = corpus_dir / documents[0]["file"]
        for engine in engines:
            t0 = time.perf_counter()
            try:
                parse(str(warmup_doc), engine=engine)
                warmup_seconds[engine] = round(time.perf_counter() - t0, 3)
            except Exception as exc:
                warmup_seconds[engine] = round(time.perf_counter() - t0, 3)
                print(f"warmup failed for {engine}: {type(exc).__name__}: {exc}", file=sys.stderr)

    for engine in engines:
        engine_results: dict[str, dict] = {}
        for doc in documents:
            path = corpus_dir / doc["file"]
            entry: dict = {}
            try:
                t0 = time.perf_counter()
                parsed = parse(str(path), engine=engine)
                elapsed = time.perf_counter() - t0
                actual_text = "\n".join(page.text for page in parsed.pages)
                entry = {
                    "seconds": round(elapsed, 3),
                    "chars": parsed.char_count,
                    "scanned": parsed.scanned,
                    "tables": len(parsed.tables),
                    **text_metrics(doc["text"], actual_text),
                    **table_metrics(doc.get("tables", []), parsed.tables),
                }
            except Exception as exc:
                entry = {
                    "seconds": None,
                    "error": f"{type(exc).__name__}: {exc}",
                    "text_f1": 0.0,
                    "order": 0.0,
                    "table_recall": 0.0,
                    "table_cell_accuracy": 0.0,
                }
            try:
                entry["auto_choice"] = resolve_engine("auto", str(path))
            except EngineError as exc:
                entry["auto_choice"] = f"error: {exc}"
            engine_results[doc["id"]] = entry
        results[engine] = engine_results

    summary: dict[str, dict] = {}
    for engine, per_doc in results.items():
        ok = [item for item in per_doc.values() if "error" not in item]
        times = [item["seconds"] for item in ok if item.get("seconds") is not None]
        table_docs = [item for item in ok if item.get("tables_expected", 0) > 0]
        summary[engine] = {
            "documents_ok": len(ok),
            "documents_total": len(per_doc),
            "avg_text_f1": round(sum(item["text_f1"] for item in ok) / len(ok), 4) if ok else 0.0,
            "avg_order": round(sum(item["order"] for item in ok) / len(ok), 4) if ok else 0.0,
            "avg_table_recall": round(sum(item["table_recall"] for item in table_docs) / len(table_docs), 4) if table_docs else 0.0,
            "avg_table_cell_accuracy": round(
                sum(item["table_cell_accuracy"] for item in table_docs) / len(table_docs), 4
            ) if table_docs else 0.0,
            "total_seconds": round(sum(times), 3),
            "avg_seconds": round(sum(times) / len(times), 3) if times else None,
        }

    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor(),
            "versions": {name: _version(name) for name in ("pdftoall", "docling", "marker-pdf", "easyocr")},
        },
        "warmup_seconds": warmup_seconds,
        "documents": [
            {"id": doc["id"], "file": doc["file"], "kind": doc["kind"]} for doc in documents
        ],
        "summary": summary,
        "results": results,
    }


def to_markdown(data: dict) -> str:
    lines = [
        "# Бенчмарк движков PdfToAll",
        "",
        f"Сгенерировано: {data['generated_at']} на `{data['machine']['platform']}`, "
        f"Python {data['machine']['python']}. Версии: "
        + ", ".join(f"{k} {v}" for k, v in data["machine"]["versions"].items() if v),
        "",
        "Корпус: `benchmarks/corpus/` (7 документов: цифровой отчёт, две колонки, три колонки, таблицы, кириллица, "
        "два image-only скана). Метрики: **text F1** — совпадение слов без учёта порядка; **order** — "
        "SequenceMatcher по последовательности слов (ловит перемешивание колонок); **table recall / cell acc** — "
        "доля найденных таблиц и точных ячеек по координатам. Время — `parse()`, после прогрева движка.",
        "",
        "## Сводка",
        "",
        "| Движок | Документов | Avg text F1 | Avg order | Table recall | Cell accuracy | Всего, с | Среднее, с |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for engine, row in data["summary"].items():
        avg_seconds = f"{row['avg_seconds']:.2f}" if row["avg_seconds"] is not None else "—"
        lines.append(
            f"| {engine} | {row['documents_ok']}/{row['documents_total']} | {row['avg_text_f1']:.3f} | "
            f"{row['avg_order']:.3f} | {row['avg_table_recall']:.3f} | {row['avg_table_cell_accuracy']:.3f} | "
            f"{row['total_seconds']:.2f} | {avg_seconds} |"
        )
    if data.get("warmup_seconds"):
        lines += ["", "Прогрев (первый вызов, не входит в итоги): " + ", ".join(
            f"{engine} — {seconds:.1f} с" for engine, seconds in data["warmup_seconds"].items()
        ) + "."]
    lines += [
        "",
        "## Вывод для `--engine auto`",
        "",
        "- **Цифровой PDF без колонок → `native`**: простой отчёт, таблицы и кириллица извлекаются за десятки "
        "миллисекунд; таблицы и текст совпадают с эталоном (на отчёте text F1 0.975 из-за переноса слов).",
        "- **Цифровой PDF с колонками (`columns=2` или `columns>=3`) → `docling`**: native смешивает колонки "
        "(на two_column order 0.544, на three_column 0.468); docling держит порядок 1.000; marker на two_column "
        "теряет мелкие заголовки (text F1 0.964), на three_column order 0.660. Если docling не установлен — "
        "fallback marker, затем native.",
        "- **Скан (`scanned=true`) → `marker`**: оба скана прочитаны за ~3.2 с с text F1 1.000 и таблицами 1.000; "
        "docling медленнее (~20–24 с) и даёт 0.979–1.000; fallback docling, если marker недоступен; если нет "
        "ни одного OCR-движка — `EngineError` (не пустой файл).",
        "",
        "Именно эта логика реализована в `detect()` + `resolve_engine(\"auto\", src)`.",
        "",
        "## По документам",
        "",
        "| Документ | Движок | Время, с | Text F1 | Order | Table recall | Cell acc | Символов | Auto |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    doc_ids = [doc["id"] for doc in data["documents"]]
    for doc_id in doc_ids:
        for engine in data["results"]:
            item = data["results"][engine].get(doc_id)
            if not item:
                continue
            if "error" in item:
                lines.append(f"| {doc_id} | {engine} | — | 0 | 0 | 0 | 0 | — | {item.get('auto_choice', '')} |")
                lines.append(f"| | | error: `{item['error']}` | | | | | | |")
                continue
            lines.append(
                f"| {doc_id} | {engine} | {item['seconds']:.2f} | {item['text_f1']:.3f} | {item['order']:.3f} | "
                f"{item['table_recall']:.3f} | {item['table_cell_accuracy']:.3f} | {item['chars']} | "
                f"{item.get('auto_choice', '')} |"
            )
    lines += [
        "",
        "## Как воспроизвести",
        "",
        "```bash",
        "python benchmarks/build_corpus.py   # пересобрать корпус (нужен Edge для кириллического PDF)",
        "python benchmarks/run_benchmark.py --markdown docs/benchmark.md --json benchmarks/results.json",
        "```",
        "",
        "LibreOffice-мост в этом прогоне не участвует: на машине без `unoconvert`/LibreOffice он недоступен.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default=str(ROOT / "benchmarks" / "corpus"))
    parser.add_argument("--engines", default="native,docling,marker")
    parser.add_argument("--no-warmup", action="store_true")
    parser.add_argument("--markdown", default=str(ROOT / "docs" / "benchmark.md"))
    parser.add_argument("--json", default=str(ROOT / "benchmarks" / "results.json"))
    args = parser.parse_args(argv)
    engines = [item.strip() for item in args.engines.split(",") if item.strip()]
    data = run(Path(args.corpus), engines, warmup=not args.no_warmup)
    markdown = to_markdown(data)
    Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
    Path(args.markdown).write_text(markdown, encoding="utf-8")
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
