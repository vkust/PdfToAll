# UniDoc Phase 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Поднять качество UniDoc на сложных сканах (dirty/camera/рукопись) и таблицах/формах до целевых гейтов, упаковать релиз/установку UniDoc-пакета в PdfToAll и закрыть ключевой инженерный долг Phase 1, не ослабив существующие гейты и бюджеты (zip ≤100 МиБ, RAM ≤500 МБ, cold start ≤300 мс, CPU-only/offline).

**Architecture:** OCR-предобработка и тайлинг детектора в `unidoc-ocr` с обратимой картой координат; обновление/добавление компактных permissive ONNX-весов через существующий manifest; доработка векторных/растровых таблиц в `unidoc-layout` и `ocr_layout`; вынос общих типов из `unidoc-pdf` в новый `unidoc-types`; release workflow + пакет-установщик в PdfToAll; гейты Phase 2 в отдельном `benchmarks/unidoc_phase2_gate.py`.

**Tech Stack:** Rust 1.100.1 (`ort` load-dynamic, PDFium bundled, `image`, `tiff`, ONNX PP-OCRv5), Python 3.12 (PdfToAll, FastAPI, pytest), GitHub Actions, PowerShell packaging, Edge/CDP UI checks.

**Spec:** `docs/superpowers/specs/2026-12-24-unidoc-phase2-design.md`.

## Global Constraints

- Наш код — MIT (оба репозитория); зависимости и веса только MIT/Apache-2.0/BSD-2/BSD-3/ISC/HPND/Zlib/Unicode-3.0 (+ ratified CDLA-Permissive-2.0); GPL/AGPL/LGPL/OpenRAIL запрещены; `cargo deny check` зелёный.
- Все гейты Phase 1 остаются зелёными без ослабления порогов: synthetic 7/7 (avg F1/order ≥0.994, recall 1.0/cell ≥0.98), clean OCR UDHR `--check` ≥0.95 (держать ≥0.99), public 7/7 без ошибок, `unidoc_gate.py` exit 0 (quarterly 1.0/1.0, arXiv ≥0.98/0.95, arctic ≥0.99/0.99 76p/3t).
- Новые цели Phase 2: dirty/camera avg OCR F1/order ≥0.85; handwriting F1 ≥0.55/order ≥0.50; public 4-page table recall ≥0.80 от native без ложных таблиц на UDHR/arXiv; zip ≤100 МиБ; RAM A4 200dpi ≤500 МБ; cold start цифрового PDF ≤300 мс; CPU-only/offline.
- JSON-контракт `pdftoall-document/1`, snake_case, base64 `data_b64`, PDF points top-left, 1-based pages, `Block.ocr_line` никогда не true; ошибки пользовательского ввода — Result/EngineError, CLI exit 0/1/2/3 без трейсбеков.
- `auto` PdfToAll не меняем в Phase 2; engine pack не трогаем; существующие движки не регрессируем.
- Models и бинарники не коммитятся в git: `models/manifest.json` + `models/README.md` (source/license/SHA-256/bytes); `dist/`, `target/` игнорируются; `.mcp.json` не коммитить.
- Локальное окружение: Windows PowerShell, `CARGO_TARGET_DIR=%TEMP%\opencode\unidoc-target`, `CARGO_PROFILE_{DEV,TEST,RELEASE}_DEBUG=0`, `CARGO_INCREMENTAL=0`, ONNX Runtime 1.31 локально через `ORT_DYLIB_PATH`/`ORT_LIB_PATH` (CI MSVC — `download-binaries`); PdfToAll venv `%USERPROFILE%\.venvs\pdftoall`, модели в `<unidoc-engine>\models`.
- Не менять существующие публичные API без необходимости; сохранять обратную совместимость `PdfDoc`/`OcrEngine`/`extract_vector_tables`/`detect_raster_tables`/`unidoc_engine`.

## Review Focus

