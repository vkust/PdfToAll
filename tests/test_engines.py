"""Engine adapter rules and auto-routing, testable without docling/marker installed."""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

from pdftoall import engines
from pdftoall.cli import main
from pdftoall.engines import (
    EngineError,
    _document_from_docling,
    _document_from_marker_pages,
    _html_table_rows,
    _marker_list_items,
    resolve_engine,
)


def _prov(page: int, left: float, top: float, right: float, bottom: float, origin: str | None = "BOTTOMLEFT"):
    return SimpleNamespace(
        page_no=page,
        bbox=SimpleNamespace(l=left, t=top, r=right, b=bottom, coord_origin=origin),
    )


def _item(label: str, text: str = "", prov=None, **extra):
    return SimpleNamespace(label=SimpleNamespace(value=label), text=text, prov=prov or [], **extra)


def test_docling_builder_geometry_levels_lists_and_tables():
    from PIL import Image as PILImage

    cells = lambda row: [SimpleNamespace(text=value) for value in row]  # noqa: E731
    table_item = _item(
        "table",
        prov=[_prov(1, 100, 500, 400, 450)],
        data=SimpleNamespace(grid=[cells(["Region", "Q1"]), cells(["EMEA", "12 400"])]),
    )
    picture_image = PILImage.new("RGB", (40, 20), (200, 50, 30))
    picture_item = _item("picture", prov=[_prov(1, 200, 700, 360, 620)], get_image=lambda _doc: picture_image)
    dl_doc = SimpleNamespace(
        pages={
            1: SimpleNamespace(size=SimpleNamespace(width=595.0, height=842.0)),
            2: SimpleNamespace(size=SimpleNamespace(width=612.0, height=792.0)),
        },
        iterate_items=lambda: iter(
            [
                (_item("section_header", "Motivation", [_prov(1, 60, 780, 300, 760)], level=2), 1),
                (_item("list_item", "First point", [_prov(1, 60, 740, 300, 730)], marker="\u25cf", enumerated=False), 2),
                (_item("list_item", "Second point", [_prov(1, 60, 720, 300, 710)], marker="", enumerated=True), 2),
                (table_item, 1),
                (picture_item, 1),
                (_item("page_header", "Confidential", [_prov(1, 20, 820, 200, 810)]), 1),
                (_item("chart", "", [_prov(1, 0, 0, 10, 10)]), 1),
                (_item("title", "Report Title", [_prov(1, 60, 800, 300, 790)]), 1),
                (
                    _item(
                        "section_header",
                        "Deep section",
                        [_prov(2, 50, 80, 200, 100, origin="TOPLEFT")],
                        level=9,
                    ),
                    1,
                ),
                (_item("paragraph", "Plain body on page two.", [_prov(2, 50, 110, 300, 130, origin="TOPLEFT")]), 1),
            ]
        ),
    )

    doc = _document_from_docling(
        dl_doc,
        "input.pdf",
        page_sizes=[(595.0, 842.0), (612.0, 792.0)],
        title="Clean\x00Title",
    )

    assert doc.engine == "docling" and doc.page_count == 2 and doc.title == "CleanTitle"
    assert (doc.pages[0].width, doc.pages[0].height) == (595.0, 842.0)
    assert (doc.pages[1].width, doc.pages[1].height) == (612.0, 792.0)

    page1 = doc.pages[0].blocks
    kinds = [block.kind for block in page1]
    assert "page_header" not in kinds and not any("Confidential" in block.text for block in page1)
    headings = [block for block in page1 if block.kind == "heading"]
    assert [(block.text, block.level) for block in headings] == [("Motivation", 2), ("Report Title", 1)]
    motivation = headings[0]
    assert motivation.bbox == pytest.approx((60.0, 62.0, 300.0, 82.0))  # 842 - 780 / 842 - 760
    bullets = [block for block in page1 if block.kind == "bullet"]
    assert [(block.marker, block.text) for block in bullets] == [("\u25cf", "First point"), ("1.", "Second point")]
    table_block = next(block for block in page1 if block.kind == "table")
    assert table_block.table.rows == [["Region", "Q1"], ["EMEA", "12 400"]]
    assert table_block.bbox == pytest.approx((100.0, 342.0, 400.0, 392.0))
    assert table_block.table.bbox == table_block.bbox
    image_block = next(block for block in page1 if block.kind == "image")
    assert image_block.bbox == pytest.approx((200.0, 142.0, 360.0, 222.0))
    assert image_block.image.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert (image_block.image.width, image_block.image.height) == (40, 20)

    page2 = doc.pages[1].blocks
    assert page2[0].kind == "heading" and page2[0].level == 4
    assert page2[0].bbox == pytest.approx((50.0, 80.0, 200.0, 100.0))  # TOPLEFT is not flipped
    assert page2[1].kind == "paragraph" and page2[1].text == "Plain body on page two."
    assert doc.scanned is False


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<ul><li>One</li><li>Two</li></ul>", [("\u2022", "One"), ("\u2022", "Two")]),
        (
            "<p>\u25cf Order volume up. \u25cf Average handling time down.</p>",
            [("\u2022", "Order volume up."), ("\u2022", "Average handling time down.")],
        ),
        ("<p>1. First step 2. Second step</p>", [("1.", "First step"), ("2.", "Second step")]),
        ("<p></p>", []),
    ],
)
def test_marker_list_parsing(html, expected):
    assert _marker_list_items(html) == expected


