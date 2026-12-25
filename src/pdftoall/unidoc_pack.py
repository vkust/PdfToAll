"""Install/update/remove the standalone UniDoc engine pack (stdlib only).

The UniDoc engine (`unidoc-engine`, MIT) ships as a self-contained Windows x64
zip with the exe, ONNX Runtime/PDFium DLLs and compact OCR models. This module
manages the per-user copy at `%LOCALAPPDATA%\\PdfToAll\\unidoc` (or
`PDFTOALL_UNIDOC_DIR`): status without network, verified download, safe
extraction, atomic replace and removal.

The archive SHA-256 is pinned in `UNIDOC_PACK_SHA256` to the published CI
v0.2.2 release asset, so Windows UI/API installs work with no environment
variables; if the pin is empty/invalid, installation refuses before touching
the network. `PDFTOALL_UNIDOC_PACK_SHA256` and `PDFTOALL_UNIDOC_PACK_URL`
(https or file:// for tests/dev only) override the defaults. The pack is
Windows x64 only: status reports `supported` / `install_available`, and
install/remove refuse on other platforms.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

UNIDOC_PACK_VERSION = "0.2.2"
UNIDOC_PACK_URL = (
    "https://github.com/vkust/unidoc-engine/releases/download/v0.2.2/"
    "unidoc-engine-0.2.2-windows-x64.zip"
)
# SHA-256 of the published CI (MSVC) v0.2.2 release asset
# `unidoc-engine-0.2.2-windows-x64.zip` (43 460 329 B), copied from its
# `.zip.sha256`. The local GNU build has a different hash. Empty/invalid pin:
# install refuses before any network request.
UNIDOC_PACK_SHA256 = "5c3eb80e0662237b62158d02fdb491a2ffea43b4e16a5022db4c9e09b508fa91"
UNIDOC_PACK_MAX_BYTES = 104_857_600  # 100 MiB, same cap as the engine packaging script
UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
UNIDOC_PACK_MAX_ENTRIES = 100
UNIDOC_HTTP_TIMEOUT = 60

ENGINE_FILE = "unidoc-engine.exe"
MANIFEST_FILE = "models/manifest.json"
VERSION_FILE = "VERSION"
REQUIRED_FILES = (
    ENGINE_FILE,
    "onnxruntime.dll",
    "onnxruntime_providers_shared.dll",
    "pdfium.dll",
    MANIFEST_FILE,
)

_WORK_PREFIX = ".unidoc-work-"
_BACKUP_PREFIX = ".unidoc-backup-"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
Progress = Callable[[dict], None] | None


class UnidocPackError(RuntimeError):
    """Raised when the UniDoc pack cannot be downloaded, verified, extracted or removed."""


class UnidocPackConfigError(UnidocPackError):
    """Raised for unsafe URLs or an absent/invalid pinned SHA-256 (HTTP 400)."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _is_windows() -> bool:
    return os.name == "nt"


def _require_windows(action: str) -> None:
    if not _is_windows():
        raise UnidocPackError(f"UniDoc pack {action} is supported on Windows only")


def _pinned_sha_present() -> bool:
    raw = (_env("PDFTOALL_UNIDOC_PACK_SHA256") or UNIDOC_PACK_SHA256.strip()).lower()
    return bool(_SHA256_RE.fullmatch(raw))


