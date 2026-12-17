# Бенчмарк движков PdfToAll

Сгенерировано: 2026-12-17T19:20:33+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.6, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/corpus/` (6 документов: цифровой отчёт, две колонки, таблицы, кириллица, два image-only скана). Метрики: **text F1** — совпадение слов без учёта порядка; **order** — SequenceMatcher по последовательности слов (ловит перемешивание колонок); **table recall / cell acc** — доля найденных таблиц и точных ячеек по координатам. Время — `parse()`, после прогрева движка.

## Сводка

| Движок | Документов | Avg text F1 | Avg order | Table recall | Cell accuracy | Всего, с | Среднее, с |
|---|---|---|---|---|---|---|---|
| native | 6/6 | 0.662 | 0.587 | 0.600 | 0.600 | 0.19 | 0.03 |
| docling | 6/6 | 0.996 | 0.992 | 1.000 | 1.000 | 88.62 | 14.77 |
| marker | 6/6 | 0.994 | 0.994 | 1.000 | 1.000 | 18.75 | 3.12 |

Прогрев (первый вызов, не входит в итоги): native — 0.3 с, docling — 38.3 с, marker — 7.4 с.

## Вывод для `--engine auto`

- **Цифровой PDF без колонок → `native`**: простой отчёт, таблицы и кириллица извлекаются за десятки миллисекунд; таблицы и текст совпадают с эталоном (на отчёте text F1 0.975 из-за переноса слов).
- **Цифровой PDF с двумя колонками (`multi_column=true`) → `docling`**: native смешивает колонки (order 0.544), docling держит порядок 1.000; marker тоже читает колонки, но теряет мелкие заголовки (text F1 0.964). Если docling не установлен — fallback marker, затем native.
- **Скан (`scanned=true`) → `marker`**: оба скана прочитаны за ~3.2 с с text F1 1.000 и таблицами 1.000; docling медленнее (~20–24 с) и даёт 0.979–1.000; fallback docling, если marker недоступен; если нет ни одного OCR-движка — `EngineError` (не пустой файл).

Именно эта логика реализована в `detect()` + `resolve_engine("auto", src)` (версия 0.1.6).

## По документам

| Документ | Движок | Время, с | Text F1 | Order | Table recall | Cell acc | Символов | Auto |
|---|---|---|---|---|---|---|---|---|
| digital_report | native | 0.05 | 0.975 | 0.975 | 1.000 | 1.000 | 710 | native |
| digital_report | docling | 12.89 | 0.996 | 0.996 | 1.000 | 1.000 | 677 | native |
| digital_report | marker | 3.33 | 1.000 | 1.000 | 1.000 | 1.000 | 680 | native |
| two_column | native | 0.04 | 1.000 | 0.544 | 1.000 | 1.000 | 801 | docling |
| two_column | docling | 8.72 | 1.000 | 1.000 | 1.000 | 1.000 | 801 | docling |
| two_column | marker | 2.87 | 0.964 | 0.964 | 1.000 | 1.000 | 744 | docling |
| tables | native | 0.03 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| tables | docling | 13.23 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| tables | marker | 3.28 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| cyrillic_digital | native | 0.05 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| cyrillic_digital | docling | 10.62 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| cyrillic_digital | marker | 3.08 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| scan_cyrillic | native | 0.01 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_cyrillic | docling | 19.96 | 0.979 | 0.979 | 1.000 | 1.000 | 267 | marker |
| scan_cyrillic | marker | 3.17 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | marker |
| scan_english | native | 0.01 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_english | docling | 23.19 | 1.000 | 0.979 | 1.000 | 1.000 | 563 | marker |
| scan_english | marker | 3.03 | 1.000 | 1.000 | 1.000 | 1.000 | 564 | marker |

## Как воспроизвести

```bash
python benchmarks/build_corpus.py   # пересобрать корпус (нужен Edge для кириллического PDF)
python benchmarks/run_benchmark.py --markdown docs/benchmark.md --json benchmarks/results.json
```

LibreOffice-мост в этом прогоне не участвует: на машине без `unoconvert`/LibreOffice он недоступен.
