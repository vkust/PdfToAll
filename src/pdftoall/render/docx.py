"""DOCX renderer: Document model -> .docx (python-docx, MIT)."""

from __future__ import annotations

from io import BytesIO

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from ..model import Document, sanitize_text


def render_docx(doc: Document, out_path: str) -> str:
    d = DocxDocument()
    normal = d.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    if doc.title:
        d.core_properties.title = sanitize_text(doc.title)
    d.core_properties.comments = f"Converted from PDF by PdfToAll (engine: {doc.engine})"

    for page in doc.pages:
        for block in page.blocks:
            text = sanitize_text(block.text)
            if block.kind == "heading":
                level = min(max(block.level or 1, 1), 4)
                d.add_heading(text, level=level)
            elif block.kind == "bullet":
                style = "List Number" if block.marker[:1].isdigit() else "List Bullet"
                d.add_paragraph(text, style=style)
            elif block.kind == "caption":
                p = d.add_paragraph(text)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in p.runs:
                    run.italic = True
                    run.font.size = Pt(9)
            elif block.kind == "image" and block.image and block.image.data:
                width_pt = block.bbox[2] - block.bbox[0] or float(block.image.width or 200)
                height_pt = block.bbox[3] - block.bbox[1] or float(block.image.height or 120)
                # python-docx default page: 6.5 x 9 in content box (468 x 648 pt).
                scale = min(1.0, 468.0 / max(width_pt, 1.0), 648.0 / max(height_pt, 1.0))
                paragraph = d.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.add_run().add_picture(
                    BytesIO(block.image.data), width=Pt(width_pt * scale), height=Pt(height_pt * scale)
                )
            elif block.kind == "table" and block.table and block.table.rows:
                rows = block.table.normalized()
                table = d.add_table(rows=len(rows), cols=len(rows[0]))
                table.style = "Table Grid"
                for r, row in enumerate(rows):
                    for c, cell in enumerate(row):
                        cell_par = table.cell(r, c).paragraphs[0]
                        run = cell_par.add_run(sanitize_text(cell))
                        if r == 0:
                            run.bold = True
            elif text:
                d.add_paragraph(text)

        if page.number != doc.pages[-1].number:
            d.add_page_break()

    d.save(out_path)
    return out_path
