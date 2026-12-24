"""Canonical data contracts for documents, evidence, extraction, and review.

These models are the boundary between parsing engines, extraction backends,
storage, and the review UI. Adapters must translate their engine-specific
output into these contracts and attach provenance (engine name/version) instead
of leaking engine-native objects into the rest of the codebase.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""

    return datetime.now(UTC)


def new_id() -> str:
    """Return a compact random identifier for a new domain object."""

    return uuid4().hex


class SnailModel(BaseModel):
    """Base model with strict extra-field handling."""

    model_config = ConfigDict(extra="forbid")


class BBox(SnailModel):
    """Bounding box in normalized page coordinates.

    The origin is the top-left corner of the page. All values are in ``[0, 1]``
    relative to page width/height, which keeps boxes resolution-independent.
    """

    x0: float = Field(ge=0, le=1)
    y0: float = Field(ge=0, le=1)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> BBox:
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError("bbox must satisfy x1 >= x0 and y1 >= y0")
        return self

    def holds(self, other: BBox) -> bool:
        """Whether the centre of ``other`` is inside this box."""

        x, y = (other.x0 + other.x1) / 2, (other.y0 + other.y1) / 2
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1


BlockKind = Literal[
    "paragraph",
    "heading",
    "table",
    "figure",
    "list",
    "caption",
    "formula",
    "other",
]


class Block(SnailModel):
    """A layout-aware unit of content on a single page.

    ``reading_order`` is the 0-based order within the page after layout
    reconstruction. ``engine`` records which parser produced the block (for
    example ``pypdfium2:text`` or ``paddleocr:ocr``), and ``metadata`` is an
    extension point for engine-specific details that do not belong in the core
    contract (table structure, spans, language hints, ...).
    """

    id: str = Field(default_factory=new_id)
    page_number: int = Field(ge=1)
    reading_order: int = Field(default=0, ge=0)
    kind: BlockKind = "paragraph"
    text: str = ""
    bbox: BBox | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    engine: str = "unknown"
    metadata: dict[str, Any] = Field(default_factory=dict)


class Page(SnailModel):
    """One page of a parsed document."""

    number: int = Field(ge=1)
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    turned: Literal[0, 90, 270] = 0
    """Quarter turn, counterclockwise, that makes a sideways scan upright.

    ``width``, ``height`` and the boxes describe the page once it is upright.
    """
    blocks: list[Block] = Field(default_factory=list)


class Document(SnailModel):
    """A parsed document and its provenance.

    ``sha256`` identifies the immutable source blob in the artifact store.
    ``pages`` may be empty while parsing is in progress; ``page_count`` is the
    authoritative count reported by the parser once ingestion completes.
    """

    id: str = Field(default_factory=new_id)
    source_uri: str
    filename: str
    media_type: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_count: int = Field(ge=0)
    pages: list[Page] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class EvidenceSpan(SnailModel):
    """A character span inside a source block that supports a field value.

    Character offsets are relative to ``Block.text`` (half-open interval
    ``[start_char, end_char)``). ``quote`` is a denormalized copy for display
    and audit exports; consumers should still resolve ``block_id`` against the
    stored document when validating evidence.

    A value written on several lines has one span per line: ``part`` counts them
    from 0, and a span with ``part == 0`` starts a new occurrence.
    """

    block_id: str
    page_number: int = Field(ge=1)
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)
    quote: str
    part: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> EvidenceSpan:
        if self.end_char < self.start_char:
            raise ValueError("evidence span must satisfy end_char >= start_char")
        return self


FieldStatus = Literal[
    "proposed",
    "needs_review",
    "accepted",
    "edited",
    "rejected",
]


class ExtractedField(SnailModel):
    """A schema field proposed by an extractor for one document."""

    name: str = Field(min_length=1)
    value: Any = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    status: FieldStatus = "proposed"
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    extractor: str = "unknown"
    metadata: dict[str, Any] = Field(default_factory=dict)


ReviewReason = Literal[
    "low_confidence",
    "missing_evidence",
    "conflict",
    "schema_violation",
    "ambiguous",
    "possibly_truncated",
    "unread_content",
    "rule_timeout",
    "reviewer_requested",
]

ReviewStatus = Literal["open", "accepted", "edited", "rejected"]


class ReviewItem(SnailModel):
    """A human-review task with an auditable decision record."""

    id: str = Field(default_factory=new_id)
    document_id: str
    field_name: str = Field(min_length=1)
    reason: ReviewReason
    proposed_value: Any = None
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    status: ReviewStatus = "open"
    created_at: datetime = Field(default_factory=utc_now)
    reviewer: str | None = None
    decision_note: str | None = None
    resolved_at: datetime | None = None

    @model_validator(mode="after")
    def _resolved_consistency(self) -> ReviewItem:
        if self.status != "open" and (self.reviewer is None or self.resolved_at is None):
            raise ValueError("resolved review items require reviewer and resolved_at")
        return self


DecisionAction = Literal["accept", "edit", "reject", "restore"]


class ReviewDecision(SnailModel):
    """One entry of the append-only decision log of a field.

    Revision 0 is what the extractor proposed; every decision adds a revision
    that holds the whole state of the field, so nothing is ever overwritten.
    ``rejected`` means that a person confirmed the value is not in the document.
    """

    run_id: str
    document_id: str
    field_name: str = Field(min_length=1)
    revision: int = Field(ge=1)
    action: DecisionAction
    status: FieldStatus
    value: Any = None
    raw_value: str | None = None
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    reviewer: str = Field(min_length=1)
    note: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


StageStatus = Literal["succeeded", "failed", "skipped"]
RunStatus = Literal["succeeded", "failed"]


class StageRecord(SnailModel):
    """Execution record for one pipeline stage."""

    name: str
    status: StageStatus
    engine: str | None = None
    started_at: datetime
    finished_at: datetime
    duration_ms: float = Field(ge=0)
    details: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class PipelineRun(SnailModel):
    """Durable summary of one execution of the parsing/extraction pipeline."""

    id: str = Field(default_factory=new_id)
    document_id: str
    pipeline_version: str = "0.1.0"
    status: RunStatus
    stages: list[StageRecord] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime = Field(default_factory=utc_now)
