"""Markdown renderer tests: headings, inline formatting, lists, tables, images, pages."""

# ruff: noqa: RUF001

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image

from pdftoall import convert
from pdftoall.cli import main
from pdftoall.model import (
    Block,
    Document,
    ImageAsset,
    Page,
    Table,
    TableCell,
    TextLine,
    TextRun,
)


def _png_bytes(size=(40, 30), color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _rich_document() -> Document:
    runs = [
        TextRun(text="plain "),
        TextRun(text="bold", bold=True),
        TextRun(text=" "),
        TextRun(text="italic", italic=True),
        TextRun(text=" "),
        TextRun(text="both", bold=True, italic=True),
        TextRun(text=" "),
        TextRun(text="under", underline=True),
        TextRun(text=" "),
        TextRun(text="blue", color="#1D6FB6"),
        TextRun(text=" "),
        TextRun(text="code", font_name="Courier New"),
    ]
    simple = Table(
        rows=[["Name", "Value"], ["alpha", "10"], ["beta", "20"]],
        cells=[
            [TableCell(text="Name", bold=True), TableCell(text="Value", bold=True)],
            [TableCell(text="alpha"), TableCell(text="10", align="right")],
            [TableCell(text="beta"), TableCell(text="20", align="right")],
        ],
    )
    merged = Table(
        rows=[["Header", ""], ["Rowspan", "x | y"]],
        col_edges=[10.0, 110.0, 210.0],
        row_edges=[10.0, 40.0, 70.0],
        cells=[
            [
                TableCell(text="Header", colspan=2, bold=True, fill="#1F2937", color="#FFFFFF"),
                None,
            ],
            [
                TableCell(text="Rowspan", rowspan=1),
                TableCell(text="x | y", align="center"),
            ],
        ],
        border_color="#000000",
    )
    blocks = [
        Block(
            kind="heading",
            level=2,
            align="center",
            text="Centered Title",
            lines=[
                TextLine(text="Centered", bbox=(10, 10, 100, 20)),
                TextLine(text="Title", bbox=(10, 24, 100, 34)),
            ],
        ),
        Block(kind="paragraph", text="rich", runs=runs, bbox=(10, 40, 500, 55)),
        Block(
            kind="paragraph",
            text="a * b _ [x] <tag> | pipe",
            bbox=(10, 60, 300, 72),
        ),
        Block(
            kind="paragraph",
            text="TOC 1...... 5",
            lines=[
                TextLine(text="TOC 1...... 5", bbox=(10, 80, 300, 92)),
                TextLine(text="TOC 2...... 9", bbox=(10, 94, 300, 106)),
            ],
        ),
        Block(
            kind="bullet",
            marker="•",
            text="First",
            lines=[
                TextLine(
                    text="● First",
                    bbox=(10, 112, 300, 124),
                    runs=[TextRun(text="● "), TextRun(text="First")],
                )
            ],
        ),
        Block(kind="bullet", marker="•", text="Second", bbox=(10, 128, 300, 140)),
        Block(kind="bullet", marker="1.", text="One", bbox=(10, 144, 300, 156)),
        Block(kind="bullet", marker="2)", text="Two", bbox=(10, 160, 300, 172)),
        Block(
            kind="bullet",
            marker="а)",
            text="Пункт",
            lines=[
                TextLine(
                    text="а) Пункт",
                    bbox=(10, 176, 300, 188),
                    runs=[TextRun(text="а) Пункт")],
                )
            ],
        ),
        Block(
            kind="bullet",
            marker="б)",
            text="Второй",
            lines=[TextLine(text="б) Второй", bbox=(10, 190, 300, 202))],
        ),
        Block(
            kind="caption",
            align="center",
            text="Рисунок 1",
            bbox=(100, 210, 300, 222),
        ),
        Block(kind="table", table=simple, bbox=(10, 230, 400, 320)),
        Block(kind="table", table=merged, bbox=(10, 330, 400, 420)),
        Block(
            kind="image",
            bbox=(50, 430, 250, 580),
            image=ImageAsset(data=_png_bytes(), ext="png", width=40, height=30),
        ),
    ]
    page1 = Page(
        number=1,
        width=595.28,
        height=841.89,
        blocks=blocks,
        furniture=[Block(kind="footer", text="page footer must be skipped")],
    )
    page2 = Page(
        number=2,
        width=595.28,
        height=841.89,
        blocks=[Block(kind="heading", level=1, text="Second page", bbox=(10, 10, 300, 30))],
    )
    return Document(pages=[page1, page2], title="Ignored title", engine="native")


def test_render_markdown_preserves_structure_and_formatting(tmp_path):
    doc = _rich_document()
    out = tmp_path / "rich.md"
    from pdftoall.render import render_markdown

    render_markdown(doc, str(out))
    text = out.read_text(encoding="utf-8")

    assert text.startswith('<h2 align="center">Centered<br>Title</h2>')
    assert "**bold**" in text
    assert "*italic*" in text
    assert "***both***" in text
    assert "<u>under</u>" in text
    assert '<span style="color:#1D6FB6">blue</span>' in text
    assert "`code`" in text
    assert r"a \* b \_ \[x\] \<tag\> | pipe" in text
    assert "page footer must be skipped" not in text
    assert "TOC 1...... 5  \nTOC 2...... 9" in text
    assert "- First\n- Second" in text
    assert "1. One" in text
    assert "2) Two" in text
    assert "а) Пункт  \nб) Второй" in text
    assert '<p align="center">Рисунок 1</p>' in text or (
        '<p align="center"><em>Рисунок 1</em></p>' in text
    )

    # Simple table -> GFM pipe table with right alignment for Value.
    assert "| Name | Value |" in text
    assert "| --- | ---: |" in text
    assert "| alpha | 10 |" in text

    # Merged/filled table -> HTML table preserving spans, background, alignment.
    assert "<table" in text
    assert 'colspan="2"' in text
    assert 'background-color:#1F2937' in text
    assert '<span style="color:#FFFFFF">Header</span>' in text
    assert 'align="center"' in text
    assert "x | y" in text

    # Self-contained data-URI image and print page break between pages.
    match = text.split("![image 1](data:image/png;base64,")[1].split(")", 1)[0]
    assert base64.b64decode(match) == _png_bytes()
    assert '<div class="md-page-break" style="page-break-after: always;"></div>' in text
    assert text.rstrip().endswith("# Second page")
    assert text.endswith("\n")


def test_render_markdown_sample_pdf_and_cli_alias(tmp_path, sample_pdf):
    from pdftoall.render import render_markdown

    out_dir = tmp_path / "out"
    produced = convert(sample_pdf, str(out_dir), ("md",), engine="native")
    md_path = Path(produced["md"])
    assert md_path.name == "sample.md"
    text = md_path.read_text(encoding="utf-8")
    assert text.startswith("# Quarterly Operations Review")
    assert "## 1. Highlights" in text
    assert "- Order volume up 18 percent year over year." in text
    assert "<table" in text and "Region" in text and "<th" in text
    assert "<td" in text and "12 400" in text
    assert "md-page-break" in text

    alias_dir = tmp_path / "alias"
    assert main(["convert", sample_pdf, "-o", str(alias_dir), "-f", "markdown", "--json"]) == 0
    assert (alias_dir / "sample.md").read_text(encoding="utf-8") == text

    direct = tmp_path / "direct.md"
    render_markdown(Document(pages=[]), str(direct))
    assert direct.read_text(encoding="utf-8") == ""

    from pdftoall.convert import SUPPORTED, normalize_format

    assert "md" in SUPPORTED and normalize_format("markdown") == "md"
    defaults = convert(sample_pdf, str(tmp_path / "defaults"), engine="native")
    assert set(defaults) == {"docx", "pptx", "xlsx", "md"}
    assert (tmp_path / "defaults" / "sample.md").stat().st_size > 500


def test_render_markdown_image_input_embeds_picture(tmp_path):
    from pdftoall.image_input import image_to_document

    png = tmp_path / "photo.png"
    data = _png_bytes((320, 200))
    png.write_bytes(data)
    doc = image_to_document(str(png))
    out = tmp_path / "out"
    produced = convert(str(png), str(out), ("md",), engine="native")
    text = Path(produced["md"]).read_text(encoding="utf-8")
    assert text.startswith("![image 1](data:image/png;base64,")
    encoded = text.split("base64,", 1)[1].split(")", 1)[0]
    assert base64.b64decode(encoded) == data
    assert len(doc.pages) == 1


def test_desktop_markdown_preview_wiring():
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "desktop" / "web" / "app.js").read_text(encoding="utf-8")
    html = (root / "desktop" / "web" / "index.html").read_text(encoding="utf-8")
    preview_js = (root / "desktop" / "web" / "markdown-preview.js").read_text(encoding="utf-8")
    styles = (root / "desktop" / "web" / "styles.css").read_text(encoding="utf-8")
    assert "const FORMATS = ['docx', 'xlsx', 'pptx', 'md'];" in app_js
    assert "renderMarkdownPreview" in app_js and "md: 'text/markdown;charset=utf-8'" in app_js
    assert 'id="fmt-md"' in html and ">MD</span>" in html
    assert "export function renderMarkdownPreview" in preview_js
    assert "sanitizeFragment" in preview_js and "parseInlineMarkdown" in preview_js
    assert ".md-preview" in styles and ".md-page-break" in styles
