# AGENTS.md — передача контекста

Файл для любого агента (Hermes в Orca, Claude Code, Codex, человек), который продолжает работу над
PdfToAll. Читай целиком перед первой правкой: здесь то, что уже проверено запуском, и то, что
выглядит рабочим, но не проверено.

Обновлено 25.12.2026 (v0.1.36, engine pack 1.0.13): релиз опубликован — PdfToAll **0.1.36**
(тег `v0.1.36`: `.deb` 63 705 614 Б, `.rpm` 63 803 469 Б, `.tar.gz` 62 504 706 Б, windows zip
47 249 212 Б, NSIS 48 930 906 Б, MSI 50 163 712 Б, `SHA256SUMS.txt`), release workflow
`51770980625` успешен; CI main `51772262790` успешен; **engine pack 1.0.13**
(`pdftoall-engines-1.0.13-windows-x64.zip`, 1 812 667 435 Б, SHA-256
`c4c804428ac04099b440e5e224f96d1c9173dbc1af1049584a8a6940e644b36c`, workflow `51772334712`,
внутри код 0.1.36). В PdfToAll 0.1.36 flow-DOCX: реальные x-позиции слов из текстового слоя PDF
(`TextLine.word_boxes`, `attach_word_positions` в `ingest.py`), по-словная/по-пробельная
`w:spacing`-раскладка (неравномерное обоснование, сжатые пробелы `предупрежденияоб`→
`предупреждения об`, вложенные списки с несколькими `<w:tab/>`), `TextRun.rise` и `<w:position>`
для надстрочных/подстрочных знаков (p10 `км²`, p52 `+4°С`), разбиение блоков с переменным
interline-шагом на строки-абзацы, точные x/вертикальные смещения ячеек таблиц
(`TableCell.line_word_boxes`, `text_top_offset`), чистые горизонтальные линейки фона (стр. 2
арктического PDF) — нативные `w:pBdr` вместо PNG; исправлена классификация flow/layout в
`layout-preview.js` (flow с VML-колонтитулами не уходит в layout-рендерер). `benchmarks/docx_audit.py`
+ `tests/test_docx_audit.py`, `tests/test_preview_modes.py`, `tests/test_word_positions.py`.
Word-COM аудит: `Условия полетов в арктике 2022 год.pdf` flow **76/76 стр., 0 bad, 0 missing/extra
(MAE 13.45)**; `quarterly-review.pdf` flow **3/3, 0 bad**; `document_1.pdf` flow **2/2, 0 missing/extra,
текст/таблицы ok**, флаги только `images:0->1` (сложный векторный фон формы всё ещё PNG в flow;
простые линейки уже нативные); layout `document_1`/`quarterly` имеет старые замечания аудита
(вертикальная геометрия/фон). Protokol_BD: UniDoc OCR по-прежнему даёт плохой результат на этом
русском скане; marker/auto с engine pack — чистые 5 стр. (последняя пустая страница источника
опущена), 5 таблиц, визуально близко к скану (мелкие OCR-ошибки `Ne`/`№`). Тесты: PdfToAll
**260 passed, 2 skipped**, `ruff`/`node --check`/`version.py --check --tag 0.1.36` чистые.
Live на установленной 0.1.36: pack 1.0.12→1.0.13 из UI за **269,6 с** (кнопка снова enabled,
`/health` `0.1.36`, все движки true), настройки приложения приведены к `engine=auto`,
`docxMode=flow`; Protokol_BD в UI auto→marker — 16,1 с, предпросмотр DOCX: 5 секций/5 таблиц/
8936 символов, без ошибок; арктический PDF в UI auto→UniDoc — 22,3 с, предпросмотр DOCX:
77 секций/3 таблицы/3 нативные границы абзацев/67854 символа, `Электронный ресурс` и `ISBN`
на месте. Подробности — в разделе «Что проверено запуском».

Обновлено 25.12.2026 (v0.1.35, UniDoc v0.2.2, engine pack 1.0.12): релиз опубликован — PdfToAll **0.1.35**
(тег `v0.1.35`: `.deb` 63 675 002 Б, `.rpm` 63 770 616 Б, `.tar.gz` 62 473 371 Б, windows zip
47 218 136 Б, NSIS 48 898 279 Б, MSI 50 130 944 Б, `SHA256SUMS.txt`), release workflow
`51704803268` успешен; **engine pack 1.0.12** (`pdftoall-engines-1.0.12-windows-x64.zip`,
1 812 651 052 Б, SHA-256 `21ca4932f8a8e6f01c73f4799a449b8810356deeed792e0301a1a8fc622f7dcf`, workflow
`engine-pack.yml` run `51705579147`) и **UniDoc v0.2.2** (CI-ассет `unidoc-engine-0.2.2-windows-x64.zip`,
43 460 329 Б, SHA-256 `5c3eb80e0662237b62158d02fdb491a2ffea43b4e16a5022db4c9e09b508fa91`, release run
`51702969303`; закреплён в `UNIDOC_PACK_VERSION`/`UNIDOC_PACK_SHA256`). В UniDoc 0.2.2: loose-границы
глифов (`loose_bounds` с fallback `tight_bounds`), `TextLine.baseline` и `marker_body_x`, многострочные
повёрнутые заголовки таблиц с позиционными/множественными пробелами, `TableCell.valign`/`line_pitch`,
исправление flush-left ячеек (не `center`). В PdfToAll 0.1.35 flow-DOCX привязан к baseline/интерлиньяжу
PDF (positional-строки не дрейфуют), не дублирует dash-маркеры списков, симметрично центрирует заголовки,
ставит таблицы по исходному x (`tblInd` + левое поле первой ячейки, Word-компенсация), сохраняет
колонтитулы VML-фигурами, фоновые украшения, TOC/номера страниц и переносы; layout-DOCX обновлён под
новую геометрию UniDoc (`tblpX/Y` калибровка +0.34/−0.26pt, baseline/TOC/повёрнутые ячейки). Тесты:
Rust **262 passed**, PdfToAll **246 passed, 1 skipped** с `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/
`ORT_DYLIB_PATH`, `ruff`/`node --check`/`version.py --check --tag 0.1.35`/`cargo fmt`/`cargo clippy` чистые.
Live на установленной 0.1.35: обновление engine pack 1.0.11→1.0.12 из UI (244 с, кнопка снова enabled
без reload), UniDoc 0.2.1→0.2.2 из UI (8,4 с, тост), `/health` `0.1.35`/все движки true; конвертация обоих
файлов через backend (engine=unidoc): арктика flow 3,44 с / layout 1,15 с, `document_1` flow 0,44 с /
layout 0,15 с; Word-рендер установленных результатов — 76/76/2/2 страницы, `word/document.xml` побайтно
совпадает с локально проверенными файлами; TOC, таблицы стр. 28/29/51, повёрнутые шапки, поля формы и
синяя рамка подписи сверены с оригиналом. Подробности — в разделе «Что проверено запуском».

Обновлено 25.12.2026 (v0.1.34, UniDoc v0.2.1, engine pack 1.0.11): релиз опубликован — PdfToAll **0.1.34**
(тег `v0.1.34`: `.deb` 63 647 350 Б, `.rpm` 63 742 288 Б, `.tar.gz` 62 446 329 Б, windows zip
47 190 978 Б, NSIS 48 870 146 Б, MSI 50 106 368 Б, `SHA256SUMS.txt`), release/CI workflows
`51651869657`/`51651862627` успешны; **engine pack 1.0.11** (`pdftoall-engines-1.0.11-windows-x64.zip`,
1 812 625 388 Б, SHA-256 `9afa9cab189c9d259602e9e0c29286658df6a822a2728decafde6b6f8f4e4d3e`, workflow
`engine-pack.yml` run `51652990018`) и **UniDoc v0.2.1** (CI-ассет `unidoc-engine-0.2.1-windows-x64.zip`,
43 454 071 Б, SHA-256 `676b370e185fba0e4ad03e1964e37abf6264c1f5868bfcc218611536c0003241`, release run
`51645965781`; закреплён в `UNIDOC_PACK_VERSION`/`UNIDOC_PACK_SHA256`). Исправлено форматирование UniDoc
на двух реальных файлах (`Условия полетов в арктике 2022 год.pdf`, `document_1.pdf`): движок разделяет
широкие разрывы форм/колонок, склеивает плотные ink-bbox абзацы, собирает строки TOC с номерами страниц,
распознаёт многострочные вертикальные заголовки таблиц и выравнивает выключенные ячейки как justify;
рендереры не растягивают буквы вместо пробелов, подбирают интерлиньяж/шрифт ячеек под фиксированную высоту
строки и дают flow-строкам небольшой запас ширины. Тесты: Rust **262 passed**, PdfToAll **242 passed,
1 skipped** с `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH`, `ruff`/`node --check`/
`version.py --check --tag 0.1.34` чистые, `unidoc_gate.py` exit 0. Live на установленной 0.1.34: pack
1.0.10→1.0.11 из UI (кнопка снова enabled без reload), UniDoc 0.2.0→0.2.1 из UI (~7 с), `/health`
`0.1.34`/все движки true; конвертация обоих файлов через backend (engine=unidoc, flow): арктика 3,7 с
(76 стр. в Word и flow, и layout), `document_1` 0,45 с (2 стр.); TOC, поля формы, таблицы (стр. 28/29/51),
вертикальные шапки, синяя рамка подписи и строки таблиц сверены с оригиналом. Подробности — в разделе
«Что проверено запуском».

Обновлено 24.12.2026 (v0.1.33, engine pack 1.0.10): релиз опубликован — PdfToAll **0.1.33** (тег
`v0.1.33`: `.deb` 63 646 052 Б, `.rpm` 63 740 468 Б, `.tar.gz` 62 447 742 Б, windows zip
47 188 862 Б, NSIS 48 880 180 Б, MSI 50 118 656 Б, `SHA256SUMS.txt`), release workflow run
`51554279733`; **engine pack 1.0.10** (`pdftoall-engines-1.0.10-windows-x64.zip`, 1 812 622 765 Б,
SHA-256 `04af005c5a1af3e601168c1d743e01b028aa5a8171069f29688356ad944c316c`, workflow `engine-pack.yml`
run `51555674840`). Исправлены две ошибки: кнопка удаления/обновления OCR-движков после
установки/удаления оставалась disabled до перезагрузки окна (`finally` в `installEnginePack`/
`removeEnginePack` теперь перерисовывает статус после сброса `enginePackInstalling`); flow-DOCX больше
не дублирует таблицы фоновым слоем — `_flow_background_png` в `render/docx.py` вырезает bbox таблиц из
`Page.background` перед якорем, оставляя украшения вне таблиц. Тесты: **242 passed, 1 skipped** с
`UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH`, `ruff`/`node --check`/`version.py --check
--tag 0.1.33` чистые. Live-проверка установленной 0.1.33: обновление pack 1.0.9→1.0.10 из UI
(кнопка стала enabled без reload), `/health` `0.1.33`/все движки true/UniDoc `0.2.0`, конвертация
`quarterly-review.pdf` в `auto` — DOCX-предпросмотр без наложенной таблицы, в DOCX 0 медиа/якорей и
2 таблицы; OCR `scan_udhr_ru.pdf` через UniDoc — 8,9 с. Подробности — в разделе «Что проверено запуском».

Обновлено 24.12.2026 (v0.1.32, UniDoc v0.2.0, engine pack 1.0.9): релизы опубликованы — PdfToAll
**0.1.32** (тег `v0.1.32`: `.deb` 63 643 374 Б, `.rpm` 63 738 837 Б, `.tar.gz` 62 442 579 Б, windows zip
47 187 138 Б, NSIS 48 877 311 Б, MSI 50 114 560 Б, `SHA256SUMS.txt`), **engine pack 1.0.9**
(`pdftoall-engines-1.0.9-windows-x64.zip`, 1 812 621 609 Б, SHA-256
`625c6b92c61210b3ea545d65895d0bab4ab4774e097935c9876adc1b8b539bc6`, внутри `pdftoall 0.1.32` и
`/unidoc-pack` — подтверждено Range-проверкой ZIP) и **UniDoc v0.2.0** (CI-ассет
`unidoc-engine-0.2.0-windows-x64.zip`, 43 442 649 Б, SHA-256
`b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50`; закреплён в `UNIDOC_PACK_SHA256`).
`auto` использует установленный `unidoc` (Этапы A+B1+C мемо
`docs/superpowers/specs/2026-12-24-unidoc-auto-decision.md`): `detect()` получил `dominant_merged_table`;
простой цифровой PDF → `unidoc`/`native`, формы → всегда `native`, multi-column
`docling`→`marker`→`unidoc`→`native`, скан/изображение `marker`→`unidoc`→`docling`→ошибка (изображение для
`unidoc` — исходный путь без временного PDF); `auto` ничего не скачивает. Live CDP/API-проверка: backend из
engine pack 1.0.9 + UI + Edge: установка UniDoc с реального URL `v0.2.0` по закреплённому SHA (~9 с),
`/health` `unidoc` false→true, конвертация `quarterly-review.pdf` в `auto` (UniDoc, вкладки
DOCX/XLSX/PPTX/MD, MD-предпросмотр «Quarterly Operations Review»), удаление из UI → `unidoc` false;
старый pack 1.0.8 отдаёт 404 на `/unidoc-pack`. Тесты: **240 passed, 1 skipped** с
`UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH` (238 passed, 3 skipped без бинарника), `ruff`/
`node --check`/`version.py --check --tag 0.1.32` чистые; `unidoc-engine` **256 passed**. Подробности — в
разделе UniDoc ниже.

Обновлено 23.12.2026 (v0.1.31): добавлен формат **Markdown (`.md`)**. Новый `render/markdown.py`:
`_prepare_flow_blocks` для OCR-группировки; `_block_line_groups`/`_block_runs` (склейка строк абзаца,
снятие маркеров списков с runs, inline-стили `**bold**`/`*italic*`/`***both***`/`<u>`/`<span
style="color:#...">`/моно `` `code` ``; #000000/#121212 и белый без заливки не оборачиваются);
ATX-заголовки (центрированные/правые — `<hN align>` с `<br>`), центрированные/правые абзацы — `<p align>`,
TOC с отточиями — hard breaks, списки `-`/`1.`/`2)`/буквенные `а)`; простые таблицы — GFM pipe
(`| --- | ---: |`, `<br>`, `\|`), сложные (merge/fill) — HTML `<table border=1>` (`colgroup` из `col_edges`,
`<thead>/<th>`, `rowspan/colspan`, `align`, `background-color`, `<br>`); изображения —
`![image N](data:image/...;base64,...)` (один самодостаточный файл); разрывы страниц —
`<div class="md-page-break" style="page-break-after: always;"></div>`; экранирование Markdown-символов и
line-start. `convert.SUPPORTED=("docx","pptx","xlsx","md")`, `normalize_format()` принимает
`md`/`markdown`/`mdown`; CLI/API/jobs по умолчанию отдают `docx,pptx,xlsx,md`; `render/__init__.py` и
`pyproject.toml` обновлены. Десктоп: `FORMATS`/`MIME` с `md`, чип `MD` включён по умолчанию, новый
`desktop/web/markdown-preview.js` (блочный/строчный парсер, pipe- и HTML-таблицы, inline-форматирование,
data-URI картинки, санитайзер raw HTML, `.md-preview` CSS) и ветка `fmt==='md'` в `app.js`; `index.html` —
MD в заголовке/чипах/форматах. Тесты: новый `tests/test_markdown.py` (4 теста: rich-документ, sample PDF +
CLI alias + дефолты, изображение → data URI, статическая проводка UI) и API-тест `/convert`/`/jobs` с
`markdown`/`md`; всего **165 passed, 1 skipped**, `ruff`/`node --check` чистые. Проверено headless Edge
(предпросмотр `quarterly-review.md`, `arctic.md`, rich-документа). Выпущен релиз v0.1.31 (workflow
`51165264138`) и engine pack **1.0.8** (workflow `51166797319`, 1 812 066 411 Б, SHA-256 `258ebdb0…`, внутри
`pdftoall 0.1.31` с `render/markdown.py`). Локально установлен NSIS v0.1.31 (engine pack 1.0.7 сохранился);
обновлён pack до 1.0.8: скачан/сверен zip (258ebdb0…), распакован `tar.exe` и заменён `pack` вручную после
остановки приложения — встроенный `install_engine_pack` на этой машине падал на распаковке из-за нехватки
места (рядом лежали zip 1.8 ГБ + старый pack 2.66 ГБ + staging); удалены устаревшие `_MEI*` (1.06 ГБ) и
временный zip, сейчас свободно ~5.7 ГБ. Установленная v0.1.31 + pack 1.0.8 (/health 0.1.31, engines все
true) через CDP: `quarterly-review.pdf` — вкладка MD, предпросмотр (h1 «Quarterly Operations Review»,
h2 1–4, 3 списка, 2 таблицы, 2 page-break, 0 ошибок); `page1.png` с `auto` (marker OCR) — MD-предпросмотр с
редактируемым текстом «Quarterly Operations Review…», 3 списка, 1 таблица, 0 ошибок.
Обновлено 23.12.2026 (v0.1.30): после жалобы «изображения не редактируются» выяснилось, что в
установленной v0.1.29 не был установлен engine pack, а `auto` для изображения молча откатывался на native
и вставлял картинку вместо OCR. Исправлено: `convert.parse` для `image + auto` без OCR-движков теперь
бросает `EngineError("image OCR needs an OCR engine, but no OCR engine is installed; install the OCR engine
pack (or choose native to embed the image as a picture)")` (как скан PDF), `engines.resolve_engine` больше не
откатывает изображение на native (сообщение «scanned PDF or image detected…»); `native` вставляется
картинкой только при явном выборе. UI: `humanizeJobError` переводит ошибки OCR на русский (с указанием
установить движки или выбрать native), в карточке ошибки появляется кнопка «Установить движки OCR», при
добавлении изображений без OCR показывается предупреждающий тост, обновлены подсказки движка и статус
engine pack. Тест `test_image_auto_requires_ocr_and_uses_available_engine` обновлён; всего **160 passed,
1 skipped**, `ruff`/`node --check` чистые. Выпущен релиз v0.1.30 (workflow `51149611080`; engine pack остался
1.0.7, т.к. с установленным пакетом OCR-ветка уже работает). На этой машине установлен v0.1.30 и локально
поставлен engine pack 1.0.7 (через `install_engine_pack` с `PDFTOALL_ENGINE_PACK_URL=file://…zip`, SHA-256
совпал; временный zip удалён; `%LOCALAPPDATA%\PdfToAll\engines\pack\VERSION=1.0.7`). Проверено:
установленная v0.1.30 без pack на изображении с `auto` показывает русскую ошибку и кнопку установки; после
установки pack `auto` на PNG-странице `page1.png` (1310×1853) через CDP даёт редактируемый DOCX (текст
Quarterly Operations Review в предпросмотре, 0 картинок), XLSX «Документ»/`P1_T1`/`Index`, PPTX 1 слайд/
26 текстовых блоков/1 таблица, 0 ошибок; Word/Excel/PowerPoint COM открывают результаты.
Обновлено 22.12.2026 (вечер, v0.1.29): добавлен ввод изображений PNG/JPEG/WebP/BMP/TIFF/GIF.
Новый `src/pdftoall/image_input.py`: `is_image_file`/`is_supported_input_name`, `image_to_document` (native:
один `Block(kind="image")` на кадр, A4-альбом для горизонтальных/книга для вертикальных, поля 18pt, исходные
байты PNG/JPEG сохраняются при отсутствии EXIF-поворота, EXIF-транспонирование, прозрачность в PNG),
`image_to_pdf`/`image_as_pdf` (временный PDF для OCR/LibreOffice, длинная сторона ≤ A4, прозрачность на белом,
JPEG quality=95, многостраничный TIFF). `parse`: native строит документ напрямую; `auto` при доступном
marker/docling временно оборачивает картинку в PDF и делает OCR, без OCR-движков откатывается на native;
явные docling/marker идут через временный PDF; ошибки декодирования → `PDFInputError("cannot read image: …")`.
`detect()` для изображения возвращает `pages` (число кадров), `scanned=True`, `recommended_engine="marker"`.
`resolve_engine("auto")` для изображения без OCR возвращает native. `convert_with_libreoffice` оборачивает
изображение во временный PDF с тем же stem. CLI принимает файлы/каталоги с изображениями (рекурсивный обход
`*.pdf` + картинки), API `_safe_name`/`jobs._safe_upload_name` сохраняют расширение изображения (раньше
дописывали `.pdf`), `api._safe_name` и jobs работают с `photo.png` без переименования. UI: `accept` и
drag&drop принимают PNG/JPG/WebP/BMP/TIFF/GIF, бейдж карточки показывает формат (`PNG`, `JPG`, …),
`renderImagePreview` показывает исходную картинку с `naturalWidth×naturalHeight` и чистит blob URL,
заголовок панели «Исходный PDF»/«Исходное изображение»; заголовки/подсказки обновлены под PDF и изображения.
Предпросмотр: `layout-preview.js` направляет image-only layout-DOCX (нет `w:t`, есть `wp:anchor`) в layout-
рендерер; `xlsx-preview.js` читает `xl/drawings/drawing*.xml` (+rels/media) и рисует внедрённые картинки
поверх листа, учитывает пустые строки/колонки из `<cols>/<row ht>` и зумит canvas (не только таблицу), чтобы
рисунки не съезжали; `styles.css` — `.img-badge`, `.source-image`, `.xlsx-sheet-canvas/.xlsx-sheet-image`.
Тесты: новый `tests/test_image_input.py` (9 тестов: detect/parse native, EXIF+multi-TIFF, DOCX/PPTX/XLSX,
auto fallback/marker mock, image_to_pdf, CLI, битые картинки, LibreOffice mock, статическая проверка UI) и
API-тест `/detect`/`/convert`/`/jobs` с PNG; всего **160 passed, 1 skipped**, `ruff`/`node --check` чистые.
Проверено: реальный PNG 800×500 в debug-оболочке через CDP (бейдж PNG, исходник 800×500, DOCX layout 1
страница/1 anchor, flow 1 inline picture, XLSX «Документ» 1 картинка, PPTX 1 слайд/1 picture, 0 ошибок);
Word/Excel/PowerPoint COM открывают и экспортируют все три результата; marker OCR на PNG → «HELLO IMAGE».
Выпущен релиз v0.1.29 (workflow `51133467260`, NSIS установлен локально) и engine pack **1.0.7** (workflow
`51135242001`, 1 812 059 243 Б, SHA-256 `8af3d30c…`, 36 422 записи, внутри `pdftoall 0.1.29` с
`image_input.py`), URL Range 206; установленная v0.1.29 с `auto` на PNG без engine pack откатилась на native
и показала 1 страницу DOCX/1 картинку в XLSX/1 слайд PPTX без ошибок.
Обновлено 22.12.2026 (вечер, v0.1.28): строки одного PDF-блока в PPTX больше не разложены по отдельным
текстовым полям. `render/pptx.py`: один textbox на абзац/заголовок; проза/списки с одинаковым отступом
продолжений — один `<a:p>` с мягкими переносами `<a:br/>`, `a:lnSpc spcPts` по медианному межстрочному
интервалу PDF, `marL`/`indent` для красной строки/висячего выступа и `justify`/`left`; при разных x0
продолжений (центрованные блоки, часть TOC) — несколько `<a:p>` в том же одном textbox (строки не
переформатируются, наложений нет). На арктическом PDF 1413 строк → **460 textbox'ов** (было 1487
`.pp-text` в предпросмотре), 76 слайдов, 483 shape. Попутно исправлен `pptx-preview.js` для многострочных
блоков: `font-size` абзаца берётся по самому крупному run (иначе 18pt strut раздувал межстрочный интервал
и блоки налезали друг на друга) и читаются `pPr@marL`/`indent`. Новый тест
`test_pptx_groups_multiline_blocks_into_one_textbox`, всего **150 passed, 1 skipped**, `ruff`/`node --check`
чистые. Проверено PowerPoint 16 COM (76 стр., без наложений; `quarterly-review` 4 стр.) и установленной
v0.1.28 через CDP (76 визуальных слайдов/460 блоков/3 таблицы/20 картинок/0 ошибок). Выпущен релиз v0.1.28
(workflow `51110919517`, NSIS установлен локально) и engine pack **1.0.6** (workflow `51112826262`,
1 812 054 435 Б, SHA-256 `4d5a56ee…`, внутри `pdftoall 0.1.28` с новым `pptx.py`), URL Range 206.
Обновлено 22.12.2026 (вечер, v0.1.27): PPTX-рендерер и визуальный предпросмотр PPTX в оболочке.
`render/pptx.py`: таблицы сохраняют объединения (`cell.merge`, `gridSpan`/`rowSpan`), явные границы
`a:lnL/R/T/B` и стиль `No Style, No Grid` при `border_color`, многострочный текст через `<a:br/>` и
`line_spacing=0.95`, поля через `cell.margin_*` (`tcPr@marL/marR/marT/marB`, а не `tf.margin_*`, который
писал `bodyPr` и не действовал в PowerPoint), повёрнутые заголовки `a:tcPr vert="vert270"`/`vert`; `MAX_TABLE_ROWS=16`
сохранён (14-строчная `P51_T3` не рвётся, >16 строк делится с повтором шапки; 76 слайдов на арктическом PDF);
титульный слайд — явные textbox'ы на `blank`-layout. Новый `desktop/web/pptx-preview.js` (ES-модуль на JSZip) —
визуальный офлайн-рендерер PPTX: слайды по `presentation.xml`/rels, текст/runs/шрифты/цвета/выравнивание/anchor,
картинки через blob URL, таблицы с `gridSpan`/`rowSpan`/`hMerge`/`vMerge`, границами/заливками/полями и
вертикальным текстом `vertical-rl` + `rotate(180deg)`, `zoom` по ширине панели, до 120 слайдов; `app.js` в
ветке PPTX сначала вызывает `tryRenderPptxPreview`, при false/ошибке — старый текстовый список fflate (40
слайдов); стили `.pptx-canvas`/`.pp-*` в `styles.css`. Тесты: `test_rotated_table_cell_direction_and_xlsx_rotation`,
`test_pptx_table_preserves_merges_lines_and_restarts_title_layout` (merge/`<a:br/>`/`a:lnL`/vert),
`test_pptx_table_split_threshold_keeps_14_rows_and_repeats_header`, статическая проверка проводки preview;
всего **149 passed, 1 skipped**, `ruff`/`node --check` чистые. Проверено: PowerPoint 16 COM открывает и
экспортирует PPTX (76 слайдов; sample 4 слайда), debug-оболочка и установленная v0.1.27 через CDP на
арктическом PDF показывают 76 `.pptx-canvas`/3 таблицы/20 картинок/0 ошибок (fallback не срабатывает), порт
освобождён. Выпущен релиз v0.1.27 (workflow `51094905382`; NSIS установлен локально) и engine pack **1.0.5**
(workflow `51096489776`, 1 812 053 800 Б, SHA-256 `81d55af3…`, внутри `pdftoall 0.1.27` с новым `pptx.py`);
URL Range 206, 36 421 запись.
Обновлено 22.12.2026 (вечер, v0.1.26): проверен реальный 76-страничный цифровой учебник
`Условия полетов в арктике 2022 год.pdf` (A5, 66 374 символа, Acrobat PDFMaker) и улучшено
определение форматирования native-конвейера. Белые фоновые `rect` (PDFMaker) больше не считаются
таблицами/векторной графикой: вместо 11 «таблиц» и ложной PNG на стр. 5 — 3 реальные таблицы
(`P28_T1` 9×2, `P29_T2` 9×2, `P51_T3` 14×13) и 11 реальных изображений; XLSX больше не падает на
`MergedCell.value` (перекрывающиеся спаны). `_lines_from_chars` не разрывает обоснованные строки с
пробельными глифами; абзацы склеиваются с красной строкой/`justify`, заголовки получают уровни
(главы/`2.1`/`4.4.1`/`Контрольные вопросы`, стили Heading 1–3 в flow), буквенные списки `а)–г)`
сохраняются, нумерованные списки перезапускают нумерацию (`w:startOverride`), оглавление с отточиями
группируется по записям с `<w:br/>`, повёрнутые заголовки таблиц восстанавливаются из `cell.runs`
(`TableCell.rotation=90`, `w:textDirection btLr`, XLSX `textRotation=90`, вертикальный текст в
`layout-preview.js`/`xlsx-preview.js`), `newton` → `Times New Roman`, мягкие переносы без лишнего
пробела, номера страниц/`ГЛАВА N`/`Таблица N`/год на обложке не теряются, native-flow низ страницы
18 pt (79 стр. flow, layout ровно 76). Новый `tests/test_formatting_detection.py` (6 тестов), всего
**146 passed, 1 skipped**, `ruff`/`node --check` чистые. Выпущен релиз v0.1.26 (workflow
`51047929591`) и engine pack **1.0.4** (workflow `51049787894`, 1 812 043 359 Б, SHA-256
`3edf0360…`, внутри `pdftoall 0.1.26` с новым `ingest.py`). NSIS 0.1.26 установлен локально;
установленная оболочка через CDP на этом PDF показала 76 секций/3 таблицы DOCX и 5 листов XLSX без
ошибок, порт освобождён после закрытия.
Обновлено 22.12.2026 (день, v0.1.25): предпросмотр XLSX в оболочке приведён к реальному файлу —
OCR-страницы листа «Документ» собираются теми же абзацами/списками, что flow-DOCX
(`_prepare_flow_blocks`), а смешанные inline-стили (`Председатель:` жирный курсив + обычный текст)
пишутся как rich-text `inlineStr` (`CellRichText`) и рисуются в `xlsx-preview.js` по `<is><r>`.
`_doc_rich_blocks` склеивает одинаковые соседние runs и убирает whitespace-only runs: Excel 16
переставал открывать книгу из-за одиночного `<t> </t>` (openpyxl писал валидный XML без
`xml:space`); после нормализации Excel COM открывает и печатает `Protokol_BD.xlsx` в 5 страниц.
Новый тест `test_xlsx_print_sheet_groups_ocr_runs_and_avoids_excel_breaking_rich_text`;
всего **140 passed, 1 skipped**, `ruff`/`node --check` чистые. Выпущен релиз v0.1.25 (workflow
`50991480901`), engine pack обновлён до **1.0.3** (workflow `50992825710`, asset 1.81 ГБ:
`VERSION=1.0.3`, внутри `pdftoall 0.1.25` с новыми `_doc_rich_blocks`/`_prepare_flow_blocks`).
Локально установлен NSIS 0.1.25; установленная оболочка проверена через CDP на `document_1.pdf`
(DOCX flow + XLSX «Документ»), sidecar поднимается/останавливается, порт освобождается.
Обновлено 20.12.2026 (вечер, редактируемый DOCX): по замечанию о неудобстве текстовых блоков
API/desktop по умолчанию отдают `docx_mode=flow` (обычные абзацы/списки/таблицы без VML-полей;
точная вёрстка — явный `layout`/`--docx-mode layout`); в UI добавлен переключатель DOCX-режима.
`flow` склеивает OCR-строки в логические абзацы/списки, таблицы строит с `col_edges`/`row_edges`/
`colspan`/`rowspan`/переносами ячеек; на `Protokol_BD.pdf` — 36 содержательных абзацев + 5 таблиц,
0 текстовых полей, 5 страниц (пустая последняя PDF-страница не создаётся). Тесты 129 passed, 1 skipped.
Обновлено 21.12.2026: предпросмотр в оболочке (`docx-preview`) исправлен под файл Word —
`experimental: true` (табы), убраны `ignoreWidth/ignoreHeight`, CSS-override heading-цвета,
`stretchJustifiedBreaks` для justified-абзацев с `<w:br/>`; в генераторе стилям
`Heading N Char` заданы шрифт/цвет/жирность заголовков. Проверено headless-рендером актуального
`app.js` в Edge. Тесты 129 passed, 1 skipped.
Обновлено 21.12.2026 (вечер, таблицы форм `document_1.pdf`): ландшафтный бланк ПФР (2 стр.,
сложные таблицы 11 колонок с `rowspan=2/3`/`colspan=3/8`, подчёркивания полей, синяя подпись).
Исправлено: `_extract_vector_graphics` больше не превращает тонкие rect-полосы (подчёркивания) в
PNG и не вырезает значения полей; `NotoSans`/OpenSans → `Arial`; `detect()` через
`_has_dominant_merged_table()` направляет `auto` в `native` (ширина таблицы ≥80%, высота ≥25%
страницы, есть объединения), не меняя маршрутизацию arXiv/IRS W-9; flow-DOCX сохраняет строки и
координаты формы табами, цвета, точные высоты строк и переносы/стили ячеек таблиц; layout-DOCX
получает подчёркивания из `Page.background`, точный line pitch и `w:br` в ячейках; XLSX переносит
ширины/высоты/объединения/шрифты/цвета/заливки/границы/выравнивание и форматы чисел; новый
`desktop/web/xlsx-preview.js` рисует XLSX в предпросмотре оболочки по стилям из
`styles.xml` (ширины/высоты/merges/границы/шрифты), `layout-preview.js` исправлен для
`vMerge`-таблиц (`rowspan` больше не дублируется) и run `w:spacing`. Word-экспорт `document_1`:
layout diff 12.45/10.41, flow 15.47/17.23 (2 стр.); flow получил фоновый слой декораций
(подчёркивания/рамка подписи) и корректные `tcW` continuation-ячеек; XLSX получил печатный
лист «Документ» (весь PDF: текст, таблицы, подписи, колонтитулы, разрывы страниц; Excel COM
экспортирует 2 страницы A4 landscape как оригинал). Проверено в реальной debug-оболочке через
CDP (DOCX, XLSX `P1_T1`/`P2_T2`/«Документ»). `tests/test_form_fidelity.py` (+7), всего
**136 passed, 1 skipped**, `ruff`/`node --check` чистые. Подробности — `docs/layout_fidelity.md`.
Обновлено 22.12.2026: по замечаниям после проверки `document_1`/`Protokol_BD`:
- лист «Документ» теперь **первый** в книге XLSX (затем таблицы `P...`, `Index` последним,
  активен «Документ»); порядок проверен тестами и Excel COM (2 стр. печати `document_1`);
