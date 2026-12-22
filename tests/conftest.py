"""Shared synthetic fixtures for Snail tests.

All PDFs and parsed documents are generated in code from clearly fictional
values; no real or confidential documents are stored in the repository.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from snail.domain.models import BBox, Block, Document, Page
from snail.evaluation.corpus import TextItem, write_simple_pdf


def write_pdf(path: Path, lines_by_page: list[list[tuple[float, float, str]]]) -> Path:
    """Write a synthetic PDF from ``(x, y, text)`` items per page."""

    pages = [
        [TextItem(x=x, y=y, text=text) for x, y, text in lines]
        for lines in lines_by_page
    ]
    write_simple_pdf(path, pages)
    return path


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_document() -> Document:
    """Return a small position-aware synthetic parsed document."""

    blocks = [
        Block(
            id="block-1",
            page_number=1,
            text="Document ID: SPC-2026-101",
            bbox=BBox(x0=0.1, y0=0.1, x1=0.4, y1=0.12),
            engine="fixture",
        ),
        Block(
            id="block-2",
            page_number=1,
            text="Title: Thermal Control Specification",
            bbox=BBox(x0=0.1, y0=0.13, x1=0.5, y1=0.15),
            engine="fixture",
        ),
        Block(
            id="block-3",
            page_number=1,
            text="Revision: 2.1",
            bbox=BBox(x0=0.1, y0=0.16, x1=0.3, y1=0.18),
            engine="fixture",
        ),
        Block(
            id="block-4",
            page_number=1,
            text="Issue date: 2026-12-22",
            bbox=BBox(x0=0.1, y0=0.19, x1=0.35, y1=0.21),
            engine="fixture",
        ),
    ]
    return Document(
        id="doc-fixture",
        source_uri="fixture://spec.pdf",
        filename="spec.pdf",
        media_type="application/pdf",
        sha256="a" * 64,
        page_count=1,
        pages=[Page(number=1, width=612, height=792, blocks=blocks)],
    )
