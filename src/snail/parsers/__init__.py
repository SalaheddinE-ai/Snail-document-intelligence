"""Parser adapters: digital text, OCR, vision models, and per-page routing."""

from snail.parsers.base import DocumentParser, SourceBlob
from snail.parsers.ocr_rapidocr import RapidOcrParser
from snail.parsers.pdf_pypdfium2 import Pypdfium2Parser
from snail.parsers.router import ParserRouter
from snail.parsers.vlm import OpenAiVisionModel, VisionModel, VisionPageParser, VisionReply

__all__ = [
    "DocumentParser",
    "OpenAiVisionModel",
    "ParserRouter",
    "Pypdfium2Parser",
    "RapidOcrParser",
    "SourceBlob",
    "VisionModel",
    "VisionPageParser",
    "VisionReply",
]
