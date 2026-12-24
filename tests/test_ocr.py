"""OCR adapter tests (SNL-202)."""

from __future__ import annotations

import hashlib
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest

from snail.errors import DocumentParseError, OcrUnavailableError
from snail.parsers import RapidOcrParser, SourceBlob
from snail.parsers.ocr_rapidocr import ENGINE_NAME, _blocks_from_result

_SCAN_LINES = (
    "Document ID: SPC-2026-101",
    "Title: Thermal Control Specification",
    "Revision: 1.0",
    "Issue date: 2026-01-15",
)


def _source(path: Path) -> SourceBlob:
    data = path.read_bytes()
    return SourceBlob(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        filename=path.name,
        media_type="application/pdf",
        size_bytes=len(data),
    )


def _write_scanned_pdf(path: Path) -> Path:
    """Render synthetic text into a raster image embedded in a PDF page.

    The PDF contains no text objects, so the digital parser returns an empty
    page and the router must fall back to OCR.
    """

    from PIL import Image, ImageDraw, ImageFont

    page_width, page_height = 612, 792
    image = Image.new("RGB", (1275, 1650), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=44)
    y = 120
    for line in _SCAN_LINES:
        draw.text((100, y), line, fill="black", font=font)
        y += 80
    image = image.resize((page_width, page_height))
    width, height = image.size
    compressed = zlib.compress(image.tobytes())
    content = f"q {width} 0 0 {height} 0 0 cm /Im1 Do Q".encode("ascii")

    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /XObject << /Im1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        4: (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(compressed)} >>\nstream\n"
        ).encode("ascii")
        + compressed
        + b"\nendstream",
        5: f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream",
    }

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0] * (len(objects) + 1)
    for object_id in sorted(objects):
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for object_id in sorted(objects):
        output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(bytes(output))
    return path


def test_parser_contract_and_validation() -> None:
    parser = RapidOcrParser(render_scale=1.5)

    assert parser.name == ENGINE_NAME == "rapidocr:ocr"
    assert parser.strategy == "ocr"
    assert parser.render_scale == 1.5
    assert parser.supports("application/pdf") is True
    assert parser.supports("application/pdf; charset=binary") is True
    assert parser.supports("image/png") is False
    with pytest.raises(ValueError):
        RapidOcrParser(render_scale=0)


def test_missing_ocr_extra_raises_actionable_error(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", None)
    parser = RapidOcrParser()

    with pytest.raises(OcrUnavailableError, match="ocr"):
        parser.parse(_source(path))


def test_result_normalization_keeps_confidence_boxes_and_language_metadata() -> None:
    result: list[Any] = [
        [[[100, 200], [400, 200], [400, 240], [100, 240]], "  Hello world  ", "0.85"],
        [[[50, 10], [60, 10], [60, 20], [50, 20]], "Low score", 1.7],
        ["malformed"],
        [[[0, 0], [10, 0], [10, 10], [0, 10]], "   ", "0.9"],
    ]

    blocks = _blocks_from_result(
        result,
        page_number=2,
        image_width=500.0,
        image_height=1000.0,
    )

    assert len(blocks) == 2
    first, second = blocks
    assert first.text == "Hello world"
    assert first.page_number == 2
    assert first.engine == "rapidocr:ocr"
    assert first.bbox is not None
    assert first.bbox.x0 == pytest.approx(0.2)
    assert first.bbox.y0 == pytest.approx(0.2)
    assert first.bbox.x1 == pytest.approx(0.8)
    assert first.bbox.y1 == pytest.approx(0.24)
    assert first.confidence == pytest.approx(0.85)
    assert first.metadata["language"] == "auto"
    assert second.confidence == 1.0
    assert _blocks_from_result(None, page_number=1, image_width=1, image_height=1) == []


def test_rapidocr_scanned_pdf_routes_through_router_and_extracts_evidence(
    tmp_path: Path,
) -> None:
    pytest.importorskip("PIL.Image")
    pytest.importorskip("rapidocr_onnxruntime")

    from snail.application import process_pdf
    from snail.storage.artifacts import LocalArtifactStore
    from snail.verification import verify_evidence

    pdf_path = _write_scanned_pdf(tmp_path / "scanned-spec.pdf")
    outcome = process_pdf(
        pdf_path,
        blob_store=LocalArtifactStore(tmp_path / "blobs"),
        max_upload_bytes=1_000_000,
    )

    assert outcome.run.status == "succeeded"
    assert [stage.name for stage in outcome.run.stages] == [
        "parse",
        "layout",
        "extract",
        "review",
    ]
    parse_stage = outcome.run.stages[0]
    assert parse_stage.engine == "parser-router"
    assert parse_stage.details["routing"]["fallback_count"] == 1
    assert parse_stage.details["routing"]["decisions"][0]["selected"] == {
        "name": "rapidocr:ocr",
        "strategy": "ocr",
    }

    document = outcome.context.document
    assert document.page_count == 1
    assert document.metadata["parser"] == "parser-router"
    assert document.metadata["routing"]["fallback_count"] == 1
    page = document.pages[0]
    assert page.blocks
    assert all(block.engine == "rapidocr:ocr" for block in page.blocks)
    assert all(block.bbox is not None for block in page.blocks)
    assert all(
        block.confidence is not None and 0 <= block.confidence <= 1
        for block in page.blocks
    )
    assert all(block.metadata["language"] == "auto" for block in page.blocks)

    fields = {field.name: field for field in outcome.context.extracted_fields}
    assert set(fields) == {"reference", "title", "revision", "issue_date"}
    for field in fields.values():
        assert field.status in {"proposed", "needs_review"}
        if field.status == "proposed":
            assert field.value is not None
            assert field.evidence
            assert verify_evidence(document, field) == []
    # OCR output can vary slightly across platforms; require grounded
    # extraction to work through the fallback without pinning exact glyphs.
    proposed = [field for field in fields.values() if field.status == "proposed"]
    assert proposed, (
        f"OCR produced no verifiable fields; text="
        f"{[block.text for block in page.blocks]!r}"
    )


def test_rapidocr_rejects_pdf_with_no_visible_text(tmp_path: Path) -> None:
    pytest.importorskip("rapidocr_onnxruntime")
    from conftest import write_pdf

    blank = write_pdf(tmp_path / "blank.pdf", [[]])
    with pytest.raises(DocumentParseError, match="no text"):
        RapidOcrParser().parse(_source(blank))
