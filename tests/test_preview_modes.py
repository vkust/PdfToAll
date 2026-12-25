"""Regression tests for DOCX preview mode classification and renderer markers."""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from docx import Document as DocxDocument

from pdftoall import convert

ROOT = Path(__file__).resolve().parents[1]


def _edge_path() -> Path | None:
    for candidate in (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ):
        if candidate.is_file():
            return candidate
    found = shutil.which("msedge") or shutil.which("microsoft-edge")
    return Path(found) if found else None


def test_docx_core_category_marks_flow_and_layout(header_footer_pdf, tmp_path):
    flow = convert(
        header_footer_pdf, str(tmp_path), ("docx",), stem="flow", docx_mode="flow"
    )["docx"]
    layout = convert(
        header_footer_pdf, str(tmp_path), ("docx",), stem="layout", docx_mode="layout"
    )["docx"]
    assert DocxDocument(flow).core_properties.category == "PdfToAll DOCX flow"
    assert DocxDocument(layout).core_properties.category == "PdfToAll DOCX layout"


def test_layout_preview_does_not_claim_flow_with_furniture(header_footer_pdf, tmp_path):
    edge = _edge_path()
    if edge is None:
        pytest.skip("Microsoft Edge is required for the headless preview test")
    flow = Path(
        convert(
            header_footer_pdf, str(tmp_path), ("docx",), stem="flow", docx_mode="flow"
        )["docx"]
    )
    layout = Path(
        convert(
            header_footer_pdf,
            str(tmp_path),
            ("docx",),
            stem="layout",
            docx_mode="layout",
        )["docx"]
    )
    with zipfile.ZipFile(flow) as zf:
        flow_xml = zf.read("word/document.xml").decode("utf-8")
    assert "<w:pict" in flow_xml
    assert "<w:txbxContent" in flow_xml
    work = tmp_path / "preview"
    work.mkdir()
    shutil.copyfile(ROOT / "desktop/web/vendor/jszip.min.js", work / "jszip.min.js")
    shutil.copyfile(ROOT / "desktop/web/layout-preview.js", work / "layout-preview.js")
    shutil.copyfile(flow, work / "flow.docx")
    shutil.copyfile(layout, work / "layout.docx")
    html = """<!doctype html><html><head><meta charset="utf-8">
<script src="./jszip.min.js"></script></head><body>
<pre id="info"></pre>
<script type="module">
import { tryRenderLayoutDocx } from './layout-preview.js';
const out = {};
for (const name of ['flow', 'layout']) {
  const data = await (await fetch(`./${name}.docx`)).arrayBuffer();
  const host = document.createElement('div');
  try {
    out[name] = await tryRenderLayoutDocx(data, host);
  } catch (e) {
    out[name] = 'ERR:' + (e && e.message || e);
  }
}
document.getElementById('info').textContent = JSON.stringify(out);
</script></body></html>"""
    (work / "preview.html").write_text(html, encoding="utf-8")
    proc = subprocess.run(
        [
            str(edge),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--allow-file-access-from-files",
            "--virtual-time-budget=8000",
            "--dump-dom",
            (work / "preview.html").as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    dom = proc.stdout
    marker = '<pre id="info">'
    assert marker in dom, dom[-800:]
    raw = dom.split(marker, 1)[1].split("</pre>", 1)[0]
    result = json.loads(raw.replace("&quot;", '"'))
    assert result["flow"] is False, result
    assert result["layout"] is True, result
