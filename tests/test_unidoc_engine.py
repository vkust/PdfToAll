"""Experimental `unidoc` engine adapter: JSON contract mapping, errors, CLI/UI wiring."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from pdftoall import engines
from pdftoall.convert import parse
from pdftoall.engines import EngineError, available_engines
from pdftoall.model import Document, ImageAsset

TINY_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="


def _payload():
    return {
        "schema": "pdftoall-document/1", "engine": "unidoc", "source": "x.pdf",
        "title": "Quarterly Operations Review", "scanned": False,
        "pages": [{
            "number": 1, "width": 595.28, "height": 841.89,
            "blocks": [
                {"kind": "heading", "text": "Title", "bbox": [10, 10, 200, 30], "level": 1,
                 "font_size": 20.0, "bold": True, "color": "#112233", "align": "left",
                 "lines": [{"text": "Title", "bbox": [10, 10, 200, 30], "font_size": 20.0,
                            "font_name": "Arial", "bold": True, "color": "#112233",
                            "runs": [{"text": "Title", "font_name": "Arial", "font_size": 20.0,
                                      "bold": True, "color": "#112233"}]}]},
                {"kind": "table", "bbox": [10, 40, 300, 100],
                 "table": {"rows": [["A", "B"], ["1", "2"]], "bbox": [10, 40, 300, 100],
                           "col_edges": [10, 100, 300], "row_edges": [40, 70, 100],
                           "cells": [[{"text": "A", "bbox": [10, 40, 100, 70], "bold": True,
                                       "font_name": "Arial", "font_size": 10.0, "align": "left",
                                       "pad_left": 2.0,
                                       "runs": [{"text": "A", "font_name": "Arial", "font_size": 10.0, "bold": True}]},
                                      {"text": "B", "bbox": [100, 40, 300, 70]}],
                                     [{"text": "1", "bbox": [10, 70, 100, 100]},
                                      {"text": "2", "bbox": [100, 70, 300, 100]}]]}},
                {"kind": "image", "bbox": [10, 110, 60, 140],
                 "image": {"data_b64": TINY_PNG_B64, "ext": "png", "width": 1, "height": 1}},
            ],
            "furniture": [{"kind": "footer", "text": "1", "bbox": [290, 800, 305, 815]}],
            "background": {"data_b64": TINY_PNG_B64, "ext": "png", "width": 1, "height": 1},
        }],
    }


def _rich_payload():
    """Payload with a multi-line styled paragraph, lists, table and heading."""
    def line(text, bbox, *, runs=None, size=11.0, bold=False, color="#222222"):
        return {
            "text": text, "bbox": bbox, "font_size": size, "font_name": "Arial",
            "bold": bold, "color": color,
            "runs": runs or [{"text": text, "font_name": "Arial", "font_size": size,
                              "bold": bold, "color": color}],
        }

    def cell(text, bbox, *, size=10.0, bold=False):
        return {
            "text": text, "bbox": bbox, "rowspan": 1, "colspan": 1, "font_name": "Arial",
            "font_size": size, "bold": bold, "color": "#111111", "align": "left",
            "pad_left": 2.0, "pad_top": 2.0,
            "runs": [{"text": text, "font_name": "Arial", "font_size": size, "bold": bold,
                      "color": "#111111"}],
        }

    return {
        "schema": "pdftoall-document/1", "engine": "unidoc", "source": "fake.pdf",
        "title": "Quarterly Operations Review", "scanned": False,
        "pages": [{
            "number": 1, "width": 595.28, "height": 841.89,
            "blocks": [
                {"kind": "heading", "text": "Quarterly Overview", "bbox": [50, 40, 400, 70],
                 "level": 1, "font_size": 20.0, "bold": True, "color": "#112233", "align": "left",
                 "lines": [line("Quarterly Overview", [50, 40, 400, 70], size=20.0, bold=True,
                                color="#112233")]},
                {"kind": "paragraph",
                 "text": "Bold lead and normal text\nSecond line of the paragraph",
                 "bbox": [50, 90, 450, 130], "font_size": 11.0, "font_name": "Arial",
                 "color": "#222222", "align": "left",
                 "lines": [
                     line("Bold lead and normal text", [50, 90, 450, 106], runs=[
                         {"text": "Bold lead", "font_name": "Arial", "font_size": 11.0,
                          "bold": True, "color": "#112233"},
                         {"text": " and normal text", "font_name": "Arial", "font_size": 11.0,
                          "color": "#222222"},
                     ]),
                     line("Second line of the paragraph", [50, 110, 350, 126]),
                 ]},
                {"kind": "bullet", "text": "First bullet item", "marker": "\u2022",
                 "bbox": [60, 145, 400, 160], "font_size": 11.0, "font_name": "Arial",
                 "lines": [line("First bullet item", [60, 145, 400, 160])]},
                {"kind": "bullet", "text": "Numbered step", "marker": "1.",
                 "bbox": [60, 165, 400, 180], "font_size": 11.0, "font_name": "Arial",
                 "lines": [line("Numbered step", [60, 165, 400, 180])]},
                {"kind": "table", "bbox": [50, 300, 350, 390],
                 "table": {
                     "rows": [["Region", "Value"], ["North", "42"]],
                     "bbox": [50, 300, 350, 390],
                     "col_edges": [50, 200, 350], "row_edges": [300, 345, 390],
                     "border_color": "#000000", "border_width": 0.5,
                     "cells": [
                         [cell("Region", [50, 300, 200, 345], bold=True),
                          cell("Value", [200, 300, 350, 345], bold=True)],
                         [cell("North", [50, 345, 200, 390]),
                          cell("42", [200, 345, 350, 390])],
                     ],
                 }},
            ],
            "furniture": [{"kind": "footer", "text": "1", "bbox": [290, 800, 305, 815]}],
        }],
    }


def _fake_run(payload=None, returncode=0, stderr=b"", stdout=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        out = stdout if stdout is not None else json.dumps(payload or _payload()).encode("utf-8")
        return subprocess.CompletedProcess(cmd, returncode, stdout=out, stderr=stderr)

    return run, calls


def test_adapter_parses_contract_json(monkeypatch, sample_pdf):
    run, calls = _fake_run()
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    doc = parse(sample_pdf, engine="unidoc")
    assert isinstance(doc, Document) and doc.engine == "unidoc"
    assert doc.title == "Quarterly Operations Review"
    block = doc.pages[0].blocks[0]
    assert block.kind == "heading" and block.level == 1 and block.lines[0].runs[0].bold
    table = doc.pages[0].blocks[1].table
    assert table.rows == [["A", "B"], ["1", "2"]]
    assert table.cells[0][0].pad_left == 2.0 and table.cells[0][0].colspan == 1
    image = doc.pages[0].blocks[2].image
    assert isinstance(image, ImageAsset) and image.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert doc.pages[0].furniture[0].text == "1"
    assert doc.pages[0].background.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert calls[0][0] == ["unidoc-engine.exe", "parse", sample_pdf, "--json"]


def test_adapter_rejects_bad_schema_and_bad_json(monkeypatch, sample_pdf):
    for payload, needle in [
        ({"schema": "other/1", "pages": []}, "schema"),
        ({"schema": "pdftoall-document/1", "pages": [{"number": 1, "width": 595.28, "height": 841.89, "blocks": [{"kind": "bogus", "bbox": [0, 0, 1, 1]}]}]}, "kind"),
    ]:
        run, _ = _fake_run(payload=payload)
        monkeypatch.setattr(engines.subprocess, "run", run)
        monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
        with pytest.raises(EngineError, match=needle):
            parse(sample_pdf, engine="unidoc")
    run, _ = _fake_run(stdout=b"not json")
    monkeypatch.setattr(engines.subprocess, "run", run)
    with pytest.raises(EngineError, match="invalid JSON"):
        parse(sample_pdf, engine="unidoc")


def test_adapter_surfaces_exit_error_and_timeout(monkeypatch, sample_pdf):
    run, _ = _fake_run(returncode=3, stderr=b"models missing: run scripts/fetch_models.py")
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    with pytest.raises(EngineError, match="exit 3"):
        parse(sample_pdf, engine="unidoc")

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("unidoc-engine", 600)

    monkeypatch.setattr(engines.subprocess, "run", timeout)
    with pytest.raises(EngineError, match="timed out"):
        parse(sample_pdf, engine="unidoc")


def test_adapter_enforces_contract_invariants(monkeypatch, sample_pdf):
    # `ocr_line` must never be true in the JSON contract.
    payload = _payload()
    payload["pages"][0]["blocks"][0]["ocr_line"] = True
    with pytest.raises(EngineError, match="ocr_line"):
        engines._document_from_unidoc_payload(payload)
    payload = _payload()
    payload["pages"][0]["blocks"][0]["ocr_line"] = 1
    with pytest.raises(EngineError, match="ocr_line"):
        engines._document_from_unidoc_payload(payload)
    # `kind` is required on every block.
    payload = _payload()
    del payload["pages"][0]["blocks"][0]["kind"]
    with pytest.raises(EngineError, match="missing kind"):
        engines._document_from_unidoc_payload(payload)
    # Default stays false for the fake payload.
    doc = engines._document_from_unidoc_payload(_payload())
    assert all(not block.ocr_line for page in doc.pages for block in page.blocks)


def test_adapter_rejects_non_finite_numbers(monkeypatch, sample_pdf):
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    for token in ("NaN", "Infinity", "-Infinity"):
        raw = (
            '{"schema":"pdftoall-document/1","pages":[{"number":1,"width":595.28,"height":841.89,'
            f'"blocks":[{{"kind":"paragraph","text":"x","bbox":[0,0,{token},1]}}]}}]}}'
        ).encode()
        run, _ = _fake_run(stdout=raw)
        monkeypatch.setattr(engines.subprocess, "run", run)
        with pytest.raises(EngineError, match="invalid JSON"):
            parse(sample_pdf, engine="unidoc")
    payload = _payload()
    payload["pages"][0]["blocks"][0]["bbox"] = [0, 0, float("nan"), 1]
    with pytest.raises(EngineError, match="bbox"):
        engines._document_from_unidoc_payload(payload)
    payload = _payload()
    payload["pages"][0]["blocks"][0]["font_size"] = float("inf")
    with pytest.raises(EngineError, match="non-finite"):
        engines._document_from_unidoc_payload(payload)
    payload = _payload()
    payload["pages"][0]["blocks"][1]["table"]["col_edges"] = [10, float("inf"), 300]
    with pytest.raises(EngineError, match="non-finite"):
        engines._document_from_unidoc_payload(payload)


def test_adapter_timeout_is_configurable_via_env(monkeypatch, sample_pdf):
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    seen = []

    def run(cmd, **kwargs):
        seen.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(_payload()).encode(), stderr=b"")

    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setenv("UNIDOC_TIMEOUT", "12.5")
    parse(sample_pdf, engine="unidoc")
    assert seen[-1] == 12.5
    for value in ("", "abc", "0", "-3", "nan", "inf"):
        monkeypatch.setenv("UNIDOC_TIMEOUT", value)
        parse(sample_pdf, engine="unidoc")
        assert seen[-1] == 600, value
    monkeypatch.delenv("UNIDOC_TIMEOUT", raising=False)
    parse(sample_pdf, engine="unidoc")
    assert seen[-1] == 600

    monkeypatch.setenv("UNIDOC_TIMEOUT", "7")

    def timeout(cmd, **kwargs):
        assert kwargs.get("timeout") == 7
        raise subprocess.TimeoutExpired("unidoc-engine", kwargs.get("timeout"))

    monkeypatch.setattr(engines.subprocess, "run", timeout)
    with pytest.raises(EngineError, match="timed out after 7s"):
        parse(sample_pdf, engine="unidoc")


def test_adapter_exit2_maps_to_pdf_input_error(monkeypatch, sample_pdf, out_dir, tmp_path, capsys):
    from pdftoall.cli import main
    from pdftoall.convert import PDFInputError

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    for stderr, fragment in [
        (b"error: cannot read PDF: bad xref\n", "cannot read PDF: bad xref"),
        (b"error: PDF is password-protected; remove the password and try again\n", "password-protected"),
        (b"cannot read image: broken PNG\n", "cannot read image: broken PNG"),
    ]:
        run, _ = _fake_run(returncode=2, stderr=stderr)
        monkeypatch.setattr(engines.subprocess, "run", run)
        with pytest.raises(PDFInputError, match=fragment):
            parse(sample_pdf, engine="unidoc")

    # An image rejected by the engine is also an input error (not a 501).
    png = tmp_path / "tiny.png"
    import base64

    png.write_bytes(base64.b64decode(TINY_PNG_B64))
    run, _ = _fake_run(returncode=2, stderr=b"error: cannot read image: broken PNG\n")
    monkeypatch.setattr(engines.subprocess, "run", run)
    with pytest.raises(PDFInputError, match="cannot read image: broken PNG"):
        parse(str(png), engine="unidoc")

    # Empty stderr still yields a readable input error and CLI exit code 2.
    run, _ = _fake_run(returncode=2, stderr=b"")
    monkeypatch.setattr(engines.subprocess, "run", run)
    with pytest.raises(PDFInputError, match="exit 2"):
        parse(sample_pdf, engine="unidoc")
    run, _ = _fake_run(returncode=2, stderr=b"error: cannot read PDF: bad xref\n")
    monkeypatch.setattr(engines.subprocess, "run", run)
    assert main(["convert", sample_pdf, "-o", out_dir, "-f", "docx", "-e", "unidoc"]) == 2
    err = capsys.readouterr().err
    assert "cannot read PDF: bad xref" in err and "Traceback" not in err


def test_ui_humanizes_unidoc_errors():
    root = Path(__file__).resolve().parents[1]
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    for needle in (
        "unidoc engine binary not found",
        "UniDoc не установлен",
        "timed out",
        "UNIDOC_TIMEOUT",
        "fetch_models",
        "OCR-модели UniDoc",
        "PDF is password-protected",
        "защищён паролем",
        "cannot read PDF",
        "cannot read image",
        "unsupported input",
        "повреждён",
    ):
        assert needle in js, needle


def test_available_engines_reports_unidoc(monkeypatch):
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
    assert available_engines()["unidoc"] is False
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "C:/bin/unidoc-engine.exe")
    assert available_engines()["unidoc"] is True
    info = engines.get_engine("unidoc")
    assert info.license == "MIT" and info.kind == "hybrid"


def test_image_engine_unidoc_uses_original_path(monkeypatch, tmp_path):
    png = tmp_path / "page.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    seen = {}
    fake_doc = Document(pages=[], engine="unidoc")

    def fake_parse(path):
        seen["path"] = path
        return fake_doc

    import importlib

    convert_mod = importlib.import_module("pdftoall.convert")

    def must_not_wrap(*args, **kwargs):
        raise AssertionError("must not wrap image")

    monkeypatch.setattr(convert_mod, "is_image_file", lambda p: True)
    monkeypatch.setattr(convert_mod, "image_as_pdf", must_not_wrap)
    monkeypatch.setattr(
        convert_mod,
        "get_engine",
        lambda name: engines.EngineInfo("unidoc", "UniDoc", "MIT", "hybrid", "", parse=fake_parse),
    )
    assert parse(str(png), engine="unidoc") is fake_doc
    assert seen["path"] == str(png)


def test_engine_registry_cli_and_ui_expose_unidoc(monkeypatch, capsys):
    from pdftoall.cli import main

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
    assert main(["engines"]) == 0
    out = capsys.readouterr().out
    assert "unidoc" in out and "not installed" in out
    root = Path(__file__).resolve().parents[1]
    html = (root / "desktop/web/index.html").read_text(encoding="utf-8")
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    assert 'value="unidoc"' in html
    assert "unidoc:" in js and "UNIDOC_ENGINE_BIN" in js


def test_cli_convert_unidoc_with_fake_binary(monkeypatch, sample_pdf, out_dir):
    run, _ = _fake_run()
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    from pdftoall.cli import main

    assert main(["convert", sample_pdf, "-o", out_dir, "-f", "docx", "-e", "unidoc"]) == 0
    assert (Path(out_dir) / f"{Path(sample_pdf).stem}.docx").stat().st_size > 1000


def _models_ready():
    root = Path(__file__).resolve().parents[1]
    models = Path(__import__("os").environ.get("UNIDOC_MODELS_DIR", str(root / "models")))
    return (models / "manifest.json").is_file()


def _assert_rendered_outputs(out, title, table_cells):
    import zipfile

    from docx import Document as DocxDocument
    from openpyxl import load_workbook
    from pptx import Presentation

    docx = DocxDocument(out["docx"])
    flow_text = " ".join(p.text for p in docx.paragraphs)
    assert title in flow_text, flow_text[:500]
    for needle in table_cells:
        assert needle in flow_text or any(
            needle in cell.text for table in docx.tables for row in table.rows for cell in row.cells
        ), needle
    wb = load_workbook(out["xlsx"], data_only=False)
    assert wb.sheetnames[0] == "Документ" and "Index" in wb.sheetnames
    xlsx_text = "\n".join(
        str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True)
        for v in row if v is not None
    )
    assert title in xlsx_text
    prs = Presentation(out["pptx"])
    pptx_text = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                pptx_text.append(shape.text)
    assert title in "\n".join(pptx_text)
    md = Path(out["md"]).read_text(encoding="utf-8")
    assert title in md
    # Layout DOCX must open and keep real text/tables in XML.
    layout_dir = Path(out["docx"]).parent / "layout"
    layout_dir.mkdir(exist_ok=True)
    from pdftoall.convert import convert
    layout = convert(
        out["_source"], str(layout_dir), ("docx",), engine="unidoc", docx_mode="layout"
    )["docx"]
    DocxDocument(layout)
    with zipfile.ZipFile(layout) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert title in xml
    assert "txbxContent" in xml and "tblpPr" in xml


@pytest.mark.skipif(not engines._unidoc_bin(), reason="unidoc-engine binary not installed")
def test_real_unidoc_binary_end_to_end(sample_pdf, out_dir):
    doc = parse(sample_pdf, engine="unidoc")
    assert doc.engine == "unidoc" and doc.pages
    from pdftoall.convert import convert

    out = convert(sample_pdf, out_dir, ("docx", "xlsx", "pptx", "md"), engine="unidoc", docx_mode="flow")
    for ext in ("docx", "xlsx", "pptx", "md"):
        assert Path(out[ext]).stat().st_size > 100
    out["_source"] = sample_pdf
    _assert_rendered_outputs(out, "Quarterly Operations Review", ["Highlights"])


@pytest.mark.skipif(
    not engines._unidoc_bin() or not _models_ready(),
    reason="unidoc-engine binary or OCR models not installed",
)
def test_real_unidoc_scan_end_to_end(out_dir):
    root = Path(__file__).resolve().parents[1]
    scan = root / "benchmarks" / "corpus" / "05_scan_cyrillic.pdf"
    if not scan.is_file():
        pytest.skip("scan corpus fixture missing")
    doc = parse(str(scan), engine="unidoc")
    assert doc.scanned and doc.pages
    from pdftoall.convert import convert

    out = convert(str(scan), out_dir, ("docx", "xlsx", "pptx", "md"), engine="unidoc", docx_mode="flow")
    out["_source"] = str(scan)
    _assert_rendered_outputs(out, "Отчёт", [])
    # The scan fixture also carries a vector table; check it in DOCX/XLSX/PPTX/MD.
    from docx import Document as DocxDocument
    from openpyxl import load_workbook
    from pptx import Presentation

    assert len(DocxDocument(out["docx"]).tables) >= 1
    wb = load_workbook(out["xlsx"], data_only=False)
    assert any(ws.title.startswith("P1_T") for ws in wb.worksheets)
    assert any(
        shape.has_table for slide in Presentation(out["pptx"]).slides for shape in slide.shapes
    )
    md_text = Path(out["md"]).read_text(encoding="utf-8")
    assert "|" in md_text or "<table" in md_text


def test_unidoc_bin_lookup_env_installed_path_and_next_to_python(monkeypatch, tmp_path):
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(tmp_path / "no-unidoc-pack"))
    which_calls = []

    def fake_which(name):
        which_calls.append(name)
        return None

    monkeypatch.setattr(engines.shutil, "which", fake_which)
    monkeypatch.setattr(engines.sys, "executable", str(tmp_path / "python.exe"))
    assert engines._unidoc_bin() is None

    # Installed pack directory wins over PATH and next-to-python.
    pack_dir = tmp_path / "unidoc-pack"
    pack_dir.mkdir()
    pack_exe = pack_dir / "unidoc-engine.exe"
    pack_exe.write_bytes(b"")
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(pack_dir))
    monkeypatch.setattr(
        engines.shutil,
        "which",
        lambda name: "C:/bin/unidoc-engine.exe" if name == "unidoc-engine.exe" else None,
    )
    assert engines._unidoc_bin() == str(pack_exe)

    # Explicit env binary wins over the installed pack, even when pack exists.
    env_binary = tmp_path / "custom" / "unidoc-engine.exe"
    env_binary.parent.mkdir()
    env_binary.write_bytes(b"")
    monkeypatch.setenv("UNIDOC_ENGINE_BIN", str(env_binary))
    assert engines._unidoc_bin() == str(env_binary)

    # Missing explicit env path falls through to the installed pack.
    monkeypatch.setenv("UNIDOC_ENGINE_BIN", str(tmp_path / "missing.exe"))
    assert engines._unidoc_bin() == str(pack_exe)

    # No installed pack -> PATH order (unidoc-engine then unidoc-engine.exe).
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(tmp_path / "empty-pack"))
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    assert engines._unidoc_bin() == "C:/bin/unidoc-engine.exe"

    # No PATH entry -> binary next to sys.executable.
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    beside = tmp_path / "unidoc-engine.exe"
    beside.write_bytes(b"")
    assert engines._unidoc_bin() == str(beside)


def _convert_rich_payload(monkeypatch, sample_pdf, out_dir, docx_mode):
    run, _ = _fake_run(payload=_rich_payload())
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    from pdftoall.convert import convert

    dest = Path(out_dir) / docx_mode
    dest.mkdir(parents=True, exist_ok=True)
    return convert(str(sample_pdf), str(dest), ("docx", "xlsx", "pptx", "md"),
                   engine="unidoc", docx_mode=docx_mode)


def test_fake_payload_converts_to_all_renderers_with_content(monkeypatch, sample_pdf, tmp_path):
    import zipfile

    from docx import Document as DocxDocument
    from openpyxl import load_workbook
    from pptx import Presentation

    out = _convert_rich_payload(monkeypatch, sample_pdf, tmp_path, "flow")
    for ext in ("docx", "xlsx", "pptx", "md"):
        min_size = 100 if ext == "md" else 1000
        assert Path(out[ext]).stat().st_size > min_size, ext

    # DOCX flow: real Word paragraphs/styles/runs/table cells.
    docx = DocxDocument(out["docx"])
    paragraphs = [p for p in docx.paragraphs]
    all_text = " ".join(p.text for p in paragraphs)
    for needle in ("Quarterly Overview", "Bold lead and normal text",
                   "Second line of the paragraph", "First bullet item", "Numbered step"):
        assert needle in all_text, (needle, all_text)
    styles = {p.style.name for p in docx.paragraphs}
    assert any(s.startswith("Heading") for s in styles), styles
    assert "List Bullet" in styles and "List Number" in styles, styles
    bold_runs = [r for p in docx.paragraphs for r in p.runs
                 if "Bold lead" in r.text and r.bold]
    assert bold_runs, "styled bold run missing from flow DOCX"
    assert len(docx.tables) == 1
    cells = [[c.text for c in row.cells] for row in docx.tables[0].rows]
    assert cells == [["Region", "Value"], ["North", "42"]], cells

    # XLSX: first sheet is the printable document; table sheet + Index exist.
    wb = load_workbook(out["xlsx"], data_only=False)
    assert wb.sheetnames[0] == "Документ"
    assert "Index" in wb.sheetnames
    assert any(name.startswith("P1_T") for name in wb.sheetnames), wb.sheetnames
    values = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            values.extend(str(v) for v in row if v is not None)
    joined = "\n".join(values)
    for needle in ("Quarterly Overview", "Bold lead", "Second line of the paragraph",
                   "First bullet item", "Numbered step", "Region", "Value", "North", "42"):
        assert needle in joined, (needle, joined[:500])
    table_ws = next(ws for ws in wb.worksheets if ws.title.startswith("P1_T"))
    table_rows = [[str(v) for v in row if v is not None]
                  for row in table_ws.iter_rows(values_only=True)]
    assert ["Region", "Value"] in table_rows and ["North", "42"] in table_rows, table_rows

    # PPTX: slides with styled text + a real PowerPoint table.
    prs = Presentation(out["pptx"])
    assert len(prs.slides) >= 2  # cover + content page
    slide_texts, slide_tables, pptx_runs = [], [], []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                slide_texts.append(shape.text)
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        pptx_runs.append(run)
            if shape.has_table:
                slide_tables.append([[cell.text for cell in row.cells] for row in shape.table.rows])
    joined = "\n".join(slide_texts)
    for needle in ("Quarterly Overview", "Bold lead", "Second line of the paragraph",
                   "First bullet item", "Numbered step"):
        assert needle in joined, (needle, joined)
    assert any("First bullet item" in text and "\u2022" in text for text in slide_texts), slide_texts
    assert any(r.text.startswith("Bold lead") and r.font.bold for r in pptx_runs), "bold run missing"
    assert any(rows == [["Region", "Value"], ["North", "42"]] for rows in slide_tables), slide_tables

    # Markdown: heading, inline styling, lists and pipe table.
    md = Path(out["md"]).read_text(encoding="utf-8")
    assert "# Quarterly Overview" in md, md
    assert "**Bold lead** and normal text" in md, md
    assert "Second line of the paragraph" in md, md
    assert "- First bullet item" in md, md
    assert "1. Numbered step" in md or "1) Numbered step" in md, md
    assert "| Region | Value |" in md and "| North | 42 |" in md, md

    # DOCX layout (VML textboxes + floating table) opens cleanly and carries
    # the same text/runs/table in its XML.
    layout = _convert_rich_payload(monkeypatch, sample_pdf, tmp_path, "layout")
    layout_docx = layout["docx"]
    DocxDocument(layout_docx)  # must be readable by python-docx
    with zipfile.ZipFile(layout_docx) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert "txbxContent" in xml and "tblpPr" in xml and "<w:tbl>" in xml
    assert "<w:b/>" in xml or "<w:b " in xml or "<w:b/>" in xml
    for needle in ("Quarterly", "Overview", "Bold lead", "and normal text",
                   "Second line of the paragraph", "First bullet item", "Numbered step",
                   "Region", "Value", "North", "42"):
        assert needle in xml, (needle, xml[:500])
    # Layout renders all four requested formats too.
    for ext in ("xlsx", "pptx", "md"):
        assert Path(layout[ext]).stat().st_size > (100 if ext == "md" else 1000), ext


def test_ui_unidoc_pack_block_buttons_and_api_routes():
    root = Path(__file__).resolve().parents[1]
    html = (root / "desktop/web/index.html").read_text(encoding="utf-8")
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    assert 'id="unidoc-pack-block"' in html
    assert "Движок UniDoc" in html and "~41 МБ" in html
    assert 'id="unidoc-pack-status"' in html
    assert 'id="unidoc-pack-install"' in html
    assert 'id="unidoc-pack-remove"' in html
    # Existing engine select option and engine pack block stay intact.
    assert '<option value="unidoc">' in html
    assert 'id="engine-pack-block"' in html and 'id="engine-pack-install"' in html
    for marker in (
        "/unidoc-pack",
        "/unidoc-pack/install",
        "method: 'DELETE'",
        "unidoc-pack-status",
        "unidoc-pack-install",
        "unidoc-pack-remove",
        "refreshUnidocPack",
        "updateEngineAvailability",
        "response.status === 404",
        "UNIDOC_PACK_OUTDATED_API_MESSAGE",
        "Обновите OCR-движки (engine pack), чтобы управлять UniDoc из приложения",
        "UNIDOC_PACK_SHA_PENDING_MESSAGE",
        "станет доступна после публикации релиза v0.2.1",
        "PDFTOALL_UNIDOC_PACK_URL",
        "PDFTOALL_UNIDOC_PACK_SHA256",
        "humanizeUnidocPackError",
        "status.supported !== false",
        "status.install_available !== false",
    ):
        assert marker in js, marker
    # auto routing hint documents UniDoc participation; engine pack UI hints remain intact.
    assert "auto: 'auto запускает detect()" in js
    assert "UniDoc (если установлен)" in js
    assert "engine_pack_status" in js and "install_engine_pack" in js


def test_ui_engine_pack_status_refreshes_after_install_and_remove():
    root = Path(__file__).resolve().parents[1]
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    for name in ("installEnginePack", "removeEnginePack"):
        match = re.search(rf"async function {name}\(\) \{{(.*?)\n\}}\n", js, re.S)
        assert match, name
        body = match.group(1)
        final = body[body.rfind("finally {") :]
        reset = final.index("state.enginePackInstalling = false;")
        # The button's disabled state is rendered from enginePackInstalling, so
        # the status must be re-rendered after that flag is cleared.
        assert "updateEnginePackStatus(state.enginePack)" in final[reset:], name


def test_ui_unidoc_availability_hint_and_job_paths_are_wired():
    root = Path(__file__).resolve().parents[1]
    html = (root / "desktop/web/index.html").read_text(encoding="utf-8")
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    assert '<option value="unidoc">' in html
    assert "UNIDOC_ENGINE_BIN" in js and "ENGINE_HINTS" in js
    assert "unidoc: 'UniDoc" in js
    # Disabled state + hint for missing binary, and engine=unidoc form field.
    assert "option.disabled = !state.engines[option.value]" in js
    assert "state.engines?.unidoc" in js
    assert "fd.append('engine'" in js or 'fd.append("engine"' in js


def test_adapter_rejects_bad_image_data_and_start_failure(monkeypatch, sample_pdf):
    payload = _payload()
    payload["pages"][0]["blocks"][2]["image"]["data_b64"] = "%%%not-base64%%%"
    run, _ = _fake_run(payload=payload)
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    with pytest.raises(EngineError, match="invalid unidoc image data"):
        parse(sample_pdf, engine="unidoc")

    def fail_start(*args, **kwargs):
        raise FileNotFoundError("unidoc-engine.exe")

    monkeypatch.setattr(engines.subprocess, "run", fail_start)
    with pytest.raises(EngineError, match="failed to start"):
        parse(sample_pdf, engine="unidoc")


def test_adapter_rejects_overflowing_integers():
    payload = _payload()
    payload["pages"][0]["blocks"][2]["image"]["width"] = float("inf")
    with pytest.raises(EngineError, match="image width"):
        engines._document_from_unidoc_payload(payload)

    payload = _rich_payload()
    table_block = next(block for block in payload["pages"][0]["blocks"] if block["kind"] == "table")
    table_block["table"]["cells"][0][0]["rowspan"] = 1e999
    with pytest.raises(EngineError, match="rowspan"):
        engines._document_from_unidoc_payload(payload)

    payload = _payload()
    payload["pages"][0]["blocks"][0]["level"] = float("inf")
    with pytest.raises(EngineError, match="level"):
        engines._document_from_unidoc_payload(payload)

    payload = _payload()
    payload["pages"][0]["number"] = float("inf")
    with pytest.raises(EngineError, match="page number"):
        engines._document_from_unidoc_payload(payload)

    assert engines._unidoc_int("42", 0, "n") == 42
    assert engines._unidoc_int(None, 7, "n") == 7
    assert engines._unidoc_int(0, 1, "span", minimum=1) == 1
