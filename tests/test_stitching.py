# ruff: noqa: E501
"""What page breaks separate: headers, tables and paragraphs."""

from __future__ import annotations

from pathlib import Path

from conftest import Line, grid_lines
from test_tables import Texts, fill, read

from snail.domain.models import Document

XS: list[float] = [50, 200, 350, 500]
HEADER = ["Part", "Torque", "Unit"]


def running(document: Document) -> dict[str, str]:
    return {block.text: block.metadata["running"] for page in document.pages
            for block in page.blocks if "running" in block.metadata}


def grid(top: float, rows: list[list[str]], xs: list[float] = XS) -> tuple[Texts, list[Line]]:
    ys = [top + 20 * index for index in range(len(rows) + 1)]
    return fill(xs, ys, rows), grid_lines(xs, ys)


def test_headers_footers_and_page_numbers_are_marked_and_kept(tmp_path: Path) -> None:
    pages = [([(50, 40, "ACME - SPC-2026-101"), (50, 300, f"Chapter {name}"),
               (300, 770, f"Page {number} of 11")], [])
             for number, name in zip(range(1, 12), "abcdefghijk", strict=True)]
    document = read(tmp_path, *pages)

    marks = running(document)
    assert marks["ACME - SPC-2026-101"] == "header"
    assert {marks[f"Page {number} of 11"] for number in range(1, 12)} == {"footer"}
    assert len(marks) == 12
    assert all(len(page.blocks) == 3 for page in document.pages)


def test_a_title_on_one_page_only_is_not_a_header(tmp_path: Path) -> None:
    document = read(tmp_path, ([(50, 40, "Pump maintenance manual")], []),
                    ([(50, 40, "Torque values of the bolts")], []))
    assert running(document) == {}


def test_a_title_block_on_every_page_is_a_header_and_not_one_long_table(tmp_path: Path) -> None:
    def page(number: int, text: str) -> tuple[Texts, list[Line]]:
        texts, lines = grid(30, [["ACME", "SPC-101", "Rev B"], ["Pump", "Manual", f"{number}/2"]])
        return [*texts, (50, 300, text)], lines

    document = read(tmp_path, page(1, "First the pump is stopped."), page(2, "Then it is opened."))
    assert [len(table.parts) for table in document.tables] == [1, 1]
    assert set(running(document)) >= {"ACME", "SPC-101", "1/2", "2/2"}


def test_a_table_goes_on_and_its_repeated_header_is_not_a_row(tmp_path: Path) -> None:
    first, second, third = (grid(top, [HEADER, *rows]) for top, rows in (
        (600, [["M6", "10", "Nm"], ["M8", "25", "Nm"]]), (60, [["M10", "49", "Nm"]]),
        (60, [["M12", "85", "Nm"]])))
    footer: Texts = [(300, 780, "Confidential")]
    document = read(tmp_path, *[([*texts, *footer], lines)
                                for texts, lines in (first, second, third)])

    [table] = document.tables
    assert table.grid() == [HEADER, ["M6", "10", "Nm"], ["M8", "25", "Nm"], ["M10", "49", "Nm"],
                            ["M12", "85", "Nm"]]
    assert table.header_rows == 1
    assert [(part.page_number, part.first_row, part.row_count) for part in table.parts] == [
        (1, 0, 3), (2, 3, 1), (3, 4, 1)]
    blocks = {block.id: block.text for page in document.pages for block in page.blocks}
    assert [blocks[name] for name in table.parts[1].repeated_header] == HEADER
    assert {cell.page_number for cell in table.cells if cell.row == 3} == {2}


def test_a_table_without_repeated_header_goes_on_from_bottom_to_top(tmp_path: Path) -> None:
    document = read(tmp_path, grid(660, [HEADER, ["M8", "25", "Nm"]]),
                    grid(60, [["M10", "49", "Nm"], ["M12", "85", "Nm"]]))
    [table] = document.tables
    assert table.row_count == 4
    assert table.header_rows is None


