# UniDoc (Rust) — экспериментальный движок `unidoc`

`unidoc` — отдельный локальный движок разбора PDF и изображений, написанный на Rust
(репозиторий `vkust/unidoc-engine`, лицензия MIT; локально лежит рядом с PdfToAll в
`..\unidoc-engine`). Он разбирает цифровые PDF, сканы и отдельные изображения в JSON-контракт
`pdftoall-document/1`, а PdfToAll вызывает его как дочерний процесс
(`unidoc-engine parse <файл> --json`) и переводит JSON в обычную модель `Document`.
Дальше работают те же Python-рендереры DOCX / XLSX / PPTX / Markdown — для них движок
ничем не отличается от `native`/`docling`/`marker`.

**Статус Phase 1 (2026-12-23):** движок готов к явному использованию: гейты
качества пройдены, release-бинарник упаковывается `scripts/package.ps1` в
самодостаточный zip (exe + `onnxruntime*.dll` + `pdfium.dll` + модели OCR,
34.2 МиБ, распаковка и запуск без репозитория проверены). Движок **не входит**
в engine pack и в `auto`: `auto` по-прежнему выбирает только `native` /
`docling` / `marker`. Включайте `unidoc` явно: `-e unidoc` в CLI,
`engine=unidoc` в API или пункт `unidoc — UniDoc (Rust, экспериментальный)` в
списке движков десктоп-оболочки. Когда бинарник не найден, пункт в UI
отключается и показывается подсказка.

**Статус Phase 2 (2026-12-24):** пакет UniDoc **v0.2.0** (~41 МБ) устанавливается из
десктоп-оболочки блоком «Движок UniDoc (Rust, ~41 МБ)» или через локальный API
(`GET /unidoc-pack`, `POST /unidoc-pack/install`, `DELETE /unidoc-pack`). Релизный
ассет `unidoc-engine-0.2.0-windows-x64.zip` и закреплённый CI-сборкой SHA-256 ещё
ожидают публикации релиза `v0.2.0` (Task 11): до этого константа
`UNIDOC_PACK_SHA256` в сборке пустая, и установка по умолчанию отказывает с
понятной ошибкой, пока SHA-256 не задан явно. `auto` и engine pack не изменились:
`unidoc` по-прежнему включается только явно.

Что движок умеет в Phase 1:

- цифровые PDF: текст, строки/раны со стилями, заголовки, абзацы, списки, таблицы с
  объединениями/заливками/границами, колонки и порядок чтения, картинки;
- сканы: OCR через компактные ONNX-модели PP-OCRv5 (кириллица + латиница, CPU, офлайн);
  если OCR выключен, страница остаётся картинкой; пустые/короткие цифровые страницы
  (титулы, подписи, разделители) без растрового скана остаются цифровыми и не требуют
  моделей OCR;
- отдельные изображения PNG/JPEG/WebP/BMP/TIFF/GIF: EXIF-поворот, прозрачность,
  многостраничные TIFF/GIF, 1-битные bilevel-TIFF (Group4/PackBits/LZW), раскладка на A4;
  адаптер передаёт движку **исходный файл**, без обёртки во временный PDF
  (Group3/Fax3 и palette-indexed TIFF не поддерживаются `tiff`-крейтом — конвертируйте
  в Group4/RGB/grayscale).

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
`state.engines`, доступность пункта `unidoc` в списке движков и подсказку. Ошибки
бэкенда (например, незакреплённый SHA-256, несовпадение контрольной суммы,
недоступность сети) показываются в статусе блока и тостом.

**API:**

| Метод и путь | Назначение |
|---|---|
| `GET /unidoc-pack` | статус без сети: `{installed, version, expected_version, update_available, path, engine_path, error, engines}` (`engines` — свежий снимок `/health`, в т.ч. `engines.unidoc`) |
| `POST /unidoc-pack/install` | скачать, проверить SHA-256, безопасно распаковать и атомарно заменить пакет; выполняется в threadpool. Ошибки: `400` — небезопасный URL/пустой или некорректный SHA-256; `409` — установка/удаление уже идёт; `502` — сеть/проверка/распаковка/замена |
| `DELETE /unidoc-pack` | удалить каталог пакета (идемпотентно), вернуть статус; `409` при параллельной операции |

**Переменные окружения установщика:**

