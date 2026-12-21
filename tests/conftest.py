"""Builds a realistic sample PDF (headings, paragraphs, bullets, table) with reportlab."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

import pytest
from PIL import Image as PILImage
from PIL import ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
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

TITLE = "Quarterly Operations Review"
KPI_ROWS = [
    ["Region", "Q1", "Q2", "Q3", "Q4"],
    ["EMEA", "12 400", "13 100", "14 050", "15 200"],
    ["APAC", "9 800", "10 450", "11 900", "12 750"],
    ["Americas", "21 300", "22 100", "23 400", "24 050"],
]


def build_sample_pdf(path: str) -> str:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=10, leading=14)
    h1 = ParagraphStyle("H1x", parent=styles["Heading1"], fontSize=20, leading=24, spaceAfter=10)
    h2 = ParagraphStyle("H2x", parent=styles["Heading2"], fontSize=14, leading=18, spaceBefore=10, spaceAfter=6)

    doc = SimpleDocTemplate(path, pagesize=A4, title=TITLE, author="PdfToAll tests",
                            leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm)
    story = [
        Paragraph(TITLE, h1),
        Paragraph("Prepared by the operations team. Figures are gross and unaudited.", body),
        Spacer(1, 10),
        Paragraph("1. Highlights", h2),
        Paragraph(
            "Throughput grew in every region for the fourth consecutive quarter. The EMEA pipeline "
            "converted at 31 percent, while APAC benefited from the new fulfilment partner. "
            "No material incidents were recorded in the period under review.",
            body,
        ),
        Paragraph("2. Key findings", h2),
        ListFlowable(
            [
                ListItem(Paragraph("Order volume up 18 percent year over year.", body)),
                ListItem(Paragraph("Average handling time down to 2.4 days.", body)),
                ListItem(Paragraph("Returns stayed flat at 3.1 percent of shipped units.", body)),
            ],
            bulletType="bullet",
            start="circle",
        ),
        Spacer(1, 12),
        Paragraph("3. Volume by region", h2),
        Spacer(1, 6),
        Table(
            KPI_ROWS,
            colWidths=[40 * mm, 25 * mm, 25 * mm, 25 * mm, 25 * mm],
            style=TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94a3b8")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ]
            ),
        ),
        PageBreak(),
        Paragraph("4. Outlook", h2),
        Paragraph(
            "Capacity planning assumes a further 12 percent increase in the first half of next year. "
            "Two contracts are pending signature and are excluded from the forecast below.",
            body,
        ),
        Spacer(1, 10),
        Table(
            [["Scenario", "Units", "Revenue"], ["Base", "58 000", "4.1M"], ["Upside", "64 500", "4.6M"]],
            colWidths=[40 * mm, 30 * mm, 30 * mm],
            style=TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94a3b8")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                ]
            ),
        ),
        PageBreak(),
        Paragraph("5. Appendix", h2),
        Paragraph("Notes, methodology and glossary of terms used in this document.", body),
    ]
    doc.build(story)
    return path


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("fixtures") / "sample.pdf"
    return build_sample_pdf(str(path))


def build_merged_form_pdf(path: str) -> str:
    """Landscape digital form: thin underlines + wide grid table with merged header cells."""
    c = canvas.Canvas(path, pagesize=(720, 420))
    c.setTitle("Employment record summary")
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11.5)
    c.drawCentredString(360, 390, "Employment record summary")
    low = ParagraphStyle("Low", fontName="Helvetica", fontSize=6, leading=9)
    head = ParagraphStyle(
        "Head", fontName="Helvetica-Bold", fontSize=6, leading=9, alignment=1
    )
    form_style = ParagraphStyle("Form", fontName="Helvetica", fontSize=9.5, leading=12)
    form_bold = ParagraphStyle(
        "FormBold", fontName="Helvetica-Bold", fontSize=9.5, leading=12, textColor=colors.HexColor("#1d6fb6")
    )
    form_rows = [
        ("Surname", "KUSTOVSKY"),
        ("Given name", "VLADIMIR"),
        ("Date of birth", "18 June 1986"),
        ("Insurance no.", "127-139-807 61"),
        ("Application", "17.07.2023"),
    ]
    y = 360
    for label, value in form_rows:
        c.setFillColor(colors.black)
        c.setFont("Helvetica", 9.5)
        c.drawString(24, y, label)
        c.setFillColor(colors.HexColor("#1d6fb6"))
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(150, y, value)
        # Thin filled strips are form underlines, not a chart image.
        c.setFillColor(colors.black)
        c.rect(150, y - 3, 520, 0.8, stroke=0, fill=1)
        y -= 13
    _ = (form_style, form_bold)

    data = [
        [
            "No",
            Paragraph("Employer (name),<br/>registration number", head),
            Paragraph("Employment information", head),
            "",
            "",
            "",
            Paragraph("Cancellation mark", head),
        ],
        ["", "", Paragraph("Date", head), Paragraph("Event", head), Paragraph("Basis", head), "", ""],
        ["", "", "", "", Paragraph("Document", head), Paragraph("Date", head), ""],
        ["1", "2", "3", "4", "5", "6", "7"],
        [
            "1",
            Paragraph("Employment<br/>Centre", low),
            "01.11.2017",
            "TRANSFER",
            "system administrator",
            "2522.4",
            "note",
        ],
    ]
    table = Table(
        data,
        colWidths=[20, 60, 150, 80, 120, 110, 140],
        rowHeights=[20, 20, 60, 20, 80],
        style=TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                ("SPAN", (0, 0), (0, 2)),
                ("SPAN", (1, 0), (1, 2)),
                ("SPAN", (2, 0), (5, 0)),
                ("SPAN", (6, 0), (6, 2)),
                ("SPAN", (2, 1), (2, 2)),
                ("SPAN", (3, 1), (3, 2)),
                ("SPAN", (4, 1), (5, 1)),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 6),
            ]
        ),
    )
    table.wrapOn(c, 680, 200)
    table.drawOn(c, 20, 20)
    c.showPage()
    c.save()
    return path


@pytest.fixture(scope="session")
def merged_form_pdf(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("fixtures") / "merged-form.pdf"
    return build_merged_form_pdf(str(path))


@pytest.fixture(scope="session")
def out_dir(tmp_path_factory) -> str:
    return str(tmp_path_factory.mktemp("out"))


def build_numbered_pdf(path: str) -> str:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=10, leading=14)
    h2 = ParagraphStyle("H2x", parent=styles["Heading2"], fontSize=14, leading=18, spaceAfter=6)
    story = [
        Paragraph("Procedure", h2),
        Paragraph("1. Step number one of the procedure.", body),
        Paragraph("2. Step number two of the procedure.", body),
        Paragraph("3. Step number three of the procedure.", body),
        Paragraph("Closing paragraph, not an item.", body),
    ]
    SimpleDocTemplate(path, pagesize=A4).build(story)
    return path


def build_header_footer_pdf(path: str) -> str:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=10, leading=14)
    h2 = ParagraphStyle("H2x", parent=styles["Heading2"], fontSize=14, leading=18, spaceAfter=6)

    def furniture(c: canvas.Canvas, d) -> None:
        c.saveState()
        c.setFont("Helvetica", 9)
        c.drawString(20 * mm, A4[1] - 12 * mm, "Quarterly Report - Confidential")
        c.drawRightString(A4[0] - 20 * mm, 12 * mm, f"Page {d.page}")
        c.restoreState()

    story = [
        Paragraph("Section one", h2),
        Paragraph("Body text of the first page. " * 25, body),
        PageBreak(),
        Paragraph("Section two", h2),
        Paragraph("Body text of the second page. " * 25, body),
    ]
    SimpleDocTemplate(path, pagesize=A4).build(story, onFirstPage=furniture, onLaterPages=furniture)
    return path


def build_encrypted_pdf(path: str) -> str:
    styles = getSampleStyleSheet()
    SimpleDocTemplate(path, pagesize=A4, encrypt=StandardEncryption("secret")).build(
        [Paragraph("Hidden text", styles["BodyText"])]
    )
    return path


def build_cyrillic_ttf_pdf(path: str) -> str:
    """reportlab's TTF subsetting has no usable Unicode map here -> NUL glyphs in the text layer."""
    import reportlab

    vera = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    pdfmetrics.registerFont(TTFont("PdfToAllVera", str(vera)))
    styles = getSampleStyleSheet()
    body = ParagraphStyle("BodyC", parent=styles["BodyText"], fontSize=10, leading=14, fontName="PdfToAllVera")
    h2 = ParagraphStyle("H2C", parent=styles["Heading2"], fontSize=14, leading=18, fontName="PdfToAllVera")
    story = [
        Paragraph("Отчёт за квартал", h2),
        Paragraph("Объём вырос на 18 процентов, задолженность снизилась.", body),
        Table(
            [[Paragraph("Регион", body), Paragraph("План", body)], [Paragraph("Москва", body), Paragraph("1 234", body)]],
            colWidths=[40 * mm, 40 * mm],
            style=TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.black)]),
        ),
    ]
    SimpleDocTemplate(path, pagesize=A4).build(story)
    return path