def test_tables_that_only_look_alike_stay_apart(tmp_path: Path) -> None:
    top = grid(60, [["M10", "49", "Nm"], ["M12", "85", "Nm"]])
    end = grid(660, [HEADER, ["M8", "25", "Nm"]])
    other = grid(60, [["a", "b", "c"], ["d", "e", "f"]], [50, 150, 250, 500])
    cases = {
        "text between": (end, ([(50, 45, "Table 2 gives the pressures."), *top[0]], top[1])),
        "text after": (([*end[0], (50, 730, "The values are for dry bolts.")], end[1]), top),
        "other columns": (end, other),
        "middle of the page": (grid(200, [HEADER, ["M8", "25", "Nm"]]), top),
    }
    for name, pages in cases.items():
        assert len(read(tmp_path, *pages).tables) == 2, name


def test_a_continued_caption_does_not_separate_a_table(tmp_path: Path) -> None:
    texts, lines = grid(70, [HEADER, ["M10", "49", "Nm"]])
    document = read(tmp_path, grid(660, [HEADER, ["M8", "25", "Nm"]]),
                    ([(50, 55, "Table 1 (continued)"), *texts], lines))
    assert len(document.tables) == 1


def paragraph(top: float, *lines: str) -> Texts:
    return [(50, top + 13 * index, line) for index, line in enumerate(lines)]


def test_a_paragraph_goes_on_over_the_page(tmp_path: Path) -> None:
    footer: Texts = [(300, 780, "Confidential")]
    document = read(
        tmp_path,
        ([*paragraph(690, "Close the valve.", "The pump shall be inspected by the operator",
                     "on duty every five hundred hours and the"), *footer], []),
        ([*paragraph(60, "result shall be written in the log book of",
                     "the line.", "A new part needs a new number."), *footer], []),
    )
    [passage] = document.passages
    assert passage.text == (
        "The pump shall be inspected by the operator on duty every five hundred hours and the "
        "result shall be written in the log book of the line."
    )
    assert [(item.page_number, len(item.block_ids)) for item in passage.fragments] == [
        (1, 2), (2, 2)]


def test_what_is_not_surely_one_paragraph_is_left_alone(tmp_path: Path) -> None:
    before = ("The pump shall be inspected by the operator", "on duty every five hundred hours and")
    cases = {
        "end of sentence": ((before[0], "on duty every five hundred hours each."), "then open it"),
        "new sentence": (before, "The valve is closed."),
        "list": (before, "a) close the valve"),
        "short last line": ((before[0], "on duty"), "result"),
    }
    for name, (first, second) in cases.items():
        pages = (paragraph(700, *first), []), (paragraph(60, second), [])
        assert read(tmp_path, *pages).passages == [], name


def test_identical_pages_are_not_made_of_headers(tmp_path: Path) -> None:
    lines = [f"The pump shall be inspected by the operator {word}" for word in
             ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")]
    document = read(tmp_path, (paragraph(50, *lines), []), (paragraph(50, *lines), []))
    assert running(document) == {}


def test_a_table_cell_near_the_edge_is_not_a_footer(tmp_path: Path) -> None:
    """The word is the same on both pages, but the line under it changes."""

    document = read(tmp_path, ([(50, 735, "Valve of the line"), (50, 750, "ten")], []),
                    ([(50, 735, "Valve of the line"), (50, 750, "eleven")], []))
    assert running(document) == {}


def test_a_passage_follows_the_columns(tmp_path: Path) -> None:
    left = ["the pump shall be inspected by all operators"] * 3
    first = [*((50, 680 + 13 * row, text) for row, text in enumerate(left)),
             *((330, 60 + 13 * row, text) for row, text in enumerate(left))]
    # The right column is filled down to the end of the page.
    first += [(330, 99 + 13 * row, left[0]) for row in range(48)]
    first = [(50, 654, "Close the valve."), (50, 667, "Every month of the whole year of service,"),
             *first]
    document = read(tmp_path, (first, []), (paragraph(60, "and the result is written."), []))
    [passage] = document.passages
    assert passage.text.startswith("Every month of the whole year of service, the pump")
    assert passage.text.endswith("operators and the result is written.")


def test_a_row_that_may_be_cut_by_the_page_is_flagged_and_not_merged(tmp_path: Path) -> None:
    document = read(tmp_path, grid(660, [HEADER, ["M8", "25", "Nm, dry"]]),
                    grid(60, [HEADER, ["", "", "or with oil"], ["M10", "49", "Nm"]]))
    [table] = document.tables
    assert table.row_count == 4
    assert [part.row_may_be_cut for part in table.parts] == [False, True]
