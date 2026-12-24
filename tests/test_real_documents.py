# ruff: noqa: E501
"""What went wrong on realistic documents, one test per defect."""

from __future__ import annotations

import json
from pathlib import Path
from time import perf_counter
from typing import Any

import pytest
from typer.testing import CliRunner

from snail.application import ParseOutcome, process_pdf
from snail.cli import app
from snail.domain.models import BBox, Block, Document, EvidenceSpan, ExtractedField, Page
from snail.errors import OcrUnavailableError, SchemaError
from snail.evaluation.realistic import judge, load_realistic, run_realistic
from snail.extraction import RegexRulesExtractor, load_schema
from snail.extraction.values import read_date
from snail.parsers import ParserRouter, Pypdfium2Parser, RapidOcrParser
from snail.storage.artifacts import LocalArtifactStore
from snail.verification import verify_evidence

DOCUMENTS = {item.id: item for item in load_realistic()}


def document(*lines: tuple[float, float, str], ocr: float | None = None, **metadata: Any) -> Document:
    """One page of lines given as ``(x, y, text)``; a letter is 0.01 wide."""

    blocks = [
        Block(id=f"b{index}", page_number=1, reading_order=index, text=text, confidence=ocr,
              bbox=BBox(x0=x, y0=y, x1=min(1, x + len(text) / 100), y1=y + 0.01))
        for index, (x, y, text) in enumerate(lines)
    ]
    return Document(source_uri="fixture://a.pdf", filename="a.pdf", media_type="application/pdf",
                    sha256="a" * 64, page_count=1, metadata=metadata,
                    pages=[Page(number=1, width=600, height=800, blocks=blocks)])


def extract(doc: Document, schema: dict[str, Any] | None = None) -> dict[str, ExtractedField]:
    fields = RegexRulesExtractor().extract(doc, schema or load_schema(None))
    for field in fields:
        assert verify_evidence(doc, field) == []
    return {field.name: field for field in fields}


def one_rule(rule: dict[str, Any], **spec: Any) -> dict[str, Any]:
    return {"type": "object", "properties": {"x": {**spec, "x-snail-extract": rule}}}


def run(name: str, tmp_path: Path, **options: Any) -> ParseOutcome:
    return process_pdf(DOCUMENTS[name].path, blob_store=LocalArtifactStore(tmp_path / "blobs"),
                       max_upload_bytes=10**8, **options)


# Values on several lines ---------------------------------------------------------------


def test_a_wrapped_title_is_read_whole_with_one_span_per_line() -> None:
    doc = document((0.1, 0.1, "Title: Pump maintenance manual for"), (0.1, 0.112, "high pressure circuits"),
                   (0.1, 0.124, "Revision: 2"))
    title = extract(doc)["title"]
    assert (title.value, title.status) == ("Pump maintenance manual for high pressure circuits", "proposed")
    assert [(span.part, span.quote) for span in title.evidence] == [
        (0, "Pump maintenance manual for"), (1, "high pressure circuits")]


def test_a_short_title_does_not_swallow_the_sentence_under_it() -> None:
    doc = document((0.1, 0.1, "Title: Pump"), (0.1, 0.112, "The pump shall be inspected every 500 hours."))
    assert extract(doc)["title"].value == "Pump"


def test_a_value_followed_by_a_whole_paragraph_is_sent_to_review() -> None:
    lines = [(0.1, 0.1 + 0.012 * i, "Title: " * (i == 0) + "w" * 70) for i in range(9)]
    title = extract(document(*lines))["title"]
    assert (title.status, title.metadata["reason"]) == ("needs_review", "possibly_truncated")


def test_a_line_of_another_row_makes_the_end_uncertain() -> None:
    doc = document((0.1, 0.1, "Title"), (0.3, 0.1, "Crane load test"), (0.1, 0.112, "Approver"), (0.3, 0.112, "J. Doe"))
    title = extract(doc)["title"]
    assert (title.value, title.metadata["reason"]) == ("Crane load test", "possibly_truncated")


def test_a_label_glued_to_its_value_still_ends_the_title() -> None:
    doc = document((0.1, 0.1, "Title: Survey of K2"), (0.1, 0.112, "Revision:3"))
    assert (extract(doc)["title"].value, extract(doc)["revision"].value) == ("Survey of K2", "3")


def test_lines_joined_from_ocr_are_sent_to_review() -> None:
    lines = ((0.1, 0.1, "Title: Pump maintenance manual for"), (0.1, 0.111, "high pressure circuits"))
    assert extract(document(*lines, ocr=0.95))["title"].metadata["reason"] == "possibly_truncated"
    apart = ((0.1, 0.1, "Title: Interface control"), (0.1, 0.115, "left column text"))
    title = extract(document(*apart, ocr=0.95))["title"]
    assert (title.value, title.status) == ("Interface control", "proposed")


