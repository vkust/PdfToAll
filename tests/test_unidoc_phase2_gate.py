from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "benchmarks"

REFERENCE_TEXTS = {
    "un_udhr_en": "universal declaration of human rights english sample",
    "un_udhr_ru": "всеобщая декларация прав человека русский образец",
    "un_udhr_fr": "déclaration universelle des droits de l'homme français",
    "un_udhr_es": "declaración universal de derechos humanos español",
}
NATIVE_TABLES = {
    "arxiv_attention": 0,
    "arxiv_resnet": 0,
    "arxiv_bert": 5,
    "irs_w9": 5,
    "un_udhr_ru": 0,
    "un_udhr_en": 0,
    "scan_udhr_ru": 0,
}


def _load_benchmark_module(name: str):
    path = BENCHMARKS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"benchmarks_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePage:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeDocument:
    def __init__(self, texts: list[str], tables: int = 0) -> None:
        self.pages = [FakePage(text) for text in texts]
        self.tables = [object() for _ in range(tables)]

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def char_count(self) -> int:
        return sum(len(page.text) for page in self.pages)


def _dummy_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    names = [
        *[f"un_udhr_{lang}.pdf" for lang in ("en", "ru", "fr", "es")],
        *[f"dirty_udhr_{lang}.pdf" for lang in ("en", "ru", "fr", "es")],
        *[f"camera_udhr_{lang}.pdf" for lang in ("en", "ru", "fr", "es")],
        "gettysburg_bliss.pdf",
        *[f"{doc_id}.pdf" for doc_id in NATIVE_TABLES],
    ]
    for name in sorted(set(names)):
        (corpus / name).write_bytes(b"%PDF-1.4 placeholder")
    return corpus


def _install_fake_parse(
    module,
    monkeypatch,
    *,
    texts: dict[str, str] | None = None,
    native_tables: dict[str, int] | None = None,
    unidoc_tables: dict[str, int] | None = None,
    fail_stems: set[str] = frozenset(),
) -> None:
    texts = texts or {}
    native_tables = NATIVE_TABLES if native_tables is None else native_tables
    unidoc_tables = native_tables if unidoc_tables is None else unidoc_tables
    fail_stems = set(fail_stems)
    handwriting_reference = (BENCHMARKS / "gettysburg_address.txt").read_text(encoding="utf-8")

    def fake_parse(path, engine="native"):
        stem = Path(path).stem
        if stem in fail_stems:
            raise RuntimeError(f"boom {stem}")
        if stem.startswith("un_udhr_"):
            tables = native_tables.get(stem, 0) if engine == "native" else unidoc_tables.get(stem, 0)
            return FakeDocument([REFERENCE_TEXTS[stem]], tables=tables)
        if stem.startswith(("dirty_udhr_", "camera_udhr_")):
            lang = stem.rsplit("_", 1)[1]
            return FakeDocument([texts.get(stem, REFERENCE_TEXTS[f"un_udhr_{lang}"])])
        if stem == "gettysburg_bliss":
            return FakeDocument([texts.get(stem, handwriting_reference), "", ""])
        if stem in NATIVE_TABLES:
            tables = native_tables.get(stem, 0) if engine == "native" else unidoc_tables.get(stem, 0)
            return FakeDocument(["table document text"], tables=tables)
        raise AssertionError(f"unexpected parse call: {path} engine={engine}")

    monkeypatch.setattr(module, "parse", fake_parse)


def _fake_slice(source, pages, target):
    return Path(source)


def test_tokens_and_text_metrics_match_run_benchmark():
    gate = _load_benchmark_module("unidoc_phase2_gate")
    runner = _load_benchmark_module("run_benchmark")
    samples = [
        ("Hello, world! hello_world", "hello world HELLO"),
        ("one two three four", "three four one two"),
        ("", "unexpected words"),
        ("only expected", ""),
    ]
    for expected, actual in samples:
        assert gate.tokens(expected) == runner.tokens(expected)
        assert gate.text_metrics(expected, actual) == runner.text_metrics(expected, actual)
    assert gate.text_metrics("same text", "same text")["text_f1"] == 1.0
    reordered = gate.text_metrics("one two three four", "three four one two")
    assert reordered["text_f1"] == 1.0
    assert reordered["order"] < 0.7


