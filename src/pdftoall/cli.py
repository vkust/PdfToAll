"""PdfToAll CLI: `pdftoall` / `python -m pdftoall`."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .convert import UNO_INPUT_FILTERS, convert, convert_with_libreoffice, detect, normalize_format
from .engines import EngineError, available_engines
from .image_input import is_image_file


def _build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pdftoall", description="PDF/images -> DOCX / XLSX / PPTX / Markdown, locally.")
    p.add_argument("--version", action="version", version=f"pdftoall {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("convert", help="convert PDF/image files (or directories) into Office formats")
    c.add_argument(
        "src",
        nargs="+",
        help="PDF/image file(s) or directories (searched recursively for *.pdf and images)",
    )
    c.add_argument("-o", "--out-dir", default=None)
    c.add_argument("-f", "--formats", default="docx,pptx,xlsx,md")
    c.add_argument("-e", "--engine", default="native", help="native | docling | marker | unidoc | auto")
    c.add_argument(
        "--docx-mode",
        choices=("layout", "flow"),
        default="layout",
        help="DOCX output: layout = absolute page geometry (default), flow = linear editable paragraphs",
    )
    c.add_argument("--libreoffice", action="store_true", help="use the LibreOffice layout-preserving path")
    c.add_argument("--progress", action="store_true", help="print progress to stderr")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    d = sub.add_parser("info", help="inspect a PDF or image before converting")
    d.add_argument("src")

    sub.add_parser("engines", help="list engines and availability")

    s = sub.add_parser("serve", help="run the local HTTP API for the desktop shell")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--log-level", default="info")
    return p


def _expand_sources(raw_sources: list[str]) -> list[str]:
    sources: list[str] = []
    for raw in raw_sources:
        path = Path(raw)
        if path.is_dir():
            found = sorted(
                str(p)
                for p in path.rglob("*")
                if p.is_file() and (p.suffix.lower() == ".pdf" or is_image_file(str(p)))
            )
            if not found:
                raise ValueError(f"no PDF or image files found in directory: {raw}")
            sources.extend(found)
        else:
            sources.append(raw)
    return sources


def _progress_printer(src: str, index: int, total: int):
    def callback(fraction: float, stage: str) -> None:
        percent = round(max(0.0, min(1.0, fraction)) * 100)
        print(f"[{index + 1}/{total}] {os.path.basename(src)} {percent:3d}% {stage}", file=sys.stderr, flush=True)
    return callback


def _choose_stem(src: str, out_dir: str, used: set[tuple[str, str]]) -> str:
    base = Path(src).stem
    candidate = base
    counter = 2
    key = (os.path.abspath(out_dir).lower(), candidate.lower())
    while key in used:
        candidate = f"{base}-{counter}"
        key = (os.path.abspath(out_dir).lower(), candidate.lower())
        counter += 1
    used.add(key)
    return candidate


def _run_libreoffice(src: str, formats: tuple[str, ...], out_dir: str | None, progress) -> dict[str, str]:
    produced: dict[str, str] = {}
    total = len(formats)
    if progress:
        progress(0.0, "parse")
    for index, fmt in enumerate(formats):
        if progress:
            progress(0.4 + 0.6 * index / total, f"render {fmt}")
        produced[fmt] = convert_with_libreoffice(src, fmt, out_dir)
        if progress:
            progress(0.4 + 0.6 * (index + 1) / total, f"rendered {fmt}")
    if progress:
        progress(1.0, "done")
    return produced


def main(argv: list[str] | None = None) -> int:
    args = _build().parse_args(argv)

    if args.cmd == "serve":
        try:
            import uvicorn

            from .api import app
        except ImportError:
            print(
                "error: local API dependencies are not installed; pip install 'pdftoall[api]'",
                file=sys.stderr,
            )
            return 2
        uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
        return 0

    if args.cmd == "engines":
        avail = available_engines()
        for name, ok in avail.items():
            print(f"{name:<10}{'available' if ok else 'not installed'}")
        return 0

    if args.cmd == "info":
        try:
            print(json.dumps(detect(args.src), indent=2))
        except (EngineError, FileNotFoundError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 0

    formats = tuple(normalize_format(f) for f in args.formats.split(",") if f.strip())
    try:
        if not formats:
            raise ValueError("no target formats requested")
        sources = _expand_sources(args.src)
        if not sources:
            raise ValueError("no PDF or image files to convert")
        batch = len(sources) > 1

        formats_to_run = formats
        if args.libreoffice:
            usable = tuple(f for f in formats if f in UNO_INPUT_FILTERS)
            skipped = [f for f in formats if f not in UNO_INPUT_FILTERS]
            if skipped:
                print(f"note: LibreOffice path cannot produce {', '.join(skipped)}; skipped", file=sys.stderr)
            if not usable:
                raise ValueError(f"LibreOffice path supports {', '.join(UNO_INPUT_FILTERS)}")
            formats_to_run = usable

        results: dict = {}
        errors: dict[str, str] = {}
        used_stems: set[tuple[str, str]] = set()
        try:
            for index, src in enumerate(sources):
                out_dir = args.out_dir or os.path.dirname(os.path.abspath(src))
                progress = _progress_printer(src, index, len(sources)) if args.progress else None
                try:
                    if args.libreoffice:
                        produced = _run_libreoffice(src, formats_to_run, out_dir, progress)
                    else:
                        stem = _choose_stem(src, out_dir, used_stems)
                        produced = convert(
                            src,
                            out_dir,
                            formats_to_run,
                            engine=args.engine,
                            stem=stem,
                            progress=progress,
                            docx_mode=args.docx_mode,
                        )
                except (EngineError, FileNotFoundError, ValueError) as exc:
                    if not batch:
                        raise
                    errors[src] = str(exc)
                    print(f"error: {src}: {exc}", file=sys.stderr)
                    continue
                if batch:
                    results[src] = produced
                else:
                    results = produced
        except KeyboardInterrupt:
            print("cancelled", file=sys.stderr)
            return 130
    except (EngineError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"results": results, "errors": errors} if batch else results, indent=2))
    elif batch:
        for src, produced in results.items():
            print(src)
            for fmt, path in produced.items():
                print(f"  {fmt:<6}{path}")
    else:
        for fmt, path in results.items():
            print(f"{fmt:<6}{path}")
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
