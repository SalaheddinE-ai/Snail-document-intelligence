"""Parser adapter contract.

A parser turns an immutable source blob into the canonical ``Document``
contract. Adapters must:

- preserve page numbers and normalized bounding boxes where the engine exposes
  them;
- set ``Block.engine`` and keep engine-specific details under ``metadata``;
- never write to the source blob or execute active content (macros, embedded
  scripts);
- fail loudly rather than return an empty document as if parsing succeeded.

Candidate engines (benchmarked before adoption, with license review):
pypdfium2 for digital PDFs, RapidOCR for scanned pages, Docling-style engines
for layout/tables, and a VLM page adapter for hard layouts. The parser router
selects engines per page based on usable text and records every fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from snail.domain.models import Document


@dataclass(frozen=True, slots=True)
class SourceBlob:
    """Immutable local source file plus its verified identity metadata."""

    path: Path
    sha256: str
    filename: str
    media_type: str
    size_bytes: int


@runtime_checkable
class DocumentParser(Protocol):
    """Protocol implemented by every parsing engine adapter."""

    @property
    def name(self) -> str:
        """Stable engine identifier recorded on blocks and stage records."""
        ...

    @property
    def strategy(self) -> str:
        """Strategy class such as ``digital``, ``ocr``, ``vlm``, or ``router``."""
        ...

    def supports(self, media_type: str) -> bool:
        """Return whether the adapter can parse the given MIME type."""
        ...

    def parse(self, source: SourceBlob) -> Document:
        """Parse ``source`` into a canonical document with block provenance."""
        ...
