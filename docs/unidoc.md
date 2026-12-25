# UniDoc (Rust) — экспериментальный движок `unidoc`

`unidoc` — отдельный локальный движок разбора PDF и изображений, написанный на Rust
(репозиторий `vkust/unidoc-engine`, лицензия MIT; локально лежит рядом с PdfToAll в
`..\unidoc-engine`). Он разбирает цифровые PDF, сканы и отдельные изображения в JSON-контракт
`pdftoall-document/1`, а PdfToAll вызывает его как дочерний процесс
(`unidoc-engine parse <файл> --json`) и переводит JSON в обычную модель `Document`.
Дальше работают те же Python-рендереры DOCX / XLSX / PPTX / Markdown — для них движок
ничем не отличается от `native`/`docling`/`marker`.

## Статус

**Phase 1 (2026-12-23):** движок готов к явному использованию: гейты качества
пройдены, release-бинарник упаковывается `scripts/package.ps1` в самодостаточный
zip (exe + `onnxruntime*.dll` + `pdfium.dll` + модели OCR). Движок **не входит**
в engine pack; включается явно (`-e unidoc`, `engine=unidoc`, пункт `UniDoc` в
оболочке) и с 2026-12-24 участвует в `auto`, только если UniDoc-пакет/бинарник
уже установлен (см. «Решение по `auto`»).

**Phase 2 (2026-12-24, v0.2.0):** движок доведён до целей по сложным сканам и
таблицам/формам, получил установку отдельным пакетом из оболочки/API, а также
инженерные улучшения (общие типы `unidoc-types`, `forbid(unsafe_code)`,
потоковый JSON CLI, release workflow, `verify_package.py`). Все гейты Phase 1 и
Phase 2 зелёные без ослабления порогов:

| Проверка (итог Phase 2) | Результат | Порог |
| --- | --- | --- |
| dirty UDHR (en/ru/fr/es) avg OCR F1 / order | **0.9698 / 0.8847** PASS | ≥ 0.85 / 0.85 |
| camera UDHR (en/ru/fr/es) avg OCR F1 / order | **0.9617 / 0.9147** PASS | ≥ 0.85 / 0.85 |
| handwriting Gettysburg Address F1 / order | **0.5848 / 0.5363** PASS | ≥ 0.55 / 0.50 |
| таблицы public (4-стр. срезы) unidoc/native, recall, FP | **8/10, 0.8000, 0 FP** PASS | ≥ 0.80, 0 FP |
| clean OCR UDHR avg F1 / order | **0.9927 / 0.9875** PASS | ≥ 0.95 (держать ≥ 0.99) |
| synthetic 7/7 avg F1 / order, recall, cell acc | **0.9947 / 0.9947, 1.000, 0.9875** | ≥ 0.994, 1.0, ≥ 0.98 |
| публичный корпус (7 PDF, 4 стр.) | **7/7** без ошибок, 18.119 с, 8 таблиц | 7/7 |
| `unidoc_gate.py` (quarterly, arXiv ResNet/BERT, arctic) | **4/4 PASS**: 1.0/1.0; 0.9931/0.9816; 0.9840/0.9744; 0.9984/0.9981, 76 стр./3 табл. | без ослабления Phase 1 |
| RAM: arctic 76 стр. / A4 200 dpi скан | **35.44 МБ / 283.4 МБ** пик | arctic без регрессии, ≤ 500 МБ |
| холодный старт цифрового PDF (распакованный zip) | **136 мс** | ≤ 300 мс |
| zip-пакет (опубликованный CI-ассет v0.2.0) | **18 файлов, 43 442 649 Б (41.43 MiB)**, SHA-256 `b80dbd97…` | ≤ 100 MiB |
| тесты | Rust **256 passed**; PdfToAll **240 passed, 1 skipped** (с env) / 238 passed, 3 skipped без бинарника | зелёные |

Локальная GNU-сборка `0.2.0` (не релизный ассет, для сравнения): 43 213 751 Б (41.21 MiB),
SHA-256 `8f06c8dbd60df63a085df789b914a6930f8f6fc40927bf118932394ef848798a`; CI собирает MSVC-бинарь
с другим SHA, поэтому пин в PdfToAll взят только из `.zip.sha256` релиза.

Таблицы `8/10` — **структурный максимум** при запрете ложных таблиц: 5 из 10
«таблиц» native на публичном гейте — панели рисунка BERT (arXiv), которые UniDoc
обязан оставлять image-блоком (0 таблиц на arXiv/UDHR); все 8 таблиц IRS W-9
найдены. Точные цифры, методика и отчёты — в `unidoc-engine/docs/benchmark.md`,
`docs/unidoc_phase2_gate.md` (`benchmarks/unidoc_phase2_results.json`),
`docs/unidoc_phase2_baseline.md` (исходная точка FAIL до Phase 2) и
`docs/unidoc_*_benchmark.md`.

**Решение по `auto` (реализовано 2026-12-24, Этапы A+B1+C):** `auto` использует
установленный `unidoc` для простых цифровых PDF, как fallback для многоколоночных
PDF и сканов/изображений; формы с доминирующей merged-таблицей остаются на
`native`, `marker` остаётся первым для сканов, `docling` — первым для
многоколоночных. `auto` ничего не скачивает и не устанавливает: без
UniDoc-пакета/бинарника поведение прежнее (`native`/`docling`/`marker`).
Подробности — в разделе «Решение по `auto`» ниже; исходное мемо с обоснованием —
[`docs/superpowers/specs/2026-12-24-unidoc-auto-decision.md`](superpowers/specs/2026-12-24-unidoc-auto-decision.md).