def test_marker_table_html_parser_handles_colspan():
    rows = _html_table_rows(
        "<table><tr><th>Region</th><th colspan=2>Q1</th></tr>"
        "<tr><td>EMEA</td><td>12 400</td><td>13 100</td></tr></table>"
    )
    assert rows == [["Region", "Q1", ""], ["EMEA", "12 400", "13 100"]]


def test_marker_builder_geometry_headings_lists_and_tables():
    page1 = {
        "block_type": "Page",
        "bbox": [0.0, 0.0, 596.0, 842.0],
        "children": [
            {"block_type": "SectionHeader", "bbox": [60, 68, 338, 86], "html": "<h2>Quarterly Review</h2>"},
            {"block_type": "Text", "bbox": [62, 99, 362, 109], "html": "<p>Prepared by the operations team.</p>"},
            {
                "block_type": "ListGroup",
                "bbox": [62, 233, 303, 283],
                "html": "<p>\u25cf Order volume up. \u25cf Average handling time down.</p>",
            },
            {
                "block_type": "Table",
                "bbox": [104, 341, 492, 403],
                "html": "<table><tr><th>Region</th><th>Q1</th></tr>"
                "<tr><td>EMEA</td><td>12 400</td></tr></table>",
            },
            {"block_type": "Picture", "bbox": [0, 0, 10, 10], "html": "<img src='x'>"},
        ],
    }
    page2 = {
        "block_type": "Page",
        "bbox": [0.0, 0.0, 596.0, 842.0],
        "children": [
            {"block_type": "SectionHeader", "bbox": [60, 67, 132, 77], "html": "<h3>Outlook</h3>"},
            {"block_type": "Text", "bbox": [62, 89, 354, 99], "html": "<p>Notes &amp; glossary.</p>"},
        ],
    }

    doc = _document_from_marker_pages(
        [page1, page2],
        "input.pdf",
        page_sizes=[(595.28, 841.89), (595.28, 841.89)],
        title="Marker\x00Title",
    )

    assert doc.engine == "marker" and doc.page_count == 2 and doc.title == "MarkerTitle"
    assert (doc.pages[0].width, doc.pages[0].height) == (595.28, 841.89)
    sx, sy = 595.28 / 596.0, 841.89 / 842.0
    blocks = doc.pages[0].blocks
    assert [block.kind for block in blocks] == ["heading", "paragraph", "bullet", "bullet", "table"]
    heading = blocks[0]
    assert heading.text == "Quarterly Review" and heading.level == 2
    assert heading.bbox == pytest.approx((60 * sx, 68 * sy, 338 * sx, 86 * sy))
    assert blocks[1].text == "Prepared by the operations team."
    first, second = blocks[2], blocks[3]
    assert [(b.marker, b.text) for b in (first, second)] == [
        ("\u2022", "Order volume up."),
        ("\u2022", "Average handling time down."),
    ]
    assert first.bbox[1] == pytest.approx(233 * sy) and first.bbox[3] == pytest.approx(258 * sy)
    assert second.bbox[1] == pytest.approx(258 * sy) and second.bbox[3] == pytest.approx(283 * sy)
    table_block = blocks[4]
    assert table_block.table.rows == [["Region", "Q1"], ["EMEA", "12 400"]]
    assert table_block.bbox == pytest.approx((104 * sx, 341 * sy, 492 * sx, 403 * sy))
    assert doc.pages[1].blocks[0].text == "Outlook" and doc.pages[1].blocks[0].level == 3
    assert doc.pages[1].blocks[1].text == "Notes & glossary."
    assert doc.scanned is False


