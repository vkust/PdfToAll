"""UniDoc engine pack installer: status, download/verify, safe extraction, atomic replace, remove."""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from pathlib import Path

import pytest

from pdftoall import unidoc_pack as pack

ENGINE = "unidoc-engine.exe"
BASE_FILES = {
    ENGINE: b"MZ stub unidoc engine",
    "onnxruntime.dll": b"ort runtime dll",
    "onnxruntime_providers_shared.dll": b"ort provider dll",
    "pdfium.dll": b"pdfium dll",
    "models/manifest.json": b'{"version": 1, "models": []}',
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_zip(
    path: Path,
    extra: dict[str, bytes] | None = None,
    *,
    omit: tuple[str, ...] = (),
    symlink: str | None = None,
) -> Path:
    entries = {name: data for name, data in BASE_FILES.items() if name not in omit}
    if extra:
        entries.update(extra)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = 0o120777 << 16
            zf.writestr(info, ENGINE)
    return path


def _set_env(monkeypatch, tmp_path, zip_path: Path, *, sha: str | None = None):
    install_dir = tmp_path / "installed" / "unidoc"
    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", zip_path.resolve().as_uri())
    monkeypatch.setenv(
        "PDFTOALL_UNIDOC_PACK_SHA256",
        _sha256(zip_path) if sha is None else sha,
    )
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(install_dir))
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    return install_dir


def _leftovers(parent: Path) -> list[str]:
    if not parent.is_dir():
        return []
    return [p.name for p in parent.iterdir() if p.name.startswith(".unidoc-")]


def _fake_response(payload: bytes, headers: dict[str, str] | None = None, chunk_size: int = 64):
    class Response:
        status = 200

        def __init__(self):
            self.offset = 0
            self.headers = dict(headers or {})

        def read(self, size: int = -1) -> bytes:
            if self.offset >= len(payload):
                return b""
            limit = chunk_size if size is None or size < 0 else min(size, chunk_size)
            chunk = payload[self.offset:self.offset + limit]
            self.offset += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return Response()


def test_constants_and_default_status(monkeypatch, tmp_path):
    assert pack.UNIDOC_PACK_VERSION == "0.2.0"
    assert pack.UNIDOC_PACK_URL == (
        "https://github.com/vkust/unidoc-engine/releases/download/v0.2.0/"
        "unidoc-engine-0.2.0-windows-x64.zip"
    )
    assert pack.UNIDOC_PACK_SHA256 == (
        "b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50"
    )
    assert len(pack.UNIDOC_PACK_SHA256) == 64 and all(
        c in "0123456789abcdef" for c in pack.UNIDOC_PACK_SHA256
    )
    assert pack.UNIDOC_PACK_MAX_BYTES == 104_857_600

    monkeypatch.delenv("PDFTOALL_UNIDOC_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    if os.name == "nt":
        local = tmp_path / "local-app-data"
        monkeypatch.setenv("LOCALAPPDATA", str(local))
        assert pack.unidoc_pack_dir() == local / "PdfToAll" / "unidoc"
    else:
        assert pack.unidoc_pack_dir() == Path.home() / ".local" / "share" / "pdftoall" / "unidoc"

    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(tmp_path / "absent" / "unidoc"))
    monkeypatch.delenv("PDFTOALL_UNIDOC_PACK_SHA256", raising=False)
    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    status = pack.unidoc_status()
    assert status == {
        "installed": False,
        "version": None,
        "expected_version": "0.2.0",
        "update_available": False,
        "path": str(tmp_path / "absent" / "unidoc"),
        "engine_path": None,
        "error": None,
        "supported": True,
        "install_available": True,
    }
    assert pack.unidoc_engine_path() is None