- XLSX-предпросмотр в оболочке приведён к реальному виду Excel: межстрочный `1.25` вместо
  растянутого `2.05` (иначе текст в ячейках выглядел иначе, чем в файле), `vertical=center` →
  CSS `middle`, пустые границы не рисуют лишнюю сетку; по умолчанию открывается «Документ»;
- flow-DOCX для строк правее поля (подпись `(дата) (подпись) (инициалы...)`) использует ведущий
  таб и нулевой отступ абзаца — `docx-preview` перестал сдвигать фрагменты относительно Word;
- OCR-таблицы (`ocr_layout.py`): выравнивание ячеек выводится **по колонке** (медианы зазоров),
  шапка/полноширинные строки центрируются, строки-продолжения таблиц на новой странице не
  считаются шапкой; в flow OCR-таблицах высоты строк `atLeast` (не `exact`) и нижнее поле 36 pt —
  `Protokol_BD.pdf` снова 5 страниц без обрезанных строк, шапки по центру, ФИ/руководители
  влево, организация/места по центру как в оригинале. Тесты +3 (`test_form_fidelity.py` 8,
  `test_ocr_layout.py` +2), всего **139 passed, 1 skipped**, `ruff`/`node --check` чистые.
Обновлено 21.12.2026: исследованы внешние PDF→DOCX движки (Artifex pdf2docx, SecurityRonin/pdf2docx,
PaddleOCR recovery_to_doc, pdf-to-docx-skill), ни один не дал точной вёрстки обычного текста на
русском скане; в собственный движок добавлены inline-жирность/курсив по растру, мягкие переносы
строк с justify, отступы/табы и поля по тексту (подробности — `docs/layout_fidelity.md`).
Обновлено 20.12.2026 (вечер, OCR сканов): сканы с таблицами (`Protokol_BD.pdf`, 6 стр.) теперь
обрабатываются marker через синий канал (убирает синюю печать поверх текста), сырые `page.lines`
Indra (точные строки/координаты) и OpenCV-детекцию линий таблиц (`ocr_layout.py`: `col_edges`/
`row_edges`, объединённые `colspan`-строки, сдвинутая шапка, переносы строк в ячейках через `<w:br/>`,
нормализация `№ п/п`/`Руководитель/`); diff Word-скана 21.56→16.59 / 24.69→22.14 / 27.15→25.73 /
25.62→22.83 / 17.90→15.60, XLSX получает 5 листов таблиц. Тесты 126 passed, 1 skipped.
Обновлено 20.12.2026 (вечер): расширенный Word-аудит публичного корпуса через
реальный невидимый экспорт Microsoft Word 16 → PDF и pdfium-сравнение; исправлены justify с красной
строкой, bullet `(cid:127)`/таб, пробелы/разбиение строк, склейка колонок, тонкие границы таблиц,
алиасы шрифтов (`SegoeUI`→`Segoe UI`, `SFTT1000`→Arial, `BdIt`, `CMSY`→Cambria Math и др.),
трекинг строк под метрики Word-шрифтов; повёрнутый текст (штамп arXiv, подписи IRS W-9) вставляется
PNG-блоком по bbox; W-9 docling с фоновым векторным слоем визуально близок (diff 16.50).
DeskDive 0.4.1 установлен (`%LOCALAPPDATA%\DeskDive\bin\deskdive.exe`, `doctor` ok, MCP
`deskdive` в `~/.config/opencode/opencode.json`). Тесты: 121 passed, 1 skipped.

Обновлено 19.12.2026 на Windows-машине: DOCX по умолчанию собирается в **точном layout-режиме** по
координатам PDF (VML-текстовые поля с реальными абзацами/запусками Word, плавающие таблицы `w:tblpPr` с
сеткой/заливками/границами, привязанные DrawingML-картинки, фоновый векторный слой линий/плашек,
колонтитулы/номера страниц на местах); потоковый режим остался через `--docx-mode flow`/`docx_mode=flow`.
Native извлекает богатые строки (runs/цвет/курсив/жирность), геометрию/стили/объединения таблиц, разбивает
строки по горизонтальным разрывам, хранит колонтитулы в `Page.furniture`, рендерит векторные формы в
`Page.background`; docling/marker на цифровых PDF обогащаются шрифтами/строками из текстового слоя, marker
получает растровые картинки из цифрового PDF; PPTX получил построчное позиционирование/цвета/стили таблиц,
XLSX — заливки/шрифты/выравнивание ячеек. Десктоп-предпросмотр layout-DOCX — собственный офлайн-рендерер
`desktop/web/layout-preview.js` (docx-preview остаётся fallback для flow). Версия 0.1.24: при занятом порту 8765
(чужой процесс отвечает 404 на `/health`) Rust проверяет идентичность API через `/health` (`api_is_pdftoall`),
выбирает свободный порт 8766–8799 (`api_port`), поднимает sidecar на нём, фронтенд следует за `api_port`
(пользовательский URL сохранён как `apiCustom`); при первом запуске UI показывает «Запускаем локальный API…»
(25 с grace), sidecar логирует запуск/вывод в `%LOCALAPPDATA%\PdfToAll\logs\api.log`/`api-server.log`, команда
`backend_status` отдаёт диагностику; engine pack 1.0.2 собирается и загружается в релиз workflow
`.github/workflows/engine-pack.yml` (`packaging/warm_engine_pack_models.py`), URL остаётся
`v0.1.22/pdftoall-engines-1.0.2-windows-x64.zip`. Как устроено окружение на той машине — в разделе
«Окружение на Windows-машине».

До этого (18.12.2026): движки docling и marker проверены на реальных PDF; дефекты 1–11 исправлены; адаптеры
docling/marker передают геометрию, уровни заголовков, списки и таблицы; добавлен `--engine auto`; API получил
фоновые задания с прогрессом/отменой; CLI — пакетный режим и `serve`; добавлена десктоп-оболочка Tauri 2
(`desktop/`, предпросмотр, сохранение через нативный диалог, NSIS + MSI); добавлены `packaging/version.py`,
`packaging/collect_licenses.py`, бенчмарки и корпуса (публичный, OCR, грязные/камерные сканы, рукописный
Gettysburg Address, сравнения с LibreOffice и Stirling-PDF); API-sidecar встроен в Tauri; engine pack
(docling + marker + модели) ставится/удаляется из приложения и чистится NSIS-uninstaller'ом.

## UniDoc (Rust, экспериментальный движок `unidoc`)

Отдельный MIT-движок `vkust/unidoc-engine` (`..\unidoc-engine`): цифровые PDF, сканы и изображения →
JSON `pdftoall-document/1`; PdfToAll вызывает `unidoc-engine parse <файл> --json` и переводит JSON в
`Document` (рендеры DOCX/XLSX/PPTX/MD общие). Включается явно (`-e unidoc`, `engine=unidoc`, пункт UI
`UniDoc`) и с 2026-12-24 участвует в `auto`, если `available_engines()["unidoc"]` (пакет/бинарник
установлен), не входит в engine pack; `auto` сам ничего не скачивает и не делает retry при ошибке парса.
Маршрутизация `auto` (Этапы A+B1+C): простой цифровой PDF → `unidoc` (без него `native`); форма с
доминирующей merged-таблицей (`detect()["dominant_merged_table"]`) → всегда `native`; multi-column →
`docling`→`marker`→`unidoc`→`native`; скан/изображение → `marker`→`unidoc`→`docling`→`EngineError`
(изображение для `unidoc` разбирается по исходному пути, без временного PDF). Без пакета/бинарника
поведение `auto` прежнее.
**Phase 2 (v0.2.0, 24.12.2026)** завершена: адаптивная OCR-предобработка (наклон/тени/шум/апскейл,
обратимая карта координат), тайлинг детектора, compact fallback `rec_en` (`role: fallback`, height 68),
таблицы/формы (секции бланков, частичные/открытые границы, безлинейные таблицы, OCR-таблицы с тёмной
шапкой), `unidoc-types` (layout без PDFium/ORT), `forbid(unsafe_code)`, потоковый JSON CLI,
`scripts/verify_package.py`, release workflow, установка UniDoc-пакета из UI/API (`src/pdftoall/unidoc_pack.py`,
`GET/POST/DELETE /unidoc-pack`, `%LOCALAPPDATA%\PdfToAll\unidoc`, проверка SHA-256/zip-slip/лимитов,
атомарная замена, `PDFTOALL_UNIDOC_*`/`UNIDOC_TIMEOUT`). Итоговые гейты (release exe, CPU): dirty
**0.9698/0.8847**, camera **0.9617/0.9147**, handwriting **0.5848/0.5363**, таблицы public **8/10 recall
0.8000, 0 ложных** (0.80 — структурный максимум: 5 «таблиц» native — панели рисунка BERT), clean OCR
**0.9927/0.9875**, synthetic 7/7 **0.9947/0.9947** recall 1.000 cell 0.9875; `unidoc_gate.py` 4/4 PASS
(quarterly 1.0/1.0; arXiv ResNet 0.9931/0.9816, BERT 0.9840/0.9744; arctic 0.9984/0.9981, 76 стр./3 табл.);
публичный корпус 7/7 без ошибок (18.1 с, 8 таблиц). Память: arctic 76 стр. ~35.4 МБ, A4 200 dpi скан
~283.4 МБ (≤500 МБ); холодный старт цифрового PDF 136 мс (≤300 мс). Опубликованный релиз `unidoc-engine` `v0.2.0` (2026-12-24): CI-ассет (MSVC)
`unidoc-engine-0.2.0-windows-x64.zip` — 18 записей, **43 442 649 Б (41.43 MiB)**, SHA-256
`b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50` (из `.zip.sha256`); локальная GNU-сборка
(не релизный ассет, для сравнения) — 43 213 751 Б (41.21 MiB), SHA-256 `8f06c8db…` (модели 8 файлов,
29 694 871 Б; `docs/benchmark.md` в zip не входит). `UNIDOC_PACK_SHA256` в `src/pdftoall/unidoc_pack.py` закреплён
на CI SHA → на Windows x64 установка пакета из UI/API работает по умолчанию без env; override
(`PDFTOALL_UNIDOC_PACK_URL`/`PDFTOALL_UNIDOC_PACK_SHA256`, `file://`) — для тестов/dev, при пустом/невалидном SHA
установка отказывает до сети. Ручная распаковка в `%LOCALAPPDATA%\PdfToAll\unidoc` + `VERSION=0.2.0` —
офлайн-вариант. Тесты: `unidoc-engine` **256 passed** (`cargo test --workspace --locked`), PdfToAll **240 passed,
1 skipped** с `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH` (238 passed, 3 skipped без бинарника),
`ruff`/`node --check`/`version.py --check --tag 0.1.32` чистые. **Релизы 24.12.2026 опубликованы:** PdfToAll `v0.1.32` (тег `v0.1.32`; ассеты `.deb` 63 643 374 Б, `.rpm`
63 738 837 Б, `.tar.gz` 62 442 579 Б, windows zip 47 187 138 Б, NSIS 48 877 311 Б, MSI 50 114 560 Б,
`SHA256SUMS.txt`); engine pack **1.0.9** приложен к `v0.1.32` (`pdftoall-engines-1.0.9-windows-x64.zip`,
**1 812 621 609 Б**, SHA-256 `625c6b92c61210b3ea545d65895d0bab4ab4774e097935c9876adc1b8b539bc6`, workflow
`engine-pack.yml` run `51544525836`; внутри `pdftoall 0.1.32` и `/unidoc-pack` — проверено HTTP Range по ZIP);
старый pack 1.0.8 на `v0.1.31` отдаёт 404 на `/unidoc-pack`. `main.rs` `ENGINE_PACK_VERSION=1.0.9`,
`ENGINE_PACK_URL` → `v0.1.32/pdftoall-engines-1.0.9-windows-x64.zip`; дефолты `engine-pack.yml` —
`v0.1.32`/`1.0.9`. Live CDP/API-проверка (backend из engine pack 1.0.9 + UI + Edge): установка UniDoc из
реального релиза `v0.2.0` по закреплённому SHA (~9 с), `/health` `unidoc` false→true, конвертация
`quarterly-review.pdf` в `auto` (UniDoc; DOCX/XLSX/PPTX/MD + MD-предпросмотр), удаление из UI → `unidoc` снова
false. Uninstaller NSIS (`installer-hooks.nsh`, `NSIS_HOOK_PREUNINSTALL`) удаляет и `engines`, и `unidoc`.
Отчёты/доки: `docs/unidoc.md`, `docs/unidoc_phase2_gate.md`
(`benchmarks/unidoc_phase2_results.json`, baseline FAIL — `docs/unidoc_phase2_baseline.md`),
`docs/unidoc_*_benchmark.md` (перегенерированы), `unidoc-engine/docs/benchmark.md`; решение по `auto`
одобрено и реализовано (Этапы A+B1+C) — `docs/superpowers/specs/2026-12-24-unidoc-auto-decision.md`
(отчёты бенчмарков не перегенерировались; будущие прогоны с `UNIDOC_ENGINE_BIN` дадут `unidoc` в `auto_choice`).

## Что это за проект

`pdftoall` — конвертер PDF и изображений → DOCX / XLSX / PPTX, работающий локально. CLI + локальный HTTP-сервис
(FastAPI) + десктоп-оболочка на Tauri 2 (`desktop/`). Лицензия MIT, третьи стороны — см. `docs/licensing.md`.

Репозиторий: https://github.com/vkust/PdfToAll (публичный). Ветка `main`, релизы по тегам `v*`.
Текущая версия `0.1.36`; релиз v0.1.36 опубликован с `.deb` (63 705 614 Б), `.rpm` (63 803 469 Б),
`.tar.gz` (62 504 706 Б), windows `.zip` (47 249 212 Б), `PdfToAll_0.1.36_x64-setup.exe` (48 930 906 Б),
`PdfToAll_0.1.36_x64_en-US.msi` (50 163 712 Б), `SHA256SUMS.txt` (579 Б) и
**OCR engine pack 1.0.13** (`pdftoall-engines-1.0.13-windows-x64.zip`, 1 812 667 435 Б, SHA-256
`c4c804428ac04099b440e5e224f96d1c9173dbc1af1049584a8a6940e644b36c`, workflow `engine-pack.yml` run
`51772334712`); в паке version 1.0.13 и код `pdftoall 0.1.36` с обновлёнными рендерерами. Предыдущие релизы
v0.1.35 (pack 1.0.12, UniDoc 0.2.2), v0.1.34 (pack 1.0.11, UniDoc 0.2.1) и более старые остаются в истории.

## Как устроено (и почему именно так)

```
PDF ──▶ движок ──▶ Document (model.py) ──▶ рендереры (render/*) ──▶ .docx/.pptx/.xlsx
        native | docling | marker
```

- `model.py` — контракт продукта (`Document/Page/Block/Table/ImageAsset`, `TextRun/TextLine/TableCell`):
  `Block.lines` (строки с bbox/runs/шрифтом/кеглем/цветом/italic/justify), `Block.font_name/color/italic/align`;
  `Table.col_edges/row_edges/cells` (сетка с `TableCell`: bbox, rowspan/colspan, fill, color, font_name/size,
  bold/italic, align, pad_left/right/top/bottom), `border_color/border_width`; `Page.furniture` (колонтитулы/
  номера страниц, не входят в `Page.text`, рендерятся в layout) и `Page.background` (`ImageAsset` фонового
  векторного слоя). Любой движок, возвращающий `Document`, автоматически получает все три рендерера; любой новый
  рендерер работает со всеми движками. Не ломай эту границу: специфика формата — в `render/`, специфика движка — в
  адаптере `engines.py`.
- `render/docx.py` — диспетчер: `render_docx(doc, out, mode="layout")` (default) → `render/docx_layout.py`;
  `mode="flow"` → `_render_flow_docx` (классический линейный DOCX: `Heading 1..4`, `List Bullet`/`List Number`,
  `Table Grid`, шрифты/кегли/выравнивание по bbox, страница/поля из PDF; старые тесты `test_docx_flow_*`
  проверяют этот режим). `convert(docx_mode=...)`, CLI `--docx-mode layout|flow`, API-формы `docx_mode`,
  `JobManager` снапшот/задание содержат `docx_mode`; для совместимости старых fake-конвертеров в `jobs.py`
  `docx_mode` передаётся только если он не `layout`.
- `render/docx_layout.py` — точная вёрстка:
  - каждая страница — отдельная секция Word с точным размером/ориентацией и нулевыми полями; потоковая высота
    anchor-абзаца 1pt + `w:sectPr`, поэтому число страниц совпадает с PDF;
  - текст — VML `v:shape` (`#_x0000_t202`, `v:shape` с `shapetype` один раз) + `v:textbox inset=0` →
    `w:txbxContent` с реальными `w:p`/`w:r`/`w:rPr` (rFonts/b/i/color/sz/u); позиция
    `position:absolute;margin-left/top:...pt;...mso-position-*-relative:page;mso-wrap-style:none`, z-index;
  - native-строки: отдельный `w:p` на строку PDF с `w:spacing line=... lineRule=exact` и `w:ind`/`w:jc`
    (`justify` для не-последних строк с `right_indent` до исходного `line.x1+0.4pt`), ширина поля с запасом;
    без строк (OCR) — один абзац, `estimate_font_size(text,width,height)` (высота строки 1.15*fs + 0.89*fs,
    ширина с запасом 6 %, средний символ 0.5*fs), выравнивание center/right определяется для однострочных узких
    блоков; `estimate_font_size` используется и в PPTX;
  - таблицы — сырой `w:tbl` с `w:tblpPr` (`vertAnchor/horzAnchor=page`, `tblpX/Y` в twips, `tblOverlap=overlap`),
    `w:tblW/tblLayout=fixed/tblGrid/gridCol`, `w:trHeight hRule=exact`, `w:tcW`, `w:gridSpan` + `w:vMerge`
    (`restart`/продолжения), `w:shd` fill, `w:tcMar` (left/right под align; `pad_right` для right),
    `w:vAlign=center`, `w:tblBorders` цвет/толщина из PDF, стилизованные runs; для не-native таблиц при наличии
    `Page.background` границы отключаются (`nil`), т.к. оригинальные линии/заливки рисует фоновый слой; для
    неизвестных таблиц без фона — серые границы 0.5pt;
  - картинки — `run.add_picture` (inline) конвертируется в `wp:anchor` (`behindDoc=1`, `wrapNone`,
    `positionH/V relativeFrom=page`, `posOffset` EMU, `extent` EMU, relativeHeight); фоновая графика
    `Page.background` — отдельный anchor 0,0 размером страницы с наименьшим relativeHeight;
  - колонтитулы `Page.furniture` рендерятся вместе с блоками; пустые/битые блоки пропускаются.
- `ingest.py` — native-движок: pdfplumber → символы → строки → блоки + растровые изображения
  (`page.images` → `page.crop(bbox).to_image(...).original` → PNG в `ImageAsset`) + векторная графика
  (`_extract_vector_graphics`: кластеры `page.lines/rects/curves` с шагом слияния 24pt, ≥5 объектов, ≥24×12pt,
  есть rect/curve, без объектов внутри таблиц/растровых картинок, без полноcтраничных фонов и длинных правил;
  рендер `page.crop(...).to_image(resolution=150)`, символы внутри bbox графики исключаются из текстового слоя);
  полноcтраничное изображение при наличии текстового слоя (≥40 символов) пропускается, чтобы не дублировать
  скан и текст. **v0.1.22:** `_line_from_chars`/`_lines_from_chars` группируют символы в runs (шрифт/кегль/
  bold/italic/color `#RRGGBB`, `_color_hex` для gray/RGB/CMYK, `_clean_font_name`, `_is_bold_font`,
  `_is_italic_font`), разбивают строку по горизонтальным разрывам > max(24pt, 3×кегля) (колонки, левый/правый
  колонтитул, номер страницы); `_merge_markers` маппит ZapfDingbats `l/n/u/m/q` в `●/■/◆/□/❖` с исходным
  кеглем (шрифт dingbat→Arial); `_blocks_from_lines` строит `Block.lines` (`TextLine`+`TextRun`), цвет/курсив/
  `align` (`center`/`right`/`justify` по левым/правым краям строк); `_extract_table` берёт `col_edges`/
  `row_edges`/спаны из `found.cells`, заливки из заполненных `page.rects`, цвета/шрифты/runs/выравнивание/
  padding из `page.chars` ячейки, цвет/толщину границ из `lines/rects/curves`; `_extract_page_decorations`
  рисует прозрачный PNG 200 dpi из линий/прямоугольников/кривых (fill/stroke, пропуск bbox картинок и
  vector-графики, для native — таблицы не пропускаются); `_strip_furniture` возвращает `(cleaned, removed)`,
  `parse_pdf` кладёт removed в `Page.furniture` как блоки `footer` (в `Page.text`/flow не попадают) и
  `Page.background=decoration`; `attach_page_decorations` для docling/marker обогащает текстовые блоки из
  текстового слоя PDF (строки/шрифты/кегли/цвета/justify, если есть chars — цифровой PDF), вешает фоновую
  графику (пропуск bbox картинок); `attach_digital_images` для marker добавляет растровые картинки из
  цифрового PDF (страницы с ≥40 chars, без дублей и без перекрытия таблиц).
