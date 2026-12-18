# Бенчмарк OCR на реальных публичных сканах

Сгенерировано: 2026-12-18T08:14:39+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.16, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/real_scan_corpus.json` — Реальные публичные сканы Wikimedia Commons (public domain): письма Booker T. Washington и C. D. Jackson — без синтетической деградации и без эталонной транскрипции. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/real_scan_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `booker_letter` | scan, english, real_scan | [Booker T. Washington to South Congregational Church letter (Wikimedia Commons)](https://upload.wikimedia.org/wikipedia/commons/d/d8/Booker_T_Washington_To_South_Congregational_Church_Letter_%28IA_BookerTWashingtonToSouthChurchLetter%29.pdf) | Public domain (Wikimedia Commons) |
| `jackson_letter` | scan, english, real_scan | [C. D. Jackson to Merlo Pusey letter (DPLA / Wikimedia Commons)](https://upload.wikimedia.org/wikipedia/commons/8/84/Letter%2C_C._D._Jackson_to_Merlo_Pusey_of_the_Washington_Post_-_DPLA_-_60609273fee1f818991544ef4d2c03d3.pdf) | Public domain (Wikimedia Commons) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **2/2**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `booker_letter` | 1 | да | marker | marker | да |
| `jackson_letter` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| native | 2/2 | 21.40 | 10.70 | 54 | 0 | 5 |
| docling | 2/2 | 237.04 | 118.52 | 3626 | 0 | 6 |
| marker | 2/2 | 20.03 | 10.01 | 5953 | 0 | 0 |

Движки сравнивались на первых 4 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `booker_letter` | native | 6.25 | 2 | 54 | 0 | 2 | — | — |
| `booker_letter` | docling | 125.21 | 2 | 30 | 0 | 2 | — | — |
| `booker_letter` | marker | 12.23 | 2 | 670 | 0 | 0 | — | — |
| `jackson_letter` | native | 15.14 | 3 | 0 | 0 | 3 | — | — |
| `jackson_letter` | docling | 111.84 | 3 | 3596 | 0 | 4 | — | — |
| `jackson_letter` | marker | 7.79 | 3 | 5283 | 0 | 0 | — | — |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/real_scan_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/real_scan_corpus.json --ids booker_letter,jackson_letter --engines native,docling,marker --max-pages 4
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
