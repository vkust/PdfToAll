# PdfToAll Desktop (Tauri 2)

Десктоп-оболочка для локальной конвертации PDF в DOCX / PPTX / XLSX. Работает поверх локального HTTP API
`pdftoall.api` (по умолчанию `http://127.0.0.1:8765`) и не отправляет документы в сеть.

![PdfToAll Desktop](../docs/desktop.png)

## Что умеет

- drag & drop PDF-файлов в окно и выбор нескольких файлов/каталога (пакетный режим);
- очередь файлов с прогрессом, стадией, отменой и повтором;
- выбор форматов (DOCX / PPTX / XLSX) и движка (`native`, `auto`, `docling`, `marker`);
- предпросмотр исходного PDF (pdf.js) и результата:
  - DOCX — `docx-preview` (docxjs),
  - XLSX — SheetJS (`xlsx`),
  - PPTX — извлечение текста слайдов из OOXML;
- сохранение файлов через нативный диалог Windows (Rust-команда `save_file`, `rfd`) и скачивание в браузерном режиме;
- настройки API URL, движка и форматов сохраняются в `localStorage`.

## Требования

- Windows 10/11 с WebView2 Runtime (в Windows 11 встроен);
- запущенный локальный API (в Windows/Linux-сборках это `pdftoall.exe serve --port 8765`; в Python-установке
  достаточно `.[api]`):

```powershell
uvicorn pdftoall.api:app --host 127.0.0.1 --port 8765
# или из архива/пакета:
pdftoall serve --port 8765
```

- для сборки: Node.js 20+ и Rust (MSVC Build Tools на Windows или GNU-тулчейн + MinGW WinLibs).
  Проверено на Rust 1.100.1 `x86_64-pc-windows-gnu` + WinLibs 16.2.0 (POSIX/UCRT).

Если API не запущен, оболочка показывает баннер «API недоступен» и подсказку с командой запуска.

## Запуск и сборка

```powershell
cd desktop
npm install
npm run dev                      # dev-сборка Tauri
npm run build                    # release + NSIS + MSI установщики
```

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

- API-сервис запускается отдельно (в установщик Tauri он пока не встроен как sidecar; это задача упаковки).
- Предпросмотр PDF ограничен первыми 60 страницами; PPTX-предпросмотр — текстом первых 40 слайдов.
- `save_file` передаёт файл через base64 (достаточно для офисных документов; для очень больших файлов позже
  стоит перейти на Tauri IPC `Response`/потоковую запись).