1. **Чистые входы не деградируют** при предобработке/тайлинге/новых моделях (A/B-замер до/после на clean UDHR, synthetic, public; откат/адаптивность при регрессе). Тест: clean OCR gate + synthetic/public gates в Task 2/3/11.
2. **Низкий DPI / наклон / тени / шум** — изображения с поворотом/тенью/JPEG-шумом дают корректные bbox в координатах исходного изображения и текст (dirty/camera/rotated fixtures). Тесты: Task 2.
3. **Формы/бланки и ложные таблицы** — таблицы IRS-типа находятся, а текст/UDHR/arXiv не превращаются в таблицы; объединённые ячейки/белые заливки не ломают сетку. Тесты: Task 5/6 + phase2 gate.
4. **Установка/удаление UniDoc-пакета** — проверка SHA-256, zip-slip/размер, атомарность, недоступность сети, обновление статуса `/health`/UI, повторная установка; движок не ломает `auto`/engine pack. Тесты: Task 9 (unit + mock HTTP + CDP).
5. **Память/размер/лицензии** — zip ≤100 МиБ с новыми моделями и лицензиями; пик RSS на 76-стр. arctic и A4 200dpi в бюджете; model manifest SHA проверяется; CI pinned ORT SHA. Тесты: Task 3/8/10/11.

---
### Task 1: Phase 2 gate harness (PdfToAll)

**Files:**
- Create: `benchmarks/unidoc_phase2_gate.py`, `tests/test_unidoc_phase2_gate.py`
- Create/record: `benchmarks/unidoc_phase2_baseline.json` (baseline before fixes), docs update later

**Interfaces:**
- `tokens(text) -> list[str]`, `text_metrics(expected, actual) -> dict` (same as run_benchmark.py, local copy); `ocr_metrics_for_doc(bin, src, ref_text)` using `pdftoall.parse(..., engine="unidoc")`; `handwriting_reference(manifest)` reads `benchmarks/gettysburg_address.txt`.
- CLI: `--bin <exe> [--ocr-json <out>] [--tables-json <out>] [--min-dirty-f1 0.85] [--min-dirty-order 0.85] [--min-camera-f1 0.85] [--min-camera-order 0.85] [--min-handwriting-f1 0.55] [--min-handwriting-order 0.50] [--min-table-recall 0.80]`.
- OCR gates: run parse on `benchmarks/public_corpus/{dirty_udhr_en,ru,fr,es.pdf}` (1 page each; files from `dirty_corpus.json`) and camera equivalents; reference text = derived_from `un_udhr_*` sliced 1 page (same as public benchmark); avg over 4 docs. Handwriting: `gettysburg_bliss.pdf` all 3 pages vs `gettysburg_address.txt`.
- Table gate: for `benchmarks/public_corpus/{arxiv_attention,arxiv_resnet,arxiv_bert,irs_w9,un_udhr_ru,un_udhr_en,scan_udhr_ru}.pdf` first 4 pages (slice via pypdf temp), compare `len(parse(..., "unidoc").tables)` to native count; require `sum(unidoc_tables) >= 0.80 * sum(native_tables)` and zero tables on `un_udhr_*` (no false positives); print per-doc table counts + recall JSON; exit 1 when any gate fails.

- [ ] **Step 1: Write tests** for `tokens`/`text_metrics`, avg gate calculation, table recall/false-positive logic (pure functions; synthetic values); assert exit code behavior via `main([...])` monkeypatch parse.
- [ ] **Step 2: Run RED** (`pytest tests/test_unidoc_phase2_gate.py -q` → import error) and implement script.
- [ ] **Step 3: Run GREEN** unit tests; run script against current release binary (env `UNIDOC_ENGINE_BIN`, `UNIDOC_MODELS_DIR`) to record Phase 2 baseline (expected FAIL on OCR/table gates); save `benchmarks/unidoc_phase2_baseline.json` and append numbers to report.
- [ ] **Step 4: Commit** on `main` (`git add benchmarks/unidoc_phase2_gate.py tests/test_unidoc_phase2_gate.py benchmarks/unidoc_phase2_baseline.json`).