**Статус публикации релиза `v0.2.0` (опубликован 2026-12-24):** тег/релиз
`unidoc-engine` `v0.2.0` опубликован CI (`release.yml`); ассет
`unidoc-engine-0.2.0-windows-x64.zip` — **43 442 649 Б**, SHA-256
`b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50` (из
опубликованного `.zip.sha256`). Этот SHA закреплён в `UNIDOC_PACK_SHA256`
(`src/pdftoall/unidoc_pack.py`), поэтому на Windows x64 установка пакета из
UI/API работает по умолчанию, без env-переменных. Если пин пуст/невалиден
(переопределение в dev/тестах), установка отказывает до сетевых запросов с
`UnidocPackConfigError` (HTTP 400). Детали и команды — в разделах «Порядок
релиза Phase 2» и «Публикация релиза UniDoc и закрепление SHA».

## Возможности

- **Цифровые PDF:** текст, строки/runs со стилями (шрифт/кегль/цвет/жирный/
  курсив), заголовки, абзацы, списки, колонки и порядок чтения, картинки,
  векторные таблицы с объединениями/заливками/границами, частичными/открытыми
  границами, несколькими секциями форм, безлинейные таблицы (консервативно);
  `Page.furniture`/фоновая графика передаются в layout-DOCX.
- **Сканы:** OCR через компактные ONNX-модели PP-OCRv5 (кириллица + латиница,
  CPU, офлайн): адаптивная предобработка (наклон/тени/шум/апскейл) с
  обратимой картой координат, тайлинг детектора 2×2 при недоборе боксов,
  компактный fallback `rec_en` для низкоуверенных не-кириллических строк
  (порог уверенности 0.88, кроп 68 px, валидный результат заменяет основной);
  OCR-таблицы с тёмной шапкой/белым текстом и безлинейными сетками.
  Если OCR выключен, страница остаётся картинкой; пустые/короткие цифровые
  страницы без растра остаются цифровыми и не требуют моделей.
- **Отдельные изображения** PNG/JPEG/WebP/BMP/TIFF/GIF: EXIF-поворот,
  прозрачность, многостраничные TIFF/GIF, 1-битные bilevel-TIFF
  (Group4/PackBits/LZW), раскладка на A4; адаптер передаёт движку **исходный
  файл**, без обёртки во временный PDF. Group3/Fax3 и palette-indexed TIFF
  `tiff`-крейтом не поддерживаются — конвертируйте в Group4/RGB/grayscale.
- **Контракт:** JSON `pdftoall-document/1`, snake_case, base64 `data_b64`,
  PDF points top-left, 1-based страницы, `Block.ocr_line` никогда не `true`;
  ошибки ввода — exit 2 → `PDFInputError` (API 422), ошибки моделей/OCR — exit
  3 → `EngineError` (API 501), аргументы/IO — exit 1; без трейсбеков.

## Установка пакета UniDoc (UI, API, переменные)

Пакет UniDoc живёт отдельно от engine pack и ставится в
`%LOCALAPPDATA%\PdfToAll\unidoc` (Windows; вне Windows fallback —
`~/.local/share/pdftoall/unidoc`). Каталог можно переопределить переменной
`PDFTOALL_UNIDOC_DIR` (удобно для тестов и портативных установок).

**UI (десктоп-оболочка):** блок «Движок UniDoc (Rust, ~41 МБ)» показывает статус
(«не установлен» / «установлен vX» / «доступно обновление до vY»), кнопки
«Установить движок UniDoc» / «Обновить UniDoc до vY» и «Удалить движок UniDoc»
(с подтверждением). Во время установки кнопки заблокированы, статус меняется на
«Скачиваем и устанавливаем…»; после успеха UI обновляет `/health`,
`state.engines`, доступность пункта `unidoc` в списке движков и подсказку.
Ошибки бэкенда (например, несовпадение контрольной суммы, недоступность сети)
показываются в статусе блока и тостом. По умолчанию (Windows x64, релиз v0.2.0)
SHA-256 закреплён, поэтому кнопка «Установить движок UniDoc» доступна сразу, без
переменных окружения. Если пин пуст/невалиден (например, переопределён в
dev-сборке) или платформа не Windows, кнопка установки скрыта, а статус
поясняет причину (`UNIDOC_PACK_SHA_PENDING_MESSAGE`). Если API отвечает `404` на
`GET /unidoc-pack` (старый engine pack 1.0.8 без этих эндпоинтов), блок
показывает «Обновите OCR-движки (engine pack), чтобы управлять UniDoc из
приложения» и скрывает кнопки; технические английские ошибки адаптер/UI
переводят в понятные русские сообщения.

**API:**

| Метод и путь | Назначение |
|---|---|
| `GET /unidoc-pack` | статус без сети: `{installed, version, expected_version, update_available, path, engine_path, error, supported, install_available, engines}` (`engines` — свежий снимок `/health`, в т.ч. `engines.unidoc`; `supported` — Windows; `install_available` — Windows и валидный закреплённый SHA-256). Вне Windows возвращает `supported: false`, `install_available: false` и понятную ошибку |
| `POST /unidoc-pack/install` | скачать, проверить SHA-256, безопасно распаковать и атомарно заменить пакет; выполняется в threadpool. Ошибки: `400` — небезопасный URL/пустой или некорректный SHA-256; `409` — установка/удаление уже идёт; `502` — сеть/проверка/распаковка/замена или неподдерживаемая ОС (пакет только Windows x64) |
| `DELETE /unidoc-pack` | удалить каталог пакета (идемпотентно), вернуть статус; `409` при параллельной операции; вне Windows — `502` |

