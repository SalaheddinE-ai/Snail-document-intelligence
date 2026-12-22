"""Built-in evaluation corpus, metrics, benchmark, and harness."""

from snail.evaluation.benchmark import (
    BenchmarkReport,
    EngineInfo,
    LatencyStats,
    QualityMetrics,
    ScenarioResult,
    render_markdown,
    run_benchmark,
    write_report,
)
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
    "BenchmarkReport",
    "DocumentPrediction",
    "EngineInfo",
    "EvaluationReport",
    "GoldenDocument",
    "GoldenField",
    "GoldenPage",
    "LatencyStats",
    "QualityMetrics",
    "ScenarioResult",
    "TextItem",
    "evaluate_predictions",
    "render_markdown",
    "run_benchmark",
    "run_evaluation",
    "write_corpus",
    "write_report",
    "write_simple_pdf",
]