### Task 2: OCR preprocessing with inverse geometry (`unidoc-ocr`)

**Files:**
- Create: `crates/unidoc-ocr/src/preprocess.rs`, `tests/preprocess.rs`
- Modify: `src/lib.rs` (mod/pre-exports), `src/ocr.rs` (wire before det/cls; map all boxes back), `scripts/make_test_fixtures.py` (new fixtures)

**Interfaces:**
- `pub struct PreprocessResult { pub image: RgbImage, pub to_original: ImageTransform }`, `ImageTransform` affine/scale+rotate inverse map with `map_bbox`, `map_quad`, `map_angle`.
- `pub fn preprocess_scan(image: &RgbImage) -> PreprocessResult` (no-op fast path for clean upright images): deskew via projection-profile/Hough on dark mask (small angles only ±15°, confidence threshold), illumination/shadow normalization (background blur/division), denoise (median/hybrid), upscale when estimated median line height <20 px, cap long side (`max(1800?)` configurable) to bound memory; original RGB retained by caller for style extraction.
- `OcrEngine::lines(&self, image)` uses `preprocess_scan`, runs existing det/orientation/rec on processed image, maps returned `OcrLine.bbox/quad` back to input coords and keeps `angle` relative to original; empty/clean images unchanged.
- Configuration env/options: `OcrOptions { preprocessing: bool }` default true (not in JSON), tests can disable for raw comparisons.

- [ ] **Step 1: Add synthetic fixtures/tests** (Pillow): `ocr_skew_shadow.png` (text rotated ~3–5°, illumination gradient/soft shadow, JPEG noise), `ocr_lowdpi.png` (small text 7–8 px at 96 dpi), `ocr_upright.png` (clean control); tests assert `preprocess_scan` no-ops/keeps angle on control, returns transform whose inverse maps known points back, and `OcrEngine::lines` still returns bboxes inside original input. Tests for unit transform math only (no models) + model-gated OCR text checks.
- [ ] **Step 2: RED/GREEN** implement module, wire `OcrEngine::lines`, run `cargo test -p unidoc-ocr` (with models) + all OCR layout tests to ensure `ocr_blocks` uses original image ctx still.
- [ ] **Step 3: Measure** dirty/camera via Task 1 gate (or `run_public_benchmark.py` manifests) before/after; ensure clean UDHR ≥0.99 and Phase 1 gates unchanged; record numbers; tune thresholds without dataset-specific hacks.
- [ ] **Step 4: Commit** unidoc-engine (`feat(ocr): preprocess skewed/shadowed scans before recognition`).

### Task 3: Detector tiling/scale and compact model evaluation

**Files:**
- Modify: `crates/unidoc-ocr/src/detect.rs`, `src/ocr.rs`, `src/recognize.rs` (tiling/multi-scale detection, merge boxes, limits), `crates/unidoc-ocr/tests/ocr.rs`
- Modify/update: `models/manifest.json`, `models/README.md`, `scripts/fetch_models.py` only if needed (no code change if manifest-only)
- Docs: `docs/benchmark.md`, `models/README.md` model decision section

**Interfaces:**
- Tiling: det long side handling with optional 2× upscale/tile overlapping grid (e.g. 2×2 tiles 60% overlap) when page has small/dense text or low estimated line height; merge boxes by IoU/containment; cap boxes; runtime/memory bounded; det input still NCHW f32 per existing model.
- Model profiling: evaluate candidate Apache-2.0 PP-OCRv5 ONNX det/rec weights (int8/medium/server; check sizes & license) on clean/dirty/camera/handwriting/synthetic gates; choose set(s) maximizing gates within zip ≤100 MiB; manifest entries with source URL + SHA-256 + bytes; fetch script idempotent; document rejected candidates/numbers.
- `OcrEngine::lines` API unchanged.

