"""In-memory background conversion jobs for the local API (Tauri/desktop shell).

Jobs run in daemon threads and expose thread-safe snapshots with progress,
stage, cancellation and a zip bundle of all produced files. The manager is
process-local: run the local service as a single uvicorn worker.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from .convert import (
    SUPPORTED,
    ConversionCancelled,
    PDFInputError,
    convert,
    convert_with_libreoffice,
    normalize_format,
)
from .engines import EngineError
from .image_input import is_supported_input_name

JobStatus = Literal["queued", "running", "cancelling", "done", "failed", "cancelled"]
TERMINAL_STATUSES = frozenset({"done", "failed", "cancelled"})
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass
class Job:
    id: str
    files: list[str]
    formats: tuple[str, ...]
    engine: str
    libreoffice: bool
    work_dir: str
    docx_mode: str = "layout"
    status: JobStatus = "queued"
    progress: float = 0.0
    stage: str = "queued"
    error: str | None = None
    result_path: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    thread: threading.Thread | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        ready = self.status == "done" and bool(self.result_path and os.path.exists(self.result_path))
        return {
            "id": self.id,
            "status": self.status,
            "progress": round(self.progress, 4),
            "stage": self.stage,
            "files": list(self.files),
            "total_files": len(self.files),
            "formats": list(self.formats),
            "engine": self.engine,
            "libreoffice": self.libreoffice,
            "docx_mode": self.docx_mode,
            "error": self.error,
            "result_ready": ready,
            "download_url": f"/jobs/{self.id}/result" if ready else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _safe_upload_name(name: str | None, index: int) -> str:
    base = os.path.basename((name or "").strip()) or f"input-{index + 1}.pdf"
    base = _UNSAFE_NAME.sub("_", base)
    if not is_supported_input_name(base):
        base += ".pdf"
    return base


class JobManager:
    """Thread-safe in-memory job runner. `converter` is injectable for tests."""

    def __init__(
        self,
        converter: Callable[..., dict[str, str]] = convert,
        libreoffice_converter: Callable[..., str] = convert_with_libreoffice,
    ) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.RLock()
        self._converter = converter
        self._libreoffice_converter = libreoffice_converter

    def submit(
        self,
        uploads: list[tuple[str, bytes]],
        formats: tuple[str, ...],
        engine: str = "native",
        libreoffice: bool = False,
        docx_mode: str = "layout",
    ) -> dict[str, Any]:
        if not uploads:
            raise ValueError("no files uploaded")
        fmt_list = tuple(normalize_format(fmt) for fmt in formats)
        if not fmt_list:
            raise ValueError("no target formats requested")
        bad = [fmt for fmt in fmt_list if fmt not in SUPPORTED]
        if bad:
            raise ValueError(f"unsupported formats: {bad}; supported: {list(SUPPORTED)}")
        mode = (docx_mode or "layout").strip().lower()
        if mode not in ("layout", "flow"):
            raise ValueError(f"unknown DOCX layout mode '{mode}'; supported: layout, flow")

        job_id = uuid.uuid4().hex[:12]
        work_dir = tempfile.mkdtemp(prefix=f"pdftoall-job-{job_id}-")
        try:
            in_dir = os.path.join(work_dir, "in")
            os.makedirs(in_dir)
            inputs: list[tuple[str, str]] = []
            used: set[str] = set()
            for index, (raw_name, payload) in enumerate(uploads):
                name = _safe_upload_name(raw_name, index)
                stem, ext = os.path.splitext(name)
                candidate = name
                counter = 2
                while candidate.lower() in used:
                    candidate = f"{stem}-{counter}{ext}"
                    counter += 1
                used.add(candidate.lower())
                path = os.path.join(in_dir, candidate)
                Path(path).write_bytes(payload)
                inputs.append((candidate, path))

            job = Job(
                id=job_id,
                files=[name for name, _ in inputs],
                formats=fmt_list,
                engine=engine,
                libreoffice=libreoffice,
                work_dir=work_dir,
                docx_mode=mode,
            )
            thread = threading.Thread(
                target=self._run,
                args=(job, inputs, fmt_list, engine, libreoffice, mode),
                name=f"pdftoall-job-{job_id}",
                daemon=True,
            )
            job.thread = thread
            with self._lock:
                self._jobs[job_id] = job
            thread.start()
            with self._lock:
                return job.snapshot()
        except Exception:
            shutil.rmtree(work_dir, ignore_errors=True)
            raise

    def _update(self, job: Job, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def _run(
        self,
        job: Job,
        inputs: list[tuple[str, str]],
        formats: tuple[str, ...],
        engine: str,
        libreoffice: bool,
        docx_mode: str = "layout",
    ) -> None:
        try:
            self._update(job, status="running", stage="starting", progress=0.0)
            count = len(inputs)
            outputs: list[str] = []
            for index, (name, path) in enumerate(inputs):
                if job.cancel_event.is_set():
                    raise ConversionCancelled()

                def on_progress(local_fraction: float, stage: str, idx: int = index, fname: str = name) -> None:
                    if job.cancel_event.is_set():
                        raise ConversionCancelled()
                    overall = min(0.99, (idx + max(0.0, min(1.0, local_fraction))) / count)
                    self._update(job, progress=overall, stage=f"{fname}: {stage}")

                out_dir = os.path.join(job.work_dir, "out", str(index))
                os.makedirs(out_dir, exist_ok=True)
                if libreoffice:
                    produced = self._convert_libreoffice(path, out_dir, formats, on_progress, job.cancel_event.is_set)
                else:
                    convert_kwargs: dict[str, Any] = {
                        "engine": engine,
                        "progress": on_progress,
                        "cancel": job.cancel_event.is_set,
                    }
                    # Keep old test/third-party converters without docx_mode working
                    # for the default layout mode (convert() defaults to layout too).
                    if docx_mode != "layout":
                        convert_kwargs["docx_mode"] = docx_mode
                    produced = self._converter(path, out_dir, formats, **convert_kwargs)
                if job.cancel_event.is_set():
                    raise ConversionCancelled()
                outputs.extend(produced.values())
                self._update(job, progress=min(0.99, (index + 1) / count), stage=f"{name}: done")

            if job.cancel_event.is_set():
                raise ConversionCancelled()
            self._update(job, stage="packaging", progress=0.99)
            bundle = os.path.join(job.work_dir, "result.zip")
            with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
                used_arcs: set[str] = set()
                for path in outputs:
                    arc = os.path.basename(path)
                    stem, ext = os.path.splitext(arc)
                    counter = 2
                    while arc.lower() in used_arcs:
                        arc = f"{stem}-{counter}{ext}"
                        counter += 1
                    used_arcs.add(arc.lower())
                    zf.write(path, arcname=arc)

            with self._lock:
                if job.cancel_event.is_set():
                    raise ConversionCancelled()
                job.status = "done"
                job.stage = "done"
                job.progress = 1.0
                job.result_path = bundle
                job.error = None
                job.updated_at = time.time()
        except ConversionCancelled:
            shutil.rmtree(job.work_dir, ignore_errors=True)
            self._update(job, status="cancelled", stage="cancelled", error=None)
        except (PDFInputError, EngineError, ValueError) as exc:
            shutil.rmtree(job.work_dir, ignore_errors=True)
            self._update(job, status="failed", stage="failed", error=str(exc))
        except Exception as exc:
            shutil.rmtree(job.work_dir, ignore_errors=True)
            self._update(job, status="failed", stage="failed", error=f"{type(exc).__name__}: {exc}")

    def _convert_libreoffice(
        self,
        src: str,
        out_dir: str,
        formats: tuple[str, ...],
        progress: Callable[[float, str], None],
        cancel: Callable[[], bool],
    ) -> dict[str, str]:
        from .convert import UNO_INPUT_FILTERS

        for fmt in formats:
            if fmt not in UNO_INPUT_FILTERS:
                raise ValueError(
                    f"LibreOffice path supports {', '.join(UNO_INPUT_FILTERS)}; use the native engine for XLSX"
                )
        produced: dict[str, str] = {}
        total = len(formats)
        for index, fmt in enumerate(formats):
            if cancel():
                raise ConversionCancelled()
            progress(0.4 + 0.6 * index / total, f"render {fmt}")
            produced[fmt] = self._libreoffice_converter(src, fmt, out_dir)
            if cancel():
                raise ConversionCancelled()
            progress(0.4 + 0.6 * (index + 1) / total, f"rendered {fmt}")
        progress(1.0, "done")
        return produced

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.snapshot() if job is not None else None

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda item: item.created_at, reverse=True)
            return [job.snapshot() for job in jobs]

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status not in TERMINAL_STATUSES:
                job.cancel_event.set()
                job.status = "cancelling"
                job.stage = "cancelling"
                job.updated_at = time.time()
            return job.snapshot()

    def result_path(self, job_id: str) -> str | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "done" or not job.result_path:
                return None
            return job.result_path if os.path.exists(job.result_path) else None

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.pop(job_id, None)
            if job is None:
                return False
            job.cancel_event.set()
            work_dir = job.work_dir
        shutil.rmtree(work_dir, ignore_errors=True)
        return True
