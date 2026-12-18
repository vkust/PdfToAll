# PdfToAll

[![ci](https://github.com/vkust/PdfToAll/actions/workflows/ci.yml/badge.svg)](https://github.com/vkust/PdfToAll/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

PDF → **DOCX · XLSX · PPTX**, converted **on your machine**. No uploads, no accounts, no per-file limits.

*Русская версия: [README.md](README.md)*

The project exists because the PDF-to-Office space is either closed (Adobe, ABBYY, Wondershare) or
cloud-only (Smallpdf, iLovePDF, ConvertAPI) — and cloud means your contracts, medical records and
financial statements leave your laptop. Even the strongest open-source PDF app, Stirling-PDF, is a
server product: your document still travels.

**Status:** v0.1.21 — the native conversion pipeline works end to end and is covered by tests; XLSX numbers,
PPTX geometry, lists, headers/footers and broken-PDF errors are fixed. Neural adapters (docling, marker) now
preserve geometry, headings, lists and tables; docling uses EasyOCR for Russian/English, and `--engine auto`
routes via `detect()`. The CLI supports batch mode (files/directories) and `pdftoall serve` (the local API is included in Windows/Linux
builds); the API has background jobs with progress and cancellation. Added a Tauri 2 desktop shell (`desktop/`):
drag & drop, batch queue, PDF/DOCX/XLSX/PPTX preview, NSIS and MSI installers; the API sidecar is bundled and
started/stopped automatically by the app. Packages include `THIRD_PARTY_LICENSES.txt` and `LICENSE`; the version
comes from one source (`packaging/version.py`).

```bash
# text-based PDF, no models, ~50 ms/page
pip install -e .[dev]
pdftoall convert report.pdf -o out/            # -> report.docx, report.pptx, report.xlsx
pdftoall convert scan.pdf -e auto -o out/      # native for digital PDFs, neural for scans (if installed)
pdftoall convert a.pdf b.pdf folder/ -o out/ --progress  # batch mode (directories recursively)
pdftoall serve --port 8765                     # local API for the desktop shell
pdftoall info report.pdf                       # scanned? how many tables? which engine?
pdftoall engines                               # what is installed
```

## Install from releases

Prebuilt artifacts live in [Releases](https://github.com/vkust/PdfToAll/releases); the binary is
self-contained, no Python required.

```bash
# Debian / Ubuntu
sudo dpkg -i pdftoall_0.1.21_amd64.deb

# Fedora / RHEL / openSUSE
sudo rpm -i pdftoall-0.1.21-1.x86_64.rpm

# any Linux without a package manager
tar -xzf pdftoall-0.1.21-linux-x86_64.tar.gz && ./pdftoall/pdftoall --version
```

Windows: unzip `pdftoall-0.1.21-windows-x64.zip` and run `pdftoall.exe` — no installation step (includes
`pdftoall.exe serve` for the local API and `THIRD_PARTY_LICENSES.txt`). Desktop shell: `PdfToAll_0.1.21_x64-setup.exe`
(NSIS) and `PdfToAll_0.1.21_x64_en-US.msi` are self-contained — the API sidecar (`pdftoall-api.exe`) is bundled and
started by the app when port 8765 is free; an external API (`pdftoall serve --port 8765` or
`uvicorn pdftoall.api:app --port 8765`) is also supported.
Builds are not code-signed yet: expect a SmartScreen prompt and an rpm GPG warning.
Checksums are published as `SHA256SUMS.txt` next to the files.

Size: Linux packages `~62–63 MB`, Windows zip `~47 MB`, desktop installers (with API sidecar) NSIS `~48.5 MB` / MSI `~49.7 MB`.
Includes the native engine (pdfplumber), local API (`pdftoall serve`), `THIRD_PARTY_LICENSES.txt` and `LICENSE`;
docling/marker are installed separately and are not part of the package.

## What it actually does

| Output | What you get |
|---|---|
| DOCX | Real Word styles (`Heading 1..4`, `List Bullet`), editable paragraphs, native tables; page size/orientation and margins follow the PDF, native keeps fonts/sizes, and images/tables use bbox-derived alignment and proportional sizes |
| PPTX | One slide per PDF page, **geometry preserved** (blocks keep their relative position), native editable tables |
| XLSX | One worksheet per detected table, header row styled, numbers stored as numbers, plus an index sheet |

Raster images are extracted by native and docling, and native also renders clusters of vector graphics
(charts, diagrams) to PNG; all are placed into DOCX/PPTX (XLSX gets an index note).
Not yet: pixel-faithful DOCX layout (it remains flow-based/editable: absolute coordinates and complex
multi-column layouts are not 1:1), font matching for docling/marker where the PDF font is not exposed by the
model; marker returns text only. For "looks exactly like the PDF", there is an experimental LibreOffice bridge
(`--libreoffice`) — it trades editability for fidelity and depends on the LibreOffice build, see `docs/libreoffice.md`.

## Architecture

```
PDF ──▶ Engine ────▶ Document model ────▶ Renderers ────▶ .docx / .pptx / .xlsx
        (native |    (Page, Block,      (python-docx,
         docling |    Table; MIT-clean)   python-pptx,
         marker)                          openpyxl)
```

The model is the product's contract: any engine that produces `Document` automatically gets all three
renderers, and any new renderer works with every engine. Engines are swappable per file — a clean
born-digital PDF goes through the native path in milliseconds, a scanned contract goes through
docling/marker OCR.

```
src/pdftoall/
  model.py        Document/Page/Block/Table — the intermediate representation
  ingest.py       native engine: pdfplumber -> model (lines, blocks, headings, bullets, tables)
  engines.py      registry + docling/marker adapters + LibreOffice detection
  convert.py      one-call facade + LibreOffice fallback path
  render/         docx.py, pptx.py, xlsx.py
  api.py          local FastAPI service (127.0.0.1) — the bridge for a Tauri/Electron UI
  cli.py          `pdftoall` command
```

## Engines

| Engine | Install | License | Use when |
|---|---|---|---|
| native | included | MIT | born-digital PDFs, simple layout, speed matters |
| docling | `.[docling]` | MIT | multi-column, complex tables, OCR (EasyOCR, default languages `ru,en`; override with `PDFTOALL_OCR_LANG`) |
| marker | `.[marker]` | Apache-2.0 code / OpenRAIL-M weights | degraded scans, highest accuracy; runs on CPU |
| `--engine auto` | — | — | `detect()` picks native for digital PDFs and docling/marker for scans |
| LibreOffice | LibreOffice (`soffice`) and/or apt + unoserver | MPL-2.0 | **experimental** (own CI job): layout-preserving path, `--libreoffice` — see `docs/libreoffice.md` |

Deliberately **not** used: PyMuPDF (AGPL-3.0) — see `docs/licensing.md` before adding it.

## API (for the desktop shell)

```bash
pdftoall serve --port 8765
# single file: synchronous /convert (runs off the event loop, temp dir cleaned after response)
curl -F file=@report.pdf -F formats=docx,pptx http://127.0.0.1:8765/convert -o out.zip
# jobs: batch upload, progress, cancel and zip result
curl -F files=@a.pdf -F files=@b.pdf -F formats=docx,pptx http://127.0.0.1:8765/jobs
curl http://127.0.0.1:8765/jobs                     # list jobs
curl http://127.0.0.1:8765/jobs/<id>                # status: progress, stage, status, download_url
curl -X POST http://127.0.0.1:8765/jobs/<id>/cancel
curl http://127.0.0.1:8765/jobs/<id>/result -o out.zip
curl -X DELETE http://127.0.0.1:8765/jobs/<id>      # delete job and its temp files
```

Jobs are process-local in memory: run the local service with one worker (uvicorn default).
Cancellation is cooperative — checked between parse/render stages and between batch files.

## Desktop shell (Tauri 2)

![PdfToAll Desktop](docs/desktop.png)

`desktop/` contains a Tauri 2 window with a static offline frontend (`desktop/web`): PDF drag & drop, batch queue,
format/engine selection, progress/cancel via `/jobs`, source PDF preview (pdf.js) and result preview
(DOCX — docx-preview, XLSX — SheetJS, PPTX — extracted slide text), saving via the native Windows dialog.
The lightweight installer (~48 MB) bundles only `native`; for scans/OCR the sidebar has an **engine pack** install
button (`docling` + `marker` + models, ~1.2 GB, one-time internet download): the pack is extracted to
`%LOCALAPPDATA%\PdfToAll\engines\pack`, the API restarts with the pack's embedded Python and works offline afterwards.
A "Remove OCR engines" button frees ~2 GB and switches the API back to `native`; the NSIS uninstaller also removes
`engines`. `auto` is the default, unavailable engines are disabled, and selecting `native` on a scan warns that pages
will become images without OCR.

```bash
cd desktop
npm install
npm run build     # NSIS + MSI in desktop/src-tauri/target/release/bundle/
```

Requirements (Rust, WebView2, running API) are in `desktop/README.md`.

## Benchmarks

- `docs/benchmark.md` — reproducible synthetic corpus (7 PDFs with expected text/tables): text F1,
  word order, table recall and engine timings.
- `docs/public_benchmark.md` — real public PDFs (`benchmarks/public_corpus.json`: arXiv papers,
  IRS Form W-9, UN documents in English and Russian, derived Russian scan). PDFs are not committed:
  `python benchmarks/fetch_public_corpus.py` downloads and verifies SHA-256, then
  `python benchmarks/run_public_benchmark.py` builds the native/docling/marker and auto-routing report.
  Add `--engines native,libreoffice` for the LibreOffice comparison (requires `unoconvert`).
- `docs/ocr_benchmark.md` — OCR quality on derived UDHR scans in four languages (en/ru/fr/es):
  `benchmarks/ocr_corpus.json`, per-document OCR language (`ocr_lang` → `PDFTOALL_OCR_LANG` for docling),
  native/docling/marker comparison by text F1 and word order.
- `docs/dirty_scan_benchmark.md` — OCR on degraded UDHR scans (skew, blur, noise, JPEG artifacts):
  `benchmarks/dirty_corpus.json` and `degrade` options in `fetch_public_corpus.py`.
- `docs/libreoffice_benchmark.md` — native vs LibreOffice comparison on the public corpus:
  `benchmarks/libreoffice_results.json`; the bridge uses `unoconvert` or direct `soffice --headless --infilter`.
- `docs/stirling_benchmark.md` — native vs Stirling-PDF (API `/api/v1/convert/pdf/word`) on the public corpus:
  `benchmarks/stirling_results.json`; run with `--engines native,stirling` (`STIRLING_URL`).
- `docs/real_scan_benchmark.md` — OCR on real public scans from Wikimedia Commons (public domain):
  `benchmarks/real_scan_corpus.json`, with no synthetic degradation and no reference transcription (chars/time).
- `docs/camera_scan_benchmark.md` — camera-degraded UDHR scans en/ru/fr/es with perspective and shadows:
  `benchmarks/camera_corpus.json`, `perspective`/`shadow` options in `fetch_public_corpus.py`.
- `docs/handwriting_benchmark.md` — handwritten Gettysburg Address (Bliss copy, Wikimedia Commons, public domain)
  with reference transcription (`benchmarks/handwriting_corpus.json`, `benchmarks/gettysburg_address.txt`).

## Disk footprint

Measured on this repo's test machine (`docs/footprint.md` has the breakdown):

- code, tests and vendored UI libraries (pdf.js/docx-preview/SheetJS): **~10 MB**
- `pip install -e .[dev]`: **172 MB** (venv, incl. FastAPI)
- LibreOffice bridge: **186 MB download / ~765 MB installed**
- + docling: **~2 GB** (torch 539 MB + models 530 MB)
- + marker: **~3–4 GB**
- desktop shell (Tauri + Rust toolchain): **~2.5 GB** build-only

Shipping a desktop build: budget **~1.5 GB installer** with the LibreOffice bridge, **~2.5–3 GB** with
docling bundled, **~150 MB** for the native-only build.

## Roadmap

- [x] native engine + three renderers + CLI + local API + tests
- [x] `--engine auto`: `detect()` selects native / docling (2+ columns) / marker (scans)
- [x] quality/speed benchmark on a reproducible corpus (`benchmarks/corpus`, `docs/benchmark.md`)
- [x] Tauri 2 desktop shell (drag & drop, batch mode, previews, NSIS/MSI)
- [x] raster image extraction and placement (native/docling → DOCX/PPTX)
- [x] vector graphics: native renders clusters of vector objects (charts/diagrams) to PNG → DOCX/PPTX
- [x] public PDF corpus (`benchmarks/public_corpus.json`, fetcher, `docs/public_benchmark.md`)
- [x] extended auto-routing rules based on the public corpus (vertical-gutter column detector)
- [x] LibreOffice comparison on the public corpus (`docs/libreoffice_benchmark.md`, direct `soffice --infilter` fallback)
- [x] Stirling-PDF comparison on the public corpus (`docs/stirling_benchmark.md`, API `/api/v1/convert/pdf/word`)
- [x] API sidecar inside the Tauri installer (the app starts `pdftoall-api.exe serve` and stops it on exit)
- [x] OCR engine pack (docling + marker + models) installable from the app, offline afterwards
- [x] OCR quality across languages and scan types (en/ru/fr/es, `docs/ocr_benchmark.md`)
- [x] degraded scans: skew/noise/JPEG en/ru/fr/es (`docs/dirty_scan_benchmark.md`)
- [x] real public scans from Wikimedia Commons (`docs/real_scan_benchmark.md`, `benchmarks/real_scan_corpus.json`)
- [x] camera scans: perspective/shadows en/ru/fr/es (`docs/camera_scan_benchmark.md`)
- [x] handwritten text with reference transcription: Gettysburg Address (`docs/handwriting_benchmark.md`)
- [ ] signed builds (Authenticode/GPG), macOS dmg, arm64

## License

MIT. See `docs/licensing.md` for the third-party license matrix.
