# UniDoc Phase 1 (Rust Engine + PdfToAll Adapter) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Собрать отдельный MIT-движок `unidoc-engine` на Rust (цифровые PDF, сканы, изображения → JSON `pdftoall-document/1`, с колоночным порядком чтения, таблицами и компактным ONNX OCR) и подключить его в PdfToAll как экспериментальный движок `unidoc`, не меняя `auto` и существующие движки.

**Architecture:** Cargo-workspace из шести крейтов: `unidoc-model` (serde-контракт), `unidoc-pdf` (PDFium: текст, графика, картинки, рендер), `unidoc-ocr` (декод изображений + ONNX PP-OCR), `unidoc-layout` (строки → логические блоки, таблицы, колонки/порядок чтения, OCR-раскладка), `unidoc-engine` (пайплайн страницы/документа), `unidoc-cli` (бинарь `unidoc-engine`). Python-адаптер в PdfToAll вызывает бинарник через `parse <file> --json` и декодирует JSON в существующую модель; рендереры DOCX/XLSX/PPTX/MD остаются Python.

**Tech Stack:** Rust 1.100.1, `pdfium-render` 0.9.8 + `pdfium-bundled` 0.2 (PDFium, BSD-3-Clause), `ort` 2.0.0-rc.15 (ONNX Runtime, MIT), PP-OCR ONNX-веса (Apache-2.0), `image` 0.25 + `tiff` 0.11 + `kamadak-exif` 0.6, `serde`/`serde_json`, `clap` 4, `sha2`; Python 3.12 + FastAPI/pdfplumber-проект PdfToAll для адаптера и бенчмарков.

**Spec:** `docs/superpowers/specs/2026-12-23-rust-universal-engine-design.md` (PdfToAll repo, коммит `4d38724`).

## Global Constraints

- Репозиторий движка: отдельный публичный `vkust/unidoc-engine`, лицензия MIT; локально `C:\Users\vkust\Yandex.Disk\projects\unidoc-engine` (sibling `PdfToAll`). Наш код — MIT.
- Разрешённые лицензии зависимостей: MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, HPND, Zlib. Вынужденное дополнение: Unicode-3.0 (транзитивный `unicode-ident`, пермиссивная) — зафиксировать в `deny.toml` и `docs/licenses.md`. GPL/AGPL/LGPL/OpenRAIL запрещены; `cargo deny check` в CI.
- Rust-сборка: `cargo`/`rustc` лежат в `%USERPROFILE%\.cargo\bin` (в PATH этого shell их нет). Все локальные сборки — с `CARGO_TARGET_DIR=%TEMP%\opencode\unidoc-target`, чтобы `target/` не попадал в Yandex.Disk.
- Идентификатор движка в PdfToAll: `unidoc`; бинарь: `unidoc-engine`; JSON schema строго `"pdftoall-document/1"`; JSON-поля snake_case как в Python-модели; картинки — base64 в `data_b64`.
- Координаты — PDF-пункты (1/72"), origin — левый верхний угол страницы; `Page.width/height` в пунктах; номера страниц 1-based.
- `Block.ocr_line` движок `unidoc` НИКОГДА не выставляет; блоки уже логические (`heading`/`paragraph`/`bullet`/`caption`/`table`/`image`/`footer`) с `lines`/`runs`, как native.
- Размер поставки (zip: exe + модели) ≤ 100 МиБ (104 857 600 Б); RAM на A4 200 dpi ≤ 500 МБ; холодный старт цифрового PDF ≤ 300 мс (модели OCR загружаются лениво); CPU-only, полностью офлайн после установки моделей.
- Модели не коммитятся в git: `models/manifest.json` + `models/README.md` (источник, лицензия, SHA-256) в репозитории; файлы скачивает `scripts/fetch_models.py`, проверяя SHA-256; `models/*.onnx`, `models/*_dict.txt`, `models/files/` — в `.gitignore`.
- PdfToAll: новые опции движка и UI; `auto` не меняется; существующие движки (`native`, `docling`, `marker`) и их поведение не трогаем; engine pack не трогаем.
- Ошибки пользовательского ввода (битый/зашифрованный PDF, плохая картинка, нет моделей) — всегда `Result`/`EngineError`, без паник и трейсбеков; CLI печатает `error: ...` в stderr и возвращает код 2 (вход) или 3 (OCR/модели).
- Тестовые PDF-фикстуры копируются из PdfToAll (MIT): `samples/quarterly-review.pdf`, `benchmarks/corpus/01..07*.pdf`; синтетические фикстуры (mixed.pdf, encrypted.pdf, image_page.pdf, PNG/JPEG/TIFF/GIF/WebP) генерируются dev-скриптом и коммитятся.
- Команды с путями PowerShell; все команды с `cargo` запускать из корня `unidoc-engine`, подставляя `$cargo = "$env:USERPROFILE\.cargo\bin\cargo.exe"` и `$env:CARGO_TARGET_DIR = "$env:TEMP\opencode\unidoc-target"`.

## Review Focus

1. **Битый, пустой или зашифрованный PDF** — ожидание: понятная ошибка (`EngineError::Input`, CLI exit 2, Python `EngineError`), без паники/трейсбека; пустой документ не роняет рендереры. Тесты: Task 2 (`corrupt_or_missing_pdf_returns_error`), Task 12 (`test_encrypted_and_corrupt_pdf`, CLI exit 2), Task 14 (`test_unidoc_adapter_surfaces_exit_error`).
2. **Смешанный PDF (цифровые + сканированные страницы)** — ожидание: каждая страница идёт своим путём (без OCR на цифровой), `scanned=true`, таблицы/текст обеих страниц сохранены. Тест: Task 12 (`test_mixed_pdf_uses_ocr_only_for_scan_pages`).
3. **Отдельные изображения: EXIF-поворот, прозрачность, многостраничный TIFF/GIF, отсутствие текста** — ожидание: правильная ориентация/число страниц; при найденном тексте — редактируемые блоки без фоновой картинки; без текста — `Block(kind=image)` с исходными байтами PNG/JPEG (или PNG после flatten/поворота). Тесты: Task 8 (`test_exif_orientation`, `test_multipage_tiff_and_gif`, `test_transparent_png_flattens_white`, `test_original_bytes_preserved`), Task 13 (`test_image_without_ocr_falls_back_to_picture`, `test_multipage_tiff_pages`, `test_exif_rotated_jpeg_fallback`, `test_image_with_text_returns_blocks_not_picture`).
4. **Многоколоночный порядок чтения с полноширинными элементами** — ожидание: колонки читаются целиком (левая сверху вниз, затем правая), полноширинный заголовок/рисунок/таблица разрывает полосы и остаётся на месте, сноски не перемешиваются с колонками. Тесты: Task 7 (`test_two_column_reading_order`, `test_spanning_heading_and_figure_split_bands`, `test_three_columns`, интеграция `02_two_column.pdf`/`07_three_column.pdf`), Task 12 (`test_multicolumn_corpus_order`).
5. **Таблицы с объединениями, заливками и OCR-линейками** — ожидание: `col_edges`/`row_edges`, `colspan`/`rowspan` + `None` в продолжениях, `cells` со стилями/текстом; текст таблиц не дублируется в абзацах; таблица без линеек не превращает обычные линии в таблицу. Тесты: Task 6 (`test_vector_table_merges_fills_and_cells`, `test_single_rule_is_not_a_table`, `test_extracts_both_tables_from_fixture`), Task 11 (`test_raster_grids_match_rendered_tables`, `test_raster_table_merged_cells`, `test_raster_table_consumes_lines`).
6. **Страница с малым числом символов (<40) / сбой OCR** — ожидание: страница уходит в OCR-путь; при отсутствии моделей — явная ошибка с подсказкой про `scripts/fetch_models.py`/`UNIDOC_MODELS_DIR`, а с `ocr_enabled=false` — картинка страницы вместо пустого документа. Тесты: Task 12 (`test_page_with_few_chars_goes_to_ocr`, `test_scan_without_models_is_clear_error`, `test_scan_without_ocr_keeps_page_image`), Task 14 (`test_unidoc_adapter_surfaces_exit_error`).

---

### Task 1: Репозиторий, workspace, `unidoc-model`, лицензии и CI

**Files:**
- Create repo `vkust/unidoc-engine` (empty public), local `C:\Users\vkust\Yandex.Disk\projects\unidoc-engine`
- Create: `Cargo.toml`, `.gitignore`, `.gitattributes`, `LICENSE`, `README.md`, `deny.toml`, `docs/licenses.md`, `.github/workflows/ci.yml`
- Create: `crates/unidoc-model/Cargo.toml`, `crates/unidoc-model/src/lib.rs`, `crates/unidoc-model/tests/contract.rs`

**Interfaces:**
- Consumes: ничего.
- Produces: модель `unidoc_model`:
  - `pub type BBox = [f64; 4];` (x0, top, x1, bottom)
  - `pub const SCHEMA: &str = "pdftoall-document/1";`
  - `Document { schema: String, engine: String, source: String, title: String, scanned: bool, pages: Vec<Page> }` + `Document::new(engine: &str, source: &str) -> Self`
  - `Document::new(engine, source)` ставит `schema=SCHEMA`, `title=""`, `scanned=false`.
  - `Page { number: usize, width: f64, height: f64, blocks: Vec<Block>, furniture: Vec<Block>, background: Option<ImageAsset> }`
  - `Block { kind: BlockKind, text: String, bbox: BBox, level: u8, font_size: f64, bold: bool, table: Option<Table>, marker: String, image: Option<ImageAsset>, font_name: String, italic: bool, color: String, align: String, background: String, lines: Vec<TextLine>, runs: Vec<TextRun>, marker_bbox: Option<BBox>, marker_body_bbox: Option<BBox>, marker_font: String, marker_size: f64, rotation: f64, ocr_line: bool, space_before: f64, space_after: f64, first_line_indent: f64, tab_stop: f64 }` + `Block::new(kind, bbox)` + `Block::paragraph(text, bbox)`
  - `BlockKind { Heading, Paragraph, Bullet, Table, Caption, Image, Footer }` (`serde(rename_all="snake_case")`)
  - `TextRun { text: String, font_name: String, font_size: f64, bold: bool, italic: bool, underline: bool, color: String }` (Default)
  - `TextLine { text: String, bbox: BBox, font_size: f64, font_name: String, bold: bool, italic: bool, color: String, runs: Vec<TextRun> }` (Default)
  - `Table { rows: Vec<Vec<String>>, bbox: Option<BBox>, col_edges: Vec<f64>, row_edges: Vec<f64>, cells: Vec<Vec<Option<TableCell>>>, border_color: String, border_width: f64 }` (Default; `Table.bbox` Option)
  - `TableCell { text: String, bbox: Option<BBox>, rowspan: u32, colspan: u32, fill: String, color: String, font_name: String, font_size: f64, bold: bool, italic: bool, align: String, pad_left: f64, pad_right: f64, pad_top: f64, pad_bottom: f64, rotation: f64, runs: Vec<TextRun> }` (Default: rowspan/colspan = 1)
  - `ImageAsset { data: Vec<u8>, ext: String, width: u32, height: u32 }`; в JSON поле `data_b64` (base64 STANDARD), `data` не сериализуется.
  - Все structs `PartialEq`, `Default` где возможно, `Serialize`/`Deserialize`; пустые строки/пустые Vec/None/0/false опускаются через `skip_serializing_if`, кроме всегда обязательных: `Document.schema/engine/source/pages`, `Page.number/width/height/blocks`, `Block.kind/bbox`, `Table.rows`, `ImageAsset.data_b64/ext/width/height`, `TextRun.text`; десериализация отсутствующих полей — `#[serde(default)]`.

- [ ] **Step 1: Создать удалённый репозиторий и локальную папку**

Run:
```powershell
gh repo create vkust/unidoc-engine --public --description "UniDoc: lightweight universal document recognition engine (Rust)"
$repo = "$env:USERPROFILE\Yandex.Disk\projects\unidoc-engine"
New-Item -ItemType Directory -Force $repo | Out-Null
Set-Location $repo
git init -b main
git remote add origin https://github.com/vkust/unidoc-engine.git
```
Expected: пустой репозиторий создан, `git remote -v` показывает `origin`.

- [ ] **Step 2: Добавить каркас и `.gitignore`/`deny.toml`/CI**

Создать `Cargo.toml` workspace (edition 2021, `resolver = "2"`, members `crates/*`), `.gitignore` (`/target/`, `models/*.onnx`, `models/*_dict.txt`, `models/files/`, `dist/`, `*.zip`), `.gitattributes` (`*.pdf binary`, `*.png binary`, `*.jpg binary`, `*.tiff binary`, `*.gif binary`, `*.webp binary`), MIT `LICENSE`, README-заглушку (название, сборка, ссылка на спеку). `deny.toml`:
```toml
[licenses]
allow = ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "HPND", "Zlib", "Unicode-3.0"]
confidence-threshold = 0.9
[advisories]
yanked = "deny"
[bans]
multiple-versions = "warn"
```
В `docs/licenses.md` записать allowlist и причину `Unicode-3.0` (транзитивный `unicode-ident`). CI `.github/workflows/ci.yml`: `push`/`pull_request`, `windows-latest`, шаги checkout, `dtolnay/rust-toolchain@stable` с `rustfmt, clippy`, `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, `EmbarkStudios/cargo-deny-action@v2` (licenses/bans/advisories).

- [ ] **Step 3: Написать падающий контрактный тест**

`crates/unidoc-model/tests/contract.rs`:
```rust
use unidoc_model::*;

#[test]
fn json_contract_round_trips_and_omits_empty_fields() {
    let mut doc = Document::new("unidoc", "file.pdf");
    let mut block = Block::paragraph("Hello", [1.0, 2.0, 3.0, 4.0]);
    block.runs = vec![TextRun { text: "Hello".into(), bold: true, ..Default::default() }];
    block.lines = vec![TextLine {
        text: "Hello".into(), bbox: [1.0, 2.0, 3.0, 4.0], runs: block.runs.clone(), ..Default::default()
    }];
    doc.pages.push(Page { number: 1, width: 595.28, height: 841.89, blocks: vec![block], ..Default::default() });
    let v = serde_json::to_value(&doc).unwrap();
    assert_eq!(v["schema"], "pdftoall-document/1");
    assert_eq!(v["engine"], "unidoc");
    assert_eq!(v["pages"][0]["blocks"][0]["kind"], "paragraph");
    assert_eq!(v["pages"][0]["blocks"][0]["runs"][0]["bold"], true);
    assert!(v["pages"][0].get("furniture").is_none());
    assert!(v["pages"][0]["blocks"][0].get("marker").is_none());
    let back: Document = serde_json::from_value(v).unwrap();
    assert_eq!(back, doc);
}

#[test]
fn image_asset_uses_base64_and_decodes_back() {
    let asset = ImageAsset { data: b"PNG".to_vec(), ext: "png".into(), width: 10, height: 20 };
    let v = serde_json::to_value(&asset).unwrap();
    assert_eq!(v["data_b64"], "UE5H");
    assert!(v.get("data").is_none());
    assert_eq!(serde_json::from_value::<ImageAsset>(v).unwrap(), asset);
}

#[test]
fn default_table_cell_has_colspan_and_rowspan_one() {
    let cell = TableCell::default();
    assert_eq!((cell.colspan, cell.rowspan), (1, 1));
    let v = serde_json::to_value(&cell).unwrap();
    assert_eq!(v["colspan"], 1);
    assert_eq!(v["rowspan"], 1);
}
```
`crates/unidoc-model/Cargo.toml`: deps `serde = { version = "1", features = ["derive"] }`, `base64 = "0.23"`; dev-dep `serde_json = "1"`.

- [ ] **Step 4: Запустить тест и убедиться, что он падает**

Run: `& $cargo test -p unidoc-model --test contract`
Expected: FAIL — `unidoc_model` types missing / compile error. Затем реализовать `crates/unidoc-model/src/lib.rs` (структуры, serde-атрибуты, base64-модуль, `Default`, `Block::new`, `Block::paragraph`, `Document::new`).

- [ ] **Step 5: Проверить и закоммитить**

Run:
```powershell
& $cargo fmt --all
& $cargo test -p unidoc-model
& $cargo clippy -p unidoc-model --all-targets -- -D warnings
& $cargo deny check licenses bans advisories
git add .; git commit -m "chore: scaffold unidoc-engine workspace and model contract"
git push -u origin main
```
Expected: все тесты PASS, `cargo deny` PASS, коммит и push прошли.

---

### Task 2: `unidoc-pdf` — PDFium, метаданные, размеры страниц, символы, рендер

**Files:**
- Create: `crates/unidoc-pdf/Cargo.toml`, `src/lib.rs`, `src/chars.rs`, `tests/extract.rs`
- Modify: workspace `Cargo.toml` (member)
- Create fixtures: `tests/fixtures/quarterly-review.pdf`, `tests/fixtures/corpus/01..07*.pdf` (копии из `..\PdfToAll\samples` и `..\PdfToAll\benchmarks\corpus`)

**Interfaces:**
- Consumes: `unidoc_model::{BBox, TextRun}`.
- Produces:
  - `PdfError { Io(String), Password, Open(String), Page(usize), Render(String), Decode(String) }` (Display + Error).
  - `PdfChar { text: String, bbox: BBox, font_name: String, font_size: f64, bold: bool, italic: bool, underline: bool, color: String }` (color `"#RRGGBB"`, default black `"#000000"`).
  - `PdfDoc`:
    - `pub fn open(path: &Path) -> Result<PdfDoc, PdfError>`; зашифрованный PDF → `PdfError::Password`, битый/не-PDF → `PdfError::Open`.
    - `pub fn title(&self) -> String`
    - `pub fn page_count(&self) -> usize`
    - `pub fn page_size(&self, page: usize) -> Result<(f64, f64), PdfError>` (0-based; out of range → `PdfError::Page`).
    - `pub fn chars(&self, page: usize) -> Result<Vec<PdfChar>, PdfError>`
    - `pub fn render(&self, page: usize, dpi: f32) -> Result<image::RgbImage, PdfError>`
  - `unidoc-pdf` зависит от `unidoc-model`, `pdfium-render = "0.9.8"`, `pdfium-bundled = "0.2"`, `lopdf`, `image = "0.25"`, `thiserror`; PDFium инициализируется один раз (bundled библиотека; переопределение `PDFIUM_PATH`); координаты PDFium bottom-left → top-left: `top = page_height - top`, `bottom = page_height - bottom`.
  - `bold`/`italic`: флаги шрифта PDFium, при недоступности — эвристики по имени (`bold|black|heavy|semibold|demi|-bd|bdit`, `italic|oblique|ital|-it|bdit`); `underline` из флага генерации? если недоступно — `false`; `color` из fill ARGB (`#RRGGBB`, alpha игнорируется).

- [ ] **Step 1: Скопировать фикстуры и создать крейт**

Run:
```powershell
New-Item -ItemType Directory -Force tests\fixtures\corpus | Out-Null
Copy-Item ..\PdfToAll\samples\quarterly-review.pdf tests\fixtures\
Copy-Item ..\PdfToAll\benchmarks\corpus\0*.pdf tests\fixtures\corpus\
```
`crates/unidoc-pdf/Cargo.toml`: зависимости выше; `unidoc-model = { path = "../unidoc-model" }`.

- [ ] **Step 2: Написать падающие тесты**

`crates/unidoc-pdf/tests/extract.rs`:
```rust
use std::path::PathBuf;
use unidoc_pdf::{PdfDoc, PdfError};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}

#[test]
fn reads_metadata_sizes_chars_and_fonts() {
    let pdf = PdfDoc::open(&fixture("quarterly-review.pdf")).unwrap();
    assert_eq!(pdf.page_count(), 3);
    assert_eq!(pdf.title(), "Quarterly Operations Review");
    let (w, h) = pdf.page_size(0).unwrap();
    assert!((w - 595.28).abs() < 0.5 && (h - 841.89).abs() < 0.5);
    let chars = pdf.chars(0).unwrap();
    assert!(chars.len() >= 590, "chars={}", chars.len());
    let q = chars.iter().find(|c| c.text == "Q" && c.font_size > 19.0).unwrap();
    assert!((q.bbox[0] - 62.69).abs() < 1.5 && (q.bbox[1] - 66.83).abs() < 1.5);
    assert!(q.bold, "Helvetica-Bold must be bold: {q:?}");
    assert_eq!(q.color, "#000000");
    assert!(chars.iter().any(|c| c.font_name.contains("ZapfDingbats")));
}

#[test]
fn scan_fixture_has_no_text_layer_and_renders() {
    let pdf = PdfDoc::open(&fixture("corpus/05_scan_cyrillic.pdf")).unwrap();
    let chars = pdf.chars(0).unwrap();
    assert!(chars.iter().filter(|c| !c.text.trim().is_empty()).count() < 10);
    let img = pdf.render(0, 72.0).unwrap();
    assert!((img.width() as i32 - 595).abs() <= 1);
    assert!((img.height() as i32 - 842).abs() <= 1);
    assert!(img.pixels().any(|p| p.0 != [255, 255, 255]));
}

#[test]
fn corrupt_or_missing_pdf_returns_error() {
    let missing = PdfDoc::open(&fixture("no-such.pdf"));
    assert!(matches!(missing, Err(PdfError::Io(_)) | Err(PdfError::Open(_))));
    let dir = std::env::temp_dir().join("unidoc-corrupt.pdf");
    std::fs::write(&dir, b"not a pdf").unwrap();
    assert!(matches!(PdfDoc::open(&dir), Err(PdfError::Open(_))));
    let _ = std::fs::remove_file(dir);
}
```

- [ ] **Step 3: Запустить тесты и убедиться, что они падают**

Run: `& $cargo test -p unidoc-pdf --test extract`
Expected: FAIL — crate/API отсутствует.

- [ ] **Step 4: Реализовать `PdfDoc`**

`src/chars.rs`: извлечение символов через PDFium text page API (`FPDFText_LoadPage`, `FPDFText_CountChars`, `FPDFText_GetUnicode`, `FPDFText_GetCharBox`, `FPDFText_GetFontInfo`, `FPDFText_GetFontSize`, `FPDFText_GetFillColor`, флаги/стиль шрифта); `src/lib.rs`: `PdfDoc` (единожды инициализируемый `Pdfium`, `open`, `title` из metadata `Title` (fallback `lopdf`), `page_*`, `render` через `FPDF_RenderPageBitmap` с белым фоном, RGBA→RGB). Запустить `& $cargo test -p unidoc-pdf` — PASS.

- [ ] **Step 5: Закоммитить**

```powershell
git add crates/unidoc-pdf Cargo.toml tests/fixtures
git commit -m "feat(pdf): extract metadata, page sizes, chars and rasterize pages"
```
Expected: коммит создан, тесты PASS.

---

### Task 3: `unidoc-pdf` — векторная графика, растровые картинки, рендер области

**Files:**
- Create: `crates/unidoc-pdf/src/graphics.rs`, `src/images.rs`, `tests/graphics.rs`
- Modify: `crates/unidoc-pdf/src/lib.rs`, `Cargo.toml` (dev-deps не нужны)

**Interfaces:**
- Consumes: `PdfDoc`, `unidoc_model::BBox`.
- Produces:
  - `GraphicKind { Line, Rect, Curve }`
  - `GraphicPrimitive { kind: GraphicKind, bbox: BBox, stroke_color: String, fill_color: String, stroke_width: f64 }` (`""` = нет цвета/не залито/без обводки)
  - `ExtractedImage { bbox: BBox, png: Vec<u8>, width: u32, height: u32 }`
  - `PdfDoc::graphics(&self, page: usize) -> Result<Vec<GraphicPrimitive>, PdfError>` — обход page objects PDFium (`FPDFPage_CountObjects`/`FPDFPage_GetObject`): path objects (сегменты → `Line`/`Rect`/`Curve`, bbox, stroke/fill RGB, width), игнорирование текстовых объектов; группировка/bbox в координатах top-left.
  - `PdfDoc::images(&self, page: usize) -> Result<Vec<ExtractedImage>, PdfError>` — image objects: bbox, декодированные пиксели → PNG (`image` crate), `width/height` пикселей.
  - `PdfDoc::render_region(&self, page: usize, bbox: BBox, dpi: f32) -> Result<image::RgbImage, PdfError>` — кроп по bbox (пункты, top-left), белый фон; пустой/невалидный bbox → `PdfError::Render`.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-pdf/tests/graphics.rs`:
```rust
use std::path::PathBuf;
use unidoc_pdf::{GraphicKind, PdfDoc};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}

