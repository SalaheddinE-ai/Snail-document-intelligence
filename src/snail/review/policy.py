"""Open one review item for every field that nobody should trust as it is."""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from snail.domain.models import ExtractedField, ReviewItem, ReviewReason
from snail.pipeline.base import PipelineContext

_REASONS: tuple[ReviewReason, ...] = get_args(ReviewReason)


def review_reason(field: ExtractedField) -> ReviewReason | None:
    """Return why ``field`` needs a person, or ``None`` when it does not."""

    if field.status != "needs_review":
        return None
    given = field.metadata.get("reason")
    for reason in _REASONS:
        if given == reason:
            return reason
    return "missing_evidence" if field.value is None else "low_confidence"


@dataclass
class ReviewStage:
    """Pipeline stage that fills the review queue."""

    name: str = "review"

    def run(self, context: PipelineContext) -> PipelineContext:
        items = [
            ReviewItem(
                document_id=context.document.id,
                field_name=field.name,
                reason=reason,
                proposed_value=field.value,
                evidence=field.evidence,
            )
            for field in context.extracted_fields
            if (reason := review_reason(field)) is not None
        ]
        return context.model_copy(update={"review_items": items})