def unidoc_pack_dir() -> Path:
    override = _env("PDFTOALL_UNIDOC_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        local = _env("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "PdfToAll" / "unidoc"
    return Path.home() / ".local" / "share" / "pdftoall" / "unidoc"


def unidoc_engine_path() -> str | None:
    candidate = unidoc_pack_dir() / ENGINE_FILE
    return str(candidate) if candidate.is_file() else None


def _emit(progress: Progress, stage: str, **fields) -> None:
    if progress is not None:
        progress({"stage": stage, **fields})


def _validate_install_dir(path: Path) -> Path:
    raw = str(path).strip()
    if not raw:
        raise UnidocPackError("refusing to use an empty UniDoc install directory")
    resolved = Path(os.path.abspath(os.path.expanduser(raw)))
    if resolved.parent == resolved:
        raise UnidocPackError(f"refusing to use unsafe UniDoc directory: {resolved}")
    if resolved == Path(os.path.abspath(os.path.expanduser("~"))):
        raise UnidocPackError("refusing to use the user home directory as the UniDoc install directory")
    return resolved


def _read_version(root: Path) -> str | None:
    try:
        value = (root / VERSION_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _layout_errors(root: Path, *, verify_hashes: bool) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            errors.append(f"missing {rel}")
    manifest_path = root / MANIFEST_FILE
    if not manifest_path.is_file():
        return errors
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"invalid {MANIFEST_FILE}: {exc}")
        return errors
    if not isinstance(manifest, dict):
        errors.append(f"invalid {MANIFEST_FILE}: expected a JSON object")
        return errors
    models = manifest.get("models", [])
    if not isinstance(models, list):
        errors.append(f"invalid {MANIFEST_FILE}: 'models' must be a list")
        return errors
    base = (root / "models").resolve()
    for index, entry in enumerate(models):
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str) or not entry["file"].strip():
            errors.append(f"invalid model entry #{index + 1} in {MANIFEST_FILE}")
            continue
        rel = entry["file"].strip()
        if rel.startswith("/") or "\\" in rel or ".." in rel.split("/") or _DRIVE_RE.match(rel):
            errors.append(f"unsafe model path '{rel}' in {MANIFEST_FILE}")
            continue
        model_path = (base / rel).resolve()
        if model_path != base and base not in model_path.parents:
            errors.append(f"unsafe model path '{rel}' in {MANIFEST_FILE}")
            continue
        if not model_path.is_file():
            errors.append(f"missing models/{rel}")
            continue
        if not verify_hashes:
            continue
        if isinstance(entry.get("bytes"), int) and model_path.stat().st_size != entry["bytes"]:
            errors.append(f"size mismatch for models/{rel}")
        expected_sha = entry.get("sha256")
        if (
            isinstance(expected_sha, str)
            and _SHA256_RE.fullmatch(expected_sha.lower())
            and _sha256_file(model_path) != expected_sha.lower()
        ):
            errors.append(f"SHA-256 mismatch for models/{rel}")
    return errors


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def unidoc_status() -> dict:
    """Inspect the local UniDoc pack without network access."""
    root = unidoc_pack_dir()
    windows = _is_windows()
    status = {
        "installed": False,
        "version": None,
        "expected_version": UNIDOC_PACK_VERSION,
        "update_available": False,
        "path": str(root),
        "engine_path": None,
        "error": None,
        "supported": windows,
        "install_available": windows and _pinned_sha_present(),
    }
    if not windows:
        status["error"] = "UniDoc pack is supported on Windows only"
        return status
    if root.exists() and not root.is_dir():
        status["error"] = f"UniDoc path is not a directory: {root}"
        return status
    if not root.is_dir():
        return status
    status["version"] = _read_version(root)
    exe = root / ENGINE_FILE
    if not exe.is_file():
        return status
    status["engine_path"] = str(exe)
    errors = _layout_errors(root, verify_hashes=False)
    if errors:
        status["error"] = "UniDoc installation is incomplete: " + "; ".join(errors)
        return status
    status["installed"] = True
    status["update_available"] = status["version"] != UNIDOC_PACK_VERSION
    return status


def _resolve_url() -> str:
    override = _env("PDFTOALL_UNIDOC_PACK_URL")
    url = override or UNIDOC_PACK_URL.strip()
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme == "https":
        if not parsed.netloc:
            raise UnidocPackConfigError("invalid UniDoc pack URL: missing host")
        return url
    if scheme == "file":
        if not override:
            raise UnidocPackConfigError(
                "refusing non-https UniDoc pack URL: file:// is only allowed via PDFTOALL_UNIDOC_PACK_URL "
                "for tests/dev; production downloads must use https"
            )
        return url
    raise UnidocPackConfigError(
        f"refusing unsafe UniDoc pack URL scheme '{scheme or '(none)'}': only https downloads are allowed"
    )