#[test]
fn extracts_vector_table_lines_and_rects() {
    let pdf = PdfDoc::open(&fixture("corpus/03_tables.pdf")).unwrap();
    let graphics = pdf.graphics(0).unwrap();
    assert!(graphics.iter().filter(|g| g.kind == GraphicKind::Line).count() >= 10);
    assert!(graphics.iter().any(|g| !g.stroke_color.is_empty() || !g.fill_color.is_empty()));
    let (w, h) = pdf.page_size(0).unwrap();
    assert!(graphics.iter().all(|g| g.bbox[0] >= -1.0 && g.bbox[2] <= w + 1.0 && g.bbox[1] >= -1.0 && g.bbox[3] <= h + 1.0));
}

#[test]
fn extracts_embedded_scan_image() {
    let pdf = PdfDoc::open(&fixture("corpus/06_scan_english.pdf")).unwrap();
    let images = pdf.images(0).unwrap();
    assert_eq!(images.len(), 1);
    let img = &images[0];
    assert!(img.width > 100 && img.height > 100);
    let decoded = image::load_from_memory(&img.png).unwrap();
    assert_eq!((decoded.width(), decoded.height()), (img.width, img.height));
    assert!(img.bbox[2] > 500.0);
}

#[test]
fn sample_has_no_raster_images_and_region_render_is_smaller() {
    let pdf = PdfDoc::open(&fixture("quarterly-review.pdf")).unwrap();
    assert!(pdf.images(0).unwrap().is_empty());
    let full = pdf.render_region(0, [0.0, 0.0, 595.0, 842.0], 72.0).unwrap();
    let part = pdf.render_region(0, [50.0, 50.0, 250.0, 150.0], 72.0).unwrap();
    assert!(part.width() < full.width() / 2 && part.height() < full.height() / 4);
}
```
Примечание: тест `extracts_vector_table_lines_and_rects` должен проверять `graphics` независимо от того, как PDFium группирует линии: строка `assert!(...)` — проверять, что есть ≥10 линейных примитивов и хотя бы один непустой цвет обводки/заливки.

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-pdf --test graphics`
Expected: FAIL.

- [ ] **Step 3: Реализовать `graphics`, `images`, `render_region`**

Использовать path segments PDFium (`FPDFPath_CountSegments`, `FPDFPath_GetPathSegment`, `FPDFPageObj_GetBounds`, `FPDFPageObj_GetStrokeColor/GetFillColor/GetStrokeWidth`); для картинок — `FPDFPageObj_GetBounds` + `render_region` на 150 dpi (исходные пиксели через `FPDFImageObj_GetImageDataDecoded` не обязательны, если PNG из рендера; допустимо использовать `render_region`, но тогда `width/height` = размер PNG, а для скана 300 dpi достаточно 150). Для `render_region`: `FPDF_RenderPageBitmap` с матрицей масштаба `dpi/72` и смещением `-bbox.x0`, `-bbox.y0`; клип по размеру области.

- [ ] **Step 4: Проверить тесты и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-pdf
git add crates/unidoc-pdf
git commit -m "feat(pdf): extract vector primitives, images and region renders"
```
Expected: PASS.

---

### Task 4: `unidoc-layout` — символы → строки и runs, шрифты, маркеры

**Files:**
- Create: `crates/unidoc-layout/Cargo.toml`, `src/lib.rs`, `src/lines.rs`, `tests/lines.rs`
- Modify: workspace `Cargo.toml`

**Interfaces:**
- Consumes: `unidoc_model::{BBox, TextLine, TextRun}`, `unidoc_pdf::PdfChar`.
- Produces (`unidoc_layout::lines`):
  - `pub fn clean_font_name(raw: &str) -> String` — порт `ingest.py::_clean_font_name`.
  - `pub fn is_bold_font(name: &str) -> bool`, `pub fn is_italic_font(name: &str) -> bool` — порт `ingest.py`.
  - `pub fn lines_from_chars(chars: &[PdfChar]) -> Vec<TextLine>`:
    - группировка в строки по вертикальному перекрытию (`y_tol` ~ `4.5` или порт `ingest.py::_lines_from_chars`);
    - разбиение строки на отдельные `TextLine` при горизонтальном разрыве `> max(24.0, 3.0 * font_size)`;
    - слияние соседних символов в `TextRun` по (cleaned font_name, rounded font_size, bold, italic, underline, color); пробелы добавляются, если между bbox соседних символов разрыв больше половины пробела; хвостовые/ведущие пробелы в строке обрезаются;
    - `TextLine.text` = конкатенация runs, `bbox` = union, `font_size` = размер доминирующего по числу символов run, `bold`/`italic`/`color`/`font_name` — от доминирующего run; порядок строк сверху вниз, внутри строки слева направо;
    - маркеры ZapfDingbats/Symbol: `l→●, n→■, u→◆, m→□, q→❖, ¡→●, Ø→◆` с `font_name="Arial"`; пустые/whitespace-only символы не создают строк.
- `unidoc-layout` зависит от `unidoc-model`, `unidoc-pdf`, `image`.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-layout/tests/lines.rs`:
```rust
use unidoc_layout::lines::{clean_font_name, is_bold_font, is_italic_font, lines_from_chars};
use unidoc_pdf::PdfChar;

fn ch(text: &str, x: f64, top: f64, size: f64, font: &str) -> PdfChar {
    PdfChar {
        text: text.into(), bbox: [x, top, x + size * 0.5, top + size], font_name: font.into(),
        font_size: size, bold: false, italic: false, underline: false, color: "#000000".into(),
    }
}

#[test]
fn font_aliases_and_styles_follow_ingest_rules() {
    assert_eq!(clean_font_name("SegoeUI-Bold"), "Segoe UI");
    assert_eq!(clean_font_name("NimbusRomNo9L-Regu"), "Times New Roman");
    assert_eq!(clean_font_name("SFTT1000"), "Arial");
    assert_eq!(clean_font_name("NotoSans-Regular"), "Arial");
    assert_eq!(clean_font_name("ABCDEF+HelveticaNeue-Condensed"), "Arial Narrow");
    assert!(is_bold_font("Helvetica-Bold") && is_bold_font("BdIt"));
    assert!(is_italic_font("Times-Italic") && is_italic_font("BdIt"));
    assert!(!is_bold_font("Helvetica"));
}

#[test]
fn groups_runs_by_style_and_splits_at_large_horizontal_gaps() {
    let mut chars = vec![
        ch("A", 10.0, 20.0, 10.0, "Helvetica"),
        ch("B", 15.0, 20.0, 10.0, "Helvetica-Bold"),
        ch("C", 20.0, 20.0, 10.0, "Helvetica-Bold"),
    ];
    let lines = lines_from_chars(&chars);
    assert_eq!(lines.len(), 1);
    assert_eq!(lines[0].text, "ABC");
    assert_eq!(lines[0].runs.len(), 2);
    assert_eq!(lines[0].runs[0].font_name, "Arial");
    assert!(lines[0].runs[1].bold);
    assert!(lines[0].bold); // "BC" is the dominant run
    chars.push(ch("X", 200.0, 20.0, 10.0, "Helvetica"));
    let lines = lines_from_chars(&chars);
    assert_eq!(lines.len(), 2);
    assert_eq!(lines[0].text, "ABC");
    assert_eq!(lines[1].text, "X");
}

#[test]
fn maps_zapf_dingbats_bullet_glyph() {
    let mut c = ch("l", 30.0, 100.0, 12.0, "ZapfDingbats");
    c.font_name = "ZapfDingbats".into();
    let line = &lines_from_chars(&[c])[0];
    assert_eq!(line.text, "●");
    assert_eq!(line.runs[0].font_name, "Arial");
    assert_eq!(line.runs[0].font_size, 12.0);
}

#[test]
fn sample_pdf_produces_bold_heading_line() {
    let path = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/quarterly-review.pdf");
    let pdf = unidoc_pdf::PdfDoc::open(&path).unwrap();
    let lines = lines_from_chars(&pdf.chars(0).unwrap());
    let heading = lines.iter().find(|l| l.text.contains("Quarterly Operations Review")).unwrap();
    assert!(heading.bold);
    assert!((heading.font_size - 20.0).abs() < 0.6);
    assert_eq!(heading.font_name, "Arial");
    assert!(!heading.runs.is_empty());
}
```

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test lines`
Expected: FAIL.

- [ ] **Step 3: Реализовать `src/lines.rs`**

Портировать `_clean_font_name`, `_is_bold_font`, `_is_italic_font`, логику `_line_from_chars`/`_lines_from_chars`/`_merge_markers` из `..\PdfToAll\src\pdftoall\ingest.py`; пробелы: если `char.text` — пробел, добавлять « » когда разрыв по x > `0.3 * font_size`, иначе пропускать; пустые символы игнорировать. Буквы выравнивания/цвета брать из `PdfChar` как есть.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout Cargo.toml
git commit -m "feat(layout): group PDF chars into styled text lines"
```
Expected: PASS.

---

### Task 5: `unidoc-layout` — логические блоки и колонтитулы

**Files:**
- Create: `crates/unidoc-layout/src/blocks.rs`, `tests/blocks.rs`
- Modify: `crates/unidoc-layout/src/lib.rs` (`pub mod blocks;`)

