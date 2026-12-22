"""Golden corpus and evaluation harness tests (SNL-107)."""

from __future__ import annotations

from pathlib import Path

from snail.evaluation import GOLDEN_DOCUMENTS, run_evaluation, write_corpus


def test_corpus_has_ten_synthetic_documents() -> None:
    assert len(GOLDEN_DOCUMENTS) == 10
    filenames = [document.filename for document in GOLDEN_DOCUMENTS]
    assert len(set(filenames)) == 10
    for document in GOLDEN_DOCUMENTS:
        assert document.filename.endswith(".pdf")
        assert {field.name for field in document.fields} == {
            "reference",
            "title",
            "revision",
            "issue_date",
        }


def test_write_corpus_creates_valid_pdf_files(tmp_path: Path) -> None:
    written = write_corpus(tmp_path / "corpus")

    assert len(written) == 10
    for golden, path in written:
        assert path.is_file()
        assert path.name == golden.filename
        assert path.read_bytes().startswith(b"%PDF-")


def test_evaluation_reports_full_quality_on_corpus() -> None:
    report = run_evaluation()

    assert report.documents == 10
    assert report.expected_fields == 40
    assert report.predicted_fields == 40
    assert report.correct_fields == 40
    assert report.evidence_correct_fields == 40
    assert report.unverified_proposed_fields == 0
    assert report.field_precision == 1.0
    assert report.field_recall == 1.0
    assert report.field_f1 == 1.0
    assert report.evidence_accuracy == 1.0
    assert report.unverified_proposed_rate == 0.0
    assert len(report.per_document) == 10
    assert all(item["correct_fields"] == 4 for item in report.per_document)
    payload = report.to_dict()
    assert payload["documents"] == 10
    assert payload["per_document"][0]["document_id"] == "snail-001"
