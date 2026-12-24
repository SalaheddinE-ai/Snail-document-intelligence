"""Human-in-the-loop review package.

``ReviewStage`` opens an item, with its reason, for every uncertain field.
Recording decisions (accept, edit, reject) and the review UI are not
implemented yet.
"""

from snail.review.policy import ReviewStage, review_reason

__all__ = ["ReviewStage", "review_reason"]
