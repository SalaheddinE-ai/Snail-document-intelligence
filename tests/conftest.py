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


Line = tuple[float, float, float, float]


def write_ruled_pdf(
    path: Path, pages: list[tuple[list[tuple[float, float, str]], list[Line]]]
) -> Path:
    """Write pages of ``(x, y, text)`` and straight lines, 600 x 800 from the top left."""

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>"
        % (b" ".join(b"%d 0 R" % (4 + 2 * index) for index in range(len(pages))), len(pages)),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for index, (texts, rules) in enumerate(pages):
        drawn = [f"{x0:g} {800 - y0:g} m {x1:g} {800 - y1:g} l S" for x0, y0, x1, y1 in rules]
        for x, y, text in texts:
            safe = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            drawn.append(f"BT /F1 10 Tf {x:g} {800 - y:g} Td ({safe}) Tj ET")
        stream = "\n".join(drawn).encode("cp1252")
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * index)
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    data, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    data += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    data += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        len(objects) + 1, start,
    )
    path.write_bytes(bytes(data))
    return path


def grid_lines(xs: list[float], ys: list[float]) -> list[Line]:
    """All the borders of a grid."""

    return [(xs[0], y, xs[-1], y) for y in ys] + [(x, ys[0], x, ys[-1]) for x in xs]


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