def _resolve_sha256() -> str:
    raw = (_env("PDFTOALL_UNIDOC_PACK_SHA256") or UNIDOC_PACK_SHA256.strip()).lower()
    if not raw:
        raise UnidocPackConfigError(
            "UniDoc pack SHA-256 is not pinned in this build; refusing to download an unverified engine. "
            "Production releases pin UNIDOC_PACK_SHA256; for tests/dev set PDFTOALL_UNIDOC_PACK_SHA256 "
            "to the zip SHA-256."
        )
    if not _SHA256_RE.fullmatch(raw):
        raise UnidocPackConfigError(
            "invalid UniDoc pack SHA-256: expected 64 hexadecimal characters (PDFTOALL_UNIDOC_PACK_SHA256)"
        )
    return raw


def _download(url: str, dest: Path, expected_sha: str, progress: Progress) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "PdfToAll"})
    hasher = hashlib.sha256()
    total = 0
    total_hint = 0
    try:
        with urllib.request.urlopen(request, timeout=UNIDOC_HTTP_TIMEOUT) as response:
            headers = getattr(response, "headers", None)
            content_length = None
            if headers is not None:
                content_length = headers.get("Content-Length") or headers.get("content-length")
            if content_length:
                try:
                    total_hint = int(content_length)
                except (TypeError, ValueError):
                    total_hint = 0
                if total_hint > UNIDOC_PACK_MAX_BYTES:
                    raise UnidocPackError(
                        f"UniDoc pack archive is too large ({total_hint} bytes > {UNIDOC_PACK_MAX_BYTES} bytes)"
                    )
            with open(dest, "wb") as handle:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > UNIDOC_PACK_MAX_BYTES:
                        raise UnidocPackError(
                            f"UniDoc pack archive is too large ({total} bytes > {UNIDOC_PACK_MAX_BYTES} bytes)"
                        )
                    handle.write(chunk)
                    hasher.update(chunk)
                    _emit(progress, "download", downloaded=total, total=total_hint)
    except UnidocPackError:
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UnidocPackError(f"failed to download UniDoc pack: {exc}") from exc
    actual = hasher.hexdigest()
    if actual != expected_sha:
        raise UnidocPackError(f"UniDoc pack SHA-256 mismatch: expected {expected_sha}, got {actual}")
    _emit(progress, "verify", sha256=actual, bytes=total)


def _validate_zip_name(name: str) -> str:
    if not name or "\x00" in name:
        raise UnidocPackError("unsafe empty or NUL entry name in UniDoc pack")
    if "\\" in name:
        raise UnidocPackError(f"unsafe backslash in UniDoc pack entry: {name!r}")
    if name.startswith("/") or _DRIVE_RE.match(name):
        raise UnidocPackError(f"unsafe absolute path in UniDoc pack entry: {name!r}")
    trimmed = name[:-1] if name.endswith("/") else name
    parts = trimmed.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise UnidocPackError(f"unsafe path in UniDoc pack entry: {name!r}")
    return name


