"""Put together what page breaks separate.

- Headers and footers: a text printed at the same place on several pages. Page
  numbers count as the same text when they grow with the pages.
- Tables: the last table of a page goes on in the first one of the next page when
  nothing stands between them and the columns are the same.
- Paragraphs: the last line has no room for the next word, and the next page
  starts in the middle of a sentence.

When a sign is missing, nothing is joined: two halves are easier to notice than a
wrong whole. Headers and footers stay in the page, marked ``metadata["running"]``,
because a reference is often written there.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator, Sequence
from typing import Literal

from snail.domain.models import (
    BBox,
    Block,
    Document,
    Page,
    Passage,
    PassageFragment,
    Table,
    TableCell,
)
from snail.verification.evidence import join_lines

_BAND = 0.15
_TABLE_BAND = 0.35
_SAME_PLACE = 0.01
_MIN_SHARE = 0.4
_MAX_HEADER_ROWS = 3
_LINE_GAP = 0.9
_INDENT = 0.05
_NUMBER = re.compile(r"(?<!\d)\d{1,4}(?!\d)")
_CONTINUED = re.compile(r"(continued|cont['’]?d\.?|suite)\s*\)?\s*$", re.IGNORECASE)
_LIST_ITEM = re.compile(r"(\w{1,3}[.)]|[-–—•*])\s")

Running = Literal["header", "footer"]


def _spellings(text: str, page_number: int) -> Iterator[str]:
    """The text, and the text with each number counted from the page number."""

    plain = " ".join(text.split())
    yield plain
    for match in _NUMBER.finditer(plain):
        shift = int(match.group()) - page_number
        yield f"{plain[: match.start()]}\0{shift}\0{plain[match.end() :]}"


def _same_place(one: BBox, other: BBox) -> bool:
    if abs(one.y0 - other.y0) > _SAME_PLACE:
        return False
    # A longer page number moves one side only.
    return min(abs(one.x0 - other.x0), abs(one.x1 - other.x1)) <= _SAME_PLACE


def _repeated_body(page: Page, repeated: set[str]) -> set[str]:
    """Repeated lines of a paragraph that reaches into the middle of the page."""

    lines = sorted(
        (block for block in page.blocks if block.id in repeated and block.bbox is not None),
        key=lambda item: item.bbox.y0 if item.bbox else 1.0,
    )
    body = {
        block.id
        for block in lines
        if block.bbox and block.bbox.y1 > _BAND and block.bbox.y0 < 1 - _BAND
    }
    for one, other in [*zip(lines, lines[1:], strict=False)][::-1]:
        if other.id in body and _next_to(one, other):
            body.add(one.id)
    for one, other in zip(lines, lines[1:], strict=False):
        if one.id in body and _next_to(one, other):
            body.add(other.id)
    return body


def running_blocks(pages: Sequence[Page], tables: Sequence[Table]) -> dict[str, Running]:
    """Headers and footers by block id."""

    written = [page for page in pages if page.blocks]
    needed = max(2.0, _MIN_SHARE * len(written))
    places: dict[str, list[tuple[BBox, dict[str, int]]]] = defaultdict(list)
    for page in written:
        for block in page.blocks:
            box = block.bbox
            if box is None or not (box.y1 <= _TABLE_BAND or box.y0 >= 1 - _TABLE_BAND):
                continue
            for spelling in set(_spellings(block.text, page.number)):
                for known, found in places[spelling]:
                    if _same_place(known, box):
                        found[block.id] = page.number
                        break
                else:
                    places[spelling].append((box, {block.id: page.number}))
    repeated = {
        name
        for entries in places.values()
        for _, found in entries
        if len(set(found.values())) >= needed
        for name in found
    }

    running: dict[str, Running] = {}
    in_table: set[str] = set()
    for table in tables:
        names = {name for cell in table.cells for name in cell.block_ids}
        in_table |= names
        box = table.parts[0].bbox
        # A title block printed on every page; the header row of a table that goes
        # on is repeated too, but its other rows are not.
        if names and names <= repeated:
            if box.y0 <= _BAND and box.y1 <= _TABLE_BAND:
                running |= dict.fromkeys(names, "header")
            elif box.y1 >= 1 - _BAND and box.y0 >= 1 - _TABLE_BAND:
                running |= dict.fromkeys(names, "footer")
    for page in written:
        body = _repeated_body(page, repeated - in_table)
        changing = [
            (block.bbox.y0, block.bbox.y1)
            for block in page.blocks
            if block.bbox is not None and block.id not in repeated and block.text.strip()
        ]
        for block in page.blocks:
            if block.id not in repeated or block.id in in_table | body or block.bbox is None:
                continue
            box = block.bbox
            # Text that changes between the line and the edge of the page is body text.
            if box.y1 <= _BAND and not any(y1 <= box.y0 for _, y1 in changing):
                running[block.id] = "header"
            elif box.y0 >= 1 - _BAND and not any(y0 >= box.y1 for y0, _ in changing):
                running[block.id] = "footer"
    return running


# Tables ---------------------------------------------------------------------------------


def _edges(table: Table) -> list[float]:
    """Borders of the columns of the last page of ``table``."""

    page = table.parts[-1].page_number
    edges: dict[int, float] = {}
    for cell in table.cells:
        if cell.page_number == page:
            edges[cell.column] = cell.bbox.x0
            edges[cell.column + cell.column_span] = cell.bbox.x1
    return [edges[index] for index in sorted(edges)]


def _rows(table: Table, count: int) -> list[tuple[int, int, int, int, str]] | None:
    """The first ``count`` rows, or ``None`` when a cell goes on below them."""

    cells = [cell for cell in table.cells if cell.row < count]
    if any(cell.row + cell.row_span > count for cell in cells):
        return None
    return [(c.row, c.column, c.row_span, c.column_span, c.text) for c in cells]


def _header_rows(first: Table, second: Table) -> int:
    """How many rows at the top of both tables are the same."""

    most = min(_MAX_HEADER_ROWS, first.row_count - 1, second.row_count - 1)
    for count in range(most, 0, -1):
        rows = _rows(first, count)
        if rows and rows == _rows(second, count) and any(row[4] for row in rows):
            return count
    return 0


def _joins(first: Table, second: Table) -> int | None:
    """Repeated header rows when ``second`` goes on with ``first``, or ``None``."""

    if first.method != second.method or first.column_count != second.column_count:
        return None
    header = _header_rows(first, second)
    if first.header_rows is not None and header != first.header_rows:
        return None
    if first.method == "aligned":
        return header or None
    one, other = _edges(first), _edges(second)
    if len(one) != len(other) or any(
        abs(a - b) > _SAME_PLACE for a, b in zip(one, other, strict=True)
    ):
        return None
    if header:
        return header
    at_the_end = first.parts[-1].bbox.y1 >= 1 - _TABLE_BAND
    return 0 if at_the_end and second.parts[0].bbox.y0 <= _TABLE_BAND else None


def _joined(first: Table, second: Table, header: int) -> Table:
    shift = first.row_count - header
    part = second.parts[0]
    repeated = [name for cell in second.cells if cell.row < header for name in cell.block_ids]
    cells: list[TableCell] = [
        cell.model_copy(update={"row": cell.row + shift})
        for cell in second.cells
        if cell.row >= header
    ]
    top = [cell for cell in cells if cell.row == first.row_count]
    cut = any(cell.column == 0 and not cell.text for cell in top) and any(
        cell.text for cell in top
    )
    return first.model_copy(
        update={
            "row_count": first.row_count + second.row_count - header,
            "header_rows": header or first.header_rows,
            "cells": [*first.cells, *cells],
            "parts": [
                *first.parts,
                part.model_copy(
                    update={
                        "first_row": first.row_count,
                        "row_count": part.row_count - header,
                        "repeated_header": repeated,
                        "row_may_be_cut": cut,
                    }
                ),
            ],
        }
    )


def _body(page: Page, running: dict[str, Running]) -> list[Block]:
    return [
        block
        for block in sorted(page.blocks, key=lambda item: item.reading_order)
        if block.id not in running and block.bbox is not None and block.text.strip()
    ]


def stitch_tables(
    pages: Sequence[Page], tables: Sequence[Table], running: dict[str, Running]
) -> list[Table]:
    """Join the tables that go on over the next page."""

    by_page: dict[int, list[Table]] = defaultdict(list)
    for table in tables:
        by_page[table.parts[0].page_number].append(table)

    done: list[Table] = []
    going_on: Table | None = None
    previous = 0
    for page in pages:
        mine = by_page.get(page.number, [])
        names = {
            table.id: {name for cell in table.cells for name in cell.block_ids} for table in mine
        }
        whole = [
            table
            for table in mine
            if table.parent_id is None and not (names[table.id] and names[table.id] <= set(running))
        ]
        rest = [table for table in mine if table not in whole]
        body = _body(page, running)

        def alone(table: Table, *, above: bool, body: list[Block] = body) -> bool:
            """Whether no text stands above (or under) the table on its page."""

            box = table.parts[-1].bbox
            inside = {name for cell in table.cells for name in cell.block_ids}
            return not any(
                (block.bbox.y0 < box.y0 if above else block.bbox.y1 > box.y1)
                and not (above and len(block.text) < 80 and _CONTINUED.search(block.text))
                for block in body
                if block.bbox is not None and block.id not in inside
            )

        if going_on is not None and whole and previous == page.number - 1:
            first = min(whole, key=lambda table: table.parts[0].bbox.y0)
            header = _joins(going_on, first) if alone(first, above=True) else None
            if header is not None:
                joined = _joined(going_on, first, header)
                whole = [joined if table is first else table for table in whole]
                rest = [
                    table.model_copy(update={"parent_id": joined.id})
                    if table.parent_id == first.id
                    else table
                    for table in rest
                ]
                going_on = None
        if going_on is not None:
            done.append(going_on)
            going_on = None
        if whole:
            last = max(whole, key=lambda table: table.parts[-1].bbox.y1)
            if alone(last, above=False):
                going_on = last
                whole = [table for table in whole if table is not last]
        done += [*whole, *rest]
        previous = page.number
    if going_on is not None:
        done.append(going_on)
    return sorted(done, key=lambda table: (table.parts[0].page_number, table.parts[0].bbox.y0))


# Paragraphs -----------------------------------------------------------------------------


def _right_edge(block: Block, body: Sequence[Block]) -> float:
    """Where the lines of the column of ``block`` end."""

    assert block.bbox is not None
    return max(
        other.bbox.x1
        for other in body
        if other.bbox is not None and abs(other.bbox.x0 - block.bbox.x0) <= _INDENT
    )


def _wraps(line: Block, following: Block, right: float) -> bool:
    """Whether the first word of ``following`` had no room after ``line``."""

    box, after = line.bbox, following.bbox
    assert box is not None and after is not None
    word = following.text.split()[0]
    letter = (after.x1 - after.x0) / max(1, len(following.text))
    # Letters do not have the same width: a word may be wider than its share.
    return box.x1 + 1.3 * (len(word) + 1) * letter >= right - 0.005


def _next_to(line: Block, following: Block) -> bool:
    """Whether two lines of a page are neighbours in one paragraph."""

    box, after = line.bbox, following.bbox
    assert box is not None and after is not None
    size, other = box.y1 - box.y0, after.y1 - after.y0
    gap = after.y0 - box.y1
    return (
        abs(after.x0 - box.x0) <= _INDENT
        and min(size, other) > 0.6 * max(size, other)
        and -0.5 * size <= gap <= _LINE_GAP * max(size, other)
        and not _LIST_ITEM.match(following.text)
    )


def _goes_on(last: Block, first: Block, right: float) -> bool:
    """Whether a sentence started by ``last`` goes on in ``first``, elsewhere."""

    end, start = last.text.rstrip(), first.text.lstrip()
    return (
        not end.endswith((".", "!", "?", ":", ";"))
        and start[:1].islower()
        and not _LIST_ITEM.match(start)
        and not last.metadata.get("turned")
        and not first.metadata.get("turned")
        and _wraps(last, first, right)
    )


def _over_the_page(last: Block, first: Block) -> bool:
    assert last.bbox is not None and first.bbox is not None
    return last.bbox.y1 > 0.6 and first.bbox.y0 < 0.4


def _next_column(last: Block, first: Block) -> bool:
    """Whether ``first`` is at the top of the column on the right of ``last``."""

    assert last.bbox is not None and first.bbox is not None
    return first.bbox.x0 >= last.bbox.x1 - _SAME_PLACE and first.bbox.y1 < last.bbox.y0


def _same_paragraph(line: Block, following: Block, body: Sequence[Block]) -> bool:
    right = _right_edge(line, body)
    if _next_column(line, following):
        return _goes_on(line, following, right)
    return _next_to(line, following) and _wraps(line, following, right)


def stitch_paragraphs(
    pages: Sequence[Page], tables: Sequence[Table], running: dict[str, Running]
) -> list[Passage]:
    """Paragraphs that go on over the next page.

    A passage holds the lines that surely belong together. Where that is not sure,
    for example when a sentence ends with the column, it starts or stops there.
    """

    in_table = {name for table in tables for cell in table.cells for name in cell.block_ids}
    in_table |= {name for table in tables for part in table.parts for name in part.repeated_header}
    passages: list[list[tuple[int, list[Block]]]] = []
    for page, following in zip(pages, pages[1:], strict=False):
        before, after = _body(page, running), _body(following, running)
        if following.number != page.number + 1 or not before or not after:
            continue
        last, first = before[-1], after[0]
        if last.id in in_table or first.id in in_table:
            continue
        if not _over_the_page(last, first) or not _goes_on(
            last, first, _right_edge(last, before)
        ):
            continue
        head = [last]
        for line in reversed(before[:-1]):
            if line.id in in_table or not _same_paragraph(line, head[0], before):
                break
            head.insert(0, line)
        tail = [first]
        for line in after[1:]:
            if line.id in in_table or not _same_paragraph(tail[-1], line, after):
                break
            tail.append(line)
        if passages and passages[-1][-1][1][-1].id == last.id:
            passages[-1].append((following.number, tail))
        else:
            passages.append([(page.number, head), (following.number, tail)])
    return [
        Passage(
            text=join_lines([block.text.strip() for _, lines in parts for block in lines]),
            fragments=[
                PassageFragment(page_number=number, block_ids=[block.id for block in lines])
                for number, lines in parts
            ],
        )
        for parts in passages
    ]


def mark_running(document: Document, running: dict[str, Running]) -> list[Page]:
    """Pages whose headers and footers say what they are."""

    return [
        page.model_copy(
            update={
                "blocks": [
                    block.model_copy(
                        update={"metadata": {**block.metadata, "running": running[block.id]}}
                    )
                    if block.id in running
                    else block
                    for block in page.blocks
                ]
            }
        )
        for page in document.pages
    ]