**Платформа:** пакет UniDoc поставляется только для Windows x64. На других ОС
`unidoc_status()` возвращает `supported: false`/`install_available: false`,
а `install_unidoc_pack()`/`remove_unidoc_pack()` бросают
`UnidocPackError("... supported on Windows only")` (API 502) без сетевых
запросов и изменений файлов.

**Переменные окружения:**

| Переменная | Назначение |
|---|---|
| `UNIDOC_ENGINE_BIN` | полный путь к бинарнику `unidoc-engine.exe` (имеет приоритет, если файл существует). Если не задана/файла нет — exe установленного пакета (`PDFTOALL_UNIDOC_DIR` / `%LOCALAPPDATA%\PdfToAll\unidoc`), затем `unidoc-engine`/`unidoc-engine.exe` в `PATH`, затем рядом с `sys.executable` (у установленной оболочки — рядом с `pdftoall-api`/Python). |
| `UNIDOC_MODELS_DIR` | каталог с `manifest.json` и ONNX-моделями; пробрасывается движку без изменений. Нужен, если бинарник лежит не рядом с `models/`. |
| `UNIDOC_TIMEOUT` | таймаут одного вызова `unidoc-engine parse` в секундах (по умолчанию 600). Некорректное/неположительное/нечисловое значение молча откатывается к 600. |
| `PDFTOALL_UNIDOC_DIR` | каталог установки UniDoc-пакета (по умолчанию `%LOCALAPPDATA%\PdfToAll\unidoc`); используется статусом, установщиком/удалением и поиском exe. |
| `PDFTOALL_UNIDOC_PACK_URL` | переопределить URL архива. По умолчанию — https-ассет GitHub Release `v0.2.0` (`UNIDOC_PACK_URL`). `file://` разрешён только через эту переменную (тесты/разработка); `http://`, `ftp://` и прочие схемы отклоняются до сети. |
| `PDFTOALL_UNIDOC_PACK_SHA256` | переопределить закреплённый SHA-256 архива (64 hex). По умолчанию используется `UNIDOC_PACK_SHA256` — SHA CI-ассета релиза `v0.2.0` (`b80dbd97…`); переопределение нужно для тестов/dev или локального zip. Без валидного SHA установка отказывает **до** обращения к сети. |
| `PDFTOALL_OCR_LANG` | стандартная переменная PdfToAll для языков OCR (`ru,en` по умолчанию); на `unidoc` не влияет (язык выбирается по боксу/модели), на `docling` влияет как раньше. |

**Что делает установщик (`src/pdftoall/unidoc_pack.py`, только stdlib):**

1. Проверяет URL (только `https`, либо `file://` из env-переопределения) и
   закреплённый SHA-256 (ровно 64 hex; по умолчанию — `UNIDOC_PACK_SHA256`);
   при пустом/неверном SHA бросает `UnidocPackConfigError` (HTTP 400) без
   сетевых запросов.
2. Скачивает потоково (`urllib`, таймаут 60 с) с лимитом 100 МиБ
   (`UNIDOC_PACK_MAX_BYTES = 104857600`), проверяет `Content-Length` и фактический
   объём, считает SHA-256 и сверяет с закреплённым.
3. Валидирует zip до распаковки: ≤100 записей, суммарный распакованный объём
   ≤300 МиБ, запрещены абсолютные пути, `..`/`.`/пустые сегменты, обратные слэши,
   диски `C:`, символические ссылки и дубликаты; обязательны
   `unidoc-engine.exe`, `onnxruntime.dll`, `onnxruntime_providers_shared.dll`,
   `pdfium.dll`, `models/manifest.json`; файлы моделей из manifest должны
   присутствовать, а их размер и SHA-256 (если указаны) — совпадать.
4. Распаковывает в staging-каталог рядом с целевым (та же файловая система),
   пишет `VERSION` (`0.2.0`), затем атомарно заменяет старый пакет: старый
   каталог → backup, staging → целевой, backup удаляется; при ошибке переименования
   старый пакет восстанавливается. Временные каталоги чистятся в `finally`.
5. `remove_unidoc_pack()` удаляет только каталог пакета, отклоняя корень диска и
   домашний каталог; отсутствие пакета — идемпотентный no-op. `unidoc_status()`
   проверяет наличие обязательных файлов и manifest без хеширования и сети.

**Удаление приложения (NSIS uninstaller):** хук `NSIS_HOOK_PREUNINSTALL` в
`desktop/src-tauri/installer-hooks.nsh` удаляет `%LOCALAPPDATA%\PdfToAll\engines`
(engine pack) и `%LOCALAPPDATA%\PdfToAll\unidoc` (пакет UniDoc), чтобы удаление
приложения не оставляло скачанные пакеты (~2 ГБ + ~41 МБ). Ручной каталог,
заданный через `PDFTOALL_UNIDOC_DIR`, uninstaller не знает и не трогает.

