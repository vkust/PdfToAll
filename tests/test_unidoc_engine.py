"""Experimental `unidoc` engine adapter: JSON contract mapping, errors, CLI/UI wiring."""

import json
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


@pytest.mark.skipif(not engines._unidoc_bin(), reason="unidoc-engine binary not installed")
def test_real_unidoc_binary_end_to_end(sample_pdf, out_dir):
    doc = parse(sample_pdf, engine="unidoc")
    assert doc.engine == "unidoc" and doc.pages
    from pdftoall.convert import convert

    out = convert(sample_pdf, out_dir, ("docx", "xlsx", "pptx", "md"), engine="unidoc", docx_mode="flow")
    for ext in ("docx", "xlsx", "pptx", "md"):
        assert Path(out[ext]).stat().st_size > 100


def test_unidoc_bin_lookup_env_path_and_next_to_python(monkeypatch, tmp_path):
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    which_calls = []

    def fake_which(name):
        which_calls.append(name)
        return None

    monkeypatch.setattr(engines.shutil, "which", fake_which)
    monkeypatch.setattr(engines.sys, "executable", str(tmp_path / "python.exe"))
    assert engines._unidoc_bin() is None

    env_binary = tmp_path / "custom" / "unidoc-engine.exe"
    env_binary.parent.mkdir()
    env_binary.write_bytes(b"")
    monkeypatch.setenv("UNIDOC_ENGINE_BIN", str(env_binary))
    assert engines._unidoc_bin() == str(env_binary)

    monkeypatch.setenv("UNIDOC_ENGINE_BIN", str(tmp_path / "missing.exe"))
    monkeypatch.setattr(engines.shutil, "which", lambda name: "C:/bin/unidoc-engine.exe" if name == "unidoc-engine.exe" else None)
    assert engines._unidoc_bin() == "C:/bin/unidoc-engine.exe"

    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    beside = tmp_path / "unidoc-engine.exe"
    beside.write_bytes(b"")
    assert engines._unidoc_bin() == str(beside)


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