**Interfaces:**
- Consumes: `unidoc_model::{Block, BlockKind, BBox, TextLine}`, `unidoc_layout::lines` (типы).
- Produces (`unidoc_layout::blocks`):
  - `pub fn body_size(lines: &[TextLine]) -> f64` — модальный размер, взвешенный по числу символов (порт `_body_size`; без строк → 10.0).
  - `pub fn match_list_marker(text: &str) -> Option<(String, String)>` — порт `_match_list_marker` (`"1."`, `"a)"`, `"•"`, `"- "`, `"– "`, `"— "` с правилами: `-5 градусов` и `*Equal` не списки, `— Привет, — сказал` не список; `-`/`–`/`—` → маркер `"•"`).
  - `pub fn heading_level(text: &str, default_level: u8) -> u8` — порт `_heading_level`: `2.1 ...` → `1 + число точек` (max 4), `ГЛАВА`/`CHAPTER` → 1, ВВЕДЕНИЕ/ЗАКЛЮЧЕНИЕ/СОДЕРЖАНИЕ/ОГЛАВЛЕНИЕ/... → 1, ALLCAPS ≥16 букв ≥2 слова → 1, иначе `default_level` (если 0/не 1..4 → 3).
  - `pub fn classify_lines(lines: &[TextLine], page_width: f64, page_height: f64) -> Vec<Block>` — порт `_blocks_from_lines`:
    - группировка последовательных строк в абзац (порт `_blocks_from_lines`): вертикальный gap `<= 0.95 * max(prev.size, line.size)`, `abs(line.size - prev.size) <= 0.6`, горизонтальное перекрытие `>= 35%` narrower (исключение: indented→margin), одинаковый bold (кроме переноса после `-`), одинаковый alignment hint, не начинать новый абзац с отступа по `starts_new_paragraph`; абзацы разных колонок не склеиваются;
    - склейка текста через пробел, перенос `-`/`¬` не добавляет пробел;
    - заголовок: `size >= 1.18 * body_size` → level 1 если ratio ≥1.55, 2 если ≥1.32, иначе 3; затем `heading_level`; жирная короткая (<140 символов, не заканчивается `.`/`-`/`–`/`—`, не metadata-строка) одиночная/группа → `heading` level 3;
    - список по `match_list_marker` → `kind=bullet`, `marker`, `text` без маркера, для одной строки `align="left"`; недостающая точка у нумерованного продолжения (`"2 ..."` после маркера `"1."` с отступом) — как в Python;
    - подпись: `size < 0.9 * body_size`, текст <80 символов и начинается с `figure|fig.|table|рис|табл` → `caption`;
    - TOC: если ≥3 строк с отточиями (`TOC_LEADER_RE`), каждая запись (с переносами) отдельным абзацем `toc=true` (left, без маркера/заголовка), как в Python;
    - `align` (`center`/`right`/`justify`/`left`) по bbox и page_width (порт `_block_alignment`: центр/правый край, justify для многострочных с ровными краями);
    - `first_line_indent` для многострочных justify/left абзацев (x0 первой строки минус медиана x0 остальных > max(4.0, 0.4*size));
    - поля блока: `text`, `bbox` union, `font_size` медиана, `bold`, `font_name` доминирующий, `color` доминирующий, `lines`, `runs` (склеенные runs строк, пробел между строками), `ocr_line=false`; `level` только у heading.
  - `pub fn separate_furniture(pages_lines: Vec<Vec<TextLine>>, page_heights: &[f64]) -> (Vec<Vec<TextLine>>, Vec<Vec<Block>>)` — порт `_strip_furniture`: `EDGE_BAND=0.08`; ключ `_furniture_key` (lowercase, whitespace collapse, `\d+ → #`); строки в верхней/нижней 8% полосе, чей ключ встречается на ≥2 страницах, удаляются; номер страницы по `PAGE_NUMBER_RE` (`page 2`, `2 / 10`, `стр. 3`, `2 of 10`, просто `2`) в полосе 12%/88% с числами ≤3 цифр удаляется; удалённые → `Block { kind: Footer, text, bbox, font_size, font_name, bold, italic, color, align:"left", .. }`. `classify_lines` вызывается после `separate_furniture`.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-layout/tests/blocks.rs`:
```rust
use unidoc_layout::blocks::{classify_lines, heading_level, match_list_marker, separate_furniture};
use unidoc_model::{BlockKind, TextLine, TextRun};

fn line(text: &str, x0: f64, top: f64, x1: f64, size: f64, bold: bool) -> TextLine {
    let run = TextRun { text: text.into(), font_name: "Arial".into(), font_size: size, bold, color: "#000000".into(), ..Default::default() };
    TextLine { text: text.into(), bbox: [x0, top, x1, top + size], font_size: size, font_name: "Arial".into(), bold, color: "#000000".into(), runs: vec![run], ..Default::default() }
}

#[test]
fn merges_paragraph_lines_and_classifies_headings() {
    let lines = vec![
        line("Annual Service Report", 60.0, 60.0, 300.0, 20.0, true),
        line("First paragraph line one.", 50.0, 100.0, 540.0, 10.0, false),
        line("continues on the next line.", 50.0, 113.0, 540.0, 10.0, false),
        line("Second paragraph starts after a gap.", 50.0, 150.0, 540.0, 10.0, false),
    ];
    let blocks = classify_lines(&lines, 595.0, 842.0);
    assert_eq!(blocks[0].kind, BlockKind::Heading);
    assert_eq!(blocks[0].level, 1);
    assert_eq!(blocks[0].text, "Annual Service Report");
    assert_eq!(blocks.len(), 3);
    assert_eq!(blocks[1].kind, BlockKind::Paragraph);
    assert!(blocks[1].text.contains("first paragraph line one. continues"));
    assert_eq!(blocks[1].lines.len(), 2);
    assert!(blocks.iter().all(|b| !b.ocr_line));
}

#[test]
fn list_markers_and_non_lists() {
    assert_eq!(match_list_marker("• Replace the form"), Some(("•".into(), "Replace the form".into())));
    assert_eq!(match_list_marker("1. First item"), Some(("1.".into(), "First item".into())));
    assert_eq!(match_list_marker("а) letter item"), Some(("а)".into(), "letter item".into())));
    assert!(match_list_marker("-5 градусов").is_none());
    assert!(match_list_marker("*Equal contribution").is_none());
    assert!(match_list_marker("— Привет, — сказал он").is_none());
    let blocks = classify_lines(&[line("• Replace the form", 50.0, 100.0, 300.0, 10.0, false)], 595.0, 842.0);
    assert_eq!(blocks[0].kind, BlockKind::Bullet);
    assert_eq!(blocks[0].marker, "•");
    assert_eq!(blocks[0].text, "Replace the form");
}

#[test]
fn heading_levels_captions_and_bold_short_lines() {
    assert_eq!(heading_level("2.1 Details", 3), 2);
    assert_eq!(heading_level("2.1.3 Deep", 3), 3);
    assert_eq!(heading_level("ГЛАВА 2", 3), 1);
    let lines = vec![
        line("Body text goes here.", 50.0, 100.0, 400.0, 10.0, false),
        line("2.1 Details", 50.0, 130.0, 200.0, 13.0, true),
        line("Table 1. Results", 50.0, 160.0, 200.0, 8.5, false),
        line("Important note", 50.0, 190.0, 200.0, 10.0, true),
    ];
    let blocks = classify_lines(&lines, 595.0, 842.0);
    assert_eq!((blocks[1].kind, blocks[1].level), (BlockKind::Heading, 2));
    assert_eq!(blocks[2].kind, BlockKind::Caption);
    assert_eq!((blocks[3].kind, blocks[3].level), (BlockKind::Heading, 3));
}

#[test]
fn repeated_edge_headers_and_page_numbers_go_to_furniture() {
    let body = |p: usize| vec![
        line(&format!("Annual Report 202{}", p), 200.0, 20.0, 400.0, 8.0, false),
        line("Main body paragraph.", 50.0, 300.0, 500.0, 10.0, false),
        line(&format!("{}", p + 1), 290.0, 810.0, 305.0, 9.0, false),
    ];
    let (cleaned, furniture) = separate_furniture(vec![body(0), body(1), body(2)], &[842.0, 842.0, 842.0]);
    assert!(cleaned.iter().all(|p| p.len() == 1));
    assert!(furniture.iter().all(|p| p.len() == 2));
    assert!(furniture[0].iter().all(|b| b.kind == BlockKind::Footer));
    assert!(furniture[0][0].text.starts_with("Annual Report"));
}
```

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test blocks`
Expected: FAIL.

- [ ] **Step 3: Реализовать `src/blocks.rs`**

Портировать соответствующие функции `ingest.py` (`_blocks_from_lines`, `_block_alignment`, `_line_alignment_hint`, `_strip_furniture`, `_heading_level`, `_match_list_marker`, `_body_size`), заменив python regex на `regex` crate или ручной разбор (добавить `regex = "1"` при необходимости — MIT/Apache). Важно: не использовать `ocr_line=true`.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout
git commit -m "feat(layout): classify lines into blocks and strip furniture"
```
Expected: PASS.

---

### Task 6: `unidoc-layout` — таблицы из векторной графики

**Files:**
- Create: `crates/unidoc-layout/src/tables.rs`, `tests/tables.rs`
- Modify: `crates/unidoc-layout/src/lib.rs` (`pub mod tables; pub fn point_in_bbox(...) -> bool`)

**Interfaces:**
- Consumes: `unidoc_pdf::{GraphicPrimitive, GraphicKind, PdfChar}`, `unidoc_model::{Block, BlockKind, BBox, Table, TableCell, TextRun}`.
- Produces:
  - `pub fn point_in_bbox(bbox: &BBox, x: f64, y: f64, pad: f64) -> bool` (в корне `unidoc_layout`).
  - `pub fn extract_vector_tables(primitives: &[GraphicPrimitive], chars: &[PdfChar], page_width: f64, page_height: f64) -> Vec<Block>`:
    - линии/тонкие прямоугольники (`min(w,h) <= 3pt` или `Line`; у `Line` bbox может быть нулевой высоты/ширины, координата оси — центр/край bbox) разбить на горизонтальные/вертикальные сегменты; кластелировать координаты с допуском 1.0 pt (порт `ocr_layout.py::detect_table_grids`/`_cluster_edges` и `ingest.py::_extract_table`); белые заливки без обводки (`fill_color` ≥ #F5F5F5 и пустой `stroke_color`) игнорировать как границы/заливки;
    - таблица = связная область с ≥2 горизонтальными и ≥2 вертикальными линиями, пересекающимися/касающимися; `col_edges`/`row_edges` — отсортированные кластеры; `bbox` = union по краям;
    - объединения: для строки (горизонтальной полосы) внутренняя вертикальная линия считается отсутствующей, если не покрывает ≥60% высоты полосы → `colspan`; для колонки внутренняя горизонтальная отсутствует, если не покрывает ≥60% ширины → `rowspan`; в `cells: Vec<Vec<Option<TableCell>>>` продолжения — `None`, у левой/верхней ячейки `colspan`/`rowspan`;
    - текст ячеек: `PdfChar` внутри bbox ячейки (pad=1.0), склейка строк по вертикали, `text` = cell_visual_text (строки через `\n`), `runs` — TextRun с inline-стилями по символам (как `ingest.py::_extract_table`), `font_name/size/bold/italic/color` — доминирующие, `align` (`left`/`center`/`right`), `pad_left/right/top/bottom` по зазорам, `rotation` = 0/90/270 (порт логики `TableCell.rotation`, если у символов повёрнутые глифы);
    - заливки: `GraphicPrimitive::Rect` с заполнением, попавший в ячейку (перекрытие ≥60% площади) → `cell.fill`; границы: цвет/ширина самых частых линий → `Table.border_color`/`border_width`;
    - `Block { kind: Table, bbox: table.bbox, table: Some(...) }`, `rows` — прямоугольная сетка строк (после раскрытия span-ов), `text=""`.
    - Таблица без достаточного числа линий → пустой Vec (не создавать таблицу из одиночного правила/подчёркивания).

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-layout/tests/tables.rs`:
```rust
use std::path::PathBuf;
use unidoc_layout::tables::extract_vector_tables;
use unidoc_model::BlockKind;
use unidoc_pdf::{GraphicKind, GraphicPrimitive, PdfChar, PdfDoc};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}
fn prim(kind: GraphicKind, b: [f64; 4], stroke: &str, fill: &str, width: f64) -> GraphicPrimitive {
    GraphicPrimitive { kind, bbox: b, stroke_color: stroke.into(), fill_color: fill.into(), stroke_width: width }
}
fn ch(text: &str, x: f64, top: f64, size: f64) -> PdfChar {
    PdfChar { text: text.into(), bbox: [x, top, x + size * 0.5, top + size], font_name: "Helvetica".into(),
        font_size: size, bold: false, italic: false, underline: false, color: "#000000".into() }
}

#[test]
fn vector_table_merges_fills_and_cells() {
    let mut g = vec![
        prim(GraphicKind::Line, [0.0, 0.0, 300.0, 0.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [0.0, 100.0, 300.0, 100.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [0.0, 50.0, 300.0, 50.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [0.0, 0.0, 0.0, 100.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [300.0, 0.0, 300.0, 100.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [100.0, 0.0, 100.0, 100.0], "#000000", "", 0.5),
        prim(GraphicKind::Line, [200.0, 50.0, 200.0, 100.0], "#000000", "", 0.5),
        prim(GraphicKind::Rect, [0.0, 0.0, 300.0, 50.0], "", "#DBEAFE", 0.0),
    ];
    let chars = vec![
        ch("A", 10.0, 15.0, 10.0), ch("B", 110.0, 15.0, 10.0),
        ch("1", 10.0, 65.0, 10.0), ch("2", 110.0, 65.0, 10.0), ch("3", 210.0, 65.0, 10.0),
    ];
    let tables = extract_vector_tables(&g, &chars, 595.0, 842.0);
    assert_eq!(tables.len(), 1);
    assert_eq!(tables[0].kind, BlockKind::Table);
    let t = tables[0].table.as_ref().unwrap();
    assert_eq!(t.col_edges, vec![0.0, 100.0, 200.0, 300.0]);
    assert_eq!(t.row_edges, vec![0.0, 50.0, 100.0]);
    assert_eq!(t.cells.len(), 2);
    assert_eq!(t.cells[0][1].as_ref().unwrap().colspan, 2);
    assert!(t.cells[0][2].is_none());
    assert_eq!(t.cells[0][1].as_ref().unwrap().text, "B");
    assert_eq!(t.cells[0][1].as_ref().unwrap().fill, "#DBEAFE");
    assert_eq!(t.cells[1][2].as_ref().unwrap().text, "3");
}

#[test]
fn single_rule_is_not_a_table() {
    let g = vec![prim(GraphicKind::Line, [50.0, 100.0, 300.0, 100.0], "#000000", "", 0.5)];
    assert!(extract_vector_tables(&g, &[], 595.0, 842.0).is_empty());
}

#[test]
fn extracts_both_tables_from_fixture() {
    let pdf = PdfDoc::open(&fixture("corpus/03_tables.pdf")).unwrap();
    let tables = extract_vector_tables(&pdf.graphics(0).unwrap(), &pdf.chars(0).unwrap(), 595.28, 841.89);
    assert_eq!(tables.len(), 2);
    let t0 = tables[0].table.as_ref().unwrap();
    assert_eq!(t0.rows.len(), 5);
    assert_eq!(t0.col_edges.len(), 5);
    assert_eq!(t0.rows[0], vec!["Quarter", "Revenue", "Costs", "Margin"]);
    assert_eq!(t0.rows[4][0], "Q4");
    assert!(t0.cells[0][0].as_ref().unwrap().bold);
    let t1 = tables[1].table.as_ref().unwrap();
    assert_eq!(t1.rows.len(), 4);
    assert_eq!(t1.rows[0], vec!["Region", "Open deals", "Value"]);
}
```

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test tables`
Expected: FAIL.

- [ ] **Step 3: Реализовать `src/tables.rs`**

Портировать геометрию из `..\PdfToAll\src\pdftoall\ingest.py::_extract_table` и `ocr_layout.py::detect_table_grids/_grid_to_table` (только векторная часть). Начать с кластеризации линий и построения сетки; затем объединения, текст/стили, заливки. Если PDFium отдаёт толстые прямоугольные линии как `Rect`, трактовать прямоугольник с `min(w,h) <= 3` как линию по его длинной оси; `Line` с `fill_color` не заполняет.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout
git commit -m "feat(layout): extract tables from vector PDF grids"
```
Expected: PASS.

---

### Task 7: `unidoc-layout` — колонки и порядок чтения

**Files:**
- Create: `crates/unidoc-layout/src/columns.rs`, `tests/columns.rs`
- Modify: `crates/unidoc-layout/src/lib.rs` (`pub mod columns;`)

**Interfaces:**
- Consumes: `unidoc_model::{Block, BlockKind, TextLine}`, `unidoc_layout::lines::lines_from_chars`, `unidoc_pdf::PdfDoc` (в тестах).
- Produces (`unidoc_layout::columns`):
  - `pub fn detect_column_count(lines: &[TextLine], page_width: f64) -> usize` — порт `convert.py::_detect_column_count`: occupancy-профиль 100 бинов по ширине (1% = page_width/100), считать не-пробельные символы/слова строк; порог 25% пика; серии ≥3 бинов; колонка должна иметь ≥5 слов и ≥30% слов самой большой колонки; результат ≥1.
  - `pub fn column_ranges(lines: &[TextLine], page_width: f64) -> Vec<(f64, f64)>` — x-диапазоны колонок (в пунктах) из того же профиля.
  - `pub fn reading_order(blocks: Vec<Block>, page_width: f64) -> Vec<Block>`:
    - полноширинный блок: ширина ≥ 0.72 * page_width ИЛИ пересекает центры ≥2 колонок (если колонок ≥2); такие блоки — разделители полос (band splitter), сохраняют вертикальное место в потоке;
    - между разделителями (полоса) блоки сортируются по колонкам: сначала все блоки левой колонки сверху вниз, затем правой и т.д.; блок, не попавший в колонку (например, `image`/`table` без колонок), сортируется по `top` и не ломает порядок;
    - подписи (`caption`) и сноски: если блок уже внутри полосы, он остаётся в своей колонке по `top`; полноширинная подпись — разделитель;
    - при `column_count == 1` — сортировка по `(top, x0)`; стабильность: при равных ключах сохранять исходный порядок; блоки `footer` не переупорядочивать (они не попадают сюда).
    - страницы с одной колонкой и таблицами: сортировка по top не должна ломать таблицу/абзацы; соседние блоки в одной колонке сохраняют порядок.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-layout/tests/columns.rs`:
```rust
use std::path::PathBuf;
use unidoc_layout::columns::{detect_column_count, reading_order};
use unidoc_layout::lines::lines_from_chars;
use unidoc_model::{Block, BlockKind, TextLine};
use unidoc_pdf::PdfDoc;

fn block(text: &str, x0: f64, top: f64, x1: f64, bottom: f64) -> Block {
    Block::paragraph(text, [x0, top, x1, bottom])
}
fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}

