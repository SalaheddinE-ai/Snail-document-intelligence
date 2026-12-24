"""What a reviewer sees and does: fields, their source and an append-only log."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from pydantic import Field

from snail.domain.models import (
    DecisionAction,
    Document,
    EvidenceSpan,
    ExtractedField,
    ReviewDecision,
    SnailModel,
)
from snail.errors import DecisionConflictError, DecisionError
from snail.extraction import RegexRulesExtractor, load_schema
from snail.extraction.values import Reading, ValueReader
from snail.storage.repository import SnailRepository
from snail.verification import verify_evidence
from snail.verification.evidence import join_lines


class DecisionRequest(SnailModel):
    """One decision, made while looking at ``revision`` of the field.

    ``edit`` takes either a typed ``value`` or ``block_id``, the line of the
    document that holds the value. ``restore`` goes back to ``to_revision``.
    """

    field: str = Field(min_length=1, max_length=256)
    action: DecisionAction
    revision: int = Field(ge=0)
    value: Any = None
    block_id: str | None = Field(default=None, max_length=64)
    to_revision: int | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=1000)


def current_field(
    field: ExtractedField, decisions: list[ReviewDecision]
) -> ExtractedField:
    """The field as it stands after the last decision."""

    if not decisions:
        return field
    last = decisions[-1]
    metadata = {
        key: item for key, item in field.metadata.items() if key != "raw_value"
    }
    if last.raw_value is not None:
        metadata["raw_value"] = last.raw_value
    return field.model_copy(
        update={
            "status": last.status,
            "value": last.value,
            "evidence": last.evidence,
            "metadata": metadata,
        }
    )


def _same(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _written_once(document: Document, text: str) -> list[EvidenceSpan]:
    """Evidence for a typed value that the document contains exactly once."""

    found = []
    for page in document.pages:
        for block in page.blocks:
            start = block.text.find(text)
            while start >= 0:
                end = start + len(text)
                around = block.text[max(0, start - 1) : start] + block.text[end : end + 1]
                if not any(char.isalnum() for char in around):
                    found.append(
                        EvidenceSpan(
                            block_id=block.id,
                            page_number=page.number,
                            start_char=start,
                            end_char=end,
                            quote=text,
                        )
                    )
                start = block.text.find(text, end)
    return found if len(found) == 1 else []


def _checked(reading: Reading) -> Any:
    if reading.problem is not None:
        raise DecisionError(
            reading.detail or "This value does not fit the field",
            code=reading.problem,
            candidates=reading.candidates,
        )
    return reading.value


class ReviewWorkspace:
    """Read runs for review and record decisions about their fields."""

    def __init__(self, repository: SnailRepository, *, reviewer: str) -> None:
        self._repository = repository
        self._reviewer = reviewer

    def overview(self) -> list[dict[str, Any]]:
        """One entry per PDF: those that had a doubt first, then the newest.

        The place of a document does not depend on the decisions, so that it
        does not move while somebody works on it. When a PDF was parsed several
        times, the last run with decisions is kept, or else the last run.
        """

        log: dict[str, dict[str, list[ReviewDecision]]] = defaultdict(lambda: defaultdict(list))
        for decision in self._repository.get_decisions():
            log[decision.run_id][decision.field_name].append(decision)
        kept: dict[str, dict[str, Any]] = {}
        for run in self._repository.list_runs():
            known = kept.get(run["sha256"])
            if known is None or (run["id"] in log and known["id"] not in log):
                kept[run["sha256"]] = run
        entries = []
        for run in kept.values():
            fields = []
            for field in self._repository.get_fields(run["id"]):
                now = current_field(field, log[run["id"]][field.name])
                fields.append(
                    {
                        "name": field.name,
                        "status": now.status,
                        "value": now.value,
                        "reason": field.metadata.get("reason"),
                    }
                )
            entries.append(
                {
                    "run_id": run["id"],
                    "sha256": run["sha256"],
                    "filename": run["filename"],
                    "page_count": run["page_count"],
                    "finished_at": run["finished_at"],
                    "fields": fields,
                }
            )
        entries.sort(key=lambda entry: str(entry["finished_at"]), reverse=True)
        entries.sort(key=lambda entry: all(f["reason"] is None for f in entry["fields"]))
        return entries

    def _load(
        self, run_id: str
    ) -> tuple[Document, list[ExtractedField], dict[str, list[ReviewDecision]]] | None:
        run = self._repository.get_run(run_id)
        document = self._repository.get_document(run.document_id) if run else None
        if document is None:
            return None
        log: dict[str, list[ReviewDecision]] = defaultdict(list)
        for decision in self._repository.get_decisions(run_id):
            log[decision.field_name].append(decision)
        return document, self._repository.get_fields(run_id), log

    def page_source(self, run_id: str, number: int) -> tuple[str, int] | None:
        """Fingerprint of the file, and the turn that makes the page upright."""

        run = self._repository.get_run(run_id)
        document = self._repository.get_document(run.document_id) if run else None
        page = next((p for p in document.pages if p.number == number), None) if document else None
        return (document.sha256, page.turned) if document and page else None

    def detail(self, run_id: str) -> dict[str, Any] | None:
        """Everything needed to review one document, or ``None``."""

        loaded = self._load(run_id)
        if loaded is None:
            return None
        document, fields, log = loaded
        return {
            "run_id": run_id,
            "filename": document.filename,
            "unread_pages": document.metadata.get("unread_pages", []),
            "pages": [
                {
                    "number": page.number,
                    "width": page.width,
                    "height": page.height,
                    "lines": [
                        {
                            "id": block.id,
                            "text": block.text,
                            "bbox": block.bbox.model_dump() if block.bbox else None,
                        }
                        for block in page.blocks
                    ],
                }
                for page in document.pages
            ],
            "fields": [self._field(field, log[field.name]) for field in fields],
        }

    @staticmethod
    def _field(field: ExtractedField, decisions: list[ReviewDecision]) -> dict[str, Any]:
        now = current_field(field, decisions)
        return {
            "name": field.name,
            "revision": len(decisions),
            "status": now.status,
            "value": now.value,
            "raw_value": now.metadata.get("raw_value"),
            "evidence": [span.model_dump() for span in now.evidence],
            "confidence": field.confidence,
            "reason": field.metadata.get("reason"),
            "detail": field.metadata.get("detail"),
            "candidates": field.metadata.get("candidates", []),
            "proposed": {"status": field.status, "value": field.value},
            "history": [
                item.model_dump(
                    mode="json", include={"revision", "action", "status", "value",
                                          "reviewer", "note", "created_at"}
                )
                for item in decisions
            ],
        }

    def decide(self, run_id: str, requests: list[DecisionRequest]) -> dict[str, Any] | None:
        """Record decisions on one document, all or none, and return its new state."""

        loaded = self._load(run_id)
        if loaded is None:
            return None
        document, fields, log = loaded
        by_name = {field.name: field for field in fields}
        schema = self._repository.get_run_metadata(run_id).get("schema") or load_schema(None)
        decisions = []
        for request in requests:
            field = by_name.get(request.field)
            if field is None:
                raise DecisionError(f"Unknown field {request.field!r}", code="unknown_field")
            if sum(other.field == request.field for other in requests) > 1:
                raise DecisionError("Decide once on each field", code="repeated_field")
            history = log[field.name]
            if request.revision != len(history):
                raise DecisionConflictError("This field was changed in the meantime")
            after = self._apply(document, schema, field, history, request)
            issues = verify_evidence(document, after)
            if issues:
                raise DecisionError("; ".join(issues), code="missing_evidence")
            decisions.append(
                ReviewDecision(
                    run_id=run_id,
                    document_id=document.id,
                    field_name=field.name,
                    revision=len(history) + 1,
                    action=request.action,
                    status=after.status,
                    value=after.value,
                    raw_value=after.metadata.get("raw_value"),
                    evidence=after.evidence,
                    reviewer=self._reviewer,
                    note=request.note,
                )
            )
        self._repository.add_decisions(decisions)
        return self.detail(run_id)

    @staticmethod
    def _apply(
        document: Document,
        schema: dict[str, Any],
        field: ExtractedField,
        history: list[ReviewDecision],
        request: DecisionRequest,
    ) -> ExtractedField:
        if request.action == "restore":
            target = request.to_revision
            if target is None or target >= max(1, len(history)):
                raise DecisionError("There is no such earlier revision", code="no_revision")
            return current_field(field, history[:target])
        if request.action == "reject":
            return field.model_copy(
                update={"status": "rejected", "value": None, "evidence": [], "metadata": {}}
            )
        spec = schema.get("properties", {}).get(field.name, {})
        now = current_field(field, history)
        if request.action == "accept":
            if now.value is None:
                raise DecisionError("There is no value to accept", code="missing_evidence")
            if field.metadata.get("reason") in ("conflict",) and not history:
                raise DecisionError(
                    "Several values were found: choose one", code="conflict",
                    candidates=tuple(field.metadata.get("candidates", ())),
                )
            # The value is already written the way the schema wants it.
            if isinstance(now.value, str):
                _checked(ValueReader(spec).read(now.value))
            return now.model_copy(update={"status": "accepted"})

        if request.block_id is not None:
            if not any(b.id == request.block_id for page in document.pages for b in page.blocks):
                raise DecisionError("The document has no such line", code="unknown_line")
            reading, evidence, raw = RegexRulesExtractor().read_line(
                document, schema, field.name, request.block_id
            )
            value = _checked(reading)
        else:
            typed = request.value
            if typed is None or (isinstance(typed, str) and not typed.strip()):
                raise DecisionError("Write a value", code="empty")
            typed = typed.strip() if isinstance(typed, str) else typed
            reader = ValueReader(spec)
            value = _checked(reader.read(str(typed)))
            raw = str(typed)
            evidence = _written_once(document, raw)
            if not evidence:
                raw, evidence = _kept(reader, field, value) or (str(value), [])
        metadata = {"raw_value": raw} if evidence and raw != value else {}
        return field.model_copy(
            update={
                "status": "edited", "value": value, "evidence": evidence, "metadata": metadata,
            }
        )

    def export(self, run_id: str) -> dict[str, Any] | None:
        """The reviewed fields with their evidence, original proposal and log."""

        loaded = self._load(run_id)
        if loaded is None:
            return None
        document, fields, log = loaded
        current = [current_field(field, log[field.name]) for field in fields]
        return {
            "document": {
                "filename": document.filename,
                "sha256": document.sha256,
                "page_count": document.page_count,
                "unread_pages": document.metadata.get("unread_pages", []),
            },
            "run_id": run_id,
            "unresolved": [field.name for field in current if field.status == "needs_review"],
            "fields": [field.model_dump(mode="json") for field in current],
            "extracted_fields": [field.model_dump(mode="json") for field in fields],
            "decisions": [
                item.model_dump(mode="json") for field in fields for item in log[field.name]
            ],
        }


def _kept(
    reader: ValueReader, field: ExtractedField, value: Any
) -> tuple[str, list[EvidenceSpan]] | None:
    """Keep the evidence that already says ``value``, maybe in its own way.

    ``03/04/2026`` can be read as 2026-04-03: choosing that day keeps the link.
    """

    occurrences: list[list[EvidenceSpan]] = []
    for span in field.evidence:
        if span.part == 0 or not occurrences:
            occurrences.append([])
        occurrences[-1].append(span)
    kept: dict[str, list[EvidenceSpan]] = defaultdict(list)
    for spans in occurrences:
        text = join_lines([span.quote for span in spans])
        reading = reader.read(text)
        if any(_same(value, item) for item in (reading.value, *reading.candidates)):
            kept[text].extend(spans)
    return next(iter(kept.items()), None)
