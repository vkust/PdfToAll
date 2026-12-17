"""CLI batch mode, progress output and Ctrl+C handling."""

from __future__ import annotations

import importlib
import json
import shutil

from pdftoall.cli import main


def test_cli_batch_files_and_json(sample_pdf, tmp_path, capsys):
    first = tmp_path / "a" / "report.pdf"
    second = tmp_path / "b" / "report.pdf"
    first.parent.mkdir()
    second.parent.mkdir()
    shutil.copyfile(sample_pdf, first)
    shutil.copyfile(sample_pdf, second)
    out = tmp_path / "out"

    code = main(["convert", str(first), str(second), "-o", str(out), "-f", "docx,xlsx", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["errors"] == {}
    assert set(payload["results"]) == {str(first), str(second)}
    assert (out / "report.docx").stat().st_size > 5000
    assert (out / "report.xlsx").stat().st_size > 1000
    # same source stem in one out dir must not overwrite the first result
    assert (out / "report-2.docx").stat().st_size > 5000
    assert (out / "report-2.xlsx").stat().st_size > 1000
    assert payload["results"][str(first)]["docx"] == str(out / "report.docx")
    assert payload["results"][str(second)]["docx"] == str(out / "report-2.docx")


def test_cli_batch_directory_recursive_and_continue_on_error(sample_pdf, tmp_path, capsys):
    folder = tmp_path / "in"
    (folder / "sub").mkdir(parents=True)
    shutil.copyfile(sample_pdf, folder / "good.pdf")
    shutil.copyfile(sample_pdf, folder / "sub" / "nested.pdf")
    (folder / "bad.pdf").write_bytes(b"not a pdf" * 30)
    out = tmp_path / "out"

    code = main(["convert", str(folder), "-o", str(out), "-f", "docx", "--json"])
    assert code == 2
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert set(payload["results"]) == {str(folder / "good.pdf"), str(folder / "sub" / "nested.pdf")}
    assert list(payload["errors"]) == [str(folder / "bad.pdf")]
    assert "cannot read PDF" in payload["errors"][str(folder / "bad.pdf")]
    assert "bad.pdf" in captured.err
    assert (out / "good.docx").stat().st_size > 5000
    assert (out / "nested.docx").stat().st_size > 5000
    assert not (out / "bad.docx").exists()


def test_cli_progress_flag(sample_pdf, tmp_path, capsys):
    code = main(["convert", sample_pdf, "-o", str(tmp_path), "-f", "docx", "--progress"])
    assert code == 0
    err = capsys.readouterr().err
    assert "parse" in err and "render docx" in err and "100%" in err


def test_cli_ctrl_c_returns_130(sample_pdf, tmp_path, monkeypatch, capsys):
    cli_mod = importlib.import_module("pdftoall.cli")

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_mod, "convert", interrupt)
    assert main(["convert", sample_pdf, "-o", str(tmp_path)]) == 130
    assert "cancelled" in capsys.readouterr().err


def test_cli_single_file_failure_still_returns_2(tmp_path, capsys):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf" * 30)
    assert main(["convert", str(bad), "-o", str(tmp_path), "-f", "docx"]) == 2
    assert capsys.readouterr().err.startswith("error: cannot read PDF")


def test_cli_serve_starts_uvicorn_with_api_app(monkeypatch):
    import pytest

    uvicorn = pytest.importorskip("uvicorn")
    pytest.importorskip("fastapi")
    api_mod = importlib.import_module("pdftoall.api")
    seen = {}

    def fake_run(app, **kwargs):
        seen["app"] = app
        seen.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    assert main(["serve", "--host", "127.0.0.1", "--port", "8799"]) == 0
    assert seen["app"] is api_mod.app
    assert seen["host"] == "127.0.0.1"
    assert seen["port"] == 8799
