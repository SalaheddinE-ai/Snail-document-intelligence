"""Domain contract tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from snail.domain.models import (
    BBox,
    Block,
    Document,
    EvidenceSpan,
    Page,
    ReviewItem,
    utc_now,
)


def test_document_roundtrip_with_evidence() -> None:
    block = Block(
        id="b1",
        page_number=1,
        reading_order=0,
        kind="heading",
        text="Section 1. Scope",
        bbox=BBox(x0=0.1, y0=0.1, x1=0.9, y1=0.2),
        engine="fixture:text",
    )
    document = Document(
        source_uri="fixture://spec.pdf",
        filename="spec.pdf",
        media_type="application/pdf",
        sha256="a" * 64,
        page_count=1,
        pages=[Page(number=1, width=595.0, height=842.0, blocks=[block])],
    )

    restored = Document.model_validate_json(document.model_dump_json())

    assert restored.sha256 == "a" * 64
    assert restored.pages[0].blocks[0].text == "Section 1. Scope"
    assert restored.pages[0].blocks[0].bbox is not None


def test_bbox_rejects_inverted_coordinates() -> None:
    with pytest.raises(ValidationError):
        BBox(x0=0.8, y0=0.1, x1=0.2, y1=0.9)


def test_evidence_span_requires_ordered_offsets() -> None:
    with pytest.raises(ValidationError):
        EvidenceSpan(block_id="b1", page_number=1, start_char=10, end_char=2, quote="x")


def test_resolved_review_item_requires_reviewer_and_timestamp() -> None:
    with pytest.raises(ValidationError):
        ReviewItem(
            document_id="doc1",
            field_name="supplier",
            reason="low_confidence",
            status="accepted",
        )

    resolved = ReviewItem(
        document_id="doc1",
        field_name="supplier",
        reason="low_confidence",
        status="accepted",
        reviewer="rajae",
        resolved_at=utc_now(),
    )
    assert resolved.status == "accepted"
    assert resolved.reviewer == "rajae"


def test_document_rejects_invalid_digest() -> None:
    with pytest.raises(ValidationError):
        Document(
            source_uri="fixture://spec.pdf",
            filename="spec.pdf",
            media_type="application/pdf",
            sha256="not-a-sha256",
            page_count=0,
        )
