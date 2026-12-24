# ruff: noqa: E501
"""What went wrong on real published documents, one test per defect.

The documents themselves stay on the sites of their publishers: these tests
rebuild the layouts that Snail could not read.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pytest

from snail.application import process_pdf
from snail.domain.models import BBox, Block, Document, ExtractedField, Page
from snail.evaluation import public
from snail.evaluation.realistic import load_realistic
from snail.extraction import RegexRulesExtractor, load_schema
from snail.extraction.values import month_comes_first, read_date
from snail.storage.artifacts import LocalArtifactStore
from snail.verification import verify_evidence

Line = tuple[float, float, str]
BODY: list[Line] = [(0.1, 0.5 + index / 50, "The pump shall be inspected every day.") for index in range(6)]


def pages(*contents: list[Line], height: float = 0.01) -> Document:
    """Pages of lines given as ``(x, y, text)``; a letter is 0.01 wide."""

    return Document(
        source_uri="fixture://a.pdf", filename="a.pdf", media_type="application/pdf", sha256="a" * 64,
        page_count=len(contents),
        pages=[
            Page(number=number, width=600, height=800, blocks=[
                Block(id=f"p{number}b{index}", page_number=number, reading_order=index, text=text,
                      bbox=BBox(x0=x, y0=y, x1=min(1, x + len(text) / 100), y1=y + height))
                for index, (x, y, text) in enumerate(lines)
            ])
            for number, lines in enumerate(contents, start=1)
        ],
    )


def extract(doc: Document) -> dict[str, ExtractedField]:
    fields = RegexRulesExtractor().extract(doc, load_schema(None))
    for field in fields:
        if field.value is not None:
            assert verify_evidence(doc, field) == []
    return {field.name: field for field in fields}


def centred(y: float, text: str) -> Line:
    return 0.5 - len(text) / 200, y, text


# Title blocks ----------------------------------------------------------------------------


def test_a_title_aligned_with_its_value_is_read_to_the_end() -> None:
    title = extract(pages([
        (0.1, 0.1, "Subject: Maintenance Review Boards,"), (0.19, 0.112, "Original Equipment"),
        (0.19, 0.124, "Manufacturer/Type Certificate"), (0.19, 0.136, "Procedures"), *BODY]))["title"]
    assert title.value == "Maintenance Review Boards, Original Equipment Manufacturer/Type Certificate Procedures"
    assert title.status == "proposed"


def test_a_label_inside_the_line_ends_the_title_and_asks_for_a_review() -> None:
    fields = extract(pages([(0.1, 0.1, "Subject: ALTERATION Date: 2026-07-02"), (0.1, 0.112, "DATA"), *BODY]))
    assert (fields["title"].value, fields["title"].status) == ("ALTERATION DATA", "needs_review")


@pytest.mark.parametrize("label", ["Title / Titre", "Titre / Title"])
def test_a_label_in_two_languages_is_one_label(label: str) -> None:
    fields = extract(pages([(0.1, 0.1, f"{label}: Pump manual"), (0.1, 0.13, "Rev. / Rév."), (0.4, 0.13, "C")]))
    assert [(fields[name].value, fields[name].status) for name in ("title", "revision")] == [
        ("Pump manual", "proposed"), ("C", "proposed")]


def test_the_header_of_a_table_is_not_a_value() -> None:
    fields = extract(pages([(0.1, 0.1, "Title"), (0.8, 0.1, "Page"), (0.1, 0.2, "Revision"), (0.4, 0.2, "Changes"), *BODY]))
    assert fields["title"].value != "Page"
    assert fields["revision"].value is None


def test_a_centred_history_offers_its_latest_revision_first() -> None:
    fields = extract(pages([
        (0.24, 0.6, "VERSION"), (0.4, 0.6, "DATE"), (0.6, 0.6, "NATURE DES MODIFICATIONS"),
        (0.26, 0.62, "1.0"), (0.37, 0.62, "01/01/2014"), (0.26, 0.64, "2.0"), (0.37, 0.64, "27/11/2025")]))
    assert (fields["revision"].value, fields["revision"].status) == ("2.0", "needs_review")
    assert fields["revision"].metadata["candidates"] == ["2.0", "1.0"]


def test_a_history_with_one_readable_row_is_not_trusted() -> None:
    fields = extract(pages([(0.1, 0.1, "VERSION"), (0.4, 0.1, "DESCRIPTION"), (0.8, 0.1, "DATE"),
                            (0.12, 0.12, "--"), (0.4, 0.12, "Original version"), (0.79, 0.12, "6/1/95"), *BODY]))
    assert fields["issue_date"].status == "needs_review"


def test_words_spread_out_by_a_scan_are_not_a_label_and_its_value() -> None:
    title = extract(pages([(0.1, 0.1, "SUBJECT"), (0.18, 0.1, "TERMS"), *BODY]))["title"]
    assert (title.value, title.status) != ("TERMS", "proposed")


# Dates -----------------------------------------------------------------------------------


def test_the_date_of_a_signature_is_not_the_date_of_issue() -> None:
    date = extract(pages([(0.1, 0.1, "Prepared by:"), (0.3, 0.1, "M. Shrader"), (0.6, 0.1, "Date:"), (0.7, 0.1, "19 October 1973")]))["issue_date"]
    assert date.status == "needs_review"


def test_an_approval_date_is_only_suggested() -> None:
    date = extract(pages([(0.6, 0.1, "Approved: 2020-05-14"), *BODY]))["issue_date"]
    assert (date.value, date.status) == ("2020-05-14", "needs_review")


@pytest.mark.parametrize(
    ("raw", "value", "problem"),
    [("5/31/24", "2024-05-31", None), ("9-26-65", "1965-09-26", None), ("6/7/11", "6/7/11", "ambiguous"),
     ("March 2026", "March 2026", "schema_violation")],
)
def test_short_years_and_missing_days(raw: str, value: str, problem: str | None) -> None:
    reading = read_date(raw)
    assert (reading.value, reading.problem) == (value, problem)


def test_other_dates_say_whether_the_month_comes_first() -> None:
    assert month_comes_first(["dated 9/30/09", "and 5/31/24"])
    assert not month_comes_first(["dated 9/30/09"])  # one date may be a mistake
    assert not month_comes_first(["dated 9/30/09", "5/31/24", "30/9/09"])
    assert read_date("6/7/11", month_first=True).value == "2011-06-07"


# Covers without labels -------------------------------------------------------------------


def test_a_cover_without_labels_offers_its_number_title_and_date() -> None:
    cover = [(0.8, 0.05, "AE-26156/10B"), (0.8, 0.07, "27 August 1998"), (0.7, 0.12, "Superseding AE-26156/10A"),
             (0.8, 0.132, "7 July 1998"), centred(0.3, "SYSTEM PERFORMANCE TESTS"), centred(0.315, "TEST PROCEDURE"),
             centred(0.7, "Electronic Systems Division")]
    fields = extract(pages(cover, BODY))
    assert {name: field.value for name, field in fields.items()} == {
        "reference": "AE-26156/10B", "title": "SYSTEM PERFORMANCE TESTS TEST PROCEDURE",
        "revision": None, "issue_date": "1998-08-27"}
    assert {field.status for field in fields.values()} == {"needs_review"}


def test_a_number_and_revision_repeated_on_the_pages_are_proposed() -> None:
    header = (0.7, 0.05, "PRC-0005 Rev. I")
    fields = extract(pages([header, *BODY], [header, *BODY]))
    assert [(fields[name].value, fields[name].status) for name in ("reference", "revision")] == [
        ("PRC-0005", "proposed"), ("I", "proposed")]


def test_pages_that_disagree_on_the_revision_are_not_trusted() -> None:
    fields = extract(pages([(0.7, 0.05, "PRC-0005 Rev. I"), *BODY], [(0.7, 0.05, "PRC-0005 Rev. H"), *BODY]))
    assert {fields[name].status for name in ("reference", "revision")} == {"needs_review"}


def test_a_revision_found_only_far_in_the_document_is_not_trusted() -> None:
    far = [(0.1, 0.1, "Revision: C"), *BODY]
    revision = extract(pages(*[BODY] * 5, far))["revision"]
    assert (revision.value, revision.status) == ("C", "needs_review")
    assert revision.metadata["detail"] == "only found after page 5"
    assert extract(pages(*[BODY] * 4, far))["revision"].status == "proposed"


def test_a_wrong_text_far_in_the_document_does_not_hide_a_suggestion() -> None:
    far = [(0.1, 0.1, "Date: approve"), *BODY]
    date = extract(pages([(0.6, 0.1, "27 August 1998"), *BODY], *[BODY] * 4, far))["issue_date"]
    assert (date.value, date.status) == ("1998-08-27", "needs_review")


# Pages -----------------------------------------------------------------------------------


def write_pdf(path: Path, content: str) -> Path:
    """A one-page PDF drawn by ``content``."""

    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Resources << /Font << /F 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = "%PDF-1.4\n"
    offsets = []
    for number, text in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{text}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    path.write_text(f"{body}xref\n0 6\n0000000000 65535 f \n{table}trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF",
                    encoding="ascii", newline="\n")
    return path


def _lines(path: Path, tmp_path: Path) -> list[Block]:
    outcome = process_pdf(path, blob_store=LocalArtifactStore(tmp_path / "blobs"), max_upload_bytes=10**8)
    return outcome.context.document.pages[0].blocks


def test_text_written_up_the_page_stays_in_one_piece(tmp_path: Path) -> None:
    path = write_pdf(tmp_path / "a.pdf", "BT /F 12 Tf 0 1 -1 0 50 300 Tm (ANSSI-PA-108) Tj ET "
                                    "BT /F 12 Tf 200 500 Td (Industrial systems) Tj ET")
    blocks = {block.text: block.metadata for block in _lines(path, tmp_path)}
    assert blocks["ANSSI-PA-108"] == {"turned": True}
    assert "Industrial systems" in blocks


def test_a_drawing_behind_the_title_does_not_cut_it(tmp_path: Path) -> None:
    zigzag = " ".join(f"{100 + 4 * step} {495 + 20 * (step % 2)} l" for step in range(1, 60))
    path = write_pdf(tmp_path / "a.pdf", f"100 495 m {zigzag} S 240 500 m 240 505 l S "
                                    "BT /F 20 Tf 200 500 Td (DETECTION DOCTRINE OF SYSTEMS) Tj ET")
    assert [block.text for block in _lines(path, tmp_path)] == ["DETECTION DOCTRINE OF SYSTEMS"]


@pytest.mark.parametrize("angle", [90, 270])
def test_a_scan_on_its_side_is_turned_upright(angle: int, tmp_path: Path) -> None:
    pytest.importorskip("rapidocr_onnxruntime")
    source = pdfium.PdfDocument(next(item.path for item in load_realistic() if item.id == "test-05"))
    image = source[0].render(scale=2).to_pil().convert("RGB").rotate(angle, expand=True)
    image.save(tmp_path / "side.pdf", resolution=144)
    outcome = process_pdf(tmp_path / "side.pdf", blob_store=LocalArtifactStore(tmp_path / "blobs"), max_upload_bytes=10**8)
    page = outcome.context.document.pages[0]
    assert page.turned == 360 - angle
    assert page.height > page.width
    found = {field.name: field.value for field in outcome.context.extracted_fields}
    assert (found["reference"], found["revision"], found["issue_date"]) == ("RPT-2026-055", "3", "2026-08-19")


# The measurement -------------------------------------------------------------------------


def _field(value: Any, status: Any = "needs_review", **metadata: Any) -> ExtractedField:
    return ExtractedField(name="x", value=value, status=status, extractor="t", metadata=metadata)


def test_a_right_value_counts_whatever_its_case_and_quotes() -> None:
    judge = public.judge_public
    assert judge(["L'ESSAI"], _field("L’essai", "proposed")) == "correct"
    assert judge(["A"], _field("B", candidates=["B", "A"])) == "correct_in_review"
    assert judge(["A"], _field("B")) == "abstained"
    assert judge(["A"], _field("B", "proposed")) == "silent_error"
    assert judge(None, _field("B", "proposed")) == "silent_error"
    assert judge(None, _field("B")) == "correct"


def test_the_index_names_each_document_once_and_only_by_https() -> None:
    items = public.load_public()
    assert len({item.id for item in items}) == len({item.sha256 for item in items}) == len(items) == 36
    assert {item.split for item in items} == {"dev", "held_out"}
    assert all(item.url.startswith("https://") for item in items)


def test_a_changed_file_is_refused_and_a_known_one_is_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    known = next(item for item in load_realistic() if item.id == "dev-01")
    data = known.path.read_bytes()
    (tmp_path / "one.pdf").write_bytes(data)
    entry = {"id": "one", "split": "dev", "source": "test", "url": "https://example.org/one.pdf",
             "sha256": hashlib.sha256(data).hexdigest(),
             "expected": {name: value and [value] for name, value in known.expected.items()}}
    index = tmp_path / "index.json"
    index.write_text(json.dumps([entry]), encoding="utf-8")
    monkeypatch.setattr(public, "INDEX", index)
    assert public.main([str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["correct"] == 4
    (tmp_path / "one.pdf").write_bytes(data + b" ")
    with pytest.raises(ValueError, match="not the measured file"):
        public.run_public(tmp_path)