- [ ] **Step 1: Tests** for box merging/tiling math (pure functions) and manifest license/size checks; model-gated tests compare clean/dirty fixtures.
- [ ] **Step 2: Implement tiling/merge**; run clean/Phase 1 gates to confirm no regression; run dirty/camera/handwriting.
- [ ] **Step 3: Evaluate candidates** (download to temp/model dir, verify license/URL/SHA, run gates, record size/time); update manifest/README with chosen weights only if targets improve without zip >100 MiB or cold start regression; never commit `.onnx`.
- [ ] **Step 4: Run tests + gates**, update docs numbers; commit (`feat(ocr): improve detection recall and compact models`).

### Task 4: OCR layout/style correctness

**Files:**
- Modify: `crates/unidoc-layout/src/ocr_layout.rs`, `src/ocr_tables.rs`, `src/blocks.rs` (if needed), `src/pdf_pipeline.rs` (furniture-empty fallback), tests in `crates/unidoc-layout/tests/{ocr_layout,ocr_tables,blocks}.rs`, `crates/unidoc-engine/tests/pdf_pipeline.rs`

**Interfaces / behavior:**
- White-on-dark text: `estimate_line_style`/cell style uses crop background luminance vs ink; dark fill (median background luma < ~96) → invert ink polarity for color/bold so text color is light (`#FFFFFF`/actual light color) not fill color; cell `fill` stays.
- Body-size heading snap in `ocr_layout` must not demote heading lines (`bold`/size ratio preserves heading; add regression test 12pt heading + 10pt body).
- Furniture: if OCR page has lines but `separate_furniture` removes all → fallback full-page image (not empty page); test page whose only OCR text is a page number.
- OCR table headers RU/EN (`Таблица/Table` etc.) and rotated cells preserved; existing `ocr_line=false` invariant.

- [ ] **Step 1: Tests** (unit + fixture images/crops) for dark-fill white text color, heading snap preservation, furniture-empty fallback, rotated table cell text.
- [ ] **Step 2: Implement + GREEN** all `unidoc-layout` + engine PDF/image tests; no regressions.
- [ ] **Step 3: Commit** (`fix(layout): preserve readable OCR styles and sparse pages`).

### Task 5: Vector tables and forms (`unidoc-layout::tables`)

**Files:**
- Modify: `crates/unidoc-layout/src/tables.rs`, `crates/unidoc-engine/src/pdf_pipeline.rs` (table bbox/char filtering if needed), tests `tests/tables.rs`, `crates/unidoc-engine/tests/pdf_pipeline.rs`
- Create fixture generator in `scripts/make_test_fixtures.py` or new `scripts/make_form_fixtures.py`: `form_grid.pdf` (multi-grid/merged cells/white fills/vertical labels), `borderless_table.pdf` (aligned columns, no lines)
- Public corpus verification uses `benchmarks/public_corpus/irs_w9.pdf` (not committed in engine repo; gate uses PdfToAll corpus path)