- `engines.py` — адаптеры docling/marker; в v0.1.22 после парса вызывают `attach_page_decorations` (и
  `attach_digital_images` для marker); docling `page_header`/`page_footer` с текстом уходят в `Page.furniture`
  (блоки не засоряются; `test_docling_builder_geometry_levels_lists_and_tables` по-прежнему ждёт отсутствие
  `Confidential` в `page.blocks`). Для цифровых PDF блоки docling/marker получают реальные `lines` из PDF
  (включая italic/justify), поэтому их layout-DOCX близок к native; для сканов `lines` пустые → работает
  `estimate_font_size`.
- `render/pptx.py` — геометрия 16:9 с единым масштабом; блоки с `Block.lines` рендерятся
  построчно отдельными textbox'ами без wrap (runs/цвета/шрифты/кегли), для OCR-блоков кегль через
  `estimate_font_size`; `Page.background` (и `furniture`) кладутся на слайд (фон первым); таблицы получают
  ширины колонок/высоты строк из `col_edges`/`row_edges`, заливки/цвета/шрифты/выравнивание из `Table.cells`,
  при фоновом слое/метаданных пустые ячейки без заливки, чтобы был виден оригинальный векторный слой.
  **v0.1.27:** таблицы сохраняют `colspan`/`rowspan` (`cell.merge`), явные границы `a:lnL/R/T/B` со стилем
  `No Style, No Grid` (`{2D5ABB26-0587-4C30-8999-92F81FD0307C}`) при `border_color`, многострочный текст
  через `<a:br/>` и `line_spacing=0.95`, поля через `cell.margin_*` (`tcPr@marL/marR/marT/marB` — НЕ
  `tf.margin_*`, который пишет `bodyPr` и не действует для таблиц; дефолтные 0.1 in ломали узкие колонки),
  `TableCell.rotation=90` → `a:tcPr vert="vert270"` (270 → `vert`), `MAX_TABLE_ROWS=16` (таблица 14 строк
  `P51_T3` не рвётся; >16 строк делится с повтором шапки), титульный слайд — явные textbox'ы на `blank`
  layout (без дефолтных плейсхолдеров). **v0.1.28:** строки одного `Block` больше не рендерятся отдельными
  textbox'ами — один textbox на абзац/заголовок: проза/списки с одинаковым отступом продолжений собираются
  в один `<a:p>` с мягкими переносами `<a:br/>` (justify/left, `marL`/`indent` для красной строки/висячего
  выступа, `a:lnSpc spcPts` = медианный межстрочный интервал PDF), а при разных x0 продолжений (центрованные
  блоки, часть TOC) — несколько `<a:p>` в том же одном textbox (по одному на визуальную строку, без изменения
  числа строк); на арктическом PDF 1413 строк → 460 textbox'ов, 76 слайдов, без наложений.
- `render/xlsx.py` — лист «Документ» (первый в книге) + лист на таблицу + `Index` последним.
  «Документ» — весь документ целиком: текст, поля, таблицы, подписи, колонтитулы; 40-колоночная
  сетка по ширине страницы, объединения, ручные разрывы страниц, A4/ориентация, `fitToWidth=1`,
  область печати. Для таблиц с метаданными переносит геометрию PDF: ширины колонок из `col_edges`
  (`pt/5.4` символа Excel), высоты строк из `row_edges` в пунктах, `mergeCells` из
  `colspan/rowspan`, шрифты/кегли/цвета/жирность/курсив, заливки, выравнивание/перенос, тонкие
  границы цвета ячейки, форматы чисел под исходную запись (`0.0` для `2522.4`) и `\n` в
  многострочных ячейках (`cell_visual_lines`), без искусственной тёмной шапки; для таблиц без
  метаданных — прежний fallback.
- `desktop/web/layout-preview.js` (ES-модуль) — офлайн-рендерер layout-DOCX для десктоп-предпросмотра:
  читает `word/document.xml` + `document.xml.rels` + `word/media/*` через JSZip/DOMParser, разбирает секции
  страниц, `wp:anchor`-картинки (positionH/V/posOffset/extent/behindDoc), VML `v:shape`+`w:txbxContent`
  (стили/кегли/цвета/отступы/выравнивание/justify, run `w:spacing`), плавающие таблицы `w:tblpPr`
  (`tblpX/Y`, `tblGrid`, `gridSpan`, `vMerge` с корректным пропуском continuation-ячеек, `shd`, `tcMar`,
  границы) и рисует абсолютно позиционированные HTML-страницы; `app.js` сначала пробует
  `tryRenderLayoutDocx`, при false (flow-DOCX без VML/tblpPr/anchor) откатывается на `docx-preview`;
  масштабирует `.lp-page` через zoom. CSS `.lp-*` в `desktop/web/styles.css`.
- `desktop/web/xlsx-preview.js` (ES-модуль) — стилевой предпросмотр XLSX: читает ZIP через JSZip,
  `xl/workbook.xml`, `xl/_rels/workbook.xml.rels`, `xl/styles.xml` (`numFmts`/fonts/fills/borders/
  cellXfs), листы и `sharedStrings`, рисует HTML-таблицу с реальными ширинами колонок (char*7.2 px),
  высотами строк, `rowspan/colspan`, шрифтами, цветами, заливками, границами, выравниванием/переносом,
  межстрочным `1.25` (как Excel) и `vertical=center`→`middle`; `app.js` открывает первый лист книги
  («Документ»), масштабирует таблицу под панель; при ошибке парсера — fallback на простой SheetJS.
  В v0.1.29 читает `xl/drawings/drawing*.xml` + rels/media и рисует внедрённые изображения на
  `.xlsx-sheet-canvas` абсолютно поверх таблицы (координаты из `from/@col,row,colOff,rowOff` и `ext`),
  учитывает пустые строки с `ht` и `<cols>` для размеров листа, зуммирует canvas (не только таблицу) и
  увеличивает min-height под картинки; статическая проверка в `tests/test_image_input.py`.
- `desktop/web/pptx-preview.js` (ES-модуль, v0.1.27) — визуальный офлайн-предпросмотр PPTX на JSZip:
  читает `ppt/presentation.xml` (`sldSz`, порядок `sldIdLst` через rels), слайды (`p:sp` с `xfrm/txBody/
  pPr/algn/lnSpc/spcBef`, runs с `rPr@sz/b/i/u`, latin/ea, solidFill, bodyPr inset/anchor/wrap, placeholder),
  картинки (`p:pic` + `r:embed` → blob URL), таблицы (`p:graphicFrame` → HTML `<table>` с ширинами
  `a:gridCol`, высотами `a:tr@h`, `gridSpan`/`rowSpan` с пропуском `hMerge`/`vMerge`, `tcPr` fill/borders/
  anchor/margins, `vert`/`vert270` через `writing-mode: vertical-rl` + `rotate(180deg)`); рисует каждую
  страницу как `.pptx-canvas` фиксированного размера (96 dpi px) в карточке `.pptx-slide`, масштабирует CSS
  `zoom` по ширине контейнера, до `MAX_RENDER_SLIDES=120`; `app.js` в ветке `fmt==='pptx'` сначала вызывает
  `tryRenderPptxPreview`, при false/ошибке — старый текстовый список через fflate (до 40 слайдов); стили
  `.pptx-canvas`/`.pp-*` в `desktop/web/styles.css`. В v0.1.28 preview читает `pPr@marL`/`indent`
  (`margin-left`/`text-indent`) и выставляет `font-size` абзаца по самому крупному run — иначе strut
  наследовал 18pt и межстрочный интервал с `<a:br/>` раздувался; в shell проверено 76 слайдов/460 textbox'ов.
- `desktop/web/markdown-preview.js` (ES-модуль, v0.1.31) — офлайн-предпросмотр Markdown: блочный парсер
  (fenced code, `<table>`-блоки, `<div class="md-page-break">`, raw `<hN align>`/`<p align>`, ATX-заголовки,
  pipe-таблицы с разделителями `:---:`/`---:`, `-`/`1.` списки, абзацы с hard breaks `  \n`),
  inline-парсер (backslash-экранирование, code spans, `![alt](data:...|http...)`, ссылки http/https/mailto,
  `**`/`*`/`***`, разрешённые inline-теги `<u>/<span style="color:#...">/<br>/<strong>/<em>/<code>`),
  санитайзер raw-HTML (whitelist тегов `table/tr/td/colgroup/...`, атрибуты align/colspan/rowspan/border/
  cellspacing/cellpadding/class=md-page-break, style только `color`/`background-color`/`border-collapse`/
  `width`%), `renderMarkdownPreview(text, container)` создаёт `.md-preview`; `app.js` в `fmt==='md'`
  декодирует UTF-8 и вызывает его; CSS `.md-preview` в `styles.css` (белая «бумага», таблицы, списки,
  изображения max-width 100%, пунктирный `.md-page-break`, `@media print` page-break).
- `packaging/build_engine_pack.py` собирает engine pack ZIP (docling + marker + embeddable Python 3.12.10 +
  модели + код `pdftoall`); в v0.1.22 код упакован с layout-рендерером/новым ingest и версией 1.0.2; Rust
  `ENGINE_PACK_VERSION=1.0.13`, `ENGINE_PACK_URL` → `v0.1.36/pdftoall-engines-1.0.13-windows-x64.zip` (актуально для 0.1.36; 1.0.12 остался на v0.1.35, 1.0.11 — на v0.1.34, 1.0.10 — на v0.1.33).
