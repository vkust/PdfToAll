"""Image inputs: PNG/JPEG/WebP/BMP/TIFF/GIF through native, CLI, API and renderers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from docx import Document as Docx
from docx.oxml.ns import qn
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from pdftoall import convert, detect, parse
from pdftoall.cli import main
from pdftoall.convert import PDFInputError, convert_with_libreoffice
from pdftoall.image_input import (
    IMAGE_PAGE_HEIGHT,
    IMAGE_PAGE_WIDTH,
    image_as_pdf,
    image_to_pdf,
    is_image_file,
)


def _make_png(path: Path, size=(800, 500)) -> Path:
    img = Image.new("RGBA", size, (255, 255, 255, 255))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    draw.rectangle((30, 30, size[0] - 30, size[1] - 30), outline=(200, 40, 40, 255), width=8)
    draw.rectangle((80, 100, 300, 260), fill=(30, 90, 180, 160))
    img.save(path, format="PNG")
    return path


def test_is_image_file_and_detect_native_image(tmp_path):
    png = _make_png(tmp_path / "photo.png")
    assert is_image_file(str(png))
    assert not is_image_file(str(tmp_path / "photo.pdf"))

    info = detect(str(png))
    assert info == {
        "pages": 1,
        "chars": 0,
        "tables": 0,
        "scanned": True,
        "columns": 1,
        "multi_column": False,
        "dominant_merged_table": False,
        "recommended_engine": "marker",
    }

    doc = parse(str(png), engine="native")
    assert doc.scanned is True
    assert doc.page_count == 1
    page = doc.pages[0]
    assert page.width == pytest.approx(IMAGE_PAGE_HEIGHT, abs=0.1)
    assert page.height == pytest.approx(IMAGE_PAGE_WIDTH, abs=0.1)
    image_block = page.blocks[0]
    assert image_block.kind == "image"
    image = image_block.image
    assert image is not None and (image.width, image.height) == (800, 500)
    assert image.data == png.read_bytes()  # original PNG bytes preserved
    x0, top, x1, bottom = image_block.bbox
    assert 0 <= x0 < x1 <= page.width and 0 <= top < bottom <= page.height
    assert x0 == pytest.approx(page.width - x1, abs=0.05)
    assert top == pytest.approx(page.height - bottom, abs=0.05)


def test_parse_jpeg_exif_orientation_and_multipage_tiff(tmp_path):
    jpg = tmp_path / "photo.jpg"
    img = Image.new("RGB", (320, 160), (20, 140, 80))
    exif = Image.Exif()
    exif[274] = 6  # rotate 90 degrees
    img.save(jpg, format="JPEG", exif=exif)

    doc = parse(str(jpg), engine="native")
    page = doc.pages[0]
    assert page.height > page.width  # EXIF orientation turned 320x160 into 160x320
    image = page.blocks[0].image
    assert image is not None and (image.width, image.height) == (160, 320)
    assert image.data.startswith(b"\xff\xd8")

    tif = tmp_path / "multi.tiff"
    landscape = Image.new("RGB", (300, 200), "white")
    portrait = Image.new("RGB", (200, 300), "white")
    landscape.save(tif, format="TIFF", save_all=True, append_images=[portrait])
    assert detect(str(tif))["pages"] == 2
    doc = parse(str(tif), engine="native")
    assert doc.page_count == 2
    assert doc.pages[0].width > doc.pages[0].height
    assert doc.pages[1].height > doc.pages[1].width
    out = convert(str(tif), str(tmp_path / "out"), ("pptx",), engine="native")["pptx"]
    assert len(Presentation(out).slides) == 2


def test_convert_image_native_renders_docx_pptx_xlsx(tmp_path):
    png = _make_png(tmp_path / "photo.png")
    out = tmp_path / "out"
    produced = convert(str(png), str(out), ("docx", "pptx", "xlsx"), engine="native")

    # Layout DOCX: A4 landscape page with the image anchored at its bbox.
    layout = Docx(produced["docx"])
    section = layout.sections[0]
    assert section.page_width > section.page_height
    body_xml = layout.element.body.xml
    assert "<wp:anchor" in body_xml and "<a:blip" in body_xml
    assert len(layout.element.body.findall(".//" + qn("wp:anchor"))) == 1

    # Flow DOCX: one inline picture, no separate text lines.
    flow = convert(
        str(png), str(out), ("docx",), engine="native", docx_mode="flow", stem="photo-flow"
    )["docx"]
    flow_doc = Docx(flow)
    assert len(flow_doc.inline_shapes) == 1

    # PPTX: one slide (no cover title for images) with one picture.
    prs = Presentation(produced["pptx"])
    assert len(prs.slides) == 1
    pictures = [
        shape for shape in prs.slides[0].shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) == 1
    assert pictures[0].width > 0 and pictures[0].height > 0

    # XLSX: the printable "Документ" sheet embeds the image and Index notes it.
    wb = load_workbook(produced["xlsx"])
    assert wb.sheetnames == ["Документ", "Index"]
    assert len(wb["Документ"]._images) == 1
    index = wb["Index"]
    assert index.cell(2, 1).value == 1
    assert index.cell(2, 3).value == "image"
    assert "800x500" in str(index.cell(2, 4).value)


def test_image_auto_requires_ocr_and_uses_available_engine(tmp_path, monkeypatch):
    from pdftoall.engines import EngineError

    png = _make_png(tmp_path / "photo.png")
    convert_mod = __import__("pdftoall.convert", fromlist=["x"])

    monkeypatch.setattr(
        convert_mod,
        "available_engines",
        lambda: {"native": True, "docling": False, "marker": False, "unidoc": False},
    )
    with pytest.raises(EngineError, match="no OCR engine is installed") as excinfo:
        parse(str(png), engine="auto")
    assert "UniDoc" in str(excinfo.value)
    # A legacy availability dict without `unidoc` also falls back to the error.
    monkeypatch.setattr(
        convert_mod, "available_engines", lambda: {"native": True, "docling": False, "marker": False}
    )
    with pytest.raises(EngineError, match="no OCR engine is installed"):
        parse(str(png), engine="auto")
    # Explicit native still embeds the picture without OCR.
    native_doc = parse(str(png), engine="native")
    assert native_doc.engine == "native"
    assert native_doc.pages[0].blocks[0].kind == "image"

    captured: dict[str, str] = {}

    class FakeEngine:
        def __init__(self, name: str):
            self.name = name

        def parse(self, path: str):
            from pdftoall.model import Document, Page

            captured["path"] = path
            captured["engine"] = self.name
            assert Path(path).suffix == ".pdf" and Path(path).exists()
            return Document(pages=[Page(number=1, width=595.0, height=842.0)], engine=self.name)

    def fake_get_engine(name: str):
        captured["engine"] = name
        return FakeEngine(name)

    monkeypatch.setattr(convert_mod, "get_engine", fake_get_engine)
    # marker stays first even when unidoc and docling are installed.
    monkeypatch.setattr(
        convert_mod,
        "available_engines",
        lambda: {"native": True, "docling": True, "marker": True, "unidoc": True},
    )
    ocr_doc = parse(str(png), engine="auto")
    assert captured["engine"] == "marker"
    assert ocr_doc.engine == "marker"
    assert ocr_doc.source == str(png)
    assert ocr_doc.title == ""
    assert not Path(captured["path"]).exists()  # temporary PDF cleaned up

    # Without marker, unidoc gets the original image path (no temporary PDF).
    monkeypatch.setattr(
        convert_mod,
        "available_engines",
        lambda: {"native": True, "docling": True, "marker": False, "unidoc": True},
    )

    class UnidocFakeEngine:
        def parse(self, path: str):
            from pdftoall.model import Document, Page

            captured["path"] = path
            assert path == str(png)
            return Document(
                pages=[Page(number=1, width=595.0, height=842.0)],
                engine="unidoc",
                source=str(png),
                title="",
            )

    def fake_unidoc_engine(name: str):
        captured["engine"] = name
        assert name == "unidoc"
        return UnidocFakeEngine()

    def must_not_wrap(*args, **kwargs):
        raise AssertionError("auto→unidoc must not wrap the image into a temporary PDF")

    monkeypatch.setattr(convert_mod, "get_engine", fake_unidoc_engine)
    monkeypatch.setattr(convert_mod, "image_as_pdf", must_not_wrap)
    unidoc_doc = parse(str(png), engine="auto")
    assert captured["engine"] == "unidoc"
    assert unidoc_doc.engine == "unidoc"
    assert captured["path"] == str(png)

    # Without marker/unidoc, docling still gets the temporary PDF fallback.
    monkeypatch.setattr(
        convert_mod,
        "available_engines",
        lambda: {"native": True, "docling": True, "marker": False, "unidoc": False},
    )
    monkeypatch.setattr(convert_mod, "image_as_pdf", image_as_pdf)
    monkeypatch.setattr(convert_mod, "get_engine", fake_get_engine)
    docling_doc = parse(str(png), engine="auto")
    assert captured["engine"] == "docling"
    assert docling_doc.engine == "docling"
    assert docling_doc.source == str(png)
    assert not Path(captured["path"]).exists()


def test_image_to_pdf_wraps_png_into_readable_pdf(tmp_path):
    png = _make_png(tmp_path / "photo.png")
    pdf = image_to_pdf(str(png), str(tmp_path / "wrapped.pdf"))
    info = detect(pdf)
    assert info["pages"] == 1 and info["scanned"] is True
    doc = parse(pdf, engine="native")
    assert doc.pages[0].blocks
    assert any(block.kind == "image" for block in doc.pages[0].blocks)


def test_cli_image_file_info_and_directory(tmp_path, capsys):
    folder = tmp_path / "in"
    nested = folder / "nested"
    nested.mkdir(parents=True)
    png = _make_png(folder / "photo.png")
    jpg = nested / "scan.jpg"
    Image.new("RGB", (240, 120), "white").save(jpg, format="JPEG")
    (folder / "ignored.txt").write_text("ignore", encoding="utf-8")

    assert main(["info", str(png)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["scanned"] is True and info["pages"] == 1

    out = tmp_path / "out"
    code = main(["convert", str(folder), "-o", str(out), "-f", "pptx", "-e", "native", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert set(payload["results"]) == {str(png), str(jpg)}
    assert payload["errors"] == {}
    assert (out / "photo.pptx").stat().st_size > 1000
    assert (out / "scan.pptx").stat().st_size > 1000
    assert not (out / "photo.pdf").exists()


def test_broken_image_is_reported_as_input_error(tmp_path, capsys):
    bad = tmp_path / "broken.png"
    bad.write_bytes(b"not an image" * 20)
    with pytest.raises(PDFInputError, match="cannot read image"):
        parse(str(bad), engine="native")
    with pytest.raises(PDFInputError, match="cannot read image"):
        detect(str(bad))
    with pytest.raises(PDFInputError, match="cannot read image"):
        convert(str(bad), str(tmp_path / "out"), ("docx",), engine="native")
    assert main(["convert", str(bad), "-o", str(tmp_path / "out"), "-f", "docx"]) == 2
    captured = capsys.readouterr()
    assert "cannot read image" in captured.err


def test_libreoffice_bridge_wraps_image_into_temp_pdf(tmp_path, monkeypatch):
    png = _make_png(tmp_path / "photo.png")
    convert_mod = __import__("pdftoall.convert", fromlist=["x"])
    fake_soffice = tmp_path / "soffice.com"
    fake_soffice.write_text("placeholder", encoding="utf-8")
    monkeypatch.setattr(convert_mod, "unoconvert_path", lambda: None)
    monkeypatch.setattr(convert_mod, "soffice_path", lambda: str(fake_soffice))
    seen: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        pdf_arg = Path(cmd[-1])
        assert pdf_arg.suffix == ".pdf" and pdf_arg.exists()
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        target = outdir / f"{pdf_arg.stem}.docx"
        target.write_bytes(b"x" * 300)
        seen["pdf"] = pdf_arg.name
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(convert_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(convert_mod, "validate_libreoffice_output", lambda path: None)
    out = convert_with_libreoffice(str(png), "docx", str(tmp_path / "out"))
    assert Path(out) == tmp_path / "out" / "photo.docx"
    assert seen["pdf"] == "photo.pdf"


def test_desktop_image_input_wiring():
    root = Path(__file__).resolve().parents[1]
    html = (root / "desktop" / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "desktop" / "web" / "app.js").read_text(encoding="utf-8")
    xlsx_js = (root / "desktop" / "web" / "xlsx-preview.js").read_text(encoding="utf-8")
    layout_js = (root / "desktop" / "web" / "layout-preview.js").read_text(encoding="utf-8")
    assert 'image/png' in html and '.webp' in html and '.tiff' in html
    assert 'accept="application/pdf,.pdf,image/png' in html
    for marker in ("isImageFile", "isSupportedFile", "renderImagePreview", "renderSourcePreview"):
        assert marker in app_js
    assert "parseSheetImages" in xlsx_js and "xlsx-sheet-image" in xlsx_js
    assert "hasText === false && /wp:anchor/" in layout_js
