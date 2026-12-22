"""Parser benchmark harness over the synthetic golden corpus (SNL-206).

The benchmark compares parser scenarios on quality, latency, memory, and
license metadata:

- digital corpus with the direct ``pypdfium2`` parser;
- digital corpus through the default ``ParserRouter``;
- scanned (rasterized synthetic) corpus with direct local OCR;
- scanned corpus through the default ``ParserRouter`` (digital -> OCR).

The scanned fixtures are generated on the fly from the synthetic golden PDFs,
so no binary documents are committed. Reports record the environment so that
results are interpreted as relative measurements on synthetic fixtures, not as
claims about real-world document accuracy.
"""

from __future__ import annotations

import json
import math
import platform
import statistics
import tempfile
import tracemalloc
import zlib
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from typing import Any

import pypdfium2 as pdfium

from snail import __version__
from snail.application import process_pdf
from snail.errors import OcrUnavailableError, SnailError
from snail.evaluation.corpus import GOLDEN_DOCUMENTS, GoldenDocument, write_simple_pdf
from snail.evaluation.metrics import (
    DocumentPrediction,
    EvaluationReport,
    evaluate_predictions,
)
from snail.extraction import load_schema
from snail.parsers import (
    DocumentParser,
    ParserRouter,
    Pypdfium2Parser,
    RapidOcrParser,
)
from snail.storage.artifacts import LocalArtifactStore

_MAX_FILE_BYTES = 50 * 1024 * 1024
_RASTER_SCALE = 2.0

_ENGINE_LICENSES: dict[tuple[str, str], tuple[str, str]] = {
    ("pypdfium2:text", "digital"): (
        "pypdfium2",
        "BSD-3-Clause / Apache-2.0 (PDFium BSD-3-Clause)",
    ),
    ("rapidocr:ocr", "ocr"): (
        "rapidocr-onnxruntime",
        "Apache-2.0 (bundled PP-OCR models Apache-2.0)",
    ),
}


@dataclass(frozen=True, slots=True)
class EngineInfo:
    """Engine identity and license metadata captured in the report."""

    name: str
    strategy: str
    version: str
    license: str


@dataclass(frozen=True, slots=True)
class QualityMetrics:
    """Aggregate field and evidence metrics for one benchmark scenario."""

    documents: int
    expected_fields: int
    predicted_fields: int
    correct_fields: int
    evidence_correct_fields: int
    unverified_proposed_fields: int
    field_precision: float
    field_recall: float
    field_f1: float
    evidence_accuracy: float
    unverified_proposed_rate: float

    @classmethod
    def from_report(cls, report: EvaluationReport) -> QualityMetrics:
        return cls(
            documents=report.documents,
            expected_fields=report.expected_fields,
            predicted_fields=report.predicted_fields,
            correct_fields=report.correct_fields,
            evidence_correct_fields=report.evidence_correct_fields,
            unverified_proposed_fields=report.unverified_proposed_fields,
            field_precision=report.field_precision,
            field_recall=report.field_recall,
            field_f1=report.field_f1,
            evidence_accuracy=report.evidence_accuracy,
            unverified_proposed_rate=report.unverified_proposed_rate,
        )


@dataclass(frozen=True, slots=True)
class LatencyStats:
    """Parse-stage and full-pipeline latency statistics in milliseconds."""

    parse_total_ms: float
    parse_mean_ms: float
    parse_p95_ms: float
    pipeline_total_ms: float
    pipeline_mean_ms: float


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    """Measured result for one parser scenario on the golden corpus."""

    id: str
    corpus: str
    parser: str
    routing: bool
    engines: list[EngineInfo]
    quality: QualityMetrics
    latency: LatencyStats
    peak_memory_mb: float
    documents_succeeded: int
    documents_failed: int
    fallbacks: int
    failures: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class BenchmarkReport:
    """Full benchmark report with environment and corpus metadata."""

    generated_at: str
    snail_version: str
    environment: dict[str, str]
    corpus: dict[str, Any]
    scenarios: list[ScenarioResult]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class _ScenarioSpec:
    id: str
    corpus: str
    parser: str
    routing: bool
    engine_keys: tuple[tuple[str, str], ...]