@pytest.fixture(scope="session")
def numbered_pdf(tmp_path_factory) -> str:
    return build_numbered_pdf(str(tmp_path_factory.mktemp("numbered") / "numbered.pdf"))


@pytest.fixture(scope="session")
def header_footer_pdf(tmp_path_factory) -> str:
    return build_header_footer_pdf(str(tmp_path_factory.mktemp("furniture") / "header-footer.pdf"))


@pytest.fixture(scope="session")
def encrypted_pdf(tmp_path_factory) -> str:
    return build_encrypted_pdf(str(tmp_path_factory.mktemp("encrypted") / "encrypted.pdf"))


def build_two_column_pdf(path: str) -> str:
    c = canvas.Canvas(path, pagesize=A4)
    left = [
        "Field researchers visited northern stations during the autumn survey. Each team recorded temperature, "
        "rainfall and soil moisture at fixed plots across the valley.",
        "Local coordinators reported that access roads remained open throughout the month and all measurements "
        "were completed before the deadline.",
    ]
    right = [
        "Retail managers along the coast reported steady demand for household goods. Grocery sales grew slightly "
        "while seasonal clothing remained flat in most towns.",
        "Distributors expect shipping costs to stabilise next quarter and several stores plan to expand online "
        "ordering with pickup lockers near busy routes.",
    ]
    for x, heading, paragraphs in ((56, "Field Notes: Northern Survey", left), (312, "Market Notes: Coastal Panel", right)):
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
    return path