| Переменная | Назначение |
|---|---|
| `PDFTOALL_UNIDOC_DIR` | каталог установки пакета (по умолчанию `%LOCALAPPDATA%\PdfToAll\unidoc`) |
| `PDFTOALL_UNIDOC_PACK_URL` | переопределить URL архива. По умолчанию — https-ассет GitHub Release `v0.2.0` (`UNIDOC_PACK_URL`). `file://` разрешён только через эту переменную (тесты/разработка); `http://`, `ftp://` и прочие схемы отклоняются до сети |
| `PDFTOALL_UNIDOC_PACK_SHA256` | переопределить закреплённый SHA-256 архива (64 hex-символа). Нужен, пока `UNIDOC_PACK_SHA256` в сборке пуст (до публикации релизного ассета). Без закреплённого SHA установка отказывает **до** обращения к сети |

**Что делает установщик (`src/pdftoall/unidoc_pack.py`, только stdlib):**

1. Проверяет URL (только `https`, либо `file://` из env-переопределения) и
   закреплённый SHA-256 (ровно 64 hex); при пустом/неверном SHA бросает
   `UnidocPackConfigError` (HTTP 400) без сетевых запросов.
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

Порядок поиска бинарника в `engines._unidoc_bin()`: существующий
`UNIDOC_ENGINE_BIN` → exe установленного пакета (`PDFTOALL_UNIDOC_DIR` или
`%LOCALAPPDATA%\PdfToAll\unidoc\unidoc-engine.exe`) → `PATH`
(`unidoc-engine`/`unidoc-engine.exe`) → рядом с `sys.executable`. Поэтому после
установки/удаления из UI `/health` и `engines.unidoc` обновляются автоматически
без перезапуска API.

**Офлайн/ручная установка:** распакуйте доверенный архив
`unidoc-engine-0.2.0-windows-x64.zip` в каталог пакета (по умолчанию
`%LOCALAPPDATA%\PdfToAll\unidoc`) и создайте рядом файл `VERSION` с текстом
`0.2.0` (без него статус покажет `update_available: true` и предложит обновление).
Можно также распаковать в любой каталог и задать `PDFTOALL_UNIDOC_DIR` (или
`UNIDOC_ENGINE_BIN` на сам exe); DLL и `models/` ищутся рядом с exe. Ручная
распаковка не проверяет SHA-256/zip-лимиты — используйте только архив из
официального релиза. После публикации релиза `v0.2.0` закрепите SHA-256
CI-ассета в `UNIDOC_PACK_SHA256` (`src/pdftoall/unidoc_pack.py`) — тогда установка
из UI/API заработает без env-переменных.

## Сборка бинарника и модели

Все команды ниже — из корня соседнего репозитория `unidoc-engine`
(пути можно подставить свои). `cargo`/`rustc` обычно лежат в `%USERPROFILE%\.cargo\bin`.

```powershell
$cargo = "$env:USERPROFILE\.cargo\bin\cargo.exe"
$env:CARGO_TARGET_DIR = "$env:TEMP\opencode\unidoc-target"
cd C:\Users\vkust\Yandex.Disk\projects\unidoc-engine
& $cargo build --release -p unidoc-cli
# бинарник: $env:CARGO_TARGET_DIR\release\unidoc-engine.exe
```

Модели OCR не коммитятся в git (в репозитории только `models/manifest.json` с размерами и
SHA-256). Скачать и проверить их:

```powershell
python scripts\fetch_models.py --out models
# повторный запуск идемпотентен, файлы сверяются по SHA-256
```

Готовый архив с `unidoc-engine.exe`, `onnxruntime.dll`,
`onnxruntime_providers_shared.dll`, `pdfium.dll`, `LICENSE`, `README.md` и
моделями OCR рядом с exe собирается в `unidoc-engine` командой:

```powershell
$env:ORT_LIB_PATH = "$env:TEMP\opencode\ort-win-x64-1.31.0\onnxruntime-win-x64-1.31.0\lib"
powershell -File scripts\package.ps1 -Version 0.1.0 -OrtLibPath $env:ORT_LIB_PATH
# dist\unidoc-engine-0.1.0-windows-x64.zip (34.2 МиБ, 17 файлов, включая THIRD_PARTY_LICENSES.txt и docs/)
```