def test_ocr_metrics_for_doc_uses_unidoc_and_restores_env(tmp_path, monkeypatch):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    seen: dict[str, str | None] = {}

    def fake_parse(path, engine="native"):
        seen["path"] = str(path)
        seen["engine"] = engine
        seen["bin"] = os.environ.get("UNIDOC_ENGINE_BIN")
        return FakeDocument(["alpha beta gamma"], tables=1)

    monkeypatch.setattr(gate, "parse", fake_parse)
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    src = tmp_path / "scan.pdf"
    src.write_bytes(b"%PDF-1.4")
    bin_path = tmp_path / "unidoc-engine.exe"

    metrics = gate.ocr_metrics_for_doc(str(bin_path), src, "alpha beta gamma")

    assert seen == {
        "path": str(src),
        "engine": "unidoc",
        "bin": str(bin_path.resolve()),
    }
    assert metrics["text_f1"] == 1.0
    assert metrics["order"] == 1.0
    assert metrics["pages"] == 1
    assert metrics["chars"] == len("alpha beta gamma")
    assert metrics["tables"] == 1
    assert "UNIDOC_ENGINE_BIN" not in os.environ

    monkeypatch.setenv("UNIDOC_ENGINE_BIN", "original-value")
    gate.ocr_metrics_for_doc(str(bin_path), src, "alpha beta gamma")
    assert os.environ["UNIDOC_ENGINE_BIN"] == "original-value"


def test_ocr_gate_averages_and_threshold_checks():
    gate = _load_benchmark_module("unidoc_phase2_gate")
    documents = {
        "a": {"text_f1": 0.9, "order": 0.9},
        "b": {"text_f1": 0.8, "order": 0.8},
        "c": {"text_f1": 0.9, "order": 0.86},
        "d": {"text_f1": 0.8, "order": 0.84},
    }

    passed = gate.ocr_gate(documents, min_f1=0.85, min_order=0.85)
    assert passed["ok"] is True
    assert passed["avg_f1"] == 0.85
    assert passed["avg_order"] == 0.85
    assert passed["documents_ok"] == 4 and passed["documents_total"] == 4
    assert passed["failures"] == []
    assert all(passed["checks"].values())

    low_f1 = gate.ocr_gate(documents, min_f1=0.86, min_order=0.85)
    assert low_f1["ok"] is False
    assert low_f1["checks"]["avg_f1"] is False
    assert low_f1["checks"]["avg_order"] is True
    assert any("avg OCR text F1" in failure for failure in low_f1["failures"])

    low_order = gate.ocr_gate(documents, min_f1=0.85, min_order=0.86)
    assert low_order["ok"] is False
    assert low_order["checks"]["avg_f1"] is True
    assert low_order["checks"]["avg_order"] is False
    assert any("avg OCR order" in failure for failure in low_order["failures"])

    with_error = documents | {"bad": {"error": "EngineError: boom"}}
    errored = gate.ocr_gate(with_error, min_f1=0.85, min_order=0.85)
    assert errored["ok"] is False
    assert errored["documents_ok"] == 4 and errored["documents_total"] == 5
    assert errored["checks"]["no_errors"] is False
    assert any("bad" in failure and "boom" in failure for failure in errored["failures"])

    empty = gate.ocr_gate({}, min_f1=0.5, min_order=0.5)
    assert empty["ok"] is False
    assert empty["avg_f1"] == 0.0 and empty["avg_order"] == 0.0
    assert empty["documents_ok"] == 0


