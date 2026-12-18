# Бенчмарк на публичном корпусе PDF

Сгенерировано: 2026-12-18T06:18:56+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.12, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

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
| native | 7/7 | 8.27 | 1.18 | 85499 | 10 | 22 |
| docling | 7/7 | 255.57 | 36.51 | 89569 | 2 | 7 |
| marker | 7/7 | 67.64 | 9.66 | 92444 | 6 | 0 |

Прогрев (не входит в итоги): native — 0.7 с, docling — 76.8 с, marker — 11.8 с.

Движки сравнивались на первых 4 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу. Усечены: `arxiv_attention`, `arxiv_resnet`, `arxiv_bert`, `irs_w9`, `un_udhr_en`.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `arxiv_attention` | native | 1.03 | 4 | 11406 | 0 | 3 | — | — |
| `arxiv_attention` | docling | 27.45 | 4 | 11234 | 0 | 3 | — | — |
| `arxiv_attention` | marker | 15.56 | 4 | 11892 | 2 | 0 | — | — |
| `arxiv_resnet` | native | 1.57 | 4 | 18247 | 1 | 2 | — | — |
| `arxiv_resnet` | docling | 35.76 | 4 | 17829 | 0 | 3 | — | — |
| `arxiv_resnet` | marker | 14.15 | 4 | 19810 | 1 | 0 | — | — |
| `arxiv_bert` | native | 2.34 | 4 | 16842 | 5 | 15 | — | — |
| `arxiv_bert` | docling | 23.34 | 4 | 16413 | 0 | 1 | — | — |
| `arxiv_bert` | marker | 11.89 | 4 | 16814 | 1 | 0 | — | — |
| `irs_w9` | native | 1.93 | 4 | 28508 | 4 | 0 | — | — |
| `irs_w9` | docling | 71.33 | 4 | 28473 | 2 | 0 | — | — |
| `irs_w9` | marker | 8.90 | 4 | 28222 | 2 | 0 | — | — |
| `un_udhr_ru` | native | 0.45 | 2 | 5218 | 0 | 0 | — | — |
| `un_udhr_ru` | docling | 10.92 | 2 | 5212 | 0 | 0 | — | — |
| `un_udhr_ru` | marker | 6.63 | 2 | 5214 | 0 | 0 | — | — |
| `un_udhr_en` | native | 0.26 | 4 | 5278 | 0 | 0 | — | — |
| `un_udhr_en` | docling | 14.96 | 4 | 5278 | 0 | 0 | — | — |
| `un_udhr_en` | marker | 4.68 | 4 | 5278 | 0 | 0 | — | — |
| `scan_udhr_ru` | native | 0.69 | 2 | 0 | 0 | 2 | 0.000 | 0.000 |
| `scan_udhr_ru` | docling | 71.82 | 2 | 5130 | 0 | 0 | 0.889 | 0.881 |
| `scan_udhr_ru` | marker | 5.83 | 2 | 5214 | 0 | 0 | 0.989 | 0.989 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** путь доступен через `--engines native,libreoffice` (нужны LibreOffice с PDF-импортом и `unoconvert` из `unoserver`). На текущей Windows-машине LibreOffice/`unoconvert` не установлены, поэтому строка LibreOffice в этом отчёте не строилась; в CI job `libreoffice` мост проверяется отдельно.
- **Stirling-PDF:** автоматизированного CLI/API-прогона в репозитории нет; для ручного сравнения используйте те же PDF из `benchmarks/public_corpus/` и сравнивайте DOCX/PPTX/XLSX, получаемые веб-интерфейсом Stirling. Результат стоит добавить в отчёт после установки Stirling/Java.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py
python benchmarks/run_public_benchmark.py --markdown docs/public_benchmark.md --json benchmarks/public_results.json
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
