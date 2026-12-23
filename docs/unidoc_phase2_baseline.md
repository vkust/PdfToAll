# UniDoc Phase 2 gate

Сгенерировано: 2026-12-23T21:40:26+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версия pdftoall: 0.1.31.

Движок: `unidoc`; бинарь: `C:\Users\vkust\AppData\Local\Temp\opencode\unidoc-target\release\unidoc-engine.exe`; модели: `C:\Users\vkust\Yandex.Disk\projects\unidoc-engine\models`; корпус: `benchmarks/public_corpus`.

Итог: **FAIL** (провалены: `dirty`, `camera`, `handwriting`, `tables`).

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
| `dirty` | FAIL | avg F1 0.1290, avg order 0.0888, документов OK 4/4 |
| `camera` | FAIL | avg F1 0.1135, avg order 0.0992, документов OK 4/4 |
| `handwriting` | FAIL | avg F1 0.4685, avg order 0.4336, документов OK 1/1 |
| `tables` | FAIL | native 10, unidoc 2, recall 0.2000, ложных таблиц: 0 |

## OCR по документам

| Гейт | Документ | F1 | order | chars | pages | seconds | Ошибка |
|---|---|---|---|---|---|---|---|
| `dirty` | `dirty_udhr_en` | 0.1593 | 0.1283 | 854 | 1 | 6.18 | — |
| `dirty` | `dirty_udhr_ru` | 0.0240 | 0.0240 | 196 | 1 | 9.68 | — |
| `dirty` | `dirty_udhr_fr` | 0.2208 | 0.1244 | 1386 | 1 | 5.86 | — |
| `dirty` | `dirty_udhr_es` | 0.1120 | 0.0784 | 307 | 1 | 5.63 | — |
| `camera` | `camera_udhr_en` | 0.1456 | 0.1402 | 497 | 1 | 5.95 | — |
| `camera` | `camera_udhr_ru` | 0.0205 | 0.0205 | 99 | 1 | 10.06 | — |
| `camera` | `camera_udhr_fr` | 0.1748 | 0.1515 | 727 | 1 | 6.62 | — |
| `camera` | `camera_udhr_es` | 0.1130 | 0.0847 | 305 | 1 | 5.83 | — |
| `handwriting` | `gettysburg_bliss` | 0.4685 | 0.4336 | 1535 | 3 | 9.37 | — |

## Таблицы по документам

| Документ | native | unidoc | страниц native/unidoc | native, с | unidoc, с | Ошибка |
|---|---|---|---|---|---|---|
| `arxiv_attention` | 0 | 0 | 4/4 | 1.94 | 0.41 | — |
| `arxiv_resnet` | 0 | 0 | 4/4 | 2.37 | 0.37 | — |
| `arxiv_bert` | 5 | 0 | 4/4 | 3.43 | 0.27 | — |
| `irs_w9` | 5 | 2 | 4/4 | 3.09 | 0.28 | — |
| `un_udhr_ru` | 0 | 0 | 2/2 | 0.59 | 0.12 | — |
| `un_udhr_en` | 0 | 0 | 4/4 | 0.37 | 0.08 | — |
| `scan_udhr_ru` | 0 | 0 | 2/2 | 0.76 | 15.26 | — |

Документы без таблиц в native (ложные таблицы запрещены): `arxiv_attention`, `arxiv_resnet`, `un_udhr_ru`, `un_udhr_en`, `scan_udhr_ru`.

## Провалы

- dirty: avg OCR text F1 0.1290 < 0.8500
- dirty: avg OCR order 0.0888 < 0.8500
- camera: avg OCR text F1 0.1135 < 0.8500
- camera: avg OCR order 0.0992 < 0.8500
- handwriting: avg OCR text F1 0.4685 < 0.5500
- handwriting: avg OCR order 0.4336 < 0.5000
- tables: table recall 0.2000 (unidoc 2 / native 10) < 0.8000

## Как воспроизвести

```bash
python benchmarks/unidoc_phase2_gate.py --bin <unidoc-engine.exe> \
    --json benchmarks/unidoc_phase2_baseline.json \
    --markdown docs/unidoc_phase2_baseline.md
```
