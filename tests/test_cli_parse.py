"""CLI parse and evaluate integration tests (SNL-106)."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import write_pdf
from typer.testing import CliRunner

from snail.cli import app
from snail.storage.repository import SnailRepository

runner = CliRunner()


def _write_spec(tmp_path: Path) -> Path:
    return write_pdf(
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


def test_parse_writes_json_export_and_persists_run(tmp_path: Path) -> None:
    pdf_path = _write_spec(tmp_path)
    data_dir = tmp_path / "data"
    out_path = tmp_path / "out" / "result.json"

    result = runner.invoke(
        app,
        [
            "parse",
            str(pdf_path),
            "--out",
            str(out_path),
            "--data-dir",
            str(data_dir),
        ],
    )

    assert result.exit_code == 0, result.output
    summary = json.loads(result.stdout)
    assert summary["status"] == "succeeded"
    assert summary["fields"] == 4
    assert summary["needs_review"] == 0
    assert summary["output"] == str(out_path)

    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["run"]["status"] == "succeeded"
    assert [stage["name"] for stage in payload["run"]["stages"]] == [
        "parse",
        "layout",
        "extract",
        "review",
    ]
    assert payload["run"]["stages"][0]["engine"] == "parser-router"
    assert payload["run"]["stages"][0]["details"]["routing"]["fallback_count"] == 0
    fields = {field["name"]: field for field in payload["fields"]}
    assert fields["reference"]["value"] == "SPC-2026-101"
    assert fields["reference"]["status"] == "proposed"
    assert fields["reference"]["evidence"][0]["quote"] == "SPC-2026-101"
    assert payload["document"]["id"] == summary["document_id"]
    assert (data_dir / "blobs").is_dir()
    assert (data_dir / "snail.sqlite3").is_file()

    repository = SnailRepository(data_dir / "snail.sqlite3")
    try:
        stored_document = repository.get_document(summary["document_id"])
        stored_run = repository.get_run(summary["run_id"])
        stored_fields = repository.get_fields(summary["run_id"])
    finally:
        repository.close()
    assert stored_document is not None
    assert stored_document.filename == "spec.pdf"
    assert stored_run is not None
    assert stored_run.status == "succeeded"
    assert len(stored_fields) == 4


def test_parse_honors_schema_flag_and_reports_missing_fields(tmp_path: Path) -> None:
    pdf_path = _write_spec(tmp_path)
    schema_path = tmp_path / "schema.json"
    schema_path.write_text(
        json.dumps(
            {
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
                            "pattern": r"Missing:\s*(?P<value>\S+)",
                        }
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    out_path = tmp_path / "result.json"

    result = runner.invoke(
        app,
        [
            "parse",
            str(pdf_path),
            "--out",
            str(out_path),
            "--schema",
            str(schema_path),
            "--data-dir",
            str(tmp_path / "data"),
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    fields = {field["name"]: field for field in payload["fields"]}
    assert fields["reference"]["value"] == "SPC-2026-101"
    assert fields["missing"]["value"] is None
    assert fields["missing"]["status"] == "needs_review"
    assert fields["missing"]["evidence"] == []
    assert json.loads(result.stdout)["needs_review"] == 1


def test_parse_reports_errors_without_traceback(tmp_path: Path) -> None:
    out_path = tmp_path / "result.json"

    missing = runner.invoke(app, ["parse", str(tmp_path / "nope.pdf"), "--out", str(out_path)])
    assert missing.exit_code != 0
    assert not out_path.exists()

    text_path = tmp_path / "notes.txt"
    text_path.write_text("not a pdf", encoding="utf-8")
    unsupported = runner.invoke(
        app,
        [
            "parse",
            str(text_path),
            "--out",
            str(out_path),
            "--data-dir",
            str(tmp_path / "data"),
        ],
    )
    assert unsupported.exit_code == 1
    assert "Unsupported" in unsupported.output or "supported" in unsupported.output
    assert not out_path.exists()

    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"not really a pdf")
    corrupt = runner.invoke(
        app,
        [
            "parse",
            str(bad_pdf),
            "--out",
            str(out_path),
            "--data-dir",
            str(tmp_path / "data"),
        ],
    )
    assert corrupt.exit_code == 1
    assert "Error:" in corrupt.output
    assert not out_path.exists()


def test_parse_rejects_invalid_schema(tmp_path: Path) -> None:
    pdf_path = _write_spec(tmp_path)
    schema_path = tmp_path / "schema.json"
    schema_path.write_text("{broken", encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "parse",
            str(pdf_path),
            "--out",
            str(tmp_path / "result.json"),
            "--schema",
            str(schema_path),
            "--data-dir",
            str(tmp_path / "data"),
        ],
    )

    assert result.exit_code == 1
    assert "Error:" in result.output


def test_evaluate_command_outputs_report(tmp_path: Path) -> None:
    out_path = tmp_path / "evaluation.json"

    result = runner.invoke(app, ["evaluate", "--out", str(out_path)])

    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["documents"] == 10
    assert report["field_f1"] == 1.0
    assert report["evidence_accuracy"] == 1.0
    assert json.loads(out_path.read_text(encoding="utf-8")) == report