def test_marker_builder_missing_page_bbox_falls_back_to_actual_size():
    page = {"children": [{"block_type": "Text", "bbox": [10, 20, 100, 30], "html": "<p>Hello</p>"}]}
    doc = _document_from_marker_pages([page], "input.pdf", page_sizes=[(500.0, 700.0)])
    assert (doc.pages[0].width, doc.pages[0].height) == (500.0, 700.0)
    assert doc.pages[0].blocks[0].bbox == (10.0, 20.0, 100.0, 30.0)


def _mock_detect(monkeypatch, **fields):
    convert_mod = importlib.import_module("pdftoall.convert")
    info = {
        "scanned": False,
        "multi_column": False,
        "dominant_merged_table": False,
        "recommended_engine": "native",
    }
    info.update(fields)
    monkeypatch.setattr(convert_mod, "detect", lambda src: dict(info))


def _mock_available(monkeypatch, **flags):
    # `unidoc` defaults to absent/False so old dict mocks keep working too.
    available = {"native": True, "docling": False, "marker": False, "unidoc": False}
    available.update(flags)
    monkeypatch.setattr(engines, "available_engines", lambda: dict(available))


def test_resolve_engine_auto_routes_via_detect(monkeypatch):
    _mock_detect(monkeypatch)
    _mock_available(monkeypatch)
    assert resolve_engine("auto", "text.pdf") == "native"

    # Mocks omitting `unidoc` must behave as "not installed".
    monkeypatch.setattr(engines, "available_engines", lambda: {"native": True, "docling": True, "marker": True})
    assert resolve_engine("auto", "text.pdf") == "native"

    _mock_available(monkeypatch, unidoc=True)
    assert resolve_engine("auto", "text.pdf") == "unidoc"

    # Legacy detect() dicts without the new field are treated as non-forms.
    convert_mod = importlib.import_module("pdftoall.convert")
    monkeypatch.setattr(
        convert_mod, "detect", lambda src: {"scanned": False, "multi_column": False, "recommended_engine": "native"}
    )
    assert resolve_engine("auto", "text.pdf") == "unidoc"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"unidoc": True, "docling": True, "marker": True}, "native"),
        ({"unidoc": True}, "native"),
        ({"unidoc": False, "docling": True, "marker": True}, "native"),
    ],
)
def test_resolve_engine_auto_keeps_forms_native(monkeypatch, flags, expected):
    _mock_detect(monkeypatch, dominant_merged_table=True, recommended_engine="native")
    _mock_available(monkeypatch, **flags)
    assert resolve_engine("auto", "form.pdf") == expected


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"docling": True, "marker": True, "unidoc": True}, "docling"),
        ({"docling": True, "marker": False, "unidoc": True}, "docling"),
        ({"docling": False, "marker": True, "unidoc": True}, "marker"),
        ({"docling": False, "marker": False, "unidoc": True}, "unidoc"),
        ({"docling": False, "marker": False, "unidoc": False}, "native"),
        ({"docling": True, "marker": False, "unidoc": False}, "docling"),
        ({"docling": False, "marker": True, "unidoc": False}, "marker"),
    ],
)
def test_resolve_engine_auto_multicolumn_matrix(monkeypatch, flags, expected):
    _mock_detect(monkeypatch, multi_column=True, recommended_engine="docling")
    _mock_available(monkeypatch, **flags)
    assert resolve_engine("auto", "columns.pdf") == expected


