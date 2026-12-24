"""Application orchestration and ingestion tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import write_pdf

from snail.application import (
    execute_document,
    ingest_document,
    process_pdf,
    write_export,
)
from snail.errors import (
    DocumentParseError,
    FileTooLargeError,
    UnsupportedMediaTypeError,
)
from snail.extraction import DEFAULT_SCHEMA
from snail.parsers import SourceBlob
from snail.storage.artifacts import LocalArtifactStore
from snail.verification import verify_evidence


def test_ingest_validates_and_stores_pdf(tmp_path: Path) -> None:
    pdf_path = write_pdf(
        tmp_path / "spec.pdf", [[(72, 720, "Document ID: SPC-2026-101")]]
    )
    store = LocalArtifactStore(tmp_path / "blobs")

    source = ingest_document(pdf_path, store, max_upload_bytes=1_000_000)

    assert source.filename == "spec.pdf"
    assert source.media_type == "application/pdf"
    assert source.size_bytes == pdf_path.stat().st_size
    assert source.path == store.path_for(source.sha256)
    assert source.path.read_bytes() == pdf_path.read_bytes()


def test_ingest_fails_explicitly_on_bad_inputs(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")

    with pytest.raises(FileNotFoundError):
        ingest_document(tmp_path / "missing.pdf", store, max_upload_bytes=1_000)

    text_path = tmp_path / "notes.txt"
    text_path.write_text("synthetic notes", encoding="utf-8")
    with pytest.raises(UnsupportedMediaTypeError):
        ingest_document(text_path, store, max_upload_bytes=1_000)

    empty_path = tmp_path / "empty.pdf"
    empty_path.write_bytes(b"")
    with pytest.raises(DocumentParseError):
        ingest_document(empty_path, store, max_upload_bytes=1_000)

    large_path = write_pdf(
        tmp_path / "large.pdf", [[(72, 720, "Document ID: SPC-2026-101")]]
    )
    with pytest.raises(FileTooLargeError):
        ingest_document(large_path, store, max_upload_bytes=10)


def test_process_pdf_runs_full_pipeline_with_evidence(tmp_path: Path) -> None:
    pdf_path = write_pdf(
        tmp_path / "spec.pdf",
        [
            [
                (72, 720, "Document ID: SPC-2026-101"),
                (72, 700, "Title: Thermal Control Specification"),
                (72, 680, "Revision: 1.0"),
                (72, 660, "Issue date: 2026-01-15"),
            ]
        ],
    )
    store = LocalArtifactStore(tmp_path / "blobs")

    outcome = process_pdf(pdf_path, blob_store=store, max_upload_bytes=1_000_000)

    assert outcome.run.status == "succeeded"
    assert [stage.name for stage in outcome.run.stages] == [
        "parse",
        "layout",
        "extract",
        "review",
    ]
    assert all(stage.status == "succeeded" for stage in outcome.run.stages)
    parse_stage = outcome.run.stages[0]
    assert parse_stage.engine == "parser-router"
    assert parse_stage.details["routing"]["fallback_count"] == 0
    document = outcome.context.document
    assert document.page_count == 1
    fields = outcome.context.extracted_fields
    assert {field.name for field in fields} == {
        "reference",
        "title",
        "revision",
        "issue_date",
    }
    assert all(field.status == "proposed" for field in fields)
    assert all(field.value is not None for field in fields)
    assert all(not verify_evidence(document, field) for field in fields)
    assert any(field.value == "SPC-2026-101" for field in fields)


def test_execute_unsupported_media_type_and_custom_schema(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    path = tmp_path / "spec.txt"
    path.write_text("plain text", encoding="utf-8")
    source = SourceBlob(
        path=path,
        sha256="f" * 64,
        filename=path.name,
        media_type="text/plain",
        size_bytes=path.stat().st_size,
    )

    with pytest.raises(UnsupportedMediaTypeError):
        execute_document(source)

    pdf_path = write_pdf(
        tmp_path / "spec.pdf", [[(72, 720, "Document ID: SPC-2026-101")]]
    )
    pdf_source = ingest_document(pdf_path, store, max_upload_bytes=1_000_000)
    schema = {
        "type": "object",
        "required": ["reference", "missing"],
        "properties": {
            "reference": {
                "x-snail-extract": {
                    "strategy": "regex",
                    "pattern": r"Document ID:\s*(?P<value>[A-Z0-9-]+)",
                }
            },
            "missing": {
                "x-snail-extract": {
                    "strategy": "regex",
                    "pattern": r"Absent:\s*(?P<value>\S+)",
                }
            },
        },
    }

    outcome = execute_document(pdf_source, schema=schema)

    assert [field.name for field in outcome.context.extracted_fields] == [
        "reference",
        "missing",
    ]
    reference, missing = outcome.context.extracted_fields
    assert reference.value == "SPC-2026-101"
    assert reference.status == "proposed"
    assert missing.value is None
    assert missing.status == "needs_review"


def test_write_export_is_schema_shaped_valid_json(tmp_path: Path) -> None:
    pdf_path = write_pdf(
        tmp_path / "spec.pdf",
        [
            [
                (72, 720, "Document ID: SPC-2026-101"),
                (72, 700, "Title: Thermal Control Specification"),
                (72, 680, "Revision: 1.0"),
                (72, 660, "Issue date: 2026-01-15"),
            ]
        ],
    )
    outcome = process_pdf(
        pdf_path,
        blob_store=LocalArtifactStore(tmp_path / "blobs"),
        max_upload_bytes=1_000_000,
        schema=DEFAULT_SCHEMA,
    )
    out_path = tmp_path / "out" / "result.json"

    write_export(out_path, outcome)

    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert set(payload) == {"document", "fields", "review_items", "run"}
    assert payload["document"]["filename"] == "spec.pdf"
    assert len(payload["document"]["pages"][0]["blocks"]) >= 4
    assert payload["run"]["status"] == "succeeded"
    assert [stage["name"] for stage in payload["run"]["stages"]] == [
        "parse",
        "layout",
        "extract",
        "review",
    ]
    assert payload["run"]["stages"][0]["engine"] == "parser-router"
    assert [field["name"] for field in payload["fields"]] == [
        "reference",
        "title",
        "revision",
        "issue_date",
    ]
    assert all(field["evidence"] for field in payload["fields"])
