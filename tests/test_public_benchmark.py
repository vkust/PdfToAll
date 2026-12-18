from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "benchmarks"


def _load_benchmark_module(name: str):
    path = BENCHMARKS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"benchmarks_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_corpus_manifest_is_pinned_and_diverse():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "public_corpus.json")
    assert len(documents) >= 6
    ids = [doc["id"] for doc in documents]
    files = [doc["file"] for doc in documents]
    assert len(set(ids)) == len(ids)
    assert len(set(files)) == len(files)
    kinds: set[str] = set()
    engines: set[str] = set()
    for doc in documents:
        assert doc["expected_engine"] in {"native", "docling", "marker"}
        assert doc["kind"]
        assert doc["source"] and doc["license"]
        kinds.update(doc["kind"])
        engines.add(doc["expected_engine"])
        if "url" in doc:
            assert doc["url"].startswith("https://")
            assert len(doc["sha256"]) == 64
            assert int(doc["bytes"]) > 0
        else:
            assert doc["derived_from"] in ids
            assert int(doc.get("rasterize_pages", 0)) >= 1
    assert engines == {"native", "docling", "marker"}
    assert {"digital", "scan", "russian", "two_column"} <= kinds


def test_public_benchmark_runner_reports_engine_and_auto(sample_pdf, tmp_path):
    runner = _load_benchmark_module("run_public_benchmark")
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    shutil.copy(sample_pdf, corpus / "sample.pdf")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "documents": [
                    {
                        "id": "sample",
                        "file": "sample.pdf",
                        "url": "https://example.invalid/sample.pdf",
                        "bytes": 1,
                        "kind": ["digital"],
                        "expected_engine": "native",
                        "source": "test fixture",
                        "license": "test",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    data = runner.run(manifest, corpus, ["native"], warmup=False)
    row = data["results"]["native"]["sample"]
    assert row["pages"] == 3
    assert row["chars"] > 0
    assert row["tables"] == 2
    assert data["auto_routing"]["matched"] == 1
    markdown = runner.to_markdown(data)
    assert "`sample`" in markdown
    assert "native" in markdown

    clipped = runner.run(manifest, corpus, ["native"], warmup=False, max_pages=1)
    assert clipped["truncated"]["sample"] is True
    assert clipped["results"]["native"]["sample"]["pages"] == 1
    assert clipped["auto_routing"]["matched"] == 1