def test_words_glued_by_ocr_are_sent_to_review() -> None:
    lines = ((0.1, 0.1, "Title: Butterflyvalve"), (0.1, 0.3, "Thepumpshallbeinspected"), (0.1, 0.4, "Revision: 2"))
    fields = extract(document(*lines, ocr=0.95))
    assert fields["title"].metadata["detail"] == "OCR lost spaces between words"
    assert fields["revision"].status == "proposed"


def test_a_regex_rule_follows_the_next_line_too() -> None:
    doc = document((0.1, 0.1, "Name: high pressure"), (0.1, 0.112, "cooling pump"))
    field = extract(doc, one_rule({"strategy": "regex", "pattern": r"Name: (?P<value>.+)"}))["x"]
    assert field.value == "high pressure cooling pump"
    assert [span.quote for span in field.evidence] == ["high pressure", "cooling pump"]


def test_the_verifier_refuses_a_value_that_the_quotes_do_not_say() -> None:
    doc = document((0.1, 0.1, "Title: Pump"))
    span = EvidenceSpan(block_id="b0", page_number=1, start_char=7, end_char=11, quote="Pump")
    field = ExtractedField(name="title", value="Valve", evidence=[span])
    assert "not what the evidence says" in verify_evidence(doc, field)[0]


# Labels and title blocks ---------------------------------------------------------------


@pytest.mark.parametrize("lines", [
    [(0.1, 0.1, "Titre : Pompe"), (0.1, 0.2, "Révision : B")],
    [(0.1, 0.1, "Subject: Pompe"), (0.1, 0.2, "Rev. B")],
    [(0.1, 0.1, "Title"), (0.3, 0.1, "Pompe"), (0.5, 0.1, "Rev."), (0.7, 0.1, "B")],
    [(0.1, 0.1, "TITLE"), (0.5, 0.1, "REV."), (0.1, 0.112, "Pompe"), (0.5, 0.112, "B")],
])
def test_values_are_found_beside_or_under_their_label(lines: list[tuple[float, float, str]]) -> None:
    fields = extract(document(*lines))
    assert [(fields[n].value, fields[n].status) for n in ("title", "revision")] == [
        ("Pompe", "proposed"), ("B", "proposed")]


def test_a_history_table_and_a_quoted_document_do_not_compete_with_the_title_block() -> None:
    doc = document((0.1, 0.1, "Revision: 2.1"), (0.1, 0.2, "Revision"), (0.3, 0.2, "Date"), (0.1, 0.215, "1.0"),
                   (0.1, 0.23, "2.0"), (0.1, 0.5, "It replaces the old one (Revision: 9), withdrawn."))
    assert (extract(doc)["revision"].value, extract(doc)["revision"].status) == ("2.1", "proposed")


def test_a_value_only_quoted_in_a_sentence_or_a_heading_is_sent_to_review() -> None:
    doc = document((0.1, 0.5, "It replaces the old one (Revision: 9), withdrawn."))
    assert extract(doc)["revision"].metadata["reason"] == "ambiguous"


# Checked values ------------------------------------------------------------------------


def test_an_impossible_date_is_sent_to_review() -> None:
    field = extract(document((0.1, 0.1, "Issue date: 2026-99-99")))["issue_date"]
    assert (field.status, field.metadata["reason"]) == ("needs_review", "schema_violation")


@pytest.mark.parametrize(("raw", "day_first", "value", "problem"), [
    ("14/03/2026", False, "2026-03-14", None), ("14 mars 2026", False, "2026-03-14", None),
    ("1er août 2026", True, "2026-08-01", None), ("March 14, 2026", False, "2026-03-14", None),
    ("03/04/2026", True, "2026-04-03", None), ("03/04/2026", False, "03/04/2026", "ambiguous"),
    ("30/02/2026", True, "30/02/2026", "schema_violation"),
])
def test_dates(raw: str, day_first: bool, value: str, problem: str | None) -> None:
    reading = read_date(raw, day_first=day_first)
    assert (reading.value, reading.problem) == (value, problem)


@pytest.mark.parametrize(("text", "value", "reason"), [
    ("12.5", 12.5, None), ("12,5", 12.5, None), ("abc", "abc", "schema_violation"),
    ("900", 900, "schema_violation"), ("1,250", "1,250", "ambiguous"),
])
def test_numbers_must_fit_the_schema(text: str, value: Any, reason: str | None) -> None:
    rule = {"strategy": "label", "labels": ["pressure"]}
    field = extract(document((0.1, 0.1, f"Pressure: {text}")), one_rule(rule, type="number", maximum=100))["x"]
    assert (field.value, field.metadata.get("reason")) == (value, reason)