Порядок поиска бинарника в `engines._unidoc_bin()`: существующий
`UNIDOC_ENGINE_BIN` → exe установленного пакета (`PDFTOALL_UNIDOC_DIR` или
`%LOCALAPPDATA%\PdfToAll\unidoc\unidoc-engine.exe`) → `PATH`
(`unidoc-engine`/`unidoc-engine.exe`) → рядом с `sys.executable`. Поэтому после
установки/удаления из UI `/health` и `engines.unidoc` обновляются автоматически
без перезапуска API.

### Порядок релиза Phase 2 (app → engine pack → UniDoc v0.2.0)

**Почему это важно:** engine pack **1.0.8** (константа
`ENGINE_PACK_VERSION`/`ENGINE_PACK_URL` в `desktop/src-tauri/src/main.rs` до
подготовки 0.1.32) содержит **pre-Phase-2** `pdftoall 0.1.31`: в нём нет
эндпоинтов `/unidoc-pack` и нового адаптера. `start_backend` в `main.rs`
предпочитает `pack\python\python.exe -m pdftoall serve` нативному sidecar,
поэтому у пользователя с engine pack 1.0.8 новый интерфейс без установки
нового pack получит 404 на `/unidoc-pack` и будет работать со старым
адаптером (без `UNIDOC_TIMEOUT`/exit 2→`PDFInputError`/строгой валидации).
Лёгкая защита в UI уже есть: `app.js` при `GET /unidoc-pack` → 404
показывает «Обновите OCR-движки (engine pack), чтобы управлять UniDoc из
приложения» и скрывает кнопки.

**Состояние на 2026-12-24 (релизы опубликованы):**

1. **PdfToAll v0.1.32 опубликован:** merge `release-0.1.32` → `main`, тег `v0.1.32`
   (release workflow зелёный); ассеты: `pdftoall_0.1.32_amd64.deb` (63 643 374 Б),
   `pdftoall-0.1.32-1.x86_64.rpm` (63 738 837 Б), `pdftoall-0.1.32-linux-x86_64.tar.gz`
   (62 442 579 Б), `pdftoall-0.1.32-windows-x64.zip` (47 187 138 Б),
   `PdfToAll_0.1.32_x64-setup.exe` (48 877 311 Б), `PdfToAll_0.1.32_x64_en-US.msi` (50 114 560 Б),
   `SHA256SUMS.txt` (579 Б). В коде/`Cargo.toml`/`Cargo.lock` — 0.1.32; `ENGINE_PACK_VERSION=1.0.9`,
   `ENGINE_PACK_URL` → `v0.1.32/pdftoall-engines-1.0.9-windows-x64.zip`.
2. **Engine pack 1.0.9 опубликован:** workflow `engine-pack.yml` (run `51544525836`, `tag=v0.1.32`,
   `version=1.0.9`) собрал и приложил к релизу `v0.1.32`:
   `https://github.com/vkust/PdfToAll/releases/download/v0.1.32/pdftoall-engines-1.0.9-windows-x64.zip`
   — **1 812 621 609 Б**, SHA-256
   `625c6b92c61210b3ea545d65895d0bab4ab4774e097935c9876adc1b8b539bc6`
   (`.sha256`, 106 Б). Range-проверка удалённого ZIP подтвердила внутри
   `pdftoall 0.1.32` и `/unidoc-pack` endpoints; старый pack 1.0.8 на `v0.1.31`
   отдаёт `/unidoc-pack` → 404 (UI показывает «Обновите OCR-движки (engine pack)…»).
3. **UniDoc v0.2.0 опубликован, SHA закреплён:** CI-ассет
   `unidoc-engine-0.2.0-windows-x64.zip` — **43 442 649 Б**, SHA-256
   `b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50`;
   константа `UNIDOC_PACK_SHA256` заполнена (подробности — в следующем разделе).
4. **Live CDP/API-проверка выполнена (2026-12-24):** backend из engine pack 1.0.9
   (`pack109\python\python.exe -m pdftoall serve`) + UI `desktop/web` + Edge headless CDP:
   `/health` 0.1.32 `engines.unidoc=false` → установка из UI с реального релизного URL
   `v0.2.0` (сверка закреплённого SHA, ~9 с) → `Установлен движок UniDoc v0.2.0`,
   пункт `unidoc` включился, `/health` `unidoc=true` → конвертация `quarterly-review.pdf`
   в `auto` (UniDoc) дала вкладки DOCX/XLSX/PPTX/MD и MD-предпросмотр с «Quarterly
   Operations Review» → удаление из UI: `unidoc=false`, пункт снова disabled. Старый
   pack 1.0.8 (`127.0.0.1:8765/unidoc-pack`) подтверждён как HTTP 404.
5. **Тесты:** PdfToAll `pytest -q -o addopts=""` — **240 passed, 1 skipped** с
   `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH` (238 passed, 3 skipped без
   бинарника), `ruff`/`node --check`/`version.py --check --tag 0.1.32` чистые;
   `unidoc-engine` — **256 passed** (`cargo test --workspace --locked`).

**Обновление 0.1.33 / engine pack 1.0.10 (24.12.2026):** исправлены залипание кнопки
удаления/обновления OCR-движков после установки/удаления и дублирование таблиц фоновым слоем в
flow-DOCX; live-проверка установленной 0.1.33: обновление pack 1.0.9→1.0.10 из UI (кнопка сразу
enabled без reload), `/health` `0.1.33` + UniDoc `0.2.0`, `auto` на `quarterly-review.pdf` даёт
чистый DOCX-предпросмотр (в DOCX 0 медиа/якорей, 2 таблицы), OCR `scan_udhr_ru.pdf` через UniDoc —
8,9 с. Подробности — в `AGENTS.md`.

