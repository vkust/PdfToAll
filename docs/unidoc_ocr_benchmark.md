# UniDoc OCR benchmark

Сгенерировано: 2026-12-24T06:18:55+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.31, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/ocr_corpus.json` — Multilingual OCR corpus: UN UDHR digital sources plus derived image-only scans (2 pages each) for en/ru/fr/es. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `un_udhr_en` | digital, english, single_column | [UN Archives — Universal Declaration of Human Rights](https://archives.un.org/sites/archives.un.org/files/UDHR/udhr.pdf) | United Nations document |
| `un_udhr_ru` | digital, russian, single_column | [UN Audiovisual Library of International Law — Всеобщая декларация прав человека](https://legal.un.org/avl/pdf/ha/udhr/udhr_ph_r.pdf) | United Nations document |
| `un_udhr_fr` | digital, french, single_column | [UN UDHR — French (Learning Partnership)](https://learningpartnership.org/sites/default/files/resources/pdfs/UDHR%20%28French%29.pdf) | United Nations document |
| `un_udhr_es` | digital, spanish, single_column | [UN UDHR — Spanish (Learning Partnership)](https://learningpartnership.org/sites/default/files/resources/pdfs/UDHR%20%28Spanish%29.pdf) | United Nations document |
| `scan_udhr_en` | scan, english, derived_scan | Pages 1–2 of un_udhr_en.pdf rasterized to images (150 dpi) (derived from `un_udhr_en`) | United Nations document (derived scan) |
| `scan_udhr_ru` | scan, russian, derived_scan | Pages 1–2 of un_udhr_ru.pdf rasterized to images (150 dpi) (derived from `un_udhr_ru`) | United Nations document (derived scan) |
| `scan_udhr_fr` | scan, french, derived_scan | Pages 1–2 of un_udhr_fr.pdf rasterized to images (150 dpi) (derived from `un_udhr_fr`) | United Nations document (derived scan) |
| `scan_udhr_es` | scan, spanish, derived_scan | Pages 1–2 of un_udhr_es.pdf rasterized to images (150 dpi) (derived from `un_udhr_es`) | United Nations document (derived scan) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **8/8**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `un_udhr_en` | 1 | нет | native | native | да |
| `un_udhr_ru` | 1 | нет | native | native | да |
| `un_udhr_fr` | 1 | нет | native | native | да |
| `un_udhr_es` | 1 | нет | native | native | да |
| `scan_udhr_en` | 1 | да | marker | marker | да |
| `scan_udhr_ru` | 1 | да | marker | marker | да |
| `scan_udhr_fr` | 1 | да | marker | marker | да |
| `scan_udhr_es` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| unidoc | 8/8 | 50.00 | 6.25 | 29856 | 0 | 0 |

## Качество OCR на производных сканах

| Движок | Сканов | Avg OCR text F1 | Avg OCR order |
|---|---|---|---|
| unidoc | 4 | 0.993 | 0.988 |

Движки сравнивались на первых 2 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу. Усечены: `un_udhr_en`, `un_udhr_fr`, `un_udhr_es`.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `un_udhr_en` | unidoc | 0.09 | 2 | 3050 | 0 | 0 | — | — |
| `un_udhr_ru` | unidoc | 0.12 | 2 | 5217 | 0 | 0 | — | — |
| `un_udhr_fr` | unidoc | 0.08 | 2 | 3433 | 0 | 0 | — | — |
| `un_udhr_es` | unidoc | 0.08 | 2 | 3234 | 0 | 0 | — | — |
| `scan_udhr_en` | unidoc | 10.94 | 2 | 3050 | 0 | 0 | 1.000 | 1.000 |
| `scan_udhr_ru` | unidoc | 16.42 | 2 | 5208 | 0 | 0 | 0.981 | 0.960 |
| `scan_udhr_fr` | unidoc | 10.85 | 2 | 3433 | 0 | 0 | 1.000 | 1.000 |
| `scan_udhr_es` | unidoc | 11.42 | 2 | 3231 | 0 | 0 | 0.990 | 0.990 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/ocr_corpus.json --engines unidoc --max-pages 2
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