- `render/markdown.py` (v0.1.31) — Markdown (`.md`): `_prepare_flow_blocks` для OCR-группировки,
  `_block_line_groups`/`_block_runs` (строки в абзац, маркеры списков снимаются с runs, inline-стили
  `TextRun`: `**bold**`, `*italic*`, `***both***`, `<u>`, `<span style="color:#...">`, моно `` `code` ``;
  цвета #000000/#121212 и белый без заливки не оборачиваются), ATX-заголовки (`#` * level; центрированные/
  правые — `<hN align>` с `<br>` между строками), центрированные/правые абзацы — `<p align>` c `<br>`,
  TOC-строки с отточиями — hard breaks `  \n`, списки `-`/`1.`/`2)`/буквенные `а)` (буквенные — исходным
  маркером и hard break), простые таблицы — GFM pipe (`| --- | ---: |`, `<br>` в ячейках, `\|`), таблицы с
  merge/fill — HTML `<table border=1>` (`colgroup` ширины из `col_edges`, `<thead>/<th>`, `rowspan`/
  `colspan`, `align`, `style="background-color:#..."`, цветные runs/white на fill, `<br>`), изображения —
  `![image N](data:image/png;base64,...)` (самодостаточный файл), между страницами
  `<div class="md-page-break" style="page-break-after: always;"></div>`; экранирование Markdown-символов
  (`\\` `` ` `` `*` `_` `[]` `<>` `~`, `|` в таблицах) и line-start (`#`, `-`, `1.`); пустой документ → пустой
  файл; `render/__init__.py` экспортирует `render_markdown`.
- `image_input.py` (v0.1.29) — изображения PNG/JPEG/WebP/BMP/TIFF/GIF: `image_as_pdf` даёт временный PDF
  (A4 long side, прозрачность на белом) для OCR/LibreOffice; `image_to_document` — native-документ со
  страницей A4 и `Block(kind="image")`; `is_image_file`/`is_supported_input_name`; ошибки `ImageInputError`
  → `PDFInputError`. `convert.parse`/`detect`/`convert_with_libreoffice`, CLI, API и jobs используют эти
  helpers; `auto` для изображения: marker → unidoc (исходный путь) → docling (временный PDF) → понятная
  ошибка `EngineError` (с упоминанием engine pack и UniDoc-пакета), без автоскачивания.
- `convert.py` — фасад + путь через LibreOffice: `SUPPORTED=("docx","pptx","xlsx","md")`, `RENDERERS`
  включает `markdown`; `normalize_format()` принимает `md`/`markdown`/`mdown` → `md`; CLI/API/jobs используют
  его и по умолчанию отдают `docx,pptx,xlsx,md`; `unoconvert --input-filter` (если установлен), иначе прямой
  `soffice --headless --infilter=... --convert-to ...` с временным профилем (`soffice_path()`: env
  `PDFTOALL_SOFFICE`, PATH или стандартные пути Windows; `--convert-to ext:filter` по-прежнему нельзя);
  `convert(progress=..., cancel=...)` сообщает стадии и проверяет отмену (`ConversionCancelled`).
- `api.py` — FastAPI на 127.0.0.1: синхронный `/convert` (в threadpool, temp чистится BackgroundTasks),
  `/jobs` (пакетная загрузка, прогресс, отмена, zip-результат) и `/detect`.
- `jobs.py` — `JobManager`: daemon-потоки, in-memory задания, кооперативная отмена, очистка workspace;
  процесс-локальный (один uvicorn worker).
- `cli.py` — `convert` принимает PDF и изображения (файлы и каталоги, рекурсивно; `--libreoffice` тоже
  оборачивает картинки в PDF), пакетный режим, `--progress`,
  продолжает пакет при ошибке отдельного файла (exit 2), Ctrl+C → 130; `serve [--host --port]` запускает
  локальный API (`uvicorn.run(app, ...)`) — в Windows/Linux-сборки входят API-зависимости.
- `detect()` возвращает `scanned`, `columns`, `multi_column`, `dominant_merged_table`, `recommended_engine`:
  простой цифровой → native; цифровой с 2+/3+ колонками → docling; скан → marker. `resolve_engine("auto")`:
  простой цифровой → `unidoc` при наличии, иначе `native`; доминирующая merged-форма → всегда `native`;
  multi-column fallback `docling`→`marker`→`unidoc`→`native`; скан fallback `marker`→`unidoc`→`docling`→
  `EngineError` (нет OCR, с упоминанием UniDoc-пакета). Эвристика колонок —
  `_detect_column_count()` в `convert.py`: проекция слов (вне таблиц, тело страницы 8–92% высоты) на 100
  x-бинов по 1% ширины; колонки — серии бинов выше 25% пика, отбрасываются серии <3 бинов, <5 слов и <30% слов
  самой большой колонки; страница с 2+ колонками голосует, берётся максимум по документу.
- `benchmarks/build_corpus.py` генерирует 7 PDF + `ground_truth.json` (нужен Edge для кириллицы; включая
  `07_three_column.pdf`); `run_benchmark.py` считает text F1, order (SequenceMatcher), table recall/cell accuracy
  и время; результаты — `docs/benchmark.md`, `benchmarks/results.json`.
- `benchmarks/public_corpus.json` — манифест публичного корпуса (7 реальных PDF: arXiv single/two-column, IRS W-9,
  UN UDHR en/ru, производный русский скан; URL/размер/SHA-256, `expected_engine`); PDF не коммитятся, каталог
  `benchmarks/public_corpus/` в `.gitignore`. `fetch_public_corpus.py` скачивает, проверяет SHA-256 и растрирует
  `derived_from`-сканы (pypdfium2 + reportlab); `run_public_benchmark.py` (по умолчанию первые 4 страницы на
  документ, `--max-pages 0` — все; `detect()`/`auto` — по полному файлу; `--engines native,libreoffice` — мост LO)
  пишет `docs/public_benchmark.md` и `benchmarks/public_results.json`.
- `benchmarks/ocr_corpus.json` — мультиязычный OCR-корпус: исходные UDHR PDF (en/ru/fr/es) + производные сканы
  первых 2 страниц (`scan_udhr_{en,ru,fr,es}.pdf`, 150 dpi); у сканов поле `ocr_lang` (`en`, `ru,en`, `fr,en`,
  `es,en`), которое `run_public_benchmark.py` экспортирует в `PDFTOALL_OCR_LANG` на время парса документа.
  Тот же `fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json` (общий каталог `benchmarks/public_corpus/`),
  прогон с `--ids scan_... --max-pages 2 --no-warmup --title ...` пишет `docs/ocr_benchmark.md` и
  `benchmarks/ocr_results.json`; в markdown при ≥4 OCR-документах добавляется сводка средних F1/order.
- `benchmarks/dirty_corpus.json` — 4 деградированных скана UDHR (en/ru/fr/es, по 1 стр.): у derived-документов
  поле `degrade` (`dpi`, `skew`, `noise`, `blur`, `jpeg_quality`), `fetch_public_corpus.py::_rasterize_pages`
  рендерит с нужным dpi, поворачивает (`Image.BICUBIC`), размывает (`GaussianBlur`), добавляет шум
  (`Image.effect_noise` + `ImageChops.add`) и сохраняет JPEG; прогон с `--ids dirty_... --max-pages 1` пишет
  `docs/dirty_scan_benchmark.md` и `benchmarks/dirty_results.json`; в `tests/test_public_benchmark.py` есть
  проверка манифеста и генерации скана из sample PDF.
- `docs/libreoffice_benchmark.md` + `benchmarks/libreoffice_results.json` — сравнение `native,libreoffice` на
  публичном корпусе (4-страничные срезы): `run_public_benchmark.py --engines native,libreoffice`; для LO-движка
  текст DOCX читается из `word/document.xml` с пропуском `mc:Fallback` (иначе LibreOffice дублирует текст в
  AlternateContent), чтобы считать символы/OCR F1.
- `docs/stirling_benchmark.md` + `benchmarks/stirling_results.json` — сравнение `native,stirling`: движок
  `stirling` в `run_public_benchmark.py` шлёт multipart `fileInput` + `outputFormat=docx` на
  `STIRLING_URL/api/v1/convert/pdf/word` (по умолчанию `http://127.0.0.1:8080`), читает DOCX тем же `_docx_metrics`;
  в markdown-отчётах секция сравнения теперь ссылается на оба отчёта.
- `benchmarks/real_scan_corpus.json` — два реальных публичных скана Wikimedia Commons (public domain):
  письмо Booker T. Washington (2 стр., 604 КБ) и письмо C. D. Jackson → Merlo Pusey (3 стр., 600 КБ); URL/размер/
  SHA-256, `ocr_lang: en`, `expected_engine: marker`, без синтетической деградации и без эталонной транскрипции;
  `fetch_public_corpus.py --manifest benchmarks/real_scan_corpus.json` кладёт PDF в общий игнорируемый каталог,
  прогон `--engines native,docling,marker --max-pages 4 --no-warmup` пишет `docs/real_scan_benchmark.md` и
  `benchmarks/real_scan_results.json`.
- `benchmarks/camera_corpus.json` — 4 «камерных» скана UDHR (en/ru/fr/es, по 1 стр.): `degrade` с
  `perspective` (Pillow `Image.Transform.QUAD`, верхние углы подтянуты внутрь) и `shadow` (повёрнутый
  `Image.linear_gradient` + multiply, `shadow_angle`), плюс dpi/skew/blur/noise/jpeg; прогон
  `--ids camera_... --max-pages 1 --no-warmup` пишет `docs/camera_scan_benchmark.md` и
  `benchmarks/camera_scan_results.json`.
- `benchmarks/handwriting_corpus.json` — рукописный Gettysburg Address (Bliss copy, Wikimedia Commons JPEG
  3827×1588, public domain): `fetch_public_corpus.py` скачивает JPEG (`image_url`/`image_sha256`/`image_file`) и
  `_build_image_pdf()` режет широкое изображение на 3 страницы PDF (`image_parts: 3`, reportlab, страницы 612pt);
  `reference_text_file: gettysburg_address.txt` читает `run_public_benchmark.py` как эталон для OCR F1/order;
  отчёты — `docs/handwriting_benchmark.md`, `benchmarks/handwriting_results.json`.
- `packaging/version.py` — каноническая версия в `src/pdftoall/__init__.py` (`__version__`); `pyproject.toml`
  читает её динамически, `tauri.conf.json` без `version` (Tauri берёт из `Cargo.toml`), manpage без версии;
  `--write` синхронизирует `Cargo.toml`, `--check --tag X` проверяет всё (используется в release workflow).
- `packaging/collect_licenses.py` — собирает тексты лицензий всех установленных runtime-распределений в
  `THIRD_PARTY_LICENSES.txt` (запускается в чистой build-venv; в пакеты также кладётся `LICENSE` проекта).
- `desktop/` — Tauri 2: `src-tauri` (Rust-команды `save_file`, `engine_pack_status`, `install_engine_pack`,
  `remove_engine_pack`, `backend_status`, окно, встраивание `web`); `main.rs` запускает API-sidecar/engine-pack
  python при старте (`start_backend() -> Result<Option<Child>, String>`, `BackendInner{child,error}`),
  останавливает дерево процессов, пишет логи в `%LOCALAPPDATA%\PdfToAll\logs\api.log` и `api-server.log`
  (`log_root`/`log_line`), отдаёт `backend_status` (`ok`, `sidecar`, `error` из spawn/try_wait, `log_path`);
  `web/` — статический офлайн-фронтенд без сборщика (`index.html`, `styles.css`, `app.js`, `layout-preview.js`,
  `xlsx-preview.js`, вендорные pdf.js/docx-preview/JSZip/SheetJS/fflate + лицензии); `app.js` при 25 с/15 с grace показывает
  «Запускаем локальный API…»/«Перезапускаем локальный API…» и повторяет health каждые 0.5 с без offline-тоста,
  после grace показывает ошибку/лог из `backend_status`. `package.json` только с `@tauri-apps/cli`; `README.md`
  с требованиями, сборкой, workflow engine pack и диагностикой API. CORS в `api.py` разрешает
  `http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost` и localhost/127.0.0.1.
- `packaging/build-sidecar.ps1` — PyInstaller `--onefile` `pdftoall-api.exe` (API-зависимости `.[api]`) →
  `desktop/src-tauri/binaries/pdftoall-api-<triple>.exe`; Tauri `bundle.externalBin` кладёт его рядом с
  приложением; Rust при старте поднимает `pdftoall-api.exe serve --host 127.0.0.1 --port 8765`, если порт
  свободен, и на `RunEvent::Exit` убивает дерево процессов (`taskkill /PID <pid> /T /F`).
- **OCR engine pack:** `packaging/build_engine_pack.py` собирает `dist/engine-pack/pdftoall-engines-<ver>-windows-x64.zip`
  (embeddable Python 3.12.10 + runtime `site-packages` из dev venv + `src/pdftoall` + HF/EasyOCR кэши моделей +
  `VERSION`/`engine-pack.json`/лицензии; ~1.2–1.8 ГБ). Предпочтительный способ сборки/публикации —
  `.github/workflows/engine-pack.yml` (`workflow_dispatch`: `tag`, `version`): чистая `engine-pack-venv` с
  `.[dev,api,docling,marker]` + `transformers<5.18`, `packaging/warm_engine_pack_models.py` (docling/marker на
  sample + сгенерированном скане, явная загрузка всех 4 EasyOCR-моделей, удаление дублирующих HF `blobs/`),
  затем `build_engine_pack.py` и `gh release upload` с проверкой `<2 ГиБ` (лимит GitHub на один asset),
  `$LASTEXITCODE` и размера ассета. Rust `main.rs`: `engine_root()` (`%LOCALAPPDATA%\PdfToAll\engines`
  или `PDFTOALL_ENGINE_PACK_DIR`), `start_backend()` при наличии `<root>\pack\python\python.exe` запускает
  `python.exe -m pdftoall serve` с `HF_HOME=<pack>\models\huggingface`, `EASYOCR_MODULE_PATH=<pack>\models\easyocr`,
  `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` (иначе fallback на native sidecar); команды `engine_pack_status` и
  `install_engine_pack` (curl.exe скачивает ZIP, tar.exe распаковывает во временный `.installing`, атомарная замена
  `pack`, `restart_backend`, события `engine-pack-progress`); URL — константа `ENGINE_PACK_URL` (asset v0.1.22,
  версия 1.0.2), переопределяется `PDFTOALL_ENGINE_PACK_URL`; при обновлении поверх старого пакета `install_engine_pack`
  сначала останавливает запущенный backend, затем меняет `pack`. Команда `remove_engine_pack` останавливает backend, удаляет
  `<root>\pack` и временные zip/staging, запускает backend заново (native sidecar); NSIS pre-uninstall hook
  `desktop/src-tauri/installer-hooks.nsh` (`NSIS_HOOK_PREUNINSTALL`) делает `RMDir /r "$LOCALAPPDATA\PdfToAll\engines"`,
  в `tauri.conf.json` — `bundle.windows.nsis.installerHooks`. Фронтенд: блок «OCR-движки (engine pack)» с кнопкой
  установки/удаления (при установленном пакете — «Удалить движки OCR (освободить ~2 ГБ)» с confirm, при
  несовпадении версий — «Обновить движки OCR до vX»), `auto` по
  умолчанию (если в localStorage не сохранено иное), недоступные движки отключаются по `/health`, `native` на
  скане предупреждает о картинках; при `stage=done` обновляет статус пакета.

## Что проверено запуском

- **v0.1.35 / UniDoc v0.2.2 (проверено 25.12.2026, реальные файлы из Downloads):**
  сверены flow- и layout-DOCX на `Условия полетов в арктике 2022 год.pdf` (76 стр.) и `document_1.pdf`
  (2 стр., ландшафтная форма). В UniDoc: loose-границы глифов + baseline из `FPDFText_GetCharOrigin`
  (и fallback на tight), `marker_body_x`, многострочные повёрнутые заголовки таблиц (`rotated_cell_lines`
  по x-кластерам, позиционные/множественные пробелы), `TableCell.valign`/`line_pitch`, исправление
  flush-left ячеек (R1C0 p29 больше не `center`); тест `vertical_multiline_cell_glyphs_report_rotation`
  обновлён под несколько строк. В PdfToAll: flow-DOCX (`_render_flow_docx`) — baseline/leading без дрейфа,
  dash-маркеры без лишнего `•` (устранён 77-й лишний лист из-за переноса на p64), симметричное
  центрирование заголовков (doc1), таблицы `jc=left` + `tblInd` с компенсацией левого поля первой ячейки
  (p51 сдвиг −7,4 pt устранён; совпадение bbox 50,3..378,2), положительный/отрицательный трекинг по ширине,
  VML-колонтитулы и фоновые украшения, TOC-строки/номера, картинки inline; обновлены layout-калибровки
  `tblpX/Y` и тесты (`246 passed, 1 skipped`; новые `tests/test_flow_geometry.py` — 4 теста). Метрики
  Word-рендера (MAE/доли): flow p2 12,5 / p3 5,3 / p4 1,2 / p12 6,3 / p25 1,8 / p28 10,3 / p29 11,3 /
  p36 5,1 / p45 4,3 / p51 6,2 / p65 1,7; layout p2 13,3 / p3 5,9 / p4 1,2 / p12 5,4 / p28 4,8 / p29 5,5 /
  p36 5,4 / p51 7,5; doc1 flow 13,1/11,2, layout 11,9/9,8; слова/строки совпадают по координатам
  (p2/p3/p12/p28/p29/p36/p45/p51/p65; doc1 197/197 и 214/214 слов при `x_tolerance=1`). Rust **262 passed**,
  PdfToAll **246 passed, 1 skipped**, `ruff`/`node --check`/`cargo fmt`/`cargo clippy`/`version.py --check
  --tag 0.1.35` чистые. Live на установленной 0.1.35 (NSIS, SHA-256 совпал): pack 1.0.11→1.0.12 из UI
  (244 с, кнопка снова enabled без reload), UniDoc 0.2.1→0.2.2 из UI (8,4 с, тост), `/health` `0.1.35`,
  все движки true; API-конвертация установленным backend: арктика flow 3,44 с / layout 1,15 с,
  `document_1` flow 0,44 с / layout 0,15 с; Word-рендер результатов — 76/76/2/2 страницы, `word/document.xml`
  побайтно совпадает с локально проверенными файлами; приложение закрыто, порты 8765/9223 свободны.
- **v0.1.34 / UniDoc v0.2.1 (проверено 25.12.2026, реальные файлы из Downloads):**
  проверены `Условия полетов в арктике 2022 год.pdf` (76 стр., 3 таблицы, TOC, 11 изображений) и
  `document_1.pdf` (2 ландшафтные стр., сложная merged-форма, 2 таблицы, фоновая синяя рамка). В
  `unidoc-engine` исправлены: широкие (>6em) разрывы формы/колонок в `lines.rs`; порог склейки абзацев
  (1.25em gap + top pitch ≤2em) в `blocks.rs`; объединение same-row фрагментов TOC (`merge_toc_row_fragments`);
  многострочные вертикальные заголовки (`cell_rotation` по x-кластерам) и `justify` для выключенных
  многострочных ячеек, `center` для повёрнутых/шапок (`tables.rs`). В PdfToAll: `_fit_line_spacing`/
  `_flow_line_char_spacing` не дают положительный трекинг на больших разрывах; `_layout_cell_line_pitch`/
  `_cell_line_pitch` допускают ~1em интерлиньяж вместо fallback 1.28em (иначе обрезалась последняя строка);
  `_fit_cell_font_size` подбирает полупунктовый кегль под ширину ячейки (5.8→5.5pt в узкой колонке формы);
  flow-`render_prose` получает 4pt запас ширины, а 2-строчные justify-блоки идут через positional-ветку.
  Визуально через Word COM (flow/layout DOCX→PDF, pdfium-страницы) сверено с оригиналом: TOC на 2 стр.
  (страницы 3–4), таблицы стр. 28/29/51 (justify ячеек, вертикальные шапки, без обрезки строк), поля
  формы (`Фамилия … КУСТОВСКИЙ` без letter-spacing), подпись/дата и синяя рамка `document_1` внутри
  границ; арктика flow **76 стр.**, layout **76 стр.**; `document_1` flow/layout **2 стр.** Тесты:
  Rust 262 passed; PdfToAll 242 passed, 1 skipped; `ruff`/`node --check`/`version.py --check --tag 0.1.34`
  чистые; `benchmarks/unidoc_gate.py` — exit 0 (все gate PASS). Live-установка: NSIS 0.1.34, pack
  1.0.10→1.0.11 из UI (кнопка сразу enabled), UniDoc 0.2.0→0.2.1 из UI (7 с), `/health` `0.1.34`
  (`native/docling/marker/unidoc=true`), API-конвертация обоих файлов `engine=unidoc` flow — 200 OK
  (3,7 с и 0,45 с). Релизы: PdfToAll `v0.1.34`, engine pack 1.0.11, UniDoc `v0.2.1`.
- **v0.1.33 (проверено 24.12.2026):** исправлены и покрыты тестами 2 дефекта: (1)
  `desktop/web/app.js` — `installEnginePack`/`removeEnginePack` в `finally` после сброса
  `state.enginePackInstalling` вызывают `updateEnginePackStatus(state.enginePack)` (кнопка
  «Удалить движки OCR…» больше не остаётся disabled до перезагрузки); (2)
  `render/docx.py::_flow_background_png` вырезает bbox таблиц из `Page.background` перед
  якорем flow-DOCX (таблица не дублируется фоновым слоем; украшения вне таблиц сохраняются).
  Тест `test_ui_engine_pack_status_refreshes_after_install_and_remove`,
  `test_docx_flow_background_layer_skips_table_graphics`; всего **242 passed, 1 skipped**,
  `ruff`/`node --check`/`version.py --check --tag 0.1.33` чистые. Live на установленной
  0.1.33 (NSIS): UI-обновление pack 1.0.9→1.0.10 — кнопка сразу enabled без reload,
  `/health` `0.1.33` (`native/docling/marker/unidoc=true`), UniDoc 0.2.0 сохранён;
  `quarterly-review.pdf` в `auto` — DOCX/XLSX/PPTX/MD-предпросмотр, в flow-DOCX 0 медиа/якорей,
  2 таблицы (EMEA-строка без тёмной накладки); OCR `scan_udhr_ru.pdf` через UniDoc — 8,9 с.
  Релиз v0.1.33 (workflow `51554279733`) и engine pack 1.0.10 (workflow `51555674840`)
  опубликованы.
- **OCR сканов с таблицами (проверено 20.12.2026, `C:\Users\vkust\Downloads\Protokol_BD.pdf`):**
  `detect()` → marker (6 стр., 300 dpi, кириллица, 4 таблицы, синяя печать, пустая стр. 6);
  `docling` — 245 с и много ошибок кириллицы/структуры, `marker` — 13–22 с. Добавлены
  `src/pdftoall/ocr_layout.py` и интеграция в `engines._parse_marker`: `_prepare_scan_pdf`
  (для полностью сканированных PDF — 300 dpi, синий канал + autocontrast во временный PDF),
  перехват `IndraRecognitionPredictor._page_to_ocr_result` для доступа к сырым `page.lines`
  (текстовые блоки построчно с точными bbox/кеглем, заголовки по метке, порядок слева направо),
  `detect_table_grids` (OpenCV-морфология линий скана: H/V кластеры с компенсацией наклона,
  построчное определение внутренних вертикальных линий для colspan-строк и сдвинутой шапки),
  `_grid_to_table` (ячейки с переносами строк, выравниванием/padding, нормализацией
  `№ п/п`/`Руководитель/`/`№3`), fallback на HTML marker при отсутствии сетки; в DOCX
  `_cell_paragraph_xml` превращает `\n` в `<w:br/>`. Word COM diff после: стр. 1 — 16.59,
  стр. 2 — 22.14, стр. 3 — 25.73, стр. 4 — 22.83, стр. 5 — 15.60 (до: 21.56/24.69/27.15/25.62/17.90),
  визуально таблицы/колонки/переносы/заголовки совпадают; XLSX — листы `P2_T1`…`P5_T5`.
  С 22.12.2026 `_grid_to_table` выводит выравнивание по колонке (медианы зазоров тела; шапка и
  полноширинные строки центрируются; строка-продолжение на новой странице не считается шапкой):
  Protokol_BD — шапки по центру, ФИ/руководители слева, организация/места по центру; OCR-flow
  таблицы используют `atLeast`-высоты строк и нижнее поле 36 pt — 5 страниц, строки не обрезаны.
  Тесты `tests/test_ocr_layout.py` (+2: выравнивание по колонке, `atLeast`); всего 139 passed,
  1 skipped, `ruff`/`node --check` чистые.
  Остаточное: растровый фон/шрифт Arial, мелкие OCR-ошибки модели (рукописный номер, `N 1`),
  синяя печать/подпись не переносятся в текстовый DOCX.
- **Предпросмотр в оболочке (проверено 21.12.2026):** `docx-preview` в `desktop/web/app.js` больше
  не получает `ignoreWidth/ignoreHeight`, включён `experimental: true` (таб-стопы); после рендера
  `fixFlowPreview` добавляет CSS-override heading-span (цвет/шрифт из `styles.xml`, без `!important`)
  и `stretchJustifiedBreaks` (сегменты по `<w:br/>` + `text-align-last: justify` для всех, кроме
  последнего), а генератор DOCX задаёт стилям `Heading 1..4 Char` шрифт/цвет `#000`/жирность.
  Headless Edge-рендер актуального `app.js` совпал с файлом Word (чёрные заголовки,
  таб «дата/№», justify-строки, таблицы).
- **Таблицы форм `document_1.pdf` (проверено 21.12.2026):** цифровой ландшафтный бланк ПФР
  (2 стр. 842×595, iText pdfHTML; таблицы 11 колонок с `rowspan=2/3`, `colspan=3/8`, поля с
  подчёркиваниями, синяя подпись). `_extract_vector_graphics` теперь пропускает `rect` с
  `min(w,h)<=3pt` — 6 тонких полос подчёркивания больше не становятся PNG и не удаляют текст
  значений (`ВЛАДИМИР`/`СЕРГЕЕВИЧ`/даты/СНИЛС извлекаются); они идут в `Page.background`.
  `_clean_font_name`: `NotoSans`/`Noto Sans`/Open Sans → `Arial`, Noto Serif → `Times New Roman`;
  `_render_flow_docx` для нативных страниц (без `ocr_line`) собирает визуальные строки в абзацы:
  фрагменты одной строки (подписи/значения формы) соединяются табами на исходных x, центрированные
  однострочные блоки центрируются, обоснованные абзацы остаются одним justify-абзацем с шагом
  строк из bbox, цвета запусков сохраняются (синяя подпись `#1D6FB6`), кегли округляются до
  полупунктов, `w:spacing` подбирается по ширине строк; таблицы получают `col_edges`/`row_edges`
  (`trHeight exact`), `gridSpan`/`vMerge`, `tblBorders` цвета/толщины (`#000000`, `sz=6`),
  заливки, отступы/выравнивание и явные переносы визуальных строк ячейки (`cell_visual_lines`,
  точный line pitch); всем `tc` (включая `vMerge`-продолжения) выставляется корректная `tcW`.
  Строки, у которых первый фрагмент правее поля (подпись `(дата) (подпись) (инициалы...)`),
  используют ведущий таб и нулевой отступ абзаца — Word и `docx-preview` ставят фрагменты
  одинаково.
  Фоновый слой декораций страницы (подчёркивания, рамка подписи) в flow вставляется якорем
  `wp:anchor behindDoc`; `fixFlowPreview` в `app.js` вынимает полноcтраничные картинки из потока
  и кладёт абсолютным фоном страницы (иначе `docx-preview` сдвигал текст вниз). Flow Word-экспорт —
  2 стр. без разрыва таблицы (diff 15.47/17.23), layout — 12.45/10.41.
  `detect()` (`_has_dominant_merged_table`): таблица шириной ≥80% и высотой ≥25% страницы с
  объединениями → `columns=1, multi_column=False, recommended_engine="native"`, `auto` → `native`
  для `document_1`; `irs_w9`/arXiv по-прежнему `docling`. XLSX: объединения, ширины колонок
  (`pt/5.4`), высоты строк, шрифты/цвета/границы/выравнивание/переносы, числа с исходным форматом;
  лист «Документ» — **первый**, затем таблицы `P...`, `Index` последним; печатная версия всего PDF
  (текст, бланк, таблицы, подписи, колонтитулы, разрывы страниц, 40-колоночная сетка, A4 landscape,
  fitToWidth=1). Проверено Excel 16 COM: экспорт «Документ» в PDF — ровно 2 страницы A4 landscape.
  Предпросмотр: `xlsx-preview.js` (порядок вкладок «Документ»/`P1_T1`/`P2_T2`/`Index`, ширины
  char*7.2, межстрочный 1.25, `center`→`middle`, без лишней сетки), `layout-preview.js` исправлен
  (не сбрасывает `skip` у `vMerge`-продолжений, читает run `w:spacing`), flow-DOCX предпросмотр через
  `docx-preview` + `fixFlowPreview`. Проверено в debug-оболочке WebView2 через CDP: `auto` → `native`,
  DOCX 2 стр., 2 таблицы, фоновые подчёркивания и подпись на месте, XLSX 4 листа, «Документ» первым
  и выглядит как оригинал; Word COM diff и pdfium-сравнение. Тесты `tests/test_form_fidelity.py` (8),
  `tests/test_ocr_layout.py` (+2), всего **139 passed, 1 skipped**, `ruff`/`node --check` чистые.
  Остаточное: Arial вместо Noto Sans и округление кеглей Word дают небольшую разницу метрик;
  в печатном листе «Документ» сетка 40 колонок слегка округляет x-позиции, синяя рамка подписи в
  XLSX не рисуется (только синий текст).
- **Внешние движки и inline-стили OCR (проверено 21.12.2026):** исследованы ArtifexSoftware/pdf2docx
  (sample: 3 стр., 0 текстовых полей, diff 6.51/2.64/0.34, но все `Normal`, bullet `G`; OCR-overlay
  теряет пробелы/пунктуацию), SecurityRonin/pdf2docx (семантические заголовки, но faithful
  схлопывает 3→1 стр. и меняет стили), PaddleOCR `ppstructure/recovery/recovery_to_doc.py`
  (фикс. 10pt, без inline-стилей; RapidOCR плох на русском), MCdever9527/pdf-to-docx-skill
  (OCR-черновик без стилей/семантики). Ни один не подошёл для русского скана — расширен свой
  движок: `_style_stats` (эрозия e1 → bold, shear-проекция → italic; адаптивный порог по
  квартилю; префиксы `Label:` отдельно), inline `Block.runs`/`TextRun`, мягкие переносы `<w:br/>`
  с `w:jc=both`, отступы/табы/поля по тексту, `List Bullet` indent; на `Protokol_BD.pdf` 36
  содержательных абзацев + 5 таблиц, 0 текстовых полей, 5 страниц; реальный Word-рендер проверен.
  Тесты `test_style_stats_detects_bold_and_italic`, `test_flow_renders_inline_styled_runs`;
  всего 129 passed, 1 skipped, `ruff`/`node --check` чистые.
- **Редактируемый flow-DOCX (проверено 20.12.2026):** API `/convert` и `/jobs` по умолчанию
  `docx_mode=flow` (редактируемый линейный документ, без VML-полей; `layout` — явно), в
  `desktop/web` добавлен select «DOCX: Редактируемый текст / Точная вёрстка» (сохраняется в
  настройках и уходит в `/jobs`). `docx._group_ocr_lines`/`_prepare_flow_blocks` склеивают
  OCR-фрагменты одной строки и продолжения абзацев (учёт отступа/пунктуации), превращают
  `–`/`1.` в `List Bullet`/`List Number`; `_render_flow_table` использует `col_edges`/`row_edges`,
  `colspan`/`rowspan`, ширины/выравнивание/стили и `<w:br/>` в ячейках; для OCR-flow сохранены
  исходные отступы первой строки, вертикальные интервалы перед абзацами/заголовками, табы для
  разнесённых по строке фрагментов (`дата … № 1`, подписи), высоты строк таблиц (`trHeight atLeast`
  с поправкой), центрирование заголовков по центру контента, перенос страницы через
  `page_break_before` без пустых страниц. На `Protokol_BD.pdf`: 34 содержательных абзаца + 5 таблиц,
  0 `txbxContent`, 5 страниц; проверено реальным открытием в Word (agent-desktop screenshot); тест
  `test_flow_mode_merges_ocr_lines_into_editable_paragraphs_and_table_cells`; всего 127 passed,
  1 skipped, `ruff`/`node --check` чистые.
- **v0.1.22 релиз и engine pack 1.0.2 (проверено 19.12.2026):** release workflow GitHub Actions зелёный
  (`https://github.com/vkust/PdfToAll/actions/runs/50485206663`), ассеты v0.1.22 опубликованы (`.deb`
  63 381 508 Б, `.rpm` 63 474 652 Б, `.tar.gz` 62 185 263 Б, windows zip 46 922 106 Б, NSIS 48 584 247 Б,
  MSI 49 815 552 Б). **Ошибка релиза:** локальная загрузка pack 1.0.2 (1 259 748 639 Б, SHA-256 `a81ba498…`,
  собран локально из dev venv) с этой машины через VPN шла ~0,2–0,4 МБ/с; `gh release upload` провисел 2,5 ч и
  был убит, zip не появился в релизе (только `.sha256`) → на чистых Windows `install_engine_pack` получал
  HTTP 404 от `curl --fail` (exit 22). Исправлено: новый workflow `.github/workflows/engine-pack.yml` +
  `packaging/warm_engine_pack_models.py` собирают pack на `windows-latest`; прогоны `50502879621` (упал на
  cp1252 progress-bar EasyOCR), `50503282367` (zip 2,4 ГБ > лимита GitHub 2 ГиБ; `gh release upload` вернул
  HTTP 422, но шаг считался успешным из-за последующего `gh release view`), `50503984522` (уменьшен HF-кэш,
  zip 1 797 905 930 Б, загружен; выяснилось, что в EasyOCR-кэше не хватало одного из 4 файлов — 3 файла
  108,5 МБ), финальный `50504890199` — success, zip `1 811 986 529 Б`, SHA-256
  `254c78a685c934cb54d38d5ab3c89dea7e699816b2592b9bd8c4fa08220e1e44`, 36 414+ файлов, URL отдаёт 206.
  В финальном workflow: `PYTHONIOENCODING=utf-8`, явная загрузка всех 4 моделей EasyOCR
  (`craft_mlt_25k.pth`, `cyrillic_g2.pth`, `english_g2.pth`, `latin_g2.pth`), удаление дублирующих `blobs/`
  HF-кэша (на Windows runner кэш раздувался до 1,8 ГБ вместо 0,6 ГБ), проверка размера <2 ГиБ,
  `$LASTEXITCODE` после каждого `gh release upload` и сверка размера ассета в релизе.
  **Проверено на этой машине:** установлен v0.1.22 NSIS; `install_engine_pack` через реальный URL скачал
  1,81 ГБ и распаковал за 286,9 с → `/health` `{version:"0.1.22", engines:{native:true, docling:true,
  marker:true}}`, в `engines\pack\models\easyocr\model` все 4 файла; `/convert` скана `scan_udhr_ru.pdf`:
  `docling` DOCX 40 660 Б (14 textboxes, 5 069 символов, первый холодный запуск 175,2 с) и `marker` DOCX
  40 637 Б (5 202 символа, 26,6 с) — оба exit 0; `uninstall.exe /S` удалил `%LOCALAPPDATA%\PdfToAll` вместе
  с `engines` (hook). Локальные `engine-pack-work102`/`engine-pack-out-102` удалены.
- **v0.1.23 (проверено 19.12.2026):** release workflow `50504951797` success: `.deb` 63 381 996 Б, `.rpm`
  63 475 072 Б, `.tar.gz` 62 189 259 Б, windows zip 46 923 695 Б, NSIS 48 576 697 Б (SHA-256
  `b4bbe6f1…`), MSI 49 811 456 Б. Установлен `PdfToAll_0.1.23_x64-setup.exe` (SHA-256 совпал с
  SHA256SUMS.txt) на этой машине с очищенными `%LOCALAPPDATA%\PdfToAll`/`_MEI*`: при холодном старте
  CDP показывал `Запускаем локальный API…` (`api-checking`) на 1,9–3,5 с, затем `API на связи · 0.1.23`
  (`/health` 200), без ложного offline-тоста; созданы `%LOCALAPPDATA%\PdfToAll\logs\api.log` (start shell +
  started native sidecar pid/path) и `api-server.log`; `/convert` sample PDF → DOCX 40 557 Б / PPTX 34 413 Б /
  XLSX 7 278 Б (zip 72 400 Б); закрытие окна освободило 8765. v0.1.23 оставлен установленным (без pack,
  процессы закрыты); убрать — `& "$env:LOCALAPPDATA\PdfToAll\uninstall.exe" /S`.
- **v0.1.24 (проверено 19.12.2026):** release workflow `50508368868` success: `.deb` 63 383 680 Б, `.rpm`
  63 474 953 Б, `.tar.gz` 62 195 764 Б, windows zip 46 922 784 Б, NSIS 48 594 097 Б, MSI 49 831 936 Б;
  `version.py --check --tag 0.1.24` прошёл; в Rust проверка занятого порта заменена на `/health`-идентификацию
  `api_is_pdftoall`, автовыбор свободного порта 8766–8799 и `api_port` для фронтенда; локальная установка
  v0.1.24 и сценарий с чужим процессом на 8765 на этой машине ещё не перепроверялись.
- **v0.1.26 (проверено 22.12.2026):** release workflow `51047929591` success; ассеты `.deb` 63 590 420 Б,
  `.rpm` 63 684 197 Б, `.tar.gz` 62 388 761 Б, windows zip 47 132 298 Б, NSIS 48 806 531 Б (SHA-256
  `7b1bfa17…`), MSI 50 044 928 Б, `SHA256SUMS.txt` 579 Б; локальный SHA-256 NSIS совпал. Engine pack 1.0.4
  (`engine-pack.yml` `51049787894` success за 5m20s): ZIP 1 812 043 359 Б, SHA-256 `3edf0360…`, 36 420
  записей; HTTP Range `206`, внутри `VERSION=1.0.4`, `pdftoall.__version__="0.1.26"`, `ingest.py` содержит
  `_find_tables_ignoring_white` и `TOC_ENTRY_END_RE`. Локально установлен `PdfToAll_0.1.26_x64-setup.exe`;
  установленная оболочка через CDP на `Условия полетов в арктике 2022 год.pdf`: `/health` 0.1.26 (native
  sidecar), DOCX flow — 76 секций/3 таблицы, XLSX — 5 листов (`Документ`, `P28_T1`, `P29_T2`, `P51_T3`,
  `Index`), ошибок нет; закрытие окна освободило 8765. Проверено также: Word 16 COM экспорт flow 79 стр. /
  layout 76 стр., Excel 16 COM открывает XLSX, headless Edge показывает вертикальные заголовки `P51_T3`;
  `pytest` 146 passed / 1 skipped, `ruff`/`node --check` чистые. Pack 1.0.4 локально не скачивался.
- **v0.1.25 (проверено 22.12.2026):** release workflow `50991480901` success; ассеты `.deb` 63 576 696 Б,
  `.rpm` 63 673 000 Б, `.tar.gz` 62 376 172 Б, windows zip 47 121 082 Б, NSIS 48 793 652 Б (SHA-256
  `4def044b…`), MSI 50 032 640 Б, `SHA256SUMS.txt` 579 Б. Engine pack 1.0.3 (`engine-pack.yml`
  `50992825710` success за 6m38s): ZIP 1 812 035 743 Б, SHA-256 `2d8e4208…`, 36 420 записей;
  HTTP Range `206` и содержимое по central directory: `VERSION=1.0.3`, `__init__.py` → `0.1.25`,
  `render/xlsx.py` содержит `_doc_rich_blocks` и `_prepare_flow_blocks`. Лист «Документ» для OCR теперь
  использует flow-абзацы и rich-text inline-стили; Excel COM открывает и печатает `Protokol_BD.xlsx`
  (5 стр.). Локально установлен `PdfToAll_0.1.25_x64-setup.exe` (SHA-256 совпал с `SHA256SUMS.txt`);
  установленная оболочка через CDP `/health` 0.1.25 (native sidecar), `document_1.pdf` → DOCX 2 секции/2 таблицы,
  XLSX вкладки «Документ», `P1_T1`, `P2_T2`, `Index`, предпросмотр листа «Документ» совпадает с файлом;
  закрытие окна освободило порт 8765. В реальной debug-оболочке также проверены `Protokol_BD.pdf`
  (DOCX flow 5 секций/5 таблиц, XLSX «Документ» — абзацы/жирный курсив, таблицы `P2_T1`…`P5_T5`) и
  `document_1.pdf`; `pytest` 140 passed / 1 skipped, `ruff`/`node --check` чистые. Pack 1.0.3 локально
  не скачивался (только Range-проверка ассета).
- **DOCX в Microsoft Word 16 (проверено 20.12.2026):** `samples/quarterly-review.pdf` и `quarterly-review.docx`
  открыты в Яндекс PDF-просмотрщике и Word (скилл `agent-desktop`, светлый режим просмотра); pdfium-рендер
  при ширине 990 px сравнивался со снимками Word. Исправлены три Word-расхождения: `tblpX` теперь
  `table_x + left_margin первой ячейки + 0.6pt` (обе таблицы совпали с исходником ≤1 px), native-таблицы
  исключены из `Page.background` (не дублируют рамки; фон форм вне таблиц сохранён), символ ● ZapfDingbats
  рисуется VML `v:oval` по `marker_bbox`/`marker_body_bbox`, текст списка начинается с `80.69pt` без
  маркера (`layout-preview.js` тоже рисует `v:oval`). Итог: 3 страницы, позиции/цвета/таблицы/списки
  совпадают визуально; средняя абсолютная разница RGB с pdfium: стр. 1 — 4.99, стр. 2 — 2.57, стр. 3 —
  0.74 (остаток — растеризация Arial vs Helvetica); тесты `tests/test_render_quality.py` обновлены
  (116 passed, 1 skipped; `ruff` и `node --check` чистые).
- **Расширенный Word-аудит (проверено 20.12.2026):** реальный экспорт DOCX→PDF невидимым Microsoft Word 16
  (`Documents.Open(readOnly)` → `ExportAsFixedFormat(pdf, 17)`), исходники и экспорт рендерятся pdfium при
  ширине 990 px, сравнение в `%TEMP%\opencode\visual-check` (`audit_convert.py`, `run_word_audit.py`,
  `compare_pdfs.py`). Средняя абсолютная разница RGB (0–255): `samples/quarterly-review.pdf` — 1.89/0.72/0.11
  (3 стр.); `un_udhr_ru` — 7.06/4.63 (justify с красной строкой, `<w:br/>`, right indent от ширины страницы);
  `digital_report` — 2.36/0.24 (`(cid:127)`→`•`, таб маркера); `cyrillic_digital` — 2.62 (тонкие заливки-полоски
  как границы таблиц, `SegoeUI`→`Segoe UI`); `two_column` — 0.33; `three_column` — 1.04; `arxiv_attention` —
  9.23 (вертикальный штамп arXiv PNG-блоком, abstract/justify, трекинг строк, `∗`→`*`, email Arial);
  `irs_w9` docling — 16.50 (повёрнутые подписи PNG, фон-вектор даёт линии/чекбоксы, трекинг строк; `auto`
  выбирает docling — native W-9 смешивает ячейки формы). Тесты `tests/test_render_quality.py` дополнены
  (алиасы/`∗`/BdIt, звёздочка-сноска не список, `_fit_line_spacing` и реальный `<w:spacing>` в DOCX,
  повёрнутый текст как anchor-картинка); итого 121 passed, 1 skipped, `ruff` и `node --check` чистые.
  Отчёт — `docs/layout_fidelity.md`.
- **v0.1.22 layout-DOCX (проверено запуском 19.12.2026):** DOCX→PDF через LibreOffice 26.8.3 headless
  (`%TEMP%\opencode\lo-extract\program\soffice.com`, профиль в temp) и сравнение с исходным PDF, отрендеренным
  pdfium при 1.5× (средняя абсолютная разница по каналам 0–255): `samples/quarterly-review.pdf` native —
  стр. 1: 2.1, стр. 2: 0.45, стр. 3: 0.09 (шрифты/кегли/цвета/заливки/границы/таблицы/списки совпадают
  визуально); `image.pdf`/`image-only.pdf` ~0.15 (картинка в bbox); `vector_chart.pdf` ~0.5; `un_udhr_ru.pdf`
  native — визуально построчно совпадает (расхождение растеризации ~1 px), колонтитулы/номер страницы
  сохранены, обоснованные строки совпадают; `two-column-spanning.pdf` docling — заголовок по центру, колонки/
  переносы/italic подписи как в PDF; marker — diff 1.31 (теряет заголовок — ограничение модели);
  `scan_udhr_ru.pdf` marker — блоки/строки на местах без наложений (кегль оценён, Arial, заголовок/колонтитулы
  marker не отдаёт); `irs_w9.pdf` docling — все линии/плашки формы на месте, часть блоков docling/OCR имеет
  погрешность (вертикальные подписи выглядят колонкой букв, `Part I`/`W-9` перекрываются); native W-9 —
  текст в форме смешивается (native не предназначен для форм; auto выбирает docling). PPTX sample native:
  после LO-рендера в 16:9 геометрия/шрифты/цвета/заливки/таблицы соответствуют (графическое сравнение
  визуальное); XLSX sample native — A1 fill `1F2937`, Arial 9 bold white, data cells Arial 9, числовой формат
  `#,##0.##`, right align. Десктоп-предпросмотр: `preview_layout_test.py` (Edge headless, локальный HTTP)
  отрисовал layout-DOCX в 3 страницы, 13 textboxes, 2 таблицы, 2 изображения; визуально совпадает со страницей.
- native-движок на тестовом PDF: 3 страницы, 2 таблицы, 939 символов, 4 слайда в PPTX, 6 заголовков в DOCX
- 104 теста: 103 проходят + 1 skip (`test_libreoffice_fallback` без LibreOffice/`unoconvert`), ~14 с; тесты
  открывают полученные файлы и проверяют стили/таблицы/типы чисел, а не «файл создан». На Windows 11 и
  Python 3.12.10 — 103 passed, 1 skipped, `ruff` чистый (включая `packaging/` и `benchmarks/`). С
  `PDFTOALL_SOFFICE=<extracted>\program\soffice.com` `test_libreoffice_fallback` проходит реально (LibreOffice
  26.8.3), а mock-тест проверяет команду `--headless --infilter=writer_pdf_import --convert-to docx` и
  `PDFTOALL_SOFFICE`; mock-тест `stirling` проверяет multipart-поля `fileInput`/`outputFormat=docx`;
  манифесты real/camera/handwriting проверяются отдельными тестами, генерация деградированного скана включает
  perspective/shadow, `_build_image_pdf` режет широкий JPEG на 2 страницы; `tests/test_engine_pack.py`
  проверяет, что сборщик не исключает `pluggy`/`docling`/`torch` и игнорирует `__pycache__`. Регрессионные тесты исправлений —
  `tests/test_render_quality.py`, `tests/test_api.py`: числа в XLSX, масштаб/кегль/перенос таблиц PPTX,
  управляющие символы, TTF-кириллица, списки, колонтитулы, битые/запароленные PDF (CLI exit 2 без трейсбека,
  API 422), `python -m pdftoall`, CORS для Tauri origin'ов (и запрет чужого Origin), `pdftoall serve` через
  monkeypatch `uvicorn.run`. **v0.1.22 tests:** `test_docx_layout_page_setup_textboxes_floating_table`
  (размер страницы/поля, VML-текстовые поля, координаты/шрифты/кегли/цвета runs, anchor картинки extent/
  posOffset, `w:tblpPr`/`w:gridCol`/`w:shd`/границы/выравнивание), `test_docx_flow_page_setup_fonts_alignment_and_sizes`
  (сохранение flow-режима), `test_estimate_font_size_for_ocr_blocks`,
  `test_docx_layout_native_fidelity_and_flow_mode` (native sample: 3 секции, ≥10 textbox'ов, 2 плавающие
  таблицы с twips-координатами/заливками, `●`-маркер, flow со стилями `Heading`/`List Bullet`),
  `test_docx_layout_keeps_furniture_while_text_api_filters_it`, `test_native_lines_and_table_styles_extracted`
  (runs/цвета/границы/edges/заливка/alignment/pad + `Page.background`), обновлённые image/vector/numbered/
  control-char тесты (anchors в layout, inline_shapes в flow), `test_convert.py::test_docx_flow_mode_keeps_word_styles`,
  `test_cli_docx_mode_flow_and_invalid`, `test_api.py::test_convert_docx_mode_layout_and_flow`,
  `test_jobs_docx_mode_flow_snapshot_and_result`. Адаптеры без тяжёлых зависимостей — `tests/test_engines.py` (11 тестов): bbox
  docling с переворотом Y, уровни, списки, таблицы; marker HTML-таблицы/списки/bbox; `--engine auto`
  (включая `multi_column` → docling/marker/native и скан → marker/docling); CLI `-e auto` на цифровом PDF;
  `two_column_spanning_pdf` (полноширинный заголовок поверх двух колонок), `three_column_pdf`.
  API/CLI заданий — `tests/test_jobs.py` (прогресс, отмена, ошибка, zip, очистка), `tests/test_cli_batch.py`
  (пакет файлов/каталог, коллизии имён, continue-on-error, `--progress`, Ctrl+C, `serve`), новые тесты
  `tests/test_api.py` (cleanup temp после `/convert`, вызов вне event loop, `/jobs` flow и cancel);
  публичный корпус — `tests/test_public_benchmark.py` (манифесты public/ocr/dirty, smoke прогона с `--max-pages 1`,
  подмена `PDFTOALL_OCR_LANG` по `ocr_lang`, генерация деградированного скана с проверкой `scanned=True`).
  Изображения — `tests/test_render_quality.py::test_image_extracted_and_placed` (PNG, bbox, DOCX `wp:anchor`
  в layout / `inline_shape` в flow, PPTX picture, XLSX index) и `test_image_only_scan_keeps_image_and_scanned_flag`;
  docling picture — fake-тест в `tests/test_engines.py` + реальная проверка на image PDF (1 картинка 301×161 PNG).
  Векторная графика — `test_vector_chart_extracted_and_placed` (векторный bar/line chart из reportlab: 1 PNG
  ≥600×350, подписи внутри графика не дублируются в тексте, DOCX anchor в layout / inline в flow, PPTX picture,
  XLSX index) и `test_table_borders_are_not_vector_images` (рамки таблиц sample PDF не становятся картинками).
- **OCR-качество (исследование 19.12.2026):** `docs/ocr_quality.md` + `tests/test_ocr_quality.py`
  (11 быстрых тестов: метрики, `quality_gate`, пороги сохранённых корпусов, `ocr_languages`; 1 интеграционный
  marker на синтетическом скане, ~6.8 с, проходит в dev-окружении и skip в slim CI); `run_public_benchmark.py`
  получил `quality_gate()` и `--check`/`--min-f1`/`--min-order`/`--check-engines`; `engines.ocr_languages()`
  парсит `PDFTOALL_OCR_LANG` (trim/дедуп/дефолт `ru,en`). Surya VLM 2.5 проверен через локальный
  `llama-server` b13518 (`llama-b13518-bin-win-cpu-x64.zip`) + GGUF `surya-2.5-Q8_0.gguf`/`surya-2.5-mmproj.gguf`
  (repo `datalab-to/surya-ocr-2.5-gguf`): без `--special` и при ctx 16384 парсер терял страницы/блоки
  (dirty_udhr_ru 33 символа, scan_udhr_fr только стр. 1); с `--special --jinja --parallel 1 --ctx-size 32768
  -ngl 0 --threads 12` полная страница dirty_udhr_ru — `finish_reason=stop`, 2810 токенов, 137.6 с, raw
  F1 0.9706/order 0.9706 (с колонтитулом) против 0.9872/0.9850 у Indra за 3.9 с; Gettysburg F1 0.814
  против 0.763 (187 с против 8.1 с, recall 0.70 — пропущен фрагмент). Автозапуск Surya по умолчанию берёт
  `--parallel 8` и ctx ~98k (на 16 ГБ RAM рискованно) — задавать `SURYA_INFERENCE_PARALLEL=1`,
  `SURYA_INFERENCE_CTX_SIZE=32768`, `LLAMA_CPP_NGL=0`, `LLAMA_CPP_SPECIAL=true`. Вывод: Indra — основной
  CPU-OCR для сканов, Surya VLM — опционально для GPU/рукописи/таблиц; GGUF ~0.8 ГБ не влезает в engine pack
  1.0.2 (1.81 ГБ при лимите GitHub 2 ГиБ). Временные файлы `%TEMP%\opencode\surya-vlm` (~0.9 ГБ) удалены
  после эксперимента (при необходимости перекачать).
- **`.deb`: установка → `env -i` запуск → конвертация → `dpkg -r`**; `.rpm`: payload распакован, бинарник работает
- Windows: `.exe` собран локально (PyInstaller 6.22.3, 71,8 МБ в 717 файлах) и запущен на Windows 11 Pro.
  `--version`, `info`, `engines`, `convert` работают; все три файла открываются библиотеками с ожидаемым
  содержимым (2 таблицы, стили `Heading 1`/`Heading 2`, числа в XLSX). Настоящими Word/PowerPoint/Excel не открывали
- NSIS v0.1.15 (скачан с GitHub Release, проверен на этой машине): тихая установка `/S` под текущим пользователем
  в `%LOCALAPPDATA%\PdfToAll` (`pdftoall-api.exe` 45 740 028 Б, `pdftoall-desktop.exe` 10 207 744 Б,
  `uninstall.exe`); запуск установленного приложения сам поднял API на `127.0.0.1:8765` (`/health` version 0.1.15,
  engines `native`), `/convert` sample PDF с `formats=docx,pptx` вернул zip (docx 37 558 Б, pptx 32 505 Б),
  `CloseMainWindow` завершил приложение и оба процесса sidecar, порт освободился; `uninstall.exe /S` вернул 0 и
  удалил каталог. Это текущая, не чистая машина. MSI `/i ... /qn` вернул 1603 / Error 1925 (all-users MSI требует
  прав администратора); `msiexec /a` подтвердил payload `PFiles/PdfToAll/pdftoall-api.exe` 45 740 028 Б и
  `pdftoall-desktop.exe` 10 207 744 Б.
- LibreOffice-мост: зелёный в CI (`ubuntu-latest`, LO 24.2 через `unoconvert`); локально Windows 11:
  LibreOffice 26.8.3 (распакованный MSI в `%TEMP%\opencode\lo-extract`) через `PDFTOALL_SOFFICE=...\program\soffice.com`,
  прямой CLI `--headless --infilter=writer_pdf_import --convert-to docx` проходит, `test_libreoffice_fallback` и
  публичный бенчмарк `--engines native,libreoffice` — 7/7 документов OK (170 с total, avg 24.3 с; 86 087 символов;
  таблицы/картинки в layout-режиме не сохраняются как объекты DOCX, скан без OCR = 0 символов).
- Stirling-PDF 3.6.2: сервер `Stirling-PDF-server.jar` запущен на Temurin JRE 25 (`-Xmx1024m -jar ... --server.port=8080`,
  `/api/v1/info/status` → `{"version":"3.6.2","status":"UP"}`), API принимает multipart `fileInput` + `outputFormat=docx`
  на `/api/v1/convert/pdf/word`. Публичный корпус (`--engines native,stirling`, 4 стр., без прогрева):
  `stirling` 7/7 OK, 6.74 с total (avg 0.96 с), 85 121 символ, 4 таблицы, 0 картинок; скан UDHR — 0 символов (OCR нет).
  После прогона Java-процесс остановлен. Отчёт — `docs/stirling_benchmark.md`, `benchmarks/stirling_results.json`.
- Engine pack 1.0.1 (`pdftoall-engines-1.0.1-windows-x64.zip`, 1 259 725 413 Б, SHA-256
  `44e9a613c7ce49ca3d332893a58635e4a1b2800e8ee7c4c0561ba5c37b1738ea`, 37 680 файлов): содержит
  `pdftoall.__version__ = "0.1.21"`, улучшенный `render/docx.py`, `pluggy`; проверено `zipfile.testzip()`.
  Сборка 1.0.1 заняла >600 с в фоне (копирование + PowerShell `.NET ZipFile::CreateFromDirectory(..., Fastest)`
  ~257 с); при таймауте зип пересобран из готового `engine-pack-work101\pack` вручную.
- Engine pack 1.0.0 (собран `packaging/build_engine_pack.py` из dev venv): embeddable Python 3.12.10
  (SHA-256 `4acbed6d…`), 352 top-level entries site-packages (torch CPU, docling, marker, easyocr, transformers,
  surya, cv2, scipy и т.д.), HF кэш (`docling-layout-heron`, `docling-models`, `datalab-to--indra-ocr`) и EasyOCR
  (`craft_mlt_25k`, `cyrillic_g2`, `english_g2`, `latin_g2`), лицензии; финальный ZIP
  `pdftoall-engines-1.0.0-windows-x64.zip` — 1 259 722 692 Б (~1201.4 MiB), SHA-256
  `3c117d6f2c8bdd7e7bd6d881eb3f0707925404cf668a118a54d108c06ebcd44c`, 37 680 файлов, внутри
  `pdftoall.__version__ = "0.1.19"` и `pluggy`. Автономная проверка `engine-pack-work\pack\python\python.exe`:
  `available_engines()` → `{native:true, docling:true, marker:true}`; `marker` на `scan_udhr_ru.pdf` → DOCX
  39 488 Б, 5 215 символов; `docling` на `un_udhr_ru.pdf` → DOCX 39 508 Б за 52.4 с (офлайн `HF_HUB_OFFLINE=1`,
  `TRANSFORMERS_OFFLINE=1`). Первый прогон docling упал `No module named 'pluggy'` — `pluggy` нужен docling
  (исправлено в сборщике). Упаковка: PowerShell `.NET ZipFile::CreateFromDirectory(..., Fastest)` (~154 с) —
  быстрее `tar.exe -a` (~3–13 мин) и Python `zipfile` (~13 мин).
- Tauri debug app с engine pack: при пустом `PDFTOALL_ENGINE_PACK_DIR` и `PDFTOALL_ENGINE_PACK_URL=file://...zip`
  `window.__TAURI__.core.invoke('engine_pack_status')` → installed=false; `invoke('install_engine_pack')` скачал
  curl.exe, распаковал tar.exe, перезапустил backend, вернул installed=true v1.0.0; `/health` →
  `{version:0.1.18, engines:{native:true,docling:true,marker:true}}` (пакет тогда был собран из 0.1.18),
  UI-статус «Установлены движки OCR», кнопка скрыта, опции docling/marker включены; `/convert` скана
  `engine=marker` → DOCX 39 488 Б, 5 215 символов за 16.9 с; закрытие окна освободило 8765. Проверено также
  автоподхватывание готового `pack` при старте через `PDFTOALL_ENGINE_PACK_DIR`.
- Реальный сценарий v0.1.19 на текущей машине (AppData `com.pdftoall.desktop` и `%LOCALAPPDATA%\PdfToAll`
  очищены → установлен `PdfToAll_0.1.19_x64-setup.exe` тихо `/S`): приложение стартовало с `auto` по умолчанию,
  опции docling/marker отключены, статус «только native»; клик по кнопке в UI скачал engine pack с GitHub
  (~1,26 ГБ, ~3.5 мин, прогресс в статусе), распаковал (~40 с), перезапустил API → `/health`
  `{version:0.1.19, engines:{native:true, docling:true, marker:true}}`, кнопка скрыта, опции включены; `/convert`
  скана с `engine=auto` → DOCX 39 488 Б, 5 215 символов за 57.1 с (marker через engine pack). Закрытие окна
  освободило порт. `uninstall.exe /S` вернул 0 и удалил exe, но оставил `%LOCALAPPDATA%\PdfToAll\engines`
  (2,06 ГБ) как кэш; после проверки каталог удалён вручную. Тест проводился на текущей ОС с очищенными данными
  приложения, не на отдельной чистой машине.
- v0.1.20: кнопка «Удалить движки OCR» проверена через CDP на debug-app с dummy-pack root (Python embeddable без
  pdftoall, `VERSION 9.9.9`): `engine_pack_status` installed=true, button text «Удалить движки OCR…», после клика
  (confirm переопределён) пакет удалён, backend перезапущен на native sidecar (`/health` native, docling/marker
  false), UI вернулся к «только native»/«Установить…». NSIS debug-сборка (`tauri build --debug --bundles nsis`,
  hook) собралась (73 356 226 Б); установка `/S` + dummy `engines\pack\dummy.txt` + `uninstall.exe /S` → каталог
  установки и `engines` полностью удалены.
- Адаптеры docling 2.159.1 и marker-pdf 2.2.1 прогнаны на реальных PDF (тестовый, две колонки, кириллица, скан без
  текстового слоя) до и после исправления — результаты в разделе «Движки: что показал запуск». Новые адаптеры
  проверены end-to-end: marker даёт геометрию/списки/таблицы, docling — перевёрнутые bbox, списки и таблицы;
  docling с EasyOCR читает русский скан, marker читает его лучше и быстрее
- Релиз v0.1.1 (тег `v0.1.1`, коммит `9d08f1e`): GitHub release workflow зелёный (jobs `windows`, `linux`,
  `publish`); локальный `build-windows.ps1` собран в чистой venv, zip 38,2 МБ / 717 файлов; ассеты Release
  опубликованы (`.deb`, `.rpm`, `.tar.gz`, `.zip`, `SHA256SUMS.txt`)
- Релиз v0.1.2 (тег `v0.1.2`, коммит `352a0c9`): release workflow зелёный (`windows`, `linux`, `publish`),
  ассеты опубликованы; локально `build-windows.ps1` в чистой venv дал zip 38,25 МБ и прошёл смоук-тест `convert`;
  `-e auto` на скане выбрал docling и выдал русский текст
- Релиз v0.1.3 (тег `v0.1.3`, коммит `488daec`): release workflow зелёный (`windows`, `linux`, `publish`),
  ассеты опубликованы; локальная сборка Windows zip 38,26 МБ в чистой venv, смоук `convert` прошёл; 68 тестов
  passed, 1 skipped
- Десктоп-оболочка Tauri 2: Rust-сборка GNU 1.100.1 + WinLibs 16.2.0 (POSIX/UCRT); `cargo build`, Tauri CLI
  `build --debug --no-bundle`, release `build --bundles nsis` — OK; локальные GNU-установщики
  `PdfToAll_0.1.3_x64-setup.exe`/`PdfToAll_0.1.4_x64-setup.exe` ~4,99 MiB (CI на MSVC дал ~3,1 МБ). Реальный WebView2
  запуск (release exe): загружается `http://tauri.localhost/`, `window.__TAURI__.core.invoke` есть, `save_file` с
  невалидным base64 отклонён, API health в окне — «на связи»; через CDP WebView2 выполнен сценарий загрузки
  тестового PDF → PDF-превью (3 canvas) → конвертация → DOCX/XLSX/PPTX-превью; ошибок Runtime/Log нет.
  В Edge headless (статика + API) тот же сценарий, скриншот в `docs/desktop.png`. HTML5 drag&drop и успешное
  сохранение через нативный диалог автоматикой не проверялись (выбор файла через `input` и отказ `save_file`
  проверены)
- Релиз v0.1.4 (тег `v0.1.4`, коммит `35af0a3`): release workflow зелёный со всеми job'ами (`linux`, `windows`,
  `desktop`, `publish`); CI job `desktop` собрал NSIS-установщик на windows-latest (3,1 МБ) и опубликовал его в
  Release; ассеты v0.1.4 включают `.deb`, `.rpm`, `.tar.gz`, windows zip, `PdfToAll_0.1.4_x64-setup.exe`,
  `SHA256SUMS.txt`; 69 тестов passed, 1 skipped
