"""Evidence verifier tests (SNL-108)."""

from __future__ import annotations

from conftest import make_document

from snail.domain.models import EvidenceSpan, ExtractedField
from snail.verification import has_valid_evidence, verify_evidence


def _field(span: EvidenceSpan) -> ExtractedField:
    return ExtractedField(
        name="reference",
        value="SPC-2026-101",
        evidence=[span],
        extractor="test",
    )


def _valid_span() -> EvidenceSpan:
    return EvidenceSpan(
        block_id="block-1",
        page_number=1,
        start_char=13,
        end_char=25,
        quote="SPC-2026-101",
    )


def test_valid_span_resolves() -> None:
    document = make_document()
    field = _field(_valid_span())

    assert verify_evidence(document, field) == []
    assert has_valid_evidence(document, field) is True


def test_missing_block_is_rejected() -> None:
    document = make_document()
    span = _valid_span().model_copy(update={"block_id": "missing"})

    issues = verify_evidence(document, _field(span))

    assert len(issues) == 1
    assert "does not exist" in issues[0]


def test_wrong_page_is_rejected() -> None:
    document = make_document()
    span = _valid_span().model_copy(update={"page_number": 2})

    issues = verify_evidence(document, _field(span))

    assert len(issues) == 1
    assert "does not match" in issues[0]


def test_offsets_outside_block_are_rejected() -> None:
    document = make_document()
    too_far = _valid_span().model_copy(update={"start_char": 20, "end_char": 999})
    negative_end = _valid_span().model_copy(update={"end_char": len("Document ID: ")})

    issues_far = verify_evidence(document, _field(too_far))
    issues_quote = verify_evidence(document, _field(negative_end))

    assert any("outside block text" in issue for issue in issues_far)
    # The span is in range but now slices the label instead of the value.
    assert any("quote mismatch" in issue for issue in issues_quote)


def test_quote_mismatch_is_rejected() -> None:
    document = make_document()
    span = _valid_span().model_copy(update={"quote": "SPC-2026-999"})

    issues = verify_evidence(document, _field(span))

    assert len(issues) == 1
    assert "quote mismatch" in issues[0]


def test_multiple_spans_report_each_issue() -> None:
    document = make_document()
    field = ExtractedField(
        name="reference",
        value="SPC-2026-101",
        evidence=[
            _valid_span(),
            _valid_span().model_copy(update={"block_id": "missing"}),
        ],
        extractor="test",
    )

    issues = verify_evidence(document, field)

    assert len(issues) == 1
    assert issues[0].startswith("evidence[1]")
    assert has_valid_evidence(document, field) is False


def test_field_without_evidence_is_not_valid() -> None:
    document = make_document()
    field = ExtractedField(name="reference", value="SPC-2026-101", extractor="test")

    assert verify_evidence(document, field) == []
    assert has_valid_evidence(document, field) is False
