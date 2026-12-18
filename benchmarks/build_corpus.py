#!/usr/bin/env python3
# ruff: noqa: RUF001  (Russian corpus/report text intentionally contains Cyrillic)
"""Build the reproducible benchmark corpus + ground truth.

English born-digital PDFs are generated with reportlab; the Cyrillic born-digital
PDF is printed from HTML with Edge headless (reportlab's TTF subsetting breaks
Cyrillic Unicode maps); image-only scans are rasterized pages embedded in a new PDF.

Run on Windows with Edge installed:
    python benchmarks/build_corpus.py
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from PIL import ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "corpus"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

REPORT_ROWS = [
    ["Region", "Requests", "Answered", "Rate"],
    ["North", "6 200", "5 828", "94%"],
    ["South", "4 800", "4 368", "91%"],
    ["East", "7 400", "6 808", "92%"],
]
TABLES_ROWS_1 = [
    ["Quarter", "Revenue", "Costs", "Margin"],
    ["Q1", "120 000", "84 000", "30%"],
    ["Q2", "132 500", "90 100", "32%"],
    ["Q3", "141 000", "95 200", "32%"],
    ["Q4", "158 400", "104 500", "34%"],
]
TABLES_ROWS_2 = [
    ["Region", "Open deals", "Value"],
    ["EMEA", "14", "2.8M"],
    ["APAC", "9", "1.7M"],
    ["Americas", "17", "3.4M"],
]
CYR_TABLE = [
    ["Регион", "Обращений", "Решено", "Доля"],
    ["Москва", "4 200", "3 990", "95%"],
    ["Север", "2 800", "2 604", "93%"],
    ["Восток", "3 100", "2 883", "93%"],
]


def _table(rows: list[list[str]], colWidths=None) -> Table:
    t = Table(rows, colWidths=colWidths, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#64748b")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return t


def build_report(path: Path) -> dict:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("BodyB", parent=styles["BodyText"], fontSize=10, leading=14)
    h1 = ParagraphStyle("H1B", parent=styles["Heading1"], fontSize=19, leading=23, spaceAfter=8)
    h2 = ParagraphStyle("H2B", parent=styles["Heading2"], fontSize=13, leading=17, spaceBefore=8, spaceAfter=4)
    story = [
        Paragraph("Annual Service Report", h1),
        Paragraph("Prepared by the service team. All figures are preliminary and unaudited.", body),
        Spacer(1, 8),
        Paragraph("1. Overview", h2),
        Paragraph(
            "The service team handled 18 400 requests this quarter. Response time improved to 2.4 hours "
            "across all regions. No critical incidents were recorded during the period.",
            body,
        ),
        Spacer(1, 6),
        Paragraph("2. Key actions", h2),
        ListFlowable(
            [
                ListItem(Paragraph("Replace the intake form with a shorter online version.", body)),
                ListItem(Paragraph("Add weekly quality checks for the support queue.", body)),
                ListItem(Paragraph("Publish the escalation guide for regional managers.", body)),
            ],
            bulletType="bullet",
        ),
        Spacer(1, 10),
        Paragraph("3. Service desk by region", h2),
        _table(REPORT_ROWS, colWidths=[34 * mm, 32 * mm, 32 * mm, 26 * mm]),
        PageBreak(),
        Paragraph("4. Next steps", h2),
        Paragraph(
            "The team will keep the weekly review cadence and update the regional handbook before the next quarter.",
            body,
        ),
    ]
    SimpleDocTemplate(str(path), pagesize=A4, title="Annual Service Report").build(story)
    text = "\n".join(
        [
            "Annual Service Report",
            "Prepared by the service team. All figures are preliminary and unaudited.",
            "1. Overview",
            "The service team handled 18 400 requests this quarter. Response time improved to 2.4 hours "
            "across all regions. No critical incidents were recorded during the period.",
            "2. Key actions",
            "Replace the intake form with a shorter online version.",
            "Add weekly quality checks for the support queue.",
            "Publish the escalation guide for regional managers.",
            "3. Service desk by region",
            *[" ".join(row) for row in REPORT_ROWS],
            "4. Next steps",
            "The team will keep the weekly review cadence and update the regional handbook before the next quarter.",
        ]
    )
    return {"id": "digital_report", "file": path.name, "kind": ["digital", "english", "table"], "text": text, "tables": [REPORT_ROWS]}


def build_two_column(path: Path) -> dict:
    from reportlab.lib.utils import simpleSplit

    left_heading = "Field Notes: Northern Survey"
    right_heading = "Market Notes: Coastal Panel"
    left_paragraphs = [
        "Field researchers visited twelve northern stations during the autumn survey. Each team recorded temperature, "
        "rainfall and soil moisture at fixed plots. Early readings suggest a wetter season than last year.",
        "Local coordinators reported that access roads remained open throughout the month. Two stations were "
        "rescheduled after heavy fog, but all measurements were completed before the deadline.",
    ]
    right_paragraphs = [
        "Retail managers along the coast reported steady demand for household goods. Grocery sales grew slightly "
        "while seasonal clothing remained flat. Discount campaigns lifted weekend traffic in smaller towns.",
        "Distributors expect shipping costs to stabilise next quarter. Several stores plan to expand online ordering "
        "and add pickup lockers near busy routes.",
    ]
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Two Column Report")
    for x, heading, paragraphs in ((56, left_heading, left_paragraphs), (312, right_heading, right_paragraphs)):
        c.setFont("Helvetica-Bold", 12.5)
        c.drawString(x, 780, heading)
        c.setFont("Helvetica", 9.5)
        y = 758
        for paragraph in paragraphs:
            for line in simpleSplit(paragraph, "Helvetica", 9.5, 230):
                c.drawString(x, y, line)
                y -= 13.2
            y -= 7
    c.save()
    text = "\n".join([left_heading, *left_paragraphs, right_heading, *right_paragraphs])
    return {"id": "two_column", "file": path.name, "kind": ["digital", "english", "two_column"], "text": text, "tables": []}


def build_three_column(path: Path) -> dict:
    from reportlab.lib.utils import simpleSplit

    columns = [
        (
            40,
            "North Desk",
            [
                "Field teams in the north recorded wind speed and rainfall every morning across twelve stations.",
                "Local roads stayed open for the full survey period and all crews returned on schedule.",
            ],
        ),
        (
            220,
            "Central Desk",
            [
                "Regional coordinators checked inventory levels in six warehouses and updated the weekly forecast.",
                "Two deliveries were moved to the weekend because of a bridge inspection near the main route.",
            ],
        ),
        (
            400,
            "Coast Desk",
            [
                "Coastal shops reported steady demand for household goods and a small rise in online orders.",
                "Managers expect shipping costs to stabilise and plan to add pickup lockers next quarter.",
            ],
        ),
    ]
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Three Column Brief")
    for x, heading, paragraphs in columns:
        c.setFont("Helvetica-Bold", 10.5)
        c.drawString(x, 790, heading)
        c.setFont("Helvetica", 8.5)
        y = 768
        for paragraph in paragraphs:
            for line in simpleSplit(paragraph, "Helvetica", 8.5, 150):
                c.drawString(x, y, line)
                y -= 11.5
            y -= 6
    c.save()
    text_parts: list[str] = []
    for _x, heading, paragraphs in columns:
        text_parts.extend([heading, *paragraphs])
    return {"id": "three_column", "file": path.name, "kind": ["digital", "english", "three_column"], "text": "\n".join(text_parts), "tables": []}


def build_tables(path: Path) -> dict:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("BodyT", parent=styles["BodyText"], fontSize=10, leading=14)
    h1 = ParagraphStyle("H1T", parent=styles["Heading1"], fontSize=18, leading=22, spaceAfter=8)
    intro = "The two tables below summarise revenue by quarter and the regional pipeline."
    between = "The second table lists open deals by region."
    story = [
        Paragraph("Financial Tables", h1),
        Paragraph(intro, body),
        Spacer(1, 8),
        _table(TABLES_ROWS_1, colWidths=[27 * mm, 34 * mm, 34 * mm, 28 * mm]),
        Spacer(1, 16),
        Paragraph(between, body),
        Spacer(1, 8),
        _table(TABLES_ROWS_2, colWidths=[34 * mm, 34 * mm, 30 * mm]),
    ]
    SimpleDocTemplate(str(path), pagesize=A4, title="Financial Tables").build(story)
    text = "\n".join(
        [
            "Financial Tables",
            intro,
            *[" ".join(row) for row in TABLES_ROWS_1],
            between,
            *[" ".join(row) for row in TABLES_ROWS_2],
        ]
    )
    return {
        "id": "tables",
        "file": path.name,
        "kind": ["digital", "english", "tables"],
        "text": text,
        "tables": [TABLES_ROWS_1, TABLES_ROWS_2],
    }


def build_cyrillic(path: Path) -> dict:
    html = path.with_suffix(".html")
    rows = "\n".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in CYR_TABLE[1:]
    )
    html.write_text(
        f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Отчёт о работе сервиса</title>
<style>
@page {{ size: A4; margin: 22mm; }}
body {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 12pt; line-height: 1.5; color: #111; }}
h1 {{ font-size: 22pt; margin: 0 0 10px; }}
h2 {{ font-size: 15pt; margin: 20px 0 8px; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 8px; font-size: 11pt; }}
th, td {{ border: 1px solid #475569; padding: 5px 8px; text-align: left; }}
th {{ background: #1f2937; color: #fff; }}
</style></head><body>
<h1>Отчёт о работе сервиса</h1>
<p>Сервис обработал 12 480 обращений за квартал. Среднее время ответа сократилось до 2,4 часа.
Критических сбоев не зафиксировано.</p>
<h2>Основные показатели</h2>
<table><tr><th>Регион</th><th>Обращений</th><th>Решено</th><th>Доля</th></tr>
{rows}</table>
</body></html>""",
        encoding="utf-8",
    )
    if not EDGE.exists():
        raise SystemExit(f"Edge not found for Cyrillic PDF generation: {EDGE}")
    subprocess.run(
        [str(EDGE), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={path}", html.as_uri()],
        check=True,
        capture_output=True,
        timeout=120,
    )
    raw = path.read_bytes()
    if len(raw) < 2000:
        raise SystemExit(f"Edge did not produce a PDF at {path}")
    html.unlink()
    text = "\n".join(
        [
            "Отчёт о работе сервиса",
            "Сервис обработал 12 480 обращений за квартал. Среднее время ответа сократилось до 2,4 часа. Критических сбоев не зафиксировано.",
            "Основные показатели",
            *[" ".join(row) for row in CYR_TABLE],
        ]
    )
    return {"id": "cyrillic_digital", "file": path.name, "kind": ["digital", "cyrillic", "table"], "text": text, "tables": [CYR_TABLE]}


def rasterize_scan(source: Path, target: Path) -> None:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(source))
    page = pdf[0]
    bitmap = page.render(scale=2.0)
    image = bitmap.to_pil().convert("L")
    image = ImageOps.autocontrast(image)
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "page.png"
        image.save(png, optimize=True)
        c = canvas.Canvas(str(target), pagesize=A4)
        c.setTitle(target.stem)
        c.drawImage(str(png), 0, 0, width=A4[0], height=A4[1], preserveAspectRatio=False)
        c.showPage()
        c.save()
    pdf.close()


