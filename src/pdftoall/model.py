"""Unified intermediate document model.

Every engine (native pdfplumber, docling, marker, LibreOffice) parses a PDF into
this model; every renderer (DOCX, PPTX, XLSX) consumes it. The model is
deliberately small: what the three Office targets actually need.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

BlockKind = Literal["heading", "paragraph", "bullet", "table", "caption", "image", "footer"]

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
        for block in page.blocks:
            block.text = sanitize_text(block.text)
            block.marker = sanitize_text(block.marker)
            if block.table is not None:
                block.table.rows = [[sanitize_text(cell) for cell in row] for row in block.table.rows]
    return doc


@dataclass
class Table:
    rows: list[list[str]] = field(default_factory=list)
    bbox: tuple[float, float, float, float] | None = None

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
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    level: int = 0           # heading level (1..3)
    font_size: float = 0.0
    bold: bool = False
    table: Table | None = None
    marker: str = ""         # list marker as it appeared in the PDF ("•", "1.", ...)
    image: ImageAsset | None = None
    font_name: str = ""      # native engine: cleaned PDF font name (for DOCX fidelity)


@dataclass
class Page:
    number: int
    width: float
    height: float
    blocks: list[Block] = field(default_factory=list)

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