Скрипт проверяет размер/SHA-256 моделей из manifest, печатает SHA-256 архива
и падает при размере > 100 МиБ. Для установки распакуйте архив в любой
каталог (например `%LOCALAPPDATA%\PdfToAll\engines\unidoc`) и укажите
`UNIDOC_ENGINE_BIN` на `unidoc-engine.exe` — модели и DLL ищутся рядом с exe,
переменные `ORT_DYLIB_PATH`/`UNIDOC_MODELS_DIR` не обязательны. `pdfium.dll`
загружается из каталога exe (fallback — встроенный кэш `pdfium-bundled`), а
`onnxruntime.dll` — лениво только при OCR. Замеры распакованного архива:
`--version` 0.1.0, цифровой PDF — 48.9–56.6 мс (медиана 51.5 мс) после
холодного старта (первый запуск 162.2 мс), пик RAM 20.9 МиБ; скан A4
200 dpi — 3.27 с, пик RAM 271.3 МиБ (лимит 500 МиБ). В архив также входят
`THIRD_PARTY_LICENSES.txt` (полные тексты MIT/BSD-3/Apache-2.0), `docs/licenses.md`
и `docs/benchmark.md`.

Движок ищет `manifest.json`/модели в порядке: `--models-dir`, переменная
`UNIDOC_MODELS_DIR`, `<каталог exe>\models`, `<каталог exe>\..\models`, `.\models`.
Если моделей нет, сканированные страницы/изображения дают понятную ошибку
(`run scripts/fetch_models.py or set UNIDOC_MODELS_DIR`), а не пустой результат.

## Переменные окружения PdfToAll

| Переменная | Назначение |
|---|---|
| `UNIDOC_ENGINE_BIN` | полный путь к бинарнику `unidoc-engine.exe` (имеет приоритет, если файл существует). Если не задана или файл не найден, PdfToAll берёт exe установленного пакета UniDoc (`PDFTOALL_UNIDOC_DIR` / `%LOCALAPPDATA%\PdfToAll\unidoc`), затем ищет `unidoc-engine` / `unidoc-engine.exe` в `PATH`, затем рядом с `sys.executable` (у установленной оболочки — рядом с `pdftoall-api`/Python). |
| `UNIDOC_MODELS_DIR` | каталог с `manifest.json` и ONNX-моделями; пробрасывается движку без изменений. Удобно указывать, если бинарник лежит не рядом с папкой `models`. |
| `UNIDOC_TIMEOUT` | таймаут одного вызова `unidoc-engine parse` в секундах (по умолчанию 600). Некорректное/неположительное значение молча откатывается к 600. |
| `PDFTOALL_UNIDOC_DIR` | каталог установки UniDoc-пакета (по умолчанию `%LOCALAPPDATA%\PdfToAll\unidoc`); используется статусом, установщиком/удалением и поиском exe. |
| `PDFTOALL_UNIDOC_PACK_URL` | переопределение URL архива UniDoc-пакета (в тестах/разработке допускается `file://`; по умолчанию https-ассет релиза). |
| `PDFTOALL_UNIDOC_PACK_SHA256` | переопределение закреплённого SHA-256 архива UniDoc-пакета (64 hex); необходимо, пока константа `UNIDOC_PACK_SHA256` пустая до публикации релиза. |
| `PDFTOALL_OCR_LANG` | стандартная переменная PdfToAll для языков OCR (`ru,en` по умолчанию); адаптер передаёт движку всё окружение как есть. В Phase 1 `unidoc-ocr` сам выбирает кириллическую/латинскую распознавательную модель по каждому боксу, поэтому переменная на него пока не влияет (на `docling` влияет как раньше). |

Бинарник и модели также можно положить в `%LOCALAPPDATA%\PdfToAll\unidoc` (или
другой каталог из `PDFTOALL_UNIDOC_DIR`) — см. раздел «Установка пакета UniDoc»
выше; engine pack для `unidoc` не требуется.

## Запуск

```powershell
$env:UNIDOC_ENGINE_BIN = "$env:TEMP\opencode\unidoc-target\release\unidoc-engine.exe"
$env:UNIDOC_MODELS_DIR = "C:\Users\vkust\Yandex.Disk\projects\unidoc-engine\models"

# доступность движков (unidoc available / not installed)
pdftoall engines

# цифровой PDF: редактируемый DOCX (flow) + Markdown
pdftoall convert samples\quarterly-review.pdf -o out -e unidoc -f docx,md --docx-mode flow

# скан или одиночное изображение (нужны модели OCR)
pdftoall convert page1.png -o out -e unidoc -f docx,xlsx,pptx,md
```

