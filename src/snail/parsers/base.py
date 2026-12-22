"""Parser adapter contract.

A parser turns an immutable source blob into the canonical ``Document``
contract. Adapters must:

- preserve page numbers and normalized bounding boxes where the engine exposes
  them;
- set ``Block.engine`` and keep engine-specific details under ``metadata``;
- never write to the source blob or execute active content (macros, embedded
  scripts);
- fail loudly rather than return an empty document as if parsing succeeded.

Candidate engines (to be benchmarked before adoption, with license review):
pypdfium2/pdfplumber for digital PDFs, Docling for layout/tables, PaddleOCR or
equivalent for scanned pages, and a VLM page adapter for hard layouts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from snail.domain.models import Document


@runtime_checkable
class DocumentParser(Protocol):
    """Protocol implemented by every parsing engine adapter."""

    @property
    def name(self) -> str:
        """Stable engine identifier recorded on blocks and stage records."""
        ...

    def supports(self, media_type: str) -> bool:
        """Return whether the adapter can parse the given MIME type."""
        ...

    def parse(self, source: Path) -> Document:
        """Parse ``source`` into a canonical document with block provenance."""
        ...
