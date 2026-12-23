# UniDoc camera scans

Сгенерировано: 2026-12-23T20:31:50+00:00 на `Windows-11-10.0.26300-SP0`, Python 3.12.10. Версии: pdftoall 0.1.31, docling 2.159.1, marker-pdf 2.2.1, easyocr 1.7.2

Корпус: `benchmarks/camera_corpus.json` — «Камерные» сканы публичных UDHR (en/ru/fr/es, 1 страница): перспектива, тени/неравномерная засветка, наклон, шум и JPEG. Сами PDF не коммитятся; URL, размеры и SHA-256 зафиксированы в манифесте, скачивание — `python benchmarks/fetch_public_corpus.py --manifest benchmarks/camera_corpus.json`.

## Документы

| ID | Тип | Источник | Лицензия |
|---|---|---|---|
| `camera_udhr_en` | camera_scan, english, derived_scan | Page 1 of un_udhr_en camera-degraded: 130 dpi, -1.8°, perspective 0.045, shadow 0.35, noise 10, blur 0.9, JPEG 55 (derived from `un_udhr_en`) | United Nations document (derived camera scan) |
| `camera_udhr_ru` | camera_scan, russian, derived_scan | Page 1 of un_udhr_ru camera-degraded: 120 dpi, +2.2°, perspective 0.055, shadow 0.40, noise 12, blur 0.8, JPEG 50 (derived from `un_udhr_ru`) | United Nations document (derived camera scan) |
| `camera_udhr_fr` | camera_scan, french, derived_scan | Page 1 of un_udhr_fr camera-degraded: 110 dpi, +1.5°, perspective 0.06, shadow 0.30, noise 8, blur 1.0, JPEG 45 (derived from `un_udhr_fr`) | United Nations document (derived camera scan) |
| `camera_udhr_es` | camera_scan, spanish, derived_scan | Page 1 of un_udhr_es camera-degraded: 140 dpi, -2.0°, perspective 0.04, shadow 0.45, noise 14, blur 0.9, JPEG 55 (derived from `un_udhr_es`) | United Nations document (derived camera scan) |

## Авто-роутинг (`detect()` + `resolve_engine("auto")`)

Совпадений с ожидаемым движком: **4/4**.

| Документ | Колонок | Скан | Ожидаемый движок | `auto` | Совпало |
|---|---|---|---|---|---|
| `camera_udhr_en` | 1 | да | marker | marker | да |
| `camera_udhr_ru` | 1 | да | marker | marker | да |
| `camera_udhr_fr` | 1 | да | marker | marker | да |
| `camera_udhr_es` | 1 | да | marker | marker | да |

## Сводка по движкам

| Движок | Документов OK | Всего, с | Среднее, с | Символов | Таблиц | Изображений |
|---|---|---|---|---|---|---|
| unidoc | 4/4 | 29.36 | 7.34 | 1628 | 0 | 0 |

## Качество OCR на производных сканах

| Движок | Сканов | Avg OCR text F1 | Avg OCR order |
|---|---|---|---|
| unidoc | 4 | 0.113 | 0.099 |

Движки сравнивались на первых 1 страницах каждого документа (`--max-pages`); `detect()` и `auto` считались по полному файлу.

## По документам

| Документ | Движок | Время, с | Страниц | Символов | Таблиц | Картинок | OCR text F1 | OCR order |
|---|---|---|---|---|---|---|---|---|
| `camera_udhr_en` | unidoc | 6.26 | 1 | 497 | 0 | 0 | 0.146 | 0.140 |
| `camera_udhr_ru` | unidoc | 10.35 | 1 | 99 | 0 | 0 | 0.021 | 0.021 |
| `camera_udhr_fr` | unidoc | 6.84 | 1 | 727 | 0 | 0 | 0.175 | 0.151 |
| `camera_udhr_es` | unidoc | 5.91 | 1 | 305 | 0 | 0 | 0.113 | 0.085 |

## Сравнение с LibreOffice / Stirling

- **LibreOffice:** доступен через `--engines native,libreoffice` (`unoconvert` или прямой `soffice --headless --infilter`); отчёт сравнения — `docs/libreoffice_benchmark.md`.
- **Stirling-PDF:** доступен через `--engines native,stirling` при запущенном сервере (`STIRLING_URL`, по умолчанию `http://127.0.0.1:8080`; `POST /api/v1/convert/pdf/word` с полями `fileInput` и `outputFormat=docx`); отчёт сравнения — `docs/stirling_benchmark.md`.

## Как воспроизвести

```bash
python benchmarks/fetch_public_corpus.py --manifest benchmarks/camera_corpus.json
python benchmarks/run_public_benchmark.py --manifest benchmarks/camera_corpus.json --ids camera_udhr_en,camera_udhr_ru,camera_udhr_fr,camera_udhr_es --engines unidoc --max-pages 1
# при наличии LibreOffice/unoconvert:
python benchmarks/run_public_benchmark.py --engines native,docling,marker,libreoffice
```
