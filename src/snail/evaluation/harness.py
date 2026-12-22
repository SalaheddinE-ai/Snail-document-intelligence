"""Run the built-in golden corpus through the real M1 pipeline."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from snail.application import process_pdf
from snail.evaluation.corpus import GoldenDocument, write_corpus
from snail.evaluation.metrics import (
    DocumentPrediction,
    EvaluationReport,
    evaluate_predictions,
)
from snail.extraction import load_schema
from snail.storage.artifacts import LocalArtifactStore

_MAX_EVAL_FILE_BYTES = 50 * 1024 * 1024


def run_evaluation(schema: dict[str, Any] | None = None) -> EvaluationReport:
    """Generate the synthetic corpus, run the pipeline, and compute metrics."""

    active_schema = schema if schema is not None else load_schema(None)
    with tempfile.TemporaryDirectory(prefix="snail-eval-") as temp_dir:
        root = Path(temp_dir)
        blob_store = LocalArtifactStore(root / "blobs")
        cases: list[tuple[GoldenDocument, DocumentPrediction]] = []
        for golden, pdf_path in write_corpus(root / "corpus"):
            outcome = process_pdf(
                pdf_path,
                blob_store=blob_store,
                max_upload_bytes=_MAX_EVAL_FILE_BYTES,
                schema=active_schema,
            )
            if outcome.run.status != "succeeded":
                raise RuntimeError(
                    f"Evaluation pipeline failed for {golden.id}: {outcome.run}"
                )
            cases.append(
                (
                    golden,
                    DocumentPrediction(
                        document=outcome.context.document,
                        fields=list(outcome.context.extracted_fields),
                    ),
                )
            )
        return evaluate_predictions(cases)
