"""Digital PDF parser adapter tests (SNL-103)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from conftest import write_pdf

from snail.errors import DocumentParseError
from snail.parsers import Pypdfium2Parser, SourceBlob


def _source(path: Path) -> SourceBlob:
    data = path.read_bytes()
    return SourceBlob(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        filename=path.name,
        media_type="application/pdf",
        size_bytes=len(data),
    )


def test_supports_only_pdf() -> None:
    parser = Pypdfium2Parser()

    assert parser.name == "pypdfium2:text"
    assert parser.strategy == "digital"
    assert parser.supports("application/pdf") is True
    assert parser.supports("Application/PDF; charset=binary") is True
    assert parser.supports("text/plain") is False


def test_parse_normalizes_blocks_and_provenance(tmp_path) -> None:
    pdf_path = write_pdf(
        tmp_path / "synthetic.pdf",
        [[(72, 720, "Document ID: SPC-2026-101"), (72, 700, "Revision: 2.1")]],
    )
    parser = Pypdfium2Parser()

    document = parser.parse(_source(pdf_path))

    assert document.filename == "synthetic.pdf"
    assert document.media_type == "application/pdf"
    assert document.sha256 == hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    assert document.page_count == 1
    assert document.metadata["parser"] == parser.name
    assert document.metadata["parser_version"]
    page = document.pages[0]
    assert (page.number, page.width, page.height) == (1, 612.0, 792.0)
    texts = [block.text for block in page.blocks]
    assert "Document ID: SPC-2026-101" in texts
    assert "Revision: 2.1" in texts
    for block in page.blocks:
        assert block.engine == parser.name
        assert block.page_number == 1
        assert block.bbox is not None
        assert 0.0 <= block.bbox.x0 < block.bbox.x1 <= 1.0
        assert 0.0 <= block.bbox.y0 < block.bbox.y1 <= 1.0
        # Top-left origin: header line appears above the revision line.
        if block.text.startswith("Document ID"):
            assert block.bbox.y0 < 0.2


def test_parse_multi_page_and_columns(tmp_path) -> None:
    pdf_path = write_pdf(
        tmp_path / "columns.pdf",
        [
            [
                (72, 720, "Document ID: SPC-2026-103"),
                (340, 720, "Revision: 3.0"),
                (72, 700, "Title: Avionics Interface Control"),
                (340, 700, "Issue date: 2026-03-05"),
            ],
            [(72, 720, "Left continuation"), (340, 720, "Right continuation")],
        ],
    )
    parser = Pypdfium2Parser()

    document = parser.parse(_source(pdf_path))

    assert document.page_count == 2
    assert [page.number for page in document.pages] == [1, 2]
    first_texts = [block.text for block in document.pages[0].blocks]
    assert "Document ID: SPC-2026-103" in first_texts
    assert "Revision: 3.0" in first_texts
    left = next(block for block in document.pages[0].blocks if block.text.startswith("Document ID"))
    right = next(block for block in document.pages[0].blocks if block.text.startswith("Revision"))
    assert left.bbox is not None and right.bbox is not None
    assert left.bbox.x1 < right.bbox.x0
    second_texts = [block.text for block in document.pages[1].blocks]
    assert second_texts == ["Left continuation", "Right continuation"]


@pytest.mark.parametrize("payload", [b"", b"not a pdf at all", b"%PDF-1.7\nbroken"])
def test_corrupt_or_empty_pdf_fails_explicitly(tmp_path, payload: bytes) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(payload)
    source = SourceBlob(
        path=path,
        sha256=hashlib.sha256(payload).hexdigest(),
        filename=path.name,
        media_type="application/pdf",
        size_bytes=len(payload),
    )

    with pytest.raises(DocumentParseError):
        Pypdfium2Parser().parse(source)


def test_pdf_with_no_pages_fails_explicitly(tmp_path) -> None:
    path = tmp_path / "empty-pages.pdf"
    path.write_bytes(
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )
    source = SourceBlob(
        path=path,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        filename=path.name,
        media_type="application/pdf",
        size_bytes=path.stat().st_size,
    )

    with pytest.raises(DocumentParseError):
        Pypdfium2Parser().parse(source)
