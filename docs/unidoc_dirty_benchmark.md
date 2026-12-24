# UniDoc dirty scans

Сгенерировано: 2026-12-24T06:25:21+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.31, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/dirty_corpus.json` — Деградированные сканы публичных UDHR (en/ru/fr/es, 1 страница): наклон, размытие, шум и JPEG-артефакты. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/dirty_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `dirty_udhr_en` | dirty_scan, english, derived_scan | Page 1 of un_udhr_en degraded: 110 dpi, -1.5°, noise 14, blur 1.0, JPEG 50 (derived from `un_udhr_en`) | United Nations document (derived dirty scan) |
| `dirty_udhr_ru` | dirty_scan, russian, derived_scan | Page 1 of un_udhr_ru degraded: 120 dpi, +1.8°, noise 10, blur 0.8, JPEG 60 (derived from `un_udhr_ru`) | United Nations document (derived dirty scan) |
| `dirty_udhr_fr` | dirty_scan, french, derived_scan | Page 1 of un_udhr_fr degraded: 95 dpi, +1.2°, noise 8, blur 1.2, JPEG 45 (derived from `un_udhr_fr`) | United Nations document (derived dirty scan) |
| `dirty_udhr_es` | dirty_scan, spanish, derived_scan | Page 1 of un_udhr_es degraded: 130 dpi, -2.0°, noise 16, blur 0.9, JPEG 55 (derived from `un_udhr_es`) | United Nations document (derived dirty scan) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **4/4**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `dirty_udhr_en` | 1 | да | marker | marker | да |
| `dirty_udhr_ru` | 1 | да | marker | marker | да |
| `dirty_udhr_fr` | 1 | да | marker | marker | да |
| `dirty_udhr_es` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| unidoc | 4/4 | 32.21 | 8.05 | 9216 | 0 | 0 |

## Качество OCR на производных сканах

| Движок | Сканов | Avg OCR text F1 | Avg OCR order |
|---|---|---|---|
| unidoc | 4 | 0.970 | 0.885 |

Движки сравнивались на первых 1 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `dirty_udhr_en` | unidoc | 6.83 | 1 | 1726 | 0 | 0 | 0.991 | 0.899 |
| `dirty_udhr_ru` | unidoc | 11.04 | 1 | 3580 | 0 | 0 | 0.922 | 0.729 |
| `dirty_udhr_fr` | unidoc | 7.27 | 1 | 2150 | 0 | 0 | 0.973 | 0.962 |
| `dirty_udhr_es` | unidoc | 7.08 | 1 | 1760 | 0 | 0 | 0.993 | 0.949 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/dirty_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/dirty_corpus.json --ids dirty_udhr_en,dirty_udhr_ru,dirty_udhr_fr,dirty_udhr_es --engines unidoc --max-pages 1
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
