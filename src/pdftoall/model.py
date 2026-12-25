"""Unified intermediate document model.

Every engine (native pdfplumber, docling, marker, LibreOffice) parses a PDF into
this model; every renderer (DOCX, PPTX, XLSX) consumes it. The model is
deliberately small: what the three Office targets actually need, plus optional
rich formatting/geometry used for layout-faithful rendering when an engine
(primarily native) can provide it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

BlockKind = Literal["heading", "paragraph", "bullet", "table", "caption", "image", "footer"]
BBox = tuple[float, float, float, float]

# XML 1.0 forbids C0 controls other than tab/LF/CR. Broken ToUnicode maps in
# PDFs (e.g. a subsetted TrueType font) can deliver them as \x00; python-docx
# and openpyxl refuse to save such strings, so strip them at every boundary.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sanitize_text(text: str) -> str:
    return _CONTROL_CHARS.sub("", text) if text else text


def clean_document(doc: Document) -> Document:
    """Strip XML-illegal control characters from all text in the model in place."""
    doc.title = sanitize_text(doc.title)
    for page in doc.pages:
        for block in [*page.blocks, *page.furniture]:
            block.text = sanitize_text(block.text)
            block.marker = sanitize_text(block.marker)
            for line in block.lines:
                line.text = sanitize_text(line.text)
                for run in line.runs:
                    run.text = sanitize_text(run.text)
            if block.table is not None:
                block.table.rows = [[sanitize_text(cell) for cell in row] for row in block.table.rows]
                for row in block.table.cells:
                    for cell in row:
                        if cell is None:
                            continue
                        cell.text = sanitize_text(cell.text)
                        for run in cell.runs:
                            run.text = sanitize_text(run.text)
    return doc


def is_visual_line_break(run: TextRun) -> bool:
    """True for the zero-size spacer run native ingest puts between cell lines."""
    return (
        run.text == " "
        and not run.font_name
        and not run.font_size
        and not run.bold
        and not run.italic
        and not run.underline
        and not run.color
    )


def cell_visual_lines(cell: TableCell) -> list[list[TextRun]]:
    """Split a table cell into its original visual lines (each a list of runs)."""
    if cell.runs:
        lines: list[list[TextRun]] = []
        current: list[TextRun] = []
        for run in cell.runs:
            if is_visual_line_break(run):
                if current:
                    lines.append(current)
                    current = []
            elif run.text:
                current.append(run)
        if current:
            lines.append(current)
        if lines:
            return lines
    text = sanitize_text(cell.text or "")
    if not text:
        return []
    return [
        [
            TextRun(
                text=part,
                font_name=cell.font_name,
                font_size=cell.font_size,
                bold=cell.bold,
                italic=cell.italic,
                color=cell.color,
            )
        ]
        for part in text.split("\n")
    ]


def cell_visual_text(cell: TableCell) -> str:
    """Cell text with PDF visual line breaks restored as newlines."""
    lines = cell_visual_lines(cell)
    if not lines:
        return ""
    return "\n".join("".join(run.text for run in line) for line in lines)


@dataclass
class TextRun:
    """A styled span inside a visual line or table cell."""

    text: str = ""
    font_name: str = ""
    font_size: float = 0.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str = ""          # "#RRGGBB" or empty for automatic/black
    rise: float = 0.0        # vertical baseline shift in points (superscript > 0)


@dataclass
class TextLine:
    """One visual text line with its PDF geometry and styling."""

    text: str = ""
    bbox: BBox = (0.0, 0.0, 0.0, 0.0)
    baseline: float = 0.0     # baseline y (top-left origin), 0 when unavailable
    marker_body_x: float = 0.0  # x of body text after a bullet marker
    tab_stops: list[float] = field(default_factory=list)  # absolute x positions of merged fragments
    # Absolute (x0, x1) boxes of the whitespace-separated tokens of `text`,
    # taken from the source PDF text layer. Empty when unavailable (OCR or
    # tests building synthetic lines). Flow DOCX uses them to reproduce the
    # source's uneven word gaps and indents instead of uniform justification.
    word_boxes: list[tuple[float, float]] = field(default_factory=list)
    font_size: float = 0.0
    font_name: str = ""
    bold: bool = False
    italic: bool = False
    color: str = ""
    runs: list[TextRun] = field(default_factory=list)


@dataclass
class TableCell:
    """Optional geometry/style metadata for one table grid cell."""

    text: str = ""
    bbox: BBox | None = None
    rowspan: int = 1
    colspan: int = 1
    fill: str = ""           # cell background "#RRGGBB"
    color: str = ""          # text colour "#RRGGBB"
    font_name: str = ""
    font_size: float = 0.0
    bold: bool = False
    italic: bool = False
    align: str = ""          # left | center | right
    pad_left: float = 0.0
    pad_right: float = 0.0
    pad_top: float = 0.0
    pad_bottom: float = 0.0
    valign: str = ""          # top | center | bottom (Word w:vAlign)
    line_pitch: float = 0.0   # baseline-to-baseline pitch for multi-line text
    rotation: float = 0.0      # text direction in degrees (0/90/270, 90 = bottom-to-top)
    runs: list[TextRun] = field(default_factory=list)
    text_top_offset: float = 0.0  # source text top - cell bbox top (points)
    # Per visual line (aligned with cell_visual_lines) token x-extents from the
    # source PDF; lets flow table cells reproduce uneven justification gaps.
    line_word_boxes: list[list[tuple[float, float]]] = field(default_factory=list)


@dataclass
class Table:
    rows: list[list[str]] = field(default_factory=list)
    bbox: BBox | None = None
    col_edges: list[float] = field(default_factory=list)
    row_edges: list[float] = field(default_factory=list)
    # Grid aligned with `rows`; top-left cell of a span carries rowspan/colspan,
    # covered slots are None. Empty when the engine only produces plain rows.
    cells: list[list[TableCell | None]] = field(default_factory=list)
    border_color: str = ""
    border_width: float = 0.0

    @property
    def n_rows(self) -> int:
        return len(self.rows)

    @property
    def n_cols(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def normalized(self) -> list[list[str]]:
        """Pad rows to a rectangle so DOCX/PPTX/XLSX writers never see ragged input."""
        w = self.n_cols
        return [r + [""] * (w - len(r)) for r in self.rows]

    def cell_grid(self) -> list[list[TableCell | None]]:
        """Return normalized cell metadata grid (None where no metadata exists)."""
        if not self.cells:
            return []
        cols = self.n_cols
        grid: list[list[TableCell | None]] = []
        for row in self.cells:
            padded = list(row[:cols]) + [None] * max(0, cols - len(row))
            grid.append(padded)
        return grid


@dataclass
class ImageAsset:
    data: bytes = b""
    ext: str = "png"
    width: int = 0
    height: int = 0


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    bbox: BBox = (0.0, 0.0, 0.0, 0.0)
    level: int = 0           # heading level (1..3)
    font_size: float = 0.0
    bold: bool = False
    table: Table | None = None
    marker: str = ""         # list marker as it appeared in the PDF ("•", "1.", ...)
    image: ImageAsset | None = None
    font_name: str = ""      # native engine: cleaned PDF font name (for DOCX fidelity)
    italic: bool = False
    color: str = ""          # main text colour "#RRGGBB"
    align: str = ""          # left | center | right | justify (detected)
    background: str = ""     # block background fill "#RRGGBB"
    lines: list[TextLine] = field(default_factory=list)
    runs: list[TextRun] = field(default_factory=list)  # paragraph-level styled runs (OCR/flow)
    marker_bbox: BBox | None = None      # native bullet glyph cell (x0, top, x1, bottom)
    marker_body_bbox: BBox | None = None  # native bullet text without the marker glyph
    marker_font: str = ""    # original marker font (e.g. ZapfDingbats)
    marker_size: float = 0.0
    rotation: float = 0.0    # visual text rotation in degrees (0/90/180/270)
    ocr_line: bool = False   # single reconstructed OCR line (flow mode merges them into paragraphs)
    space_before: float = 0.0   # flow-mode spacing hint from source bbox gap (points)
    space_after: float = 0.0
    first_line_indent: float = 0.0
    tab_stop: float = 0.0       # absolute page x for a second column/tab fragment


@dataclass
class Page:
    number: int
    width: float
    height: float
    blocks: list[Block] = field(default_factory=list)
    # Running headers/footers/page numbers: excluded from Page.text (flow/editable
    # output drops them), but layout-faithful DOCX renders them at their bbox.
    furniture: list[Block] = field(default_factory=list)
    # Full-page vector decoration layer (form lines, underlines, banners, fills)
    # rendered without text and anchored behind the page content in layout mode.
    background: ImageAsset | None = None

    @property
    def text(self) -> str:
        parts = []
        for b in self.blocks:
            if b.kind == "table" and b.table:
                parts.extend("\t".join(r) for r in b.table.rows)
            elif b.text:
                parts.append(b.text)
        return "\n".join(parts)

    @property
    def tables(self) -> list[Table]:
        return [b.table for b in self.blocks if b.kind == "table" and b.table]

    def headings(self) -> list[Block]:
        return [b for b in self.blocks if b.kind == "heading"]


@dataclass
class Document:
    pages: list[Page] = field(default_factory=list)
    source: str = ""
    engine: str = "native"
    title: str = ""
    scanned: bool = False

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def tables(self) -> list[Table]:
        return [t for p in self.pages for t in p.tables]

    @property
    def char_count(self) -> int:
        return sum(len(p.text) for p in self.pages)

    def summary(self) -> dict:
        return {
            "source": self.source,
            "engine": self.engine,
            "pages": self.page_count,
            "chars": self.char_count,
            "tables": len(self.tables),
            "scanned": self.scanned,
        }