**Обновление 0.1.35 / UniDoc 0.2.2 / engine pack 1.0.12 (25.12.2026):** очередная сверка с
оригиналами на `Условия полетов в арктике 2022 год.pdf` и `document_1.pdf`. UniDoc 0.2.2: loose-границы
глифов (с fallback на tight) и `baseline` строк из PDFium, `marker_body_x` для списков, многострочные
повёрнутые заголовки таблиц с сохранением позиционных пробелов, `TableCell.valign`/`line_pitch` и
исправленное выравнивание flush-left ячеек. PdfToAll 0.1.35: flow-DOCX привязан к baseline и
межстрочному шагу PDF (без дрейфа), не дублирует маркеры списков (`- …`), симметрично центрирует
заголовки, ставит таблицы по исходному x (`tblInd` компенсирует левое поле первой ячейки), сохраняет
колонтитулы и точные переносы; layout-DOCX обновлён под новую геометрию UniDoc. Проверено: арктическое
пособие — 76 страниц в flow и layout, `document_1` — 2 страницы; таблицы стр. 28/29/51, TOC, поля формы,
повёрнутые шапки и подписи совпадают с оригиналом; Python-тесты (включая новые `test_flow_geometry.py`)
и Rust-тесты зелёные, `ruff`/`node --check`/`cargo fmt`/`cargo clippy` чистые. Ассеты: UniDoc v0.2.2
(`unidoc-engine-0.2.2-windows-x64.zip`, 43 460 329 Б, SHA-256 `5c3eb80e…b508fa91`, run `51702969303`);
engine pack 1.0.12 (`pdftoall-engines-1.0.12-windows-x64.zip`, 1 812 651 052 Б, SHA-256
`21ca4932…622f7dcf`, workflow run `51705579147`); PdfToAll v0.1.35 (тег `v0.1.35`, run `51704803268`).

**Обновление 0.1.34 / UniDoc 0.2.1 / engine pack 1.0.11 (25.12.2026):** улучшено форматирование по
реальным файлам: `Условия полетов в арктике 2022 год.pdf` и `document_1.pdf`. В UniDoc 0.2.1 исправлены
склейка абзацев по плотным ink-bbox, сборка строк TOC, разрывы полей формы/колонок, многострочные
вертикальные шапки и justify-выравнивание ячеек; в PdfToAll 0.1.34 — интерлиньяж/кегль ячеек, отсутствие
положительного трекинга на разрывах, ширина flow-строк и 2-строчные justify-блоки. Live: NSIS 0.1.34,
pack 1.0.11 и UniDoc 0.2.1 установлены из UI; `/health` `0.1.34` (все движки true); Word-рендер
flow/layout арктики — 76 стр., `document_1` — 2 стр.; тесты Rust 262, PdfToAll 242 passed/1 skipped.

### Публикация релиза UniDoc и закрепление SHA (выполнено 2026-12-24)

Релиз `v0.2.0` опубликован, CI-ассет и SHA-256 закреплены в PdfToAll. Для
истории: локальный zip GNU-сборки (43 213 751 Б, SHA-256
`8f06c8dbd60df63a085df789b914a6930f8f6fc40927bf118932394ef848798a`) **нельзя**
использовать как пин для CI-ассета — release workflow собирает MSVC-бинарник с
другим SHA-256.

1. **Релиз опубликован CI:** тег `v0.2.0` в `unidoc-engine` запустил
   `.github/workflows/release.yml` (fmt/clippy/тесты/deny, release-сборка MSVC,
   `package.ps1`, `verify_package.py`, smoke-тест распакованного архива,
   загрузка и `gh release create`). Опубликованный ассет:
   `https://github.com/vkust/unidoc-engine/releases/download/v0.2.0/unidoc-engine-0.2.0-windows-x64.zip`
   — **43 442 649 Б**; `.zip.sha256` содержит
   `b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50  unidoc-engine-0.2.0-windows-x64.zip`.
2. **SHA CI-ассета получен из релиза** (команда для аудита/повтора):
   ```powershell
   gh release download v0.2.0 -R vkust/unidoc-engine -p "unidoc-engine-0.2.0-windows-x64.zip.sha256" -D "$env:TEMP\unidoc-rel"
   Get-Content "$env:TEMP\unidoc-rel\unidoc-engine-0.2.0-windows-x64.zip.sha256"
   ```
3. **SHA закреплён в PdfToAll:** `UNIDOC_PACK_SHA256 = "b80dbd97…c2e50"` в
   `src/pdftoall/unidoc_pack.py`; обновлены `docs/unidoc.md`, `AGENTS.md`,
   README. Тест `tests/test_unidoc_pack.py::test_constants_and_default_status`
   проверяет точный SHA и `install_available: true` на Windows по умолчанию;
   тесты переопределения пустым/невалидным SHA через `monkeypatch`/env
   сохранены. Прогоны: `pytest -q -o addopts=""` — **240 passed, 1 skipped** с
   `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH` (238 passed,
   3 skipped без бинарника), `ruff check`/`node --check` чистые,
   `python packaging/version.py --check --tag 0.1.32` → `version ok: 0.1.32`.
   Установка из UI/API на Windows x64 теперь работает по умолчанию без
   env-переменных.