_DEFAULT_DIGITAL_SCENARIOS: tuple[_ScenarioSpec, ...] = (
    _ScenarioSpec(
        id="digital:pypdfium2",
        corpus="digital",
        parser="pypdfium2:text",
        routing=False,
        engine_keys=(("pypdfium2:text", "digital"),),
    ),
    _ScenarioSpec(
        id="digital:parser-router",
        corpus="digital",
        parser="parser-router",
        routing=True,
        engine_keys=(
            ("pypdfium2:text", "digital"),
            ("rapidocr:ocr", "ocr"),
        ),
    ),
)

_DEFAULT_SCANNED_SCENARIOS: tuple[_ScenarioSpec, ...] = (
    _ScenarioSpec(
        id="scanned:rapidocr",
        corpus="scanned",
        parser="rapidocr:ocr",
        routing=False,
        engine_keys=(("rapidocr:ocr", "ocr"),),
    ),
    _ScenarioSpec(
        id="scanned:parser-router",
        corpus="scanned",
        parser="parser-router",
        routing=True,
        engine_keys=(
            ("pypdfium2:text", "digital"),
            ("rapidocr:ocr", "ocr"),
        ),
    ),
)


def _package_version(distribution: str) -> str:
    try:
        return version(distribution)
    except PackageNotFoundError:
        return "not installed"


def _engine_info(engine_name: str, strategy: str) -> EngineInfo:
    key = (engine_name, strategy)
    if key not in _ENGINE_LICENSES:
        raise ValueError(f"Unknown benchmark engine {engine_name!r} ({strategy!r})")
    distribution, license_name = _ENGINE_LICENSES[key]
    return EngineInfo(
        name=engine_name,
        strategy=strategy,
        version=_package_version(distribution),
        license=license_name,
    )


def _engine_infos(spec: _ScenarioSpec) -> list[EngineInfo]:
    return [_engine_info(name, strategy) for name, strategy in spec.engine_keys]


def _make_parser(spec: _ScenarioSpec) -> DocumentParser:
    if spec.parser == "pypdfium2:text":
        return Pypdfium2Parser()
    if spec.parser == "rapidocr:ocr":
        return RapidOcrParser()
    if spec.parser == "parser-router":
        return ParserRouter()
    raise ValueError(f"Unknown benchmark parser {spec.parser!r}")


def _ensure_scanned_support() -> None:
    try:
        import PIL  # noqa: F401
    except ImportError as exc:
        raise OcrUnavailableError(
            "Benchmarking scanned fixtures requires Pillow; install the "
            "'ocr' extra (for example: pip install -e '.[ocr]')"
        ) from exc
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError as exc:
        raise OcrUnavailableError(
            "Benchmarking scanned fixtures requires OCR dependencies; install "
            "the 'ocr' extra (for example: pip install -e '.[ocr]')"
        ) from exc