def test_table_gate_recall_and_false_positive_logic():
    gate = _load_benchmark_module("unidoc_phase2_gate")
    documents = {
        "arxiv_attention": {"native_tables": 0, "unidoc_tables": 0},
        "arxiv_resnet": {"native_tables": 0, "unidoc_tables": 0},
        "arxiv_bert": {"native_tables": 5, "unidoc_tables": 4},
        "irs_w9": {"native_tables": 5, "unidoc_tables": 4},
        "un_udhr_en": {"native_tables": 0, "unidoc_tables": 0},
    }

    passed = gate.table_gate(documents, min_recall=0.80)
    assert passed["ok"] is True
    assert passed["native_total"] == 10 and passed["unidoc_total"] == 8
    assert passed["recall"] == 0.8
    assert passed["recall_ok"] is True
    assert passed["false_positives"] == []
    assert passed["zero_native_documents"] == ["arxiv_attention", "arxiv_resnet", "un_udhr_en"]

    too_low = gate.table_gate(documents, min_recall=0.81)
    assert too_low["ok"] is False
    assert too_low["recall_ok"] is False
    assert any("recall" in failure for failure in too_low["failures"])

    false_positive = {key: dict(value) for key, value in documents.items()}
    false_positive["un_udhr_en"]["unidoc_tables"] = 1
    flagged = gate.table_gate(false_positive, min_recall=0.80)
    assert flagged["recall"] == 0.9
    assert flagged["ok"] is False
    assert flagged["recall_ok"] is True
    assert flagged["false_positive_ok"] is False
    assert flagged["false_positives"] == ["un_udhr_en"]
    assert any("false positive" in failure for failure in flagged["failures"])

    errored = documents | {"scan_udhr_ru": {"error": "EngineError: boom"}}
    error_result = gate.table_gate(errored, min_recall=0.80)
    assert error_result["ok"] is False
    assert any("scan_udhr_ru" in failure and "boom" in failure for failure in error_result["failures"])

    no_native = {
        "arxiv_attention": {"native_tables": 0, "unidoc_tables": 0},
        "un_udhr_en": {"native_tables": 0, "unidoc_tables": 0},
    }
    assert gate.table_gate(no_native, min_recall=0.80)["ok"] is True
    unexpected = {"un_udhr_en": {"native_tables": 0, "unidoc_tables": 1}}
    failed = gate.table_gate(unexpected, min_recall=0.80)
    assert failed["ok"] is False
    assert failed["recall"] == 0.0
    assert failed["false_positives"] == ["un_udhr_en"]


def test_handwriting_reference_reads_manifest_file(tmp_path):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    (tmp_path / "ref.txt").write_text("Four score and seven years ago", encoding="utf-8")
    manifest = tmp_path / "hw.json"
    manifest.write_text(
        json.dumps({"documents": [{"id": "hw", "reference_text_file": "ref.txt"}]}),
        encoding="utf-8",
    )
    assert gate.handwriting_reference(manifest) == "Four score and seven years ago"
    assert "Four score and seven years ago" in gate.handwriting_reference()