4. **Live-проверка на реальном URL (выполнена 2026-12-24):** backend из engine
   pack 1.0.9 + UI + Edge CDP: установка с релизного URL `v0.2.0` (сверка SHA),
   удаление и конвертация в `auto` → UniDoc; старый pack 1.0.8 отдаёт 404 на
   `/unidoc-pack` (UI показывает «Обновите OCR-движки (engine pack)…»).
   Подробности — в разделе «Состояние на 2026-12-24» выше.

**Локальная/офлайн-установка (dev/тесты, в обход релизного URL):** распакуйте
доверенный архив в каталог пакета (по умолчанию `%LOCALAPPDATA%\PdfToAll\unidoc`)
и создайте рядом файл `VERSION` с текстом `0.2.0` (без него статус покажет
`update_available: true`). Для локальной проверки через UI/API можно задать
`PDFTOALL_UNIDOC_PACK_URL=file:///C:/.../unidoc-engine-0.2.0-windows-x64.zip` и
`PDFTOALL_UNIDOC_PACK_SHA256=<SHA локального zip>` (для GNU-архива выше —
`8f06c8db…`). Можно также распаковать в любой каталог и задать
`PDFTOALL_UNIDOC_DIR` или `UNIDOC_ENGINE_BIN` на сам exe; DLL и `models/`
ищутся рядом с exe. Ручная распаковка не проверяет SHA-256/zip-лимиты —
используйте только доверенный архив.

## Сборка бинарника и модели

Все команды ниже — из корня соседнего репозитория `unidoc-engine`
(`C:\Users\vkust\Yandex.Disk\projects\unidoc-engine`; пути можно подставить свои).
`cargo`/`rustc` обычно лежат в `%USERPROFILE%\.cargo\bin`.

```powershell
$cargo = "$env:USERPROFILE\.cargo\bin\cargo.exe"
$env:CARGO_TARGET_DIR = "$env:TEMP\opencode\unidoc-target"
$env:CARGO_PROFILE_DEV_DEBUG = "0"; $env:CARGO_PROFILE_TEST_DEBUG = "0"; $env:CARGO_PROFILE_RELEASE_DEBUG = "0"
$env:CARGO_INCREMENTAL = "0"
$env:ORT_DYLIB_PATH = "$env:TEMP\opencode\ort-win-x64-1.31.0\onnxruntime-win-x64-1.31.0\lib\onnxruntime.dll"
$env:ORT_LIB_PATH = Split-Path $env:ORT_DYLIB_PATH
$env:UNIDOC_MODELS_DIR = "C:\Users\vkust\Yandex.Disk\projects\unidoc-engine\models"
& $cargo fmt --all -- --check
& $cargo clippy --locked --workspace --all-targets -- -D warnings
& $cargo test --workspace --locked
& $cargo deny check licenses bans advisories
& $cargo build --release --locked -p unidoc-cli
```

Модели OCR не коммитятся в git (в репозитории только `models/manifest.json` с
размерами и SHA-256). Скачать и проверить 8 файлов (29 694 871 Б; включая
fallback `rec_en.onnx` + `en_dict.txt`):

```powershell
python scripts\fetch_models.py --out models
# повторный запуск идемпотентен, файлы сверяются по SHA-256
```

Сборка и независимая проверка архива (18 файлов: exe, 3 DLL, лицензии/README,
manifest/README моделей и 8 файлов моделей; `docs/benchmark.md` намеренно не
входит в архив):

```powershell
powershell -File scripts\package.ps1 -Version 0.2.0 -OrtLibPath $env:ORT_LIB_PATH
python scripts\verify_package.py dist\unidoc-engine-0.2.0-windows-x64.zip --version 0.2.0
```

Фактические результаты: **опубликованный CI-ассет `v0.2.0`** (MSVC, релиз
2026-12-24) — `unidoc-engine-0.2.0-windows-x64.zip`, **43 442 649 Б**, 18
записей, SHA-256
`b80dbd97281c1a5741b2115f26737400066068093d3883566e8008a1ea3c2e50` (закреплён
в `UNIDOC_PACK_SHA256`). Локальная GNU-сборка (не релизный ассет, для
сравнения/разработки): `dist\unidoc-engine-0.2.0-windows-x64.zip` —
**43 213 751 Б (41.21 MiB)**, 18 записей, SHA-256
`8f06c8dbd60df63a085df789b914a6930f8f6fc40927bf118932394ef848798a`.
Скрипт проверяет размер/SHA-256 моделей, лицензии/ссылки, лимит 100 MiB и
детерминирован (фиксированный timestamp записей). После распаковки в чистый
каталог без env-переменных: `--version` → `unidoc-engine 0.2.0`; цифровой
`01_digital_report.pdf` — 136 мс, 2 стр., 576 символов, schema
`pdftoall-document/1`; скан `05_scan_cyrillic.pdf` (A4, 200 dpi) — 3.44 с,
168 символов, 0 ошибок. Пик памяти: arctic 76 стр. — 35.44 МБ, A4-скан 200 dpi —
283.4 МБ (бюджет ≤ 500 МБ). Для запуска OCR нужны `onnxruntime.dll` и
`onnxruntime_providers_shared.dll` 1.31.0 (или `ORT_DYLIB_PATH`), `pdfium.dll`
ищется рядом с exe; модели — `--models-dir`, `UNIDOC_MODELS_DIR`, `models\`
рядом с exe.

## Запуск и ошибки

```powershell
$env:UNIDOC_ENGINE_BIN = "$env:TEMP\opencode\unidoc-target\release\unidoc-engine.exe"
$env:UNIDOC_MODELS_DIR = "C:\Users\vkust\Yandex.Disk\projects\unidoc-engine\models"
$env:ORT_DYLIB_PATH = "$env:TEMP\opencode\ort-win-x64-1.31.0\onnxruntime-win-x64-1.31.0\lib\onnxruntime.dll"