В API то же самое: `engine=unidoc` в `/convert` или `/jobs`. `/health` отдаёт
`engines.unidoc: true|false`; UI включает/отключает пункт `unidoc` по этому полю.

Ошибки движка не роняют процесс трейсбеком:
- `unidoc engine binary not found ...` — бинарник не найден (`EngineError`);
- `unidoc failed (exit 3): ...` — ошибка OCR/моделей (в хвосте stderr движка есть подсказка
  про `scripts/fetch_models.py`/`UNIDOC_MODELS_DIR`, `EngineError`, API 501); код 1 — JSON/IO;
- код выхода 2 (битый/зашифрованный PDF, неподдерживаемая/плохая картинка) адаптер
  превращает в `PDFInputError` с очищенным сообщением движка: API `/convert` отвечает
  **422**, CLI — код 2, а UI переводит ошибку на русский в карточке задания;
- `unidoc engine timed out after 600s` (или `UNIDOC_TIMEOUT`s), `unidoc returned invalid JSON: ...`
  (включая `NaN`/`Infinity`), `unsupported unidoc schema ...`, `unsupported unidoc block kind ...`
  / `missing kind`, `invalid unidoc contract: block.ocr_line must never be true`,
  `invalid unidoc bbox: non-finite value`, `invalid unidoc image data: ...` — `EngineError`.

## Бенчмарки

Для `benchmarks/unidoc_gate.py` нужен `pypdf` (входит в dev-зависимости
`pip install -e ".[dev]"`). `benchmarks/run_public_benchmark.py` вызывает движки через общий `parse(..., engine=...)`,
поэтому `unidoc` работает как обычный движок в `--engines` (предварительно скачайте
корпус: `python benchmarks/fetch_public_corpus.py`). Указывайте отдельные `--markdown` и
`--json`, чтобы не перезаписать штатные отчёты `docs/public_benchmark.md` и
`benchmarks/public_results.json`:

```powershell
python benchmarks\run_public_benchmark.py --engines native,unidoc --max-pages 4 --no-warmup `
  --markdown "$env:TEMP\unidoc_public_benchmark.md" --json "$env:TEMP\unidoc_public_results.json"

# OCR-корпус (чистые сканы UDHR en/ru/fr/es)
python benchmarks\run_public_benchmark.py --manifest benchmarks\ocr_corpus.json `
  --engines unidoc --ids scan_udhr_en,scan_udhr_ru --max-pages 2 --no-warmup `
  --markdown "$env:TEMP\unidoc_ocr_benchmark.md" --json "$env:TEMP\unidoc_ocr_results.json"

# «грязные», «камерные» сканы и рукопись — тем же скриптом со своими манифестами
python benchmarks\run_public_benchmark.py --manifest benchmarks\dirty_corpus.json `
  --engines unidoc --max-pages 1 --no-warmup `
  --markdown "$env:TEMP\unidoc_dirty_benchmark.md" --json "$env:TEMP\unidoc_dirty_results.json"
