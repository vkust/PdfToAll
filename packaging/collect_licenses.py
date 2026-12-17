#!/usr/bin/env python3
"""Collect third-party license texts of the current runtime environment into one file.

Run from the clean build environment (same packages PyInstaller bundles) so the
file inside release archives matches what actually ships. Deterministically
sorted by distribution name; no timestamps.
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import re
from pathlib import Path

# Build tooling / the project itself (project LICENSE is shipped separately; pip/setuptools
# are not part of the frozen application runtime).
EXCLUDE = {"pip", "setuptools", "wheel", "pdftoall"}
LICENSE_FILE_RE = re.compile(r"(^|/)(LICENSE|LICENCE|COPYING|NOTICE)(\.[^/]+)?$", re.IGNORECASE)


def _license_texts(dist: metadata.Distribution) -> list[str]:
    texts: list[str] = []
    seen: set[str] = set()
    for file in sorted(dist.files or [], key=str):
        name = str(file)
        if not LICENSE_FILE_RE.search(name) or name.lower().endswith((".py", ".pyc", ".pyo")):
            continue
        try:
            text = Path(dist.locate_file(file)).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text and text not in seen:
            seen.add(text)
            texts.append(text)
    if not texts:
        meta = dist.metadata
        fallback = (meta.get("License-Expression") or meta.get("License") or "").strip()
        if fallback and fallback.upper() not in {"UNKNOWN", "NONE"}:
            texts.append(fallback)
    return texts


def collect(distributions: list[metadata.Distribution] | None = None) -> str:
    dists = distributions if distributions is not None else list(metadata.distributions())
    entries: list[tuple[str, str, metadata.Distribution]] = []
    seen: set[str] = set()
    for dist in dists:
        name = (dist.metadata.get("Name") or "").strip() or "unknown"
        key = name.lower()
        if key in EXCLUDE or key in seen:
            continue
        seen.add(key)
        entries.append((key, name, dist))
    entries.sort(key=lambda item: item[0])

    chunks = [
        "THIRD-PARTY SOFTWARE NOTICES",
        "=" * 78,
        "PdfToAll bundles the following third-party Python distributions.",
        "License texts are reproduced from the installed distribution metadata.",
        "",
    ]
    for _key, name, dist in entries:
        meta = dist.metadata
        version = dist.version or "unknown"
        license_expr = (meta.get("License-Expression") or meta.get("License") or "").strip()
        classifiers = [c.split(" :: ")[-1] for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
        home = meta.get("Home-page") or meta.get("Project-URL") or ""
        authors = meta.get("Author") or meta.get("Author-email") or ""
        chunks.append("=" * 78)
        chunks.append(f"{name} {version}")
        if license_expr:
            chunks.append(f"License: {license_expr}")
        if classifiers:
            chunks.append(f"License classifiers: {', '.join(classifiers)}")
        if authors:
            chunks.append(f"Author: {authors}")
        if home:
            chunks.append(f"Source: {home}")
        chunks.append("-" * 78)
        texts = _license_texts(dist)
        if texts:
            chunks.extend(texts)
        else:
            chunks.append("(No license file or metadata text was found in this distribution.)")
        chunks.append("")
    return "\n".join(chunks).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="path to write THIRD_PARTY_LICENSES.txt")
    args = parser.parse_args(argv)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(collect(), encoding="utf-8")
    print(f"wrote {output} ({output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