def _write_raster_pdf(source_pdf: Path, target_pdf: Path) -> None:
    """Rasterize each page of ``source_pdf`` into an image-only PDF.

    The embedded image is rendered at ``_RASTER_SCALE`` and stretched back over
    the original page box, so a later OCR render at scale 2.0 sees the native
    raster resolution. The resulting PDF has no text operators and exercises
    the router's OCR fallback path.
    """

    pages_data: list[tuple[bytes, int, int, float, float]] = []
    source = pdfium.PdfDocument(str(source_pdf))
    try:
        for index in range(len(source)):
            page = source[index]
            try:
                width, height = (float(value) for value in page.get_size())
                bitmap = page.render(scale=_RASTER_SCALE)
                try:
                    image = bitmap.to_pil().convert("RGB")
                finally:
                    bitmap.close()
            finally:
                page.close()
            try:
                pixel_width, pixel_height = image.size
                compressed = zlib.compress(image.tobytes())
            finally:
                image.close()
            pages_data.append((compressed, pixel_width, pixel_height, width, height))
    finally:
        source.close()

    if not pages_data:
        raise ValueError(f"Source PDF {source_pdf} has no pages")

    page_count = len(pages_data)
    kids = " ".join(f"{3 + 3 * index} 0 R" for index in range(page_count))
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode("ascii"),
    }
    for index, (compressed, pixel_width, pixel_height, width, height) in enumerate(
        pages_data
    ):
        page_id = 3 + 3 * index
        image_id = page_id + 1
        content_id = page_id + 2
        content = f"q {width:g} 0 0 {height:g} 0 0 cm /Im1 Do Q".encode("ascii")
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:g} {height:g}] "
            f"/Resources << /XObject << /Im1 {image_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects[image_id] = (
            f"<< /Type /XObject /Subtype /Image /Width {pixel_width} "
            f"/Height {pixel_height} /ColorSpace /DeviceRGB /BitsPerComponent 8 "
            f"/Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
        ).encode("ascii") + compressed + b"\nendstream"
        objects[content_id] = (
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
            + content
            + b"\nendstream"
        )

    max_object_id = 2 + 3 * page_count
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0] * (max_object_id + 1)
    for object_id in range(1, max_object_id + 1):
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {max_object_id + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for object_id in range(1, max_object_id + 1):
        output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {max_object_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )

    target_pdf.parent.mkdir(parents=True, exist_ok=True)
    target_pdf.write_bytes(bytes(output))


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[min(index, len(ordered) - 1)]


def _round(value: float, digits: int = 3) -> float:
    return round(value, digits)


def _latency_stats(parse_ms: Sequence[float], pipeline_ms: Sequence[float]) -> LatencyStats:
    return LatencyStats(
        parse_total_ms=_round(sum(parse_ms)),
        parse_mean_ms=_round(statistics.fmean(parse_ms)) if parse_ms else 0.0,
        parse_p95_ms=_round(_percentile(parse_ms, 0.95)),
        pipeline_total_ms=_round(sum(pipeline_ms)),
        pipeline_mean_ms=_round(statistics.fmean(pipeline_ms)) if pipeline_ms else 0.0,
    )


def _empty_quality() -> QualityMetrics:
    report = EvaluationReport(
        documents=0,
        expected_fields=0,
        predicted_fields=0,
        correct_fields=0,
        evidence_correct_fields=0,
        unverified_proposed_fields=0,
        field_precision=0.0,
        field_recall=0.0,
        field_f1=0.0,
        evidence_accuracy=0.0,
        unverified_proposed_rate=0.0,
    )
    return QualityMetrics.from_report(report)


def _run_scenario(
    spec: _ScenarioSpec,
    *,
    documents: Sequence[GoldenDocument],
    pdf_paths: dict[str, Path],
    blob_root: Path,
    schema: dict[str, Any],
) -> ScenarioResult:
    parser = _make_parser(spec)
    blob_store = LocalArtifactStore(blob_root / spec.id.replace(":", "-"))
    predictions: list[tuple[GoldenDocument, DocumentPrediction]] = []
    parse_ms: list[float] = []
    pipeline_ms: list[float] = []
    peak_bytes = 0
    fallbacks = 0
    failures: list[dict[str, str]] = []

    for golden in documents:
        pdf_path = pdf_paths[golden.id]
        error: SnailError | OSError | None = None
        outcome = None
        tracemalloc.start()
        started = perf_counter()
        try:
            outcome = process_pdf(
                pdf_path,
                blob_store=blob_store,
                max_upload_bytes=_MAX_FILE_BYTES,
                parser=parser,
                schema=schema,
            )
        except (SnailError, OSError) as exc:
            error = exc
        finally:
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            pipeline_ms.append((perf_counter() - started) * 1000)
            peak_bytes = max(peak_bytes, peak)
        if error is not None:
            failures.append(
                {
                    "document_id": golden.id,
                    "error": f"{type(error).__name__}: {error}",
                }
            )
            continue
        if outcome is None:  # pragma: no cover - defensive guard
            raise RuntimeError("process_pdf returned no outcome")

        if outcome.run.status != "succeeded":
            failed_stage = next(
                (stage for stage in outcome.run.stages if stage.status == "failed"),
                None,
            )
            failures.append(
                {
                    "document_id": golden.id,
                    "error": (
                        failed_stage.error
                        if failed_stage is not None and failed_stage.error
                        else "pipeline failed"
                    ),
                }
            )
            continue

        parse_stage = next(
            (stage for stage in outcome.run.stages if stage.name == "parse"),
            None,
        )
        if parse_stage is not None:
            parse_ms.append(parse_stage.duration_ms)
            routing = parse_stage.details.get("routing")
            if isinstance(routing, dict):
                raw_fallbacks = routing.get("fallback_count", 0)
                if isinstance(raw_fallbacks, int):
                    fallbacks += raw_fallbacks
        predictions.append(
            (
                golden,
                DocumentPrediction(
                    document=outcome.context.document,
                    fields=list(outcome.context.extracted_fields),
                ),
            )
        )

    quality = (
        QualityMetrics.from_report(evaluate_predictions(predictions))
        if predictions
        else _empty_quality()
    )
    return ScenarioResult(
        id=spec.id,
        corpus=spec.corpus,
        parser=spec.parser,
        routing=spec.routing,
        engines=_engine_infos(spec),
        quality=quality,
        latency=_latency_stats(parse_ms, pipeline_ms),
        peak_memory_mb=_round(peak_bytes / (1024 * 1024)),
        documents_succeeded=len(predictions),
        documents_failed=len(failures),
        fallbacks=fallbacks,
        failures=failures,
    )


def run_benchmark(
    *,
    include_scanned: bool = True,
    documents: Sequence[GoldenDocument] | None = None,
    schema: dict[str, Any] | None = None,
) -> BenchmarkReport:
    """Run parser benchmark scenarios on the synthetic golden corpus.

    ``include_scanned`` adds rasterized synthetic fixtures and the optional
    local OCR scenarios. Supplying ``documents`` is useful for smoke tests.
    """

    selected_documents = tuple(documents) if documents is not None else GOLDEN_DOCUMENTS
    if not selected_documents:
        raise ValueError("Benchmark requires at least one golden document")
    active_schema = schema if schema is not None else load_schema(None)
    scenario_specs: tuple[_ScenarioSpec, ...] = (
        _DEFAULT_DIGITAL_SCENARIOS
        + (_DEFAULT_SCANNED_SCENARIOS if include_scanned else ())
    )
    if include_scanned:
        _ensure_scanned_support()

    with tempfile.TemporaryDirectory(prefix="snail-benchmark-") as temp_dir:
        root = Path(temp_dir)
        digital_paths: dict[str, Path] = {}
        for golden in selected_documents:
            pdf_path = root / "digital" / golden.filename
            write_simple_pdf(
                pdf_path,
                [page.lines for page in golden.pages],
            )
            digital_paths[golden.id] = pdf_path

        scanned_paths: dict[str, Path] = {}
        if include_scanned:
            for golden in selected_documents:
                scanned_path = root / "scanned" / golden.filename
                _write_raster_pdf(digital_paths[golden.id], scanned_path)
                scanned_paths[golden.id] = scanned_path

        scenario_results: list[ScenarioResult] = []
        for spec in scenario_specs:
            paths = scanned_paths if spec.corpus == "scanned" else digital_paths
            scenario_results.append(
                _run_scenario(
                    spec,
                    documents=selected_documents,
                    pdf_paths=paths,
                    blob_root=root / "blobs",
                    schema=active_schema,
                )
            )

    corpus_summary = {
        "name": "synthetic-golden-v0",
        "kind": "synthetic",
        "documents": len(selected_documents),
        "pages": sum(len(document.pages) for document in selected_documents),
        "expected_fields": sum(len(document.fields) for document in selected_documents),
        "scanned_derived": include_scanned,
    }
    environment = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor() or "unknown",
        "machine": platform.machine(),
    }
    return BenchmarkReport(
        generated_at=datetime.now(UTC).isoformat(),
        snail_version=__version__,
        environment=environment,
        corpus=corpus_summary,
        scenarios=scenario_results,
    )


