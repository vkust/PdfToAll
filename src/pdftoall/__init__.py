"""PdfToAll — PDF to DOCX / XLSX / PPTX, locally.

Public API:
    >>> from pdftoall import convert
    >>> convert("report.pdf", "out", ("docx", "pptx"), engine="native")
"""

__version__ = "0.1.30"

from .convert import convert, convert_with_libreoffice, detect, parse
from .model import Block, Document, ImageAsset, Page, Table, TableCell, TextLine, TextRun

__all__ = [
    "Block",
    "Document",
    "ImageAsset",
    "Page",
    "Table",
    "TableCell",
    "TextLine",
    "TextRun",
    "__version__",
    "convert",
    "convert_with_libreoffice",
    "detect",
    "parse",
]
