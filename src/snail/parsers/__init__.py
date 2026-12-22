"""Parser adapters: digital text, OCR, and per-page routing."""

from snail.parsers.base import DocumentParser, SourceBlob
from snail.parsers.ocr_rapidocr import RapidOcrParser
from snail.parsers.pdf_pypdfium2 import Pypdfium2Parser
from snail.parsers.router import ParserRouter

__all__ = [
    "DocumentParser",
    "ParserRouter",
    "Pypdfium2Parser",
    "RapidOcrParser",
    "SourceBlob",
]
