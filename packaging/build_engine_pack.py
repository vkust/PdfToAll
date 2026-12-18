#!/usr/bin/env python3
"""Build the optional Windows OCR engine pack for the PdfToAll desktop app.

The pack is a self-contained directory tree packed into a ZIP:

    python/                 embeddable Python 3.12 + runtime site-packages
    models/huggingface/     HuggingFace cache (docling layout/table, marker/indra)
    models/easyocr/         EasyOCR model cache (`.EasyOCR` layout)
    VERSION, engine-pack.json, licenses/

Run from a dev venv that has `pip install -e ".[api,docling,marker]"`:

    python packaging/build_engine_pack.py --version 1.0.0
    python packaging/build_engine_pack.py --output-dir dist/engine-pack

The resulting ZIP is meant to be uploaded next to the release and installed by
the desktop app into `%LOCALAPPDATA%\\PdfToAll\\engines\\pack`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_VERSION = "3.12.10"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_EMBED_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"

DEV_TOP_NAMES = {
    "pip",
    "setuptools",
    "wheel",
    "pytest",
    "_pytest",
    "iniconfig",
    "ruff",
    "mypy_extensions",
    "pdftoall",
}
DEV_TOP_PREFIXES = (
    "pip-",
    "setuptools-",
    "wheel-",
    "pytest-",
    "iniconfig-",
    "ruff-",
    "mypy_extensions-",
    "pdftoall-",
    "__editable__",
)


def _ignore_cache(_directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name == "__pycache__" or name.endswith((".pyc", ".pyo"))}


def _skip_top(name: str) -> bool:
    low = name.lower()
    return low in DEV_TOP_NAMES or low.startswith(DEV_TOP_PREFIXES)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path) -> None:
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "PdfToAll-build/0.1"})
    with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as handle:
        while chunk := response.read(1 << 20):
            handle.write(chunk)


def build(
    version: str,
    output_dir: Path,
    work_dir: Path,
    site_packages: Path,
    python_embed_zip: Path,
    hf_cache: Path,
    easyocr_cache: Path,
    datalab_cache: Path | None,
    compress_level: int,
) -> Path:
    pack = work_dir / "pack"
    if pack.exists():
        shutil.rmtree(pack)
    pack.mkdir(parents=True)

    # 1. Embeddable Python.
    print(f"[1/5] Python {PYTHON_VERSION} embeddable...")
    embed_zip = work_dir / f"python-{PYTHON_VERSION}-embed-amd64.zip"
    if python_embed_zip and python_embed_zip.exists():
        shutil.copyfile(python_embed_zip, embed_zip)
    else:
        _download(PYTHON_EMBED_URL, embed_zip)
    actual = _sha256(embed_zip)
    if actual != PYTHON_EMBED_SHA256:
        raise SystemExit(f"python embeddable SHA-256 mismatch: {actual} != {PYTHON_EMBED_SHA256}")
    python_dir = pack / "python"
    with zipfile.ZipFile(embed_zip) as archive:
        archive.extractall(python_dir)
    pth_files = list(python_dir.glob("python*._pth"))
    if not pth_files:
        raise SystemExit("python embeddable ._pth file not found")
    pth = pth_files[0]
    lines = [line for line in pth.read_text(encoding="utf-8").splitlines() if line.strip()]
    lines = [line for line in lines if line.strip() not in {"Lib\\site-packages", "import site", "#import site"}]
    lines.append("Lib\\site-packages")
    lines.append("import site")
    pth.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 2. Runtime site-packages from the active dev venv.
    print(f"[2/5] site-packages <- {site_packages}")
    target_site = python_dir / "Lib" / "site-packages"
    target_site.mkdir(parents=True, exist_ok=True)
    copied = 0
    for entry in sorted(site_packages.iterdir()):
        if _skip_top(entry.name):
            continue
        target = target_site / entry.name
        if entry.is_dir():
            shutil.copytree(entry, target, ignore=_ignore_cache)
        else:
            shutil.copy2(entry, target)
        copied += 1
    print(f"      copied {copied} top-level entries")
    source_pkg = ROOT / "src" / "pdftoall"
    shutil.copytree(source_pkg, target_site / "pdftoall", ignore=_ignore_cache)

    # 3. Model caches.
    print("[3/5] model caches...")
    models_dir = pack / "models"
    if hf_cache.is_dir():
        shutil.copytree(hf_cache, models_dir / "huggingface", ignore=shutil.ignore_patterns(".locks"))
    else:
        raise SystemExit(f"HuggingFace cache not found: {hf_cache}")
    if easyocr_cache.is_dir():
        shutil.copytree(easyocr_cache, models_dir / "easyocr", ignore=_ignore_cache)
    else:
        raise SystemExit(f"EasyOCR cache not found: {easyocr_cache}")
    if datalab_cache and datalab_cache.is_dir():
        shutil.copytree(datalab_cache, models_dir / "datalab", ignore=_ignore_cache)

    # 4. Version, metadata and licenses.
    print("[4/5] metadata and licenses...")
    (pack / "VERSION").write_text(version + "\n", encoding="utf-8")
    metadata = {
        "version": version,
        "python": PYTHON_VERSION,
        "engines": ["docling", "marker"],
        "models": ["models/huggingface", "models/easyocr"],
    }
    (pack / "engine-pack.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    licenses = pack / "licenses"
    licenses.mkdir()
    for source, name in (
        (ROOT / "LICENSE", "LICENSE.txt"),
        (ROOT / "docs" / "licensing.md", "LICENSING.md"),
    ):
        if source.exists():
            shutil.copyfile(source, licenses / name)
    collector = ROOT / "packaging" / "collect_licenses.py"
    if collector.exists():
        result = subprocess.run(
            [sys.executable, str(collector), "--output", str(licenses / "THIRD_PARTY_LICENSES.txt")],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            print("warning: license collection failed:", result.stderr.strip()[:300])

    # 5. Zip.
    print("[5/5] zip...", flush=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / f"pdftoall-engines-{version}-windows-x64.zip"
    if zip_path.exists():
        zip_path.unlink()
    pack_files = sorted(path for path in pack.rglob("*") if path.is_file())
    zipped = False
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if os.name == "nt" and powershell:
        def ps_quote(value: str) -> str:
            return "'" + value.replace("'", "''") + "'"

        script = (
            "Add-Type -AssemblyName System.IO.Compression.FileSystem; "
            "[System.IO.Compression.ZipFile]::CreateFromDirectory("
            f"{ps_quote(str(pack))}, {ps_quote(str(zip_path))}, "
            "[System.IO.Compression.CompressionLevel]::Fastest, $false)"
        )
        result = subprocess.run(
            [powershell, "-NoProfile", "-Command", script],
            check=False,
            capture_output=True,
            text=True,
        )
        zipped = result.returncode == 0 and zip_path.is_file()
        if not zipped and zip_path.exists():
            zip_path.unlink()
    if not zipped:
        tar_tool = shutil.which("tar.exe") if os.name == "nt" else None
        if tar_tool:
            result = subprocess.run(
                [tar_tool, "-a", "-cf", str(zip_path), "-C", str(pack), "."],
                check=False,
                capture_output=True,
                text=True,
            )
            zipped = result.returncode == 0 and zip_path.is_file()
            if not zipped and zip_path.exists():
                zip_path.unlink()
    if not zipped:
        with zipfile.ZipFile(
            zip_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=compress_level,
            allowZip64=True,
        ) as archive:
            for path in pack_files:
                archive.write(path, str(path.relative_to(pack)).replace("\\", "/"))
    file_count = len(pack_files)
    digest = _sha256(zip_path)
    (zip_path.with_suffix(zip_path.suffix + ".sha256")).write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    print(f"wrote {zip_path} ({zip_path.stat().st_size / 1024 / 1024:.1f} MiB, {file_count} files)")
    print(f"sha256 {digest}")
    return zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--output-dir", default=str(ROOT / "dist" / "engine-pack"))
    parser.add_argument("--work-dir", default=str(ROOT / "build" / "engine-pack"))
    parser.add_argument("--site-packages", default=sysconfig.get_paths()["purelib"])
    parser.add_argument(
        "--python-embed-zip",
        default=str(Path.home() / ".cache" / "pdftoall" / f"python-{PYTHON_VERSION}-embed-amd64.zip"),
    )
    parser.add_argument("--hf-cache", default=str(Path.home() / ".cache" / "huggingface"))
    parser.add_argument("--easyocr-cache", default=str(Path.home() / ".EasyOCR"))
    parser.add_argument("--datalab-cache", default=str(Path.home() / ".cache" / "datalab"))
    parser.add_argument("--compress-level", type=int, default=1)
    args = parser.parse_args(argv)
    build(
        version=args.version,
        output_dir=Path(args.output_dir),
        work_dir=Path(args.work_dir),
        site_packages=Path(args.site_packages),
        python_embed_zip=Path(args.python_embed_zip),
        hf_cache=Path(args.hf_cache),
        easyocr_cache=Path(args.easyocr_cache),
        datalab_cache=Path(args.datalab_cache),
        compress_level=max(0, min(9, args.compress_level)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