pdftoall engines
pdftoall convert samples\quarterly-review.pdf -o out -e unidoc -f docx,md --docx-mode flow
pdftoall convert page1.png -o out -e unidoc -f docx,xlsx,pptx,md
```

В API то же самое: `engine=unidoc` в `/convert` или `/jobs`; `/health` отдаёт
`engines.unidoc: true|false`; UI включает/отключает пункт `unidoc` по этому
полю и по установленному пакету.

Ошибки движка не роняют процесс трейсбеком:

- `unidoc engine binary not found ...` — бинарник не найден (`EngineError`);
- `unidoc failed (exit 3): ...` — ошибка OCR/моделей (в хвосте stderr движка
  есть подсказка про `scripts/fetch_models.py`/`UNIDOC_MODELS_DIR`,
  `EngineError`, API 501); код 1 — JSON/IO;
- код выхода 2 (битый/зашифрованный PDF, неподдерживаемая/плохая картинка)
  адаптер превращает в `PDFInputError` с очищенным сообщением движка: API
  `/convert` отвечает **422**, CLI — код 2, а UI переводит ошибку на русский в
  карточке задания;
- `unidoc engine timed out after 600s` (или `UNIDOC_TIMEOUT`s), `unidoc returned
  invalid JSON: ...` (включая `NaN`/`Infinity`), `unsupported unidoc schema ...`,
  `unsupported unidoc block kind ...` / `missing kind`, `invalid unidoc contract:
  block.ocr_line must never be true`, `invalid unidoc bbox: non-finite value`,
  `invalid unidoc image data: ...` — `EngineError`.

## Бенчмарки и отчёты

Отчёты и JSON в репозитории PdfToAll (перегенерированы в финале Phase 2,
2026-12-24):

- `docs/unidoc_phase2_gate.md` — гейты Phase 2 (PASS); `docs/unidoc_phase2_baseline.md`
  — исходная точка до Phase 2 (FAIL);
  `benchmarks/unidoc_phase2_results.json` / `benchmarks/unidoc_phase2_baseline.json`;
- `docs/unidoc_synthetic_benchmark.md` / `benchmarks/unidoc_synthetic_results.json`:
  unidoc 7/7, avg F1/order 0.9947/0.9947, recall 1.000, cell acc 0.9875, 7.866 с;
- `docs/unidoc_ocr_benchmark.md` / `benchmarks/unidoc_ocr_results.json`:
  `--check` exit 0, 8/8, clean avg OCR F1 0.9927 / order 0.9875, 50.001 с;
- `docs/unidoc_public_benchmark.md` / `benchmarks/unidoc_public_results.json`:
  unidoc 7/7, 18.119 с, 89 717 символов, 8 таблиц; native 7/7, 12.969 с,
  10 таблиц; `auto` 7/7 без изменений;
- `docs/unidoc_dirty_benchmark.md`, `docs/unidoc_camera_benchmark.md`,
  `docs/unidoc_handwriting_benchmark.md` (+ JSON): 0.9698/0.8847,
  0.9617/0.9147, 0.5848/0.5363;
- `unidoc-engine/docs/benchmark.md` — полные таблицы, упаковка, память,
  ограничения и воспроизведение.

Команды воспроизведения (из корня PdfToAll в venv, `UNIDOC_ENGINE_BIN`/
`UNIDOC_MODELS_DIR`/`ORT_DYLIB_PATH` заданы):

```powershell
python benchmarks\unidoc_phase2_gate.py --bin $env:UNIDOC_ENGINE_BIN `
  --json benchmarks\unidoc_phase2_results.json --markdown docs\unidoc_phase2_gate.md
python benchmarks\unidoc_gate.py --bin $env:UNIDOC_ENGINE_BIN

python benchmarks\run_public_benchmark.py --manifest benchmarks\ocr_corpus.json `
  --engines unidoc --max-pages 2 --no-warmup --check --min-f1 0.95 --min-order 0.95 `
  --check-engines unidoc --title "UniDoc OCR benchmark" `
  --markdown docs\unidoc_ocr_benchmark.md --json benchmarks\unidoc_ocr_results.json
python benchmarks\run_benchmark.py --engines native,unidoc `
  --markdown docs\unidoc_synthetic_benchmark.md --json benchmarks\unidoc_synthetic_results.json
python benchmarks\run_public_benchmark.py --engines native,unidoc --max-pages 4 --no-warmup `
  --title "UniDoc public benchmark" --markdown docs\unidoc_public_benchmark.md `
  --json benchmarks\unidoc_public_results.json

python benchmarks\run_public_benchmark.py --manifest benchmarks\dirty_corpus.json `
  --ids dirty_udhr_en,dirty_udhr_ru,dirty_udhr_fr,dirty_udhr_es --engines unidoc `
  --max-pages 1 --no-warmup --title "UniDoc dirty scans" `
  --markdown docs\unidoc_dirty_benchmark.md --json benchmarks\unidoc_dirty_results.json