#[test]
fn two_column_reading_order_reads_left_then_right() {
    let blocks = vec![
        block("R1", 320.0, 100.0, 540.0, 112.0),
        block("L1", 50.0, 100.0, 280.0, 112.0),
        block("R2", 320.0, 200.0, 540.0, 212.0),
        block("L2", 50.0, 200.0, 280.0, 212.0),
        block("L3", 50.0, 300.0, 280.0, 312.0),
    ];
    let ordered = reading_order(blocks, 595.0);
    let texts: Vec<_> = ordered.iter().map(|b| b.text.as_str()).collect();
    assert_eq!(texts, vec!["L1", "L2", "L3", "R1", "R2"]);
}

#[test]
fn spanning_heading_and_figure_split_bands() {
    let mut fig = block("", 50.0, 180.0, 540.0, 260.0);
    fig.kind = BlockKind::Image;
    let blocks = vec![
        block("Right body", 320.0, 300.0, 540.0, 312.0),
        block("Left body", 50.0, 300.0, 280.0, 312.0),
        fig,
        block("Right intro", 320.0, 100.0, 540.0, 112.0),
        block("Left intro", 50.0, 100.0, 280.0, 112.0),
        block("Full width title", 50.0, 40.0, 540.0, 60.0),
        block("Right tail", 320.0, 400.0, 540.0, 412.0),
    ];
    let ordered = reading_order(blocks, 595.0);
    let texts: Vec<_> = ordered.iter().map(|b| b.text.as_str()).collect();
    assert_eq!(texts, vec!["Full width title", "Left intro", "Right intro", "", "Left body", "Right body", "Right tail"]);
}

#[test]
fn three_column_reading_order() {
    let blocks = vec![
        block("C2", 220.0, 100.0, 390.0, 112.0),
        block("C3", 405.0, 100.0, 560.0, 112.0),
        block("C1", 30.0, 100.0, 190.0, 112.0),
    ];
    let ordered = reading_order(blocks, 595.0);
    assert_eq!(ordered.iter().map(|b| b.text.as_str()).collect::<Vec<_>>(), vec!["C1", "C2", "C3"]);
}

#[test]
fn detects_columns_on_corpus_fixtures() {
    for (name, expected) in [("corpus/02_two_column.pdf", 2), ("corpus/07_three_column.pdf", 3)] {
        let pdf = PdfDoc::open(&fixture(name)).unwrap();
        let lines = lines_from_chars(&pdf.chars(0).unwrap());
        assert_eq!(detect_column_count(&lines, 595.28), expected, "{name}");
    }
    let single: Vec<_> = (0..12).map(|i| {
        let mut l = TextLine::default();
        l.text = format!("Single column body line number {i} with enough words.");
        l.bbox = [50.0, 100.0 + i as f64 * 12.0, 540.0, 110.0 + i as f64 * 12.0];
        l
    }).collect();
    assert_eq!(detect_column_count(&single, 595.28), 1);
}
```

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test columns`
Expected: FAIL.

- [ ] **Step 3: Реализовать `src/columns.rs`**

Профиль occupancy: для каждой `TextLine` разбить текст на слова; каждое слово (bbox? у `TextLine` общий bbox — использовать долю символов по x внутри bbox: считать каждый непробельный символ с равномерным шагом по ширине строки или слова из `runs` с их bbox? В `TextLine` bbox общий; порт `_detect_column_count` в Python считает слова pdfplumber с координатами. В Rust для `TextLine` используем эвристику: разбить строку на слова, распределить их по x пропорционально длине слова в пределах `line.bbox.x0..x1`; это даёт профиль для синтетики и фикстур. Для более точного совпадения допускается добавить в `TextLine`/`TextRun`? Не менять контракт: используем пропорциональное распределение; тесты на 02/07 проверить и при необходимости откалибровать (можно вычислять профиль по `runs` с учётом длины текста, но bbox runs в модели общий). Пропорциональное распределение должно дать ожидаемые 2/3/1.

`reading_order`: реализовать описанное правило; при `column_ranges` пустых (одна колонка) сортировка по top/x0. `detect_column_count` должен возвращать 1 для документа без колонок.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout
git commit -m "feat(layout): detect columns and reorder blocks for reading order"
```
Expected: PASS.

---

### Task 8: `unidoc-ocr` — декодирование изображений

**Files:**
- Create: `crates/unidoc-ocr/Cargo.toml`, `src/lib.rs`, `src/image_input.rs`, `tests/image_input.rs`
- Create: `scripts/make_test_fixtures.py` (dev-only), generated `tests/fixtures/images/*` (png/jpg/exif/tiff/gif/webp/bmp)
- Modify: workspace `Cargo.toml`

**Interfaces:**
- Consumes: `image::{RgbImage}`, `unidoc_model::BBox`.
- Produces (`unidoc_ocr`, всё реэкспортируется из `lib.rs`):
  - `OcrError { Image(String), MissingModel(String), Model(String), Inference(String) }` (Display + Error).
  - `DecodedFrame { pub rgb: image::RgbImage, pub original: Option<OriginalBytes> }`
  - `OriginalBytes { pub bytes: Vec<u8>, pub ext: String }` (`"png"` | `"jpg"`).
  - `pub fn decode_image_file(path: &Path) -> Result<Vec<DecodedFrame>, OcrError>`:
    - форматы: PNG, JPEG, WebP, BMP, TIFF (включая многостраничный через `tiff` crate), GIF (все кадры `GifDecoder`), а также любой формат, который декодирует `image`; ошибки декода → `OcrError::Image("cannot read image ...")`;
    - EXIF orientation (JPEG/TIFF) через `kamadak-exif`: 1/0 — как есть, 2 — flip horizontal, 3 — rotate 180, 4 — flip vertical, 5 — transpose, 6 — rotate 90 CW, 7 — transverse, 8 — rotate 90 CCW; для TIFF/GIF/WebP EXIF-ориентации может не быть;
    - прозрачность (RGBA/LA/Palette с alpha) накладывается на белый фон (пиксель = alpha-blend с (255,255,255)); результат RGB8;
    - `original` = `Some` только если файл одно-кадровый, без EXIF-поворота (orientation 1/отсутствует), без прозрачности/альфа-канала и формат PNG/JPEG — сохранять исходные байты и `ext`; иначе `None` (движок закодирует `rgb` в PNG).
    - многостраничный TIFF: каждый кадр → отдельный `DecodedFrame` (в порядке кадров), `original=None`.
- Зависимости `unidoc-ocr`: `unidoc-model`, `image = { version = "0.25", features = ["png","jpeg","webp","bmp","gif","tiff"] }`, `tiff = "0.11"`, `kamadak-exif = "0.6"`, `ort = { version = "2.0.0-rc.15", features = ["download-binaries"] }`, `sha2`, `serde`/`serde_json`, `thiserror`; `unidoc-pdf` в dev-deps (для рендера скана в тестах Task 9).

- [ ] **Step 1: Сгенерировать фикстуры изображений**

`scripts/make_test_fixtures.py` (запуск из PdfToAll venv, `Pillow`, `tifffile` не нужен — Pillow сохраняет multi-frame TIFF/GIF):
- `tests/fixtures/images/sample.png` — 40×20 RGB (левая половина красная, правая синяя);
- `sample.jpg` — те же 40×20;
- `rotated_exif.jpg` — сохранить 40×20, затем вписать EXIF Orientation=6 (через `piexif` нет — использовать Pillow `Image.Exif`: `exif = Image.Exif(); exif[0x0112]=6; img.save(..., exif=exif)`);
- `alpha.png` — 20×10 RGBA, левая половина (255,0,0,255), правая (0,0,255,0) (прозрачная);
- `multi.tiff` — 2 кадра 30×20: кадр 0 красный, кадр 1 синий;
- `multi.gif` — 2 кадра 30×20 (красный/синий, palette);
- `sample.webp` — 30×20 (если Pillow поддерживает WebP; иначе сохранить только BMP/PNG и отметить в README);
- `sample.bmp` — 30×20;
- `corrupt.png` — случайные байты (10 байт).
Команда запуска:
```powershell
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" scripts\make_test_fixtures.py
```

- [ ] **Step 2: Написать падающие тесты**

`crates/unidoc-ocr/tests/image_input.rs`:
```rust
use std::path::{Path, PathBuf};
use unidoc_ocr::decode_image_file;
use unidoc_ocr::OcrError;

fn img(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/images").join(name)
}

#[test]
fn decodes_common_formats_and_preserves_original_bytes() {
    for (name, w, h) in [("sample.png", 40, 20), ("sample.jpg", 40, 20), ("sample.webp", 30, 20), ("sample.bmp", 30, 20)] {
        let frames = decode_image_file(&img(name)).unwrap();
        assert_eq!(frames.len(), 1, "{name}");
        assert_eq!((frames[0].rgb.width(), frames[0].rgb.height()), (w, h), "{name}");
        if name.ends_with(".png") || name.ends_with(".jpg") {
            let original = frames[0].original.as_ref().unwrap();
            assert_eq!(original.bytes, std::fs::read(img(name)).unwrap());
            assert_eq!(original.ext, if name.ends_with(".jpg") { "jpg" } else { "png" });
        } else {
            assert!(frames[0].original.is_none(), "{name}");
        }
    }
}

#[test]
fn exif_orientation_is_applied_and_original_dropped() {
    let frames = decode_image_file(&img("rotated_exif.jpg")).unwrap();
    assert_eq!(frames.len(), 1);
    assert_eq!((frames[0].rgb.width(), frames[0].rgb.height()), (20, 40));
    assert!(frames[0].original.is_none());
}

#[test]
fn transparent_png_flattens_onto_white() {
    let frames = decode_image_file(&img("alpha.png")).unwrap();
    let p = frames[0].rgb.get_pixel(15, 5);
    assert_eq!(p.0, [255, 255, 255]);
    assert!(frames[0].original.is_none());
    assert_eq!(frames[0].rgb.get_pixel(3, 5).0, [255, 0, 0]);
}

#[test]
fn multipage_tiff_and_gif_decode_all_frames() {
    let tiff = decode_image_file(&img("multi.tiff")).unwrap();
    assert_eq!(tiff.len(), 2);
    assert_eq!((tiff[0].rgb.width(), tiff[0].rgb.height()), (30, 20));
    assert!(tiff.iter().all(|f| f.original.is_none()));
    let gif = decode_image_file(&img("multi.gif")).unwrap();
    assert_eq!(gif.len(), 2);
    assert_eq!(gif[0].rgb.get_pixel(5, 5).0[0] > 200, true);
}

#[test]
fn corrupt_image_is_clear_error() {
    let err = decode_image_file(&img("corrupt.png")).unwrap_err();
    assert!(matches!(err, OcrError::Image(_)));
    assert!(err.to_string().contains("cannot read image"));
}
```
(Поправить ожидаемые размеры в `decodes_common_formats`: `sample.png/jpg` — 40×20, `sample.bmp` — 30×20; не использовать `.or_else` в финальном тесте, разделить assert-ы по имени файла.)

- [ ] **Step 3: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-ocr --test image_input`
Expected: FAIL (crate отсутствует). Реализовать `src/image_input.rs` и `src/lib.rs` с пустым `mod ocr`? Для Task 8 достаточно `image_input`; `ocr` модуль добавится в Task 9.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-ocr
git add crates/unidoc-ocr Cargo.toml scripts/make_test_fixtures.py tests/fixtures/images
git commit -m "feat(ocr): decode images with EXIF, alpha flattening and multipage frames"
```
Expected: PASS.

---

### Task 9: `unidoc-ocr` — манифест моделей, ONNX OCR (детектор, классификатор, распознаватели)

**Files:**
- Create: `crates/unidoc-ocr/src/models.rs`, `src/ocr.rs`, `src/detect.rs`, `src/recognize.rs`, `src/classify.rs`
- Create: `models/manifest.json`, `models/README.md`, `scripts/fetch_models.py`
- Modify: `crates/unidoc-ocr/src/lib.rs`, `.github/workflows/ci.yml` (шаг загрузки моделей), `.gitignore`
- Create: `crates/unidoc-ocr/tests/ocr.rs`

**Interfaces:**
- Consumes: `image::RgbImage`, `unidoc_model::BBox`, `unidoc_pdf` (dev-dep для рендера фикстур).
- Produces (`unidoc_ocr`; `OcrEngine`, `OcrLine`, `OcrError`, `ModelManifest`, `ModelSpec`, `resolve_models_dir`, `ctc_decode` реэкспортируются из `lib.rs`):
  - `ModelManifest { version: u32, models: Vec<ModelSpec> }` (Deserialize), `ModelSpec { name: String, kind: String /* "det"|"cls"|"rec"|"dict" */, file: String, sha256: String, bytes: u64, license: String, source: String, dict: Option<String> }` (`dict` у `rec` — имя файла словаря из manifest-записи `kind="dict"`; у `dict` — `None`).
  - `pub fn resolve_models_dir(explicit: Option<&Path>) -> Result<PathBuf, OcrError>`: explicit → env `UNIDOC_MODELS_DIR` → `<exe_dir>/models` → `<exe_dir>/../models` → cwd `models`; искать `manifest.json`; если не найден — `OcrError::MissingModel` с перечислением проверенных путей и подсказкой `scripts/fetch_models.py`.
  - `OcrLine { text: String, bbox: BBox, quad: [[f64; 2]; 4], angle: f32, confidence: f32 }` — bbox/quad в пикселях ВХОДНОГО изображения (top-left), `angle` — угол (0/90/180/270), применённый для выравнивания текста.
  - `OcrEngine`:
    - `pub fn load(models_dir: &Path) -> Result<OcrEngine, OcrError>` — читает manifest, проверяет наличие файлов и SHA-256 (через `sha2`), загружает `det` (1 шт), `cls` (1 шт), `rec` (1+ шт: `rec_cyrillic`, `rec_latin`), словари (`dict`, по строкам; если файла словаря нет — ошибка).
    - `pub fn lines(&self, image: &RgbImage) -> Result<Vec<OcrLine>, OcrError>`:
      1. ориентация страницы: уменьшить изображение до длинной стороны ~640 px; для каждого поворота 0/90/180/270 прогнать детектор; выбрать поворот с максимальным числом горизонтальных боксов (`w >= 1.5*h`, score ≥0.5); повернуть изображение в выбранную ориентацию (запомнить `rot`); при 0 боксов — вернуть пустой Vec;
      2. DBNet: длинная сторона ≤960 px, кратность 32 (pad), ImageNet mean/std, вход NCHW f32; выход probability map; бинаризация порог 0.3, компоненты связности 8-neighbor, `box_thresh=0.6` (средняя вероятность внутри бокса), unclip ratio 1.5 (расширение бокса на `area*ratio/perimeter`; минимум сторона 3px, отбросить боксы <3px или площадь <16 px²), сортировка top→bottom, left→right;
      3. `cls`: для каждого бокса кроп, resize 48×192? (по фактическому входу модели), 2 класса 0°/180°; если класс 180° и score >0.9 — повернуть кроп на 180°;
      4. `rec` для каждого бокса и каждого recognizer: кроп с небольшим padding (2%), resize по высоте 48 (aspect сохранять, ширина ≤ max модели, например 960), normalize `(x/255 - 0.5)/0.5`, NCHW f32; CTC greedy decode: argmax по классам во времени, схлопнуть повторы, убрать blank (индекс 0), текст по словарю (`dict.get(idx-1)` если словарь с blank добавлен; в PP-OCR CTC blank=0, словарь начинается с индекса 1); confidence = среднее max-вероятностей по неповторяющимся шагам; выбрать лучший результат по confidence среди recognizers; пустой текст отбросить;
      5. bbox/quad бокса перевести обратно в координаты исходного изображения (обратный поворот `rot`), `angle = rot`.
      6. Порог пустых/мусорных строк: отбросить тексты из одних пробелов/пунктуации; обрезать пробелы.
  - `pub fn ctc_decode(logits: &[Vec<f32>], dict: &[String]) -> (String, f32)` — публичная чистая функция для тестов (каждый внешний Vec — распределение вероятностей по классам в шаге времени; `dict[0]` = blank-строка `""`).
  - `models/manifest.json`: минимум 4 модели (`det`, `cls`, `rec_cyrillic`, `rec_latin`) + словари (`kind="dict"`, тоже с `source` URL и `sha256`); выбрать конкретные проверенные ONNX-веса PP-OCR (PaddleOCR/RapidOCR, Apache-2.0), для каждой указать `source` URL, `license: "Apache-2.0"`, `sha256` (64 hex), `bytes`; `scripts/fetch_models.py --out models` скачивает все записи manifest, проверяет размер и SHA-256, кладёт в `models/<file>`; модели не коммитить. Если для кириллицы+латиницы найдена одна общая rec-модель, допустимо `rec` 1 шт вместо 2 — тесты ниже должны проходить.
  - `models/README.md`: таблица модель → лицензия → источник → SHA-256 → размер; заметка, что код PaddleOCR/RapidOCR не используется, только веса Apache-2.0.

- [ ] **Step 1: Написать падающие unit-тесты без моделей**

`crates/unidoc-ocr/tests/ocr.rs`:
```rust
use std::path::PathBuf;
use unidoc_ocr::{ctc_decode, resolve_models_dir, OcrEngine, OcrError};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}
fn models_dir() -> Option<PathBuf> {
    std::env::var_os("UNIDOC_MODELS_DIR").map(PathBuf::from).filter(|p| p.join("manifest.json").exists())
}

#[test]
fn ctc_greedy_decode_collapses_repeats_and_drops_blank() {
    let dict: Vec<String> = ["", "a", "b"].iter().map(|s| s.to_string()).collect();
    let logits = vec![
        vec![0.05, 0.90, 0.05],
        vec![0.05, 0.90, 0.05],
        vec![0.05, 0.05, 0.90],
        vec![0.05, 0.05, 0.90],
        vec![0.90, 0.05, 0.05],
    ];
    let (text, conf) = ctc_decode(&logits, &dict);
    assert_eq!(text, "ab");
    assert!((conf - 0.9).abs() < 0.05);
}

