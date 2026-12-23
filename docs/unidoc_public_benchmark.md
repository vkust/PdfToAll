# UniDoc public benchmark

Сгенерировано: 2026-12-23T20:30:28+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.31, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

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
| native | 7/7 | 12.63 | 1.80 | 85503 | 10 | 29 |
| unidoc | 7/7 | 17.37 | 2.48 | 89591 | 2 | 8 |

Движки сравнивались на первых 4 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу. Усечены: `arxiv_attention`, `arxiv_resnet`, `arxiv_bert`, `irs_w9`, `un_udhr_en`.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `arxiv_attention` | native | 1.75 | 4 | 11402 | 0 | 4 | — | — |
| `arxiv_attention` | unidoc | 0.42 | 4 | 11372 | 0 | 3 | — | — |
| `arxiv_resnet` | native | 2.48 | 4 | 18124 | 0 | 5 | — | — |
| `arxiv_resnet` | unidoc | 0.36 | 4 | 17875 | 0 | 3 | — | — |
| `arxiv_bert` | native | 3.57 | 4 | 16940 | 5 | 16 | — | — |
| `arxiv_bert` | unidoc | 0.29 | 4 | 16366 | 0 | 1 | — | — |
| `irs_w9` | native | 3.06 | 4 | 28542 | 5 | 2 | — | — |
| `irs_w9` | unidoc | 0.30 | 4 | 28275 | 2 | 1 | — | — |
| `un_udhr_ru` | native | 0.57 | 2 | 5217 | 0 | 0 | — | — |
| `un_udhr_ru` | unidoc | 0.12 | 2 | 5217 | 0 | 0 | — | — |
| `un_udhr_en` | native | 0.49 | 4 | 5278 | 0 | 0 | — | — |
| `un_udhr_en` | unidoc | 0.08 | 4 | 5278 | 0 | 0 | — | — |
| `scan_udhr_ru` | native | 0.72 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_ru` | unidoc | 15.81 | 2 | 5208 | 0 | 0 | 0.981 | 0.960 |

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
