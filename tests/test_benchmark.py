"""Parser benchmark report tests (SNL-206)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from snail.cli import app
from snail.evaluation import GOLDEN_DOCUMENTS, render_markdown, run_benchmark, write_report

runner = CliRunner()


def test_digital_benchmark_measures_quality_latency_memory_and_license() -> None:
    report = run_benchmark(include_scanned=False)

    assert report.snail_version
    assert report.generated_at
    assert report.environment["python"]
    assert report.environment["platform"]
    assert report.corpus == {
        "name": "synthetic-golden-v0",
        "kind": "synthetic",
        "documents": 10,
        "pages": 12,
        "expected_fields": 40,
        "scanned_derived": False,
    }
    assert [scenario.id for scenario in report.scenarios] == [
        "digital:pypdfium2",
        "digital:parser-router",
    ]

    for scenario in report.scenarios:
        assert scenario.corpus == "digital"
        assert scenario.documents_succeeded == 10
        assert scenario.documents_failed == 0
        assert scenario.failures == []
        assert scenario.fallbacks == 0
        assert scenario.quality.documents == 10
        assert scenario.quality.expected_fields == 40
        assert scenario.quality.predicted_fields == 40
        assert scenario.quality.correct_fields == 40
        assert scenario.quality.evidence_correct_fields == 40
        assert scenario.quality.unverified_proposed_fields == 0
        assert scenario.quality.field_precision == 1.0
        assert scenario.quality.field_recall == 1.0
        assert scenario.quality.field_f1 == 1.0
        assert scenario.quality.evidence_accuracy == 1.0
        assert scenario.quality.unverified_proposed_rate == 0.0
        assert scenario.latency.parse_total_ms > 0
        assert scenario.latency.parse_mean_ms > 0
        assert scenario.latency.parse_p95_ms > 0
        assert scenario.latency.pipeline_total_ms > 0
        assert scenario.latency.pipeline_mean_ms > 0
        assert scenario.peak_memory_mb > 0
        assert scenario.engines
        assert all(engine.version for engine in scenario.engines)
        assert all(
            "BSD" in engine.license or "Apache" in engine.license
            for engine in scenario.engines
        )

    by_id = {scenario.id: scenario for scenario in report.scenarios}
    assert [engine.name for engine in by_id["digital:pypdfium2"].engines] == [
        "pypdfium2:text"
    ]
    assert [engine.name for engine in by_id["digital:parser-router"].engines] == [
        "pypdfium2:text",
        "rapidocr:ocr",
    ]
    assert by_id["digital:pypdfium2"].routing is False
    assert by_id["digital:parser-router"].routing is True

    payload = json.loads(json.dumps(report.to_dict(), sort_keys=True))
    assert payload["scenarios"][0]["quality"]["field_f1"] == 1.0

    markdown = render_markdown(report)
    assert "# Snail parser benchmark" in markdown
    assert "| digital:pypdfium2 |" in markdown
    assert "| digital:parser-router |" in markdown
    assert "rapidocr:ocr" in markdown
    assert "pypdfium2:text" in markdown
    assert "Apache-2.0" in markdown
    assert "BSD-3-Clause" in markdown
    assert "synthetic fixtures only" in markdown


def test_benchmark_cli_digital_only_writes_json_and_markdown(tmp_path: Path) -> None:
    out_path = tmp_path / "reports" / "benchmark.json"
    markdown_path = tmp_path / "reports" / "benchmark.md"

    result = runner.invoke(
        app,
        [
            "benchmark",
            "--digital-only",
            "--out",
            str(out_path),
            "--markdown",
            str(markdown_path),
        ],
    )

    assert result.exit_code == 0, result.output
    stdout_payload = json.loads(result.stdout)
    assert [item["id"] for item in stdout_payload["scenarios"]] == [
        "digital:pypdfium2",
        "digital:parser-router",
    ]
    assert out_path.is_file()
    file_payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert file_payload["corpus"]["documents"] == 10
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# Snail parser benchmark" in markdown
    assert "digital:parser-router" in markdown


def test_benchmark_rejects_empty_document_list() -> None:
    with pytest.raises(ValueError, match="at least one"):
        run_benchmark(include_scanned=False, documents=[])


def test_write_report_creates_parent_directories(tmp_path: Path) -> None:
    report = run_benchmark(
        include_scanned=False,
        documents=GOLDEN_DOCUMENTS[:1],
    )
    target = tmp_path / "nested" / "report.json"
    write_report(report, target)
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["corpus"]["documents"] == 1
    assert [scenario.id for scenario in report.scenarios] == [
        "digital:pypdfium2",
        "digital:parser-router",
    ]
    assert report.corpus["pages"] == 1
    assert report.corpus["expected_fields"] == 4


def test_scanned_benchmark_routes_rasterized_fixture_to_ocr() -> None:
    pytest.importorskip("PIL.Image")
    pytest.importorskip("rapidocr_onnxruntime")

    report = run_benchmark(
        include_scanned=True,
        documents=GOLDEN_DOCUMENTS[:1],
    )

    assert [scenario.id for scenario in report.scenarios] == [
        "digital:pypdfium2",
        "digital:parser-router",
        "scanned:rapidocr",
        "scanned:parser-router",
    ]
    assert report.corpus["scanned_derived"] is True
    by_id = {scenario.id: scenario for scenario in report.scenarios}

    direct_ocr = by_id["scanned:rapidocr"]
    assert direct_ocr.parser == "rapidocr:ocr"
    assert direct_ocr.documents_succeeded == 1
    assert direct_ocr.documents_failed == 0
    assert direct_ocr.fallbacks == 0
    assert direct_ocr.quality.documents == 1

    routed = by_id["scanned:parser-router"]
    assert routed.parser == "parser-router"
    assert routed.routing is True
    assert routed.documents_succeeded == 1
    assert routed.documents_failed == 0
    assert routed.fallbacks == 1
    assert routed.quality.unverified_proposed_rate == 0.0
    assert routed.engines
    assert {engine.name for engine in routed.engines} == {
        "pypdfium2:text",
        "rapidocr:ocr",
    }
    assert routed.latency.parse_mean_ms > 0
    assert routed.peak_memory_mb > 0