def test_main_runs_all_gates_and_writes_reports(tmp_path, monkeypatch, capsys):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    corpus = _dummy_corpus(tmp_path)
    _install_fake_parse(gate, monkeypatch)
    slice_calls: list[tuple[str, int]] = []

    def fake_slice(source, pages, target):
        slice_calls.append((Path(source).name, pages))
        return Path(source)

    monkeypatch.setattr(gate, "slice_pdf", fake_slice)
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    monkeypatch.delenv("UNIDOC_MODELS_DIR", raising=False)
    bin_path = tmp_path / "unidoc-engine.exe"
    bin_path.write_bytes(b"MZ")
    out_dir = tmp_path / "out"
    json_path = out_dir / "summary.json"
    markdown_path = out_dir / "summary.md"
    ocr_json_path = out_dir / "ocr.json"
    tables_json_path = out_dir / "tables.json"

    code = gate.main(
        [
            "--bin",
            str(bin_path),
            "--corpus",
            str(corpus),
            "--json",
            str(json_path),
            "--markdown",
            str(markdown_path),
            "--ocr-json",
            str(ocr_json_path),
            "--tables-json",
            str(tables_json_path),
            "--min-dirty-f1",
            "0.81",
            "--min-dirty-order",
            "0.82",
            "--min-camera-f1",
            "0.83",
            "--min-camera-order",
            "0.84",
            "--min-handwriting-f1",
            "0.56",
            "--min-handwriting-order",
            "0.51",
            "--min-table-recall",
            "0.80",
            "--arxiv-pages",
            "2",
        ]
    )

    assert code == 0
    assert "UNIDOC_ENGINE_BIN" not in os.environ
    assert slice_calls == [(f"{doc_id}.pdf", 2) for doc_id in NATIVE_TABLES]

    summary = json.loads(json_path.read_text(encoding="utf-8"))
    assert summary["ok"] is True
    assert summary["failed"] == []
    assert summary["failures"] == []
    assert summary["binary"] == bin_path.name
    assert summary["models_dir"] is None
    assert summary["thresholds"] == {
        "min_dirty_f1": 0.81,
        "min_dirty_order": 0.82,
        "min_camera_f1": 0.83,
        "min_camera_order": 0.84,
        "min_handwriting_f1": 0.56,
        "min_handwriting_order": 0.51,
        "min_table_recall": 0.8,
        "arxiv_pages": 2,
    }
    assert set(summary["gates"]) == {"dirty", "camera", "handwriting", "tables"}
    for name, item in summary["gates"].items():
        assert item["ok"] is True, name
    assert summary["gates"]["dirty"]["avg_f1"] == 1.0
    assert summary["gates"]["dirty"]["avg_order"] == 1.0
    assert summary["gates"]["camera"]["documents_ok"] == 4
    assert summary["gates"]["handwriting"]["documents"]["gettysburg_bliss"]["pages"] == 3
    tables = summary["gates"]["tables"]
    assert tables["native_total"] == 10
    assert tables["unidoc_total"] == 10
    assert tables["recall"] == 1.0
    assert tables["false_positives"] == []
    assert tables["documents"]["irs_w9"]["native_tables"] == 5
    assert tables["documents"]["irs_w9"]["unidoc_tables"] == 5

    stdout_summary = json.loads(capsys.readouterr().out)
    assert stdout_summary["ok"] is True

    ocr_payload = json.loads(ocr_json_path.read_text(encoding="utf-8"))
    assert ocr_payload["ok"] is True
    assert set(ocr_payload["gates"]) == {"dirty", "camera", "handwriting"}
    tables_payload = json.loads(tables_json_path.read_text(encoding="utf-8"))
    assert tables_payload["ok"] is True
    assert tables_payload["gates"]["tables"]["recall"] == 1.0

    markdown = markdown_path.read_text(encoding="utf-8")
    assert "PASS" in markdown
    assert "`dirty`" in markdown
    assert "`gettysburg_bliss`" in markdown
    assert "`irs_w9`" in markdown
    assert f"--json {json_path.as_posix()}" in markdown
    assert f"--markdown {markdown_path.as_posix()}" in markdown
    assert "unidoc_phase2_baseline" not in markdown


def test_markdown_repro_uses_actual_args_or_placeholders_and_paths_are_sanitized(tmp_path, monkeypatch):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    monkeypatch.setenv("UNIDOC_MODELS_DIR", str(tmp_path / "models"))
    assert gate._display_binary(str(tmp_path / "unidoc-engine.exe")) == "unidoc-engine.exe"
    assert gate._display_models_dir() == "models"
    assert gate._display_binary(str(ROOT / "samples" / "quarterly-review.pdf")) == "samples/quarterly-review.pdf"
    monkeypatch.setenv("UNIDOC_MODELS_DIR", str(ROOT / "benchmarks"))
    assert gate._display_models_dir() == "benchmarks"

    summary = {
        "generated_at": "2026-12-24T00:00:00+00:00",
        "platform": "test",
        "python": "3.12",
        "pdftoall_version": "0.1.31",
        "binary": "unidoc-engine.exe",
        "models_dir": "models",
        "corpus": "benchmarks/public_corpus",
        "thresholds": {
            "min_dirty_f1": 0.85,
            "min_dirty_order": 0.85,
            "min_camera_f1": 0.85,
            "min_camera_order": 0.85,
            "min_handwriting_f1": 0.55,
            "min_handwriting_order": 0.5,
            "min_table_recall": 0.8,
            "arxiv_pages": 4,
        },
        "ok": True,
        "failed": [],
        "failures": [],
        "gates": {
            "dirty": {"ok": True, "avg_f1": 1.0, "avg_order": 1.0, "documents_ok": 4, "documents_total": 4, "documents": {}},
            "camera": {"ok": True, "avg_f1": 1.0, "avg_order": 1.0, "documents_ok": 4, "documents_total": 4, "documents": {}},
            "handwriting": {"ok": True, "avg_f1": 1.0, "avg_order": 1.0, "documents_ok": 1, "documents_total": 1, "documents": {}},
            "tables": {"ok": True, "native_total": 0, "unidoc_total": 0, "recall": 0.0, "false_positives": [], "documents": {}},
        },
    }
    default_md = gate.to_markdown(summary)
    assert "--json <summary.json>" in default_md
    assert "--markdown <report.md>" in default_md
    assert "unidoc_phase2_baseline" not in default_md

    json_arg = os.path.join("benchmarks", "unidoc_phase2_results.json")
    markdown_arg = os.path.join("docs", "unidoc_phase2_gate.md")
    custom_md = gate.to_markdown(
        summary,
        json_path=json_arg,
        markdown_path=markdown_arg,
    )
    assert "--json benchmarks/unidoc_phase2_results.json" in custom_md
    assert "--markdown docs/unidoc_phase2_gate.md" in custom_md


