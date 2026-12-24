"""Local HTTP API — the bridge a Tauri/Electron UI talks to.

Runs on 127.0.0.1 only by default: documents never leave the machine.

    uvicorn pdftoall.api:app --port 8765

Endpoints:
  POST /detect            inspect one uploaded PDF or image
  POST /convert           one file -> single Office file or zip (request-scoped)
  POST /jobs              one or more files -> background job (202, progress/cancel)
  GET  /jobs, /jobs/{id}  list / inspect jobs
  POST /jobs/{id}/cancel  cooperative cancel between conversion stages
  GET  /jobs/{id}/result  zip bundle of produced files (409 until done)
  DELETE /jobs/{id}       remove job metadata and its temp workspace
  GET  /unidoc-pack       installed UniDoc engine pack status (+ engines snapshot)
  POST /unidoc-pack/install  download/verify/extract the UniDoc pack atomically
  DELETE /unidoc-pack     remove the installed UniDoc pack
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import zipfile
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from . import __version__
from .convert import SUPPORTED, PDFInputError, convert, convert_with_libreoffice, detect, normalize_format
from .engines import EngineError, available_engines
from .image_input import is_supported_input_name
from .jobs import JobManager
from .unidoc_pack import (
    UnidocPackConfigError,
    UnidocPackError,
    install_unidoc_pack,
    remove_unidoc_pack,
    unidoc_status,
)

app = FastAPI(title="PdfToAll", version=__version__)
# Desktop shell origins: Tauri serves the webview from tauri.localhost (Windows) or tauri://localhost
# (macOS/Linux); a localhost dev/preview server is allowed too. Remote websites remain blocked.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1|tauri\.localhost)(:\d+)?|tauri://localhost)$",
    allow_methods=["*"],
    allow_headers=["*"],
)
jobs = JobManager()


def _parse_formats(formats: str) -> tuple[str, ...]:
    wanted = tuple(normalize_format(f) for f in formats.split(",") if f.strip())
    if not wanted:
        raise HTTPException(status_code=422, detail="no target formats requested")
    bad = [f for f in wanted if f not in SUPPORTED]
    if bad:
        raise HTTPException(status_code=422, detail=f"unsupported formats: {bad}; supported: {list(SUPPORTED)}")
    return wanted


def _parse_docx_mode(mode: str) -> str:
    value = (mode or "flow").strip().lower()
    if value not in ("layout", "flow"):
        raise HTTPException(status_code=422, detail=f"unknown DOCX layout mode '{value}'; supported: layout, flow")
    return value


def _cleanup(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _safe_name(name: str | None) -> str:
    base = os.path.basename((name or "input.pdf").strip()) or "input.pdf"
    return base if is_supported_input_name(base) else f"{base}.pdf"


def _run_convert(
    src: str, tmp: str, wanted: tuple[str, ...], engine: str, libreoffice: bool, docx_mode: str = "flow"
) -> dict[str, str]:
    if libreoffice:
        return {f: convert_with_libreoffice(src, f, tmp) for f in wanted}
    if docx_mode != "layout":
        return convert(src, tmp, wanted, engine=engine, docx_mode=docx_mode)
    return convert(src, tmp, wanted, engine=engine)


def _zip_bundle(tmp: str, produced: dict[str, str]) -> str:
    bundle = os.path.join(tmp, "pdftoall.zip")
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in produced.values():
            zf.write(path, arcname=os.path.basename(path))
    return bundle


def _detect_payload(payload: bytes, filename: str | None) -> dict:
    with tempfile.TemporaryDirectory(prefix="pdftoall-detect-") as tmp:
        src = os.path.join(tmp, _safe_name(filename))
        Path(src).write_bytes(payload)
        return detect(src)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__, "engines": available_engines()}


class _UnidocPackBusy(Exception):
    pass


_unidoc_pack_lock = threading.Lock()


def _unidoc_payload() -> dict:
    payload = dict(unidoc_status())
    payload["engines"] = available_engines()
    return payload


def _run_unidoc_install() -> dict:
    if not _unidoc_pack_lock.acquire(blocking=False):
        raise _UnidocPackBusy()
    try:
        install_unidoc_pack()
        return _unidoc_payload()
    finally:
        _unidoc_pack_lock.release()


def _run_unidoc_remove() -> dict:
    if not _unidoc_pack_lock.acquire(blocking=False):
        raise _UnidocPackBusy()
    try:
        remove_unidoc_pack()
        return _unidoc_payload()
    finally:
        _unidoc_pack_lock.release()


async def _run_unidoc_action(action):
    try:
        return await run_in_threadpool(action)
    except _UnidocPackBusy as exc:
        raise HTTPException(status_code=409, detail="a UniDoc pack operation is already in progress") from exc
    except UnidocPackConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (UnidocPackError, OSError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/unidoc-pack")
def get_unidoc_pack() -> dict:
    return _unidoc_payload()


@app.post("/unidoc-pack/install")
async def install_unidoc_pack_endpoint() -> dict:
    return await _run_unidoc_action(_run_unidoc_install)


@app.delete("/unidoc-pack")
async def remove_unidoc_pack_endpoint() -> dict:
    return await _run_unidoc_action(_run_unidoc_remove)


@app.post("/detect")
async def detect_endpoint(file: UploadFile = File(...)) -> dict:
    payload = await file.read()
    try:
        return await run_in_threadpool(_detect_payload, payload, file.filename)
    except PDFInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except EngineError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/convert")
async def convert_endpoint(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    formats: str = Form("docx,pptx,xlsx,md"),
    engine: str = Form("native"),
    libreoffice: bool = Form(False),
    docx_mode: str = Form("flow"),
):
    """Returns one Office file, or a zip when several formats are requested."""
    wanted = _parse_formats(formats)
    mode = _parse_docx_mode(docx_mode)
    payload = await file.read()
    tmp = tempfile.mkdtemp(prefix="pdftoall-")
    src = os.path.join(tmp, _safe_name(file.filename))
    filename = "pdftoall.zip"
    media_type: str | None = "application/zip"
    try:
        await run_in_threadpool(Path(src).write_bytes, payload)
        produced = await run_in_threadpool(_run_convert, src, tmp, wanted, engine, libreoffice, mode)
        if len(produced) == 1:
            result_path = next(iter(produced.values()))
            filename = os.path.basename(result_path)
            media_type = None
        else:
            result_path = await run_in_threadpool(_zip_bundle, tmp, produced)
    except PDFInputError as exc:
        _cleanup(tmp)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        _cleanup(tmp)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except EngineError as exc:
        _cleanup(tmp)
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:
        _cleanup(tmp)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # FileResponse streams the file first; this background task removes the temp dir after sending.
    background_tasks.add_task(_cleanup, tmp)
    return FileResponse(result_path, filename=filename, media_type=media_type, background=background_tasks)


@app.post("/jobs", status_code=202)
async def create_job(
    files: list[UploadFile] = File(...),
    formats: str = Form("docx,pptx,xlsx,md"),
    engine: str = Form("native"),
    libreoffice: bool = Form(False),
    docx_mode: str = Form("flow"),
) -> dict:
    wanted = _parse_formats(formats)
    mode = _parse_docx_mode(docx_mode)
    uploads: list[tuple[str, bytes]] = []
    for index, upload in enumerate(files):
        uploads.append((upload.filename or f"input-{index + 1}.pdf", await upload.read()))
    try:
        return await run_in_threadpool(jobs.submit, uploads, wanted, engine, libreoffice, mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/jobs")
def list_jobs() -> list[dict]:
    return jobs.list_jobs()


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    snapshot = jobs.get(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return snapshot


@app.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    snapshot = jobs.cancel(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return snapshot


@app.get("/jobs/{job_id}/result")
def job_result(job_id: str):
    snapshot = jobs.get(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    if snapshot["status"] != "done":
        raise HTTPException(status_code=409, detail=f"job is {snapshot['status']}")
    path = jobs.result_path(job_id)
    if not path:
        raise HTTPException(status_code=404, detail="job result is not available")
    return FileResponse(path, filename=f"pdftoall-{job_id}.zip", media_type="application/zip")


@app.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str) -> Response:
    if not jobs.delete(job_id):
        raise HTTPException(status_code=404, detail=f"unknown job '{job_id}'")
    return Response(status_code=204)
