"""Application services orchestrating ingestion, parsing, extraction, and persistence."""

from __future__ import annotations

import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from snail.config import Settings
from snail.domain.models import PipelineRun, StageRecord, utc_now
from snail.errors import (
    DocumentParseError,
    FileTooLargeError,
    UnsupportedMediaTypeError,
)
from snail.extraction import ExtractionStage, RegexRulesExtractor, load_schema
from snail.layout.ordering import LayoutStage
from snail.parsers import (
    DocumentParser,
    OpenAiVisionModel,
    ParserRouter,
    Pypdfium2Parser,
    RapidOcrParser,
    SourceBlob,
    VisionPageParser,
)
from snail.pipeline import PipelineContext, PipelineRunner, Stage
from snail.review import ReviewStage
from snail.storage.artifacts import LocalArtifactStore

_PDF_MEDIA_TYPE = "application/pdf"


def build_parser(settings: Settings) -> ParserRouter:
    """Digital text, then OCR, then the vision model when one is configured."""

    engines: list[DocumentParser] = [Pypdfium2Parser(), RapidOcrParser()]
    if settings.vlm_url and settings.vlm_model:
        key = settings.vlm_api_key
        engines.append(
            VisionPageParser(
                OpenAiVisionModel(
                    settings.vlm_url,
                    settings.vlm_model,
                    api_key=key.get_secret_value() if key else None,
                    timeout=settings.vlm_timeout_seconds,
                    allow_remote=settings.vlm_allow_remote,
                ),
                page_limit=settings.vlm_max_pages,
            )
        )
    return ParserRouter(engines=engines)


@dataclass(frozen=True)
class ParseOutcome:
    """Result of running the parsing and extraction pipeline on one document."""

    context: PipelineContext
    run: PipelineRun

    def export_payload(self) -> dict[str, Any]:
        """Return the JSON-serializable export payload with full provenance."""

        return {
            "document": self.context.document.model_dump(mode="json"),
            "fields": [
                field.model_dump(mode="json")
                for field in self.context.extracted_fields
            ],
            "review_items": [
                item.model_dump(mode="json") for item in self.context.review_items
            ],
            "run": self.run.model_dump(mode="json"),
        }


def ingest_bytes(
    data: bytes, filename: str, blob_store: LocalArtifactStore, *, max_upload_bytes: int
) -> SourceBlob:
    """Validate, hash, and store the bytes of a PDF."""

    if len(data) > max_upload_bytes:
        raise FileTooLargeError(
            f"Input {filename!r} exceeds the limit of {max_upload_bytes} bytes"
        )
    if not data:
        raise DocumentParseError(f"Input file {filename!r} is empty")
    digest = blob_store.put_bytes(data)
    return SourceBlob(
        path=blob_store.path_for(digest),
        sha256=digest,
        filename=filename,
        media_type=_PDF_MEDIA_TYPE,
        size_bytes=len(data),
    )


def ingest_document(
    source_path: Path,
    blob_store: LocalArtifactStore,
    *,
    max_upload_bytes: int,
) -> SourceBlob:
    """Validate, hash, and store an input PDF in the content-addressed store."""

    path = source_path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Input file does not exist: {path}")
    size = path.stat().st_size
    if size > max_upload_bytes:
        raise FileTooLargeError(
            f"Input {path.name!r} is {size} bytes, exceeding the limit of "
            f"{max_upload_bytes} bytes"
        )
    if size == 0:
        raise DocumentParseError(f"Input file {path.name!r} is empty")

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    media_type = media_type.split(";", 1)[0].strip().lower()
    if media_type != _PDF_MEDIA_TYPE:
        raise UnsupportedMediaTypeError(
            f"Only PDF input is supported in this milestone (got {media_type!r} "
            f"for {path.name!r})"
        )

    return ingest_bytes(
        path.read_bytes(), path.name, blob_store, max_upload_bytes=max_upload_bytes
    )


def execute_document(
    source: SourceBlob,
    *,
    parser: DocumentParser | None = None,
    schema: dict[str, Any] | None = None,
) -> ParseOutcome:
    """Parse a stored source and run layout and extraction stages."""

    active_parser = parser or ParserRouter()
    if not active_parser.supports(source.media_type):
        raise UnsupportedMediaTypeError(
            f"Parser {active_parser.name!r} does not support {source.media_type!r}"
        )
    active_schema = schema if schema is not None else load_schema(None)

    parse_started_at = utc_now()
    parse_clock = perf_counter()
    document = active_parser.parse(source)
    parse_finished_at = utc_now()
    parse_stage = StageRecord(
        name="parse",
        status="succeeded",
        engine=active_parser.name,
        started_at=parse_started_at,
        finished_at=parse_finished_at,
        duration_ms=(perf_counter() - parse_clock) * 1000,
        details={
            "parser": active_parser.name,
            "routing": document.metadata.get("routing", {}),
        },
    )

    stages: list[Stage] = [
        LayoutStage(),
        ExtractionStage(RegexRulesExtractor(), active_schema),
        ReviewStage(),
    ]
    context, run = PipelineRunner(stages).run(
        PipelineContext(document=document, metadata={"schema": active_schema})
    )
    run = run.model_copy(
        update={
            "stages": [parse_stage, *run.stages],
            "started_at": parse_started_at,
        }
    )
    return ParseOutcome(context=context, run=run)


def process_pdf(
    pdf_path: Path,
    *,
    blob_store: LocalArtifactStore,
    max_upload_bytes: int,
    parser: DocumentParser | None = None,
    schema: dict[str, Any] | None = None,
) -> ParseOutcome:
    """Ingest and process a PDF file through the full pipeline."""

    source = ingest_document(
        pdf_path,
        blob_store,
        max_upload_bytes=max_upload_bytes,
    )
    return execute_document(source, parser=parser, schema=schema)


def write_export(output_path: Path, outcome: ParseOutcome) -> None:
    """Write the export payload as pretty-printed UTF-8 JSON."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        outcome.export_payload(),
        indent=2,
        ensure_ascii=False,
        sort_keys=True,
    )
    output_path.write_text(payload + "\n", encoding="utf-8")