#[test]
fn manifest_has_permissive_models_and_hashes() {
    let manifest_path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../models/manifest.json");
    let manifest: unidoc_ocr::ModelManifest = serde_json::from_str(&std::fs::read_to_string(manifest_path).unwrap()).unwrap();
    assert_eq!(manifest.models.iter().filter(|m| m.kind == "det").count(), 1);
    assert_eq!(manifest.models.iter().filter(|m| m.kind == "cls").count(), 1);
    assert!(manifest.models.iter().filter(|m| m.kind == "rec").count() >= 1);
    assert!(manifest.models.iter().any(|m| m.kind == "dict"));
    for m in &manifest.models {
        assert_eq!(m.sha256.len(), 64, "{}", m.name);
        assert!(m.bytes > 0, "{}", m.name);
        assert!(matches!(m.license.as_str(), "Apache-2.0" | "MIT" | "BSD-3-Clause"), "{}", m.license);
        assert!(m.source.starts_with("https://"), "{}", m.name);
    }
}

#[test]
fn missing_models_error_lists_help() {
    let dir = std::env::temp_dir().join("unidoc-empty-models");
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let err = OcrEngine::load(&dir).unwrap_err();
    assert!(matches!(err, OcrError::MissingModel(_)));
    assert!(err.to_string().contains("fetch_models.py"));
    assert!(resolve_models_dir(Some(&dir)).is_err());
}

#[test]
fn recognizes_cyrillic_and_english_scan_fixtures() {
    let Some(dir) = models_dir() else { eprintln!("skip: UNIDOC_MODELS_DIR with models not set"); return; };
    let engine = OcrEngine::load(&dir).unwrap();
    for (file, needle) in [("corpus/05_scan_cyrillic.pdf", "Отчёт"), ("corpus/06_scan_english.pdf", "Annual")] {
        let pdf = unidoc_pdf::PdfDoc::open(&fixture(file)).unwrap();
        let img = pdf.render(0, 200.0).unwrap();
        let lines = engine.lines(&img).unwrap();
        let text = lines.iter().map(|l| l.text.as_str()).collect::<Vec<_>>().join("\n");
        assert!(text.contains(needle), "{file}: {text}");
        assert!(lines.iter().all(|l| (0.0..=1.0).contains(&l.confidence)));
        let avg = lines.iter().map(|l| l.confidence as f64).sum::<f64>() / lines.len() as f64;
        assert!(avg > 0.7, "{file}: avg confidence {avg}");
        assert!(lines.iter().all(|l| l.bbox[0] >= -2.0 && l.bbox[1] >= -2.0));
    }
}

#[test]
fn rotated_scan_is_still_recognized() {
    let Some(dir) = models_dir() else { eprintln!("skip: UNIDOC_MODELS_DIR with models not set"); return; };
    let engine = OcrEngine::load(&dir).unwrap();
    let pdf = unidoc_pdf::PdfDoc::open(&fixture("corpus/06_scan_english.pdf")).unwrap();
    let img = pdf.render(0, 200.0).unwrap();
    let rotated = image::imageops::rotate90(&img);
    let lines = engine.lines(&rotated).unwrap();
    let text = lines.iter().map(|l| l.text.as_str()).collect::<Vec<_>>().join("\n");
    assert!(text.contains("Annual"), "{text}");
    assert!(lines.iter().any(|l| l.angle != 0.0));
}
```

- [ ] **Step 2: Подобрать и зафиксировать модели**

Скачать ONNX-веса PP-OCR (Apache-2.0) из официальных/проверенных релизов PaddleOCR/RapidOCR; проверить загрузку `ort` и прогон на `05_scan_cyrillic.pdf`/`06_scan_english.pdf`; зафиксировать `models/manifest.json`, `models/README.md`, `scripts/fetch_models.py` (stdlib `urllib.request`, проверка SHA-256, прогресс в stderr, `--out` по умолчанию `models`). Выполнить `python scripts/fetch_models.py --out models`, затем `$env:UNIDOC_MODELS_DIR = (Resolve-Path models).Path`, `& $cargo test -p unidoc-ocr`.

- [ ] **Step 3: Реализовать `models.rs`, `detect.rs`, `classify.rs`, `recognize.rs`, `ocr.rs`**

Использовать `ort` CPU execution provider; сессии создаются один раз в `OcrEngine::load`; входные тензоры `ndarray::Array4<f32>`; постобработка DBNet (бинаризация, компоненты связности, unclip), CTC decode, выбор лучшего recognizer по confidence. Если модель `rec` одна и поддерживает оба алфавита — разрешить конфигурацию manifest с одной rec.

- [ ] **Step 4: Прогнать тесты и обновить CI**

Run:
```powershell
$env:UNIDOC_MODELS_DIR = (Resolve-Path models).Path
& $cargo test -p unidoc-ocr
```
Expected: все тесты PASS (включая OCR-распознавание). Добавить в CI шаг `actions/setup-python@v5`, `python scripts/fetch_models.py --out models` перед `cargo test` и `env: UNIDOC_MODELS_DIR: ${{ github.workspace }}/models` для шага тестов (или закэшировать модели по SHA manifest). Проверить, что без `UNIDOC_MODELS_DIR` тесты с моделями skip, а `missing_models_error_lists_help` проходит.

- [ ] **Step 5: Закоммитить**

```powershell
git add crates/unidoc-ocr models scripts/fetch_models.py .github/workflows/ci.yml .gitignore
git commit -m "feat(ocr): run compact PP-OCR ONNX models with model manifest verification"
```
Expected: коммит создан, `models/*.onnx` не в индексе.

---

### Task 10: `unidoc-layout` — OCR-строки → логические блоки со стилями

**Files:**
- Create: `crates/unidoc-layout/src/ocr_layout.rs`, `tests/ocr_layout.rs`
- Create fixture: `tests/fixtures/images/styles.png`, `styles.json` (генерируется `scripts/make_test_fixtures.py`)
- Modify: `crates/unidoc-layout/src/lib.rs`, `crates/unidoc-layout/Cargo.toml` (dev-deps `serde_json`? или читать JSON в тесте вручную; допустимо dev-dep `serde_json`)

**Interfaces:**
- Consumes: `unidoc_model::{Block, BlockKind, BBox, TextLine, TextRun}`, `unidoc_layout::blocks::classify_lines`, `unidoc_layout::columns::reading_order`.
- Produces (`unidoc_layout::ocr_layout`):
  - `#[derive(Debug, Clone)] pub struct OcrLineInput { pub text: String, pub bbox: BBox, pub quad: [[f64; 2]; 4], pub angle: f32, pub confidence: f32 }` (координаты в пикселях изображения).
  - `#[derive(Debug, Clone, Copy)] pub struct RectMap { pub sx: f64, pub sy: f64, pub ox: f64, pub oy: f64 }`; `map_bbox(&self, px: BBox) -> BBox` (`[ox + x*sx, ...]`), `to_pixel_bbox(&self, page: BBox) -> BBox` (обратное).
  - `pub struct OcrLayoutContext<'a> { pub image: &'a image::RgbImage, pub page_width: f64, pub page_height: f64, pub map: RectMap }`
  - `pub struct LineStyle { pub bold: bool, pub italic: bool, pub color: String, pub font_size: f64 }`
  - `pub fn estimate_line_style(image: &RgbImage, pixel_bbox: BBox, map: &RectMap) -> LineStyle`:
    - кроп по pixel_bbox (clamp к границам); серый/бинаризация (порог по Otsu или 200); «чернила» — тёмные/цветные пиксели;
    - bold: порт `ocr_layout.py::_style_stats` — эрозия e1/отношение площади чернил к эрозии, адаптивный порог по квартилю толщины штрихов; для пустого кропа — false;
    - italic: shear-проекция (наклон вертикальных штрихов/центров масс по строкам), порог по наклону; для пустого — false;
    - color: доминирующий/средний цвет «чернил» → `#RRGGBB` (чёрные/серые → `#000000`, цветные — реальный оттенок; фон игнорируется);
    - font_size: `(pixel_bbox[3] - pixel_bbox[1]) * map.sy / 0.9` (пункты, с точностью 0.1), font_name у блока всегда `"Arial"`.
  - `pub fn ocr_blocks(lines: &[OcrLineInput], ctx: &OcrLayoutContext<'_>) -> Vec<Block>`:
    - для каждой строки: `style = estimate_line_style(ctx.image, line.bbox, &ctx.map)`, page bbox = `ctx.map.map_bbox(line.bbox)`, `TextLine { text, bbox: page_bbox, font_size, font_name: "Arial", bold, italic, color, runs: [TextRun { ... }] }`;
    - вызвать `classify_lines(&text_lines, ctx.page_width, ctx.page_height)`, затем `reading_order(blocks, ctx.page_width)`;
    - все блоки `ocr_line=false`, `runs` заполнены, `lines` заполнены.

- [ ] **Step 1: Расширить генератор фикстур**

Добавить в `scripts/make_test_fixtures.py` создание `styles.png` (480×220, белый фон): текст `"Regular text"` Arial 32px regular в (10,10), `"Bold text"` `arialbd.ttf` в (10,60), `"Italic text"` `ariali.ttf` в (10,110), `"Blue text"` `arial.ttf` цвет `#1D6FB6` в (10,160) (шрифты `C:\Windows\Fonts\arial*.ttf`; при отсутствии — DejaVuSans и зафиксировать в README генератора); сохранить `styles.json` с bbox четырёх строк (x0,y0,x1,y1 в пикселях, из `PIL.ImageDraw.textbbox`) и `color` для Blue. Перегенерировать фикстуры.

- [ ] **Step 2: Написать падающие тесты**

`crates/unidoc-layout/tests/ocr_layout.rs`:
```rust
use std::path::PathBuf;
use image::RgbImage;
use unidoc_layout::ocr_layout::{estimate_line_style, ocr_blocks, OcrLayoutContext, OcrLineInput, RectMap};
use unidoc_model::BlockKind;

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/images").join(name)
}
fn ocr_line(text: &str, b: [f64; 4]) -> OcrLineInput {
    OcrLineInput { text: text.into(), bbox: b, quad: [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]], angle: 0.0, confidence: 0.99 }
}

#[test]
fn estimates_bold_italic_and_blue_from_rendered_text() {
    let img = image::open(fixture("styles.png")).unwrap().to_rgb8();
    let meta: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(fixture("styles.json")).unwrap()).unwrap();
    let map = RectMap { sx: 1.0, sy: 1.0, ox: 0.0, oy: 0.0 };
    let bbox = |key: &str| -> [f64; 4] {
        let a = meta[key].as_array().unwrap();
        [a[0].as_f64().unwrap(), a[1].as_f64().unwrap(), a[2].as_f64().unwrap(), a[3].as_f64().unwrap()]
    };
    let regular = estimate_line_style(&img, bbox("regular"), &map);
    let bold = estimate_line_style(&img, bbox("bold"), &map);
    let italic = estimate_line_style(&img, bbox("italic"), &map);
    assert!(!regular.bold && !regular.italic);
    assert!(bold.bold && !bold.italic);
    assert!(italic.italic && !italic.bold);
    let blue = estimate_line_style(&img, bbox("blue"), &map);
    assert_eq!(blue.color, "#1D6FB6");
}

#[test]
fn groups_ocr_lines_into_heading_paragraph_and_bullet_without_ocr_line_flag() {
    let img = RgbImage::from_pixel(1000, 1000, image::Rgb([255, 255, 255]));
    let ctx = OcrLayoutContext {
        image: &img, page_width: 500.0, page_height: 500.0,
        map: RectMap { sx: 0.5, sy: 0.5, ox: 0.0, oy: 0.0 },
    };
    let lines = vec![
        ocr_line("Annual Report", [20.0, 20.0, 400.0, 64.0]), // 44px -> 24.4pt
        ocr_line("First body line of the paragraph.", [20.0, 120.0, 600.0, 138.0]),
        ocr_line("Second body line continues here.", [20.0, 140.0, 600.0, 158.0]),
        ocr_line("Third body line ends it.", [20.0, 160.0, 600.0, 178.0]),
        ocr_line("• Replace the intake form", [20.0, 220.0, 400.0, 238.0]),
    ];
    let blocks = ocr_blocks(&lines, &ctx);
    assert_eq!(blocks[0].kind, BlockKind::Heading);
    assert_eq!(blocks[0].level, 1);
    assert_eq!(blocks[0].font_name, "Arial");
    assert_eq!(blocks[1].kind, BlockKind::Paragraph);
    assert_eq!(blocks[1].lines.len(), 3);
    assert!(blocks[1].text.contains("Third body line ends it."));
    assert_eq!(blocks[2].kind, BlockKind::Bullet);
    assert_eq!(blocks[2].marker, "•");
    assert!(blocks.iter().all(|b| !b.ocr_line));
    assert!(blocks.iter().all(|b| !b.runs.is_empty() || b.lines.iter().all(|l| !l.runs.is_empty())));
}

#[test]
fn ocr_reading_order_handles_two_columns() {
    let img = RgbImage::from_pixel(1000, 1000, image::Rgb([255, 255, 255]));
    let ctx = OcrLayoutContext {
        image: &img, page_width: 595.0, page_height: 842.0,
        map: RectMap { sx: 595.0 / 1000.0, sy: 842.0 / 1000.0, ox: 0.0, oy: 0.0 },
    };
    let lines = vec![
        ocr_line("Right column sentence.", [560.0, 200.0, 920.0, 220.0]),
        ocr_line("Left column sentence.", [80.0, 200.0, 440.0, 220.0]),
    ];
    let blocks = ocr_blocks(&lines, &ctx);
    assert_eq!(blocks[0].text, "Left column sentence.");
    assert_eq!(blocks[1].text, "Right column sentence.");
}
```

- [ ] **Step 3: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test ocr_layout`
Expected: FAIL.

- [ ] **Step 4: Реализовать `src/ocr_layout.rs`**

Портировать `_style_stats` из `ocr_layout.py` (эрозия/наклон/адаптивный порог), реализовать маппинг пикселей в пункты и переиспользовать `classify_lines` + `reading_order`. Учесть, что `classify_lines` ждёт `TextLine` с уже очищенными шрифтами: передавать `font_name="Arial"`, `bold`/`italic`/`color`/`font_size` из `LineStyle`.

- [ ] **Step 5: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout tests/fixtures/images scripts/make_test_fixtures.py
git commit -m "feat(layout): build styled logical blocks and reading order from OCR lines"
```
Expected: PASS.

---

### Task 11: `unidoc-layout` — таблицы по растровым линейкам

**Files:**
- Create: `crates/unidoc-layout/src/ocr_tables.rs`, `tests/ocr_tables.rs`
- Modify: `crates/unidoc-layout/src/lib.rs` (`pub mod ocr_tables;`), `Cargo.toml` (`unidoc-pdf` уже есть; dev-dep при необходимости)

**Interfaces:**
- Consumes: `unidoc_layout::ocr_layout::{OcrLineInput, OcrLayoutContext}`, `unidoc_model::{Block, BlockKind, Table, TableCell, BBox}`.
- Produces (`unidoc_layout::ocr_tables`):
  - `pub struct RasterGrid { pub bbox: BBox /* pixels top-left */, pub col_edges: Vec<f64> /* pixels */, pub row_edges: Vec<f64> /* pixels */ }`
  - `pub fn detect_grids(image: &RgbImage) -> Vec<RasterGrid>` — без OpenCV: grayscale + бинаризация (порог ~180 или Otsu), морфологическое выделение горизонтальных/вертикальных линий (эрозия окном длины ~1/40–1/25 длинной стороны, затем дилатация), кластеризация линий по координатам с допуском 2–3 px; сетка = пересечение ≥2 горизонтальных и ≥2 вертикальных линий; объединить близкие пересечения в область таблицы; вернуть отсортированные сверху вниз сетки; фоновые рамки страницы/одна линия/подчёркивания не считать таблицей (мин. 2×2 ячейки, ширина/высота ≥20 px).
  - `pub fn detect_raster_tables(image: &RgbImage, lines: &[OcrLineInput], ctx: &OcrLayoutContext<'_>) -> (Vec<Block>, Vec<usize>)`:
    - для каждой `RasterGrid`: определить объединения — для каждой горизонтальной полосы проверить наличие внутренних вертикальных линий по пикселям изображения (если линия отсутствует на ≥60% высоты полосы → `colspan`; аналогично `rowspan` по горизонтальным линиям), как `ocr_layout._grid_to_table`;
    - назначить OCR-строки в ячейки: центр строки (или максимальное перекрытие bbox) внутри ячейки; текст ячейки — строки сверху вниз через `\n`, `runs` — один/несколько `TextRun` с `Arial`, `font_size`/`bold`/`italic`/`color` по стилям (можно оценить через `estimate_line_style` по объединению bbox строк); `align` по колонке (медиана зазоров): шапка/полноширинные строки центрируются, остальные — по большинству (left/center/right); `pad_*` по минимальным зазорам от линии до текста;
    - `Table` с `rows` (раскрытая прямоугольная сетка), `bbox` = bbox в пунктах (`ctx.map.map_bbox(grid.bbox)`), `col_edges`/`row_edges` в пунктах, `cells` с `colspan`/`rowspan`/`None`, `border_color` — доминирующий цвет линий (по умолчанию `#000000`), `border_width` — 0.5–1.0 (оценка по толщине);
    - вернуть `Vec<Block>` (`kind=Table`) и список индексов `lines`, поглощённых таблицами (строки, чей bbox/центр попал в таблицу); строки вне таблиц остаются для `ocr_blocks`.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-layout/tests/ocr_tables.rs`:
```rust
use std::path::PathBuf;
use image::{Rgb, RgbImage};
use unidoc_layout::ocr_tables::{detect_grids, detect_raster_tables};
use unidoc_layout::ocr_layout::{OcrLayoutContext, OcrLineInput, RectMap};
use unidoc_model::BlockKind;

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}
fn line(text: &str, b: [f64; 4]) -> OcrLineInput {
    OcrLineInput { text: text.into(), bbox: b, quad: [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]], angle: 0.0, confidence: 0.99 }
}

