# Мост в LibreOffice: как это работает и где ломается

Путь `--libreoffice` — **экспериментальный**. Он даёт максимально похожую на PDF вёрстку ценой
редактируемости (текст приезжает текстовыми рамками, а не абзацами).

Статус проверки: на GitHub Actions (`ubuntu-latest`, LibreOffice 24.2) job `libreoffice` зелёный —
конвертация PDF → DOCX через `unoconvert` проходит и валидация результата её принимает. Локально на Windows 11
проверено с LibreOffice 26.8.3 (распакованный MSI): прямой `soffice.com --headless --infilter=writer_pdf_import
--convert-to docx` создаёт валидный DOCX; отчёт сравнения — `docs/libreoffice_benchmark.md`.
На нашем минимальном контейнере (те же пакеты, но собранный образ) PDF-импорт возвращает документ-ошибку —
поэтому job помечен `continue-on-error`, а результат всегда проверяется перед выдачей.

## Механика: фильтр импорта, а не экспорта

`soffice --convert-to docx:writer_pdf_import` **не работает**: `--convert-to` ожидает фильтр
*экспорта*, поэтому LibreOffice пытается сохранить результат в формате, которого нет
(`Error: no export filter`), либо импортирует PDF как документ Draw и падает на сохранении в DOCX
(`impl_store ... Class:Parameter`).

Правильный способ — форсировать фильтр *импорта*:

```bash
unoconvert --input-filter writer_pdf_import  --convert-to docx  in.pdf out.docx   # Writer
unoconvert --input-filter impress_pdf_import --convert-to pptx  in.pdf out.pptx   # Impress
```

`unoconvert` входит в пакет [unoserver](https://github.com/unoconv/unoserver) и общается с уже
запущенным `unoserver` по UNO-сокету (по умолчанию 127.0.0.1:2003). `pdftoall` поднимает сервер сам,
если порт закрыт, и гасит его после конвертации.

Если `unoconvert` нет, мост использует прямой CLI LibreOffice:

```bash
soffice --headless --norestore \
  -env:UserInstallation=file:///tmp/lo-profile \
  --infilter=writer_pdf_import --convert-to docx --outdir out in.pdf
# на Windows вместо soffice — soffice.com (консольный вывод)
```

Проверено на LibreOffice 26.8.3 (распакованный MSI, Windows 11): запуск
`soffice.com --headless --infilter=writer_pdf_import --convert-to docx --outdir ...` создаёт валидный
DOCX, который проходит `validate_libreoffice_output()`. `convert_with_libreoffice()` выбирает `unoconvert`, если он найден, иначе
`soffice_path()`: переменная `PDFTOALL_SOFFICE`, `PATH` или стандартные пути установки; на каждый вызов
создаётся отдельный временный профиль `-env:UserInstallation`. `--convert-to docx:writer_pdf_import`
по-прежнему не использовать — правильный фильтр импорта задаёт `--infilter`.

Установка:

```bash
sudo apt install libreoffice-writer-nogui libreoffice-impress-nogui libreoffice-draw-nogui python3-uno
python3 -m pip install unoserver        # ставится в системный python, где есть модуль uno
```

Windows: обычный установщик LibreOffice кладёт `soffice.com` в `Program Files\LibreOffice\program`
(подхватывается автоматически); для распакованного MSI или нестандартного пути задайте
`PDFTOALL_SOFFICE=C:\path\to\program\soffice.com`. `unoconvert` на Windows не обязателен.

## Ловушка, на которую мы наступили

Если в сборке LibreOffice не работает PDF-импорт (нет `libreoffice-draw`, битая сборка, минимальный
контейнер), конвертация **не падает с ошибкой**, а молча создаёт документ с текстом
*"This PDF file is encrypted and can't be opened."* Внешне это валидный `.docx`/`.pptx` размером 5–7 КБ.

Поэтому `validate_libreoffice_output()` читает результат и отвергает такой файл с внятной диагностикой.
Никогда не убирайте эту проверку: без неё пользователь получает пустой документ вместо ошибки.

## Что поддерживается

| Цель | Фильтр импорта | Комментарий |
|---|---|---|
| docx / odt / rtf | `writer_pdf_import` | страница разбирается как Writer-документ из рамок |
| pptx / odp | `impress_pdf_import` | страница = слайд, объекты остаются объектами |
| xlsx | — | LibreOffice так не умеет (Draw → Calc невозможен); для таблиц используйте native-движок |

## Как проверить на своей машине

```bash
pdftoall convert report.pdf --libreoffice -f docx,pptx
```

Если приходит `EngineError: LibreOffice PDF import is not working here` — импорт в этой сборке
не работает; ставьте `libreoffice-draw` или используйте native-движок. Эта проверка не входит в
обязательный CI-прогон, потому что корректность PDF-импорта зависит от дистрибутива и версии
LibreOffice, а не от нашего кода.
