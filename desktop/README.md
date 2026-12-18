# PdfToAll Desktop (Tauri 2)

Десктоп-оболочка для локальной конвертации PDF в DOCX / PPTX / XLSX. Работает поверх локального HTTP API
`pdftoall.api` (по умолчанию `http://127.0.0.1:8765`) и не отправляет документы в сеть.

![PdfToAll Desktop](../docs/desktop.png)

## Что умеет

- drag & drop PDF-файлов в окно и выбор нескольких файлов/каталога (пакетный режим);
- очередь файлов с прогрессом, стадией, отменой и повтором;
- выбор форматов (DOCX / PPTX / XLSX) и движка (`native`, `auto`, `docling`, `marker`; по умолчанию `auto`);
- установка **engine pack** кнопкой в сайдбаре: пакет с `docling` + `marker` + моделями скачивается в
  `%LOCALAPPDATA%\PdfToAll\engines\pack`, после чего API перезапускается на встроенном Python пакета; модели
  работают офлайн. Lite-установщик (~48 МБ) остаётся лёгким;
- недоступные движки отключаются в списке, а при `native` на скане показывается предупреждение, что без OCR
  страницы станут картинками;
- предпросмотр исходного PDF (pdf.js) и результата:
  - DOCX — `docx-preview` (docxjs),
  - XLSX — SheetJS (`xlsx`),
  - PPTX — извлечение текста слайдов из OOXML;
- сохранение файлов через нативный диалог Windows (Rust-команда `save_file`, `rfd`) и скачивание в браузерном режиме;
- настройки API URL, движка и форматов сохраняются в `localStorage`.

## Требования

- Windows 10/11 с WebView2 Runtime (в Windows 11 встроен);
- Локальный API-sidecar (`pdftoall-api.exe`) уже внутри установщика: приложение само запускает его на
  `127.0.0.1:8765` при старте (если порт свободен) и завершает при выходе. Если установлен **engine pack**
  (`%LOCALAPPDATA%\PdfToAll\engines\pack`), вместо него запускается встроенный `python.exe -m pdftoall serve`
  с окружением `docling`/`marker`. Внешний API (`pdftoall serve --port 8765` или
  `uvicorn pdftoall.api:app --host 127.0.0.1 --port 8765`) тоже поддерживается — если он уже слушает порт,
  sidecar/engine pack не запускаются;
- для установки engine pack нужен интернет (ZIP ~1.2 ГБ, модели уже внутри; после установки всё офлайн);
- для сборки из исходников: Python-зависимости API (`pip install -e ".[api]"`) + PyInstaller для sidecar;
  для engine pack — окружение с `pip install -e ".[api,docling,marker]"` и скачанными моделями;
- для сборки: Node.js 20+ и Rust (MSVC Build Tools на Windows или GNU-тулчейн + MinGW WinLibs).
  Проверено на Rust 1.100.1 `x86_64-pc-windows-gnu` + WinLibs 16.2.0 (POSIX/UCRT).

## Запуск и сборка

```powershell
# one-file API sidecar -> desktop/src-tauri/binaries/pdftoall-api-<triple>.exe
pwsh packaging/build-sidecar.ps1 -Triple x86_64-pc-windows-msvc
cd desktop
npm install
npm run dev                      # dev-сборка Tauri (sidecar уже в target/debug)
npm run build                    # release + NSIS + MSI установщики с API-sidecar внутри
```

Для `tauri dev` без установщика можно либо собрать sidecar скриптом выше (будет скопирован в `target/debug`),
либо запустить API отдельно.

Сборка OCR engine pack (ZIP для кнопки «Установить движки OCR» в приложении):

```powershell
$py = "$env:USERPROFILE\.venvs\pdftoall\Scripts\python.exe"   # venv с .[api,docling,marker] и моделями
& $py packaging/build_engine_pack.py --version 1.0.0
# -> dist/engine-pack/pdftoall-engines-1.0.0-windows-x64.zip (+ .sha256)
```

ZIP содержит embeddable Python 3.12, пакеты `site-packages` (docling/marker/easyocr/torch и зависимости),
модели HuggingFace/EasyOCR и лицензии. Приложение берёт URL из константы `ENGINE_PACK_URL` в
`desktop/src-tauri/src/main.rs` (можно переопределить переменной `PDFTOALL_ENGINE_PACK_URL` при тестах).

Готовые установщики:

```
desktop/src-tauri/target/release/bundle/nsis/PdfToAll_<version>_x64-setup.exe
desktop/src-tauri/target/release/bundle/msi/PdfToAll_<version>_x64_en-US.msi
```

Версия берётся из `desktop/src-tauri/Cargo.toml` (в `tauri.conf.json` поле `version` намеренно отсутствует);
`python packaging/version.py --check --tag <version>` сверяет её с `src/pdftoall/__init__.py`.

Фронтенд статический (`desktop/web/`), без сборщика: Tauri встраивает файлы из `../web` (`frontendDist`).
Сторонние библиотеки лежат в `desktop/web/vendor/` вместе с текстами лицензий (`vendor/licenses/`):
pdf.js (Apache-2.0), docx-preview (Apache-2.0), JSZip (MIT/GPLv3), SheetJS (`xlsx`, Apache-2.0), fflate (MIT).

## Ограничения текущей итерации

- API-sidecar — `PyInstaller --onefile`: при выходе Rust убивает дерево процессов (`taskkill /T /F`), чтобы
  bootloader и Python-потомок не оставляли порт 8765 занятым; при аварийном завершении приложения процесс может остаться.
  Engine pack запускается как `python.exe -m pdftoall serve` и гасится тем же `taskkill /T /F`.
- Предпросмотр PDF ограничен первыми 60 страницами; PPTX-предпросмотр — текстом первых 40 слайдов.
- `save_file` передаёт файл через base64 (достаточно для офисных документов; для очень больших файлов позже
  стоит перейти на Tauri IPC `Response`/потоковую запись).
- Lite-установщик несёт только `native`; `docling`/`marker` ставятся отдельным engine pack (Windows x64,
  ~1.2 ГБ) из GitHub Release. Если пакет не установлен, `auto` на скане вернёт понятную ошибку «no OCR engine
  is installed», а явный `native` на скане вставит страницы как изображения.
- Uninstaller (NSIS) удаляет exe/ярлыки, но пользовательский кэш `%LOCALAPPDATA%\PdfToAll\engines\pack`
  (~2 ГБ) не удаляется автоматически — он переиспользуется при переустановке. Если место нужно вернуть,
  удалите каталог `%LOCALAPPDATA%\PdfToAll` вручную.
