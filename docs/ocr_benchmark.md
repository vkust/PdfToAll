# Бенчмарк OCR на публичном корпусе сканов

Сгенерировано: 2026-12-18T05:49:54+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.10, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/ocr_corpus.json` — Multilingual OCR corpus: UN UDHR digital sources plus derived image-only scans (2 pages each) for en/ru/fr/es. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `scan_udhr_en` | scan, english, derived_scan | Pages 1–2 of un_udhr_en.pdf rasterized to images (150 dpi) (derived from `un_udhr_en`) | United Nations document (derived scan) |
| `scan_udhr_ru` | scan, russian, derived_scan | Pages 1–2 of un_udhr_ru.pdf rasterized to images (150 dpi) (derived from `un_udhr_ru`) | United Nations document (derived scan) |
| `scan_udhr_fr` | scan, french, derived_scan | Pages 1–2 of un_udhr_fr.pdf rasterized to images (150 dpi) (derived from `un_udhr_fr`) | United Nations document (derived scan) |
| `scan_udhr_es` | scan, spanish, derived_scan | Pages 1–2 of un_udhr_es.pdf rasterized to images (150 dpi) (derived from `un_udhr_es`) | United Nations document (derived scan) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **4/4**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `scan_udhr_en` | 1 | да | marker | marker | да |
| `scan_udhr_ru` | 1 | да | marker | marker | да |
| `scan_udhr_fr` | 1 | да | marker | marker | да |
| `scan_udhr_es` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| native | 4/4 | 2.33 | 0.58 | 0 | 0 | 8 |
| docling | 4/4 | 287.19 | 71.80 | 14561 | 0 | 0 |
| marker | 4/4 | 24.32 | 6.08 | 14931 | 0 | 0 |

## Качество OCR на производных сканах

| Движок | Сканов | Avg OCR text F1 | Avg OCR order |
|---|---|---|---|
| native | 4 | 0.000 | 0.000 |
| docling | 4 | 0.954 | 0.943 |
| marker | 4 | 0.997 | 0.997 |

Движки сравнивались на первых 2 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `scan_udhr_en` | native | 0.53 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_en` | docling | 84.34 | 2 | 3049 | 0 | 0 | 0.999 | 0.995 |
| `scan_udhr_en` | marker | 10.43 | 2 | 3050 | 0 | 0 | 1.000 | 1.000 |
| `scan_udhr_ru` | native | 0.66 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_ru` | docling | 72.42 | 2 | 5130 | 0 | 0 | 0.889 | 0.881 |
| `scan_udhr_ru` | marker | 5.39 | 2 | 5214 | 0 | 0 | 0.989 | 0.989 |
| `scan_udhr_fr` | native | 0.55 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_fr` | docling | 70.47 | 2 | 3259 | 0 | 0 | 0.953 | 0.925 |
| `scan_udhr_fr` | marker | 4.24 | 2 | 3433 | 0 | 0 | 1.000 | 1.000 |
| `scan_udhr_es` | native | 0.59 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_es` | docling | 59.97 | 2 | 3123 | 0 | 0 | 0.973 | 0.971 |
| `scan_udhr_es` | marker | 4.26 | 2 | 3234 | 0 | 0 | 1.000 | 1.000 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** путь доступен через `--engines native,libreoffice` (нужны LibreOffice с PDF-импортом и `unoconvert` из `unoserver`). На текущей Windows-машине LibreOffice/`unoconvert` не установлены, поэтому строка LibreOffice в этом отчёте не строилась; в CI job `libreoffice` мост проверяется отдельно.
- **Stirling-PDF:** автоматизированного CLI/API-прогона в репозитории нет; для ручного сравнения используйте те же PDF из `benchmarks/public_corpus/` и сравнивайте DOCX/PPTX/XLSX, получаемые веб-интерфейсом Stirling. Результат стоит добавить в отчёт после установки Stirling/Java.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/ocr_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/ocr_corpus.json --ids scan_udhr_en,scan_udhr_ru,scan_udhr_fr,scan_udhr_es --engines native,docling,marker --max-pages 2
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