#[test]
fn raster_grids_match_rendered_tables() {
    let pdf = unidoc_pdf::PdfDoc::open(&fixture("corpus/03_tables.pdf")).unwrap();
    let img = pdf.render(0, 200.0).unwrap();
    let grids = detect_grids(&img);
    assert_eq!(grids.len(), 2, "grids={grids:?}");
    assert_eq!(grids[0].col_edges.len(), 5);
    assert_eq!(grids[0].row_edges.len(), 6);
    assert_eq!(grids[1].col_edges.len(), 4);
    assert_eq!(grids[1].row_edges.len(), 5);
}

#[test]
fn raster_table_merged_cells_and_fill() {
    // 200x100 px: header row spans both columns (vertical divider only in the lower row).
    let mut img = RgbImage::from_pixel(200, 100, Rgb([255, 255, 255]));
    for x in 0..200 {
        for y in [0u32, 50, 99] { img.put_pixel(x, y, Rgb([0, 0, 0])); }
    }
    for y in 0..100 {
        img.put_pixel(0, y, Rgb([0, 0, 0]));
        img.put_pixel(199, y, Rgb([0, 0, 0]));
        if y >= 50 { img.put_pixel(99, y, Rgb([0, 0, 0])); }
    }
    let grids = detect_grids(&img);
    assert_eq!(grids.len(), 1);
    let lines = vec![line("Merged", [10.0, 15.0, 90.0, 30.0]), line("A", [10.0, 65.0, 40.0, 80.0]), line("B", [110.0, 65.0, 140.0, 80.0])];
    let ctx = OcrLayoutContext { image: &img, page_width: 200.0, page_height: 100.0, map: RectMap { sx: 1.0, sy: 1.0, ox: 0.0, oy: 0.0 } };
    let (tables, used) = detect_raster_tables(&img, &lines, &ctx);
    assert_eq!(tables.len(), 1);
    let t = tables[0].table.as_ref().unwrap();
    assert_eq!(t.col_edges.len(), 3);
    assert_eq!(t.cells[0][0].as_ref().unwrap().colspan, 2);
    assert!(t.cells[0][1].is_none());
    assert_eq!(t.cells[0][0].as_ref().unwrap().text, "Merged");
    assert_eq!(t.cells[1][1].as_ref().unwrap().text, "B");
    assert_eq!(used.len(), 3);
    assert_eq!(tables[0].kind, BlockKind::Table);
}

#[test]
fn raster_table_consumes_only_inside_lines() {
    let pdf = unidoc_pdf::PdfDoc::open(&fixture("corpus/05_scan_cyrillic.pdf")).unwrap();
    let img = pdf.render(0, 200.0).unwrap();
    let ctx = OcrLayoutContext { image: &img, page_width: 595.28, page_height: 841.89, map: RectMap { sx: 595.28 / img.width() as f64, sy: 841.89 / img.height() as f64, ox: 0.0, oy: 0.0 } };
    let grids = detect_grids(&img);
    assert!(!grids.is_empty());
    let g = &grids[0];
    let inside = line("Inside", [g.bbox[0] + 10.0, g.bbox[1] + 10.0, g.bbox[0] + 80.0, g.bbox[1] + 25.0]);
    let outside = line("Outside", [10.0, 10.0, 80.0, 25.0]);
    let (tables, used) = detect_raster_tables(&img, &[outside, inside], &ctx);
    assert_eq!(tables.len(), 1);
    assert_eq!(used, vec![1]);
}
```
(Для `outside` в `raster_table_consumes_only_inside_lines` учесть, что верхняя строка может быть частью таблицы: поставить outside в самый низ/верх вне grid bbox, например `[10.0, 5.0, 80.0, 18.0]`, а grid bbox для этого скана начинается ниже; подкорректировать по факту.)

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-layout --test ocr_tables`
Expected: FAIL.

- [ ] **Step 3: Реализовать `src/ocr_tables.rs`**

Морфология на Rust: бинаризация + горизонтальная/вертикальная эрозия/дилатация скользящим окном; кластеризация линий; `detect_grids`; табличная сборка по образцу `ocr_layout.py::detect_table_grids/_grid_to_table` (объединения, текст, выравнивание по колонке). Учесть, что `05_scan_cyrillic.pdf` при рендере 200 dpi имеет таблицу с 4 строками и 4 колонками.

- [ ] **Step 4: Проверить и закоммитить**

Run:
```powershell
& $cargo test -p unidoc-layout
git add crates/unidoc-layout
git commit -m "feat(layout): detect raster table grids and assign OCR lines to cells"
```
Expected: PASS.

---

### Task 12: `unidoc-engine` + `unidoc-cli` — пайплайн PDF и CLI

**Files:**
- Create: `crates/unidoc-engine/Cargo.toml`, `src/lib.rs`, `src/pdf_pipeline.rs`, `src/background.rs`, `src/image_fit.rs` (A4-раскладка, используется и Task 13), `tests/pdf_pipeline.rs`
- Create: `crates/unidoc-cli/Cargo.toml`, `src/main.rs`, `tests/cli.rs`
- Create fixtures: `tests/fixtures/mixed.pdf`, `tests/fixtures/encrypted.pdf`, `tests/fixtures/image_page.pdf` (генерация Python-скриптом, коммит)
- Modify: workspace `Cargo.toml`

**Interfaces:**
- Consumes: все крейты.
- Produces (`unidoc_engine`):
  - `pub const OCR_MIN_CHARS: usize = 40;`
  - `EngineError { Input(String), Ocr(String), Json(String), Io(String) }` (Display + Error).
  - `ParseOptions { pub models_dir: Option<PathBuf>, pub ocr_dpi: f32, pub ocr_enabled: bool, pub force_ocr: bool }`; `Default`: `models_dir None`, `ocr_dpi 200.0`, `ocr_enabled true`, `force_ocr false`.
  - `pub fn parse_file(path: &Path, opts: &ParseOptions) -> Result<Document, EngineError>`; `.pdf` → `parse_pdf`, image extensions → `parse_image`, иначе sniff `%PDF`/image, иначе `EngineError::Input`.
  - `pub fn parse_pdf(path: &Path, opts: &ParseOptions) -> Result<Document, EngineError>`:
    - `PdfDoc::open`: `Io`/`Open` → `EngineError::Input("cannot read PDF: ...")`, `Password` → `EngineError::Input("PDF is password-protected; remove the password and try again")`;
    - постранично: `chars = pdf.chars(p)`; `needs_ocr = opts.force_ocr || non_ws_chars(chars) < 40`;
    - цифровые страницы: `graphics = pdf.graphics(p)`; `tables = extract_vector_tables(&graphics, &chars, w, h)`; `chars` вне bbox таблиц (pad 1.0); `lines_from_chars`; **все цифровые страницы** прогоняются через `separate_furniture` (по повторяющимся колонтитулам); `classify_lines`; `images = pdf.images(p)` фильтр: bbox min(w,h) ≥ 8pt, не внутри таблиц, не полноcтраничное изображение (площадь ≥ 85% страницы) при `non_ws_chars >= 40`; `Block(image)` с `ImageAsset { data: png, ext: "png", width, height }`; `background`: если `graphics` не пуст — растеризовать примитивы в прозрачный RGBA PNG 150 dpi (`render_background(primitives, &image_bboxes, w, h) -> Option<ImageAsset>`), белые заливки без обводки пропускать; `image_bboxes` — bbox растровых картинок (таблицы НЕ пропускать); `blocks = [text/tables/images]`, затем `reading_order(blocks, w)`; `furniture` — из `separate_furniture`;
    - OCR-страницы: `ocr_enabled=false` → отрендерить страницу при `ocr_dpi` (long side ≤3500, PNG) и положить один `Block(image)` с bbox `[0,0,w,h]`, без OCR-ошибки; `ocr_enabled=true` → лениво загрузить `OcrEngine::load(resolve_models_dir(opts.models_dir)?)`, отрендерить при `ocr_dpi` (long side ≤3500; если больше — уменьшить dpi), `lines = ocr.lines(&img)`; `OcrLine` → `OcrLineInput`; `ctx = OcrLayoutContext { image: &img, page_width: w, page_height: h, map: RectMap { sx: w/img.width(), sy: h/img.height(), ox:0, oy:0 } }`; `(tables, used) = detect_raster_tables(&img, &lines, &ctx)`; отфильтровать использованные строки; `blocks = ocr_blocks(&remaining, &ctx)` + tables; если все блоки пустые (нет текста) → `Block(image)` с PNG рендера страницы и bbox `[0,0,w,h]`; иначе `reading_order(blocks, w)`; background `None`; `scanned` страницы = true;
    - `Document` = `Document::new("unidoc", path_str)`, `title = pdf.title()`, `scanned = any_page_ocr`, `pages` 1-based; `EngineError::Ocr` при ошибке моделей/инференса (сообщение содержит подсказку `fetch_models.py`/`UNIDOC_MODELS_DIR`).
  - `pub fn a4_layout(image_w: u32, image_h: u32) -> (f64, f64, BBox)`: A4 = 595.28×841.89; если `image_w > image_h` — landscape 841.89×595.28; margin 18 pt; scale = min((page_w-36)/image_w, (page_h-36)/image_h); content size = image_w*scale × image_h*scale; центрировать; вернуть `(page_w, page_h, bbox_content)`.
  - `ParseOptions`/`a4_layout` уже готовы для Task 13.
  - CLI `unidoc-engine`:
    - `unidoc-engine --version` → `unidoc-engine 0.1.0`;
    - `unidoc-engine parse <file> [--json] [-o <path>] [--models-dir <dir>] [--ocr-dpi <f64>] [--no-ocr] [--force-ocr]`: `--json` — флаг-совместимость (вывод JSON в stdout по умолчанию), `-o` пишет JSON в файл (UTF-8, pretty или compact — допустимо compact); ошибки: `EngineError::Input` → exit 2, `EngineError::Ocr` → exit 3, остальные → exit 1; в stderr `error: <message>`.
  - Зависимости `unidoc-engine`: `unidoc-model`, `unidoc-pdf`, `unidoc-layout`, `unidoc-ocr`, `image`, `serde_json`, `thiserror`; dev-dep `serde_json` уже. `unidoc-cli`: `unidoc-engine`, `unidoc-model`, `serde_json`, `clap = { version = "4", features = ["derive"] }`.

- [ ] **Step 1: Сгенерировать фикстуры**

Python-скриптом (PdfToAll venv: `pypdf`, `reportlab`, `Pillow`):
- `tests/fixtures/mixed.pdf`: `PdfWriter`, первая страница `01_digital_report.pdf` + первая страница `05_scan_english.pdf`;
- `tests/fixtures/encrypted.pdf`: `PdfWriter` из `quarterly-review.pdf` (или 1-страничный reportlab) + `writer.encrypt("secret")`;
- `tests/fixtures/image_page.pdf`: reportlab-страница с цифровым текстом ≥40 символов (`"Annual Service Report: embedded figure below. This page has plenty of digital text for the native path."`) сверху и встроенным PNG 100×50 (например, `tests/fixtures/images/sample.png`) в (100, 400); 1 страница. Закоммитить бинарные фикстуры.

- [ ] **Step 2: Написать падающие тесты**

`crates/unidoc-engine/tests/pdf_pipeline.rs` (фрагмент с ключевыми проверками):
```rust
use std::path::PathBuf;
use unidoc_engine::{parse_file, parse_pdf, EngineError, ParseOptions, OCR_MIN_CHARS};
use unidoc_model::{BlockKind, Document};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}
fn models_ready() -> bool {
    std::env::var_os("UNIDOC_MODELS_DIR").map(PathBuf::from).map(|p| p.join("manifest.json").exists()).unwrap_or(false)
}
fn join_text(doc: &Document) -> String {
    doc.pages.iter().flat_map(|p| p.blocks.iter()).map(|b| b.text.as_str()).collect::<Vec<_>>().join("\n")
}

#[test]
fn parses_sample_pdf_like_native() {
    let doc = parse_pdf(&fixture("quarterly-review.pdf"), &ParseOptions::default()).unwrap();
    assert_eq!(doc.engine, "unidoc");
    assert_eq!(doc.schema, "pdftoall-document/1");
    assert_eq!(doc.title, "Quarterly Operations Review");
    assert_eq!(doc.pages.len(), 3);
    assert!(!doc.scanned);
    let text = join_text(&doc);
    assert!(text.contains("Quarterly Operations Review") && text.contains("Highlights"));
    let tables: Vec<_> = doc.pages.iter().flat_map(|p| p.blocks.iter()).filter(|b| b.kind == BlockKind::Table).collect();
    assert_eq!(tables.len(), 2);
    assert!(doc.pages.iter().flat_map(|p| p.blocks.iter()).all(|b| !b.ocr_line));
    assert!(doc.pages[0].background.is_some() || doc.pages[1].background.is_some());
}

#[test]
fn parses_tables_and_multicolumn_order() {
    let doc = parse_pdf(&fixture("corpus/03_tables.pdf"), &ParseOptions::default()).unwrap();
    let tables: Vec<_> = doc.pages[0].blocks.iter().filter(|b| b.kind == BlockKind::Table).collect();
    assert_eq!(tables.len(), 2);
    let rows0 = &tables[0].table.as_ref().unwrap().rows;
    assert_eq!(rows0[0], vec!["Quarter", "Revenue", "Costs", "Margin"]);
    for name in ["corpus/02_two_column.pdf", "corpus/07_three_column.pdf"] {
        let doc = parse_pdf(&fixture(name), &ParseOptions::default()).unwrap();
        let t = join_text(&doc);
        assert!(doc.pages[0].blocks.iter().all(|b| b.kind != BlockKind::Table), "{name}");
        if name.contains("two_column") {
            let left = t.find("Field researchers").unwrap();
            let right = t.find("Retail managers").unwrap();
            assert!(left < right, "left column must come before right: {t}");
            assert!(t.find("Local coordinators").unwrap() < t.find("Market Notes").unwrap(), "{t}");
        } else {
            let n = t.find("North Desk").unwrap();
            let c = t.find("Central Desk").unwrap();
            let coast = t.find("Coast Desk").unwrap();
            assert!(n < c && c < coast, "columns must be read left to right: {t}");
        }
    }
}

#[test]
fn extracts_embedded_image_on_digital_page() {
    let doc = parse_pdf(&fixture("image_page.pdf"), &ParseOptions::default()).unwrap();
    let images: Vec<_> = doc.pages[0].blocks.iter().filter(|b| b.kind == BlockKind::Image).collect();
    assert_eq!(images.len(), 1);
    let asset = images[0].image.as_ref().unwrap();
    assert!(asset.width >= 100 && asset.height >= 50);
    assert!(join_text(&doc).contains("Annual Service Report"));
}

#[test]
fn test_page_with_few_chars_goes_to_ocr() {
    assert!(OCR_MIN_CHARS == 40);
    assert!(11 < OCR_MIN_CHARS);
    let doc = parse_pdf(&fixture("corpus/05_scan_cyrillic.pdf"), &ParseOptions { ocr_enabled: false, ..ParseOptions::default() }).unwrap();
    assert!(doc.scanned);
    assert_eq!(doc.pages[0].blocks.len(), 1);
    assert_eq!(doc.pages[0].blocks[0].kind, BlockKind::Image);
}

#[test]
fn test_scan_without_models_is_clear_error() {
    let empty = std::env::temp_dir().join("unidoc-empty-models-task12");
    let _ = std::fs::remove_dir_all(&empty); std::fs::create_dir_all(&empty).unwrap();
    let err = parse_pdf(&fixture("corpus/05_scan_cyrillic.pdf"), &ParseOptions { models_dir: Some(empty), ..ParseOptions::default() }).unwrap_err();
    assert!(matches!(err, EngineError::Ocr(_)), "{err:?}");
    assert!(err.to_string().contains("fetch_models.py") || err.to_string().contains("UNIDOC_MODELS_DIR"));
}

#[test]
fn test_encrypted_and_corrupt_pdf() {
    let err = parse_pdf(&fixture("encrypted.pdf"), &ParseOptions::default()).unwrap_err();
    assert!(matches!(err, EngineError::Input(_)), "{err:?}");
    assert!(err.to_string().to_lowercase().contains("pdf"));
    let bad = std::env::temp_dir().join("unidoc-bad-engine.pdf");
    std::fs::write(&bad, b"garbage").unwrap();
    assert!(matches!(parse_pdf(&bad, &ParseOptions::default()), Err(EngineError::Input(_))));
    let _ = std::fs::remove_file(bad);
}

#[test]
fn test_mixed_pdf_uses_ocr_only_for_scan_pages() {
    if !models_ready() { eprintln!("skip: models not set"); return; }
    let doc = parse_file(&fixture("mixed.pdf"), &ParseOptions::default()).unwrap();
    assert_eq!(doc.pages.len(), 2);
    assert!(doc.scanned);
    assert!(join_text(&doc).contains("Annual Service Report"));
    assert!(doc.pages[0].blocks.iter().any(|b| b.kind == BlockKind::Table));
    assert!(doc.pages[1].blocks.iter().all(|b| b.kind != BlockKind::Image));
}

#[test]
fn test_ocr_scan_end_to_end() {
    if !models_ready() { eprintln!("skip: models not set"); return; }
    let doc = parse_pdf(&fixture("corpus/05_scan_cyrillic.pdf"), &ParseOptions::default()).unwrap();
    assert!(doc.scanned);
    let t = join_text(&doc);
    assert!(t.contains("Отчёт"), "{t}");
    assert!(doc.pages[0].blocks.iter().any(|b| b.kind == BlockKind::Table));
    assert!(doc.pages[0].blocks.iter().all(|b| !b.ocr_line));
}
```
`crates/unidoc-cli/tests/cli.rs`:
```rust
use std::process::Command;
fn bin() -> &'static str { env!("CARGO_BIN_EXE_unidoc-engine") }
fn fixture(name: &str) -> std::path::PathBuf {
    std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures").join(name)
}
#[test]
fn parse_digital_pdf_emits_valid_json() {
    let out = Command::new(bin()).args(["parse"]).arg(fixture("corpus/01_digital_report.pdf")).arg("--json").output().unwrap();
    assert!(out.status.success(), "stderr={}", String::from_utf8_lossy(&out.stderr));
    let v: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(v["schema"], "pdftoall-document/1");
    assert_eq!(v["pages"].as_array().unwrap().len(), 2);
}
#[test]
fn corrupt_pdf_exits_2_and_scan_without_models_exits_3() {
    let dir = std::env::temp_dir().join("unidoc-cli-bad"); std::fs::create_dir_all(&dir).unwrap();
    let bad = dir.join("bad.pdf"); std::fs::write(&bad, b"not a pdf").unwrap();
    let out = Command::new(bin()).args(["parse"]).arg(&bad).output().unwrap();
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&out.stderr).starts_with("error:"));
    let empty = dir.join("empty-models"); std::fs::create_dir_all(&empty).unwrap();
    let out = Command::new(bin()).args(["parse"]).arg(fixture("corpus/05_scan_cyrillic.pdf")).arg("--models-dir").arg(&empty).output().unwrap();
    assert_eq!(out.status.code(), Some(3));
}
```

