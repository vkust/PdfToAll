# Бенчмарк движков PdfToAll

Сгенерировано: 2026-12-17T19:41:32+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.7, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/corpus/` (6 документов: цифровой отчёт, две колонки, таблицы, кириллица, два image-only скана). Метрики: **text F1** — совпадение слов без учёта порядка; **order** — SequenceMatcher по последовательности слов (ловит перемешивание колонок); **table recall / cell acc** — доля найденных таблиц и точных ячеек по координатам. Время — `parse()`, после прогрева движка.

## Сводка

| Движок | Документов | Avg text F1 | Avg order | Table recall | Cell accuracy | Всего, с | Среднее, с |
|---|---|---|---|---|---|---|---|
| native | 6/6 | 0.662 | 0.587 | 0.600 | 0.600 | 0.61 | 0.10 |
| docling | 6/6 | 0.996 | 0.992 | 1.000 | 1.000 | 84.87 | 14.14 |
| marker | 6/6 | 0.994 | 0.994 | 1.000 | 1.000 | 18.45 | 3.08 |

Прогрев (первый вызов, не входит в итоги): native — 0.2 с, docling — 35.4 с, marker — 7.0 с.

## Вывод для `--engine auto`

- **Цифровой PDF без колонок → `native`**: простой отчёт, таблицы и кириллица извлекаются за десятки миллисекунд; таблицы и текст совпадают с эталоном (на отчёте text F1 0.975 из-за переноса слов).
- **Цифровой PDF с двумя колонками (`multi_column=true`) → `docling`**: native смешивает колонки (order 0.544), docling держит порядок 1.000; marker тоже читает колонки, но теряет мелкие заголовки (text F1 0.964). Если docling не установлен — fallback marker, затем native.
- **Скан (`scanned=true`) → `marker`**: оба скана прочитаны за ~3.2 с с text F1 1.000 и таблицами 1.000; docling медленнее (~20–24 с) и даёт 0.979–1.000; fallback docling, если marker недоступен; если нет ни одного OCR-движка — `EngineError` (не пустой файл).

Именно эта логика реализована в `detect()` + `resolve_engine("auto", src)`.

## По документам

| Документ | Движок | Время, с | Text F1 | Order | Table recall | Cell acc | Символов | Auto |
|---|---|---|---|---|---|---|---|---|
| digital_report | native | 0.04 | 0.975 | 0.975 | 1.000 | 1.000 | 710 | native |
| digital_report | docling | 12.26 | 0.996 | 0.996 | 1.000 | 1.000 | 677 | native |
| digital_report | marker | 3.19 | 1.000 | 1.000 | 1.000 | 1.000 | 680 | native |
| two_column | native | 0.04 | 1.000 | 0.544 | 1.000 | 1.000 | 801 | docling |
| two_column | docling | 8.50 | 1.000 | 1.000 | 1.000 | 1.000 | 801 | docling |
| two_column | marker | 2.79 | 0.964 | 0.964 | 1.000 | 1.000 | 744 | docling |
| tables | native | 0.03 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| tables | docling | 12.20 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| tables | marker | 3.34 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| cyrillic_digital | native | 0.05 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| cyrillic_digital | docling | 10.60 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| cyrillic_digital | marker | 3.00 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| scan_cyrillic | native | 0.21 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_cyrillic | docling | 19.01 | 0.979 | 0.979 | 1.000 | 1.000 | 267 | marker |
| scan_cyrillic | marker | 3.00 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | marker |
| scan_english | native | 0.24 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_english | docling | 22.30 | 1.000 | 0.979 | 1.000 | 1.000 | 563 | marker |
| scan_english | marker | 3.14 | 1.000 | 1.000 | 1.000 | 1.000 | 564 | marker |

## Как воспроизвести

```bash
python benchmarks/build_corpus.py   # пересобрать корпус (нужен Edge для кириллического PDF)
python benchmarks/run_benchmark.py --markdown docs/benchmark.md --json benchmarks/results.json
```

LibreOffice-мост в этом прогоне не участвует: на машине без `unoconvert`/LibreOffice он недоступен.
