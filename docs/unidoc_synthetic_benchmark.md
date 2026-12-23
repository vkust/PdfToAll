# Бенчмарк движков PdfToAll

Сгенерировано: 2026-12-23T20:27:04+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.31, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/corpus/` (7 документов: цифровой отчёт, две колонки, три колонки, таблицы, кириллица, два image-only скана). Метрики: **text F1** — совпадение слов без учёта порядка; **order** — SequenceMatcher по последовательности слов (ловит перемешивание колонок); **table recall / cell acc** — доля найденных таблиц и точных ячеек по координатам. Время — `parse()`, после прогрева движка.

## Сводка

| Движок | Документов | Avg text F1 | Avg order | Table recall | Cell accuracy | Всего, с | Среднее, с |
|---|---|---|---|---|---|---|---|
| native | 7/7 | 0.714 | 0.576 | 0.600 | 0.600 | 0.88 | 0.12 |
| unidoc | 7/7 | 0.994 | 0.994 | 1.000 | 0.988 | 7.72 | 1.10 |

Прогрев (первый вызов, не входит в итоги): native — 0.1 с, unidoc — 0.1 с.

## Вывод для `--engine auto`

- **Цифровой PDF без колонок → `native`**: простой отчёт, таблицы и кириллица извлекаются за десятки миллисекунд; таблицы и текст совпадают с эталоном (на отчёте text F1 0.975 из-за переноса слов).
- **Цифровой PDF с колонками (`columns=2` или `columns>=3`) → `docling`**: native смешивает колонки (на two_column order 0.544, на three_column 0.468); docling держит порядок 1.000; marker на two_column теряет мелкие заголовки (text F1 0.964), на three_column order 0.660. Если docling не установлен — fallback marker, затем native.
- **Скан (`scanned=true`) → `marker`**: оба скана прочитаны за ~3.2 с с text F1 1.000 и таблицами 1.000; docling медленнее (~20–24 с) и даёт 0.979–1.000; fallback docling, если marker недоступен; если нет ни одного OCR-движка — `EngineError` (не пустой файл).

Именно эта логика реализована в `detect()` + `resolve_engine("auto", src)`.

## По документам

| Документ | Движок | Время, с | Text F1 | Order | Table recall | Cell acc | Символов | Auto |
|---|---|---|---|---|---|---|---|---|
| digital_report | native | 0.07 | 1.000 | 1.000 | 1.000 | 1.000 | 680 | native |
| digital_report | unidoc | 0.06 | 1.000 | 1.000 | 1.000 | 1.000 | 680 | native |
| two_column | native | 0.06 | 1.000 | 0.544 | 1.000 | 1.000 | 801 | docling |
| two_column | unidoc | 0.05 | 1.000 | 1.000 | 1.000 | 1.000 | 801 | docling |
| tables | native | 0.06 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| tables | unidoc | 0.06 | 1.000 | 1.000 | 1.000 | 1.000 | 322 | native |
| three_column | native | 0.04 | 1.000 | 0.489 | 1.000 | 1.000 | 589 | docling |
| three_column | unidoc | 0.04 | 1.000 | 1.000 | 1.000 | 1.000 | 589 | docling |
| cyrillic_digital | native | 0.07 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| cyrillic_digital | unidoc | 0.05 | 1.000 | 1.000 | 1.000 | 1.000 | 267 | native |
| scan_cyrillic | native | 0.39 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_cyrillic | unidoc | 3.53 | 0.979 | 0.979 | 1.000 | 0.938 | 267 | marker |
| scan_english | native | 0.19 | 0.000 | 0.000 | 0.000 | 0.000 | 0 | marker |
| scan_english | unidoc | 3.94 | 0.979 | 0.979 | 1.000 | 1.000 | 560 | marker |

## Как воспроизвести

```bash
python benchmarks/build_corpus.py   # пересобрать корпус (нужен Edge для кириллического PDF)
python benchmarks/run_benchmark.py --markdown docs/benchmark.md --json benchmarks/results.json
```

LibreOffice-мост в этом прогоне не участвует: на машине без `unoconvert`/LibreOffice он недоступен.
