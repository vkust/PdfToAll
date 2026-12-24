from __future__ import annotations

import importlib.util
import json
import os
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


def test_ocr_corpus_manifest_covers_multiple_languages():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "ocr_corpus.json")
    ids = {doc["id"] for doc in documents}
    scans = [doc for doc in documents if "derived_from" in doc]
    assert len(scans) == 4
    languages = {kind for scan in scans for kind in scan["kind"] if kind in {"english", "russian", "french", "spanish"}}
    assert languages == {"english", "russian", "french", "spanish"}
    for scan in scans:
        assert scan["expected_engine"] == "marker"
        assert scan["derived_from"] in ids
        assert scan.get("ocr_lang")
        assert int(scan["rasterize_pages"]) == 2


def test_dirty_corpus_manifest_has_degraded_scans():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "dirty_corpus.json")
    ids = {doc["id"] for doc in documents}
    dirty = [doc for doc in documents if "degrade" in doc]
    assert len(dirty) == 4
    languages = {
        kind for doc in dirty for kind in doc["kind"] if kind in {"english", "russian", "french", "spanish"}
    }
    assert languages == {"english", "russian", "french", "spanish"}
    for doc in dirty:
        assert doc["expected_engine"] == "marker"
        assert doc["derived_from"] in ids
        assert doc.get("ocr_lang")
        assert int(doc["rasterize_pages"]) == 1
        assert {"dpi", "skew", "noise", "blur", "jpeg_quality"} <= set(doc["degrade"])


def test_fetch_public_corpus_degrade_generates_scanned_pdf(sample_pdf, tmp_path):
    from pdftoall.convert import parse

    fetch = _load_benchmark_module("fetch_public_corpus")
    target = tmp_path / "dirty.pdf"
    fetch._rasterize_pages(
        Path(sample_pdf),
        target,
        1,
        degrade={
            "dpi": 96,
            "skew": 1.5,
            "perspective": 0.05,
            "shadow": 0.35,
            "noise": 10,
            "blur": 0.8,
            "jpeg_quality": 50,
        },
    )
    assert target.stat().st_size > 1000
    doc = parse(str(target), engine="native")
    assert doc.scanned is True
    assert doc.char_count == 0
    images = [block for page in doc.pages for block in page.blocks if block.kind == "image"]
    assert len(images) == 1
    assert images[0].image is not None and images[0].image.width > 300


def test_public_benchmark_stirling_engine(monkeypatch, sample_pdf, tmp_path):
    from io import BytesIO

    from docx import Document as DocxDocument

    runner = _load_benchmark_module("run_public_benchmark")
    doc = DocxDocument()
    doc.add_paragraph("Stirling output text")
    buffer = BytesIO()
    doc.save(buffer)
    docx_bytes = buffer.getvalue()
    seen: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return docx_bytes

    def fake_urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["headers"] = request.headers
        seen["body"] = request.data
        return FakeResponse()

    monkeypatch.setattr(runner.urllib.request, "urlopen", fake_urlopen)
    result = runner._run_engine(Path(sample_pdf), "stirling", tmp_path)
    assert seen["url"].endswith("/api/v1/convert/pdf/word")
    assert "multipart/form-data" in str(seen["headers"])
    assert b"sample.pdf" in seen["body"]
    assert b'name="outputFormat"' in seen["body"] and b"docx" in seen["body"]
    assert result["chars"] >= len("Stirling output text")
    assert result["tables"] == 0


def test_real_scan_corpus_manifest_is_pinned():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "real_scan_corpus.json")
    assert len(documents) == 2
    ids = [doc["id"] for doc in documents]
    assert len(set(ids)) == len(ids)
    for doc in documents:
        assert doc["expected_engine"] == "marker"
        assert "real_scan" in doc["kind"] and "scan" in doc["kind"]
        assert doc["ocr_lang"] == "en"
        assert doc["url"].startswith("https://")
        assert len(doc["sha256"]) == 64
        assert int(doc["bytes"]) > 0


def test_camera_corpus_manifest_has_perspective_and_shadow():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "camera_corpus.json")
    ids = {doc["id"] for doc in documents}
    cameras = [doc for doc in documents if "camera_scan" in doc.get("kind", [])]
    assert len(cameras) == 4
    languages = {
        kind for doc in cameras for kind in doc["kind"] if kind in {"english", "russian", "french", "spanish"}
    }
    assert languages == {"english", "russian", "french", "spanish"}
    for doc in cameras:
        assert doc["expected_engine"] == "marker"
        assert doc["derived_from"] in ids
        assert doc.get("ocr_lang")
        assert int(doc["rasterize_pages"]) == 1
        assert float(doc["degrade"]["perspective"]) > 0
        assert float(doc["degrade"]["shadow"]) > 0


def test_handwriting_corpus_manifest_and_reference():
    fetch = _load_benchmark_module("fetch_public_corpus")
    documents = fetch.load_manifest(BENCHMARKS / "handwriting_corpus.json")
    assert len(documents) == 1
    doc = documents[0]
    assert doc["expected_engine"] == "marker"
    assert doc["ocr_lang"] == "en"
    assert "handwriting" in doc["kind"] and "scan" in doc["kind"]
    assert int(doc["image_parts"]) == 3
    assert doc["image_url"].startswith("https://")
    assert len(doc["image_sha256"]) == 64
    reference = (BENCHMARKS / doc["reference_text_file"]).read_text(encoding="utf-8")
    assert "Four score and seven years ago" in reference
    assert "November 19, 1863" in reference


def test_build_image_pdf_splits_wide_image(tmp_path):
    from PIL import Image

    from pdftoall.convert import parse

    fetch = _load_benchmark_module("fetch_public_corpus")
    image_path = tmp_path / "wide.jpg"
    Image.new("RGB", (600, 300), "white").save(image_path, format="JPEG")
    target = tmp_path / "wide.pdf"
    fetch._build_image_pdf(image_path, target, 2)
    assert target.stat().st_size > 500
    doc = parse(str(target), engine="native")
    assert doc.page_count == 2
    assert doc.scanned is True
    assert doc.char_count == 0
    images = [block for page in doc.pages for block in page.blocks if block.kind == "image"]
    assert len(images) == 2


def test_public_benchmark_applies_per_document_ocr_lang(sample_pdf, tmp_path, monkeypatch):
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
                        "ocr_lang": "fr,en",
                        "kind": ["scan"],
                        "expected_engine": "native",
                        "source": "test",
                        "license": "test",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    seen: list[str | None] = []

    def fake_run(src, engine, temp_dir=None):
        seen.append(os.environ.get("PDFTOALL_OCR_LANG"))
        return {
            "seconds": 0.01,
            "chars": 10,
            "tables": 0,
            "pages": 1,
            "images": 0,
            "scanned": False,
            "text": "hello",
        }

    monkeypatch.setattr(runner, "_run_engine", fake_run)
    monkeypatch.delenv("PDFTOALL_OCR_LANG", raising=False)
    data = runner.run(manifest, corpus, ["native"], warmup=False, max_pages=0)
    assert seen == ["fr,en"]
    assert "PDFTOALL_OCR_LANG" not in os.environ
    assert data["manifest"] == "manifest.json"


def test_public_benchmark_runner_reports_engine_and_auto(sample_pdf, tmp_path, monkeypatch):
    from pdftoall import engines

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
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
