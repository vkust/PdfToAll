"""API smoke tests (needs the `api` extra: pip install -e '.[api,dev]')."""

from __future__ import annotations

import glob
import importlib
import io
import os
import tempfile
import threading
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
from docx import Document as Docx
from fastapi.testclient import TestClient

from pdftoall.api import app
from pdftoall.convert import ConversionCancelled
from pdftoall.jobs import JobManager

client = TestClient(app)


def _temp_dirs() -> set[str]:
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "pdftoall-*")))


def _wait_job(job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/jobs/{job_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in ("done", "failed", "cancelled"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"job did not finish: {last}")


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["engines"]["native"] is True


def test_cors_allows_tauri_and_localhost_only():
    for origin in ("http://tauri.localhost", "tauri://localhost", "http://127.0.0.1:8766"):
        r = client.get("/health", headers={"Origin": origin})
        assert r.status_code == 200
        assert r.headers.get("access-control-allow-origin") == origin
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_convert_single_and_zip(sample_pdf):
    data = open(sample_pdf, "rb").read()

    r = client.post("/convert", files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
                    data={"formats": "docx"})
    assert r.status_code == 200, r.text
    assert r.content[:2] == b"PK"

    r = client.post("/convert", files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
                    data={"formats": "docx,xlsx"})
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
    assert any(n.endswith(".docx") for n in names) and any(n.endswith(".xlsx") for n in names)


def test_convert_rejects_unknown_format(sample_pdf):
    data = open(sample_pdf, "rb").read()
    r = client.post("/convert", files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
                    data={"formats": "docx,exe"})
    assert r.status_code == 422


def test_convert_docx_mode_layout_and_flow(sample_pdf):
    data = open(sample_pdf, "rb").read()
    layout = client.post(
        "/convert",
        files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
        data={"formats": "docx", "docx_mode": "layout"},
    )
    assert layout.status_code == 200
    layout_doc = Docx(io.BytesIO(layout.content))
    assert len(layout_doc.tables) == 2
    assert "<w:txbxContent" in layout_doc.element.xml

    flow = client.post(
        "/convert",
        files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
        data={"formats": "docx", "docx_mode": "flow"},
    )
    assert flow.status_code == 200
    flow_doc = Docx(io.BytesIO(flow.content))
    assert "List Bullet" in {p.style.name for p in flow_doc.paragraphs}

    bad = client.post(
        "/convert",
        files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
        data={"formats": "docx", "docx_mode": "bogus"},
    )
    assert bad.status_code == 422
    assert "DOCX layout mode" in bad.json()["detail"]


def test_broken_and_encrypted_pdf_return_422(tmp_path, encrypted_pdf):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf" * 30)
    for name, payload, fragment in (
        ("bad.pdf", bad.read_bytes(), "cannot read PDF"),
        ("encrypted.pdf", open(encrypted_pdf, "rb").read(), "password-protected"),
    ):
        for endpoint, data in (("/convert", {"formats": "docx"}), ("/detect", {})):
            r = client.post(endpoint, files={"file": (name, io.BytesIO(payload), "application/pdf")}, data=data)
            assert r.status_code == 422, (endpoint, r.status_code, r.text)
            assert fragment in r.json()["detail"]


def test_convert_unidoc_exit2_input_error_returns_422(monkeypatch, sample_pdf):
    import subprocess

    from pdftoall import engines

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    data = open(sample_pdf, "rb").read()
    for stderr, fragment in (
        (b"error: cannot read PDF: corrupt xref\n", "cannot read PDF: corrupt xref"),
        (b"error: PDF is password-protected; remove the password and try again\n", "password-protected"),
    ):
        def run(cmd, _stderr=stderr, **kwargs):
            return subprocess.CompletedProcess(cmd, 2, stdout=b"", stderr=_stderr)

        monkeypatch.setattr(engines.subprocess, "run", run)
        r = client.post(
            "/convert",
            files={"file": ("bad.pdf", io.BytesIO(data), "application/pdf")},
            data={"formats": "docx", "engine": "unidoc"},
        )
        assert r.status_code == 422, r.text
        assert fragment in r.json()["detail"]


def test_convert_cleans_temp_dirs_on_success_and_failure(sample_pdf, tmp_path):
    before = _temp_dirs()
    data = open(sample_pdf, "rb").read()
    for formats in ("docx", "docx,pptx"):
        response = client.post(
            "/convert",
            files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
            data={"formats": formats},
        )
        assert response.status_code == 200
        assert response.content[:2] == b"PK"
    bad = client.post(
        "/convert",
        files={"file": ("bad.pdf", io.BytesIO(b"not a pdf" * 30), "application/pdf")},
        data={"formats": "docx"},
    )
    assert bad.status_code == 422
    assert _temp_dirs() - before == set()


def test_api_image_input_detect_convert_and_jobs():
    from PIL import Image
    from pptx import Presentation

    buf = io.BytesIO()
    Image.new("RGB", (320, 200), (240, 240, 240)).save(buf, "PNG")
    data = buf.getvalue()

    detected = client.post(
        "/detect", files={"file": ("photo.png", io.BytesIO(data), "image/png")}
    )
    assert detected.status_code == 200, detected.text
    assert detected.json()["scanned"] is True and detected.json()["pages"] == 1

    converted = client.post(
        "/convert",
        files={"file": ("photo.png", io.BytesIO(data), "image/png")},
        data={"formats": "pptx", "engine": "native"},
    )
    assert converted.status_code == 200, converted.text
    assert "photo.pptx" in converted.headers.get("content-disposition", "")
    assert len(Presentation(io.BytesIO(converted.content)).slides) == 1

    created = client.post(
        "/jobs",
        files=[("files", ("photo.png", io.BytesIO(data), "image/png"))],
        data={"formats": "docx", "engine": "native", "docx_mode": "layout"},
    )
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["files"] == ["photo.png"]
    done = _wait_job(job["id"])
    assert done["status"] == "done", done
    result = client.get(f"/jobs/{job['id']}/result")
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        assert zf.namelist() == ["photo.docx"]
        doc = Docx(io.BytesIO(zf.read("photo.docx")))
    assert "<wp:anchor" in doc.element.body.xml

    bad = client.post(
        "/convert",
        files={"file": ("broken.png", io.BytesIO(b"not an image" * 20), "image/png")},
        data={"formats": "docx", "engine": "native"},
    )
    assert bad.status_code == 422
    assert "cannot read image" in bad.json()["detail"]


def test_api_markdown_format_and_alias(sample_pdf):
    data = open(sample_pdf, "rb").read()
    converted = client.post(
        "/convert",
        files={"file": ("sample.pdf", io.BytesIO(data), "application/pdf")},
        data={"formats": "markdown", "docx_mode": "flow"},
    )
    assert converted.status_code == 200, converted.text
    assert "sample.md" in converted.headers.get("content-disposition", "")
    md_text = converted.content.decode("utf-8")
    assert md_text.startswith("# Quarterly Operations Review")
    assert "- Order volume up 18 percent year over year." in md_text
    assert "<table" in md_text and "12 400" in md_text

    created = client.post(
        "/jobs",
        files=[("files", ("sample.pdf", io.BytesIO(data), "application/pdf"))],
        data={"formats": "docx,md", "engine": "native"},
    )
    assert created.status_code == 202, created.text
    done = _wait_job(created.json()["id"])
    assert done["status"] == "done", done
    result = client.get(f"/jobs/{created.json()['id']}/result")
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        assert sorted(zf.namelist()) == ["sample.docx", "sample.md"]
        assert zf.read("sample.md").decode("utf-8").startswith("# Quarterly Operations Review")


def test_convert_runs_off_event_loop(sample_pdf, monkeypatch):
    api_mod = importlib.import_module("pdftoall.api")
    real_runner = api_mod._run_convert
    seen: dict[str, bool] = {}

    def wrapped(*args, **kwargs):
        import asyncio

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            seen["in_event_loop"] = False
        else:
            seen["in_event_loop"] = True
        return real_runner(*args, **kwargs)

    monkeypatch.setattr(api_mod, "_run_convert", wrapped)
    response = client.post(
        "/convert",
        files={"file": ("sample.pdf", io.BytesIO(open(sample_pdf, "rb").read()), "application/pdf")},
        data={"formats": "docx"},
    )
    assert response.status_code == 200
    assert seen == {"in_event_loop": False}


def test_jobs_docx_mode_flow_snapshot_and_result(sample_pdf):
    data = open(sample_pdf, "rb").read()
    response = client.post(
        "/jobs",
        files=[("files", ("flow.pdf", io.BytesIO(data), "application/pdf"))],
        data={"formats": "docx", "docx_mode": "flow"},
    )
    assert response.status_code == 202, response.text
    created = response.json()
    assert created["docx_mode"] == "flow"
    done = _wait_job(created["id"])
    assert done["status"] == "done", done
    assert done["docx_mode"] == "flow"
    result = client.get(f"/jobs/{created['id']}/result")
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        doc = Docx(io.BytesIO(zf.read("flow.docx")))
        assert "List Bullet" in {p.style.name for p in doc.paragraphs}


def test_jobs_batch_flow_progress_result_delete(sample_pdf):
    before = _temp_dirs()
    data = open(sample_pdf, "rb").read()
    files = [
        ("files", ("alpha.pdf", io.BytesIO(data), "application/pdf")),
        ("files", ("beta.pdf", io.BytesIO(data), "application/pdf")),
    ]
    response = client.post("/jobs", files=files, data={"formats": "docx,pptx"})
    assert response.status_code == 202, response.text
    created = response.json()
    job_id = created["id"]
    assert created["files"] == ["alpha.pdf", "beta.pdf"]
    assert created["total_files"] == 2
    assert created["status"] in ("queued", "running", "done")
    assert created["download_url"] is None or created["status"] == "done"

    done = _wait_job(job_id)
    assert done["status"] == "done", done
    assert done["progress"] == 1.0 and done["result_ready"] is True
    assert done["download_url"] == f"/jobs/{job_id}/result"
    assert any(item["id"] == job_id for item in client.get("/jobs").json())

    result = client.get(f"/jobs/{job_id}/result")
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        assert sorted(zf.namelist()) == ["alpha.docx", "alpha.pptx", "beta.docx", "beta.pptx"]

    assert client.delete(f"/jobs/{job_id}").status_code == 204
    assert client.get(f"/jobs/{job_id}").status_code == 404
    assert client.get(f"/jobs/{job_id}/result").status_code == 404
    assert _temp_dirs() - before == set()


def test_jobs_validation_and_cancel_endpoint(tmp_path, monkeypatch):
    data = io.BytesIO(b"not a pdf" * 30)
    r = client.post("/jobs", files=[("files", ("x.pdf", data, "application/pdf"))], data={"formats": "exe"})
    assert r.status_code == 422
    assert client.get("/jobs/missing").status_code == 404
    assert client.post("/jobs/missing/cancel").status_code == 404
    assert client.delete("/jobs/missing").status_code == 404

    api_mod = importlib.import_module("pdftoall.api")
    started = threading.Event()

    def slow_convert(src, out_dir, formats, engine, progress, cancel, docx_mode=None):
        progress(0.3, "parsing")
        started.set()
        while not cancel():
            time.sleep(0.01)
        raise ConversionCancelled()

    manager = JobManager(converter=slow_convert)
    monkeypatch.setattr(api_mod, "jobs", manager)
    created = client.post(
        "/jobs",
        files=[("files", ("slow.pdf", io.BytesIO(b"pdf"), "application/pdf"))],
        data={"formats": "docx"},
    )
    assert created.status_code == 202
    job_id = created.json()["id"]
    assert started.wait(2.0)
    cancel = client.post(f"/jobs/{job_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["status"] in ("cancelling", "cancelled")
    deadline = time.time() + 5
    final = None
    while time.time() < deadline:
        final = client.get(f"/jobs/{job_id}").json()
        if final["status"] == "cancelled":
            break
        time.sleep(0.02)
    assert final and final["status"] == "cancelled"
    assert client.get(f"/jobs/{job_id}/result").status_code == 409


def _make_unidoc_zip(path) -> str:
    import hashlib
    import json

    entries = {
        "unidoc-engine.exe": b"MZ stub unidoc engine",
        "onnxruntime.dll": b"ort dll",
        "onnxruntime_providers_shared.dll": b"ort provider dll",
        "pdfium.dll": b"pdfium dll",
        "models/manifest.json": json.dumps({"version": 1, "models": []}).encode("utf-8"),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_unidoc_pack_endpoints_install_health_remove(tmp_path, monkeypatch):
    from pdftoall import engines
    from pdftoall import unidoc_pack as pack

    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    zip_path = tmp_path / "unidoc.zip"
    sha = _make_unidoc_zip(zip_path)
    install_dir = tmp_path / "installed" / "unidoc"
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", zip_path.resolve().as_uri())
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", sha)
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(install_dir))
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    monkeypatch.setattr(engines.sys, "executable", str(tmp_path / "python.exe"))

    status = client.get("/unidoc-pack")
    assert status.status_code == 200
    data = status.json()
    assert data["installed"] is False
    assert data["expected_version"] == "0.2.0"
    assert data["update_available"] is False
    assert data["engines"]["unidoc"] is False
    assert client.get("/health").json()["engines"]["unidoc"] is False

    installed = client.post("/unidoc-pack/install")
    assert installed.status_code == 200, installed.text
    data = installed.json()
    assert data["installed"] is True
    assert data["version"] == "0.2.0"
    assert data["update_available"] is False
    assert data["engine_path"] == str(install_dir / "unidoc-engine.exe")
    assert data["engines"]["unidoc"] is True
    assert (install_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.2.0"
    assert client.get("/health").json()["engines"]["unidoc"] is True
    assert client.get("/unidoc-pack").json()["installed"] is True

    removed = client.delete("/unidoc-pack")
    assert removed.status_code == 200
    data = removed.json()
    assert data["installed"] is False
    assert data["engine_path"] is None
    assert data["engines"]["unidoc"] is False
    assert not install_dir.exists()
    assert client.get("/health").json()["engines"]["unidoc"] is False
    # Removing an already absent pack is idempotent.
    again = client.delete("/unidoc-pack")
    assert again.status_code == 200 and again.json()["installed"] is False


def test_unidoc_pack_endpoint_errors_and_busy_lock(monkeypatch):
    api_mod = importlib.import_module("pdftoall.api")
    from pdftoall import unidoc_pack as pack

    def fail_config(progress=None):
        raise pack.UnidocPackConfigError("UniDoc SHA-256 is not pinned")

    monkeypatch.setattr(api_mod, "install_unidoc_pack", fail_config)
    r = client.post("/unidoc-pack/install")
    assert r.status_code == 400
    assert "SHA-256" in r.json()["detail"]

    def fail_install(progress=None):
        raise pack.UnidocPackError("download failed")

    monkeypatch.setattr(api_mod, "install_unidoc_pack", fail_install)
    r = client.post("/unidoc-pack/install")
    assert r.status_code == 502
    assert "download failed" in r.json()["detail"]

    monkeypatch.setattr(api_mod, "install_unidoc_pack", lambda progress=None: {})
    api_mod._unidoc_pack_lock.acquire()
    try:
        assert client.post("/unidoc-pack/install").status_code == 409
        assert client.delete("/unidoc-pack").status_code == 409
    finally:
        api_mod._unidoc_pack_lock.release()

    def fail_remove():
        raise pack.UnidocPackError("cannot remove")

    monkeypatch.setattr(api_mod, "remove_unidoc_pack", fail_remove)
    r = client.delete("/unidoc-pack")
    assert r.status_code == 502
    assert "cannot remove" in r.json()["detail"]