def _extract_zip(archive: Path, dest: Path, progress: Progress) -> None:
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise UnidocPackError("UniDoc pack is not a valid zip archive") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > UNIDOC_PACK_MAX_ENTRIES:
            raise UnidocPackError(
                f"UniDoc pack has too many entries ({len(infos)} > {UNIDOC_PACK_MAX_ENTRIES})"
            )
        uncompressed = sum(info.file_size for info in infos)
        if uncompressed > UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES:
            raise UnidocPackError(
                f"UniDoc pack is too large when extracted "
                f"({uncompressed} bytes > {UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES} bytes)"
            )
        validated: list[tuple[zipfile.ZipInfo, str]] = []
        seen: set[str] = set()
        for info in infos:
            name = _validate_zip_name(info.filename)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise UnidocPackError(f"UniDoc pack contains a symbolic link: {name}")
            if info.flag_bits & 0x1:
                raise UnidocPackError(f"UniDoc pack entry is encrypted: {name}")
            if name in seen:
                raise UnidocPackError(f"duplicate entry in UniDoc pack: {name}")
            seen.add(name)
            validated.append((info, name))
        files = {name for _, name in validated if not name.endswith("/")}
        missing = [required for required in REQUIRED_FILES if required not in files]
        if missing:
            raise UnidocPackError("UniDoc pack is missing required files: " + ", ".join(missing))

        dest_root = dest.resolve()
        written = 0
        _emit(progress, "extract", entries=len(validated), uncompressed=uncompressed)
        for info, name in validated:
            target = (dest / name).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise UnidocPackError(f"unsafe path in UniDoc pack: {name!r}")
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zf.open(info) as source, open(target, "wb") as sink:
                    while True:
                        chunk = source.read(64 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES:
                            raise UnidocPackError(
                                f"UniDoc pack is too large when extracted "
                                f"(> {UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES} bytes)"
                            )
                        sink.write(chunk)
            except UnidocPackError:
                raise
            except (zipfile.BadZipFile, RuntimeError, OSError, ValueError) as exc:
                raise UnidocPackError(f"failed to extract UniDoc pack entry {name!r}: {exc}") from exc


def _unique_sibling(parent: Path, prefix: str) -> Path:
    for _ in range(100):
        candidate = parent / f"{prefix}{secrets.token_hex(6)}"
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
    raise UnidocPackError("could not allocate a temporary directory name for UniDoc pack")


def _move_dir(src: Path, dst: Path) -> None:
    os.rename(src, dst)


def _replace_install_dir(staging: Path, target: Path) -> None:
    backup: Path | None = None
    if target.exists() or target.is_symlink():
        backup = _unique_sibling(target.parent, _BACKUP_PREFIX)
        _move_dir(target, backup)
    try:
        _move_dir(staging, target)
    except OSError:
        if backup is not None and (backup.exists() or backup.is_symlink()) and not target.exists():
            with contextlib.suppress(OSError):
                _move_dir(backup, target)
        raise
    if backup is not None:
        if backup.is_dir() and not backup.is_symlink():
            shutil.rmtree(backup, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                backup.unlink()


def install_unidoc_pack(progress: Progress = None) -> dict:
    """Download, verify, safely extract and atomically install the UniDoc pack."""
    _require_windows("installation")
    url = _resolve_url()
    expected_sha = _resolve_sha256()
    target = _validate_install_dir(unidoc_pack_dir())
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise UnidocPackError(f"UniDoc install path is not a directory: {target}")
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=_WORK_PREFIX, dir=str(parent)))
    staging = work_dir / "stage"
    archive = work_dir / "unidoc.zip"
    try:
        staging.mkdir()
        _download(url, archive, expected_sha, progress)
        _extract_zip(archive, staging, progress)
        errors = _layout_errors(staging, verify_hashes=True)
        if errors:
            raise UnidocPackError("UniDoc pack failed validation: " + "; ".join(errors))
        (staging / VERSION_FILE).write_text(f"{UNIDOC_PACK_VERSION}\n", encoding="utf-8")
        _emit(progress, "install", path=str(target))
        try:
            _replace_install_dir(staging, target)
        except OSError as exc:
            raise UnidocPackError(f"failed to replace UniDoc pack at {target}: {exc}") from exc
        status = unidoc_status()
        _emit(progress, "done", **{key: status[key] for key in ("installed", "version", "path")})
        return status
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def remove_unidoc_pack() -> dict:
    """Remove the installed UniDoc pack directory; a missing pack is a no-op."""
    _require_windows("removal")
    raw = unidoc_pack_dir()
    if not _env("PDFTOALL_UNIDOC_DIR") and not raw.exists():
        return unidoc_status()
    target = _validate_install_dir(raw)
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    return unidoc_status()