def test_a_trapped_pattern_is_stopped_and_the_other_rules_still_run() -> None:
    schema = one_rule({"strategy": "regex", "pattern": r"Code: (?P<value>(a|aa)+)$"})
    schema["properties"]["y"] = {"x-snail-extract": {"strategy": "regex", "pattern": r"Code: (\w)"}}
    start = perf_counter()
    fields = extract(document((0.1, 0.1, "Code: " + "a" * 60 + "!")), schema)
    assert perf_counter() - start < 10
    assert (fields["x"].status, fields["x"].metadata["reason"]) == ("needs_review", "rule_timeout")
    assert fields["y"].value == "a"


@pytest.mark.parametrize("rule", [
    {"strategy": "label"}, {"strategy": "label", "labels": []}, {"strategy": "label", "labels": {"en": [" . "]}},
    {"strategy": "label", "labels": ["a"], "fallback": "guess"},
])
def test_a_wrong_label_rule_is_refused(rule: dict[str, Any]) -> None:
    with pytest.raises(SchemaError):
        extract(document((0.1, 0.1, "a: b")), one_rule(rule))


def test_a_wrong_property_is_refused() -> None:
    with pytest.raises(SchemaError):
        extract(document((0.1, 0.1, "a: b")), one_rule({"pattern": "a"}, type="nombre"))


# Pictures in a page --------------------------------------------------------------------


class NoOcr:
    name, strategy = "ocr:none", "ocr"

    def supports(self, media_type: str) -> bool:
        return True

    def parse(self, source: Any) -> Document:
        raise OcrUnavailableError("not installed")


def test_a_picture_that_cannot_be_read_is_said(tmp_path: Path) -> None:
    outcome = run("dev-07", tmp_path, parser=ParserRouter(engines=(Pypdfium2Parser(), NoOcr())))
    assert outcome.context.document.metadata["unread_pages"] == [1]
    assert {item.reason for item in outcome.context.review_items} == {"unread_content"}


def test_only_the_pages_that_need_it_are_read_by_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []

    def parse_pages(self: Any, source: Any, numbers: Any) -> Document:
        asked.append(set(numbers))
        doc = document((0.2, 0.2, "Revision: 8"))
        return doc

    monkeypatch.setattr(RapidOcrParser, "parse_pages", parse_pages)
    run("test-06", tmp_path)
    assert asked == []  # three pages of text, no picture
    outcome = run("dev-07", tmp_path)
    assert asked == [{1}]
    pages = outcome.context.document.metadata["routing"]["decisions"]
    assert pages[0]["pictures"] == {"count": 1, "added_blocks": 1, "read_by": "rapidocr:ocr"}


# Review queue --------------------------------------------------------------------------


def test_uncertain_fields_open_review_items_that_the_cli_lists(tmp_path: Path) -> None:
    data, out = tmp_path / "data", tmp_path / "out.json"
    runner = CliRunner()
    assert runner.invoke(app, ["review", "--data-dir", str(data)]).exit_code == 1
    path = DOCUMENTS["dev-10"].path
    assert runner.invoke(app, ["parse", str(path), "--out", str(out), "--data-dir", str(data)]).exit_code == 0
    exported = json.loads(out.read_text("utf-8"))["review_items"]
    items = json.loads(runner.invoke(app, ["review", "--data-dir", str(data)]).stdout)
    assert {item["id"] for item in items} == {item["id"] for item in exported}
    assert {(i["field"], i["reason"], i["document"]) for i in items} == {
        ("revision", "missing_evidence", "dev-10.pdf"), ("issue_date", "schema_violation", "dev-10.pdf")}
    date = next(item for item in items if item["field"] == "issue_date")
    assert date["quotes"] == [{"page": 1, "quote": "2026-13-45"}]


# Realistic corpus ----------------------------------------------------------------------


def test_outcomes_separate_silent_errors_from_unfinished_work() -> None:
    def field(value: Any, status: Any) -> ExtractedField:
        return ExtractedField(name="x", value=value, status=status)

    assert judge("A", field("A", "proposed")) == "correct"
    assert judge("A", field("B", "proposed")) == judge(None, field("B", "proposed")) == "silent_error"
    assert judge("A", field("A", "needs_review")) == "correct_in_review"
    assert judge("A", field("B", "needs_review")) == judge("A", None) == "abstained"
    assert judge(None, None) == judge(None, field("B", "needs_review")) == "correct"


@pytest.mark.parametrize(("split", "at_least"), [("dev", 75), ("held_out", 33)])
def test_realistic_documents_never_get_a_silent_error(split: Any, at_least: int) -> None:
    # The counts leave room for the differences between versions of the OCR.
    pytest.importorskip("rapidocr_onnxruntime")
    report = run_realistic(split)
    assert report["silent_error"] == 0
    assert report["correct"] >= at_least
