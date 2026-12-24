# UniDoc Phase 2 gate

Сгенерировано: 2026-12-24T07:09:10+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версия pdftoall: 0.1.31.

Движок: `unidoc`; бинарь: `unidoc-engine.exe`; модели: `models`; корпус: `benchmarks/public_corpus`.

Итог: **PASS**.

## Пороги

| Гейт | Метрика | Порог |
|---|---|---|
| `dirty` | avg OCR text F1 / order | 0.85 / 0.85 |
| `camera` | avg OCR text F1 / order | 0.85 / 0.85 |
| `handwriting` | text F1 / order | 0.55 / 0.50 |
| `tables` | recall от native / ложные на native=0 | ≥ 0.80 / 0 таблиц |

Срезы таблиц: первые 4 стр. каждого PDF (pypdf).

## Гейты

| Гейт | Статус | Значения |
|---|---|---|
| `dirty` | PASS | avg F1 0.9698, avg order 0.8847, документов OK 4/4 |
| `camera` | PASS | avg F1 0.9617, avg order 0.9147, документов OK 4/4 |
| `handwriting` | PASS | avg F1 0.5848, avg order 0.5363, документов OK 1/1 |
| `tables` | PASS | native 10, unidoc 8, recall 0.8000, ложных таблиц: 0 |

## OCR по документам

| Гейт | Документ | F1 | order | chars | pages | seconds | Ошибка |
|---|---|---|---|---|---|---|---|
| `dirty` | `dirty_udhr_en` | 0.9911 | 0.8988 | 1726 | 1 | 6.67 | — |
| `dirty` | `dirty_udhr_ru` | 0.9223 | 0.7290 | 3580 | 1 | 10.56 | — |
| `dirty` | `dirty_udhr_fr` | 0.9728 | 0.9619 | 2150 | 1 | 7.16 | — |
| `dirty` | `dirty_udhr_es` | 0.9932 | 0.9490 | 1760 | 1 | 6.88 | — |
| `camera` | `camera_udhr_en` | 0.9929 | 0.9681 | 1726 | 1 | 7.10 | — |
| `camera` | `camera_udhr_ru` | 0.8737 | 0.7221 | 3575 | 1 | 10.79 | — |
| `camera` | `camera_udhr_fr` | 0.9905 | 0.9823 | 2154 | 1 | 7.36 | — |
| `camera` | `camera_udhr_es` | 0.9898 | 0.9864 | 1761 | 1 | 7.28 | — |
| `handwriting` | `gettysburg_bliss` | 0.5848 | 0.5363 | 1571 | 3 | 13.66 | — |

## Таблицы по документам

| Документ | native | unidoc | страниц native/unidoc | native, с | unidoc, с | Ошибка |
|---|---|---|---|---|---|---|
| `arxiv_attention` | 0 | 0 | 4/4 | 2.00 | 0.41 | — |
| `arxiv_resnet` | 0 | 0 | 4/4 | 2.44 | 0.32 | — |
| `arxiv_bert` | 5 | 0 | 4/4 | 3.57 | 0.27 | — |
| `irs_w9` | 5 | 8 | 4/4 | 3.15 | 0.42 | — |
| `un_udhr_ru` | 0 | 0 | 2/2 | 0.62 | 0.12 | — |
| `un_udhr_en` | 0 | 0 | 4/4 | 0.39 | 0.08 | — |
| `scan_udhr_ru` | 0 | 0 | 2/2 | 0.86 | 16.12 | — |

Документы без таблиц в native (ложные таблицы запрещены): `arxiv_attention`, `arxiv_resnet`, `un_udhr_ru`, `un_udhr_en`, `scan_udhr_ru`.

## Провалы

Провалов нет.

## Как воспроизвести

```bash
python benchmarks/unidoc_phase2_gate.py --bin <unidoc-engine.exe> \
    --json benchmarks/unidoc_phase2_results.json \
    --markdown docs/unidoc_phase2_gate.md
```