def test_main_exits_one_and_reports_gate_failures(tmp_path, monkeypatch, capsys):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    corpus = _dummy_corpus(tmp_path)
    unidoc_tables = NATIVE_TABLES | {"un_udhr_en": 1, "irs_w9": 0}
    _install_fake_parse(
        gate,
        monkeypatch,
        texts={"dirty_udhr_fr": "completely wrong words"},
        unidoc_tables=unidoc_tables,
        fail_stems={"gettysburg_bliss"},
    )
    monkeypatch.setattr(gate, "slice_pdf", _fake_slice)
    json_path = tmp_path / "failure.json"
    markdown_path = tmp_path / "failure.md"

    code = gate.main(
        [
            "--corpus",
            str(corpus),
            "--json",
            str(json_path),
            "--markdown",
            str(markdown_path),
        ]
    )

    assert code == 1
    summary = json.loads(json_path.read_text(encoding="utf-8"))
    assert summary["ok"] is False
    assert summary["failed"] == ["dirty", "handwriting", "tables"]
    assert summary["failures"]

    dirty = summary["gates"]["dirty"]
    assert dirty["ok"] is False
    assert dirty["documents_ok"] == 4 and dirty["documents_total"] == 4
    assert dirty["avg_f1"] < 0.85
    assert any("avg OCR text F1" in failure for failure in dirty["failures"])

    camera = summary["gates"]["camera"]
    assert camera["ok"] is True

    handwriting = summary["gates"]["handwriting"]
    assert handwriting["ok"] is False
    assert "boom gettysburg_bliss" in handwriting["documents"]["gettysburg_bliss"]["error"]

    tables = summary["gates"]["tables"]
    assert tables["ok"] is False
    assert tables["native_total"] == 10
    assert tables["unidoc_total"] == 6
    assert tables["recall"] == pytest.approx(0.6)
    assert tables["false_positives"] == ["un_udhr_en"]
    assert any("recall" in failure for failure in tables["failures"])
    assert any("false positive" in failure for failure in tables["failures"])

    stdout_summary = json.loads(capsys.readouterr().out)
    assert stdout_summary["failed"] == ["dirty", "handwriting", "tables"]
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "FAIL" in markdown
    assert "boom gettysburg_bliss" in markdown


def test_write_text_reports_unwritable_path_cleanly(tmp_path):
    gate = _load_benchmark_module("unidoc_phase2_gate")
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    with pytest.raises(SystemExit, match="cannot write"):
        gate._write_text(blocker / "report.md", "text")


def test_unidoc_gate_arctic_help_explains_explicit_missing_fails(capsys):
    gate = _load_benchmark_module("unidoc_gate")
    with pytest.raises(SystemExit) as exc:
        gate.main(["--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "--arctic" in help_text
    assert "explicit" in help_text and "fails the gate" in help_text
