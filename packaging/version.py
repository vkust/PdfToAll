#!/usr/bin/env python3
"""Single source of truth for the project version.

Canonical version lives in src/pdftoall/__init__.py (`__version__`).
pyproject.toml reads it dynamically, Tauri's tauri.conf.json omits `version`
(Tauri falls back to Cargo.toml), and the man page carries no version.
`--write` syncs Cargo.toml from the canonical value; `--check` validates all
places (and an optional --tag expected value).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "src" / "pdftoall" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
CARGO = ROOT / "desktop" / "src-tauri" / "Cargo.toml"
CARGO_LOCK = ROOT / "desktop" / "src-tauri" / "Cargo.lock"
TAURI_CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
MANPAGE = ROOT / "packaging" / "pdftoall.1"
PACKAGE_JSON = ROOT / "desktop" / "package.json"


def canonical_version() -> str:
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', INIT.read_text(encoding="utf-8"), re.MULTILINE)
    if not match:
        raise SystemExit(f"cannot find __version__ in {INIT}")
    return match.group(1)


def cargo_version() -> str | None:
    match = re.search(r'(?ms)^\[package\]\s*$.*?^version\s*=\s*"([^"]+)"', CARGO.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def cargo_lock_version() -> str | None:
    if not CARGO_LOCK.exists():
        return None
    match = re.search(
        r'(?ms)^name = "pdftoall-desktop"\s*$.*?^version = "([^"]+)"',
        CARGO_LOCK.read_text(encoding="utf-8"),
    )
    return match.group(1) if match else None


def write_cargo(version: str) -> None:
    text = CARGO.read_text(encoding="utf-8")
    new, count = re.subn(
        r'(?ms)(^\[package\]\s*$.*?^version\s*=\s*")[^"]+(")',
        rf"\g<1>{version}\g<2>",
        text,
        count=1,
    )
    if count != 1:
        raise SystemExit(f"cannot find [package] version in {CARGO}")
    CARGO.write_text(new, encoding="utf-8")
    if CARGO_LOCK.exists():
        lock_text = CARGO_LOCK.read_text(encoding="utf-8")
        lock_new, lock_count = re.subn(
            r'(?ms)(^name = "pdftoall-desktop"\s*$.*?^version = ")[^"]+(")',
            rf"\g<1>{version}\g<2>",
            lock_text,
            count=1,
        )
        if lock_count == 1:
            CARGO_LOCK.write_text(lock_new, encoding="utf-8")


def check(expected: str | None = None) -> list[str]:
    version = canonical_version()
    errors: list[str] = []
    if expected and version != expected.lstrip("v"):
        errors.append(f"tag/expected version '{expected}' != canonical '{version}'")
    if cargo_version() != version:
        errors.append(f"Cargo.toml version '{cargo_version()}' != canonical '{version}'")
    if cargo_lock_version() is not None and cargo_lock_version() != version:
        errors.append(f"Cargo.lock pdftoall-desktop version '{cargo_lock_version()}' != canonical '{version}'")
    pyproject = PYPROJECT.read_text(encoding="utf-8")
    project_block = pyproject.split("[project]", 1)[1].split("\n[", 1)[0] if "[project]" in pyproject else ""
    if re.search(r'^version\s*=', project_block, re.MULTILINE):
        errors.append("pyproject.toml must not contain a static [project] version (use dynamic ['version'])")
    if "dynamic" not in project_block or '"version"' not in project_block:
        errors.append('pyproject.toml must declare dynamic = ["version"]')
    if 'version = {attr = "pdftoall.__version__"}' not in pyproject:
        errors.append('pyproject.toml must point [tool.setuptools.dynamic] version to pdftoall.__version__')
    try:
        tauri_conf = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
        if "version" in tauri_conf:
            errors.append("tauri.conf.json must not contain version (Tauri falls back to Cargo.toml)")
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"cannot read tauri.conf.json: {exc}")
    manpage = MANPAGE.read_text(encoding="utf-8")
    if re.search(r"pdftoall\s+\d+\.\d+", manpage):
        errors.append("packaging/pdftoall.1 must not duplicate the version")
    try:
        pkg = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
        if "version" in pkg:
            errors.append("desktop/package.json must not duplicate the version")
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"cannot read desktop/package.json: {exc}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify all metadata against canonical __version__")
    parser.add_argument("--write", action="store_true", help="sync Cargo.toml from canonical __version__")
    parser.add_argument("--tag", default=None, help="expected version (tag without leading v) for --check")
    args = parser.parse_args(argv)
    version = canonical_version()
    if args.write:
        write_cargo(version)
        print(f"synced Cargo.toml to {version}")
    if args.check or not args.write:
        errors = check(args.tag)
        if errors:
            for error in errors:
                print(f"version error: {error}", file=sys.stderr)
            return 1
        print(f"version ok: {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
