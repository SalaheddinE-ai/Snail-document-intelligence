"""Deterministic verification of evidence spans against source blocks."""

from __future__ import annotations

from snail.domain.models import Block, Document, ExtractedField


def _block_index(document: Document) -> dict[str, tuple[int, Block]]:
    index: dict[str, tuple[int, Block]] = {}
    for page in document.pages:
        for block in page.blocks:
            index[block.id] = (page.number, block)
    return index


def verify_evidence(document: Document, field: ExtractedField) -> list[str]:
    """Return human-readable issues for every invalid evidence span in ``field``.

    An empty list means every span resolves to an existing block on the recorded
    page, has offsets within the block text, and quotes the exact source slice.
    """

    index = _block_index(document)
    issues: list[str] = []
    for position, span in enumerate(field.evidence):
        entry = index.get(span.block_id)
        if entry is None:
            issues.append(
                f"evidence[{position}]: block {span.block_id!r} does not exist"
            )
            continue
        page_number, block = entry
        if span.page_number != page_number:
            issues.append(
                f"evidence[{position}]: page {span.page_number} does not match "
                f"block page {page_number}"
            )
        if span.start_char < 0 or span.end_char > len(block.text):
            issues.append(
                f"evidence[{position}]: offsets [{span.start_char}, {span.end_char}) "
                f"are outside block text of length {len(block.text)}"
            )
            continue
        actual_quote = block.text[span.start_char : span.end_char]
        if actual_quote != span.quote:
            issues.append(
                f"evidence[{position}]: quote mismatch (source slice is "
                f"{actual_quote!r}, span records {span.quote!r})"
            )
    return issues


def has_valid_evidence(document: Document, field: ExtractedField) -> bool:
    """Return whether a field has at least one span and no invalid spans."""

    return bool(field.evidence) and not verify_evidence(document, field)
