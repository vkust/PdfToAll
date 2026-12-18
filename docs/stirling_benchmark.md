# Сравнение со Stirling-PDF на публичном корпусе

Сгенерировано: 2026-12-18T07:35:29+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.15, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/public_corpus.json` — реальные публичные PDF разных макетов (статьи arXiv, форма IRS, документы ООН на английском и русском, производный скан). Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `arxiv_attention` | digital, english, academic, single_column | [arXiv:1706.03762 — Attention Is All You Need](https://arxiv.org/pdf/1706.03762) | arXiv non-exclusive distribution license |
| `arxiv_resnet` | digital, english, academic, two_column | [arXiv:1512.03385 — Deep Residual Learning for Image Recognition](https://arxiv.org/pdf/1512.03385) | arXiv non-exclusive distribution license |
| `arxiv_bert` | digital, english, academic, two_column | [arXiv:1810.04805 — BERT: Pre-training of Deep Bidirectional Transformers](https://arxiv.org/pdf/1810.04805) | arXiv non-exclusive distribution license |
| `irs_w9` | digital, english, form, tables, two_column | [IRS Form W-9 (Rev. March 2024)](https://www.irs.gov/pub/irs-pdf/fw9.pdf) | US Government work (public domain) |
| `un_udhr_ru` | digital, russian, single_column | [UN Audiovisual Library of International Law — Всеобщая декларация прав человека](https://legal.un.org/avl/pdf/ha/udhr/udhr_ph_r.pdf) | United Nations document |
| `un_udhr_en` | digital, english, single_column | [UN Archives — Universal Declaration of Human Rights](https://archives.un.org/sites/archives.un.org/files/UDHR/udhr.pdf) | United Nations document |
| `scan_udhr_ru` | scan, russian, derived_scan | Pages 1–2 of un_udhr_ru.pdf rasterized to images (150 dpi) (derived from `un_udhr_ru`) | United Nations document (derived scan) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **7/7**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `arxiv_attention` | 1 | нет | native | native | да |
| `arxiv_resnet` | 2 | нет | docling | docling | да |
| `arxiv_bert` | 2 | нет | docling | docling | да |
| `irs_w9` | 2 | нет | docling | docling | да |
| `un_udhr_ru` | 1 | нет | native | native | да |
| `un_udhr_en` | 1 | нет | native | native | да |
| `scan_udhr_ru` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| native | 7/7 | 8.98 | 1.28 | 85499 | 10 | 22 |
| stirling | 7/7 | 6.74 | 0.96 | 85121 | 4 | 0 |

Движки сравнивались на первых 4 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу. Усечены: `arxiv_attention`, `arxiv_resnet`, `arxiv_bert`, `irs_w9`, `un_udhr_en`.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `arxiv_attention` | native | 1.22 | 4 | 11406 | 0 | 3 | — | — |
| `arxiv_attention` | stirling | 2.79 | — | 10983 | 1 | — | — | — |
| `arxiv_resnet` | native | 1.65 | 4 | 18247 | 1 | 2 | — | — |
| `arxiv_resnet` | stirling | 1.71 | — | 18752 | 2 | — | — | — |
| `arxiv_bert` | native | 2.68 | 4 | 16842 | 5 | 15 | — | — |
| `arxiv_bert` | stirling | 0.69 | — | 16594 | 0 | — | — | — |
| `irs_w9` | native | 1.73 | 4 | 28508 | 4 | 0 | — | — |
| `irs_w9` | stirling | 0.53 | — | 28357 | 1 | — | — | — |
| `un_udhr_ru` | native | 0.56 | 2 | 5218 | 0 | 0 | — | — |
| `un_udhr_ru` | stirling | 0.19 | — | 5200 | 0 | — | — | — |
| `un_udhr_en` | native | 0.29 | 4 | 5278 | 0 | 0 | — | — |
| `un_udhr_en` | stirling | 0.35 | — | 5235 | 0 | — | — | — |
| `scan_udhr_ru` | native | 0.86 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_ru` | stirling | 0.48 | — | 0 | 0 | — | 0.000 | 0.000 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py
python benchmarks/run_public_benchmark.py --markdown docs/public_benchmark.md --json benchmarks/public_results.json
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
