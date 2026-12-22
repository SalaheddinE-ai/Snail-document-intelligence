"""Evaluation metrics for field extraction and evidence quality."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from snail.domain.models import Document, ExtractedField
from snail.evaluation.corpus import GoldenDocument
from snail.verification.evidence import verify_evidence


@dataclass(frozen=True, slots=True)
class DocumentPrediction:
    """Pipeline output for one evaluated document."""

    document: Document
    fields: list[ExtractedField]


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """Aggregate metrics for the golden corpus."""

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
    per_document: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary."""

        return asdict(self)


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator > 0 else 0.0


def evaluate_predictions(
    cases: Sequence[tuple[GoldenDocument, DocumentPrediction]],
) -> EvaluationReport:
    """Compute field and evidence metrics over golden/prediction pairs."""

    expected_total = 0
    predicted_total = 0
    correct_total = 0
    evidence_correct_total = 0
    unverified_total = 0
    per_document: list[dict[str, Any]] = []

    for golden, prediction in cases:
        fields_by_name = {item.name: item for item in prediction.fields}
        doc_predicted = 0
        doc_unverified = 0
        for item in prediction.fields:
            if item.value is None:
                continue
            doc_predicted += 1
            predicted_total += 1
            if not item.evidence or verify_evidence(prediction.document, item):
                doc_unverified += 1
                unverified_total += 1

        doc_correct = 0
        doc_evidence_correct = 0
        for expected in golden.fields:
            expected_total += 1
            field = fields_by_name.get(expected.name)
            if field is None or field.value != expected.value:
                continue
            doc_correct += 1
            correct_total += 1
            if (
                not verify_evidence(prediction.document, field)
                and any(
                    span.page_number == expected.page_number
                    and span.quote == expected.quote
                    for span in field.evidence
                )
            ):
                doc_evidence_correct += 1
                evidence_correct_total += 1

        per_document.append(
            {
                "document_id": golden.id,
                "expected_fields": len(golden.fields),
                "predicted_fields": doc_predicted,
                "correct_fields": doc_correct,
                "evidence_correct_fields": doc_evidence_correct,
                "unverified_proposed_fields": doc_unverified,
            }
        )

    precision = _ratio(correct_total, predicted_total)
    recall = _ratio(correct_total, expected_total)
    f1 = _ratio(2 * precision * recall, precision + recall)
    return EvaluationReport(
        documents=len(cases),
        expected_fields=expected_total,
        predicted_fields=predicted_total,
        correct_fields=correct_total,
        evidence_correct_fields=evidence_correct_total,
        unverified_proposed_fields=unverified_total,
        field_precision=precision,
        field_recall=recall,
        field_f1=f1,
        evidence_accuracy=_ratio(evidence_correct_total, expected_total),
        unverified_proposed_rate=_ratio(unverified_total, predicted_total),
        per_document=per_document,
    )
