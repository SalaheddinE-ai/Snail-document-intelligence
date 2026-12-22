"""Built-in evaluation corpus, metrics, and harness."""

from snail.evaluation.corpus import (
    GOLDEN_DOCUMENTS,
    GoldenDocument,
    GoldenField,
    GoldenPage,
    TextItem,
    write_corpus,
    write_simple_pdf,
)
from snail.evaluation.harness import run_evaluation
from snail.evaluation.metrics import (
    DocumentPrediction,
    EvaluationReport,
    evaluate_predictions,
)

__all__ = [
    "GOLDEN_DOCUMENTS",
    "DocumentPrediction",
    "EvaluationReport",
    "GoldenDocument",
    "GoldenField",
    "GoldenPage",
    "TextItem",
    "evaluate_predictions",
    "run_evaluation",
    "write_corpus",
    "write_simple_pdf",
]
