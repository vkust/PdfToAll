"""Unit tests for the DOCX audit tool's matching/report helpers."""

# ruff: noqa: RUF001

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _audit_module():
    path = ROOT / "benchmarks" / "docx_audit.py"
    spec = importlib.util.spec_from_file_location("docx_audit", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _word(text: str, x0: float, top: float, x1: float | None = None) -> dict:
    return {"text": text, "x0": x0, "top": top, "x1": x1 if x1 is not None else x0 + 10}


def test_match_words_reports_geometry_and_missing_extra():
    audit = _audit_module()
    orig = [
        _word("Alpha", 10, 20),
        _word("Beta", 50, 20),
        _word("Gamma", 90, 20),
    ]
    out = [
        _word("Alpha", 11, 20.5),
        _word("Beta", 51, 21),
        _word("Delta", 95, 30),
    ]
    result = audit.match_words(orig, out)
    assert result["matched"] == 2
    assert result["missing"] == 1
    assert result["extra"] == 1
    assert result["dx_mean"] == 1.0
    assert result["dy_mean"] == 0.75
    assert result["dx_max"] == 1.0
    assert result["dy_max"] == 1.0
    assert "Beta" in {item["text"] for item in result["outliers"]}


def test_match_words_handles_tiny_fonts_and_spacing():
    audit = _audit_module()
    orig = [_word("Об-", 10, 100), _word("разец", 35, 100)]
    out = [_word("Об-", 10, 100), _word("разец", 36, 100)]
    result = audit.match_words(orig, out)
    assert result["missing"] == 0 and result["extra"] == 0
    assert result["matched"] == 2


def test_write_report_creates_html_and_json(tmp_path):
    audit = _audit_module()
    run = {
        "id": "sample_flow",
        "pdf": "sample.pdf",
        "docx": "sample_flow.docx",
        "word_pdf": "sample_flow-word.pdf",
        "engine": "native",
        "mode": "flow",
        "elapsed": 1.25,
        "error": "",
        "pages_orig": 1,
        "pages_out": 1,
        "pages": [
            {
                "page": 1,
                "orig_size": [595.0, 842.0],
                "out_size": [595.0, 842.0],
                "mae": 1.5,
                "diff_frac": 0.01,
                "words_orig": 3,
                "words_out": 3,
                "matched": 3,
                "missing": 0,
                "extra": 0,
                "dx_mean": 0.1,
                "dx_p95": 0.2,
                "dx_max": 0.4,
                "dy_mean": 0.1,
                "dy_p95": 0.2,
                "dy_max": 0.4,
                "images_orig": 0,
                "images_out": 0,
                "lines_orig": 0,
                "lines_out": 0,
                "rects_orig": 0,
                "rects_out": 0,
                "tables_orig": 0,
                "tables_out": 0,
                "outliers": [],
                "image_file": "",
                "status": "ok",
            }
        ],
    }
    out = audit.write_report(tmp_path, [run])
    index = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert out == tmp_path / "index.html"
    assert "sample_flow" in index
    data = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert data["runs"][0]["id"] == "sample_flow"
    assert (tmp_path / "sample_flow" / "report.html").is_file()


def test_match_words_is_order_independent_for_toc_numbers():
    audit = _audit_module()
    orig = [
        {"text": "54", "x0": 351.6, "top": 92.5, "x1": 365.0, "bottom": 104.0},
        {"text": "Title", "x0": 61.0, "top": 92.5, "x1": 95.0, "bottom": 104.0},
    ]
    out = [
        {"text": "Title", "x0": 61.0, "top": 93.0, "x1": 95.0, "bottom": 104.5},
        {"text": "54", "x0": 351.7, "top": 93.0, "x1": 365.1, "bottom": 104.5},
    ]
    result = audit.match_words(orig, out)
    assert result["missing"] == 0 and result["extra"] == 0
    assert result["matched"] == 2


def test_match_words_ignores_rotated_header_glyph_positions():
    audit = _audit_module()
    orig = [
        {"text": "Title", "x0": 10.0, "top": 20.0, "x1": 40.0, "bottom": 32.0},
        {
            "text": "цясеМ",
            "x0": 60.0,
            "top": 120.0,
            "x1": 70.0,
            "bottom": 160.0,
            "upright": False,
        },
    ]
    out = [
        {"text": "Title", "x0": 10.0, "top": 20.0, "x1": 40.0, "bottom": 32.0},
        {"text": "М", "x0": 60.0, "top": 120.0, "x1": 66.0, "bottom": 126.0},
        {"text": "е", "x0": 60.0, "top": 127.0, "x1": 66.0, "bottom": 133.0},
    ]
    result = audit.match_words(orig, out)
    assert result["missing"] == 0 and result["extra"] == 0
    assert result["matched"] == 1
