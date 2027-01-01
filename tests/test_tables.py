# ruff: noqa: E501
"""Tables: what the printed lines and the alignment of texts say."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Line, grid_lines, write_ruled_pdf
from pydantic import ValidationError

from snail.application import process_pdf
from snail.domain.models import BBox, Document, Table, TableCell, TablePart
from snail.evaluation.realistic import load_realistic
from snail.storage.artifacts import LocalArtifactStore
from snail.storage.repository import SnailRepository

Texts = list[tuple[float, float, str]]


def read(tmp_path: Path, *pages: tuple[Texts, list[Line]]) -> Document:
    pdf = write_ruled_pdf(tmp_path / "a.pdf", list(pages))
    outcome = process_pdf(pdf, blob_store=LocalArtifactStore(tmp_path / "blobs"),
                          max_upload_bytes=10**8)
    assert outcome.run.status == "succeeded", outcome.run
    check_provenance(outcome.context.document)
    return outcome.context.document


def check_provenance(document: Document) -> None:
    """Every cell names existing blocks of its own page that say its text."""

    blocks = {block.id: block for page in document.pages for block in page.blocks}
    for table in document.tables:
        for cell in table.cells:
            for name in cell.block_ids:
                assert blocks[name].page_number == cell.page_number
                assert blocks[name].text.strip() in cell.text


def fill(xs: list[float], ys: list[float], rows: list[list[str]]) -> Texts:
    return [(x + 5, y + 14, text) for y, row in zip(ys, rows, strict=False)
            for x, text in zip(xs, row, strict=False) if text]


def test_a_ruled_table_gives_rows_and_columns(tmp_path: Path) -> None:
    xs, ys = [50, 200, 350, 500], [100, 120, 140, 160]
    rows = [["Part", "Torque", "Unit"], ["M8 bolt", "25", "Nm"], ["M10 bolt", "", "Nm"]]
    document = read(tmp_path, (fill(xs, ys, rows), grid_lines(xs, ys)))

    [table] = document.tables
    assert (table.method, table.grid(), table.header_rows) == ("ruled", rows, None)
    assert table.parts[0].bbox.x0 == pytest.approx(50 / 600, abs=0.002)
    assert "rules" not in document.metadata
    assert "rules" not in document.metadata["routing"]["primary"]["metadata"]


def test_merged_cells_have_spans(tmp_path: Path) -> None:
    lines: list[Line] = [
        (50, 100, 500, 100), (200, 120, 500, 120), (50, 140, 500, 140), (50, 160, 500, 160),
        (50, 100, 50, 160), (200, 100, 200, 160), (350, 120, 350, 160), (500, 100, 500, 160),
    ]
    texts: Texts = [(55, 114, "Item"), (205, 114, "Limits"), (205, 134, "Low"),
                    (355, 134, "High"), (55, 154, "Oil"), (205, 154, "2"), (355, 154, "8")]
    [table] = read(tmp_path, (texts, lines)).tables

    assert table.grid() == [["Item", "Limits", None], [None, "Low", "High"], ["Oil", "2", "8"]]
    spans = {cell.text: (cell.row_span, cell.column_span) for cell in table.cells}
    assert spans["Item"] == (2, 1)
    assert spans["Limits"] == (1, 2)


def test_a_table_inside_a_cell_names_its_parent(tmp_path: Path) -> None:
    inner_x, inner_y = [220, 300, 380], [110, 130, 150]
    lines = grid_lines([50, 200, 500], [100, 160, 190]) + grid_lines(inner_x, inner_y)
    texts = [(55, 114, "Seal of the motor"), (55, 180, "Pump"), (205, 180, "ok"),
             *fill(inner_x, inner_y, [["a", "b"], ["c", "d"]])]
    tables = read(tmp_path, (texts, lines)).tables

    outer = next(table for table in tables if table.parent_id is None)
    inner = next(table for table in tables if table.parent_id is not None)
    assert inner.parent_id == outer.id
    assert inner.grid() == [["a", "b"], ["c", "d"]]
    assert outer.grid()[1] == ["Pump", "ok"]


def test_a_table_without_outer_sides_keeps_its_first_and_last_columns(tmp_path: Path) -> None:
    xs, ys = [50, 200, 350, 500], [100, 120, 140]
    rows = [["Part", "Torque", "Unit"], ["Bolt", "25", "Nm"]]
    lines = [line for line in grid_lines(xs, ys) if line[0] != line[2] or line[0] in (200, 350)]
    [table] = read(tmp_path, (fill(xs, ys, rows), lines)).tables
    assert table.grid() == rows


def test_lines_of_a_cell_are_joined_in_order(tmp_path: Path) -> None:
    xs, ys = [50, 200, 500], [100, 150, 170]
    texts: Texts = [(55, 114, "Inspect the seal and the"), (55, 126, "bearing every month"),
                    (205, 114, "yes"), (55, 164, "Oil"), (205, 164, "no")]
    texts[0] = (55, 114, "Inspect the seal")
    [table] = read(tmp_path, (texts, grid_lines(xs, ys))).tables
    assert table.grid()[0] == ["Inspect the seal bearing every month", "yes"]
    assert len(table.cells[0].block_ids) == 2


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([(50, 100, 500, 100), (50, 300, 500, 300), (50, 100, 50, 300),
                      (500, 100, 500, 300)], id="a frame"),
        pytest.param([(50, 120, 500, 120)], id="an underline"),
        pytest.param(grid_lines([50, 120, 190, 260, 330], [300, 320, 340, 360, 380]),
                     id="an empty grid, as behind a curve"),
    ],
)
def test_other_drawings_are_not_tables(tmp_path: Path, lines: list[Line]) -> None:
    texts: Texts = [(55, 114, "The pump shall be inspected by the operator"),
                    (55, 128, "every month and after each repair.")]
    assert read(tmp_path, (texts, lines)).tables == []


def test_the_frame_of_a_page_is_not_a_cell(tmp_path: Path) -> None:
    """A title block that touches the frame does not swallow the text of the page."""

    lines: list[Line] = [
        *grid_lines([30, 570], [30, 770]), (300, 730, 570, 730), (300, 750, 570, 750),
        (300, 730, 300, 770), (430, 730, 430, 770),
    ]
    texts: Texts = [(50, 100, "The pump shall be inspected."), (305, 744, "Ref"),
                    (435, 744, "DWG-1"), (305, 764, "Rev"), (435, 764, "B")]
    [table] = read(tmp_path, (texts, lines)).tables
    assert table.grid() == [["Ref", "DWG-1"], ["Rev", "B"]]


def test_aligned_texts_make_a_table_that_says_it_is_a_guess(tmp_path: Path) -> None:
    xs, ys = [50, 250, 450], [100, 115, 130, 145]
    rows = [["Part", "Torque", "Unit"], ["M8", "25", "Nm"], ["M10", "49", "Nm"], ["M12", "85", "Nm"]]
    [table] = read(tmp_path, (fill(xs, ys, rows), [])).tables
    assert (table.method, table.grid()) == ("aligned", rows)


def test_columns_of_running_text_are_not_a_table(tmp_path: Path) -> None:
    line = "the pump shall be inspected by"
    texts: Texts = [(x, 100 + 14 * row, line) for row in range(8) for x in (40, 230, 420)]
    assert read(tmp_path, (texts, [])).tables == []


def test_the_tables_of_browser_documents_match_their_source(tmp_path: Path) -> None:
    """Expected rows are copied from scripts/build_realistic_corpus.py."""

    expected = {
        "dev-02": [["Document ID:", "SPC-2026-101", "Revision:", "2.1"],
                   ["Title:", "Pump maintenance manual", "Issue date:", "2026-03-14"]],
        "dev-06": [["Revision", "Date", "Change"], ["1.0", "2024-01-10", "First issue"],
                   ["2.0", "2025-05-02", "New seal"], ["2.1", "2026-03-14", "Torque values"]],
        "test-01": [["Titre", "Procédure de contrôle des échangeurs thermiques de la ligne de "
                     "laminage 3", "Réf.", "PRC-0042-LAM"],
                    ["Date", "05/11/2026", "Indice", "C"]],
        "test-11": [["Title", "Shaft seal assembly"], ["Drawing No.", "DRW-4410-C2"],
                    ["Drawn by", "K. Smith"], ["Rev", "B"], ["Date", "2026-04-22"]],
    }
    for item in load_realistic():
        if item.id not in expected and item.id not in ("dev-01", "dev-09", "test-13"):
            continue
        document = process_pdf(item.path, blob_store=LocalArtifactStore(tmp_path / "blobs"),
                               max_upload_bytes=10**8).context.document
        check_provenance(document)
        assert [table.grid() for table in document.tables] == (
            [expected[item.id]] if item.id in expected else []
        ), item.id


def test_tables_are_kept_by_the_database(tmp_path: Path) -> None:
    xs, ys = [50, 200, 350], [100, 120, 140]
    pdf = write_ruled_pdf(
        tmp_path / "a.pdf", [(fill(xs, ys, [["Part number", "Quantity"], ["Seal", "two"]]), grid_lines(xs, ys))]
    )
    texts = process_pdf(pdf, blob_store=LocalArtifactStore(tmp_path / "blobs"),
                        max_upload_bytes=10**8)
    repository = SnailRepository(tmp_path / "snail.sqlite3")
    try:
        repository.save_execution(context=texts.context, run=texts.run)
        stored = repository.get_document(texts.context.document.id)
    finally:
        repository.close()
    assert stored is not None
    assert stored.tables == texts.context.document.tables != []


def test_cells_cannot_overlap_or_leave_the_table() -> None:
    box = BBox(x0=0, y0=0, x1=1, y1=1)

    def table(*cells: tuple[int, int, int]) -> Table:
        return Table(
            method="ruled", row_count=1, column_count=2,
            cells=[TableCell(row=row, column=column, column_span=span, page_number=1, bbox=box)
                   for row, column, span in cells],
            parts=[TablePart(page_number=1, bbox=box, first_row=0, row_count=1)],
        )

    assert table((0, 0, 2)).grid() == [["", None]]
    with pytest.raises(ValidationError, match="overlap"):
        table((0, 0, 2), (0, 1, 1))
    with pytest.raises(ValidationError, match="outside"):
        table((0, 1, 2))


def test_a_page_with_too_many_lines_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("snail.parsers.pdf_pypdfium2._MAX_RULES", 5)
    xs, ys = [50, 200, 350, 500], [100, 120, 140]
    document = read(tmp_path, (fill(xs, ys, [["Part", "Torque", "Unit"]] * 2), grid_lines(xs, ys)))
    assert document.metadata["tables_not_read"] == [1]