- [ ] **Step 3: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-engine -p unidoc-cli`
Expected: FAIL (крейты отсутствуют).

- [ ] **Step 4: Реализовать `pdf_pipeline.rs`, `background.rs`, `image_fit.rs`, CLI**

Реализовать сборку документа; ленивое создание `OcrEngine` (один на документ); `separate_furniture` по всем цифровым страницам до `classify_lines`; таблицы/картинки/фоны; `reading_order`; ошибки и коды выхода. `--json` должен принимать clap-флаг без значения. Проверить `cargo test -p unidoc-engine -p unidoc-cli` (OCR-тесты выполнятся при `UNIDOC_MODELS_DIR`, иначе skip).

- [ ] **Step 5: Закоммитить**

```powershell
git add crates/unidoc-engine crates/unidoc-cli Cargo.toml tests/fixtures
git commit -m "feat(engine): add PDF pipeline with digital/OCR per-page routing and CLI"
```
Expected: коммит создан, тесты PASS.

---

### Task 13: `unidoc-engine` — отдельные изображения (A4, OCR или картинка, мультикадры)

**Files:**
- Create: `crates/unidoc-engine/src/image_pipeline.rs`, `tests/image_pipeline.rs`
- Modify: `crates/unidoc-engine/src/lib.rs` (вызов из `parse_file`/`parse_image`), `crates/unidoc-cli/src/main.rs` (если sniff изображений не сделан в Task 12)
- Use fixtures: `tests/fixtures/images/*`, `corpus/05_scan_cyrillic.pdf` (рендер в PNG скриптом в `tests/fixtures/images/scan_ru.png` или рендер в тесте и сохранение во временный файл)

**Interfaces:**
- Consumes: `unidoc_ocr::{decode_image_file, OcrEngine, resolve_models_dir}`, `unidoc_engine::a4_layout`, `unidoc_layout::{ocr_tables::detect_raster_tables, ocr_layout::{ocr_blocks, OcrLayoutContext, OcrLineInput, RectMap}, columns::reading_order}`.
- Produces:
  - `pub fn parse_image(path: &Path, opts: &ParseOptions) -> Result<Document, EngineError>`:
    - `decode_image_file`; ошибки `OcrError::Image` → `EngineError::Input("cannot read image: ...")`;
    - для каждого кадра: `(pw, ph, content) = a4_layout(w, h)`;
    - `ocr_enabled=false` → страница с одним `Block(image)` (asset: `original` если есть, иначе PNG из `rgb`; bbox = content), без загрузки моделей;
    - `ocr_enabled=true` → лениво `OcrEngine::load(resolve_models_dir(opts.models_dir)?)`; `lines = ocr.lines(&frame.rgb)`; `map = RectMap { sx: content_w/w, sy: content_h/h, ox: content.x0, oy: content.y0 }`; `ctx = OcrLayoutContext { image: &frame.rgb, page_width: pw, page_height: ph, map }`; `(tables, used) = detect_raster_tables(&frame.rgb, &lines, &ctx)`; `remaining` → `ocr_blocks`; `blocks = blocks + tables`; определить наличие текста: любой блок непустой (`!text.trim().is_empty()` или таблица с непустыми ячейками); если текста нет — fallback `Block(image)` с asset (original или PNG), bbox = content; если текст есть — только текстовые/табличные блоки, `background=None`, без image-блока; `reading_order(blocks, pw)` если текст есть;
    - `page.background = None` всегда; `Page.number` = 1..N; `Document { engine: "unidoc", source: path_str, title: "", scanned: true, pages }`.
    - При `ocr_enabled=true` и отсутствии моделей — `EngineError::Ocr` (даже если на картинке нет текста) — явная ошибка.
  - `Block(image)` asset: если `frame.original = Some(o)` — `ImageAsset { data: o.bytes, ext: o.ext, width, height }`; иначе PNG-кодировать `frame.rgb` (RGBA не нужен, фон уже белый) через `image::codecs::png`/`DynamicImage::write_to(..., ImageFormat::Png)`.

- [ ] **Step 1: Написать падающие тесты**

`crates/unidoc-engine/tests/image_pipeline.rs`:
```rust
use std::path::PathBuf;
use unidoc_engine::{a4_layout, parse_image, ParseOptions};
use unidoc_model::BlockKind;

fn img(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/images").join(name)
}
fn models_ready() -> bool {
    std::env::var_os("UNIDOC_MODELS_DIR").map(PathBuf::from).map(|p| p.join("manifest.json").exists()).unwrap_or(false)
}

#[test]
fn a4_layout_landscape_and_portrait() {
    let (pw, ph, b) = a4_layout(800, 500);
    assert!((pw - 841.89).abs() < 0.02 && (ph - 595.28).abs() < 0.02);
    assert!((b[0] - 18.0).abs() < 0.02 && (b[2] - 823.89).abs() < 0.02);
    assert!(((b[3] - b[1]) - 503.68).abs() < 0.5);
    let (pw2, ph2, b2) = a4_layout(500, 800);
    assert!((pw2 - 595.28).abs() < 0.02 && (ph2 - 841.89).abs() < 0.02);
    assert!((b2[1] - 18.0).abs() < 0.02 && (b2[3] - 823.89).abs() < 0.02);
    assert!(((b2[2] - b2[0]) - 503.68).abs() < 0.5);
}

#[test]
fn test_image_without_ocr_falls_back_to_picture() {
    let path = img("sample.png");
    let doc = parse_image(&path, &ParseOptions { ocr_enabled: false, ..ParseOptions::default() }).unwrap();
    assert!(doc.scanned && doc.title.is_empty());
    assert_eq!(doc.pages.len(), 1);
    let (pw, ph, content) = a4_layout(40, 20);
    assert!((doc.pages[0].width - pw).abs() < 0.01 && (doc.pages[0].height - ph).abs() < 0.01);
    let b = &doc.pages[0].blocks[0];
    assert_eq!(b.kind, BlockKind::Image);
    assert_eq!(b.bbox, content);
    let a = b.image.as_ref().unwrap();
    assert_eq!((a.ext.as_str(), a.width, a.height), ("png", 40, 20));
    assert_eq!(a.data, std::fs::read(&path).unwrap());
}

#[test]
fn test_multipage_tiff_pages() {
    let doc = parse_image(&img("multi.tiff"), &ParseOptions { ocr_enabled: false, ..ParseOptions::default() }).unwrap();
    assert_eq!(doc.pages.len(), 2);
    for p in &doc.pages {
        assert_eq!(p.blocks.len(), 1);
        let a = p.blocks[0].image.as_ref().unwrap();
        assert_eq!((a.width, a.height), (30, 20));
        assert_eq!(a.ext, "png");
    }
    assert_ne!(doc.pages[0].blocks[0].image.as_ref().unwrap().data, doc.pages[1].blocks[0].image.as_ref().unwrap().data);
}

#[test]
fn test_exif_rotated_jpeg_fallback() {
    let doc = parse_image(&img("rotated_exif.jpg"), &ParseOptions { ocr_enabled: false, ..ParseOptions::default() }).unwrap();
    let (pw, ph, _) = a4_layout(20, 40);
    assert!((doc.pages[0].width - pw).abs() < 0.01 && (doc.pages[0].height - ph).abs() < 0.01);
    let a = doc.pages[0].blocks[0].image.as_ref().unwrap();
    assert_eq!((a.ext.as_str(), a.width, a.height), ("png", 20, 40));
    let decoded = image::load_from_memory(&a.data).unwrap();
    assert_eq!((decoded.width(), decoded.height()), (20, 40));
}

#[test]
fn test_image_with_text_returns_blocks_not_picture() {
    if !models_ready() { eprintln!("skip: models not set"); return; }
    let pdf = unidoc_pdf::PdfDoc::open(&PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/corpus/05_scan_cyrillic.pdf")).unwrap();
    let png_path = std::env::temp_dir().join("unidoc-scan-ru.png");
    pdf.render(0, 200.0).unwrap().save(&png_path).unwrap();
    let doc = parse_image(&png_path, &ParseOptions::default()).unwrap();
    assert!(doc.scanned);
    assert!(doc.pages[0].blocks.iter().all(|b| b.kind != BlockKind::Image));
    let text = doc.pages[0].blocks.iter().map(|b| b.text.as_str()).collect::<Vec<_>>().join("\n");
    assert!(text.contains("Отчёт"), "{text}");
    assert!(doc.pages[0].background.is_none());
    let _ = std::fs::remove_file(png_path);
}

#[test]
fn test_image_without_text_falls_back_to_picture_with_ocr_enabled() {
    if !models_ready() { eprintln!("skip: models not set"); return; }
    let doc = parse_image(&img("alpha.png"), &ParseOptions::default()).unwrap();
    assert_eq!(doc.pages[0].blocks.len(), 1);
    assert_eq!(doc.pages[0].blocks[0].kind, BlockKind::Image);
}
```
Примечание: `sample.png` — 40×20, `alpha.png` — 20×10 с текстом? В нём нарисованы только цветные прямоугольники, OCR не найдёт текста; проверка ок.

- [ ] **Step 2: Запустить и убедиться, что падает**

Run: `& $cargo test -p unidoc-engine --test image_pipeline`
Expected: FAIL.

- [ ] **Step 3: Реализовать `image_pipeline.rs` и подключить в `parse_file`**

Убедиться, что CLI `unidoc-engine parse scan.png --json` работает (расширение/сигнатура изображения). Проверить тесты с `UNIDOC_MODELS_DIR` и без.

- [ ] **Step 4: Проверить и закоммитить**

```powershell
& $cargo test -p unidoc-engine
git add crates/unidoc-engine crates/unidoc-cli
git commit -m "feat(engine): parse standalone images with A4 layout, OCR and picture fallback"
```
Expected: PASS.

---

### Task 14: PdfToAll — адаптер движка `unidoc`, UI, CLI и тесты

**Files:**
- Modify: `src/pdftoall/engines.py` (`_unidoc_bin`, `_parse_unidoc`, `_document_from_unidoc_payload`, `available_engines`, `ENGINES["unidoc"]`)
- Modify: `src/pdftoall/convert.py` (`parse`: изображение + `engine == "unidoc"` → без `image_as_pdf`)
- Modify: `src/pdftoall/cli.py` (help `--engine` с `unidoc`)
- Modify: `desktop/web/index.html` (option `unidoc`), `desktop/web/app.js` (`ENGINE_HINTS.unidoc`, подсказка при недоступности, не трогать auto-условия)
- Create: `tests/test_unidoc_engine.py`, `docs/unidoc.md`
- Maybe modify: `README.md`/`README.en.md` (кратко упомянуть экспериментальный движок и `docs/unidoc.md`)

**Interfaces:**
- Consumes: JSON `pdftoall-document/1` из `unidoc-engine parse <file> --json`; `unidoc_model`-совместимые поля Python-модели (`src/pdftoall/model.py`).
- Produces:
  - `engines._unidoc_bin() -> str | None`: env `UNIDOC_ENGINE_BIN` (если файл существует) → `shutil.which("unidoc-engine")` (Windows учитывает `.exe`, `shutil.which("unidoc-engine.exe")` тоже проверить) → файл `unidoc-engine.exe`/`unidoc-engine` рядом с `sys.executable`.
  - `engines.available_engines()` → `{"native": True, "docling": ..., "marker": ..., "unidoc": _unidoc_bin() is not None}` (порядок не важен; существующие ключи сохранить).
  - `ENGINES["unidoc"] = EngineInfo(name="unidoc", label="UniDoc (Rust, experimental)", license="MIT", kind="hybrid", notes="Experimental in-repo Rust engine: digital PDFs, scans and images with compact ONNX OCR; no engine pack required.", parse=_parse_unidoc)`.
  - `_parse_unidoc(path: str) -> Document`: бинарь, `[bin, "parse", path, "--json"]`, `subprocess.run(..., capture_output=True, timeout=600, check=False, env=os.environ.copy())` (передать `PDFTOALL_OCR_LANG` как есть; не перетирать `UNIDOC_MODELS_DIR`); `FileNotFoundError/OSError` → `EngineError("unidoc engine failed to start: ...")`; `TimeoutExpired` → `EngineError("unidoc engine timed out after 600s")`; exit != 0 → `EngineError(f"unidoc failed (exit {rc}): {stderr[-800:]}")`; stdout не JSON → `EngineError("unidoc returned invalid JSON: ...")`; `schema != "pdftoall-document/1"` → `EngineError("unsupported unidoc schema ...")`.
  - `_document_from_unidoc_payload(payload: dict) -> Document`: собрать `Document/Page/Block/Table/TableCell/TextLine/TextRun/ImageAsset`; bbox → tuple floats; `image.data` = `base64.b64decode(data_b64, validate=True)` (ошибка → `EngineError("invalid unidoc image data: ...")`), `ext`/`width`/`height`; `block.kind` проверять по допустимому набору `{"heading","paragraph","bullet","table","caption","image","footer"}` (иначе `EngineError("unsupported unidoc block kind ...")`); `table.cells` (None разрешён), default rowspan/colspan=1; `page.furniture` → `Page.furniture`; `background` → `Page.background`; `doc.engine = "unidoc"`; `doc.scanned = bool(payload.get("scanned", False))`; `doc.title = payload.get("title", "")`; `doc.source = payload.get("source", "")`.
  - `convert.parse`: если `is_image_file(src)` и `engine == "unidoc"`: вызвать `get_engine("unidoc").parse(src)` (не `image_as_pdf`), `EngineError` пробросить, прочие ошибки чтения → `PDFInputError`; `clean_document(doc)`.
  - UI: в `index.html` после marker добавить `<option value="unidoc">unidoc — UniDoc (Rust, экспериментальный)</option>`; в `app.js` `ENGINE_HINTS.unidoc = 'UniDoc (Rust) — экспериментальный локальный движок: цифровые PDF, сканы и изображения; нужен бинарник unidoc-engine (UNIDOC_ENGINE_BIN или PATH).'`; в `updateEngineHint` добавить ветку `else if (engine === 'unidoc' && !state.engines?.unidoc) hint += ' Движок недоступен — установите бинарник unidoc-engine или задайте UNIDOC_ENGINE_BIN.';`; `updateEngineAvailability` уже отключает недоступные опции (проверить, что опция `unidoc` отключается когда `false`); `auto` логику не менять.
  - CLI help: `c.add_argument("-e", "--engine", default="native", help="native | docling | marker | unidoc | auto")`.
  - `docs/unidoc.md`: что это, как собрать/скачать бинарник и модели, `UNIDOC_ENGINE_BIN`, `UNIDOC_MODELS_DIR`, `PDFTOALL_OCR_LANG`, как запустить бенчмарки, что `auto` пока не использует unidoc, ограничения фазы 1.

- [ ] **Step 1: Написать падающие тесты**

`tests/test_unidoc_engine.py` (структура; использовать `monkeypatch` из pytest, фикстуры PdfToAll `sample_pdf`):
```python
from pathlib import Path
import json
import subprocess

import pytest

from pdftoall import engines
from pdftoall.convert import parse
from pdftoall.engines import EngineError, available_engines
from pdftoall.model import Document, ImageAsset

TINY_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="


def _payload():
    return {
        "schema": "pdftoall-document/1", "engine": "unidoc", "source": "x.pdf",
        "title": "Quarterly Operations Review", "scanned": False,
        "pages": [{
            "number": 1, "width": 595.28, "height": 841.89,
            "blocks": [
                {"kind": "heading", "text": "Title", "bbox": [10, 10, 200, 30], "level": 1,
                 "font_size": 20.0, "bold": True, "color": "#112233", "align": "left",
                 "lines": [{"text": "Title", "bbox": [10, 10, 200, 30], "font_size": 20.0,
                            "font_name": "Arial", "bold": True, "color": "#112233",
                            "runs": [{"text": "Title", "font_name": "Arial", "font_size": 20.0,
                                      "bold": True, "color": "#112233"}]}]},
                {"kind": "table", "bbox": [10, 40, 300, 100],
                 "table": {"rows": [["A", "B"], ["1", "2"]], "bbox": [10, 40, 300, 100],
                           "col_edges": [10, 100, 300], "row_edges": [40, 70, 100],
                           "cells": [[{"text": "A", "bbox": [10, 40, 100, 70], "bold": True,
                                       "font_name": "Arial", "font_size": 10.0, "align": "left",
                                       "pad_left": 2.0,
                                       "runs": [{"text": "A", "font_name": "Arial", "font_size": 10.0, "bold": True}]},
                                      {"text": "B", "bbox": [100, 40, 300, 70]}],
                                     [{"text": "1", "bbox": [10, 70, 100, 100]},
                                      {"text": "2", "bbox": [100, 70, 300, 100]}]]}},
                {"kind": "image", "bbox": [10, 110, 60, 140],
                 "image": {"data_b64": TINY_PNG_B64, "ext": "png", "width": 1, "height": 1}},
            ],
            "furniture": [{"kind": "footer", "text": "1", "bbox": [290, 800, 305, 815]}],
            "background": {"data_b64": TINY_PNG_B64, "ext": "png", "width": 1, "height": 1},
        }],
    }


def _fake_run(payload=None, returncode=0, stderr=b"", stdout=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        out = stdout if stdout is not None else json.dumps(payload or _payload()).encode("utf-8")
        return subprocess.CompletedProcess(cmd, returncode, stdout=out, stderr=stderr)

    return run, calls


def test_adapter_parses_contract_json(monkeypatch, sample_pdf):
    run, calls = _fake_run()
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    doc = parse(sample_pdf, engine="unidoc")
    assert isinstance(doc, Document) and doc.engine == "unidoc"
    assert doc.title == "Quarterly Operations Review"
    block = doc.pages[0].blocks[0]
    assert block.kind == "heading" and block.level == 1 and block.lines[0].runs[0].bold
    table = doc.pages[0].blocks[1].table
    assert table.rows == [["A", "B"], ["1", "2"]]
    assert table.cells[0][0].pad_left == 2.0 and table.cells[0][0].colspan == 1
    image = doc.pages[0].blocks[2].image
    assert isinstance(image, ImageAsset) and image.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert doc.pages[0].furniture[0].text == "1"
    assert doc.pages[0].background.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert calls[0][0] == ["unidoc-engine.exe", "parse", sample_pdf, "--json"]
```

```python
def test_adapter_rejects_bad_schema_and_bad_json(monkeypatch, sample_pdf):
    for payload, needle in [({"schema": "other/1", "pages": []}, "schema"), ({"schema": "pdftoall-document/1", "pages": [{"number": 1, "width": 595.28, "height": 841.89, "blocks": [{"kind": "bogus", "bbox": [0, 0, 1, 1]}]}]}, "kind")]:
        run, _ = _fake_run(payload=payload)
        monkeypatch.setattr(engines.subprocess, "run", run)
        monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
        with pytest.raises(EngineError, match=needle):
            parse(sample_pdf, engine="unidoc")
    run, _ = _fake_run(stdout=b"not json")
    monkeypatch.setattr(engines.subprocess, "run", run)
    with pytest.raises(EngineError, match="invalid JSON"):
        parse(sample_pdf, engine="unidoc")


def test_adapter_surfaces_exit_error_and_timeout(monkeypatch, sample_pdf):
    run, _ = _fake_run(returncode=3, stderr=b"models missing: run scripts/fetch_models.py")
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    with pytest.raises(EngineError, match="exit 3"):
        parse(sample_pdf, engine="unidoc")
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("unidoc-engine", 600)
    monkeypatch.setattr(engines.subprocess, "run", timeout)
    with pytest.raises(EngineError, match="timed out"):
        parse(sample_pdf, engine="unidoc")


def test_available_engines_reports_unidoc(monkeypatch):
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
    assert available_engines()["unidoc"] is False
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "C:/bin/unidoc-engine.exe")
    assert available_engines()["unidoc"] is True
    info = engines.get_engine("unidoc")
    assert info.license == "MIT" and info.kind == "hybrid"


def test_image_engine_unidoc_uses_original_path(monkeypatch, tmp_path):
    png = tmp_path / "page.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")
    seen = {}
    fake_doc = Document(pages=[], engine="unidoc")
    def fake_parse(path):
        seen["path"] = path
        return fake_doc
    import pdftoall.convert as convert_mod
    def must_not_wrap(*args, **kwargs):
        raise AssertionError("must not wrap image")
    monkeypatch.setattr(convert_mod, "is_image_file", lambda p: True)
    monkeypatch.setattr(convert_mod, "image_as_pdf", must_not_wrap)
    monkeypatch.setattr(convert_mod, "get_engine", lambda name: engines.EngineInfo("unidoc", "UniDoc", "MIT", "hybrid", "", parse=fake_parse))
    assert parse(str(png), engine="unidoc") is fake_doc
    assert seen["path"] == str(png)


def test_engine_registry_cli_and_ui_expose_unidoc(monkeypatch, capsys):
    from pdftoall.cli import main
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
    assert main(["engines"]) == 0
    out = capsys.readouterr().out
    assert "unidoc" in out and "not installed" in out
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "desktop/web/index.html").read_text(encoding="utf-8")
    js = (root / "desktop/web/app.js").read_text(encoding="utf-8")
    assert 'value="unidoc"' in html
    assert "unidoc:" in js and "UNIDOC_ENGINE_BIN" in js


def test_cli_convert_unidoc_with_fake_binary(monkeypatch, sample_pdf, out_dir):
    run, _ = _fake_run()
    monkeypatch.setattr(engines.subprocess, "run", run)
    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    from pdftoall.cli import main
    assert main(["convert", sample_pdf, "-o", out_dir, "-f", "docx", "-e", "unidoc"]) == 0
    assert (Path(out_dir) / f"{Path(sample_pdf).stem}.docx").stat().st_size > 1000


@pytest.mark.skipif(not engines._unidoc_bin(), reason="unidoc-engine binary not installed")
def test_real_unidoc_binary_end_to_end(sample_pdf, out_dir):
    doc = parse(sample_pdf, engine="unidoc")
    assert doc.engine == "unidoc" and doc.pages
    from pdftoall.convert import convert
    out = convert(sample_pdf, out_dir, ("docx", "xlsx", "pptx", "md"), engine="unidoc", docx_mode="flow")
    for ext in ("docx", "xlsx", "pptx", "md"):
        assert Path(out[ext]).stat().st_size > 100
```
(Импорты и фикстуры — в стиле существующих тестов PdfToAll: `sample_pdf` — путь к строке, `out_dir` — строка, поэтому `Path(out_dir)`; `Document`/`ImageAsset` из `pdftoall.model`; в `_fake_run` подменяется `engines.subprocess.run`.)

- [ ] **Step 2: Запустить тесты и убедиться, что они падают**

Run:
```powershell
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" -m pytest tests\test_unidoc_engine.py -q
```
Expected: FAIL (движка ещё нет).

- [ ] **Step 3: Реализовать адаптер, UI и документацию**

Реализовать `_unidoc_bin`, `_parse_unidoc`, `_document_from_unidoc_payload`, запись в `available_engines`/`ENGINES`, ветку изображения в `convert.parse`, option/hint в UI, help в CLI, `docs/unidoc.md`. Не менять `resolve_engine("auto")` и условия auto в `app.js` (строки с `docling`/`marker`). Проверить `node --check desktop/web/app.js`.

- [ ] **Step 4: Прогнать все тесты PdfToAll и линтеры**

Run:
```powershell
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" -m pytest -q
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" -m ruff check src tests packaging benchmarks
node --check desktop\web\app.js
```
Expected: все тесты PASS (165 + новые, OCR-тесты с реальным бинарём skip, если бинарь не установлен), ruff и node чистые.

- [ ] **Step 5: Закоммитить**

```powershell
git add src/pdftoall/engines.py src/pdftoall/convert.py src/pdftoall/cli.py desktop/web/index.html desktop/web/app.js tests/test_unidoc_engine.py docs/unidoc.md
git commit -m "feat(engines): add experimental unidoc Rust engine adapter"
```
Expected: коммит создан.

---

### Task 15: Гейты качества, упаковка и финальная проверка

**Files:**
- Create (unidoc repo): `scripts/package.ps1`, `docs/benchmark.md`, `docs/licenses.md` (уточнить), `README.md` (полное описание)
- Create (PdfToAll): `benchmarks/unidoc_gate.py` (dev-скрипт сравнения с эталоном/другими движками), обновить `docs/unidoc.md` итогами, `AGENTS.md` (раздел UniDoc)
- Build output: `dist/unidoc-engine-0.1.0-windows-x64.zip` (вне git, `dist/` в `.gitignore`)

**Interfaces:**
- Consumes: собранный `unidoc-engine.exe` и скачанные модели.
- Produces:
  - `scripts/package.ps1 -Version 0.1.0`: собирает `cargo build --release`, копирует `unidoc-engine.exe`, `models/manifest.json`, `models/README.md`, все файлы моделей из `models/` (из manifest), `LICENSE`, `README.md` во временный staging; создаёт `dist/unidoc-engine-<version>-windows-x64.zip`; печатает размер и SHA-256; **падает**, если zip > 104857600 байт; проверяет, что в zip есть exe и все файлы manifest; `CARGO_TARGET_DIR` учитывает.
  - `benchmarks/unidoc_gate.py` в PdfToAll (dev-скрипт, аргументы `--bin <unidoc-engine.exe>` и опционально `--arctic <pdf>`; `UNIDOC_MODELS_DIR` берётся из env): `tokens`/`text_f1`/`order` реализованы локально (как `TOKEN_RE`/`text_metrics` в `benchmarks/run_benchmark.py`; модуля `pdftoall.metrics` нет), сравнение `unidoc` с эталоном:
    - `samples/quarterly-review.pdf`: эталон — `native`, гейты `text_f1 >= 0.99`, `order >= 0.99`, 2 таблицы;
    - arXiv two-column (`benchmarks/public_corpus/arxiv_resnet.pdf`, `arxiv_bert.pdf`): срезы первых 4 страниц (pypdf `PdfWriter` во временный файл), эталон — `docling` на том же срезе, гейты `text_f1 >= 0.98`, `order >= 0.95`;
    - arctic PDF (если передан `--arctic` и файл существует; по умолчанию проверять `C:\Users\vkust\Downloads\Условия полетов в арктике 2022 год.pdf`): эталон — `native`, гейты `text_f1 >= 0.99`, `order >= 0.99`, `page_count == 76`, `len(tables) == 3`;
    - печатает JSON-сводку, exit 1 при нарушении гейтов; `unidoc_engine_bin`/`models_dir` прокидываются через env `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`.
  - `docs/benchmark.md` (unidoc repo): таблица результатов всех прогонов (корпус, движок, время, F1/order, таблицы), размер zip/exe/моделей, RAM, время холодного старта; команды воспроизведения.

- [ ] **Step 1: Полная сборка и общие проверки**

Run (unidoc repo, из корня; модели скачаны):
```powershell
$repo = "$env:USERPROFILE\Yandex.Disk\projects\unidoc-engine"
$env:UNIDOC_MODELS_DIR = "$repo\models"
& $cargo fmt --all -- --check
& $cargo clippy --workspace --all-targets -- -D warnings
& $cargo test --workspace
& $cargo deny check licenses bans advisories
& $cargo build --release
```
Expected: всё PASS; `unidoc-engine.exe` в `%TEMP%\opencode\unidoc-target\release\`.

- [ ] **Step 2: Бенчмарк на синтетическом корпусе (PdfToAll)**

Run:
```powershell
$repo = "$env:USERPROFILE\Yandex.Disk\projects\unidoc-engine"
$env:UNIDOC_ENGINE_BIN = "$env:TEMP\opencode\unidoc-target\release\unidoc-engine.exe"
$env:UNIDOC_MODELS_DIR = "$repo\models"
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_benchmark.py --engines native,unidoc --markdown docs\unidoc_synthetic_benchmark.md --json benchmarks\unidoc_synthetic_results.json
```
Проверить `benchmarks/unidoc_synthetic_results.json` (структура `results["unidoc"][doc_id]`): для `digital_report`, `tables`, `cyrillic_digital` — `text_f1 >= 0.99`, `order >= 0.99`, `table_recall`/`table_cell_accuracy` не ниже `native`; для `two_column`, `three_column` — `text_f1 >= 0.98`, `order >= 0.95`; для сканов `scan_cyrillic`, `scan_english` — `text_f1 >= 0.95` (если модель даёт ниже, довести OCR/layout до гейта или зафиксировать блокер и не закрывать задачу); для цифровых документов `results["unidoc"][id]["seconds"] <= results["native"][id]["seconds"]` (и записать мс/стр., ориентир ≤50 мс/стр. без рендера). Результаты записать в `docs/benchmark.md` (unidoc repo).

- [ ] **Step 3: OCR-корпус и публичные проверки PdfToAll**

Run:
```powershell
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_public_benchmark.py --manifest benchmarks\ocr_corpus.json --engines unidoc --max-pages 2 --no-warmup --title "UniDoc OCR benchmark" --markdown docs\unidoc_ocr_benchmark.md --json benchmarks\unidoc_ocr_results.json --check --min-f1 0.95 --min-order 0.95 --check-engines unidoc
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_public_benchmark.py --engines native,unidoc --max-pages 4 --no-warmup --title "UniDoc public benchmark" --markdown docs\unidoc_public_benchmark.md --json benchmarks\unidoc_public_results.json
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\unidoc_gate.py --bin $env:UNIDOC_ENGINE_BIN --arctic "C:\Users\vkust\Downloads\Условия полетов в арктике 2022 год.pdf"
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_public_benchmark.py --manifest benchmarks\dirty_corpus.json --ids dirty_udhr_en,dirty_udhr_ru,dirty_udhr_fr,dirty_udhr_es --max-pages 1 --engines unidoc --no-warmup --title "UniDoc dirty scans" --markdown docs\unidoc_dirty_benchmark.md --json benchmarks\unidoc_dirty_results.json
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_public_benchmark.py --manifest benchmarks\camera_corpus.json --ids camera_udhr_en,camera_udhr_ru,camera_udhr_fr,camera_udhr_es --max-pages 1 --engines unidoc --no-warmup --title "UniDoc camera scans" --markdown docs\unidoc_camera_benchmark.md --json benchmarks\unidoc_camera_results.json
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe" benchmarks\run_public_benchmark.py --manifest benchmarks\handwriting_corpus.json --ids gettysburg_bliss --max-pages 0 --engines unidoc --no-warmup --title "UniDoc handwriting" --markdown docs\unidoc_handwriting_benchmark.md --json benchmarks\unidoc_handwriting_results.json
```
Ожидание: OCR-корпус `--check` exit 0 (OCR F1/order ≥0.95 на 4 сканах UDHR en/ru/fr/es; проверить avg по `benchmarks/unidoc_ocr_results.json` и записать); `unidoc_gate.py` exit 0 на arXiv two-column (F1 ≥0.98, order ≥0.95) и на arctic (76 стр., 3 таблицы, F1/order ≥0.99), если файл доступен; публичный прогон — без ошибок `unidoc` на всех 7 документах; dirty/camera/handwriting — только базовые цифры для отчёта, без гейта. Записать цифры в `docs/benchmark.md` (unidoc repo).

- [ ] **Step 4: Упаковка, размер, RAM и холодный старт**

Запустить `scripts\package.ps1 -Version 0.1.0`; проверить: zip ≤ 104857600 Б; распаковать zip во временный каталог, запустить `unidoc-engine.exe --version`; запустить `parse` на `tests/fixtures/corpus/01_digital_report.pdf --json` и замерить холодный старт (PowerShell `Measure-Command`), пиковую память (Python `psutil`/`Get-Process` PeakWorkingSet64 на скане `05_scan_cyrillic.pdf` при 200 dpi) — зафиксировать в `docs/benchmark.md`; при превышении бюджета (zip >100 МиБ, RAM >500 МБ) оптимизировать (исключить лишние модели/словари, не грузить OCR для цифровых страниц) или явно зафиксировать блокер.

- [ ] **Step 5: Финальные прогоны, документация и коммиты**

- PdfToAll: `UNIDOC_ENGINE_BIN=<release exe>` + `UNIDOC_MODELS_DIR=...`, запустить `pytest -q` (включая `test_real_unidoc_binary_end_to_end`), `ruff`, `node --check`; проверить, что `test_real_unidoc_binary_end_to_end` проходит на `sample_pdf` (DOCX/PPTX/XLSX/MD создаются).
- unidoc repo: `cargo test --workspace`; обновить `README.md` (сборка, `scripts/fetch_models.py`, `scripts/package.ps1`, использование CLI, лицензии, ссылки на docs/benchmark.md), `docs/benchmark.md` итоговыми числами, `docs/licenses.md`.
- PdfToAll: обновить `docs/unidoc.md` (реальные команды, статус гейтов, что unidoc пока не в `auto`), `AGENTS.md` (короткий раздел о новом движке и ссылке на `docs/unidoc.md`), закоммитить изменения в обоих репозиториях и запушить.
```powershell
# PdfToAll
git add benchmarks/unidoc_gate.py benchmarks/unidoc_*_results.json docs/unidoc*.md AGENTS.md
git commit -m "docs: record unidoc engine benchmark gates and usage"
# unidoc-engine
git add README.md docs scripts/package.ps1
git commit -m "docs: add packaging, benchmarks and license notes for phase 1"
```
Expected: оба репозитория чистые/запушенные; `git status` не содержит моделей и `dist/`.
