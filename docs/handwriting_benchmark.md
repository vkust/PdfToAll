# Бенчмарк OCR рукописного текста: Gettysburg Address (Bliss copy)

Сгенерировано: 2026-12-18T09:02:45+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.18, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/handwriting_corpus.json` — Рукописный public-domain документ Wikimedia Commons: Gettysburg Address (Bliss copy, 3 страницы) с эталонной транскрипцией. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/handwriting_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `gettysburg_bliss` | scan, handwriting, english, real_scan | Abraham Lincoln, Gettysburg Address (Bliss copy), 1863 (Wikimedia Commons) (derived from `None`) | Public domain (Wikimedia Commons) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **1/1**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `gettysburg_bliss` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| native | 1/1 | 7.26 | 7.26 | 0 | 0 | 3 |
| docling | 1/1 | 96.93 | 96.93 | 148 | 0 | 1 |
| marker | 1/1 | 8.07 | 8.07 | 1572 | 0 | 0 |

Движки сравнивались на первых 4 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `gettysburg_bliss` | native | 7.26 | 3 | 0 | 0 | 3 | 0.000 | 0.000 |
| `gettysburg_bliss` | docling | 96.93 | 3 | 148 | 0 | 1 | 0.006 | 0.006 |
| `gettysburg_bliss` | marker | 8.07 | 3 | 1572 | 0 | 0 | 0.763 | 0.756 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/handwriting_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/handwriting_corpus.json --engines native,docling,marker --max-pages 4
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