- Сборка 0.1.5 локально: чистая build-venv с `pip install -e ".[api]"`; `build-windows.ps1` собрал zip 44,8 МБ,
  смоук `convert` и смоук `pdftoall.exe serve` → `/health` прошли; `THIRD_PARTY_LICENSES.txt` (262 КБ) и `LICENSE`
  внутри zip. Tauri `build --bundles nsis,msi` из чистого target (GNU): NSIS 4,99 MiB, MSI 6,92 MiB; версия
  `PdfToAll_0.1.5` подхватилась из `Cargo.toml` при отсутствии `version` в `tauri.conf.json`.
  `packaging/version.py --check` — ok
- Релиз v0.1.5 (тег `v0.1.5`, коммит `7b70c51`; релизный код — `114b512`): release workflow зелёный, 4 job'а
  (`linux`, `windows`, `desktop`, `publish`); CI собрал Linux-пакеты с `pdftoall serve` и лицензиями (~60 МБ),
  Windows zip (~44,7 МБ), NSIS (~3,13 МБ) и MSI (~4,04 МБ); все ассеты и `SHA256SUMS.txt` опубликованы.
  Первый запуск publish упал на `sha256sum *` из-за подпапок `nsis/`/`msi/` в артефакте — исправлено staging-
  папкой `desktop-installers/` и перестановкой тега до публикации
- Бенчмарк 0.1.9 (7 PDF, CPU, Windows, без LibreOffice): native — avg text F1 0.711 / order 0.570 / table recall
  0.600 / 0.60 с (avg 0.09 с; сканы native ~0.16–0.17 с из-за рендера изображения); docling — 0.996 / 0.993 /
  1.000 / 97.8 с (avg 14.0 с); marker — 0.995 / 0.946 / 1.000 / 20.9 с (avg 3.0 с). Ключевое: two_column
  native order 0.544, docling 1.000, marker 0.964 (теряет мелкие заголовки); three_column native 0.468,
  marker 0.660, docling 1.000; сканы: marker 1.000 за ~3.1 с, docling 0.979–1.000 за 20–23 с, native 0
  (пусто, scanned=True). Авто-роутинг: simple digital → native, 2/3 columns → docling, scan → marker; все 7
  документов корпуса получили ожидаемый `auto_choice`.
