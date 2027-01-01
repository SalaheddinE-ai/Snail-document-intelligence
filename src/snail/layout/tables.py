"""Find tables and describe their rows, columns and merged cells.

Two methods, from the surest to the least sure:

1. ``ruled``: the printed lines make a grid. Where a line is missing between two
   neighbours, the cell is merged. A closed shape that is not a rectangle is a
   drawing, and the grid is refused rather than guessed.
2. ``aligned``: no lines, but short texts that stay in the same three columns or
   more over three rows or more. This is a guess and is marked as such.

Blocks are never changed or moved: a cell lists the blocks that it holds.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import mean
from typing import Any

from snail.domain.models import BBox, Block, Page, Table, TableCell, TablePart
from snail.verification.evidence import join_lines

# Lines closer than this are one border, drawn twice or in several pieces.
_TOUCH_POINTS = 3.0
_MAX_LINES = 400
_MAX_SQUARES = 10_000
# A larger cell is the frame of the page around its text.
_MAX_CELL_AREA = 0.35
_MIN_FILLED = 0.25

_MIN_ALIGNED_ROWS = 3
_MIN_ALIGNED_COLUMNS = 3
_MAX_ALIGNED_LETTERS = 25
_MIN_COMPLETE_ROWS = 0.6
_MAX_ROW_GAP = 2.5


@dataclass(frozen=True, slots=True)
class _Line:
    """A straight line: its place on one axis, its extent on the other."""

    at: float
    start: float
    end: float


def _joined(raw: Sequence[Sequence[float]], across: float, along: float) -> list[_Line]:
    """Put together the pieces of the same line."""

    places: list[list[Sequence[float]]] = []
    for line in sorted(raw, key=lambda item: item[0]):
        if places and line[0] - places[-1][-1][0] <= across:
            places[-1].append(line)
        else:
            places.append([line])
    lines = []
    for pieces in places:
        at = mean(piece[0] for piece in pieces)
        extents = sorted((piece[1], piece[2]) for piece in pieces)
        start, end = extents[0]
        for low, high in extents[1:]:
            if low > end + along:
                lines.append(_Line(at, start, end))
                start, end = low, high
            else:
                end = max(end, high)
        lines.append(_Line(at, start, end))
    return lines


def _components(
    vertical: list[_Line], horizontal: list[_Line], dx: float, dy: float
) -> list[tuple[list[_Line], list[_Line]]]:
    """Groups of lines that touch each other."""

    meets: list[list[int]] = [
        [
            index
            for index, row in enumerate(horizontal)
            if line.start - dy <= row.at <= line.end + dy
            and row.start - dx <= line.at <= row.end + dx
        ]
        for line in vertical
    ]
    by_row: dict[int, list[int]] = defaultdict(list)
    for index, rows in enumerate(meets):
        for row in rows:
            by_row[row].append(index)
    seen: set[int] = set()
    groups = []
    for first in range(len(vertical)):
        if first in seen:
            continue
        seen.add(first)
        waiting = [first]
        columns: list[_Line] = []
        met: set[int] = set()
        while waiting:
            index = waiting.pop()
            columns.append(vertical[index])
            for row in meets[index]:
                if row not in met:
                    met.add(row)
                    new = [item for item in by_row[row] if item not in seen]
                    seen.update(new)
                    waiting += new
        groups.append((columns, [horizontal[row] for row in sorted(met)]))
    return groups


def _with_open_sides(lines: list[_Line], crossing: list[_Line], touch: float) -> list[_Line]:
    """Add the outer borders that many tables leave out.

    When two lines or more of the other direction go past the last border and
    stop at the same place, a column (or a row) ends there.
    """

    added = list(lines)
    for edge, outside in (
        (min(line.start for line in crossing), min(line.at for line in lines)),
        (max(line.end for line in crossing), max(line.at for line in lines)),
    ):
        reaching = [
            line for line in crossing if min(abs(line.start - edge), abs(line.end - edge)) <= touch
        ]
        if abs(edge - outside) > touch and len(reaching) >= 2:
            places = [line.at for line in reaching]
            added.append(_Line(edge, min(places), max(places)))
    return added


def _walls(lines: list[_Line]) -> tuple[list[float], list[list[_Line]]]:
    by_place: dict[float, list[_Line]] = defaultdict(list)
    for line in lines:
        by_place[line.at].append(line)
    places = sorted(by_place)
    return places, [by_place[place] for place in places]


def _text(blocks: list[Block]) -> str:
    """Text of a cell, line by line."""

    lines: list[list[Block]] = []
    for block in sorted(blocks, key=lambda item: item.bbox.y0 if item.bbox else 1.0):
        if lines and _same_row(lines[-1][0], block):
            lines[-1].append(block)
        else:
            lines.append([block])
    return join_lines(
        [
            " ".join(
                block.text.strip()
                for block in sorted(line, key=lambda item: item.bbox.x0 if item.bbox else 1.0)
            )
            for line in lines
        ]
    )


def _same_row(one: Block, other: Block) -> bool:
    a, b = one.bbox, other.bbox
    if a is None or b is None:
        return False
    shared = min(a.y1, b.y1) - max(a.y0, b.y0)
    return shared >= 0.5 * min(a.y1 - a.y0, b.y1 - b.y0)


def _ruled_table(
    page: Page, vertical: list[_Line], horizontal: list[_Line], dx: float, dy: float
) -> Table | None:
    """Read the grid that a group of lines draws, if it is one."""

    if len(horizontal) < 2:
        return None
    columns = _with_open_sides(vertical, horizontal, dx)
    rows = _with_open_sides(horizontal, columns, dy)
    xs, column_walls = _walls(columns)
    ys, row_walls = _walls(rows)
    wide, high = len(xs) - 1, len(ys) - 1
    if wide < 1 or high < 1 or wide * high > _MAX_SQUARES:
        return None

    def wall(walls: list[_Line], at: float) -> bool:
        return any(line.start <= at <= line.end for line in walls)

    # Squares of the finest grid, put together where no line separates them.
    group = list(range(wide * high))

    def root(index: int) -> int:
        while group[index] != index:
            group[index] = group[group[index]]
            index = group[index]
        return index

    is_open: set[int] = set()
    for row in range(high):
        middle_y = (ys[row] + ys[row + 1]) / 2
        for column in range(wide):
            middle_x = (xs[column] + xs[column + 1]) / 2
            square = row * wide + column
            for walls, at, edge, neighbour in (
                (column_walls[column], middle_y, column == 0, None),
                (column_walls[column + 1], middle_y, column + 1 == wide, square + 1),
                (row_walls[row], middle_x, row == 0, None),
                (row_walls[row + 1], middle_x, row + 1 == high, square + wide),
            ):
                if wall(walls, at):
                    continue
                if edge:
                    is_open.add(square)
                elif neighbour is not None:
                    group[root(square)] = root(neighbour)

    shapes: dict[int, list[int]] = defaultdict(list)
    for square in range(wide * high):
        shapes[root(square)].append(square)
    outside = {root(square) for square in is_open}

    spans: dict[int, tuple[int, int, int, int]] = {}
    for shape, squares in shapes.items():
        if shape in outside:
            continue  # beside the table, not in it
        area = sum(
            (xs[square % wide + 1] - xs[square % wide])
            * (ys[square // wide + 1] - ys[square // wide])
            for square in squares
        )
        if area > _MAX_CELL_AREA:
            continue
        top, bottom = squares[0] // wide, squares[-1] // wide + 1
        left = min(square % wide for square in squares)
        right = max(square % wide for square in squares) + 1
        if len(squares) != (bottom - top) * (right - left):
            return None
        spans[shape] = (top, left, bottom, right)

    held: dict[int, list[Block]] = defaultdict(list)
    for block in page.blocks:
        if block.bbox is None or not block.text.strip():
            continue
        x, y = (block.bbox.x0 + block.bbox.x1) / 2, (block.bbox.y0 + block.bbox.y1) / 2
        if xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]:
            square = (bisect_right(ys, y) - 1) * wide + bisect_right(xs, x) - 1
            held[root(square)].append(block)

    filled = sum(shape in held for shape in spans)
    if len(spans) < 3 or filled < max(2, _MIN_FILLED * len(spans)):
        return None
    # Keep only the borders that a cell uses.
    used_rows = sorted({edge for top, _, bottom, _ in spans.values() for edge in (top, bottom)})
    used_columns = sorted({edge for _, left, _, right in spans.values() for edge in (left, right)})
    if len(used_rows) < 3 or len(used_columns) < 3:
        return None
    row_of = {edge: index for index, edge in enumerate(used_rows)}
    column_of = {edge: index for index, edge in enumerate(used_columns)}
    cells = [
        TableCell(
            row=row_of[top],
            column=column_of[left],
            row_span=row_of[bottom] - row_of[top],
            column_span=column_of[right] - column_of[left],
            text=_text(held[shape]) if shape in held else "",
            page_number=page.number,
            bbox=_box(xs[left], ys[top], xs[right], ys[bottom]),
            block_ids=[block.id for block in held.get(shape, [])],
        )
        for shape, (top, left, bottom, right) in spans.items()
    ]
    return _table(page, "ruled", cells, len(used_rows) - 1, len(used_columns) - 1)


def _box(x0: float, y0: float, x1: float, y1: float) -> BBox:
    return BBox(
        x0=min(1.0, max(0.0, x0)),
        y0=min(1.0, max(0.0, y0)),
        x1=min(1.0, max(0.0, x1)),
        y1=min(1.0, max(0.0, y1)),
    )


def _table(page: Page, method: Any, cells: list[TableCell], rows: int, columns: int) -> Table:
    cells.sort(key=lambda cell: (cell.row, cell.column))
    return Table(
        method=method,
        row_count=rows,
        column_count=columns,
        cells=cells,
        parts=[
            TablePart(
                page_number=page.number,
                bbox=BBox(
                    x0=min(cell.bbox.x0 for cell in cells),
                    y0=min(cell.bbox.y0 for cell in cells),
                    x1=max(cell.bbox.x1 for cell in cells),
                    y1=max(cell.bbox.y1 for cell in cells),
                ),
                first_row=0,
                row_count=rows,
            )
        ],
    )


def _nested(tables: list[Table]) -> list[Table]:
    """Name the table around each table that stands in a cell."""

    def area(box: BBox) -> float:
        return (box.x1 - box.x0) * (box.y1 - box.y0)

    result = []
    for table in tables:
        box = table.parts[0].bbox
        around = [
            (area(cell.bbox), other.id)
            for other in tables
            if other is not table
            for cell in other.cells
            if cell.bbox.x0 <= box.x0
            and cell.bbox.y0 <= box.y0
            and cell.bbox.x1 >= box.x1
            and cell.bbox.y1 >= box.y1
        ]
        result.append(
            table.model_copy(update={"parent_id": min(around)[1]}) if around else table
        )
    return result


def ruled_tables(page: Page, rules: Mapping[str, Sequence[Sequence[float]]]) -> list[Table] | None:
    """Tables drawn with lines, or ``None`` when the page has too many lines."""

    dx, dy = _TOUCH_POINTS / page.width, _TOUCH_POINTS / page.height
    vertical = _joined(rules.get("vertical", ()), dx, dy)
    horizontal = _joined(rules.get("horizontal", ()), dy, dx)
    if max(len(vertical), len(horizontal)) > _MAX_LINES:
        return None
    tables = [
        table
        for columns, rows in _components(vertical, horizontal, dx, dy)
        if (table := _ruled_table(page, columns, rows, dx, dy)) is not None
    ]
    return _nested(tables)


def _fit(
    row: list[Block], columns: list[tuple[float, float]]
) -> tuple[list[int], list[tuple[float, float]]] | None:
    """Put each text of ``row`` in its own column, or ``None`` if it cannot be."""

    places: list[int] = []
    wider = list(columns)
    for block in row:
        assert block.bbox is not None
        low, high = block.bbox.x0, block.bbox.x1
        over = [
            index for index, (start, end) in enumerate(columns) if low < end and high > start
        ]
        if len(over) != 1 or over[0] in places:
            return None
        places.append(over[0])
        start, end = wider[over[0]]
        wider[over[0]] = (min(start, low), max(end, high))
    if any(wider[index][1] >= wider[index + 1][0] for index in range(len(wider) - 1)):
        return None
    return places, wider


def aligned_tables(page: Page, taken: set[str]) -> list[Table]:
    """Tables without lines, among the blocks that are not ``taken`` yet."""

    rows: list[list[Block]] = []
    for block in sorted(
        (
            block
            for block in page.blocks
            if block.bbox is not None
            and block.id not in taken
            and block.text.strip()
            and not block.metadata.get("turned")
        ),
        key=lambda item: item.bbox.y0 + item.bbox.y1 if item.bbox else 2.0,
    ):
        if rows and _same_row(rows[-1][0], block):
            rows[-1].append(block)
        else:
            rows.append([block])
    for row in rows:
        row.sort(key=lambda item: item.bbox.x0 if item.bbox else 1.0)

    tables: list[Table] = []
    first = 0
    while first < len(rows):
        columns = [(block.bbox.x0, block.bbox.x1) for block in rows[first] if block.bbox]
        placed = [list(range(len(columns)))]
        last = first
        if len(columns) >= _MIN_ALIGNED_COLUMNS:
            while last + 1 < len(rows) and len(rows[last + 1]) >= 2:
                above, below = rows[last][0].bbox, rows[last + 1][0].bbox
                assert above is not None and below is not None
                fit = _fit(rows[last + 1], columns)
                if fit is None or below.y0 - above.y1 > _MAX_ROW_GAP * (above.y1 - above.y0):
                    break
                placed.append(fit[0])
                columns = fit[1]
                last += 1
        region = rows[first : last + 1]
        complete = sum(len(row) == len(columns) for row in region)
        if (
            len(region) >= _MIN_ALIGNED_ROWS
            and complete >= _MIN_COMPLETE_ROWS * len(region)
            and mean(len(block.text) for row in region for block in row) <= _MAX_ALIGNED_LETTERS
        ):
            cells = [
                TableCell(
                    row=index,
                    column=column,
                    text=block.text.strip(),
                    page_number=page.number,
                    bbox=block.bbox,
                    block_ids=[block.id],
                )
                for index, row in enumerate(region)
                for block, column in zip(row, placed[index], strict=True)
                if block.bbox is not None
            ]
            tables.append(_table(page, "aligned", cells, len(region), len(columns)))
            first = last + 1
        else:
            first += 1
    return tables


def page_tables(
    page: Page, rules: Mapping[str, Sequence[Sequence[float]]] | None
) -> tuple[list[Table], bool]:
    """Tables of one page from top to bottom, and whether its lines were read."""

    ruled = ruled_tables(page, rules) if rules is not None else []
    found = ruled or []
    taken = {name for table in found for cell in table.cells for name in cell.block_ids}
    found = [*found, *aligned_tables(page, taken)]
    found.sort(key=lambda table: (table.parts[0].bbox.y0, table.parts[0].bbox.x0))
    return found, ruled is not None