def test_resolve_engine_auto_multicolumn_without_unidoc_key(monkeypatch):
    _mock_detect(monkeypatch, multi_column=True, recommended_engine="docling")
    monkeypatch.setattr(engines, "available_engines", lambda: {"native": True, "docling": False, "marker": False})
    assert resolve_engine("auto", "columns.pdf") == "native"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"marker": True, "unidoc": True, "docling": True}, "marker"),
        ({"marker": True, "unidoc": False, "docling": True}, "marker"),
        ({"marker": False, "unidoc": True, "docling": True}, "unidoc"),
        ({"marker": False, "unidoc": True, "docling": False}, "unidoc"),
        ({"marker": False, "unidoc": False, "docling": True}, "docling"),
        ({"marker": False, "unidoc": False, "docling": False}, None),
    ],
)
def test_resolve_engine_auto_scan_matrix(monkeypatch, flags, expected):
    _mock_detect(monkeypatch, scanned=True, recommended_engine="docling")
    _mock_available(monkeypatch, **flags)
    if expected is None:
        with pytest.raises(EngineError, match="no OCR engine is installed") as excinfo:
            resolve_engine("auto", "scan.pdf")
        assert "UniDoc" in str(excinfo.value)
    else:
        assert resolve_engine("auto", "scan.pdf") == expected


def test_resolve_engine_auto_scan_without_unidoc_key(monkeypatch):
    _mock_detect(monkeypatch, scanned=True, recommended_engine="marker")
    monkeypatch.setattr(engines, "available_engines", lambda: {"native": True, "docling": True, "marker": False})
    assert resolve_engine("auto", "scan.pdf") == "docling"


def test_detect_multicolumn_and_auto_routes(two_column_pdf, sample_pdf, monkeypatch):
    from pdftoall.convert import detect

    info = detect(two_column_pdf)
    assert info["columns"] == 2
    assert info["multi_column"] is True
    assert info["dominant_merged_table"] is False
    assert info["scanned"] is False
    assert info["recommended_engine"] == "docling"
    sample_info = detect(sample_pdf)
    assert sample_info["columns"] == 1
    assert sample_info["multi_column"] is False
    assert sample_info["dominant_merged_table"] is False

    _mock_available(monkeypatch, docling=True, marker=True, unidoc=True)
    assert resolve_engine("auto", two_column_pdf) == "docling"
    _mock_available(monkeypatch, docling=False, marker=True, unidoc=True)
    assert resolve_engine("auto", two_column_pdf) == "marker"
    _mock_available(monkeypatch, docling=False, marker=False, unidoc=True)
    assert resolve_engine("auto", two_column_pdf) == "unidoc"
    _mock_available(monkeypatch, docling=False, marker=False, unidoc=False)
    assert resolve_engine("auto", two_column_pdf) == "native"


def test_detect_three_columns(three_column_pdf):
    from pdftoall.convert import detect

    info = detect(three_column_pdf)
    assert info["columns"] == 3
    assert info["multi_column"] is True
    assert info["dominant_merged_table"] is False
    assert info["recommended_engine"] == "docling"


def test_detect_two_columns_despite_spanning_rows(two_column_spanning_pdf):
    from pdftoall.convert import detect

    info = detect(two_column_spanning_pdf)
    assert info["columns"] == 2
    assert info["multi_column"] is True
    assert info["dominant_merged_table"] is False
    assert info["recommended_engine"] == "docling"


def test_parse_auto_on_digital_pdf_uses_native(sample_pdf, monkeypatch):
    from pdftoall import parse

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: None)
    doc = parse(sample_pdf, engine="auto")
    assert doc.engine == "native"
    assert doc.page_count == 3


def test_parse_auto_on_digital_pdf_uses_unidoc_when_installed(sample_pdf, monkeypatch):
    import json
    import subprocess

    from pdftoall import parse

    payload = {
        "schema": "pdftoall-document/1",
        "source": sample_pdf,
        "title": "Auto UniDoc",
        "scanned": False,
        "pages": [
            {
                "number": 1,
                "width": 595.0,
                "height": 842.0,
                "blocks": [{"kind": "heading", "text": "Auto UniDoc", "bbox": [10, 10, 200, 30]}],
            }
        ],
    }
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload).encode(), stderr=b"")

    monkeypatch.setattr(engines, "_unidoc_bin", lambda: "unidoc-engine.exe")
    monkeypatch.setattr(engines.subprocess, "run", run)
    doc = parse(sample_pdf, engine="auto")
    assert doc.engine == "unidoc"
    assert doc.title == "Auto UniDoc"
    assert calls and calls[0][:3] == ["unidoc-engine.exe", "parse", sample_pdf]


def test_cli_accepts_auto_engine(sample_pdf, tmp_path):
    code = main(["convert", sample_pdf, "-o", str(tmp_path), "-f", "docx", "-e", "auto"])
    assert code == 0
    assert (tmp_path / "sample.docx").stat().st_size > 5000
