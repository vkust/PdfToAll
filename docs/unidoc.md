# UniDoc (Rust) — экспериментальный движок `unidoc`

`unidoc` — отдельный локальный движок разбора PDF и изображений, написанный на Rust
(репозиторий `vkust/unidoc-engine`, лицензия MIT; локально лежит рядом с PdfToAll в
`..\unidoc-engine`). Он разбирает цифровые PDF, сканы и отдельные изображения в JSON-контракт
`pdftoall-document/1`, а PdfToAll вызывает его как дочерний процесс
(`unidoc-engine parse <файл> --json`) и переводит JSON в обычную модель `Document`.
Дальше работают те же Python-рендереры DOCX / XLSX / PPTX / Markdown — для них движок
ничем не отличается от `native`/`docling`/`marker`.

**Статус:** экспериментальный (Phase 1). Движок не входит в engine pack и в `auto`:
`auto` по-прежнему выбирает только `native` / `docling` / `marker`. Включайте `unidoc`
явно: `-e unidoc` в CLI, `engine=unidoc` в API или пункт
`unidoc — UniDoc (Rust, экспериментальный)` в списке движков десктоп-оболочки.
Когда бинарник не найден, пункт в UI отключается и показывается подсказка.

Что движок умеет в Phase 1:

- цифровые PDF: текст, строки/раны со стилями, заголовки, абзацы, списки, таблицы с
  объединениями/заливками/границами, колонки и порядок чтения, картинки;
- сканы: OCR через компактные ONNX-модели PP-OCRv5 (кириллица + латиница, CPU, офлайн);
  если OCR выключен, страница остаётся картинкой;
- отдельные изображения PNG/JPEG/WebP/BMP/TIFF/GIF: EXIF-поворот, прозрачность,
  многостраничные TIFF/GIF, раскладка на A4; адаптер передаёт движку **исходный файл**,
  без обёртки во временный PDF.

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

Готовый архив с `unidoc-engine.exe` (если релиз опубликован) можно взять в GitHub Releases
репозитория `vkust/unidoc-engine`; распакуйте бинарник и модели рядом (`models\` рядом с
exe) или укажите пути через `UNIDOC_ENGINE_BIN` и `UNIDOC_MODELS_DIR`.

Движок ищет `manifest.json`/модели в порядке: `--models-dir`, переменная
`UNIDOC_MODELS_DIR`, `<каталог exe>\models`, `<каталог exe>\..\models`, `.\models`.
Если моделей нет, сканированные страницы/изображения дают понятную ошибку
(`run scripts/fetch_models.py or set UNIDOC_MODELS_DIR`), а не пустой результат.

## Переменные окружения PdfToAll

| Переменная | Назначение |
|---|---|
| `UNIDOC_ENGINE_BIN` | полный путь к бинарнику `unidoc-engine.exe` (имеет приоритет, если файл существует). Если не задана, PdfToAll ищет `unidoc-engine` / `unidoc-engine.exe` в `PATH`, затем рядом с `sys.executable` (у установленной оболочки — рядом с `pdftoall-api`/Python). |
| `UNIDOC_MODELS_DIR` | каталог с `manifest.json` и ONNX-моделями; пробрасывается движку без изменений. Удобно указывать, если бинарник лежит не рядом с папкой `models`. |
| `PDFTOALL_OCR_LANG` | стандартная переменная PdfToAll для языков OCR (`ru,en` по умолчанию); адаптер передаёт движку всё окружение как есть. В Phase 1 `unidoc-ocr` сам выбирает кириллическую/латинскую распознавательную модель по каждому боксу, поэтому переменная на него пока не влияет (на `docling` влияет как раньше). |

Бинарник и модели также можно положить в `%LOCALAPPDATA%\PdfToAll\engines\...` и задать
переменные перед запуском оболочки — engine pack для `unidoc` не требуется.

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

Ошибки движка приходят как `EngineError` без трейсбека:
- `unidoc engine binary not found ...` — бинарник не найден;
- `unidoc failed (exit 3): ...` — ошибка OCR/моделей (в хвосте stderr движка есть подсказка
  про `scripts/fetch_models.py`/`UNIDOC_MODELS_DIR`); код 2 — ошибка входного файла
  (битый/зашифрованный PDF, плохая картинка), код 1 — JSON/IO;
- `unidoc engine timed out after 600s`, `unidoc returned invalid JSON: ...`,
  `unsupported unidoc schema ...`, `unsupported unidoc block kind ...`,
  `invalid unidoc image data: ...`.

## Бенчмарки

`benchmarks/run_public_benchmark.py` вызывает движки через общий `parse(..., engine=...)`,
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

Тесты адаптера (юнит-тесты на фейковом `subprocess.run` + end-to-end, который
запускается только при найденном бинарнике):

```powershell
python -m pytest tests\test_unidoc_engine.py -q
```

## Ограничения Phase 1

- `auto` не использует `unidoc`; движок не входит в engine pack и не скачивается из UI.
- Качество OCR/таблиц на сложных сканах и рукописи ниже `marker`; это отдельный
  интенсивно развиваемый движок, а не замена проверенным `native`/`docling`/`marker`.
- Только CPU-инференс ONNX Runtime; GPU не используется.
- Изображения в JSON передаются base64 (`data_b64`), поэтому большие сканы дают
  крупный JSON и требуют памяти на процесс; таймаут одного вызова — 600 с.
- `Block.ocr_line` движок не выставляет: блоки уже логические (`heading`, `paragraph`,
  `bullet`, `caption`, `table`, `image`, `footer`) со строками/ранами.
- PDFium-рендер и встроенные PDFium-библиотеки поставляются вместе с бинарником;
  сборка/упаковка релизного zip (exe + модели ≤ 100 МиБ) — задача следующих фаз.
- Предпросмотр в оболочке для `unidoc` общий: исходный файл + стандартные рендеры
  DOCX/XLSX/PPTX/MD; отдельного визуального рендерера у движка нет.
