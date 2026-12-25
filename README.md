# PdfToAll

[![ci](https://github.com/vkust/PdfToAll/actions/workflows/ci.yml/badge.svg)](https://github.com/vkust/PdfToAll/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

PDF и изображения → **DOCX · XLSX · PPTX · Markdown** прямо **на твоей машине**. Без загрузки на сервер, без аккаунтов, без лимитов на размер файла.

*English version: [README.en.md](README.en.md)*

Проект появился потому, что рынок «PDF → Office» либо закрытый (Adobe, ABBYY, Wondershare), либо облачный
(Smallpdf, iLovePDF, ConvertAPI) — а облако означает, что договоры, медицинские карты и финансовые отчёты
покидают ноутбук. Даже самый сильный open-source PDF-проект, Stirling-PDF, — серверный продукт: документ
всё равно куда-то едет.

**Статус:** v0.1.35 — DOCX по умолчанию собирается в точной вёрстке по координатам PDF, а редактируемый
потоковый режим (`--docx-mode flow`) привязан к baseline и интерлиньяжу исходника. На вход
принимаются PDF и изображения (PNG, JPEG, WebP, BMP, TIFF, GIF): изображение становится страницей A4
(альбом/портрет по ориентации), native сохраняет оригинал картинкой в DOCX/PPTX/XLSX «Документ», а
marker/docling при установленном engine pack распознают текст на изображении; многостраничный TIFF даёт
несколько страниц. Добавлено сохранение в **Markdown (`.md`)** с сохранением структуры и оформления:
заголовки, абзацы, маркированные/нумерованные/буквенные списки, inline-форматирование (жирный, курсив,
подчёркивание, цвет, моноширинный код), таблицы (GFM pipe для простых и HTML с rowspan/colspan,
заливками, ширинами и выравниванием для сложных), встроенные изображения (data URI), центрирование
заголовков/абзацев и разрывы страниц; в десктоп-оболочке — собственный предпросмотр Markdown. Предпросмотр в десктоп-оболочке приведён к реальному файлу: исходное изображение
показывается в левой панели, лист XLSX «Документ» печатает весь документ (таблицы, объединения, фоны,
подписи и внедрённые картинки), OCR-абзацы и inline-стили (жирный/курсив) отображаются как в редактируемом
DOCX; порядок листов — «Документ», таблицы, `Index`; PPTX показывается визуальным офлайн-рендерером
(слайды с текстом, картинками и таблицами, объединениями, рамками и вертикальными заголовками) вместо
текстового списка. PPTX-таблицы переносят объединения, границы, многострочные ячейки и повёрнутые
заголовки, длинные таблицы (>16 строк) делятся с повтором шапки, а строки одного абзаца/заголовка
собираются в один редактируемый текстовый блок (мягкие переносы внутри абзаца), а не в отдельное поле на
каждую строку. OCR-движки ставятся обновляемым engine pack 1.0.12 (с UniDoc 0.2.2). В 0.1.35 flow-DOCX стал геометрически точным: строки привязаны к baseline и межстрочному шагу PDF (без вертикального дрейфа), маркеры списков не дублируются, центрированные заголовки не смещаются, таблицы ставятся по исходному x (tblInd с учётом левого поля первой ячейки), повёрнутые шапки и колонтитулы остаются на местах; UniDoc 0.2.2 использует loose-границы глифов, baseline строк, многострочные повёрнутые заголовки и точное выравнивание ячеек. В 0.1.34 исправлены залипание кнопки удаления/обновления OCR-движков после установки или удаления (без перезагрузки окна) и дублирование таблиц фоновым слоем в flow-DOCX: подложка больше не содержит области таблиц, а украшения вне таблиц сохраняются.
Native-конвейер работает end-to-end и покрыт тестами; исправлены числа XLSX, геометрия PPTX, списки,
колонтитулы и ошибки на битых PDF. Улучшено определение форматирования: абзацы с красной строкой и
обоснованием, inline-жирный/курсив, уровни заголовков (главы/подразделы), буквенные и нумерованные списки
с перезапуском нумерации, оглавление с отточиями, повёрнутые заголовки таблиц (вертикальный текст в
DOCX/XLSX и их предпросмотре), фильтрация белых фоновых прямоугольников (ложные таблицы/картинки) и
сохранение текста на страницах с плашками. Адаптеры нейродвижков (docling, marker) сохраняют геометрию,
заголовки, списки и таблицы; docling использует EasyOCR для русского/английского, есть `--engine auto`
по `detect()` (с установленным UniDoc-пакетом — также `unidoc`).
CLI умеет пакетный режим (файлы/каталоги) и команду `pdftoall serve` (локальный API входит в Windows/Linux
сборки), API — фоновые задания с прогрессом и отменой. Десктоп-оболочка Tauri 2 (`desktop/`): drag&drop,
пакетный режим, предпросмотр PDF/DOCX/XLSX/PPTX (для layout-DOCX, XLSX и PPTX — собственные офлайн-рендереры),
установщики NSIS и MSI; API-sidecar входит в установщик и запускается/останавливается приложением
автоматически. При первом запуске статус показывает «Запускаем локальный API…» (без ложной ошибки), а
диагностика sidecar пишется в `%LOCALAPPDATA%\PdfToAll\logs\api.log` / `api-server.log`; если порт 8765
занят другим приложением, локальный API автоматически выбирает свободный порт 8766–8799, интерфейс
подхватывает его. В пакетах лежат `THIRD_PARTY_LICENSES.txt` и `LICENSE`, версия берётся из одного источника
(`packaging/version.py`).

```bash
# текстовый PDF или картинка, без моделей, ~50 мс на страницу
pip install -e .[dev]
pdftoall convert report.pdf -o out/            # -> report.docx, report.pptx, report.xlsx, report.md
pdftoall convert report.pdf -f md -o out/      # только Markdown (report.md)
pdftoall convert photo.png scan.jpg -o out/    # изображения: DOCX/PPTX/XLSX/MD с картинкой
pdftoall convert report.pdf --docx-mode flow -o out/  # линейный редактируемый DOCX со стилями Word
pdftoall convert scan.pdf -e auto -o out/      # auto: цифровой PDF → UniDoc (если установлен) или native; колонки → docling; сканы → marker/UniDoc
pdftoall convert a.pdf b.pdf folder/ -o out/ --progress  # пакетный режим (каталоги рекурсивно)
pdftoall serve --port 8765                     # локальный API для десктоп-оболочки
pdftoall info report.pdf                       # скан? сколько таблиц? какой движок?
pdftoall engines                               # что установлено
```

## Установка из релизов

Готовые сборки лежат в [Releases](https://github.com/vkust/PdfToAll/releases) — бинарник самодостаточный,
Python ставить не нужно.

```bash
# Debian / Ubuntu
sudo dpkg -i pdftoall_0.1.35_amd64.deb

# Fedora / RHEL / openSUSE
sudo rpm -i pdftoall-0.1.35-1.x86_64.rpm

# любой Linux без пакетного менеджера
tar -xzf pdftoall-0.1.35-linux-x86_64.tar.gz && ./pdftoall/pdftoall --version
```

Windows: распаковать `pdftoall-0.1.35-windows-x64.zip` и запустить `pdftoall.exe` — установка не требуется
(внутри `pdftoall.exe serve` для локального API и `THIRD_PARTY_LICENSES.txt`). Десктоп-оболочка: установщики
`PdfToAll_0.1.35_x64-setup.exe` (NSIS) и `PdfToAll_0.1.35_x64_en-US.msi` — самодостаточные: API-sidecar
(`pdftoall-api.exe`) входит в установщик и поднимается приложением, если порт 8765 свободен; внешний API
(`pdftoall serve --port 8765` или `uvicorn pdftoall.api:app --port 8765`) тоже поддерживается.
Сборки пока не подписаны: SmartScreen покажет предупреждение («Подробнее» → «Выполнить в любом случае»),
а `rpm` ругнётся на отсутствие GPG-подписи. Контрольные суммы — в `SHA256SUMS.txt` рядом с файлами.

Размер: Linux-пакеты `~62–63 МБ`, Windows zip `~47 МБ`, десктоп-установщики (с API-sidecar) NSIS `~48,5 МБ` / MSI `~49,7 МБ`.
Внутри — native-движок (pdfplumber), локальный API (`pdftoall serve`), `THIRD_PARTY_LICENSES.txt` и `LICENSE`;
docling/marker ставятся отдельно и в пакет не входят.

## Что реально получается на выходе

| Формат | Результат |
|---|---|
| DOCX | **Точная вёрстка по умолчанию**: страница/ориентация из PDF; текст — редактируемые абзацы в позиционированных текстовых полях (шрифт, кегль, жирность, курсив, цвет, обоснование строк); таблицы — нативные плавающие таблицы с координатами, ширинами/высотами ячеек, заливками, границами, объединениями и выравниванием; картинки и векторные диаграммы — привязанные картинки по bbox; линии форм, плашки и подчёркивания — фоновый векторный слой; колонтитулы/номера страниц сохраняются на местах. `--docx-mode flow` — классический линейный DOCX со стилями Word (`Heading 1..4`, `List Bullet`, `List Number`, `Table Grid`) |
| PPTX | Один слайд на страницу PDF, **геометрия сохранена** (блоки и строки держат позиции PDF), шрифты/кегли/цвета из native, один редактируемый текстовый блок на абзац/заголовок (мягкие переносы строк внутри абзаца), нативные таблицы с объединениями/границами/заливками/ширинами/выравниванием, многострочными ячейками и повёрнутыми заголовками; длинные таблицы (>16 строк) продолжаются на новых слайдах с повтором шапки; векторный слой форм на фоне |
| XLSX | Отдельный лист на каждую найденную таблицу, оформленная шапка, заливки/шрифты/цвета/выравнивание ячеек из PDF (native), числа остаются числами, плюс лист-индекс; лист «Документ» печатает весь документ и содержит внедрённые изображения |
| MD | Markdown (`.md`): заголовки `#…######` по уровням (центрированные/правые — HTML с `align`), абзацы, списки (`-`, `1.`, буквенные маркеры сохраняются), жирный/курсив/подчёркивание/цвет/моноширинный код, простые таблицы GFM pipe, сложные таблицы HTML (`rowspan`/`colspan`, заливки, ширины колонок, выравнивание, многострочные ячейки), изображения data URI (один самодостаточный файл), разрывы страниц `<div class="md-page-break">`; экранирование Markdown-символов |

**Изображения на входе:** PNG, JPEG, WebP, BMP, TIFF (включая многостраничный) и GIF. Native не
перекодирует исходный PNG/JPEG и вставляет его в DOCX (layout/flow) и PPTX по центру A4-страницы
(альбомной для горизонтальных, книжной для вертикальных изображений), а также в XLSX «Документ»; EXIF-поворот
учитывается. С `engine=auto` картинка распознаётся через marker/UniDoc/docling (в этом порядке, если
движок установлен), и текст становится редактируемым (нужен установленный engine pack или UniDoc-пакет;
если OCR-движков нет, auto вернёт понятную ошибку с предложением установить движки, а не молча вставит
картинку). `auto` сам ничего не скачивает и не ставит. Явный `native` вставляет
изображение как картинку без OCR. Для marker/docling изображение временно оборачивается в PDF;
UniDoc разбирает исходный файл изображения напрямую.

Растровые изображения извлекаются в native и docling (маркеру добавляются из цифрового PDF), native
дополнительно рендерит кластеры векторной графики (графики, диаграммы) в PNG; векторные линии/плашки
рендерятся в прозрачный фоновый слой. Всё вставляется в DOCX/PPTX (в XLSX — отметка в индексе).
Ограничения точной вёрстки: на сканах без текстового слоя docling/marker не отдают имя шрифта и кегль —
шрифт подставляется (Arial), кегль оценивается по bbox; повёрнутый вертикальный текст пока не
поворачивается; docling/marker могут пропускать заголовки/колонтитулы или неточно определять bbox;
для свободного переформатирования используйте `--docx-mode flow`. Подробности и замеры —
`docs/layout_fidelity.md`. Экспериментальный мост в LibreOffice (`--libreoffice`) по-прежнему даёт
максимально близкий к PDF результат ценой редактируемости, см. `docs/libreoffice.md`.

## Архитектура

```
PDF ──▶ Движок ────▶ Модель документа ────▶ Рендереры ────▶ .docx / .pptx / .xlsx
        (native |    (Page, Block,         (python-docx,
         docling |    Table; только MIT)    python-pptx,
         marker)                            openpyxl)
```

Модель документа — контракт продукта: любой движок, который умеет отдавать `Document`, автоматически
получает все три рендерера, а любой новый рендерер работает со всеми движками. Движок выбирается под
конкретный файл: чистый «цифровой» PDF проходит native-путём за миллисекунды, скан договора — через OCR
docling/marker.

```
src/pdftoall/
  model.py        Document/Page/Block/Table — промежуточное представление
  ingest.py       native-движок: pdfplumber -> модель (строки, блоки, заголовки, списки, таблицы)
  image_input.py  PNG/JPEG/WebP/BMP/TIFF/GIF -> native-страницы или временный PDF для OCR/LibreOffice
  engines.py      реестр движков + адаптеры docling/marker + определение LibreOffice
  convert.py      фасад «одна функция» + резервный путь через LibreOffice
  render/         docx.py (layout + flow), docx_layout.py, pptx.py, xlsx.py, markdown.py
  api.py          локальный сервис FastAPI (127.0.0.1) — мост для Tauri/Electron-интерфейса
  cli.py          команда `pdftoall`
```

## Движки

| Движок | Установка | Лицензия | Когда использовать |
|---|---|---|---|
| native | входит в пакет | MIT | цифровые PDF, простая вёрстка, важна скорость |
| docling | `.[docling]` | MIT | многоколоночный текст, сложные таблицы, нужен OCR (EasyOCR, языки по умолчанию `ru,en`, переопределяются `PDFTOALL_OCR_LANG`) |
| marker | `.[marker]` | Apache-2.0 код / OpenRAIL-M веса | плохие сканы, максимальная точность; работает на CPU |
| unidoc | отдельный бинарник `unidoc-engine` и ONNX-модели (UniDoc-пакет из оболочки/API) | MIT | **экспериментально**: цифровые PDF, сканы и изображения; в engine pack не входит; в `auto` участвует, если пакет/бинарник установлен — см. `docs/unidoc.md` |
| `--engine auto` | — | — | `detect()`: простой цифровой PDF → UniDoc (если установлен) или native; форма с доминирующей merged-таблицей → native; 2+ колонок → docling/marker/UniDoc; скан/изображение → marker/UniDoc/docling (автоскачивания нет) |
| LibreOffice | LibreOffice (`soffice`) и/или apt + unoserver | MPL-2.0 | **экспериментально** (проверяется отдельным job'ом в CI): сохранение вёрстки, `--libreoffice` — см. `docs/libreoffice.md` |

Сознательно **не** используется: PyMuPDF (AGPL-3.0) — см. `docs/licensing.md`, прежде чем его добавлять.

## API для десктоп-оболочки

```bash
pdftoall serve --port 8765
# один файл: синхронный /convert (конвертация вне event loop, temp-папка чистится после ответа)
curl -F file=@report.pdf -F formats=docx,pptx -F docx_mode=flow http://127.0.0.1:8765/convert -o out.zip
# задания: пакетная загрузка, прогресс, отмена и результат (zip)
curl -F files=@a.pdf -F files=@b.pdf -F formats=docx,pptx http://127.0.0.1:8765/jobs
curl http://127.0.0.1:8765/jobs                     # список заданий
curl http://127.0.0.1:8765/jobs/<id>                # статус: progress, stage, status, download_url
curl -X POST http://127.0.0.1:8765/jobs/<id>/cancel
curl http://127.0.0.1:8765/jobs/<id>/result -o out.zip
curl -X DELETE http://127.0.0.1:8765/jobs/<id>      # удалить задание и его временные файлы
```

Задания живут в памяти процесса: локальный сервис запускайте в один worker (uvicorn по умолчанию).
Отмена кооперативная — проверяется между стадиями разбора/рендера и между файлами пакета.

## Десктоп-оболочка (Tauri 2)

![PdfToAll Desktop](docs/desktop.png)

В `desktop/` — окно Tauri 2 со статическим офлайн-фронтендом (`desktop/web`): drag&drop PDF, пакетная очередь,
выбор форматов и движка, прогресс/отмена через `/jobs`, предпросмотр исходного PDF (pdf.js) и результата
(DOCX — собственный layout-рендерер для точной вёрстки и docx-preview для flow-режима, XLSX — собственный
стилевой рендерер по OOXML и SheetJS как fallback, PPTX — собственный офлайн-рендерер слайдов с текстом,
картинками и таблицами, fallback — текстовый список, Markdown — собственный офлайн-рендерер `markdown-preview.js`;
для картинок показывается исходное изображение, а в XLSX-предпросмотре — внедрённые рисунки), сохранение
через нативный диалог Windows. Формат `md` включён в наборы по умолчанию CLI/API и в переключатели форматов
оболочки.
Лёгкий установщик (~48 МБ) содержит только `native`; для сканов и OCR в сайдбаре есть кнопка установки
**engine pack** (`docling` + `marker` + модели, ~1.2 ГБ, один раз нужен интернет): пакет кладётся в
`%LOCALAPPDATA%\PdfToAll\engines\pack`, API перезапускается на встроенном Python пакета и дальше работает офлайн.
Отдельно в сайдбаре ставится **UniDoc-пакет** (~41 МБ, см. `docs/unidoc.md`).
Кнопка «Удалить движки OCR» освобождает ~2 ГБ и возвращает API на `native`; NSIS-uninstaller также очищает
`engines` и `unidoc`. По умолчанию выбран `auto`: простой цифровой PDF → `unidoc` (если UniDoc-пакет
установлен) или `native`; формы с доминирующей merged-таблицей → `native`; многоколоночные PDF →
`docling` → `marker` → `unidoc` → `native`; сканы и изображения → `marker` → `unidoc` → `docling`.
Без установленных OCR-движков `auto` показывает понятную ошибку с кнопкой установки движков; сам `auto`
ничего не скачивает. Явный `native` вставляет скан/изображение картинкой без OCR.

```bash
cd desktop
npm install
npm run build     # NSIS + MSI в desktop/src-tauri/target/release/bundle/
```

Подробности и требования (Rust, WebView2, запущенный API) — в `desktop/README.md`.

## Бенчмарки

- `docs/benchmark.md` — синтетический воспроизводимый корпус (7 PDF с эталонными текстом/таблицами):
  text F1, порядок слов, table recall и время движков.
- `docs/public_benchmark.md` — реальные публичные PDF (`benchmarks/public_corpus.json`: статьи arXiv,
  форма IRS W-9, документы ООН на английском и русском, производный русский скан). PDF не коммитятся:
  `python benchmarks/fetch_public_corpus.py` скачивает и проверяет SHA-256, затем
  `python benchmarks/run_public_benchmark.py` строит отчёт по native/docling/marker и авто-роутингу.
  Для сравнения с LibreOffice добавьте `--engines native,libreoffice` (нужен `unoconvert`).
- `docs/ocr_benchmark.md` — OCR-качество на производных сканах UDHR четырёх языков (en/ru/fr/es):
  `benchmarks/ocr_corpus.json`, язык OCR задаётся у документа (`ocr_lang` → `PDFTOALL_OCR_LANG` для docling),
  сравнение native/docling/marker по text F1 и порядку слов.
- `docs/ocr_quality.md` — исследование качества распознавания: разбор ошибок docling/marker по всем корпусам,
  `--check`/`quality_gate` в бенчмарке, тесты `tests/test_ocr_quality.py` и направление развития (Surya VLM,
  языки OCR, предобработка, пакет моделей).
- `docs/dirty_scan_benchmark.md` — OCR на деградированных сканах UDHR (наклон, размытие, шум, JPEG-артефакты):
  `benchmarks/dirty_corpus.json` и параметр `degrade` в `fetch_public_corpus.py`, сравнение тех же движков.
- `docs/libreoffice_benchmark.md` — сравнение native и LibreOffice на публичном корпусе:
  `benchmarks/libreoffice_results.json`; мост использует `unoconvert` или прямой `soffice --headless --infilter`.
- `docs/stirling_benchmark.md` — сравнение native и Stirling-PDF (API `/api/v1/convert/pdf/word`) на публичном корпусе:
  `benchmarks/stirling_results.json`; бенчмарк поддерживает `--engines native,stirling` (`STIRLING_URL`).
- `docs/real_scan_benchmark.md` — OCR на реальных публичных сканах Wikimedia Commons (public domain):
  `benchmarks/real_scan_corpus.json`, без синтетической деградации и без эталонной транскрипции (символы/время).
- `docs/camera_scan_benchmark.md` — «камерные» сканы UDHR en/ru/fr/es с перспективой и тенями:
  `benchmarks/camera_corpus.json`, деградация `perspective`/`shadow` в `fetch_public_corpus.py`.
- `docs/handwriting_benchmark.md` - рукописный Gettysburg Address (Bliss copy, Wikimedia Commons, public domain)
  с эталонной транскрипцией (`benchmarks/handwriting_corpus.json`, `benchmarks/gettysburg_address.txt`).
- `docs/layout_fidelity.md` - точная вёрстка DOCX (layout mode): архитектура (VML-текстовые поля, плавающие
  таблицы, привязанные картинки, фоновый векторный слой, обогащение из текстового слоя), замеры визуального
  сравнения через LibreOffice и ограничения; `--docx-mode flow` и `docx_mode=flow` для потокового режима.

## Место на диске

Замерено на тестовой машине этого репозитория (разбивка — в `docs/footprint.md`):

- код, тесты и вендор UI (pdf.js/docx-preview/SheetJS): **~10 МБ**
- `pip install -e .[dev]`: **172 МБ** (venv, включая FastAPI)
- мост LibreOffice: **186 МБ скачать / ~765 МБ установить**
- + docling: **~2 ГБ** (torch 539 МБ + модели 530 МБ)
- + marker: **~3–4 ГБ**
- десктоп-оболочка (Tauri + Rust-тулчейн): **~2.5 ГБ**, только для сборки

Для релизной сборки: **~1.5 ГБ** инсталлятор с мостом LibreOffice, **~2.5–3 ГБ** со встроенным docling,
**~150 МБ** в варианте только с native-движком.

## План

- [x] native-движок + три рендерера + CLI + локальный API + тесты
- [x] `--engine auto`: `detect()` выбирает native / docling (2+ колонок) / marker (сканы); с установленным UniDoc-пакетом — `unidoc` для простых цифровых PDF и fallback (формы → native, автоскачивания нет)
- [x] бенчмарк качества и скорости на воспроизводимом корпусе (`benchmarks/corpus`, `docs/benchmark.md`)
- [x] десктоп-оболочка Tauri 2 (drag&drop, пакетный режим, предпросмотр, NSIS/MSI)
- [x] извлечение и размещение растровых изображений (native/docling → DOCX/PPTX)
- [x] векторная графика: native рендерит кластеры векторных объектов (графики/диаграммы) в PNG → DOCX/PPTX
- [x] публичный корпус PDF (`benchmarks/public_corpus.json`, загрузчик, `docs/public_benchmark.md`)
- [x] расширение правил авто-роутинга по публичному корпусу (детектор колонок по вертикальным разрывам)
- [x] сравнение с LibreOffice на публичном корпусе (`docs/libreoffice_benchmark.md`, прямой `soffice --infilter` fallback)
- [x] сравнение со Stirling-PDF на публичном корпусе (`docs/stirling_benchmark.md`, API `/api/v1/convert/pdf/word`)
- [x] API-sidecar внутри установщика Tauri (приложение само поднимает `pdftoall-api.exe serve` и гасит его при выходе)
- [x] OCR engine pack (docling + marker + модели) с установкой из приложения и офлайн-работой после скачивания
- [x] OCR-качество на корпусе сканов разных языков (en/ru/fr/es, `docs/ocr_benchmark.md`)
- [x] «грязные» сканы: наклон/шум/JPEG en/ru/fr/es (`docs/dirty_scan_benchmark.md`)
- [x] реальные публичные сканы Wikimedia Commons (`docs/real_scan_benchmark.md`, `benchmarks/real_scan_corpus.json`)
- [x] «камерные» сканы: перспектива/тени en/ru/fr/es (`docs/camera_scan_benchmark.md`)
- [x] рукописный текст с эталонной транскрипцией: Gettysburg Address (`docs/handwriting_benchmark.md`)
- [x] UniDoc (Rust) движок: отдельный пакет (~41 МБ) и участие в `auto` (простые цифровые PDF, fallback для колонок/сканов/изображений; формы → `native`)
- [ ] подпись сборок (Authenticode/GPG), macOS dmg, arm64

## Лицензия

MIT. Матрица лицензий сторонних компонентов — `docs/licensing.md`.

Продолжаешь работу над проектом (человек или агент)? Начни с `AGENTS.md`: состояние, проверенное и
непроверенное, найденные грабли.
