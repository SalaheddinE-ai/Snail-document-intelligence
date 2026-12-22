"""Shared state and protocol for pipeline stages."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import Field

from snail.domain.models import Document, ExtractedField, ReviewItem, SnailModel


class PipelineContext(SnailModel):
    """Mutable state passed from one stage to the next.

    Stages may enrich the context with extracted fields, review items, derived
    artifacts, and stage-specific metadata. The document itself is never
    mutated once parsing has completed.
    """

    document: Document
    extracted_fields: list[ExtractedField] = Field(default_factory=list)
    review_items: list[ReviewItem] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class Stage(Protocol):
    """A single, named step in the document pipeline.

    Stages must be idempotent for the same input (apart from recorded IDs and
    timestamps) and must not perform hidden network calls without declaring the
    engine/provider in the run metadata. The canonical form returns a context,
    which may be the same object mutated in place.
    """

    name: str

    def run(self, context: PipelineContext) -> PipelineContext:
        """Execute the stage and return the updated context."""
        ...