def build_image_pdf(path: str, with_text: bool = True) -> str:
    png = Path(path).with_suffix(".png")
    picture = PILImage.new("RGB", (600, 320), (240, 245, 250))
    draw = ImageDraw.Draw(picture)
    draw.rectangle((20, 20, 580, 300), outline=(20, 90, 160), width=8)
    draw.ellipse((240, 90, 360, 210), fill=(196, 96, 59))
    picture.save(png)
    c = canvas.Canvas(path, pagesize=A4)
    if with_text:
        c.setFont("Helvetica-Bold", 16)
        c.drawString(60, 790, "Figure Demo")
    c.drawImage(str(png), 60, 450, width=300, height=160)
    if with_text:
        c.setFont("Helvetica", 10)
        c.drawString(60, 420, "Caption below the picture.")
    c.save()
    return path


@pytest.fixture(scope="session")
def two_column_pdf(tmp_path_factory) -> str:
    return build_two_column_pdf(str(tmp_path_factory.mktemp("two-col") / "two-column.pdf"))


@pytest.fixture(scope="session")
def image_pdf(tmp_path_factory) -> str:
    return build_image_pdf(str(tmp_path_factory.mktemp("image") / "figure.pdf"), with_text=True)


def build_two_column_spanning_pdf(path: str) -> str:
    """Two columns with full-width title/abstract/caption rows crossing the gutter."""
    left = [
        "Field researchers visited northern stations during the autumn survey and recorded temperature, "
        "rainfall and soil moisture at fixed plots across the valley.",
        "Local coordinators reported that access roads remained open throughout the month and every team "
        "completed its measurements before the deadline.",
    ]
    right = [
        "Retail managers along the coast reported steady demand for household goods while grocery sales "
        "grew slightly and seasonal clothing stayed flat.",
        "Distributors expect shipping costs to stabilise next quarter and several stores plan to expand "
        "online ordering with pickup lockers near busy routes.",
    ]
    c = canvas.Canvas(path, pagesize=A4)
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(A4[0] / 2, 805, "Northern District Field Survey Summary")
    c.setFont("Helvetica", 9.5)
    c.drawCentredString(A4[0] / 2, 785, "Combined regional observations collected during the autumn reporting period")
    c.drawCentredString(A4[0] / 2, 771, "Prepared for the regional planning group and reviewed before publication")
    c.setFont("Helvetica", 9)
    for x, paragraphs in ((45, left), (315, right)):
        y = 740
        for paragraph in paragraphs:
            for line in simpleSplit(paragraph, "Helvetica", 9, 230):
                c.drawString(x, y, line)
                y -= 12
            y -= 8
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(A4[0] / 2, 560, "Figure 1: Combined observations from twelve northern weather stations")
    c.save()
    return path


