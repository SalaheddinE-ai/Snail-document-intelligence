"""SQLite metadata repository using SQLAlchemy Core.

The repository persists the canonical ``Document`` payload, pipeline runs,
stage records, extracted fields, and review items. Schema initialization uses
``metadata.create_all`` and stamps ``PRAGMA user_version``. Version 2 only adds the
``review_decisions`` table, so a version 1 database opens as it is; migrations
will replace this when an existing table changes (SNL-102 follow-up).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    insert,
    select,
    update,
)
from sqlalchemy.engine import URL, Connection, Engine
from sqlalchemy.exc import IntegrityError

from snail.domain.models import (
    Document,
    EvidenceSpan,
    ExtractedField,
    PipelineRun,
    ReviewDecision,
    ReviewItem,
    StageRecord,
)
from snail.errors import DecisionConflictError
from snail.pipeline.base import PipelineContext

SCHEMA_VERSION = 2

metadata = MetaData()

documents = Table(
    "documents",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("sha256", String(64), nullable=False, index=True),
    Column("filename", String(512), nullable=False),
    Column("media_type", String(128), nullable=False),
    Column("page_count", Integer, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("payload_json", Text, nullable=False),
)

runs = Table(
    "runs",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("document_id", String(64), ForeignKey("documents.id"), nullable=False, index=True),
    Column("pipeline_version", String(64), nullable=False),
    Column("status", String(32), nullable=False),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40), nullable=False),
    Column("metadata_json", Text, nullable=False),
    Column("artifacts_json", Text, nullable=False),
)

stage_records = Table(
    "stage_records",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(64), ForeignKey("runs.id"), nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("name", String(128), nullable=False),
    Column("status", String(32), nullable=False),
    Column("engine", String(256), nullable=True),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40), nullable=False),
    Column("duration_ms", Float, nullable=False),
    Column("details_json", Text, nullable=False),
    Column("error", Text, nullable=True),
)

extracted_fields = Table(
    "extracted_fields",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(64), ForeignKey("runs.id"), nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("name", String(256), nullable=False),
    Column("value_json", Text, nullable=False),
    Column("confidence", Float, nullable=True),
    Column("status", String(32), nullable=False),
    Column("evidence_json", Text, nullable=False),
    Column("extractor", String(256), nullable=False),
    Column("metadata_json", Text, nullable=False),
)

review_items = Table(
    "review_items",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("run_id", String(64), ForeignKey("runs.id"), nullable=False, index=True),
    Column("document_id", String(64), ForeignKey("documents.id"), nullable=False, index=True),
    Column("field_name", String(256), nullable=False),
    Column("reason", String(64), nullable=False),
    Column("proposed_value_json", Text, nullable=False),
    Column("evidence_json", Text, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("reviewer", String(256), nullable=True),
    Column("decision_note", Text, nullable=True),
    Column("resolved_at", String(40), nullable=True),
)

review_decisions = Table(
    "review_decisions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(64), ForeignKey("runs.id"), nullable=False),
    Column("document_id", String(64), ForeignKey("documents.id"), nullable=False),
    Column("field_name", String(256), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("payload_json", Text, nullable=False),
    UniqueConstraint("run_id", "field_name", "revision"),
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _evidence_json(spans: list[EvidenceSpan]) -> str:
    return _json([span.model_dump(mode="json") for span in spans])


def _document_values(document: Document) -> dict[str, Any]:
    return {
        "id": document.id,
        "sha256": document.sha256,
        "filename": document.filename,
        "media_type": document.media_type,
        "page_count": document.page_count,
        "created_at": _iso(document.created_at) or "",
        "payload_json": document.model_dump_json(),
    }


class SnailRepository:
    """Persist and reload pipeline executions in a local SQLite database."""

    def __init__(self, database_path: Path) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        url = URL.create("sqlite+pysqlite", database=str(database_path.resolve()))
        self._engine: Engine = create_engine(url)
        metadata.create_all(self._engine)
        with self._engine.begin() as connection:
            connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        """Dispose the connection pool."""

        self._engine.dispose()

    def save_execution(self, *, context: PipelineContext, run: PipelineRun) -> None:
        """Persist the document, run, stages, fields, and review items atomically."""

        with self._engine.begin() as connection:
            self._upsert_document(connection, context.document)
            connection.execute(
                insert(runs).values(
                    id=run.id,
                    document_id=run.document_id,
                    pipeline_version=run.pipeline_version,
                    status=run.status,
                    started_at=_iso(run.started_at) or "",
                    finished_at=_iso(run.finished_at) or "",
                    metadata_json=_json(context.metadata),
                    artifacts_json=_json(context.artifacts),
                )
            )
            if run.stages:
                connection.execute(
                    insert(stage_records),
                    [
                        {
                            "run_id": run.id,
                            "position": position,
                            "name": stage.name,
                            "status": stage.status,
                            "engine": stage.engine,
                            "started_at": _iso(stage.started_at) or "",
                            "finished_at": _iso(stage.finished_at) or "",
                            "duration_ms": stage.duration_ms,
                            "details_json": _json(stage.details),
                            "error": stage.error,
                        }
                        for position, stage in enumerate(run.stages)
                    ],
                )
            if context.extracted_fields:
                connection.execute(
                    insert(extracted_fields),
                    [
                        {
                            "run_id": run.id,
                            "position": position,
                            "name": field.name,
                            "value_json": _json(field.value),
                            "confidence": field.confidence,
                            "status": field.status,
                            "evidence_json": _evidence_json(field.evidence),
                            "extractor": field.extractor,
                            "metadata_json": _json(field.metadata),
                        }
                        for position, field in enumerate(context.extracted_fields)
                    ],
                )
            if context.review_items:
                connection.execute(
                    insert(review_items),
                    [
                        {
                            "id": item.id,
                            "run_id": run.id,
                            "document_id": item.document_id,
                            "field_name": item.field_name,
                            "reason": item.reason,
                            "proposed_value_json": _json(item.proposed_value),
                            "evidence_json": _evidence_json(item.evidence),
                            "status": item.status,
                            "created_at": _iso(item.created_at) or "",
                            "reviewer": item.reviewer,
                            "decision_note": item.decision_note,
                            "resolved_at": _iso(item.resolved_at),
                        }
                        for item in context.review_items
                    ],
                )

    def _upsert_document(self, connection: Connection, document: Document) -> None:
        values = _document_values(document)
        existing = connection.execute(
            select(documents.c.id).where(documents.c.id == document.id)
        ).scalar_one_or_none()
        if existing is None:
            connection.execute(insert(documents).values(**values))
        else:
            connection.execute(
                update(documents).where(documents.c.id == document.id).values(**values)
            )

    def get_document(self, document_id: str) -> Document | None:
        """Load a stored document payload."""

        with self._engine.connect() as connection:
            payload = connection.execute(
                select(documents.c.payload_json).where(documents.c.id == document_id)
            ).scalar_one_or_none()
        if payload is None:
            return None
        return Document.model_validate_json(str(payload))

    def get_run(self, run_id: str) -> PipelineRun | None:
        """Load a pipeline run and its stage records."""

        with self._engine.connect() as connection:
            run_row = connection.execute(
                select(
                    runs.c.id,
                    runs.c.document_id,
                    runs.c.pipeline_version,
                    runs.c.status,
                    runs.c.started_at,
                    runs.c.finished_at,
                ).where(runs.c.id == run_id)
            ).one_or_none()
            if run_row is None:
                return None
            stages = [
                StageRecord(
                    name=row.name,
                    status=row.status,
                    engine=row.engine,
                    started_at=datetime.fromisoformat(row.started_at),
                    finished_at=datetime.fromisoformat(row.finished_at),
                    duration_ms=float(row.duration_ms),
                    details=json.loads(row.details_json),
                    error=row.error,
                )
                for row in connection.execute(
                    select(stage_records)
                    .where(stage_records.c.run_id == run_id)
                    .order_by(stage_records.c.position)
                )
            ]
        return PipelineRun(
            id=run_row.id,
            document_id=run_row.document_id,
            pipeline_version=run_row.pipeline_version,
            status=run_row.status,
            stages=stages,
            started_at=datetime.fromisoformat(run_row.started_at),
            finished_at=datetime.fromisoformat(run_row.finished_at),
        )

    def get_fields(self, run_id: str) -> list[ExtractedField]:
        """Load extracted fields for a run in extraction order."""

        with self._engine.connect() as connection:
            rows = list(
                connection.execute(
                    select(extracted_fields)
                    .where(extracted_fields.c.run_id == run_id)
                    .order_by(extracted_fields.c.position)
                )
            )
        return [
            ExtractedField(
                name=row.name,
                value=json.loads(row.value_json),
                confidence=row.confidence,
                status=row.status,
                evidence=[
                    EvidenceSpan.model_validate(item)
                    for item in json.loads(row.evidence_json)
                ],
                extractor=row.extractor,
                metadata=json.loads(row.metadata_json),
            )
            for row in rows
        ]

    def get_review_items(self, run_id: str) -> list[ReviewItem]:
        """Load human-review records attached to a run."""

        with self._engine.connect() as connection:
            rows = list(
                connection.execute(
                    select(review_items).where(review_items.c.run_id == run_id)
                )
            )
        return [
            ReviewItem(
                id=row.id,
                document_id=row.document_id,
                field_name=row.field_name,
                reason=row.reason,
                proposed_value=json.loads(row.proposed_value_json),
                evidence=[
                    EvidenceSpan.model_validate(item)
                    for item in json.loads(row.evidence_json)
                ],
                status=row.status,
                created_at=datetime.fromisoformat(row.created_at),
                reviewer=row.reviewer,
                decision_note=row.decision_note,
                resolved_at=(
                    datetime.fromisoformat(row.resolved_at)
                    if row.resolved_at is not None
                    else None
                ),
            )
            for row in rows
        ]

    def get_run_metadata(self, run_id: str) -> dict[str, Any]:
        """Load the metadata of a run, such as the schema it used."""

        with self._engine.connect() as connection:
            payload = connection.execute(
                select(runs.c.metadata_json).where(runs.c.id == run_id)
            ).scalar_one_or_none()
        return dict(json.loads(payload)) if payload else {}

    def list_runs(self) -> list[dict[str, Any]]:
        """Return the successful runs, newest first, without the page contents."""

        with self._engine.connect() as connection:
            rows = connection.execute(
                select(
                    runs.c.id,
                    runs.c.document_id,
                    runs.c.finished_at,
                    documents.c.sha256,
                    documents.c.filename,
                    documents.c.page_count,
                )
                .join(documents, documents.c.id == runs.c.document_id)
                .where(runs.c.status == "succeeded")
                .order_by(runs.c.finished_at.desc())
            ).all()
        return [dict(row._mapping) for row in rows]

    def add_decisions(self, decisions: list[ReviewDecision]) -> None:
        """Append decisions, all or none, and update the matching review items."""

        try:
            with self._engine.begin() as connection:
                for item in decisions:
                    connection.execute(
                        insert(review_decisions).values(
                            run_id=item.run_id,
                            document_id=item.document_id,
                            field_name=item.field_name,
                            revision=item.revision,
                            created_at=_iso(item.created_at),
                            payload_json=item.model_dump_json(),
                        )
                    )
                    is_open = item.status not in ("accepted", "edited", "rejected")
                    connection.execute(
                        update(review_items)
                        .where(
                            review_items.c.run_id == item.run_id,
                            review_items.c.field_name == item.field_name,
                        )
                        .values(
                            status="open" if is_open else item.status,
                            reviewer=None if is_open else item.reviewer,
                            decision_note=None if is_open else item.note,
                            resolved_at=None if is_open else _iso(item.created_at),
                        )
                    )
        except IntegrityError as exc:
            raise DecisionConflictError("This field was changed in the meantime") from exc

    def get_decisions(self, run_id: str | None = None) -> list[ReviewDecision]:
        """Load the decision log of one run, or of all of them, oldest first."""

        query = select(review_decisions.c.payload_json).order_by(review_decisions.c.id)
        if run_id is not None:
            query = query.where(review_decisions.c.run_id == run_id)
        with self._engine.connect() as connection:
            rows = connection.execute(query).scalars().all()
        return [ReviewDecision.model_validate_json(row) for row in rows]

    def list_open_reviews(self) -> list[dict[str, Any]]:
        """Return the open review items with their document, newest first."""

        with self._engine.connect() as connection:
            rows = connection.execute(
                select(review_items, documents.c.filename)
                .join(documents, documents.c.id == review_items.c.document_id)
                .where(review_items.c.status == "open")
                .order_by(review_items.c.created_at.desc())
            ).all()
        return [
            {
                "id": row.id,
                "document": row.filename,
                "run_id": row.run_id,
                "field": row.field_name,
                "reason": row.reason,
                "proposed_value": json.loads(row.proposed_value_json),
                "quotes": [
                    {"page": span["page_number"], "quote": span["quote"]}
                    for span in json.loads(row.evidence_json)
                ],
            }
            for row in rows
        ]
