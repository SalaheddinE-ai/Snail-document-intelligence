"""Synthetic golden corpus v0 and a minimal deterministic PDF writer.

The corpus is generated on demand so no binary fixtures of uncertain provenance
need to be committed. Ten documents vary field order, page count, and simple
two-column positioning; each golden field records the expected value, page,
and source quote.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0


@dataclass(frozen=True, slots=True)
class TextItem:
    """One text line placed on a synthetic PDF page (PDF point coordinates)."""

    x: float
    y: float
    text: str
    size: float = 11.0


@dataclass(frozen=True, slots=True)
class GoldenPage:
    lines: tuple[TextItem, ...]


@dataclass(frozen=True, slots=True)
class GoldenField:
    name: str
    value: str
    page_number: int
    quote: str


@dataclass(frozen=True, slots=True)
class GoldenDocument:
    id: str
    filename: str
    pages: tuple[GoldenPage, ...]
    fields: tuple[GoldenField, ...]


def _t(text: str, *, x: float = 72.0, y: float, size: float = 11.0) -> TextItem:
    return TextItem(x=x, y=y, text=text, size=size)


def _page(*lines: TextItem) -> GoldenPage:
    return GoldenPage(lines=tuple(lines))


def _field(name: str, value: str, page: int = 1) -> GoldenField:
    return GoldenField(name=name, value=value, page_number=page, quote=value)


def _fields(
    *,
    reference: str,
    title: str,
    revision: str,
    issue_date: str,
    page: int = 1,
) -> tuple[GoldenField, ...]:
    return (
        _field("reference", reference, page),
        _field("title", title, page),
        _field("revision", revision, page),
        _field("issue_date", issue_date, page),
    )


GOLDEN_DOCUMENTS: tuple[GoldenDocument, ...] = (
    GoldenDocument(
        id="snail-001",
        filename="snail-001-linear-basic.pdf",
        pages=(
            _page(
                _t("Document ID: SPC-2026-101", y=720),
                _t("Title: Thermal Control Specification", y=700),
                _t("Revision: 1.0", y=680),
                _t("Issue date: 2026-01-15", y=660),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-101",
            title="Thermal Control Specification",
            revision="1.0",
            issue_date="2026-01-15",
        ),
    ),
    GoldenDocument(
        id="snail-002",
        filename="snail-002-reordered-fields.pdf",
        pages=(
            _page(
                _t("Revision: 2.1", y=720),
                _t("Title: Power Distribution Unit", y=700),
                _t("Issue date: 2026-02-20", y=680),
                _t("Document ID: SPC-2026-102", y=660),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-102",
            title="Power Distribution Unit",
            revision="2.1",
            issue_date="2026-02-20",
        ),
    ),
    GoldenDocument(
        id="snail-003",
        filename="snail-003-two-column-pairs.pdf",
        pages=(
            _page(
                _t("Document ID: SPC-2026-103", x=72, y=720),
                _t("Revision: 3.0", x=340, y=720),
                _t("Title: Avionics Interface Control", x=72, y=700),
                _t("Issue date: 2026-03-05", x=340, y=700),
                _t("Left column continuation", x=72, y=680),
                _t("Right column continuation", x=340, y=680),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-103",
            title="Avionics Interface Control",
            revision="3.0",
            issue_date="2026-03-05",
        ),
    ),
    GoldenDocument(
        id="snail-004",
        filename="snail-004-two-pages.pdf",
        pages=(
            _page(
                _t("Document ID: SPC-2026-104", y=720),
                _t("Title: Structural Load Report", y=700),
            ),
            _page(
                _t("Revision: 1.1", y=720),
                _t("Issue date: 2026-04-10", y=700),
            ),
        ),
        fields=(
            _field("reference", "SPC-2026-104", 1),
            _field("title", "Structural Load Report", 1),
            _field("revision", "1.1", 2),
            _field("issue_date", "2026-04-10", 2),
        ),
    ),
    GoldenDocument(
        id="snail-005",
        filename="snail-005-with-distractors.pdf",
        pages=(
            _page(
                _t("Technical Documentation", y=750, size=14),
                _t("Scope and intended use", y=730),
                _t("Document ID: SPC-2026-105", y=700),
                _t("This document describes the enclosure requirements.", y=680),
                _t("Title: Battery Management Enclosure", y=660),
                _t("Revision: 4.2", y=640),
                _t("Issue date: 2026-05-25", y=620),
                _t("Page 1 of 1", y=60),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-105",
            title="Battery Management Enclosure",
            revision="4.2",
            issue_date="2026-05-25",
        ),
    ),
    GoldenDocument(
        id="snail-006",
        filename="snail-006-lowercase-labels.pdf",
        pages=(
            _page(
                _t("document id: SPC-2026-106", y=720),
                _t("title: Sensor Calibration Procedure", y=700),
                _t("revision: 2.0", y=680),
                _t("issue date: 2026-06-30", y=660),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-106",
            title="Sensor Calibration Procedure",
            revision="2.0",
            issue_date="2026-06-30",
        ),
    ),
    GoldenDocument(
        id="snail-007",
        filename="snail-007-header-columns-footer.pdf",
        pages=(
            _page(
                _t("Revision History and Scope", y=750, size=14),
                _t("Document ID: SPC-2026-107", x=72, y=720),
                _t("Revision: 5.0", x=340, y=720),
                _t("Title: Hydraulic Actuator Assembly", x=72, y=700),
                _t("Issue date: 2026-07-14", x=340, y=700),
                _t("Left explanatory text", x=72, y=680),
                _t("Right explanatory text", x=340, y=680),
                _t("Controlled copy", y=60),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-107",
            title="Hydraulic Actuator Assembly",
            revision="5.0",
            issue_date="2026-07-14",
        ),
    ),
    GoldenDocument(
        id="snail-008",
        filename="snail-008-fields-on-page-two.pdf",
        pages=(
            _page(
                _t("Introduction", y=720, size=14),
                _t("This section intentionally contains no metadata fields.", y=700),
            ),
            _page(
                _t("Document ID: SPC-2026-108", y=740),
                _t("Title: Ground Support Equipment", y=720),
                _t("Revision: 3.3", y=700),
                _t("Issue date: 2026-08-08", y=680),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-108",
            title="Ground Support Equipment",
            revision="3.3",
            issue_date="2026-08-08",
            page=2,
        ),
    ),
    GoldenDocument(
        id="snail-009",
        filename="snail-009-wide-gap-lines.pdf",
        pages=(
            _page(
                _t("Document ID: SPC-2026-109", x=72, y=720),
                _t("Revision: 6.1", x=400, y=720),
                _t("Title: Cryogenic Valve Specification", x=72, y=700),
                _t("Issue date: 2026-09-19", x=400, y=700),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-109",
            title="Cryogenic Valve Specification",
            revision="6.1",
            issue_date="2026-09-19",
        ),
    ),
    GoldenDocument(
        id="snail-010",
        filename="snail-010-dense-body.pdf",
        pages=(
            _page(
                _t("Document ID: SPC-2026-110", y=740),
                _t("Title: Environmental Qualification Test Plan", y=720),
                _t("Revision: 7.0", y=700),
                _t("Issue date: 2026-10-27", y=680),
                _t("1. Purpose", y=640),
                _t("This plan defines the qualification sequence for the unit.", y=620),
                _t("2. Test sequence", y=600),
                _t("Thermal cycling is followed by vibration and shock.", y=580),
            ),
        ),
        fields=_fields(
            reference="SPC-2026-110",
            title="Environmental Qualification Test Plan",
            revision="7.0",
            issue_date="2026-10-27",
        ),
    ),
)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _content_stream(items: Sequence[TextItem]) -> bytes:
    commands: list[str] = []
    for item in items:
        commands.append(
            f"BT /F1 {item.size:g} Tf 1 0 0 1 {item.x:.2f} {item.y:.2f} Tm "
            f"({_pdf_escape(item.text)}) Tj ET"
        )
    return "\n".join(commands).encode("latin-1")


def write_simple_pdf(
    path: Path,
    pages: Sequence[Sequence[TextItem]],
    *,
    width: float = PAGE_WIDTH,
    height: float = PAGE_HEIGHT,
) -> None:
    """Write a minimal valid single-font PDF to ``path``.

    This writer is intentionally small: one built-in Helvetica font, text
    lines, and multiple pages. It avoids heavy fixture dependencies and keeps
    the synthetic corpus reproducible.
    """

    if not pages:
        raise ValueError("At least one page is required")

    page_count = len(pages)
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(page_count))
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode("ascii"),
        3: (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>"
        ),
    }
    for index, items in enumerate(pages):
        page_id = 4 + 2 * index
        content_id = page_id + 1
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:g} {height:g}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        stream = _content_stream(items)
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )

    max_object_id = 3 + 2 * page_count
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0] * (max_object_id + 1)
    for object_id in range(1, max_object_id + 1):
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {max_object_id + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for object_id in range(1, max_object_id + 1):
        output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {max_object_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(output))


def write_corpus(directory: Path) -> list[tuple[GoldenDocument, Path]]:
    """Write all golden documents as PDF files and return ``(golden, path)`` pairs."""

    directory.mkdir(parents=True, exist_ok=True)
    written: list[tuple[GoldenDocument, Path]] = []
    for document in GOLDEN_DOCUMENTS:
        pdf_path = directory / document.filename
        write_simple_pdf(
            pdf_path,
            [page.lines for page in document.pages],
        )
        written.append((document, pdf_path))
    return written