python benchmarks\run_public_benchmark.py --manifest benchmarks\camera_corpus.json `
  --ids camera_udhr_en,camera_udhr_ru,camera_udhr_fr,camera_udhr_es --engines unidoc `
  --max-pages 1 --no-warmup --title "UniDoc camera scans" `
  --markdown docs\unidoc_camera_benchmark.md --json benchmarks\unidoc_camera_results.json
python benchmarks\run_public_benchmark.py --manifest benchmarks\handwriting_corpus.json `
  --engines unidoc --no-warmup --title "UniDoc handwriting" `
  --markdown docs\unidoc_handwriting_benchmark.md --json benchmarks\unidoc_handwriting_results.json
```

Если запускать `run_benchmark.py`/`run_public_benchmark.py` в консоли с
cp1251 и в отчёте есть символ `→`, задайте `PYTHONUTF8=1` (иначе печать упадёт
`UnicodeEncodeError`, хотя файлы уже могут быть записаны).

## Ограничения

- `auto` использует `unidoc`, только если пакет/бинарник уже установлен
  (`available_engines()["unidoc"]`); сам `auto` ничего не скачивает и не ставит,
  движок не входит в engine pack. С Phase 2 (v0.2.0) пакет устанавливается
  отдельно из UI/API (см. «Установка пакета UniDoc»); релиз `v0.2.0`
  опубликован, его SHA-256 закреплён в `UNIDOC_PACK_SHA256`, поэтому установка
  на Windows x64 работает по умолчанию без env (override — `PDFTOALL_UNIDOC_PACK_URL`/
  `PDFTOALL_UNIDOC_PACK_SHA256`). Без пакета/бинарника (или после его удаления)
  `auto` работает как раньше (`native`/`docling`/`marker`).
- Рукописный текст остаётся самым слабым местом OCR (F1 0.5848/order 0.5363
  на Gettysburg Address; порог пройден с небольшим запасом); на dirty/camera
  UDHR средние 0.87–0.99 по языкам (русские сканы сложнее: dirty
  0.9223/0.7290, camera 0.8737/0.7221). Fallback `rec_en` включается только
  для не-кириллических строк с уверенностью < 0.88; другие письменности не
  поддерживаются.
- Таблицы: публичный гейт 0.80 — структурный максимум при запрете ложных
  таблиц (5 из 10 «таблиц» native — панели рисунка BERT; UniDoc обязан давать
  0 на arXiv/UDHR). Безлинейные таблицы ищутся консервативно; сложные
  нестандартные формы могут не распознаваться или дробиться.
- TIFF: поддерживаются 8/16-бит RGB/RGBA/Gray/GrayA и 1-битные
  bilevel-сканы Group4/PackBits/LZW; Group3/Fax3 и palette-indexed TIFF
  `tiff`-крейтом не поддерживаются (конвертируйте в Group4/RGB/grayscale).
- Пустые и короткие цифровые страницы (без растра скана) остаются цифровыми и
  не загружают OCR-модели; низкотекстовые страницы с крупным растровым
  изображением уходят в OCR.
- Только CPU-инференс ONNX Runtime; GPU не используется. Изображения в JSON —
  base64 (`data_b64`), поэтому большие сканы дают крупный JSON; таймаут одного
  вызова — 600 с (`UNIDOC_TIMEOUT`). Пик RAM: ~35 МБ (arctic 76 стр.),
  ~283 МБ (A4 200 dpi скан, бюджет 500 МБ).
- `Block.ocr_line` движок не выставляет: блоки уже логические (`heading`,
  `paragraph`, `bullet`, `caption`, `table`, `image`, `footer`) со
  строками/ранами.
- Предпросмотр в оболочке для `unidoc` общий: исходный файл + стандартные
  рендеры DOCX/XLSX/PPTX/MD; отдельного визуального рендерера у движка нет.

## Решение по `auto`

Одобрено пользователем и реализовано 2026-12-24 (Этапы A+B1+C мемо
[`docs/superpowers/specs/2026-12-24-unidoc-auto-decision.md`](superpowers/specs/2026-12-24-unidoc-auto-decision.md)).
`auto` проверяет только `available_engines()` (никаких скачиваний/установок
пакета или моделей) и не делает retry/fallback при ошибке парса: ошибки ввода
(`PDFInputError`) и движка (`EngineError`) остаются ошибками, fallback — только
при отсутствии движка.

- **Простые цифровые PDF** (`scanned=false`, `columns==1`, без доминирующей
  merged-формы): `unidoc`, если доступен, иначе `native` (как без пакета).
- **Формы с доминирующей merged-таблицей** (`detect()["dominant_merged_table"]`):
  всегда `native`, даже если установлены `unidoc`/`docling`/`marker`, — до
  отдельной проверки точности вёрстки на формах (W-9, `document_1`, `Protokol_BD`).
- **Многоколоночные PDF** (`multi_column=true`): `docling` → `marker` → `unidoc`
  → `native`.
- **Сканы и изображения** (вариант B1): `marker` → `unidoc` → `docling` → ошибка
  `EngineError` про отсутствие OCR-движка (с упоминанием engine pack и
  UniDoc-пакета). Изображения при `unidoc` разбираются по исходному пути, без
  временного PDF. `marker` остаётся первым при установленном engine pack (выше
  качество на чистом OCR и рукописи).

Удаление UniDoc-пакета/бинарника возвращает прежний `auto`
(`native`/`docling`/`marker`).