**Interfaces:**
- Preserve `extract_vector_tables(primitives, chars, page_width, page_height) -> Vec<Block>`.
- Improve: form-like nested/multiple grids (don't merge separate tables), white/unstroked fills not boundaries, merged cells where dividers absent, thin rules/underlines excluded, borderless table heuristic (word/column alignment, conservative thresholds) only when strong evidence; char assignment excludes chars in tables; arctic 3 tables & synthetic 14-row table unchanged; no false tables on arXiv/UDHR.
- `Table` fields unchanged; page/tables bbox valid.

- [ ] **Step 1: Create fixtures + failing tests** (form grid cells/rows, borderless table, negative underline/letterhead). Add test expecting no table on text page.
- [ ] **Step 2: Implement**, run `cargo test -p unidoc-layout` + `cargo test -p unidoc-engine`; run Task 1 table gate on public corpus (target recall ≥0.80, zero false positives on UDHR/arXiv; compare IRS W-9 cells against native/manual expected fields).
- [ ] **Step 3: Regression gates** arctic/synthetic/public; update docs; commit (`feat(layout): extract form grids and borderless tables`).

### Task 6: OCR tables without lines / dark headers

**Files:**
- Modify: `crates/unidoc-layout/src/ocr_tables.rs`, `src/ocr_layout.rs`; tests `tests/ocr_tables.rs`; fixtures in `scripts/make_test_fixtures.py` (`borderless_scan_table.png/pdf` synthetic)

**Interfaces:**
- `detect_raster_tables(image, lines, ctx) -> (Vec<Block>, Vec<usize>)` unchanged; add borderless grid detection from OCR line bboxes: cluster rows by y-center, find ≥2 column gutters across ≥2 rows (min 2 cols/rows), require consistent alignment; merged cells from missing column stops; header row detection RU/EN keywords/first-row; dark header fill/text inversion uses Task 4 style; cell text/runs from lines; only consume lines confidently inside table.
- Do not turn ordinary two-column text/paragraphs into tables (negative tests: two-column OCR lines, UDHR-like lines); existing line-table grid tests still pass; scan fixture 4×4.

- [ ] **Step 1: Tests** for borderless grid synthetic image/lines, negative two-column/paragraph lines, dark header fill with white text; fixture generated.
- [ ] **Step 2: Implement** + GREEN all layout/engine tests; run gates (clean OCR ≥0.99, dirty/camera non-regression).
- [ ] **Step 3: Commit** (`feat(layout): detect OCR tables without ruling lines`).

### Task 7: Extract shared types to `unidoc-types`; harden crates

**Files:**
- Create: `crates/unidoc-types/Cargo.toml`, `src/lib.rs` (`PdfChar`, `GraphicPrimitive`, `GraphicKind`, `ExtractedImage` — currently in `unidoc-pdf`; maybe `BBox` re-export from model).
- Modify: `crates/unidoc-pdf` (re-export or remove; `PdfDoc` returns types from `unidoc-types`), `unidoc-layout/Cargo.toml` (depend on `unidoc-types`/`unidoc-model`, drop `unidoc-pdf`), imports across layout/engine/tests; all crate `lib.rs` add `#![forbid(unsafe_code)]` unless documented FFI exception (check `unidoc-pdf`; if none, apply; never add new unsafe).
- Update `Cargo.toml` workspace auto-includes `crates/*`.

**Interfaces:**
- `unidoc_types::{PdfChar, GraphicPrimitive, GraphicKind, ExtractedImage}`; `unidoc_pdf` publicly re-exports them for compatibility (`pub use unidoc_types::...`) so external paths still compile where possible; layout tests import new crate; `cargo tree -p unidoc-layout` must not contain `unidoc-pdf`, `pdfium-*`, `ort`.
- Behavior unchanged; all tests green.

- [ ] **Step 1: Move types/module + update imports**; run workspace tests; add a small test or CI command asserting `cargo tree -p unidoc-layout` has no pdfium/ort (script in CI).
- [ ] **Step 2: Add `#![forbid(unsafe_code)]`** where feasible; fix clippy/rustdoc; verify `cargo deny`.
- [ ] **Step 3: Commit** (`refactor: split shared extraction types from pdfium crate`).

### Task 8: CI, release workflow and packaging hygiene

**Files:**
- Create: `.github/workflows/release.yml` (unidoc-engine)
- Modify: `.github/workflows/ci.yml` (ORT SHA-256 pin; `cargo test --workspace --locked`; models cache/verify; forbid dead warnings), `scripts/package.ps1`, `THIRD_PARTY_LICENSES.txt`/README generated docs as needed, `README.md`, `docs/benchmark.md`
- Tests: script dry check via PowerShell/CI; artifact verification tests or checks in script.

**Behavior:**
- CI downloads ONNX Runtime 1.31.0 zip, verifies SHA-256 before extract; models verified by manifest hashes; `cargo test --workspace --locked`; no silent skip ambiguity (keep skip only if explicitly documented; CI has models).
- Release workflow on `v*` tags (Windows x64): checks version (`packaging/version.py`? add version check if needed), fmt/clippy/test/deny, fetch models, build release, run `scripts/package.ps1 -Version <tag> -OrtLibPath ...`, verify size ≤100 MiB, upload `unidoc-engine-<ver>-windows-x64.zip` + `.sha256` to GitHub Release; sets artifact path for PdfToAll pinned URL/SHA.
- `package.ps1`: strict semver validation; require manifest fields; resolve pdfium dll from `PDFIUM_PATH`/`pdfium-bundled` cache robustly; include `THIRD_PARTY_LICENSES.txt`, `docs/licenses.md`; do not ship stale self-referential `docs/benchmark.md` OR generate benchmark doc after zip with correct archive info (decide; exclude from zip if circular); verify entries/hashes/size; forward-slash zip paths if tooling allows (dotnet ZipArchive with explicit `/` entries) and verify.
- Docs updated (Rust build release, CI, install zip).

- [ ] **Step 1: CI changes + package script validation**; run script locally, verify zip; run `cargo test --locked`/deny.
- [ ] **Step 2: Add release workflow**; validate YAML (actionlint if available or careful review), dry-run locally equivalent commands; note GitHub release upload only on tag push (not tested unless tag created; document).
- [ ] **Step 3: Commit** (`ci: add signed release workflow and harden packaging`).

### Task 9: PdfToAll UniDoc pack installer + UI

**Files:**
- Create: `src/pdftoall/unidoc_pack.py`, API endpoints in `src/pdftoall/api.py` (`GET /unidoc-pack`, `POST /unidoc-pack/install`, `DELETE /unidoc-pack`), tests `tests/test_unidoc_pack.py`, `tests/test_api.py` additions
- Modify: `src/pdftoall/engines.py` (`_unidoc_bin` checks installed path `%LOCALAPPDATA%\PdfToAll\unidoc\unidoc-engine.exe` (or configurable root env `PDFTOALL_UNIDOC_DIR` first; preserve `UNIDOC_ENGINE_BIN` priority), `desktop/web/index.html` (block «Движок UniDoc (Rust, ~36 МБ)», status, install/remove/update buttons), `desktop/web/app.js` (state, fetch endpoints, progress/spinner, disabled states, hints; engine-select availability refresh), `desktop/web/styles.css` if needed; `docs/unidoc.md`.

**Interfaces:**
- Constants: `UNIDOC_PACK_VERSION`, `UNIDOC_PACK_URL` (GitHub Release asset of unidoc-engine; default latest pinned to version), `UNIDOC_PACK_SHA256` (pinned; override env `PDFTOALL_UNIDOC_PACK_URL` for tests/dev), `UNIDOC_PACK_MAX_BYTES` (e.g. 104857600).
- `unidoc_status() -> dict {installed, version, path, update_available, ...}`; `install_unidoc_pack(progress=None) -> dict` downloads to temp (requests/urllib, timeout, size cap), verifies SHA-256, extracts safely (reject `..`/absolute/zip-slip, cap entries/size), validates `unidoc-engine.exe`+`models/manifest.json`, stops no processes needed (CLI launched per call), atomic replace `%LOCALAPPDATA%\PdfToAll\unidoc` (staging + rename), writes VERSION, cleans temp; `remove_unidoc_pack()` removes dir; errors as clear `RuntimeError`/HTTP 502/400; API status endpoints return `engines.unidoc` refreshed.
- UI block visible always (or when engine unavailable), text in Russian; install button calls `POST /unidoc-pack/install` (threadpool / timeout handling), on success refresh `/health`/availability/engine select; remove confirms; update if version mismatch; no changes to auto/engine pack.
- Tests: mock download (local zip fixture small), checksum mismatch → no install, zip-slip → rejected, existing pack replaced atomically, remove, `_unidoc_bin` resolution order (env → installed dir → PATH → next to sys.executable), API status/install/remove with monkeypatched pack functions; static UI assertions; CDP real browser check: availability/hint disabled→enabled after mock/install path or mocked endpoint, install/remove buttons and `/health` refresh; record evidence.

- [ ] **Step 1: Write tests** (unit + API + static UI) failing.
- [ ] **Step 2: Implement module/API/UI**; run pytest full suite, ruff, node --check.
- [ ] **Step 3: CDP/Edge check** (mock URL pointing to local package zip or preinstalled path; verify option enabled/hint, install/remove endpoints reflected), update docs; commit (`feat(ui): install UniDoc engine pack from the app`).

### Task 10: Adapter hardening and memory/performance

**Files:**
- Modify: `src/pdftoall/engines.py` (`_document_from_unidoc_payload`: force `ocr_line=False` or reject true; missing kind → EngineError; reject non-finite JSON via `parse_constant`; timeout `UNIDOC_TIMEOUT` env default 600; exit code 2 → map to `PDFInputError`/API 422 as appropriate), `src/pdftoall/jobs.py`/`api.py` error mapping if needed, `desktop/web/app.js` humanize if needed; tests `tests/test_unidoc_engine.py`.
- Modify unidoc-engine memory path: `pdf_pipeline.rs`/CLI serialization (avoid double PNG/background buffers where possible; stream JSON or free per-page transient buffers), measure RSS on arctic 76p before/after; tests/regression; docs/benchmark memory.
- Fix batch of Phase 1 ledger minors (README/zip list, gate help, temp cleanup, duplicate helpers, test coverage gaps).

- [ ] **Step 1: Tests** for adapter hardening (ocr_line true rejected/forced false, missing kind, NaN, timeout env, exit2 mapping/humanized error) and memory check.
- [ ] **Step 2: Implement**; measure arctic RSS; ensure budgets and all tests/gates green; commit both repos.

### Task 11: Final Phase 2 gates, docs and auto decision

**Files:**
- Update: `docs/benchmark.md` (unidoc-engine), `README.md`/`models/README.md`, PdfToAll `docs/unidoc.md`, `AGENTS.md`, generated Phase 2 reports/JSONs (`docs/unidoc_phase2_*.md/json` or extend existing), `scripts/package.ps1` final artifact.
- Create: `docs/superpowers/specs/` decision note or section in `docs/unidoc.md` with recommendation on `auto` (no auto code change).

- [ ] **Step 1: Full verification** (env ORT/models): `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace --locked`, `cargo deny check licenses bans advisories`, release build + `scripts/package.ps1` (zip ≤100 MiB, standalone extracted version/digital/scan); all Phase 1 gates unchanged; `benchmarks/unidoc_phase2_gate.py --bin <release> --...` exit 0 with dirty/camera ≥0.85, handwriting ≥0.55/0.50, table recall ≥0.80 no false positives; clean OCR `--check` ≥0.99; public arctic/synthetic gates; PdfToAll full pytest/ruff/node + CDP UI install/remove check.
- [ ] **Step 2: Update docs with actual numbers** (benchmark tables, zip size/SHA, release URL, limits; record any unmet target honestly); final review package and scoped fix wave; push both repos, verify CI/release workflow (if tag/asset created, report URL; do not tag without user if release publication policy requires).
- [ ] **Step 3: Decision memo** on enabling `auto` for `unidoc` (suggested: start with simple digital PDFs where digital faster/equal; scans only after dirty/camera gates green; fallback to native/marker/docling; engine pack untouched) — await explicit user approval before code change.
- [ ] **Step 4: Commit/push** docs and finalization.