```

`auto` при этом не меняется: `auto_choice` в отчёте по-прежнему считается по
`native`/`docling`/`marker`, а `unidoc` входит только в явный список `--engines`.

### Результаты Phase 1

Отчёты и JSON: `docs/unidoc_synthetic_benchmark.md` (`benchmarks/unidoc_synthetic_results.json`),
`docs/unidoc_ocr_benchmark.md` (`benchmarks/unidoc_ocr_results.json`),
`docs/unidoc_public_benchmark.md` (`benchmarks/unidoc_public_results.json`),
`docs/unidoc_dirty_benchmark.md`, `docs/unidoc_camera_benchmark.md`,
`docs/unidoc_handwriting_benchmark.md`.

- Синтетика (7 PDF): `unidoc` 7/7, text F1 0.994, order 0.994, table recall
  1.000, cell accuracy 0.988; все цифровые документы быстрее `native` и дают
  F1/order 1.000; сканы — F1 0.979.
- OCR-корпус UDHR (en/ru/fr/es, 2 стр.): `--check` exit 0, средние OCR
  F1 0.9927 / order 0.9875 (en 1.0/1.0, ru 0.9805/0.9596, fr 1.0/1.0,
  es 0.9904/0.9904).
- Публичный корпус (7 реальных PDF, 4 стр.): `unidoc` 7/7 без ошибок,
  17.4 с суммарно; `auto` не затронут.
- `benchmarks/unidoc_gate.py` exit 0: `quarterly-review` против native —
  F1/order 1.000, 3 стр., 2 таблицы; arXiv ResNet — 0.9931/0.9816,
  BERT — 0.9840/0.9744 против docling (порог 0.98/0.95); «Условия полетов в
  арктике 2022» — F1 0.9984 / order 0.9981, 76 стр., 3 таблицы (порог
  0.99/0.99). Отсутствующий arctic PDF по пути по умолчанию помечается
  `skipped: true` и не валит гейт; явно переданный несуществующий
  `--arctic <path>` — FAIL (exit 1), как и реальные нарушения порогов.
- Деградированные/камерные сканы и рукопись (без гейтов, для отчёта): средние
  OCR F1 0.129 (dirty), 0.114 (camera), 0.469 (Gettysburg); компактные
  PP-OCRv5-модели Phase 1 на них пока слабы — см. `Ограничения Phase 1`.
- Тесты: `cargo test --workspace` — 185 passed; PdfToAll `pytest -q` с
  `UNIDOC_ENGINE_BIN`/`UNIDOC_MODELS_DIR` — 178 passed, 1 skipped
  (LibreOffice); `ruff` и `node --check` чистые.

Тесты адаптера (юнит-тесты на фейковом `subprocess.run` + end-to-end, который
запускается только при найденном бинарнике):

```powershell
python -m pytest tests\test_unidoc_engine.py -q
```

## Ограничения Phase 1

- `auto` не использует `unidoc`; движок не входит в engine pack. С Phase 2
  (v0.2.0) пакет устанавливается отдельно из UI/API (см. «Установка пакета
  UniDoc» выше), а не через engine pack; до публикации релиза ассета в сборке
  пустой `UNIDOC_PACK_SHA256` и установка требует env-переопределения.
- Пустые и короткие цифровые страницы (без растра скана) остаются
  цифровыми и не загружают OCR-модели; низкотекстовые страницы с крупным
  растровым изображением по-прежнему уходят в OCR.
- TIFF: поддерживаются 8/16-бит RGB/RGBA/Gray/GrayA и 1-битные
  bilevel-сканы Group4/PackBits/LZW; Group3/Fax3 и palette-indexed TIFF
  `tiff`-крейтом не поддерживаются.
- Качество OCR на сложных/грязных сканах, камере и рукописи низкое (Phase 1:
  F1 0.02–0.22 на dirty/camera UDHR, 0.47 на рукописи), на чистых сканах
  UDHR — 0.98–1.0; движок не заменяет `native`/`docling`/`marker`.
- Распознавание таблиц: на реальных документах публичного корпуса найдено
  2 таблицы против 10 у native (срезы 4 стр.); на синтетике table recall
  1.000; векторные таблицы с объединениями/заливками, OCR-таблицы — базовые.
- Только CPU-инференс ONNX Runtime; GPU не используется.
- Изображения в JSON передаются base64 (`data_b64`), поэтому большие сканы дают
  крупный JSON и требуют памяти на процесс; таймаут одного вызова — 600 с.
- `Block.ocr_line` движок не выставляет: блоки уже логические (`heading`, `paragraph`,
  `bullet`, `caption`, `table`, `image`, `footer`) со строками/ранами.
- PDFium-рендер и встроенные PDFium-библиотеки поставляются вместе с бинарником;
  `pdfium.dll` и ONNX Runtime DLL входят в zip `dist/unidoc-engine-0.1.0-windows-x64.zip`
  (сам архив в git не коммитится). Для сборки нужны Rust 1.100.1 и ONNX
  Runtime 1.31.0 (для тестов/запуска OCR — `ORT_DYLIB_PATH` или DLL рядом с exe).
- Предпросмотр в оболочке для `unidoc` общий: исходный файл + стандартные рендеры
  DOCX/XLSX/PPTX/MD; отдельного визуального рендерера у движка нет.