def test_install_happy_path_progress_and_status(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    events: list[dict] = []

    status = pack.install_unidoc_pack(progress=events.append)

    assert status["installed"] is True
    assert status["version"] == "0.2.0"
    assert status["expected_version"] == "0.2.0"
    assert status["update_available"] is False
    assert status["engine_path"] == str(install_dir / ENGINE)
    assert status["error"] is None
    assert status["path"] == str(install_dir)
    assert (install_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.2.0"
    for name in BASE_FILES:
        assert (install_dir / name).is_file(), name
    assert pack.unidoc_engine_path() == str(install_dir / ENGINE)
    assert pack.unidoc_status()["installed"] is True

    stages = [event["stage"] for event in events]
    assert stages[0] == "download" and "verify" in stages and "extract" in stages
    assert "install" in stages and stages[-1] == "done"
    assert any(event.get("downloaded") == zip_path.stat().st_size for event in events if event["stage"] == "download")
    assert _leftovers(install_dir.parent) == []


def test_status_update_available_and_incomplete(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    pack.install_unidoc_pack()

    (install_dir / "VERSION").write_text("0.1.9\n", encoding="utf-8")
    status = pack.unidoc_status()
    assert status["installed"] is True
    assert status["version"] == "0.1.9"
    assert status["update_available"] is True

    (install_dir / "pdfium.dll").unlink()
    status = pack.unidoc_status()
    assert status["installed"] is False
    assert status["update_available"] is False
    assert "pdfium.dll" in status["error"]
    assert status["engine_path"] == str(install_dir / ENGINE)
    # The engine binary resolver still sees the exe file itself.
    assert pack.unidoc_engine_path() == str(install_dir / ENGINE)


def test_install_sha_mismatch_keeps_existing(monkeypatch, tmp_path):
    first = _write_zip(tmp_path / "first.zip")
    install_dir = _set_env(monkeypatch, tmp_path, first)
    pack.install_unidoc_pack()
    marker = install_dir / "marker.txt"
    marker.write_text("old pack", encoding="utf-8")

    second = _write_zip(tmp_path / "second.zip", {"new.txt": b"new"})
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", second.resolve().as_uri())
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "0" * 64)
    with pytest.raises(pack.UnidocPackError, match="SHA-256 mismatch"):
        pack.install_unidoc_pack()

    assert marker.read_text(encoding="utf-8") == "old pack"
    assert not (install_dir / "new.txt").exists()
    assert (install_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.2.0"
    assert _leftovers(install_dir.parent) == []
    assert pack.unidoc_status()["installed"] is True


def test_install_unpinned_sha_refuses_before_network(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    monkeypatch.delenv("PDFTOALL_UNIDOC_PACK_SHA256", raising=False)
    monkeypatch.setattr(pack, "UNIDOC_PACK_SHA256", "")

    def forbidden(*args, **kwargs):
        raise AssertionError("network must not be touched without a pinned SHA-256")

    monkeypatch.setattr(pack.urllib.request, "urlopen", forbidden)
    with pytest.raises(pack.UnidocPackConfigError, match="SHA-256") as excinfo:
        pack.install_unidoc_pack()
    assert isinstance(excinfo.value, RuntimeError)
    assert not install_dir.exists()

    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "not-a-sha")
    with pytest.raises(pack.UnidocPackConfigError, match="64"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()


def test_install_url_policy_refuses_insecure_and_default_file(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    monkeypatch.setattr(pack.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")))

    for bad in (
        "http://example.invalid/pack.zip",
        "ftp://example.invalid/pack.zip",
        "https://",
        "javascript:alert(1)",
    ):
        monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", bad)
        with pytest.raises(pack.UnidocPackConfigError, match=r"https|file|host"):
            pack.install_unidoc_pack()
    assert not install_dir.exists()

    # A file:// URL patched into the default constant (no env override) is refused.
    monkeypatch.delenv("PDFTOALL_UNIDOC_PACK_URL", raising=False)
    monkeypatch.setattr(pack, "UNIDOC_PACK_URL", zip_path.resolve().as_uri())
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", _sha256(zip_path))
    with pytest.raises(pack.UnidocPackConfigError, match=r"https|file"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()


def test_install_size_and_zip_limits(monkeypatch, tmp_path):
    real_urlopen = pack.urllib.request.urlopen
    zip_path = _write_zip(tmp_path / "pack.zip")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)

    # Compressed archive size cap (file:// response, Content-Length and/or streamed size).
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_BYTES", 100)
    with pytest.raises(pack.UnidocPackError, match="too large"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()
    assert _leftovers(install_dir.parent) == []

    # Content-Length above the cap is rejected before reading the body.
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_BYTES", 100)
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", "https://example.invalid/pack.zip")
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "a" * 64)
    resp = _fake_response(b"x" * 500, {"Content-Length": "500"})
    monkeypatch.setattr(pack.urllib.request, "urlopen", lambda *a, **k: resp)
    with pytest.raises(pack.UnidocPackError, match="too large"):
        pack.install_unidoc_pack()
    assert resp.offset == 0
    assert not install_dir.exists()

    # Streaming cap without Content-Length.
    resp = _fake_response(b"x" * 500, {}, chunk_size=60)
    monkeypatch.setattr(pack.urllib.request, "urlopen", lambda *a, **k: resp)
    with pytest.raises(pack.UnidocPackError, match="too large"):
        pack.install_unidoc_pack()
    assert resp.offset > 100
    assert not install_dir.exists()

    # Uncompressed total cap.
    monkeypatch.setattr(pack.urllib.request, "urlopen", real_urlopen)
    _set_env(monkeypatch, tmp_path, zip_path)
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_BYTES", 104_857_600)
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES", 50)
    with pytest.raises(pack.UnidocPackError, match="too large"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()

    # Entry count cap.
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_UNCOMPRESSED_BYTES", 3 * 104_857_600)
    monkeypatch.setattr(pack, "UNIDOC_PACK_MAX_ENTRIES", 3)
    with pytest.raises(pack.UnidocPackError, match="too many entries"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()
    assert _leftovers(install_dir.parent) == []


@pytest.mark.parametrize(
    "bad_name",
    [
        "../evil.txt",
        "models/../../evil.txt",
        "/abs.txt",
        "C:/drive.txt",
        "models/./dotted.txt",
        "models//double.txt",
    ],
)
def test_install_rejects_unsafe_zip_names(monkeypatch, tmp_path, bad_name):
    zip_path = _write_zip(tmp_path / "pack.zip", {bad_name: b"evil"})
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match=r"unsafe|UniDoc pack"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()
    assert not (tmp_path / "evil.txt").exists()
    assert _leftovers(install_dir.parent) == []


def test_install_rejects_zip_symlink_entries(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip", symlink="link")
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match="symbolic link"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()


def test_validate_zip_name_rejects_backslashes_nul_and_empty():
    for bad in ("models\\evil.txt", "", "bad\x00name", "\\evil.txt"):
        with pytest.raises(pack.UnidocPackError):
            pack._validate_zip_name(bad)
    assert pack._validate_zip_name("models/det.onnx") == "models/det.onnx"
    assert pack._validate_zip_name("models/") == "models/"


def test_install_rejects_missing_required_files_and_bad_manifests(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip", omit=("pdfium.dll",))
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match=r"pdfium\.dll"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()

    zip_path = _write_zip(tmp_path / "pack2.zip", omit=("models/manifest.json",))
    _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match=r"models/manifest\.json"):
        pack.install_unidoc_pack()

    # Manifest lists a model that is missing from the archive.
    zip_path = _write_zip(
        tmp_path / "pack3.zip",
        {"models/manifest.json": json.dumps({"version": 1, "models": [{"file": "det.onnx"}]}).encode()},
    )
    _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match=r"models/det\.onnx"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()

    # Manifest lists a file with mismatched size/SHA-256.
    model = b"onnx-model-bytes"
    manifest = {
        "version": 1,
        "models": [{
            "name": "det",
            "file": "det.onnx",
            "sha256": "0" * 64,
            "bytes": len(model),
        }],
    }
    zip_path = _write_zip(
        tmp_path / "pack4.zip",
        {
            "models/manifest.json": json.dumps(manifest).encode(),
            "models/det.onnx": model,
        },
    )
    _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match="mismatch"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()

    # Valid manifest with a listed model installs.
    manifest["models"][0]["sha256"] = hashlib.sha256(model).hexdigest()
    zip_path = _write_zip(
        tmp_path / "pack5.zip",
        {
            "models/manifest.json": json.dumps(manifest).encode(),
            "models/det.onnx": model,
        },
    )
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    status = pack.install_unidoc_pack()
    assert status["installed"] is True
    assert (install_dir / "models" / "det.onnx").read_bytes() == model


def test_install_rejects_unsafe_model_path_in_manifest(monkeypatch, tmp_path):
    manifest = {"version": 1, "models": [{"file": "../outside.bin"}]}
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {"models/manifest.json": json.dumps(manifest).encode()},
    )
    install_dir = _set_env(monkeypatch, tmp_path, zip_path)
    with pytest.raises(pack.UnidocPackError, match=r"unsafe model path|unsafe"):
        pack.install_unidoc_pack()
    assert not install_dir.exists()


def test_install_replaces_existing_pack_atomically_and_restores_on_failure(monkeypatch, tmp_path):
    first = _write_zip(tmp_path / "first.zip", {"old.txt": b"old"})
    install_dir = _set_env(monkeypatch, tmp_path, first)
    pack.install_unidoc_pack()
    assert (install_dir / "old.txt").exists()

    second = _write_zip(tmp_path / "second.zip", {"new.txt": b"new"})
    _set_env(monkeypatch, tmp_path, second)
    status = pack.install_unidoc_pack()
    assert status["installed"] is True
    assert (install_dir / "new.txt").read_bytes() == b"new"
    assert not (install_dir / "old.txt").exists()
    assert _leftovers(install_dir.parent) == []

    # Simulate a rename failure after the existing pack was moved aside; it must be restored.
    marker = install_dir / "keep.txt"
    marker.write_text("keep me", encoding="utf-8")
    third = _write_zip(tmp_path / "third.zip", {"third.txt": b"third"})
    _set_env(monkeypatch, tmp_path, third)
    real_move = pack._move_dir
    calls = {"n": 0}

    def flaky_move(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated rename failure")
        return real_move(src, dst)

    monkeypatch.setattr(pack, "_move_dir", flaky_move)
    with pytest.raises(pack.UnidocPackError, match="failed to replace"):
        pack.install_unidoc_pack()

    assert marker.read_text(encoding="utf-8") == "keep me"
    assert not (install_dir / "third.txt").exists()
    assert (install_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.2.0"
    assert _leftovers(install_dir.parent) == []


def test_remove_unidoc_pack_idempotent_and_safe(monkeypatch, tmp_path):
    install_dir = tmp_path / "installed" / "unidoc"
    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(install_dir))
    monkeypatch.delenv("PDFTOALL_UNIDOC_PACK_SHA256", raising=False)
    # Removing an absent pack is a no-op.
    status = pack.remove_unidoc_pack()
    assert status["installed"] is False
    assert status["path"] == str(install_dir)

    zip_path = _write_zip(tmp_path / "pack.zip")
    _set_env(monkeypatch, tmp_path, zip_path)
    pack.install_unidoc_pack()
    status = pack.remove_unidoc_pack()
    assert status["installed"] is False
    assert status["engine_path"] is None
    assert not install_dir.exists()
    assert pack.remove_unidoc_pack()["installed"] is False

    def forbidden_rmtree(*args, **kwargs):
        raise AssertionError("rmtree must not be called for unsafe paths")

    monkeypatch.setattr(pack.shutil, "rmtree", forbidden_rmtree)
    for unsafe in (tmp_path.anchor, str(Path.home())):
        monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", unsafe)
        with pytest.raises(pack.UnidocPackError, match=r"unsafe|home"):
            pack.remove_unidoc_pack()


def test_install_streams_https_download_and_verifies_sha(monkeypatch, tmp_path):
    zip_path = _write_zip(tmp_path / "pack.zip")
    payload = zip_path.read_bytes()
    install_dir = tmp_path / "installed" / "unidoc"
    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_URL", "https://example.invalid/unidoc.zip")
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", hashlib.sha256(payload).hexdigest())
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(install_dir))
    monkeypatch.delenv("UNIDOC_ENGINE_BIN", raising=False)
    seen = {}

    def fake_urlopen(request, timeout=None):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        return _fake_response(payload, {"Content-Length": str(len(payload))}, chunk_size=128)

    monkeypatch.setattr(pack.urllib.request, "urlopen", fake_urlopen)
    events: list[dict] = []
    status = pack.install_unidoc_pack(progress=events.append)
    assert status["installed"] is True
    assert seen["url"] == "https://example.invalid/unidoc.zip"
    assert seen["timeout"] and seen["timeout"] > 0
    download_events = [event for event in events if event["stage"] == "download"]
    assert len(download_events) > 1
    assert download_events[-1]["downloaded"] == len(payload)
    assert any(event["stage"] == "verify" and event["sha256"] == hashlib.sha256(payload).hexdigest() for event in events)
    assert _leftovers(install_dir.parent) == []


def test_non_windows_status_and_actions_are_unsupported(monkeypatch, tmp_path):
    install_dir = tmp_path / "installed" / "unidoc"
    monkeypatch.setattr(pack, "_is_windows", lambda: False)
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(install_dir))
    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "a" * 64)
    status = pack.unidoc_status()
    assert status["installed"] is False
    assert status["supported"] is False
    assert status["install_available"] is False
    assert "Windows only" in status["error"]

    monkeypatch.setattr(pack.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")))
    with pytest.raises(pack.UnidocPackError, match="Windows only"):
        pack.install_unidoc_pack()
    with pytest.raises(pack.UnidocPackError, match="Windows only"):
        pack.remove_unidoc_pack()
    assert not install_dir.exists()


def test_status_install_available_follows_pinned_sha(monkeypatch, tmp_path):
    monkeypatch.setattr(pack, "_is_windows", lambda: True)
    monkeypatch.setenv("PDFTOALL_UNIDOC_DIR", str(tmp_path / "absent"))
    monkeypatch.delenv("PDFTOALL_UNIDOC_PACK_SHA256", raising=False)
    status = pack.unidoc_status()
    assert status["supported"] is True and status["install_available"] is True

    monkeypatch.setattr(pack, "UNIDOC_PACK_SHA256", "")
    status = pack.unidoc_status()
    assert status["supported"] is True and status["install_available"] is False

    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "a" * 64)
    assert pack.unidoc_status()["install_available"] is True

    monkeypatch.setenv("PDFTOALL_UNIDOC_PACK_SHA256", "not-a-sha")
    assert pack.unidoc_status()["install_available"] is False


def test_nsis_uninstall_hook_removes_engine_and_unidoc_packs():
    root = Path(__file__).resolve().parent.parent
    hook = (root / "desktop/src-tauri/installer-hooks.nsh").read_text(encoding="utf-8")
    assert "!macro NSIS_HOOK_PREUNINSTALL" in hook
    assert "!macroend" in hook
    assert 'RMDir /r "$LOCALAPPDATA\\PdfToAll\\engines"' in hook
    assert 'RMDir /r "$LOCALAPPDATA\\PdfToAll\\unidoc"' in hook
    conf = (root / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8")
    assert '"installerHooks": "installer-hooks.nsh"' in conf
