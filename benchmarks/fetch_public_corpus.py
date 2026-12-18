#!/usr/bin/env python3
"""Download (or generate) the public PDF corpus listed in public_corpus.json.

Public PDFs are not committed: the manifest pins URLs, sizes and SHA-256 digests,
so any machine can fetch the exact corpus on demand. Scans marked `derived_from`
are rasterized locally from another corpus document with pypdfium2 + reportlab.

    python benchmarks/fetch_public_corpus.py
    python benchmarks/fetch_public_corpus.py --force
    python benchmarks/fetch_public_corpus.py --list
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "benchmarks" / "public_corpus.json"
DEFAULT_OUT = ROOT / "benchmarks" / "public_corpus"
USER_AGENT = "PdfToAll-benchmark/0.1 (+https://github.com/vkust/PdfToAll)"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: Path = MANIFEST) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    documents = data.get("documents")
    if not isinstance(documents, list) or not documents:
        raise ValueError(f"{path}: expected a non-empty 'documents' list")
    return documents


def download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(request, timeout=180) as response, temp.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _rasterize_pages(source: Path, target: Path, max_pages: int) -> None:
    import pypdfium2 as pdfium
    from PIL import ImageOps
    from reportlab.pdfgen import canvas

    pdf = pdfium.PdfDocument(str(source))
    target.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(target))
    c.setTitle(target.stem)
    with tempfile.TemporaryDirectory() as tmp:
        for index in range(min(max_pages, len(pdf))):
            page = pdf[index]
            bitmap = page.render(scale=2.0)
            image = ImageOps.autocontrast(bitmap.to_pil().convert("L"))
            width, height = image.width / 2.0, image.height / 2.0
            c.setPageSize((width, height))
            png = Path(tmp) / f"page-{index}.png"
            image.save(png, optimize=True)
            c.drawImage(str(png), 0, 0, width=width, height=height, preserveAspectRatio=False)
            c.showPage()
    c.save()
    pdf.close()


def fetch(manifest_path: Path, out_dir: Path, force: bool = False) -> list[Path]:
    documents = load_manifest(manifest_path)
    by_id = {doc["id"]: doc for doc in documents}
    fetched: list[Path] = []
    for doc in documents:
        target = out_dir / doc["file"]
        if "url" in doc:
            expected_hash = doc.get("sha256", "").lower()
            if target.exists() and not force:
                if expected_hash and sha256_file(target) != expected_hash:
                    raise ValueError(f"{target}: SHA-256 mismatch; rerun with --force")
                print(f"ok       {doc['file']} ({target.stat().st_size} bytes)")
                fetched.append(target)
                continue
            print(f"download {doc['id']} <- {doc['url']}")
            download(doc["url"], target)
            actual_hash = sha256_file(target)
            if expected_hash and actual_hash != expected_hash:
                target.unlink(missing_ok=True)
                raise ValueError(
                    f"{doc['url']}: SHA-256 mismatch (got {actual_hash}, expected {expected_hash})"
                )
            expected_size = doc.get("bytes")
            if expected_size and target.stat().st_size != expected_size:
                print(f"warning  {doc['id']}: size {target.stat().st_size} != manifest {expected_size}")
            fetched.append(target)
        elif "derived_from" in doc:
            source_doc = by_id.get(doc["derived_from"])
            if source_doc is None:
                raise ValueError(f"{doc['id']}: derived_from={doc['derived_from']} is not in the manifest")
            source = out_dir / source_doc["file"]
            if not source.exists():
                raise FileNotFoundError(f"{doc['id']}: source {source} is missing")
            if force or not target.exists():
                _rasterize_pages(source, target, int(doc.get("rasterize_pages", 1)))
                print(f"generate {doc['file']} <- {source_doc['file']} ({target.stat().st_size} bytes)")
            else:
                print(f"ok       {doc['file']} ({target.stat().st_size} bytes, derived)")
            fetched.append(target)
        else:
            raise ValueError(f"{doc['id']}: either 'url' or 'derived_from' is required")
    return fetched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    manifest = Path(args.manifest)
    if args.list:
        for doc in load_manifest(manifest):
            print(f"{doc['id']:<16} {doc['file']:<20} {', '.join(doc.get('kind', []))}")
        return 0
    fetch(manifest, Path(args.out_dir), force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
