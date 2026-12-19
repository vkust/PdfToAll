"""OCR quality guards: metric sensitivity, benchmark gates and a real marker scan check.

The pure tests run everywhere. The marker test needs the optional `marker`
package and its models (skipped in the slim CI venv); it builds a synthetic
image-only scan and verifies the OCR text actually matches the source.
"""

# ruff: noqa: RUF001  (Cyrillic/Latin confusable pairs are intentional test data)

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from pdftoall import engines

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "benchmarks"


def _load_benchmark_module(name: str):
    path = BENCHMARKS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"benchmarks_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ["ru", "en"]),
        ("", ["ru", "en"]),
        ("  fr , en ,fr,, ", ["fr", "en"]),
        ("en", ["en"]),
    ],
)
def test_ocr_languages_parsing(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("PDFTOALL_OCR_LANG", raising=False)
    else:
        monkeypatch.setenv("PDFTOALL_OCR_LANG", value)
    assert engines.ocr_languages() == expected


def test_ocr_metrics_penalize_confusable_scripts_and_drops():
    runner = _load_benchmark_module("run_benchmark")
    exact = (
        "Всеобщая декларация прав человека. Каждый человек имеет право на жизнь, "
        "свободу и личную неприкосновенность."
    )
    confusable = (
        "Всeoбщaя дeклapaция пpaв чeлoвeкa. Кaждый чeлoвeк имeeт пpaвo нa жизнь, "
        "свoбoду и личную нeпpикoснoвeннoсть."
    )
    dropped = "Всеобщая декларация прав человека."
    good = runner.text_metrics(exact, exact)
    assert good["text_f1"] == 1.0 and good["order"] == 1.0
    mixed = runner.text_metrics(exact, confusable)
    assert mixed["text_f1"] < 0.5 and mixed["order"] < 0.7
    missing = runner.text_metrics(exact, dropped)
    assert missing["recall"] < 0.6 and missing["text_f1"] < 0.75
    reordered = runner.text_metrics("one two three four", "three four one two")
    assert reordered["text_f1"] == 1.0 and reordered["order"] < 0.7


def _fake_benchmark():
    return {
        "auto_routing": {
            "matched": 1,
            "total": 1,
            "items": {
                "scan": {"expected_engine": "marker", "auto_choice": "marker"},
            },
        },
        "results": {
            "marker": {
                "scan": {"ocr_text_f1": 0.97, "ocr_order": 0.96, "chars": 100},
            },
            "docling": {
                "scan": {"ocr_text_f1": 0.50, "ocr_order": 0.40, "chars": 100},
            },
        },
    }


def test_quality_gate_checks_routing_errors_and_thresholds():
    runner = _load_benchmark_module("run_public_benchmark")
    data = _fake_benchmark()
    assert runner.quality_gate(data, min_f1=0.9, min_order=0.9, engines=["marker"]) == []

    issues = runner.quality_gate(data, min_f1=0.9, min_order=0.9, engines=["marker", "docling"])
    assert any("docling" in issue and "OCR text F1" in issue for issue in issues)
    assert any("docling" in issue and "OCR order" in issue for issue in issues)

    data["auto_routing"]["items"]["scan"]["auto_choice"] = "native"
    data["results"]["marker"]["scan"]["error"] = "EngineError: broken"
    issues = runner.quality_gate(data, engines=["marker"])
    assert any("auto routed 'scan' to native" in issue for issue in issues)
    assert any("marker failed on 'scan'" in issue for issue in issues)


@pytest.mark.parametrize(
    ("filename", "engine", "threshold"),
    [
        ("ocr_results.json", "marker", 0.98),
        ("dirty_results.json", "marker", 0.98),
        ("camera_scan_results.json", "marker", 0.96),
        ("handwriting_results.json", "marker", 0.75),
    ],
)
def test_saved_benchmark_results_pass_quality_gate(filename, engine, threshold):
    runner = _load_benchmark_module("run_public_benchmark")
    data = json.loads((BENCHMARKS / filename).read_text(encoding="utf-8"))
    issues = runner.quality_gate(
        data, min_f1=threshold, min_order=threshold, engines=[engine]
    )
    assert issues == []
    assert data["auto_routing"]["matched"] == data["auto_routing"]["total"]


def test_saved_dirty_benchmark_exposes_docling_ocr_regression():
    runner = _load_benchmark_module("run_public_benchmark")
    data = json.loads((BENCHMARKS / "dirty_results.json").read_text(encoding="utf-8"))
    issues = runner.quality_gate(data, min_f1=0.9, min_order=0.9, engines=["docling"])
    assert any("dirty_udhr_fr" in issue for issue in issues)
    assert any("dirty_udhr_ru" in issue for issue in issues)


def _build_ocr_scan(path: Path) -> tuple[str, str]:
    import reportlab
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    font_path = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    font = ImageFont.truetype(str(font_path), 44)
    image = Image.new("RGB", (1275, 1650), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    lines = [
        "Recognition quality check for scanned documents.",
        "Quarterly revenue increased by eighteen percent.",
        "Accuracy matters for every scanned page.",
    ]
    for index, line in enumerate(lines):
        draw.text((90, 110 + index * 110), line, fill=(0, 0, 0), font=font)
    png = path.with_suffix(".png")
    image.save(png)
    pdf = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    pdf.drawImage(str(png), 0, 0, width=width, height=height)
    pdf.showPage()
    pdf.save()
    return "\n".join(lines), png.as_posix()


@pytest.mark.skipif(
    importlib.util.find_spec("marker") is None,
    reason="marker extra is not installed in this environment",
)
def test_marker_reads_synthetic_scan_text(tmp_path):
    if os.environ.get("PDFTOALL_OCR_QUALITY_SKIP_SLOW"):
        pytest.skip("slow OCR quality check disabled by env")

    from pdftoall import parse

    runner = _load_benchmark_module("run_benchmark")
    pdf = tmp_path / "scan.pdf"
    expected, _ = _build_ocr_scan(pdf)
    doc = parse(str(pdf), engine="marker")
    text = "\n".join(page.text for page in doc.pages)
    metrics = runner.text_metrics(expected, text)
    assert doc.page_count == 1
    assert metrics["text_f1"] >= 0.95, text
    assert metrics["order"] >= 0.95, text
