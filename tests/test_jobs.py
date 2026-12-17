"""Background job manager tests with injected fake converters (no heavy engines)."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pytest

from pdftoall.convert import ConversionCancelled, PDFInputError
from pdftoall.jobs import JobManager


def _wait(mgr: JobManager, job_id: str, predicate, timeout: float = 5.0):
    deadline = time.time() + timeout
    snapshot = None
    while time.time() < deadline:
        snapshot = mgr.get(job_id)
        if snapshot is not None and predicate(snapshot):
            return snapshot
        time.sleep(0.01)
    raise AssertionError(f"job did not reach the expected state; last={snapshot}")


def _record_workdirs(monkeypatch) -> list[str]:
    created: list[str] = []
    real_mkdtemp = tempfile.mkdtemp

    def fake_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr("pdftoall.jobs.tempfile.mkdtemp", fake_mkdtemp)
    return created


def test_batch_job_result_zip_and_delete(tmp_path, monkeypatch):
    created = _record_workdirs(monkeypatch)

    def fake_convert(src, out_dir, formats, engine, progress, cancel):
        produced = {}
        for index, fmt in enumerate(formats):
            if cancel():
                raise ConversionCancelled()
            progress(0.4 + 0.6 * index / len(formats), f"render {fmt}")
            path = os.path.join(out_dir, f"{Path(src).stem}.{fmt}")
            Path(path).write_text(f"{Path(src).stem}:{fmt}", encoding="utf-8")
            produced[fmt] = path
        progress(1.0, "done")
        return produced

    mgr = JobManager(converter=fake_convert)
    snap = mgr.submit([("report.pdf", b"one"), ("report.pdf", b"two")], ("docx", "xlsx"))
    job_id = snap["id"]
    assert snap["files"] == ["report.pdf", "report-2.pdf"]
    assert snap["status"] in ("queued", "running", "done")
    assert len(created) == 1 and os.path.isdir(created[0])

    done = _wait(mgr, job_id, lambda s: s["status"] == "done")
    assert done["progress"] == 1.0
    assert done["stage"] == "done"
    assert done["result_ready"] is True
    assert done["download_url"] == f"/jobs/{job_id}/result"
    assert done["error"] is None

    result = mgr.result_path(job_id)
    assert result and os.path.exists(result)
    with zipfile.ZipFile(result) as zf:
        assert sorted(zf.namelist()) == ["report-2.docx", "report-2.xlsx", "report.docx", "report.xlsx"]
        assert zf.read("report-2.docx") == b"report-2:docx"
    assert [j["id"] for j in mgr.list_jobs()] == [job_id]

    assert mgr.delete(job_id) is True
    assert not os.path.exists(created[0])
    assert mgr.get(job_id) is None
    assert mgr.result_path(job_id) is None
    assert mgr.delete(job_id) is False


def test_job_progress_is_visible_and_cancel_cleans_up(monkeypatch):
    created = _record_workdirs(monkeypatch)
    halfway = threading.Event()

    def slow_convert(src, out_dir, formats, engine, progress, cancel):
        progress(0.5, "halfway")
        halfway.set()
        while not cancel():
            time.sleep(0.01)
        raise ConversionCancelled()

    mgr = JobManager(converter=slow_convert)
    job_id = mgr.submit([("scan.pdf", b"data")], ("docx",))["id"]
    assert halfway.wait(2.0)
    running = _wait(mgr, job_id, lambda s: s["progress"] >= 0.49)
    assert running["status"] == "running"
    assert "halfway" in running["stage"]
    assert 0.0 < running["progress"] < 1.0

    cancelling = mgr.cancel(job_id)
    assert cancelling is not None and cancelling["status"] in ("cancelling", "cancelled")
    cancelled = _wait(mgr, job_id, lambda s: s["status"] == "cancelled")
    assert cancelled["result_ready"] is False and cancelled["error"] is None
    assert mgr.result_path(job_id) is None
    assert created and not os.path.exists(created[0])


def test_job_failure_reports_error_and_cleans_up(monkeypatch):
    created = _record_workdirs(monkeypatch)

    def bad_convert(src, out_dir, formats, engine, progress, cancel):
        progress(0.2, "parse")
        raise PDFInputError("cannot read PDF: broken file")

    mgr = JobManager(converter=bad_convert)
    job_id = mgr.submit([("broken.pdf", b"not a pdf")], ("docx",))["id"]
    failed = _wait(mgr, job_id, lambda s: s["status"] == "failed")
    assert failed["error"] == "cannot read PDF: broken file"
    assert failed["result_ready"] is False
    assert failed["progress"] == pytest.approx(0.2)
    assert created and not os.path.exists(created[0])


def test_submit_validates_inputs():
    mgr = JobManager()
    with pytest.raises(ValueError, match="no files uploaded"):
        mgr.submit([], ("docx",))
    with pytest.raises(ValueError, match="no target formats"):
        mgr.submit([("a.pdf", b"x")], ())
    with pytest.raises(ValueError, match="unsupported formats"):
        mgr.submit([("a.pdf", b"x")], ("exe",))
    assert mgr.cancel("missing") is None
