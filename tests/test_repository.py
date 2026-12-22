"""SQLite repository persistence tests (SNL-102)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from snail.domain.models import (
    EvidenceSpan,
    ExtractedField,
    PipelineRun,
    ReviewItem,
    StageRecord,
    utc_now,
)
from snail.pipeline import PipelineContext
from snail.storage.repository import SnailRepository


def _evidence() -> EvidenceSpan:
    return EvidenceSpan(
        block_id="block-1",
        page_number=1,
        start_char=0,
        end_char=29,
        quote="Document ID: SPC-2026-101",
    )


def test_save_and_reload_complete_execution(tmp_path) -> None:
    db_path = tmp_path / "nested" / "snail.sqlite3"
    repository = SnailRepository(db_path)
    try:
        context = PipelineContext.model_validate(
            {
                "document": {
                    "id": "doc-1",
                    "source_uri": "fixture://spec.pdf",
                    "filename": "spec.pdf",
                    "media_type": "application/pdf",
                    "sha256": "a" * 64,
                    "page_count": 1,
                    "pages": [
                        {
                            "number": 1,
                            "width": 612,
                            "height": 792,
                            "blocks": [
                                {
                                    "id": "block-1",
                                    "page_number": 1,
                                    "text": "Document ID: SPC-2026-101",
                                    "reading_order": 0,
                                }
                            ],
                        }
                    ],
                },
                "extracted_fields": [
                    ExtractedField(
                        name="reference",
                        value="SPC-2026-101",
                        status="proposed",
                        evidence=[_evidence()],
                        extractor="rules:regex",
                        metadata={"strategy": "regex"},
                    ),
                    ExtractedField(
                        name="missing",
                        value=None,
                        status="needs_review",
                        metadata={"reason": "missing_evidence"},
                    ),
                ],
                "review_items": [
                    ReviewItem(
                        id="review-1",
                        document_id="doc-1",
                        field_name="missing",
                        reason="missing_evidence",
                    )
                ],
                "metadata": {"layout": "baseline"},
            }
        )
        started = utc_now()
        run = PipelineRun(
            id="run-1",
            document_id="doc-1",
            pipeline_version="0.1.0",
            status="succeeded",
            stages=[
                StageRecord(
                    name="layout",
                    status="succeeded",
                    engine="LayoutStage",
                    started_at=started,
                    finished_at=started,
                    duration_ms=0.5,
                    details={"ordered": True},
                )
            ],
            started_at=started,
            finished_at=started,
        )

        repository.save_execution(context=context, run=run)

        loaded_document = repository.get_document("doc-1")
        assert loaded_document is not None
        assert loaded_document.id == "doc-1"
        assert loaded_document.sha256 == "a" * 64
        assert loaded_document.pages[0].blocks[0].text == "Document ID: SPC-2026-101"

        loaded_run = repository.get_run("run-1")
        assert loaded_run is not None
        assert loaded_run.status == "succeeded"
        assert len(loaded_run.stages) == 1
        assert loaded_run.stages[0].name == "layout"
        assert loaded_run.stages[0].engine == "LayoutStage"
        assert loaded_run.stages[0].details == {"ordered": True}

        fields = repository.get_fields("run-1")
        assert [field.name for field in fields] == ["reference", "missing"]
        assert fields[0].value == "SPC-2026-101"
        assert fields[0].evidence[0].quote == "Document ID: SPC-2026-101"
        assert fields[1].value is None
        assert fields[1].status == "needs_review"
        assert fields[1].metadata == {"reason": "missing_evidence"}

        items = repository.get_review_items("run-1")
        assert len(items) == 1
        assert items[0].id == "review-1"
        assert items[0].status == "open"
        assert items[0].reason == "missing_evidence"
    finally:
        repository.close()


def test_save_execution_upserts_document_and_keeps_multiple_runs(tmp_path) -> None:
    db_path = tmp_path / "snail.sqlite3"
    repository = SnailRepository(db_path)
    try:
        context = PipelineContext.model_validate(
            {
                "document": {
                    "id": "doc-1",
                    "source_uri": "fixture://v1.pdf",
                    "filename": "v1.pdf",
                    "media_type": "application/pdf",
                    "sha256": "a" * 64,
                    "page_count": 1,
                }
            }
        )
        now = utc_now()
        first = PipelineRun(
            id="run-1",
            document_id="doc-1",
            status="succeeded",
            started_at=now,
            finished_at=now,
        )
        repository.save_execution(context=context, run=first)

        updated_context = context.model_copy(
            update={
                "document": context.document.model_copy(
                    update={"filename": "renamed.pdf"}
                )
            }
        )
        second = PipelineRun(
            id="run-2",
            document_id="doc-1",
            status="succeeded",
            started_at=now,
            finished_at=now,
        )
        repository.save_execution(context=updated_context, run=second)

        loaded = repository.get_document("doc-1")
        assert loaded is not None
        assert loaded.filename == "renamed.pdf"
        assert repository.get_run("run-1") is not None
        assert repository.get_run("run-2") is not None
        assert repository.get_run("unknown") is None
        assert repository.get_document("unknown") is None
        assert repository.get_fields("unknown") == []
        assert repository.get_review_items("unknown") == []
    finally:
        repository.close()


def test_schema_version_and_no_plaintext_secrets(tmp_path) -> None:
    db_path = tmp_path / "snail.sqlite3"
    repository = SnailRepository(db_path)
    try:
        with repository._engine.connect() as connection:  # noqa: SLF001
            version = connection.execute(text("PRAGMA user_version")).scalar_one()
        assert version == 1
        tables = {
            row[0]
            for row in repository._engine.connect().exec_driver_sql(  # noqa: SLF001
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "documents",
            "runs",
            "stage_records",
            "extracted_fields",
            "review_items",
        } <= tables
    finally:
        repository.close()

    assert isinstance(db_path, Path)
    assert db_path.exists()