def main() -> None:
    CORPUS.mkdir(parents=True, exist_ok=True)
    docs = []
    docs.append(build_report(CORPUS / "01_digital_report.pdf"))
    docs.append(build_two_column(CORPUS / "02_two_column.pdf"))
    docs.append(build_tables(CORPUS / "03_tables.pdf"))
    docs.append(build_three_column(CORPUS / "07_three_column.pdf"))
    cyr = build_cyrillic(CORPUS / "04_cyrillic_digital.pdf")
    docs.append(cyr)
    rasterize_scan(CORPUS / "04_cyrillic_digital.pdf", CORPUS / "05_scan_cyrillic.pdf")
    docs.append(
        {
            "id": "scan_cyrillic",
            "file": "05_scan_cyrillic.pdf",
            "kind": ["scan", "cyrillic", "table"],
            "text": cyr["text"],
            "tables": cyr["tables"],
        }
    )
    rasterize_scan(CORPUS / "01_digital_report.pdf", CORPUS / "06_scan_english.pdf")
    report = docs[0]
    # first page only was rasterized: trim ground truth to what is on page one
    page_one_text = report["text"].split("4. Next steps")[0].rstrip()
    docs.append(
        {
            "id": "scan_english",
            "file": "06_scan_english.pdf",
            "kind": ["scan", "english", "table"],
            "text": page_one_text,
            "tables": report["tables"],
        }
    )
    (CORPUS / "ground_truth.json").write_text(
        json.dumps({"documents": docs}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for doc in docs:
        path = CORPUS / doc["file"]
        print(f"{doc['file']:<26} {path.stat().st_size / 1024:7.1f} KB  {doc['kind']}")


if __name__ == "__main__":
    main()