- Релиз v0.1.6 (тег `v0.1.6`, коммит `cb5b443`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 3,29 МБ, MSI 4,23 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.6` прошёл в CI; 71 тест passed, 1 skipped
- Релиз v0.1.7 (тег `v0.1.7`, коммит `66ff0de`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 3,29 МБ, MSI 4,23 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.7` прошёл в CI; 73 теста passed, 1 skipped
- **API-sidecar в Tauri (0.1.8):** `packaging/build-sidecar.ps1` собрал `pdftoall-api.exe` (`--onefile`, 44,7 МБ,
  `--version` — 0.1.7 на момент теста) в `desktop/src-tauri/binaries/pdftoall-api-x86_64-pc-windows-gnu.exe`;
  `tauri build --debug --no-bundle` положил `pdftoall-api.exe` рядом с debug-exe. Запуск debug-приложения с
  закрытым портом 8765: приложение само подняло API (`/health` ok; 2 процесса onefile), `CloseMainWindow`
  завершил приложение, оба процесса sidecar исчезли, порт освободился. Первая версия `stop_backend` убивала только
  bootloader (`child.kill()`) — Python-потомок оставался; исправлено `taskkill /T /F`, перепроверено.
- Релиз v0.1.8 (тег `v0.1.8`, коммит `cd85482`): release workflow зелёный (linux, windows, desktop, publish);
  CI desktop job собрал MSVC-sidecar и установщики с ним: NSIS 48,5 МБ, MSI 49,7 МБ; Linux-пакеты и windows zip
  прежних размеров (~63 / ~47 МБ); `version.py --check --tag 0.1.8` прошёл; 73 теста passed, 1 skipped
- Релиз v0.1.9 (тег `v0.1.9`, коммит `b5368b5`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.9` прошёл; 74 теста passed, 1 skipped. В корпус добавлен
  `07_three_column.pdf`; `.gitattributes` помечает PDF/Office-бинарники как binary.
- Бенчмарк 0.1.10 (синтетический корпус, 7 PDF, CPU, Windows): native — avg text F1 0.711 / order 0.570 /
  table recall 0.600 / 0.63 с; docling — 0.996 / 0.993 / 1.000 / 102.8 с (avg 14.7 с); marker — 0.995 /
  0.946 / 1.000 / 23.4 с (avg 3.3 с). Метрики не изменились, тайминги в пределах шума.
- Публичный корпус 0.1.10 (7 реальных PDF, первые 4 стр. на документ для движков, CPU, Windows):
  `fetch_public_corpus.py` скачал 6 PDF (SHA-256 совпали) и сгенерировал скан из UDHR ru (2 стр., ~317 КБ).
  `detect()`/`auto` на полных файлах — 7/7 ожидаемых: arXiv 1706.03762 (single) → native; arXiv 1512.03385 и
  1810.04805 (2 колонки, рисунки на всю ширину) → docling; IRS W-9 (полосы формы) → docling; UN UDHR en/ru →
  native; производный скан → marker. native: 8.3 с (avg 1.2), 87 007 символов, 10 таблиц, 19 картинок;
  marker: 66.2 с (avg 9.5), 92 444 символа, 6 таблиц, OCR скана text F1 0.989 / order 0.989 (5.5 с на 2 стр.);
  docling: 258.3 с (avg 36.9), 89 569 символов, 2 таблицы (только IRS W-9), 7 картинок, OCR скана 0.889 /
  0.881 (74.7 с на 2 стр.). Прогрев: native 0.7 с, docling 34.3 с, marker 9.6 с. Отчёт — `docs/public_benchmark.md`,
  `benchmarks/public_results.json`.
- OCR-бенчмарк 0.1.10/0.1.11 (`benchmarks/ocr_corpus.json`, 4 производных скана UDHR en/ru/fr/es, 2 стр. каждый,
  `--no-warmup`, продукты 0.1.10 = 0.1.11): native — 0 символов, 8 картинок, 2.3 с; marker — 24.3 с (avg 6.1),
  14 931 символ, avg OCR F1 0.997 / order 0.997 (en 1.000, ru 0.989, fr 1.000, es 1.000); docling — 287.2 с
  (avg 71.8), 14 561 символ, avg F1 0.954 / order 0.943 (en 0.999/0.995, ru 0.889/0.881, fr 0.953/0.925,
  es 0.973/0.971); авто-роутинг 4/4 marker. С `PDFTOALL_OCR_LANG=fr,en` docling на французском даёт F1 0.953
  против 0.796 на дефолтных `ru,en` (теряет диакритику). Отчёт — `docs/ocr_benchmark.md`,
  `benchmarks/ocr_results.json`.
- Релиз v0.1.10 (тег `v0.1.10`, коммит `734d5f7`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.10` прошёл; 77 тестов passed, 1 skipped.
- Релиз v0.1.11 (тег `v0.1.11`, коммит `eb009d4`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.11` прошёл; 79 тестов passed, 1 skipped.
- Бенчмарк 0.1.12 (после векторной графики): синтетика — метрики не изменились (native 0.711/0.570/0.600,
  0.58 с; docling 0.996/0.993/1.000, 90.7 с avg 13.0; marker 0.995/0.946/1.000, 21.0 с avg 3.0). Публичный
  корпус — auto 7/7; native 85 499 символов / 22 картинки (было 87 007 / 19: на срезе 4 стр. добавились 2 фигуры
  ResNet и 1 BERT, подписи внутри графиков исключены из текста), 8.3 с; docling 255.6 с / 2 таблицы / 7 картинок;
  marker 67.6 с / 6 таблиц. Отчёты обновлены.
- Релиз v0.1.12 (тег `v0.1.12`, коммит `1056341`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.12` прошёл; 81 тест passed, 1 skipped.
- Бенчмарк 0.1.12/0.1.13 «грязных» сканов (`benchmarks/dirty_corpus.json`, 4 скана UDHR по 1 стр., en/ru/fr/es:
  95–130 dpi, наклон ±1.2–2.0°, blur 0.8–1.2, noise 8–16, JPEG 45–60; без прогрева): native — 0 символов,
  4 картинки, 2.8 с; marker — 17.7 с (avg 4.4), 9 111 символов, OCR F1 en 1.000, ru 0.987, fr 0.981, es 1.000
  (avg ≈0.992, order ≈0.992); docling — 181.8 с (avg 45.4), 4 988 символов, en 0.877, ru 0.227, fr **0.000**
  (9 символов), es 0.981 (avg 0.521); auto 4/4 marker. Отчёт — `docs/dirty_scan_benchmark.md`,
  `benchmarks/dirty_results.json`.
- Бенчмарк 0.1.14 (LibreOffice, публичный корпус, 4-страничные срезы, без прогрева): `native` — 8.9 с, 85 499
  символов, 10 таблиц, 22 картинки; `libreoffice` — 7/7 DOCX, 170.0 с (avg 24.3 с), 86 087 символов, 0 таблиц и
  0 картинок (layout-режим кладёт всё в текстовые рамки), скан UDHR даёт 0 символов (OCR нет). Отчёт —
  `docs/libreoffice_benchmark.md`, `benchmarks/libreoffice_results.json`.
- Релиз v0.1.13 (тег `v0.1.13`, коммит `15fe1d5`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.13` прошёл; 83 теста passed, 1 skipped.
- Релиз v0.1.14 (тег `v0.1.14`, коммит `8ec2d9a`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.14` прошёл; 85 тестов passed, 1 skipped.
- Бенчмарк 0.1.15 (Stirling-PDF, публичный корпус, 4-страничные срезы, свежий сервер, без прогрева):
  `native` — 8.99 с, 85 499 символов, 10 таблиц, 22 картинки; `stirling` — 7/7 DOCX, 6.74 с (avg 0.96 с),
  85 121 символ, 4 таблицы, 0 картинок, скан UDHR 0 символов (OCR нет). Отчёт — `docs/stirling_benchmark.md`,
  `benchmarks/stirling_results.json`.
- Бенчмарк 0.1.16 (реальные публичные сканы Wikimedia Commons, 2 письма / 5 стр., без деградации и без эталонной
  транскрипции): native — 21.4 с, 54 символа (служебный текст), 5 картинок; marker — 20.0 с (avg 10.0), 5 953
  символа (booker 670, jackson 5 283); docling — 237.0 с (avg 118.5), 3 626 символов (booker 30, jackson 3 596),
  6 картинок; auto 2/2 marker. Отчёт — `docs/real_scan_benchmark.md`, `benchmarks/real_scan_results.json`.
- Релиз v0.1.15 (тег `v0.1.15`, коммит `7d62a9f`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.15` прошёл; 86 тестов passed, 1 skipped.
- Бенчмарк 0.1.17 («камерные» сканы UDHR en/ru/fr/es по 1 стр., перспектива 0.04–0.06, тени 0.30–0.45,
  dpi 110–140, наклон ±1.5–2.2°, blur 0.8–1.0, noise 8–14, JPEG 45–55; без прогрева): native — 3.6 с, 0 символов,
  4 картинки; marker — 18.1 с (avg 4.5), 9 115 символов, avg OCR F1 ≈0.991 (en 1.000, ru 0.968, fr 1.000,
  es 0.997), order ≈0.991; docling — 192.1 с (avg 48.0), 6 042 символа, avg F1 ≈0.705 (en 0.986, ru 0.135,
  fr 0.715, es 0.985), order ≈0.627; auto 4/4 marker. Отчёт — `docs/camera_scan_benchmark.md`,
  `benchmarks/camera_scan_results.json`.
- Релиз v0.1.16 (тег `v0.1.16`, коммит `06cf3d7`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.16` прошёл; 87 тестов passed, 1 skipped.
- Бенчмарк 0.1.18 (рукописный Gettysburg Address Bliss copy, 3 стр. JPEG→PDF, эталон — `gettysburg_address.txt`):
  native — 7.3 с, 0 символов, 3 картинки; marker — 8.1 с, 1 572 символа, OCR text F1 0.763 / order 0.756;
  docling — 96.9 с, 148 символов, F1 0.006 / order 0.006 (почти не читает курсив); auto 1/1 marker. Отчёт —
  `docs/handwriting_benchmark.md`, `benchmarks/handwriting_results.json`.
- Релиз v0.1.17 (тег `v0.1.17`, коммит `5e7f4c4`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.17` прошёл; 88 тестов passed, 1 skipped.
- Релиз v0.1.18 (тег `v0.1.18`, коммит `97dd0c4`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.18` прошёл; 90 тестов passed, 1 skipped.
- Релиз v0.1.19 (тег `v0.1.19`, коммит `80ff257`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,7 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.19` прошёл; 92 теста passed, 1 skipped. Дополнительно
  `gh release upload v0.1.19` приложил `pdftoall-engines-1.0.0-windows-x64.zip` (1 259 722 692 Б, SHA-256
  `3c117d6f…`) и `.sha256`; URL `releases/download/v0.1.19/pdftoall-engines-1.0.0-windows-x64.zip` отвечает 206.
- Релиз v0.1.20 (тег `v0.1.20`, коммит `a741135`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,8 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.20` прошёл; 92 теста passed, 1 skipped. CI NSIS-сборка с
  `installer-hooks.nsh` прошла.
- Релиз v0.1.21 (тег `v0.1.21`, коммит `06d6db3`): release workflow зелёный (linux, windows, desktop, publish);
  ассеты `.deb` 63,3 МБ, `.rpm` 63,4 МБ, `.tar.gz` 62,1 МБ, windows zip 46,9 МБ, NSIS 48,5 МБ, MSI 49,8 МБ,
  `SHA256SUMS.txt`; `version.py --check --tag 0.1.21` прошёл; 94 теста passed, 1 skipped. `gh release upload v0.1.21`
  приложил `pdftoall-engines-1.0.1-windows-x64.zip` (1 259 725 413 Б, SHA-256 `44e9a613…`) и `.sha256`; URL 206.

## Что НЕ проверено (главный техдолг)

1. **Публичный корпус проверен на 7 реальных PDF (движки — первые 4 стр. на документ, `detect()` — полный файл),
   OCR — на 4 производных чистых сканах UDHR (en/ru/fr/es, 2 стр.) и 4 синтетически деградированных сканах
   (наклон/размытие/шум/JPEG, 1 стр.), сравнение с LibreOffice и Stirling-PDF на публичном корпусе выполнено
   (LibreOffice 7/7 DOCX, но без таблиц/картинок и без OCR в layout-режиме; Stirling 7/7 DOCX, 4 таблицы, без OCR),
   реальные публичные сканы Wikimedia Commons (2 письма, 5 стр.) проверены по объёму/времени/символам (marker
   5 953, docling 3 626, native 54), но без эталонной транскрипции; «камерные» сканы с перспективой/тенями
   проверены с эталоном (marker avg F1 0.991 против docling 0.705, ru 0.135); рукописный Gettysburg Address
   проверен с эталонной транскрипцией (marker F1 0.763, docling 0.006, native 0).** Известные ограничения:
   docling на тестовом PDF вернул `level=1` для всех `section_header`; marker на первой таблице тестового PDF
   склеил шапку (`Q1 Q2`, пустая колонка, 6 колонок вместо 5); на синтетическом two-column marker теряет мелкие
   заголовки (text F1 0.964), на three-column order 0.660 (docling 1.000); на публичных 4-страничных срезах docling
   нашёл только 2 таблицы (IRS W-9) против marker 6 и native 10, а на производных сканах OCR marker даёт
   avg F1 0.997 за 24 с на 4 языка против docling 0.954 за 287 с (русский 0.889 против 0.989); на грязных
   сканах marker avg F1 0.992 (17.7 с) против docling 0.521 (181.8 с; fr 0.000, ru 0.227); docling+EasyOCR
   путает пару букв/разделителей; на французском без `PDFTOALL_OCR_LANG=fr,en` docling теряет диакритику (0.796).
   Эвристика `_detect_column_count` (occupancy-профиль) проверена на синтетике (2/3 колонки, полноширинный
   заголовок поверх колонок) и публичном корпусе (single/two-column arXiv, форма IRS, UN UDHR, скан) — 4+ колонки,
   боковые врезки/сложные формы могут не определяться; форма IRS W-9 с двумя вертикальными полосами трактуется
   как 2 колонки. Без GPU.
2. **Windows-сборка проверена на одной машине и только библиотеками; MSI на чистой машине не ставился.** Не проверены
   реакция SmartScreen и антивируса, открытие в настоящих Word/PowerPoint/Excel, установка/удаление MSI с правами
   администратора и на чистой системе. NSIS установлен/удалён и проверен end-to-end (см. выше), но на текущей машине.
3. **Подписи нет** (Authenticode, GPG для rpm). Нужны ключи и Windows-машина.
4. **Десктоп-оболочка проверена локально, но не установщиком на чистой машине.** NSIS и MSI собраны (локально
   GNU и в CI job `desktop` на MSVC); NSIS v0.1.15 установлен/запущен/удалён на текущей машине без admin (см. выше),
   MSI на чистой системе/с admin не ставился. API-sidecar входит в установщик и автоматически стартует (проверено
   и на debug-exe, и на установленном NSIS); Lite-sidecar несёт только `native`; **OCR engine pack** в установщик
   не входит — скачивается из GitHub Release кнопкой в приложении (~1.2 ГБ), ставится в `%LOCALAPPDATA%\PdfToAll\engines\pack`
   и проверен на debug-exe (локальный `file://` URL) и на установленном NSIS v0.1.19 с реальным GitHub asset
   (см. выше), но не на отдельной чистой ОС; удаление движков из UI и очистка `engines` NSIS-uninstaller
   проверены в v0.1.20 на debug-сборке; кэш движков (~2 ГБ) удаляется uninstaller'ом только в NSIS (MSI не проверен);
   лицензии весов docling/marker (OpenRAIL-M и др.) требуют отдельной проверки перед перепаковкой; при аварийном
   завершении процесса sidecar/engine pack может остаться; успешное сохранение через нативный диалог `save_file` не
   автоматизировано; drag&drop HTML5 в реальном WebView2 не проверялся (работает `input type=file` и программный
   drop в Edge). Ограничения превью: PDF до 60 страниц, визуальный PPTX — до 120 слайдов (fallback-список —
   40); очень большие файлы через base64 IPC лучше перевести на потоковый IPC.
5. **Подпись и зарубежные платформы не сделаны.** Authenticode/GPG-ключей нет; macOS dmg и arm64-сборки на
   Windows-машине не проверить (нужны macOS/arm64 runner и подпись); MSI/NSIS не подписаны.
6. **Извлечение изображений и векторной графики проверено на синтетике и публичных PDF (native; docling — только
   растровые/picture).** Растровые изображения берутся в native и docling; векторная графика рендерится только
   native в PNG 150 dpi (не SVG/EMF, векторная редактируемость теряется); marker картинки не отдаёт;
   полноcтраничное изображение при наличии текстового слоя пропускается; DOCX ставит картинку inline с
   масштабированием под 6.5×9 in (не floating-обтекание), PPTX — picture в сохранённой геометрии; дедупликации
   повторяющихся логотипов нет; XLSX только отмечает `image WxH` в индексе. Векторные кластеры: pad 24pt, ≥5
   объектов, ≥24×12pt, обязательны rect/curve (линейные формы IRS W-9 и рамки таблиц отсекаются), объекты внутри
   таблиц/растровых картинок и фоны ≥85% страницы игнорируются; подписи внутри bbox графики удаляются из текста.
   На публичном корпусе native нашёл фигуры BERT (стр. 3/5/15) и ResNet (стр. 2/4), без ложных срабатываний на
   IRS W-9 и UDHR; сложные диаграммы могут дробиться/склеиваться, графика из одних линий пропускается; на
   реальных многостраничных PDF с растровыми картинками и графиками проверено ограниченно (4-страничные срезы).

## Движки: что показал запуск (17.12.2026, CPU, Windows, после исправления адаптеров)

| | native | docling 2.159.1 + EasyOCR | marker-pdf 2.2.1 (JSONRenderer) |
|---|---|---|---|
| Тестовый PDF, 3 страницы | 63 мс | 38 с | 12,5 с (4 с до смены рендера) |
| Первый запуск | — | 115 с вместе с загрузкой моделей | 32 с вместе с загрузкой моделей |
| Две колонки | строки колонок склеиваются | разделяет правильно | не проверяли |
| Колонтитулы и номера страниц | отбрасывает (после фикса) | отбрасывает | не проверяли |
| Заголовки/списки | уровни по кеглю, списки ок | `section_header` level из docling (на тесте все 1), `list_item` с `item.marker` | `<h2>/<h3>` → уровни, ListGroup разбит на пункты |
| Таблицы | только с линейками | верно: 4×5 и 3×3 | 3×3 верно; первая 4×6 с объединённой шапкой (`Q1 Q2`, пустая колонка) |
| Скан с кириллицей | пусто, `scanned=True` | EasyOCR: «Отчёт за квартал», «Объём вырос на 18 процентов; задолженность снизилась» (2 ошибки пунктуации/букв), таблица 3×2 склеена, 16 с | читает правильно за 3,2 с; таблица осталась текстом |
| Геометрия | bbox из pdfplumber | переворот Y по высоте страницы, реальные размеры | bbox уже top-left, масштаб к реальному размеру страницы |

Сравнение OCR docling на скане: EasyOCR (`lang=["ru","en"]`) даёт «Отчёт за квартал» и почти чистый текст;
RapidOCR с `lang=["cyrillic"], backend="torch"` даёт «Oтчёт 3а квартал», «Oбъём Bырос … адолженность» и хуже
собирает таблицу. Поэтому `docling`-extra включает `easyocr>=1.7`; язык по умолчанию `ru,en`, переопределяется
переменной `PDFTOALL_OCR_LANG` (если EasyOCR нет, адаптер падает обратно на RapidOCR с `cyrillic`/`torch`).
Модели EasyOCR (~94 МБ) скачиваются в `~/.EasyOCR` при первом OCR-запуске (нужна сеть; затем работает офлайн).

API docling, проверенное в версии 2.159.1 (как это сделано в `engines.py`):

- Опции: `DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})`,
  `PdfFormatOption` из `docling.document_converter`, `PdfPipelineOptions()`; `PdfPipelineOptions` — pydantic-модель.
  `do_ocr=True` по умолчанию; `ocr_options=OcrAutoOptions(lang=[])` = родная модель RapidOCR (`lang=['ch']`),
  кириллицу не читает. Выбран `EasyOcrOptions(lang=["ru","en"])`; запасной вариант —
  `RapidOcrOptions(lang=["cyrillic"], backend="torch")` (по умолчанию у RapidOCR бэкенд `onnxruntime`, его нет).
  Язык `ru` для RapidOCR отклоняется, принимаются `cyrillic`, `iso:ru` и `iso:*`.
- Метка: `item.label.value` (`section_header`, `text`, `list_item`, `table`, `picture`, `caption`, `page_header`,
  `page_footer`, `title`, ...). Уровень заголовка — `item.level` (1..N); у списка — `item.marker` (`●`, `-`, ...)
  и `item.enumerated`; если `enumerated=True` без цифрового маркера, адаптер ставит `1.`.
- Геометрия: `item.prov[0].bbox` и `prov[0].page_no`; bbox элемента docling — **bottom-left origin** (`t > b`,
  `coord_origin` может быть `BOTTOMLEFT`), в нашей модели top-left — переворачиваем `top = page_height - bbox.t`,
  `bottom = page_height - bbox.b`. У `TableCell.bbox` origin может быть TOPLEFT — не путать (используем только
  `item.prov[0].bbox` и `item.data.grid`). Размеры страниц — `dl_doc.pages[pno].size.width/height`; заголовок
  документа берём из метаданных PDF (pdfplumber), а не из `dl_doc.name` (это имя файла).
- Таблица — `item.data.grid` (список строк `TableCell.text`), пустые строки отбрасываются.
- `iterate_items()` отдаёт `(item, level)` в порядке чтения; сохраняем этот порядок внутри страницы.
- `HF_HUB_OFFLINE=1` работает после первой загрузки моделей. marker 2.2.1 без Docker/Podman пишет предупреждение
  «Surya inference server unavailable … falling back to Indra full-page OCR» и работает дальше.

API marker, проверенное в версии 2.2.1:

- `PdfConverter(artifact_dict=create_model_dict(), renderer="marker.renderers.json.JSONRenderer")` — в `renderer`
  нужен полный путь класса (`"json"` не принимается). `MarkdownOutput` (рендер по умолчанию) не содержит bbox.
- JSONOutput: `rendered.children` — страницы (pydantic `JSONBlockOutput` → `.model_dump()`), у страницы `bbox`
  `[0, 0, W, H]` (например 596×842 при реальной странице 595.28×841.89 — масштабируем координаты к реальному
  размеру из pdfplumber), у блока `html`, `bbox` (уже **top-left**, `[x0,y0,x1,y1]`), `block_type`.
- `block_type` в наших PDF: `SectionHeader` (HTML `<h2>` → уровень), `Text`, `ListGroup` (HTML `<p>● … ● …</p>`
  без дочерних блоков; режем по маркерам, делим bbox равномерно), `Table` (HTML `<table>`, возможны `colspan`;
  первая таблица маркера имеет кривую шапку), `Picture` (пропускаем — картинки пока не извлекаем).
- `metadata.table_of_contents` содержит `heading_level`/`page_id`, но геометрия берётся из `children`.
- Режим маркера `balanced`/`fast` зависит от устройства; на CPU по умолчанию `fast`.

## Дефекты: все исправлены (17.12.2026)

### Исправлено (дефекты 1–11), покрыто тестами

1. **XLSX искажал числа.** `render/xlsx.py`, `_parse_number` различает английскую и континентальную запись:
   `1,234` → 1234, `1,234.56` → 1234.56, `1 234,56` / `1.234,56` → 1234.56, `31%` → 0.31 с форматом `0%`,
   `4.1M` остаётся текстом, `0,125` → 0.125. Формат ячейки больше не теряется.
2. **PPTX искажал геометрию книжных страниц.** `render/pptx.py`, `_layout`: один коэффициент масштаба для обеих осей
   (`min(13.333/page.width, 7.5/page.height)`), страница центрируется на слайде; кегль масштабируется тем же
   коэффициентом (`font_size * scale * 72`), внутренние поля текстовых рамок — нули. Длинные таблицы делятся на
   слайды-продолжения с повтором шапки (`_table_chunks`), колонки не обрезаются; маркеры списков видны в PPTX.
3. **Управляющие символы роняли DOCX и XLSX.** `model.py`: `sanitize_text()` / `clean_document()` удаляют
   недопустимые в XML C0-символы; вызываются при разборе (`convert.parse`, `ingest`) и в каждом рендерере.
   Страница, где после очистки не осталось текста, получает `scanned=True` и уходит в OCR-маршрут.
4. **Битый и запароленный PDF давали трейсбек.** `convert.py`: `PDFInputError` + `_pdf_error_message()` распознают
   по цепочке причин `PdfminerException` / `PDFPasswordIncorrect`; CLI (`info` и `convert`) печатает `error: ...`
   и возвращает 2; API `/convert` и `/detect` отвечают 422 с понятным `detail`.
5. **Нумерованные списки не распознавались.** `ingest.py`: `_match_list_marker()` понимает `1.`, `2)`, `10.`;
   заголовки с номерами остаются заголовками (сначала проверяется кегль, потом маркер). `Block.marker` хранит
   маркер (`•`, `1.`, ...); DOCX пишет нумерованные в `List Number`, PPTX сохраняет маркер. `-5 градусов` и
   реплика `— Привет, — сказал он` больше не считаются пунктами списка.
6. **Колонтитулы и номера страниц попадали в текст.** `ingest.py`: `_strip_furniture()` вырезает верхнюю/нижнюю
   полосу 8% страницы, если строка повторяется на разных страницах, похожа на номер страницы или набрана кеглем
   заметно мельче основного текста. Делается до `_body_size`, поэтому длинный URL/колонтитул больше не сбивает
   базовый кегль и не превращает абзацы в заголовки.
7. **API оставлял временные папки и блокировал event loop.** `api.py`: `/convert` запускает запись/конвертацию/zip
   через `run_in_threadpool`; temp-папка удаляется через `BackgroundTasks` после отправки `FileResponse` и
   немедленно при исключении. `/detect` тоже в threadpool. Добавлены `POST /jobs` (несколько `files`),
   `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `GET /jobs/{id}/result`, `DELETE /jobs/{id}`;
   `jobs.py` (`JobManager`) ведёт in-memory задания в daemon-потоках, прогресс через `convert(progress=...)`,
   отмена через `cancel_event` → `ConversionCancelled`, результат — zip, workspace чистится при отмене/ошибке/
   удалении. `convert()` получил `progress`/`cancel`; CLI `convert` принимает несколько файлов/каталоги
   (рекурсивно), при коллизии имён добавляет `-2`, продолжает пакет при ошибке файла (exit 2), печатает
   `--progress`, Ctrl+C → 130.
8. **`python -m pdftoall` не работал:** добавлен `src/pdftoall/__main__.py`, есть тест `test_python_m_pdftoall_version`.
9. **Смоук-тест сборки не вызывал `convert`.** `packaging/build-linux.sh` и `packaging/build-windows.ps1` теперь
   после `--version`/`info` запускают `convert samples/quarterly-review.pdf -o <temp>` и проверяют, что созданы
   непустые `.docx/.pptx/.xlsx`; туда же добавлена защита от сборки в venv с torch/docling/marker. Windows-релиз
   v0.1.1 собран и проверен этим скриптом (zip 38,2 МБ, 717 файлов). Скрипт `build-windows.ps1` принимает
   `-OutputRoot`, `build-linux.sh` — `PDFTOALL_DIST_DIR`/`PDFTOALL_BUILD_DIR`, чтобы не засорять репозиторий.
10. **docling и marker конфликтовали через `huggingface-hub`.** `pyproject.toml`: extra `docling` теперь
    `docling>=2.0`, `transformers>=4.45,<5.18`, `easyocr>=1.7` — это совместимо с `surya-ocr` (требует
    `huggingface-hub<2`); в dev venv стоят `transformers` 5.17.0 / `huggingface-hub` 1.33.0, `pip check` чистый,
    оба движка работают. Если ставить зависимости руками — держите пин `transformers<5.18`.
11. **Версия была в нескольких местах.** Теперь каноническая версия — `src/pdftoall/__init__.py` (`__version__`);
    `pyproject.toml` читает её динамически (`dynamic = ["version"]`, `[tool.setuptools.dynamic]`);
    `desktop/src-tauri/tauri.conf.json` без `version` (Tauri берёт из `Cargo.toml`); `desktop/package.json` без
    `version`; manpage без версии. `packaging/version.py --write` синхронизирует `Cargo.toml`,
    `--check --tag X` проверяет все метаданные (в release workflow Linux job). README-версии — документация.

## Грабли, на которые уже наступали (не повторяй)

- **`soffice --convert-to docx:writer_pdf_import` не работает.** `--convert-to` ожидает фильтр
  *экспорта*: получишь `Error: no export filter` или импорт как Draw и падение на сохранении.
  Рабочий путь: `unoconvert --input-filter writer_pdf_import|impress_pdf_import` (пакет `unoserver` + `python3-uno`),
  а при его отсутствии — прямой `soffice.com --headless --norestore -env:UserInstallation=... --infilter=writer_pdf_import --convert-to docx --outdir ...` (проверено на LibreOffice 26.8.3 Windows; `soffice_path()` берёт `PDFTOALL_SOFFICE`, PATH или стандартные пути Windows, временный профиль создаётся/чистится в `convert_with_libreoffice`). Подробности: `docs/libreoffice.md`.
- **Stirling-PDF:** `Stirling-PDF-server.jar` 3.6.2 требует Java 25 (class file version 69; JRE 21 падает с
  `UnsupportedClassVersionError`). Запуск: `java25 -Xmx1024m -jar Stirling-PDF-server.jar --server.port=8080`,
  health `/api/v1/info/status`; конвертация PDF→Word: `POST /api/v1/convert/pdf/word` multipart с `fileInput` и
  обязательным `outputFormat=docx` (без него HTTP 400); результат — DOCX (может содержать таблицы, картинок/OCR
  в этом режиме нет). `run_public_benchmark.py` шлёт запрос вручную через `urllib` на `STIRLING_URL`.
- **OCR engine pack:** `packaging/build_engine_pack.py` (запускать из dev venv с `.[api,docling,marker]` и
  скачанными моделями; embeddable Python 3.12.10 SHA-256 `4acbed6d…`; на Windows ZIP через PowerShell
  `.NET ZipFile::CreateFromDirectory(..., Fastest)` (~154 с); fallback `tar.exe -a -cf` / Python `zipfile`).
  `pluggy` — runtime-зависимость docling, не исключать как dev-пакет
  (`tests/test_engine_pack.py`). Pack запускается `pack\python\python.exe -m pdftoall serve` с
  `HF_HOME=pack\models\huggingface`, `EASYOCR_MODULE_PATH=pack\models\easyocr`, `HF_HUB_OFFLINE=1`,
  `TRANSFORMERS_OFFLINE=1`; marker/docling работают офлайн. Rust install: `curl.exe` + `tar.exe` (встроены в
  Windows 10/11), staging `.installing`, атомарная замена `pack`, `restart_backend`; `ENGINE_PACK_URL` —
  константа на asset v0.1.26 (версия 1.0.4; переопределяется `PDFTOALL_ENGINE_PACK_URL`). Без пакета установщик остаётся
  ~48 МБ; при `native` на скане DOCX будет из картинок, при `auto` — ошибка `no OCR engine is installed`; после
  установки пакета `auto` выбирает docling/marker. **NSIS uninstaller** с v0.1.20 вызывает
  `NSIS_HOOK_PREUNINSTALL` (`desktop/src-tauri/installer-hooks.nsh`) и делает `RMDir /r "$LOCALAPPDATA\PdfToAll\engines"`;
  в UI при установленном пакете кнопка меняется на «Удалить движки OCR (освободить ~2 ГБ)» → `remove_engine_pack`
  (останавливает backend, удаляет `pack`/zip/staging, перезапускает native sidecar).
- **Engine pack ZIP и GitHub Release:** лимит GitHub на один asset — 2 ГиБ (2 147 483 648 Б);
  свежий HF-кэш на Windows runner без symlink-поддержки раздувается в ~3 раза (`blobs/` + копии в
  `snapshots/`, 1,8 ГБ вместо 0,6 ГБ) → `compact_hf_cache()` в `warm_engine_pack_models.py` удаляет `blobs/`;
  EasyOCR-кэш должен явно содержать все 4 файла (`craft_mlt_25k`, `cyrillic_g2`, `english_g2`, `latin_g2`),
  иначе офлайн docling на ru/fr/es пытается скачать модель; вывод EasyOCR progress bar требует UTF-8
  (`sys.stdout.reconfigure` + `PYTHONIOENCODING=utf-8` в workflow); `gh release upload` в PowerShell не валит
  шаг сам по себе — проверять `$LASTEXITCODE` и размер ассета в релизе; локальная загрузка 1,8 ГБ через этот
  VPN идёт ~0,2–0,4 МБ/с (часы), поэтому сборка/загрузка pack — только через workflow `engine-pack.yml`
  (GitHub runner скачивает и загружает за минуты).
- **Первый запуск desktop на чистом ПК:** PyInstaller sidecar распаковывается 2–4 с (на медленном HDD/AV
  дольше); до v0.1.22 UI сразу писал «API недоступен» и показывал error-тост, хотя через пару секунд API
  поднимался. С v0.1.23 `checkHealth` держит `api-checking` «Запускаем локальный API…» 25 с (и
  «Перезапускаем…» 15 с после install/remove pack) с retry 0.5 с; после grace показывает ошибку из
  `backend_status` + путь `%LOCALAPPDATA%\PdfToAll\logs\api.log` (`api-server.log` — stdout/stderr sidecar).
  Если API всё же не поднялся: проверить `pdftoall-api.exe` на месте (Defender/AV), порт 8765
  (`Get-NetTCPConnection`), запустить sidecar вручную; диагностические команды — в `desktop/README.md`.
- **DOCX: с v0.1.22 по умолчанию абсолютная вёрстка (layout), flow остался опцией.** `render/docx.py`
  диспетчеризует `layout` (default) в `render/docx_layout.py` и `flow` в `_render_flow_docx`. VML-текстовые
  поля (`w:txbxContent`) реально работают в Word/LibreOffice (проверено рендером LibreOffice 26.8.3,
  сравнением с PDF и 20.12.2026 — открытием DOCX в Microsoft Word 16: `docs/layout_fidelity.md`);
  плавающие таблицы `w:tblpPr` и `wp:anchor`-картинки рендерятся на местах; фоновый векторный слой
  (`Page.background`) даёт линии форм/плашек. **Word-фиксы 20.12.2026:** `tblpX` сдвинут на
  `first_cell_left_margin + 0.6pt` (Word позиционирует по краю содержимого первой ячейки); native-таблицы
  исключены из `Page.background` (не дублируют рамки; линии форм вне таблиц остаются); маркер ●
  ZapfDingbats рисуется VML `v:oval` по `Block.marker_bbox`/`marker_body_bbox`, текст переносится на
  `marker_body_bbox[0]`, `layout-preview.js` рисует `v:oval`. **Word-фиксы 20.12.2026 (вечер):** пробелы
  `max(0.8pt,0.16em)` и разрывы строк `max(8pt,1.25×кегля)`, группировка абзацев только при вертикальном
  продолжении и горизонтальном пересечении (колонки/колонтитулы не склеиваются), justify с первой строкой-
  отступом, тонкие filled-rect (`linewidth=0`) как границы таблиц, `(cid:127)`→`•`/`(cid:127)`, `∗`→`*`,
  алиасы (`SegoeUI`→`Segoe UI`, `SFTT1000`→Arial, `BdIt` курсив, `NimbusRom`→TNR, condensed→Arial Narrow),
  трекинг `w:spacing` по ширине строки через TTF-метрики Word (`_measure_line_width`/`_fit_line_spacing`,
  для неизвестного символа оценка 0.5em), повёрнутые строки (`_char_rotation`, `_rotated_lines_from_chars`)
  → PNG по bbox (`_region_image`) и исключение перекрытых блоков docling/marker; `*Equal contribution` не
  список без пробела. Остаётся: шрифты docling/marker на сканах оцениваются (Arial); повёрнутый текст —
  картинка, не редактируемый текст; точное совпадение шрифтов PDF без установленного шрифта невозможно
  (Nimbus/Helvetica Neue → TNR/Arial); для pixel-faithful можно `--libreoffice`; тёмная тема Word
  инвертирует экранные цвета (Вид → Переключение режима).
- **VML-текстовые поля и таблицы в DOCX — грабли:**
  - `d.element.xml` в тестах содержит `<w:txbxContent>`, а не `<v:txbxContent>`; цвет запуска —
    `<w:color w:val="FFFFFF"/>`, цвет границы таблицы — атрибут `w:color="94A3B8"` на `w:top/left/...`.
  - Текст в VML-поле не попадает в `python-docx` `Document.paragraphs`; проверять через итерацию `w:t`
    по `document.body`. В layout-режиме картинки — `wp:anchor` (не `inline_shapes`).
  - `Normal.paragraph_format.line_spacing = Pt(1)` наследуется ячейками таблиц и обрезает их текст до 1pt;
    в layout-режиме `Normal` остаётся обычным (single), а line-spacing 1pt задаётся только anchor-абзацу
    страницы; в таблицах `lineRule=auto`/normal.
  - Пустые/невалидные bbox и текст с `\x00` отфильтровываются; `clean_document` чистит и `Block.lines`/
    `TextRun`/`TableCell`.
  - `w:tblpPr` с `tblOverlap="overlap"` нужен для плавающих таблиц; для таблиц не-native при наличии
    `Page.background` границы `nil`, иначе двойные линии поверх оригинального фонового слоя.
  - Ширина VML-поля для native-строк намеренно широкая (`max(page_width - x +12, natural*1.18+12)`), а
    разрывы строк — отдельные `w:p` с `w:space_before`/`lineRule=exact`; для justify задаётся `w:jc=both`
    и `w:ind right` до `line.x1+0.4pt`.
  - Для OCR-блоков без `lines` `estimate_font_size` считает высоту `(lines-1)*1.15*fs + 0.89*fs` и ширину
    с запасом 6% (иначе Arial шире Times и добавляет лишнюю строку/наложение); ширина поля тоже +6%. Для
    цифровых PDF блоки docling/marker обогащаются строками/шрифтами из текстового слоя pdfplumber
    (`attach_page_decorations`), поэтому оценка нужна только сканам.
  - `docx-preview` «схлопывает» VML-поля в поток, а `w:tblpPr` ставит в начало страницы → в `app.js` сначала
    вызывается `tryRenderLayoutDocx` из `desktop/web/layout-preview.js`; fallback на docx-preview только если
    в `document.xml` нет `w:pict|w:tblpPr|wp:anchor`.
  - Vue/локальный предпросмотр layout-DOCX проверен в Edge headless (`preview_layout_test.py`), не в самом
    Tauri WebView2 (Tauri-окно проверялось ранее для v0.1.21 без layout-режима).
- **Фоновая векторная графика:** `_extract_page_decorations` рисует `page.lines/rects/curves` через PIL
  на прозрачном RGBA 200 dpi, пропуская bbox растровых картинок и vector-графики; для native таблицы **не**
  пропускаются (линии/заливки таблиц дублируются фоновым слоем и таблицей — визуально совпадает). Для
  docling/marker границы таблиц из фона + `nil` в таблице. Координаты shapes — top-left pdfplumber ×
  scale; для повёрнутого текста отдельной логики нет.
- **Сломанный PDF-импорт LibreOffice не падает, а пишет валидный .docx на 5 КБ** с текстом
  `"This PDF file is encrypted and can't be opened."` Поэтому есть `validate_libreoffice_output()`.
  Апостроф в XML приходит как `&apos;` — маркер ищется по префиксу `encrypted and can`.
- **PyInstaller: без `--collect-all` для `pptx`/`docx`/`pdfminer` бинарник собирается, но падает
  на первой конвертации** (нет шаблонов презентации и cmap-ов). Смоук-тест после сборки обязателен.
- **PyInstaller в venv с установленными docling/marker затягивает torch, transformers, scipy, sklearn, pandas**
  (PyInstaller анализирует импорты опциональных движков) — сборка Windows шла >10 минут и раздувалась на гигабайты.
  Для сборки нужна отдельная чистая venv только с `pip install -e . pyinstaller`; на этой машине это
  `C:\Users\vkust\.venvs\pdftoall-build` (0,09 ГБ). Оба скрипта сборки теперь падают с понятной ошибкой, если
  в окружении есть `torch`/`docling`/`marker`/`transformers`.
- **nfpm строгий:** неизвестный ключ (`keywords` в корне) валит сборку с `field ... not found`.
- **rpm-payload использует абсолютные пути:** `rpm2cpio | cpio -idm` пишет в `/`. Только с
  `--no-absolute-filenames` и в пустом каталоге.
- **Тег и версия:** релизный workflow падает, если тег без `v` (например `0.1.1`) ≠ `pdftoall.__version__`.
  Меняешь версию — меняй в `pyproject.toml`, `src/pdftoall/__init__.py` и `packaging/pdftoall.1` (одно место лучше
  сделать позже).
- **Не чейнить `git commit` отдельной строкой после проверок:** упавший линт всё равно закоммитит.
  Проверки должны быть одним `&&`-конвейером до коммита.
- **docling и marker в одном venv конфликтуют через `huggingface-hub`** (дефект 10). Рабочий набор на 17.12.2026:
  docling 2.159.1, marker-pdf 2.2.1, surya-ocr 0.24.1, transformers 5.17.0, huggingface-hub 1.33.0, torch 2.15.0 —
  `pip check` чистый, оба движка запускались. Пин `transformers>=4.45,<5.18` уже в extra `docling`; после ручной
  переустановки зависимостей прогоняйте `pip check` и оба движка.
- **docling и marker по-разному отдают геометрию.** docling `prov[0].bbox` — bottom-left origin (`t > b`), нужен
  переворот по высоте страницы; `TableCell.bbox` — top-left, его не используем. marker JSONRenderer отдаёт bbox
  уже top-left, но его страница `[0,0,596,842]` чуть отличается от реальных 595.28×841.89 — масштабируем по
  реальным размерам из pdfplumber. У marker `ListGroup` не имеет дочерних блоков: html `<p>● ... ● ...</p>`,
  пункты делим по маркерам и делим bbox.
- **marker: `renderer` принимает только полный путь класса** (`"marker.renderers.json.JSONRenderer"`); `"json"`
  даёт `ValueError`, а MarkdownOutput теряет bbox. Таблицы marker в JSON — HTML (`colspan` возможен, первая таблица
  тестового PDF склеивает `Q1 Q2` и добавляет пустую колонку); парсим HTML своим `HTMLParser`, не Markdown.
- **docling OCR:** родной RapidOCR — китайско-английский (`lang=['ch']`), кириллицу не читает; `EasyOcrOptions(
  lang=["ru","en"])` даёт заметно лучший русский текст, поэтому EasyOCR в extra `docling`; модели (~94 МБ) качаются
  в `~/.EasyOCR` при первом OCR-запуске. RapidOCR-фолбэк требует `lang=["cyrillic"], backend="torch"`.
- **OCR-языки docling/EasyOCR:** дефолт `PDFTOALL_OCR_LANG=ru,en`; для французского/испанского нужны `fr,en`/`es,en`
  (модель `latin_g2.pth` ~15 МБ скачивается в `~/.EasyOCR/model` при первом запуске), иначе docling теряет
  диакритику (fr F1 0.796 против 0.953). `run_public_benchmark.py` экспортирует `ocr_lang` из манифеста на время
  парса документа; marker (Surya/Indra) читает en/ru/fr/es без настройки языка. `benchmarks/ocr_corpus.json` и
  `benchmarks/public_corpus.json` используют общий каталог `benchmarks/public_corpus/` (в `.gitignore`).
- **Камерные/грязные сканы:** `benchmarks/dirty_corpus.json` (UDHR en/ru/fr/es, по 1 стр.) + поле `degrade` в
  `fetch_public_corpus.py::_rasterize_pages` (`dpi`, `skew` через `Image.BICUBIC`, `perspective` через
  `Image.Transform.QUAD` с подтянутыми верхними углами, `shadow`/`shadow_angle` через повёрнутый
  `Image.linear_gradient` + multiply, `blur` `GaussianBlur`, `noise` `Image.effect_noise`+`ImageChops.add(offset=-128)`,
  `jpeg_quality` сохранением JPEG). На грязных сканах marker устойчив (avg F1 0.992: en 1.000, ru 0.987, fr 0.981,
  es 1.000), docling EasyOCR ломается на наклоне/низком dpi/французском (fr 0.000, ru 0.227, en 0.877, es 0.981);
  на «камерных» сканах (`benchmarks/camera_corpus.json`) marker avg F1 0.991, docling 0.705 (ru 0.135, fr 0.715).
  Тест генерации проверяет, что PDF получается `scanned=True`, 0 символов и 1 картинка.
- **Пайплайн docling с EasyOCR работает и на цифровых PDF** (~38 с на 3 страницы против ~27 с по умолчанию);
  всё равно включать OCR по умолчанию (`do_ocr=True`) полезно для смешанных документов.
- **`resolve_engine("auto")`** использует `detect()`: простой цифровой PDF — `unidoc` при установленном
  пакете/бинарнике, иначе `native` без загрузки моделей; доминирующая merged-форма
  (`dominant_merged_table`) — всегда `native`; цифровой с `multi_column=True` (`columns>=2`) — `docling`
  (fallback `marker`, затем `unidoc`, затем `native`); скан — `marker` (fallback `unidoc`, затем `docling`;
  если нет ни одного OCR-движка — `EngineError`, а не пустой файл). `auto` только проверяет
  `available_engines()` и ничего не скачивает; retry при ошибке парса нет. Изображения `auto`:
  `marker`→`unidoc`→`docling`→`EngineError` (`unidoc` получает исходный файл, остальные — временный PDF).
  `columns` считается
  `_detect_column_count()` по вертикальным разрывам occupancy-профиля (100 бинов по 1% ширины; порог 25% пика;
  серии <3 бинов, <5 слов или <30% самой большой колонки отбрасываются; max по страницам). Старая эвристика по
  разрывам в строках (≥4% ширины, ≥60% строк) не видела реальные двухколоночные arXiv-статьи (`1512.03385` и
  `1810.04805`) из-за рисунков на всю ширину и узкого gutter (~3.7%) — `columns=1`. Тесты — `two_column_pdf`,
  `three_column_pdf`, `two_column_spanning_pdf` (полноширинный заголовок/подпись поверх двух колонок) в
  `conftest.py`; на синтетическом корпусе 7/7 ожидаемых `auto_choice`, на публичном корпусе 7/7 (см. ниже).
- **Изображения:** pdfplumber тащит `pypdfium2` и `Pillow` как свои зависимости, они уже есть в чистой build-venv;
  `page.crop((x0,top,x1,bottom)).to_image(resolution=...).original` даёт PIL-картинку (PNG в `ImageAsset`).
  Разрешение считается из `srcsize` и ограничено 72–200 dpi; совсем мелкие (<8pt) пропускаются; полноcтраничное
  изображение при наличии ≥40 символов текста пропускается (фон скана/водяной знак). DOCX `add_picture` не любит
  картинки шире контента (6.5×9 in), поэтому масштабируем в 468×648pt. В PPTX `shape_type == MSO_SHAPE_TYPE.PICTURE`
  (не сравнивать с shape по индексу: при `doc.title` добавляется cover-слайд). Docling отдаёт картинки только с
  `opts.generate_picture_images=True, opts.images_scale=1.0` через `item.get_image(dl_doc)`; marker JSON картинки
  не отдаёт.
- **Векторная графика:** `_extract_vector_graphics` в `ingest.py` работает только в native. Слияние bbox с
  `VECTOR_PAD=24` (порог для соседних объектов, а не удвоенный); отбрасываются фоны ≥85% страницы, длинные
  правила ≥75% ширины/высоты, объекты внутри таблиц и растровых картинок, кластеры без rect/curve (формы IRS W-9
  из одних линий не превращаются в картинки), текстоёмкие рамки (<4 rect/curve при <12 объектах). Подписи внутри
  bbox графики удаляются из текста после извлечения. На публичном корпусе native теперь находит 1 фигуру BERT
  (стр. 3/5/15), 2 фигуры ResNet (стр. 2 и 4; три соседние колонки стр. 4 склеиваются в одну картинку) и 0 на
  Attention/IRS/UDHR; мелкие «растровые» картинки BERT (14 на стр. 3 и 24 на стр. 15) — это штатные `page.images`,
  они были и раньше (на срезе 4 страниц видно 14). DOCX/PPTX-рендеры уже умеют `Block(kind="image")`; новых
  полей модели не потребовалось.
- **Корпус бенчмарка:** `benchmarks/build_corpus.py` требует Edge (кириллический PDF печатается из HTML, сканы
  растрируются pypdfium2 + Pillow); в `benchmarks/corpus/` лежат готовые PDF + `ground_truth.json`. Пересборка
  корпуса перезаписывает PDF; после правок корпуса перезапускайте `run_benchmark.py` (docling ~90 с, marker ~19 с,
  время на CPU зависит от машины). `run_benchmark.py` выводит `auto_choice` из реального `resolve_engine("auto")`,
  так что отчёт сразу показывает, согласован ли `auto` с метриками.
- **API-задания процесс-локальные:** `JobManager` хранит статусы в памяти одного процесса; uvicorn запускать без
  `--workers` > 1, рестарт теряет задания. Отмена кооперативная: проверяется между стадиями parse/render и между
  файлами; длинный вызов docling/marker внутри одной стадии не прерывается посреди инференса.
- **Temp-папку `/convert` нельзя удалять до отправки ответа:** `FileResponse` стримит файл, поэтому cleanup только
  через `BackgroundTasks` (или `finally` при исключении до ответа). `TestClient` проверяет, что после запроса
  каталогов `pdftoall-*` не осталось.
- **`/jobs` и `/convert` валидируют форматы до парсинга**; `convert()` бросает `ValueError` на пустой список/неизвестный
  формат до открытия PDF; отмена из `progress`-колбэка бросает `ConversionCancelled` и не маскируется под `EngineError`.
- **Фикстуры PDF с настоящим русским текстом нельзя делать через reportlab с TTF-шрифтом:** его сабсет отдаёт
  `\x00` вместо букв. После исправления дефекта 3 такой файл больше не роняет рендереры (есть регрессионный тест
  `cyrillic_ttf_pdf`), но кириллицы в нём нет. Реалистичный PDF с кириллицей печатайте из HTML:
  `msedge --headless --print-to-pdf=out.pdf file:///C:/path/page.html`. Скан без текстового слоя получается, если
  отрисовать страницу через pypdfium2 и положить картинку в новый PDF.
- **PowerShell 5.1:** `команда | Select-Object -First 1` обрывает процесс, и `$LASTEXITCODE` становится `-1`;
  `*>` пишет файл в UTF-16; при перенаправлении в файл stdout буферизуется и в логе оказывается после stderr;
  кириллица в консоли портится. Отчёты пишите из Python в файл в UTF-8 и читайте файл.
- **Rust на Windows без admin:** `winget install Rustlang.Rustup --scope user` даёт «No applicable installer»;
  сработал `rustup-init.exe` с `https://win.rustup.rs/x86_64` с
  `-y --default-toolchain stable-x86_64-pc-windows-gnu --profile minimal --no-modify-path`. MSVC Build Tools нет
  (и они требуют admin); GNU-тулчейну нужен MinGW `dlltool.exe`/`ld.exe` — поставили `BrechtSanders.WinLibs.
  POSIX.UCRT` (`winget --scope user`), путь `%LOCALAPPDATA%\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.
  UCRT_Microsoft.Winget.Source_8wekyb3d8bbwe\mingw64\bin`; его надо добавлять в PATH перед `cargo`/`tauri build`.
  Без MinGW ошибка `error calling dlltool.exe: program not found` на `parking_lot_core`.
- **Tauri CLI 2.13.1 ставится вне репо:** `npm install --prefix %USERPROFILE%\.cache\pdftoall-tauri-cli @tauri-apps/cli@2.13.1`;
  команда `...\node_modules\.bin\tauri.cmd`. Сам Rust-проект собирается через `cargo build` или `tauri build`;
  `tauri-build` требует `icons/icon.ico` (иначе падает «required for generating a Windows Resource file»).
  GNU-линковка Tauri даёт предупреждение `ld.exe: .rsrc merge failure: multiple non-default manifests` — оно
  безвредно, exe собирается и запускается.
- **Tauri фронтенд статический:** `frontendDist: "../web"`, без Vite/React; `app.withGlobalTauri: true` даёт
  `window.__TAURI__.core.invoke`; `dragDropEnabled: false`, чтобы WebView2 отдавал HTML5 drag&drop в JS.
  CORS локального API разрешает `http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost` и
  `localhost/127.0.0.1`; без этого fetch из окна блокируется. Вендорные pdf.js/docx-preview/JSZip/SheetJS/fflate
  лежат в `desktop/web/vendor/` (офлайн); docx-preview UMD требует глобальный `JSZip` до себя. У docx-preview
  страница шире панели — после `renderAsync` масштабируем `section.docx` через `style.zoom` по ширине контейнера.
- **Проверка WebView2:** `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9223` при запуске exe
  открывает CDP (`/json`), удобно проверять реальное окно тем же Node-скриптом, что и Edge headless. Для Edge
  headless сценарий: API на 8765 + `http.server` на 8766, CDP `DOM.setFileInputFiles` на `#file-input`,
  клик `#btn-start`, ожидание `#result-tabs .tab-btn`; `Page.captureScreenshot` кладёт скриншоты. NSIS-установщик
  собирается `tauri build --bundles nsis`, требует загрузки NSIS/nsis-tauri-utils (сеть).
- **`pdftoall serve` в замороженном exe требует API-deps в сборке:** build-скрипты ставятся из `.[api]`, а
  PyInstaller получает `--collect-all fastapi --collect-all starlette --collect-all uvicorn --collect-all pydantic`
  и `--hidden-import pdftoall.api` (иначе `uvicorn.run(app)` падает на импортах). Оба build-скрипта проверяют
  `serve --port 18765` → `/health`; Windows zip 0.1.5 вырос с ~38 до 44,8 МБ и содержит `THIRD_PARTY_LICENSES.txt`.
- **Лицензии в пакетах:** `packaging/collect_licenses.py` сканирует все установленные distributions и пишет
  `THIRD_PARTY_LICENSES.txt`; запускать в ЧИСТОЙ build-venv (в dev-venv с docling/marker/torch файл раздувается
  до ~1 МБ лишних пакетов). Скрипты сборки кладут `LICENSE` и `THIRD_PARTY_LICENSES.txt` в `dist/pdftoall/`
  (Windows zip), а nfpm-шаблон — в `/usr/share/doc/pdftoall/` (deb/rpm). В чистом build-env 0.1.5 файл 262 КБ.
- **Версия:** `python packaging/version.py --check [--tag 0.1.5]` проверяет канонический `__version__`,
  `dynamic=["version"]` в pyproject, отсутствие `version` в `tauri.conf.json`/`package.json`/manpage и совпадение
  `Cargo.toml`; `--write` обновляет только `Cargo.toml`. `package-lock.json` без корневой версии (npm
  `--package-lock-only` после удаления `version` из package.json). Новые версии: править `__init__.py`, затем
  `version.py --write`, README-артефакты и тег.
- **MSI:** `tauri build --bundles nsis,msi` скачивает WiX 3.14 в `%LOCALAPPDATA%\tauri\WixTools314` (сеть);
  локально GNU собрал NSIS 4,99 MiB и MSI 6,92 MiB; CI upload-artifact забирает `bundle/nsis/*.exe` и
  `bundle/msi/*.msi`. `desktop/package.json` build = `tauri build --bundles nsis,msi`.
- **upload-artifact с двумя каталогами сохраняет подпапки:** после добавления MSI артефакт `desktop-package`
  получил `nsis/...exe` и `msi/...msi`; `download-artifact merge-multiple` разложил подпапки, и `sha256sum *`
  в publish упал. Перед upload desktop job копирует установщики в плоскую `desktop-installers/`, артефакт — `desktop-installers/*`.
  При падении publish до релиза тег `v0.1.5` был переставлен на исправленный коммит (release не успел создаться).
- **Tauri-оболочка и sidecar:** `bundle.externalBin: ["binaries/pdftoall-api"]` ожидает файл
  `desktop/src-tauri/binaries/pdftoall-api-<rust-host-triple>.exe` (GNU локально — `x86_64-pc-windows-gnu`,
  CI MSVC — `x86_64-pc-windows-msvc`), сборка — `packaging/build-sidecar.ps1 -Triple ...`; в `target/debug`
  Tauri копирует его как `pdftoall-api.exe` рядом с exe. `main.rs`: при старте, если TCP 127.0.0.1:8765 не
  слушается, запускает `pdftoall-api.exe serve --host 127.0.0.1 --port 8765` с `CREATE_NO_WINDOW`; при выходе
  (`RunEvent::Exit`) обязателен `taskkill /PID <pid> /T /F` — `child.kill()` убивает только bootloader
  PyInstaller `--onefile`, Python-потомок остаётся держать порт. Фронтенд при оффлайн-API повторяет `/health`
  через 1.2 с, чтобы дождаться распаковки sidecar.
- **Кириллица в OCR:** у docling язык задают кодом `cyrillic` или `iso:ru`, а не `ru`; у `RapidOcrOptions` нужен
  бэкенд `torch`. Подробности — в разделе «Движки: что показал запуск».

## Как работать в этом репозитории

```bash
python3.12 -m venv .venv && . .venv/bin/activate    # на Debian/Ubuntu нужен python3.12-venv
pip install -e ".[dev,api]"
python -m pytest -q            # 104 теста: 103 проходят, 1 skip без LibreOffice/soffice; ~13 с
python -m ruff check src tests packaging benchmarks
python packaging/version.py --check  # единый источник версии

# нейродвижки: ~1,4 ГБ зависимостей + ~0,6 ГБ моделей HF + ~0,1 ГБ моделей EasyOCR
pip install -e ".[docling,marker]" "transformers>=4.45,<5.18"

# сборка пакетов (нужны pyinstaller, nfpm, binutils)
bash packaging/build-linux.sh 0.1.1
```

На Windows venv лежит вне репозитория, команды те же; для сборки нужна отдельная чистая venv (см. ниже), потому
что PyInstaller из dev-venv с docling/marker затягивает torch:

```powershell
$py = "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe"
& $py -m pytest
& $py -m ruff check src tests
& "$env:USERPROFILE\.venvs\pdftoall\Scripts\pdftoall.exe" convert samples\quarterly-review.pdf -o out
```

Конвенции: тест обязан открыть результат и проверить содержимое; комментарии объясняют «почему», а не
«что»; в README/docs — русский как основной, `README.en.md` — английский дубль.

## Окружение на Windows-машине (собрано 17.12.2026)

Машина: Windows 11 Pro, 20 логических CPU, 15,7 ГБ RAM, без прав администратора. Есть NVIDIA RTX 3060 Laptop,
но в venv стоит torch только для CPU (`2.15.0+cpu`), поэтому все замеры выше получены на процессоре. PyPI из этой
сети открывается только через VPN.

- Python 3.12.10 — `winget install -e --id Python.Python.3.12 --scope user`; лежит в
  `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`.
- venv — `C:\Users\vkust\.venvs\pdftoall`, 1,66 ГБ. **Намеренно вне папки Yandex.Disk:** репозиторий синхронизируется
  с облаком, и тысячи файлов venv ушли бы в синхронизацию. То же касается `node_modules` и `target/` для Tauri:
  держите их вне папки репозитория или исключите из синхронизации.
- Отдельная чистая venv для сборки — `C:\Users\vkust\.venvs\pdftoall-build` (0,09 ГБ, только runtime + pyinstaller,
  без torch/docling/marker). Собирать из `pdftoall` нельзя: PyInstaller затянет нейросетевые пакеты (см. грабли).
- В venv стоят `pip install -e ".[dev,api,docling,marker]"`, `easyocr` 1.7.2, `pyinstaller` и закреплён
  `transformers<5.18` (фактически 5.17.0). Модели docling и marker лежат в `C:\Users\vkust\.cache\huggingface`
  (0,60 ГБ), модели EasyOCR — в `C:\Users\vkust\.EasyOCR` (0,09 ГБ, скачались при первом OCR-запуске).
- Ставьте с `pip install --no-cache-dir`: место на диске C: в дефиците (после установки свободно порядка 10–12 ГБ),
  а кэш pip удваивает расход.
- Чтобы ускорить движки на видеокарте, нужен torch с CUDA с download.pytorch.org — он занимает несколько гигабайт,
  так что сначала проверьте свободное место. Пока не ставили.
- Rust 1.100.1 `x86_64-pc-windows-gnu` установлен из `rustup-init.exe` (см. грабли); WinLibs 16.2.0 POSIX/UCRT —
  `winget install -e --id BrechtSanders.WinLibs.POSIX.UCRT --scope user`, MinGW в
  `%LOCALAPPDATA%\Microsoft\WinGet\Packages\BrechtSanders.WinLibs.POSIX.UCRT_...\mingw64\bin`. Node v26.14.0,
  npm 11.21.3. Tauri CLI 2.13.1 — вне репо в `C:\Users\vkust\.cache\pdftoall-tauri-cli`.
- Cargo target вне папки репо: использовался `CARGO_TARGET_DIR=C:\Users\vkust\AppData\Local\Temp\opencode\tauri-release-target-015`
  (release ~1,2 ГБ, debug ~2,7 ГБ); после релиза 0.1.5 каталоги удалить/пересоздать. Команды из `desktop/`:
  `PATH=~/.cargo/bin;<mingw64>\bin;...`, `tauri.cmd build --bundles nsis,msi` → установщики в
  `...\release\bundle\{nsis,msi}\`. Для быстрой проверки: `tauri.cmd build --debug --no-bundle`.
- Rust для Tauri: MSVC Build Tools/Visual Studio на машине нет; GNU-тулчейн + WinLibs работает.
- LibreOffice 26.8.3 для проверки моста/вёрстки: MSI `LibreOffice_26.8.3_Win_x86-64.msi` (SHA-256
  `0e6918c273eabbdbbd800ee0dacbbf130a14c13c2e4cec861b06dd59e015bf94`) скачивался с зеркала и распаковывался без
  admin через `msiexec /a ... TARGETDIR=%TEMP%\opencode\lo-extract` (~1,6 ГБ; в репозиторий не входит). Для
  визуальной проверки layout-DOCX 19.12.2026 (DOCX→PDF через `soffice.com --headless --convert-to pdf`) этот
  каталог использовался и затем удалён для экономии места; при необходимости пересобрать/распаковать заново.
  Обычный установщик в `Program Files` подхватится автоматически (`soffice_path()`), `unoconvert`/unoserver на
  этой машине не ставились — проверен прямой CLI fallback.
- Stirling-PDF 3.6.2 / Temurin JRE 21 и 25 лежат в `%TEMP%\opencode\stirling` (`Stirling-PDF-server.jar`,
  `jre25`, `jre21`; в репозиторий не входят, Java-процесс после теста остановлен). JRE 21 недостаточно —
  нужен Java 25; запуск: `java25 -Xmx1024m -jar Stirling-PDF-server.jar --server.port=8080` из `run/`;
  для бенчмарка `STIRLING_URL=http://127.0.0.1:8080`.
- Инсталляторы v0.1.15 для проверки лежат в `%TEMP%\opencode`: `PdfToAll_0.1.15_x64-setup.exe` (NSIS),
  `PdfToAll_0.1.15_x64_en-US.msi`, распакованный `pdftoall-msi-extract`; после проверки NSIS удалён из
  `%LOCALAPPDATA%\PdfToAll`, Java-процесс Stirling остановлен. Каталоги `lo-extract` и `stirling` позже удалены
  для экономии места (при необходимости пересобрать/скачать заново).
- OCR engine pack: v1.0.0 приложен к GitHub release v0.1.19, v1.0.1 — к v0.1.21, v1.0.2 — к v0.1.22,
  v1.0.3 — к v0.1.25, v1.0.4 — к v0.1.26, v1.0.5 — к v0.1.27, v1.0.6 — к v0.1.28, v1.0.7 — к v0.1.29,
  v1.0.8 — к v0.1.31 (всем .sha256 тоже; v1.0.8: 1 812 066 411 Б, SHA-256 `258ebdb0…`, workflow
  `engine-pack.yml` `51166797319`; внутри `VERSION=1.0.8`, `pdftoall.__version__="0.1.31"` и
  `render/markdown.py`). На этой машине установлен v0.1.31 и **engine pack 1.0.8**
  (`%LOCALAPPDATA%\PdfToAll\engines\pack`, `VERSION=1.0.8`; поставлен вручную из проверенного zip, т.к.
  встроенная распаковка не прошла из-за нехватки места; временный zip удалён; свободно ~5.7 ГБ на C:);
  процессы закрыты, порт 8765 свободен; убрать всё — `& "$env:LOCALAPPDATA\PdfToAll\uninstall.exe" /S`.
  Старые временные артефакты и `_MEI*` удалены для экономии места.
- DeskDive 0.4.1: `C:\Users\vkust\AppData\Local\DeskDive\bin\deskdive.exe` (добавлен в user PATH),
  `deskdive doctor --json` → `status=ok` (DISPLAY1 1920×1080 120 DPI), MCP-сервер `deskdive` прописан в
  `C:\Users\vkust\.config\opencode\opencode.json` (`mcp.servers.deskdive`, тип local) без изменения
  провайдеров/моделей/ключей; скилл скопирован в `~/.config/opencode/skills/deskdive/SKILL.md`.
- Word-аудит (20.12.2026): скрипты и результаты в `%TEMP%\opencode\visual-check` (`word_export.ps1` —
  невидимый Word COM `ExportAsFixedFormat` в PDF; `compare_pdfs.py` — pdfium-рендер 990 px и diff;
  `audit_convert.py`, `run_word_audit.py`; `audit\` — docx/PDF/срезы/композиты). В репозиторий не входят.
- Сборку Python-exe запускайте из чистой venv `pdftoall-build` и с выводом вне папки репозитория:
  `powershell -File packaging\build-windows.ps1 -Version 0.1.4 -OutputRoot "$env:TEMP\pdftoall-build"`
  (на GitHub Actions используется `pwsh`; локально скрипт проверен и в Windows PowerShell 5.1). Смоук-тест —
  обязательно `convert`, а не только `--version`.
- Полезные переменные окружения: `HF_HUB_DISABLE_SYMLINKS_WARNING=1` (Windows без режима разработчика заваливает
  лог предупреждениями), `HF_HUB_OFFLINE=1` (модели уже скачаны), `PYTHONIOENCODING=utf-8` (отчёты с кириллицей),
  `PDFTOALL_OCR_LANG=ru,en` (языки EasyOCR для docling, по умолчанию `ru,en`).

## Приоритеты (пересмотрено 17.12.2026, после исправления дефектов 1–6 и 8)

1. **[сделано]** Дефекты 1–6, 8 и смоук-тест сборки (9) исправлены и покрыты тестами. Версия `0.1.1` поднята в
   `pyproject.toml`, `src/pdftoall/__init__.py` и `packaging/pdftoall.1`; тег `v0.1.1` опубликован, release workflow
   зелёный (Linux-пакеты собрались в CI, Windows zip проверен локально и в CI). Следующий приоритет — адаптеры.
2. **[сделано]** Адаптеры docling и marker доведены: геометрия (переворот Y у docling, масштаб к реальным размерам),
   уровни заголовков из `item.level`, списки (`Block.marker`, `item.marker`/`enumerated`, разбиение marker
   `ListGroup`), таблицы (docling `data.grid`; marker HTML-таблицы из `JSONRenderer` вместо строк Markdown);
   OCR docling через EasyOCR `ru,en` (переменная `PDFTOALL_OCR_LANG`; fallback RapidOCR `cyrillic`/`torch`);
   `transformers>=4.45,<5.18` и `easyocr>=1.7` закреплены в `pyproject.toml`; ошибки движков заворачиваются в
   `EngineError`; добавлен `--engine auto` по `detect()` (`resolve_engine`). Покрыто `tests/test_engines.py`.
   Версия 0.1.2 опубликована тегом `v0.1.2`, release workflow зелёный.
3. **[сделано]** API и CLI под оболочку: очистка temp и threadpool в API, `/jobs` с прогрессом/отменой/zip,
   `JobManager` в `jobs.py`, пакетный CLI с каталогами/`--progress`/continue-on-error, `convert(progress, cancel)`.
   Покрыто `tests/test_jobs.py`, `tests/test_cli_batch.py`, `tests/test_api.py`. Версия 0.1.3 опубликована тегом
   `v0.1.3`, release workflow зелёный.
4. **[сделано]** Tauri-оболочка: `desktop/` (статический фронтенд + Rust), drag&drop/выбор файлов и каталогов,
   пакетный режим, прогресс/отмена через `/jobs`, предпросмотр pdf.js/docx-preview/SheetJS/PPTX, нативный
   `save_file`; CORS для Tauri origin'ов; NSIS-установщик (локально GNU ~4,99 MiB, CI MSVC ~3,1 МБ); release
   workflow получил job `desktop`.
   Проверено на реальном WebView2 через CDP и скриншотом `docs/desktop.png`. Версия 0.1.4 опубликована тегом
   `v0.1.4`; CI job `desktop` собрал и приложил `PdfToAll_0.1.4_x64-setup.exe`.
5. **[сделано, кроме заблокированного окружением]** `pdftoall serve` добавлен и входит в Windows/Linux сборки
   (`.[api]` в build-окружении); `THIRD_PARTY_LICENSES.txt` + `LICENSE` собираются в пакеты; версия — единый
   источник (`packaging/version.py --check`); MSI добавлен (`nsis,msi`), проверен локально и в CI. Релиз 0.1.5
   опубликован тегом `v0.1.5`: ассеты включают `.deb`, `.rpm`, `.tar.gz`, windows zip, NSIS, MSI, `SHA256SUMS.txt`.
   Осталось (заблокировано ключами/платформами): подпись Authenticode/GPG, macOS dmg и arm64; встраивание API
   как sidecar в Tauri installer — опционально позже.
6. **[сделано]** Бенчмарк: `benchmarks/build_corpus.py` + `benchmarks/run_benchmark.py` + `benchmarks/corpus/`
   + `docs/benchmark.md` + `benchmarks/results.json`; по результатам исправлен `detect()`/`resolve_engine("auto")`
   (`multi_column` → docling, скан → marker с fallback docling), добавлены тесты и фикстура two-column.
   Версия 0.1.6 опубликована тегом `v0.1.6`, release workflow зелёный.
7. **[сделано]** Извлечение и размещение растровых изображений: `ImageAsset`/`Block.image` в модели; native
   через pdfplumber `page.images` + `crop(...).to_image()`; docling `generate_picture_images=True` +
   `item.get_image(dl_doc)`; DOCX вставляет picture с fit в 468×648pt, PPTX — picture на сохранённой геометрии,
   XLSX — отметка `image WxH` в индексе; тесты `image_pdf`/`image_only_pdf` и fake docling picture. Marker
   изображения не отдаёт (только текст). Версия 0.1.7 опубликована тегом `v0.1.7`, release workflow зелёный.
8. **[сделано]** API-sidecar в Tauri-установщике: `packaging/build-sidecar.ps1` + `bundle.externalBin` +
   автозапуск/остановка в `main.rs`; проверено на debug-exe: приложение само поднимает API на 8765 и гасит дерево
   процессов при закрытии. CI job `desktop` получил setup-python/pyinstaller/`.[api]` и сборку sidecar перед
   Tauri build. Версия 0.1.8 опубликована тегом `v0.1.8`, CI собрал sidecar и установщики (NSIS 48,5 МБ, MSI 49,7 МБ).
9. **[сделано]** Расширение правил `auto`: `detect()` считает `columns`, корпус дополнен `07_three_column.pdf`
   (+ground truth) и фикстурой `three_column_pdf`; 3 колонки → docling (order 1.000 против native 0.468 и
   marker 0.660); бенчмарк перегенерирован (7 PDF), все `auto_choice` ожидаемые. Версия 0.1.9 опубликована
   тегом `v0.1.9`, release workflow зелёный.
10. **[сделано]** Публичный корпус PDF + расширение правил `auto` по нему: `benchmarks/public_corpus.json`
   (7 реальных PDF: arXiv single/two-column, IRS W-9, UN UDHR en/ru, производный русский скан), `fetch_public_corpus.py`
   (скачивание с проверкой SHA-256 + генерация скана), `run_public_benchmark.py` (`--max-pages` 4 по умолчанию,
   `--ids`, `--engines ...,libreoffice`), отчёты `docs/public_benchmark.md` + `benchmarks/public_results.json`;
   `_detect_column_count` переписан с разрывов в строках на occupancy-профиль (100 бинов, порог 25% пика) — реальные
   двухколоночные arXiv с рисунками определяются, 7/7 `auto`; тесты `two_column_spanning_pdf`,
   `tests/test_public_benchmark.py`. Версия 0.1.10 опубликована тегом `v0.1.10`, release workflow зелёный.
11. **[сделано]** OCR-качество на сканах разных языков: `benchmarks/ocr_corpus.json` (UDHR en/ru/fr/es + производные
    сканы 2 стр., `ocr_lang` на документ → `PDFTOALL_OCR_LANG`), `docs/ocr_benchmark.md`, `benchmarks/ocr_results.json`,
    тесты манифеста и подмены языка; marker avg F1 0.997 за 24 с, docling 0.954 за 287 с (fr без языка 0.796).
    Версия 0.1.11 опубликована тегом `v0.1.11`, release workflow зелёный.
12. **[сделано]** Векторная графика в native: `_extract_vector_graphics` в `ingest.py` (кластеры линий/прямоугольников/
    кривых → PNG 150 dpi → `Block(kind="image")`, фильтры таблиц/фонов/форм, удаление подписей внутри графика из
    текста); тесты `vector_chart_pdf` (DOCX/PPTX/XLSX) и `test_table_borders_are_not_vector_images`; на публичном
    корпусе native извлекает фигуры BERT/ResNet (vector), W-9/UDHR без ложных срабатываний. Версия 0.1.12
    опубликована тегом `v0.1.12`, release workflow зелёный.
13. **[сделано]** «Грязные» сканы UDHR en/ru/fr/es: `benchmarks/dirty_corpus.json` (наклон/размытие/шум/JPEG,
    1 стр.), поле `degrade` в `fetch_public_corpus.py`, `docs/dirty_scan_benchmark.md`, `benchmarks/dirty_results.json`,
    тесты манифеста и генерации; marker avg F1 0.992, docling 0.521 (fr 0.000, ru 0.227). Версия 0.1.13
    опубликована тегом `v0.1.13`, release workflow зелёный.
14. **[сделано]** Сравнение с LibreOffice на публичном корпусе + прямой CLI fallback: `soffice_path()` в
    `engines.py` (`PDFTOALL_SOFFICE`/PATH/Program Files), `convert_with_libreoffice()` использует `unoconvert`
    или `soffice --headless --infilter=... --convert-to ...` с временным профилем; `_docx_metrics` в
    `run_public_benchmark.py` читает `word/document.xml` без `mc:Fallback`; `docs/libreoffice_benchmark.md`,
    `benchmarks/libreoffice_results.json`; тесты mock-команды и реальный запуск на LibreOffice 26.8.3 (7/7 OK,
    170 с, 0 таблиц/картинок в layout-режиме). Версия 0.1.14 опубликована тегом `v0.1.14`, release workflow зелёный.
15. **[сделано]** Сравнение со Stirling-PDF 3.6.2: скачаны `Stirling-PDF-server.jar` и Temurin JRE 25 (JRE 21 не
    подходит — class file 69), сервер поднят на 8080, добавлен движок `stirling` в `run_public_benchmark.py`
    (multipart `fileInput`+`outputFormat=docx`, `STIRLING_URL`), тест multipart, отчёт `docs/stirling_benchmark.md`
    + `benchmarks/stirling_results.json` (7/7 OK, 6.74 с total, 85 121 символ, 4 таблицы, скан без OCR); секция
    сравнения в markdown обновлена на оба инструмента. Версия 0.1.15 опубликована тегом `v0.1.15`, release workflow зелёный.
16. **[сделано]** Реальные публичные сканы Wikimedia Commons: `benchmarks/real_scan_corpus.json` (письма Booker T.
    Washington и C. D. Jackson, 5 стр., public domain, SHA-256, `ocr_lang: en`), `docs/real_scan_benchmark.md`,
    `benchmarks/real_scan_results.json`, тест манифеста; marker 5 953 символа за 20 с, docling 3 626 за 237 с,
    native 54 служебных символа и 5 картинок; auto 2/2 marker. Версия 0.1.16 опубликована тегом `v0.1.16`,
    release workflow зелёный.
17. **[сделано]** «Камерные» сканы с перспективой/тенями: `benchmarks/camera_corpus.json` (UDHR en/ru/fr/es по 1 стр.),
    `degrade` расширен `perspective`/`shadow`/`shadow_angle`, `docs/camera_scan_benchmark.md`,
    `benchmarks/camera_scan_results.json`, тесты манифеста и генерации; marker avg F1 0.991, docling 0.705
    (ru 0.135), native 0; auto 4/4 marker. Версия 0.1.17 опубликована тегом `v0.1.17`, release workflow зелёный.
18. **[сделано]** Рукописный текст с эталонной транскрипцией: `benchmarks/handwriting_corpus.json` (Gettysburg
    Address Bliss copy, Wikimedia Commons JPEG 3827×1588 → 3-страничный PDF через `_build_image_pdf`),
    `benchmarks/gettysburg_address.txt`, поддержка `reference_text_file` в `run_public_benchmark.py`,
    `docs/handwriting_benchmark.md`, `benchmarks/handwriting_results.json`, тесты манифеста и image-PDF; marker
    F1 0.763/order 0.756 (1 572 символа, 8.1 с), docling 0.006 (148 символов, 96.9 с), native 0/3 картинки.
    Версия 0.1.18 опубликована тегом `v0.1.18`, release workflow зелёный.
19. **[сделано]** OCR engine pack (Lite + загружаемый пакет): `packaging/build_engine_pack.py` (embeddable
    Python 3.12.10 + site-packages + `src/pdftoall` + HF/EasyOCR модели + лицензии → ZIP ~1.2 ГБ),
    Rust `engine_pack_status`/`install_engine_pack`/`start_backend` (engine pack в `%LOCALAPPDATA%\PdfToAll\engines\pack`
    или `PDFTOALL_ENGINE_PACK_DIR`; curl.exe/tar.exe, события прогресса, перезапуск API), UI-блок установки,
    `auto` по умолчанию, отключение недоступных движков и предупреждение для `native` на скане, тесты сборщика;
    проверено на debug-exe с локальным `file://` ZIP и реальным OCR через API. Версия 0.1.19 опубликована
    тегом `v0.1.19`, `pdftoall-engines-1.0.0-windows-x64.zip` приложен к релизу (1 259 722 692 Б), URL 206.
20. **[сделано]** Удаление OCR engine pack: кнопка «Удалить движки OCR» в UI → Rust `remove_engine_pack`
    (stop backend → удалить `<root>\pack`/zip/staging → restart native sidecar), NSIS pre-uninstall hook
    `installer-hooks.nsh` (`RMDir /r "$LOCALAPPDATA\PdfToAll\engines"`, `bundle.windows.nsis.installerHooks`),
    проверено на debug-app (CDP) и debug NSIS install/uninstall. Версия 0.1.20 опубликована тегом `v0.1.20`,
    release workflow зелёный.
21. **[сделано]** Точность DOCX + engine pack 1.0.1: `render/docx.py` (страница/поля из PDF, шрифты/кегль native,
    выравнивание/размеры картинок и таблиц по bbox, `Block.font_name` в `model.py`/`ingest.py`), тесты
    `test_docx_page_setup_fonts_alignment_and_sizes` и `test_docx_native_font_names_extracted`; в Rust
    `ENGINE_PACK_VERSION=1.0.1`, URL на `v0.1.21/pdftoall-engines-1.0.1-windows-x64.zip`, UI предлагает обновление
    при несовпадении версий, установка поверх старого пакета останавливает backend до замены файлов. Версия 0.1.21
    опубликована тегом `v0.1.21`, engine pack 1.0.1 приложен к релизу (1 259 725 413 Б), release workflow зелёный.
22. **[сделано]** Точная вёрстка DOCX (layout по умолчанию) + v0.1.22: `render/docx_layout.py`, `model.py`
    (`TextRun/TextLine/TableCell`, `Page.furniture/background`), `ingest.py` (runs/цвета/italic/justify,
    геометрия/стили таблиц, фоновый векторный слой, enrichment docling/marker из текстового слоя PDF, digital
    images для marker), `--docx-mode flow`/`docx_mode=flow`, PPTX/XLSX стили, `layout-preview.js`, 103 passed/
    1 skipped. Релиз v0.1.22 опубликован (`79086a7`), engine pack 1.0.2 сначала не загрузился из-за медленного
    VPN; исправлено workflow `engine-pack.yml` (финальный asset: 1 811 986 529 Б, SHA-256 `254c78a6…`),
    проверено реальной установкой через app на этой машине (286,9 с, docling/marker конвертации OK).
23. **[сделано]** v0.1.23: первый запуск показывает «Запускаем локальный API…» (25 с grace + 0.5 с retry,
    «Перезапускаем…» 15 с), sidecar логирует `api.log`/`api-server.log`, `backend_status` с ошибкой/путём лога;
    релиз v0.1.23 опубликован (`e073eed`, workflow `50504951797`), NSIS `0.1.23` установлен и проверен на этой
    машине (холодный старт: «Запускаем…» → «API на связи · 0.1.23» за 3.5 с, логи созданы, конвертация
    DOCX/PPTX/XLSX OK); engine pack остаётся 1.0.2 с релиза v0.1.22.
24. **[сделано]** v0.1.24: автовыбор свободного порта API при занятом 8765 (проверка `/health` на
    идентичность `api_is_pdftoall`, порты 8766–8799, `api_port` во фронтенде, `apiCustom` для ручного URL);
    релиз опубликован (`09bbee7`, workflow `50508368868`, ассеты `.deb`/`.rpm`/`.tar.gz`/zip/NSIS/MSI);
    локальная установка v0.1.24 и сценарий с чужим процессом на 8765 на этой машине не перепроверялись.
25. **[сделано частично]** OCR-качество: исследование и замеры в `docs/ocr_quality.md` (разбор ошибок
    docling/marker по всем корпусам, Surya VLM 2.5 через llama.cpp: `--special`/ctx ≥ 24k обязательны,
    на CPU 20–35x медленнее Indra и без выигрыша на деградированных сканах, +0.05 F1 на рукописи);
    добавлены `engines.ocr_languages()`, `quality_gate()`/`--check` в `benchmarks/run_public_benchmark.py`,
    `tests/test_ocr_quality.py` (11 быстрых + 1 интеграционный marker); итог: Indra остаётся основным
    CPU-OCR, docling — только fallback для многоколоночных цифровых PDF. Следующие шаги по желанию —
    Surya VLM на GPU/vLLM, предобработка сканов, автоязык docling, отдельный asset модели.
26. **[сделано]** Проверка DOCX в Microsoft Word (20.12.2026): точная вёрстка проверена как пользователь
    (Word 16 + Яндекс PDF, снимки через `agent-desktop`); исправлены смещение плавающих таблиц
    (`tblpX + left_margin + 0.6pt`), дублирование native-таблиц в `Page.background` и маркер ●
    (VML `v:oval` по геометрии ZapfDingbats + текст с `marker_body_bbox[0]`), `layout-preview.js` рисует
    `v:oval`; отчёт — `docs/layout_fidelity.md`, тесты `tests/test_render_quality.py` (116 passed, 1 skipped).
    Осталось: точное пиксельное совпадение шрифтов Helvetica vs Arial невозможно без встраивания шрифта;
    docling/marker на сканах — оценка кегля/шрифта; повернутый текст.
27. **[сделано]** Расширенный Word-аудит (20.12.2026, вечер): реальный Word-COM экспорт в PDF и pdfium-сравнение
    публичного корпуса; исправлены justify/красная строка/`<w:br/>`, пробелы/разбиение строк, склейка
    колонок, `(cid:127)`→`•` и bullet-таб, тонкие границы таблиц, алиасы (`SegoeUI`→`Segoe UI`,
    `SFTT1000`→Arial, `BdIt`, `NimbusRom`→TNR и др.), трекинг строк под метрики TTF-шрифтов Word,
    повёрнутые строки → PNG-блок по bbox (arXiv-штамп, подписи W-9), исключение перекрытых блоков
    docling/marker, `∗`→`*`, `*Equal contribution` не список. Diff: sample 1.89/0.72/0.11, un_udhr_ru
    7.06/4.63, digital_report 2.36/0.24, cyrillic_digital 2.62, two_column 0.33, three_column 1.04,
    arxiv_attention 9.23, irs_w9 docling 16.50 (auto → docling); 121 passed, 1 skipped, ruff/node чистые.
    Отчёт — `docs/layout_fidelity.md`. Осталось: точное совпадение шрифтов без установленных PDF-шрифтов,
    повёрнутый текст как картинка (не редактируемый), дальнейшее улучшение docling/marker на сканах.
28. **[сделано]** PPTX и его предпросмотр (22.12.2026, v0.1.27): `render/pptx.py` — объединения ячеек,
    явные границы/`No Style, No Grid`, многострочный текст `<a:br/>`, поля через `cell.margin_*`, поворот
    `vert="vert270"`, отсутствие разрыва 14-строчной `P51_T3` (76 слайдов), титульный слайд на `blank`
    layout; `desktop/web/pptx-preview.js` — визуальный офлайн-рендерер PPTX (слайды, текст, картинки,
    таблицы с merge/границами/вертикальными заголовками), `app.js` вызывает его до текстового fallback.
    Тесты `test_formatting_detection.py` (9 тестов), всего **149 passed, 1 skipped**, `ruff`/`node --check`
    чистые; PowerPoint COM открывает экспорт (76 слайдов; sample 4 слайда), debug-оболочка через CDP
    показывает на арктическом PDF 76 визуальных слайдов/3 таблицы/20 картинок/0 ошибок.
29. **[сделано]** Группировка строк PPTX в один блок (22.12.2026, v0.1.28): один textbox на абзац/заголовок
    (`<a:br/>`, `a:lnSpc`, `marL`/`indent`, justify; центрованные/разноотступные — несколько `<a:p>` в одном
    textbox), `pptx-preview.js` — фикс strut `font-size` абзаца и поддержка `marL`/`indent`; новый тест
    `test_pptx_groups_multiline_blocks_into_one_textbox`; **150 passed, 1 skipped**, `ruff`/`node --check`
    чистые; PowerPoint COM экспортирует 76 стр. без наложений, в debug-оболочке 76 слайдов/460 textbox'ов.
    Релиз v0.1.28 опубликован (workflow `51110919517`), engine pack 1.0.6 — workflow `51112826262`;
    установленная v0.1.28 через CDP: 76 визуальных слайдов/460 блоков/3 таблицы/20 картинок/0 ошибок.
30. **[сделано]** Ввод изображений (22.12.2026, v0.1.29): `image_input.py` (native image-страницы A4,
    временный PDF для OCR/LibreOffice, EXIF, multipage TIFF, сохранение оригинальных PNG/JPEG), интеграция в
    `parse`/`detect`/`resolve_engine`/`convert_with_libreoffice`/CLI/API/jobs, UI accept/drag&drop/бейджи/
    `renderImagePreview`, `layout-preview.js` для image-only DOCX, `xlsx-preview.js` drawings/media и зум
    canvas; новый `tests/test_image_input.py` (+9) и API-тест; **160 passed, 1 skipped**, `ruff`/`node --check`
    чистые; проверено debug-оболочкой через CDP и Word/Excel/PowerPoint COM; marker OCR PNG работает.
    Релиз v0.1.29 опубликован (workflow `51133467260`), engine pack 1.0.7 — workflow `51135242001`;
    установленная v0.1.29 с `auto` на PNG без engine pack откатилась на native: 1 страница/1 картинка/1 слайд.
31. **[сделано]** OCR-ошибка для изображений (23.12.2026, v0.1.30): `parse(auto)` на изображении без
    OCR-движков больше не откатывается молча на native-картинку, а бросает понятную `EngineError`;
    `resolve_engine` без native-отката для изображений; UI переводит ошибки (`humanizeJobError`), показывает
    кнопку «Установить движки OCR» в карточке ошибки и тост при добавлении изображений без OCR; тесты
    обновлены (160 passed, 1 skipped); выпущен v0.1.30 (workflow `51149611080`), проверено без pack (ошибка
    + кнопка) и с локально установленным pack 1.0.7 (PNG auto → редактируемый DOCX/XLSX/PPTX без ошибок).
32. **[сделано]** Markdown-вывод (23.12.2026, v0.1.31): `render/markdown.py` (заголовки, inline-форматирование,
    списки, pipe/HTML-таблицы, data-URI изображения, page-breaks, экранирование), интеграция в
    `SUPPORTED`/CLI/API/jobs (`md`/`markdown`, дефолты `docx,pptx,xlsx,md`), UI-чип `MD`, офлайн-предпросмотр
    `markdown-preview.js`; `tests/test_markdown.py` (+4) и API-тест; **165 passed, 1 skipped**, `ruff`/`node
    --check` чистые; выпущены v0.1.31 (workflow `51165264138`) и engine pack 1.0.8 (workflow `51166797319`);
    установленная v0.1.31 + pack 1.0.8 проверена через CDP (PDF и OCR-изображение → MD-предпросмотр).
33. После исходного плана (см. README roadmap): подпись сборок (Authenticode/GPG), macOS dmg, arm64, установка
    MSI с admin/на чистой машине; при желании — дальнейшее улучшение docling/marker на формах/сканах.

## Как передать мне работу обратно

Если правки делались в другой сессии/на другой машине — запушь ветку и напиши в чат: что менял,
что проверял, где остановился. Незакоммиченное состояние другого агента для меня не существует.