def render_markdown(report: BenchmarkReport) -> str:
    """Render a benchmark report as a Markdown document."""

    lines = [
        "# Snail parser benchmark",
        "",
        f"- Generated: `{report.generated_at}`",
        f"- Snail version: `{report.snail_version}`",
        f"- Python: `{report.environment['python']}`",
        f"- Platform: `{report.environment['platform']}`",
        f"- Processor: {report.environment['processor']}",
        f"- Corpus: `{report.corpus['name']}` "
        f"({report.corpus['documents']} documents, {report.corpus['pages']} pages, "
        f"{report.corpus['expected_fields']} expected fields; synthetic fixtures only)",
        "",
        "## Scenario results",
        "",
        "| Scenario | Corpus | Parser | Field P | Field R | Field F1 | Evidence acc. "
        "| Unverified proposed | Fallbacks | Parse mean ms | Pipeline mean ms | Peak MB "
        "| Failed docs |",
        "|:--|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for scenario in report.scenarios:
        quality = scenario.quality
        latency = scenario.latency
        lines.append(
            "| "
            + " | ".join(
                [
                    scenario.id,
                    scenario.corpus,
                    scenario.parser,
                    f"{quality.field_precision:.3f}",
                    f"{quality.field_recall:.3f}",
                    f"{quality.field_f1:.3f}",
                    f"{quality.evidence_accuracy:.3f}",
                    f"{quality.unverified_proposed_rate:.3f}",
                    str(scenario.fallbacks),
                    f"{latency.parse_mean_ms:.1f}",
                    f"{latency.pipeline_mean_ms:.1f}",
                    f"{scenario.peak_memory_mb:.1f}",
                    str(scenario.documents_failed),
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Engines and licenses",
            "",
            "| Engine | Strategy | Version | License |",
            "|:--|:--|:--|:--|",
        ]
    )
    seen: set[str] = set()
    for scenario in report.scenarios:
        for engine in scenario.engines:
            if engine.name in seen:
                continue
            seen.add(engine.name)
            lines.append(
                f"| {engine.name} | {engine.strategy} | {engine.version} | "
                f"{engine.license} |"
            )

    failed = [
        (scenario.id, failure)
        for scenario in report.scenarios
        for failure in scenario.failures
    ]
    if failed:
        lines.extend(["", "## Failures", ""])
        for scenario_id, failure in failed:
            lines.append(
                f"- `{scenario_id}` / `{failure['document_id']}`: {failure['error']}"
            )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Quality metrics are computed against the synthetic golden corpus "
            "and are not a claim about real-world document accuracy.",
            "- Scanned fixtures are rasterized from the synthetic digital PDFs "
            "at scale 2.0; OCR language metadata is reported as `auto`.",
            "- Latency is wall-clock time with `tracemalloc` enabled for peak "
            "memory capture, so absolute numbers are indicative and most useful "
            "for relative comparison in the same environment.",
            "- Peak memory is the maximum Python traced allocation during one "
            "document run.",
            "",
        ]
    )
    return "\n".join(lines)


def write_report(report: BenchmarkReport, path: Path) -> None:
    """Write ``report`` as JSON to ``path``."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