@pytest.fixture(scope="session")
def two_column_spanning_pdf(tmp_path_factory) -> str:
    return build_two_column_spanning_pdf(
        str(tmp_path_factory.mktemp("two-col-spanning") / "two-column-spanning.pdf")
    )


def build_vector_chart_pdf(path: str) -> str:
    """A vector bar/line chart drawn with PDF paths plus normal body text."""
    c = canvas.Canvas(path, pagesize=A4)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(90, 800, "Quarterly Sales Chart")
    c.setFont("Helvetica", 9)
    c.drawString(130, 705, "Q1")
    c.drawString(200, 705, "Q2")
    c.drawString(270, 705, "Q3")
    c.drawString(340, 705, "Q4")
    c.drawString(410, 705, "Q5")
    c.setLineWidth(1.2)
    c.line(100, 500, 100, 730)
    c.line(100, 500, 500, 500)
    values = [42, 58, 51, 76, 88]
    points = []
    for index, value in enumerate(values):
        x = 130 + index * 70
        height = value * 1.8
        c.setFillColor(colors.HexColor("#2563eb"))
        c.rect(x, 505, 40, height, fill=1, stroke=0)
        c.setFillColor(colors.black)
        c.drawString(x + 8, 510 + height + 4, str(value))
        points.append((x + 20, 520 + height))
    c.setStrokeColor(colors.HexColor("#dc2626"))
    c.setLineWidth(2)
    for (x0, y0), (x1, y1) in pairwise(points):
        c.line(x0, y0, x1, y1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 10)
    paragraphs = [
        "Sales grew steadily in every quarter as the new regional team expanded coverage.",
        "The final quarter finished ahead of plan while operating costs stayed within budget.",
    ]
    y = 420
    for paragraph in paragraphs:
        for line in simpleSplit(paragraph, "Helvetica", 10, 400):
            c.drawString(90, y, line)
            y -= 14
        y -= 8
    c.save()
    return path


@pytest.fixture(scope="session")
def vector_chart_pdf(tmp_path_factory) -> str:
    return build_vector_chart_pdf(str(tmp_path_factory.mktemp("vector-chart") / "vector-chart.pdf"))


def build_three_column_pdf(path: str) -> str:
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
    c = canvas.Canvas(path, pagesize=A4)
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
    return path


@pytest.fixture(scope="session")
def image_only_pdf(tmp_path_factory) -> str:
    return build_image_pdf(str(tmp_path_factory.mktemp("image-only") / "scan-only.pdf"), with_text=False)


@pytest.fixture(scope="session")
def three_column_pdf(tmp_path_factory) -> str:
    return build_three_column_pdf(str(tmp_path_factory.mktemp("three-col") / "three-column.pdf"))


@pytest.fixture(scope="session")
def cyrillic_ttf_pdf(tmp_path_factory) -> str:
    return build_cyrillic_ttf_pdf(str(tmp_path_factory.mktemp("cyr-ttf") / "cyrillic-ttf.pdf"))
