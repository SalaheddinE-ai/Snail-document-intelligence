"""Parser adapters: digital text, layout, OCR, and VLM page extraction."""

from snail.parsers.base import DocumentParser, SourceBlob
from snail.parsers.pdf_pypdfium2 import Pypdfium2Parser

__all__ = ["DocumentParser", "Pypdfium2Parser", "SourceBlob"]
