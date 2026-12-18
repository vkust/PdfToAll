# Бенчмарк OCR на «грязных» сканах UDHR

Сгенерировано: 2026-12-18T06:40:59+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.12, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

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
| native | 4/4 | 2.84 | 0.71 | 0 | 0 | 4 |
| docling | 4/4 | 181.76 | 45.44 | 4988 | 0 | 0 |
| marker | 4/4 | 17.68 | 4.42 | 9111 | 0 | 0 |

## Качество OCR на производных сканах

| Движок | Сканов | Avg OCR text F1 | Avg OCR order |
|---|---|---|---|
| native | 4 | 0.000 | 0.000 |
| docling | 4 | 0.521 | 0.492 |
| marker | 4 | 0.992 | 0.991 |

Движки сравнивались на первых 1 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `dirty_udhr_en` | native | 0.64 | 1 | 0 | 0 | 1 | 0.000 | 0.000 |
| `dirty_udhr_en` | docling | 56.66 | 1 | 1530 | 0 | 0 | 0.877 | 0.865 |
| `dirty_udhr_en` | marker | 7.03 | 1 | 1728 | 0 | 0 | 1.000 | 1.000 |
| `dirty_udhr_ru` | native | 0.93 | 1 | 0 | 0 | 1 | 0.000 | 0.000 |
| `dirty_udhr_ru` | docling | 45.47 | 1 | 1698 | 0 | 0 | 0.227 | 0.140 |
| `dirty_udhr_ru` | marker | 3.94 | 1 | 3469 | 0 | 0 | 0.987 | 0.985 |
| `dirty_udhr_fr` | native | 0.45 | 1 | 0 | 0 | 1 | 0.000 | 0.000 |
| `dirty_udhr_fr` | docling | 43.51 | 1 | 9 | 0 | 0 | 0.000 | 0.000 |
| `dirty_udhr_fr` | marker | 3.51 | 1 | 2151 | 0 | 0 | 0.981 | 0.981 |
| `dirty_udhr_es` | native | 0.82 | 1 | 0 | 0 | 1 | 0.000 | 0.000 |
| `dirty_udhr_es` | docling | 36.11 | 1 | 1751 | 0 | 0 | 0.981 | 0.961 |
| `dirty_udhr_es` | marker | 3.19 | 1 | 1763 | 0 | 0 | 1.000 | 1.000 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** путь доступен через `--engines native,libreoffice` (нужны LibreOffice с PDF-импортом и `unoconvert` из `unoserver`). На текущей Windows-машине LibreOffice/`unoconvert` не установлены, поэтому строка LibreOffice в этом отчёте не строилась; в CI job `libreoffice` мост проверяется отдельно.
- **Stirling-PDF:** автоматизированного CLI/API-прогона в репозитории нет; для ручного сравнения используйте те же PDF из `benchmarks/public_corpus/` и сравнивайте DOCX/PPTX/XLSX, получаемые веб-интерфейсом Stirling. Результат стоит добавить в отчёт после установки Stirling/Java.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/dirty_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/dirty_corpus.json --ids dirty_udhr_en,dirty_udhr_ru,dirty_udhr_fr,dirty_udhr_es --engines native,docling,marker --max-pages 1
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
