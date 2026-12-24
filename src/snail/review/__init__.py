"""Human-in-the-loop review package.

``ReviewStage`` opens an item, with its reason, for every uncertain field.
``snail.review.workspace`` shows the fields with their source and records the
decisions of a person in an append-only log.
"""

from snail.review.policy import ReviewStage, review_reason

__all__ = ["ReviewStage", "review_reason"]
