"""Find values next to their labels, the way a person reads a title block.

A parser returns lines with their position. This module answers two questions
about them: does the text go on in the next line, and which value belongs to a
label (same line, cell on the right, or cell below)?
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from snail.domain.models import BBox, Block, Document
from snail.extraction.values import fold
from snail.verification.evidence import join_lines

MAX_EXTRA_LINES = 4
_ALIGNED = 0.012
# Largest space between two lines of one value, in line heights. OCR boxes are
# drawn around the line and leave less space than the boxes of the letters.
_LINE_GAP = 0.75
_OCR_LINE_GAP = 0.25
_CELL_BREAK = re.compile(r"\s{2,}|\t|\s\|\s")
_LABEL_LIKE = re.compile(r"[^\W\d][\w .°'’/()-]{0,34}\s?:(?!//)")
_SEPARATOR = r"(?P<sep>\s*[:=]\s*|\s+[-–—]\s+)"

Place = Literal["line", "right", "below", "history", "sentence", "heading"]


@dataclass(frozen=True, slots=True)
class Piece:
    """Part of a block: ``block.text[start:end]``."""

    block: Block
    start: int
    end: int

    @property
    def text(self) -> str:
        return self.block.text[self.start : self.end]


@dataclass(frozen=True, slots=True)
class Found:
    """A possible value, in one or several pieces, and where it was."""

    pieces: tuple[Piece, ...]
    place: Place
    cut: bool = False
    """Whether the value may go on somewhere else."""

    @property
    def text(self) -> str:
        return join_lines([piece.text for piece in self.pieces])


@dataclass(frozen=True, slots=True)
class Label:
    field: str
    language: str
    pattern: re.Pattern[str]


def trimmed(block: Block, start: int, end: int) -> Piece | None:
    """Return the piece without surrounding spaces, or ``None`` when empty."""

    raw = block.text[start:end]
    if not raw.strip():
        return None
    return Piece(block, start + len(raw) - len(raw.lstrip()), end - len(raw) + len(raw.rstrip()))


def compile_labels(field: str, labels: Mapping[str, Sequence[str]]) -> list[Label]:
    """Compile the wordings of one field, longest first."""

    compiled: list[tuple[int, Label]] = []
    for language, names in labels.items():
        for name in names:
            words = [re.escape(word) for word in re.split(r"[\s.]+", fold(name)) if word]
            pattern = re.compile(r"[\s.]*".join(words) + r"(?!\w)\.?")
            compiled.append((len(name), Label(field, language, pattern)))
    compiled.sort(key=lambda item: -item[0])
    return [label for _, label in compiled]


def _height(box: BBox) -> float:
    return box.y1 - box.y0


class PageReader:
    """Geometry of the lines of one page."""

    def __init__(self, blocks: Sequence[Block], labels: Sequence[Label]) -> None:
        self.blocks = sorted(blocks, key=lambda block: block.reading_order)
        self._labels = labels

    def is_label(self, text: str) -> bool:
        """Whether ``text`` is a known label, or starts like any ``Label:``."""

        if _LABEL_LIKE.match(text):
            return True
        folded = fold(text).strip()
        return any(
            re.fullmatch(label.pattern.pattern + r"\s*:?", folded) for label in self._labels
        )

    def _next_line(self, block: Block) -> Block | None:
        """Closest line under ``block`` that starts at the same place."""

        box = block.bbox
        if box is None:
            return None
        below = [
            (other.bbox.y0, other)
            for other in self.blocks
            if other.bbox is not None
            and other is not block
            and abs(other.bbox.x0 - box.x0) <= _ALIGNED
            and other.bbox.y0 > box.y0 + 0.5 * _height(box)
        ]
        return min(below, key=lambda item: item[0])[1] if below else None

    def continuation(self, block: Block) -> tuple[list[Block], bool]:
        """Lines that go on after ``block``, and whether the end is certain."""

        if block.bbox is None:
            return [], True
        lines = [block]
        next_row = False
        while (following := self._next_line(lines[-1])) is not None:
            box, last = following.bbox, lines[-1].bbox
            assert box is not None and last is not None
            size = max(_height(last), _height(box))
            same_size = min(_height(last), _height(box)) > 0.6 * size
            gap = _LINE_GAP if following.confidence is None else _OCR_LINE_GAP
            if box.y0 - last.y1 > gap * size or not same_size:
                break
            if self.is_label(following.text) or following.metadata.get("ruled_above"):
                break
            left = self._beside(following, left=True)
            # Inside a ruled cell, only the next border ends the value.
            if left is not None and not block.metadata.get("ruled_above"):
                if not self.is_label(left.text) and self._beside(block, left=True):
                    next_row = True  # another row, or a label on two lines?
                break
            lines.append(following)
            if len(lines) > MAX_EXTRA_LINES + 1:
                break
        # A line was wrapped only if the first word of the next one had no room.
        right = max(line.bbox.x1 for line in lines if line.bbox is not None)
        kept = [block]
        for line in lines[1:]:
            last, box = kept[-1].bbox, line.bbox
            assert box is not None and last is not None
            word = line.text.split()[0] if line.text.split() else ""
            room = (len(word) + 1) * (box.x1 - box.x0) / max(1, len(line.text))
            if last.x1 + 0.9 * room < right:
                break
            kept.append(line)
        if len(kept) > MAX_EXTRA_LINES + 1:
            return [], False  # this is running text, not a value
        return kept[1:], not next_row

    def _beside(self, block: Block, *, left: bool = False) -> Block | None:
        """Closest block of the same row, on the right or on the left."""

        box = block.bbox
        if box is None:
            return None
        row = []
        for other in self.blocks:
            cell = other.bbox
            if cell is None or other is block:
                continue
            distance = box.x0 - cell.x1 if left else cell.x0 - box.x1
            if distance < -0.005:
                continue
            shared = min(box.y1, cell.y1) - max(box.y0, cell.y0)
            if shared >= 0.5 * min(_height(box), _height(cell)):
                row.append((distance, other))
        return min(row, key=lambda item: item[0])[1] if row else None

    def _under(self, block: Block) -> list[Block]:
        """Lines of the column that starts under ``block``."""

        column: list[Block] = []
        current = block
        while (following := self._next_line(current)) is not None:
            above, box = current.bbox, following.bbox
            assert above is not None and box is not None
            if box.y0 - above.y1 > 2.5 * max(_height(above), _height(box)):
                break
            column.append(following)
            current = following
        return column

    def _whole(self, piece: Piece, place: Place) -> Found:
        if piece.end != len(piece.block.text.rstrip()):
            return Found((piece,), place)
        lines, certain = self.continuation(piece.block)
        tails = [trimmed(line, 0, len(line.text)) for line in lines]
        # The spacing read by OCR is too rough to be sure that a line goes on.
        rough = bool(lines) and piece.block.confidence is not None
        cut = rough or not certain
        return Found((piece, *(tail for tail in tails if tail)), place, cut=cut)

    def _short(self, piece: Piece, place: Place) -> Found:
        """A value of one word: it only goes on after a hyphen."""

        pieces = [piece]
        if piece.end == len(piece.block.text.rstrip()):
            for line in self.continuation(piece.block)[0]:
                tail = trimmed(line, 0, len(line.text))
                if tail is None or not pieces[-1].text.endswith("-"):
                    break
                pieces.append(tail)
        return Found(tuple(pieces), place)

    def heading(self) -> Found | None:
        """The largest text of the page, when it is clearly larger."""

        sized = [(_height(block.bbox), block) for block in self.blocks if block.bbox]
        if len(sized) < 3:
            return None
        usual = sorted(height for height, _ in sized)[len(sized) // 2]
        height, block = max(sized, key=lambda item: item[0])
        piece = trimmed(block, 0, len(block.text))
        if height < 1.3 * usual or piece is None or len(piece.text) < 5:
            return None
        return self._whole(piece, "heading")

    def pointed(
        self, block: Block, *, one_line: bool, accepts: Callable[[str], bool] | None
    ) -> Found | None:
        """The value of a line that a person chose, label or not."""

        label = _LABEL_LIKE.match(block.text)
        piece = trimmed(block, label.end() if label else 0, len(block.text))
        # A person may point at the label, even a bilingual one: "Rev. / Rév.".
        only_label = label is None and all(
            self.is_label(part) for part in re.split(r"\s/\s", block.text)
        )
        if piece is None or only_label:
            return next(self._from_cells(block, one_line, accepts), None)
        if not one_line:
            return self._whole(piece, "line")
        # "Rev 5" and "issued on 2026-07-02": keep the longest end that fits.
        starts = [piece.start, *(gap.end() for gap in re.finditer(r"\s+", block.text))]
        for start in starts:
            if start < piece.start:
                continue
            value = Piece(block, start, piece.end)
            found = self._short(value, "line")
            if value.text and (accepts is None or accepts(found.text)):
                return found
        return None

    def after_labels(
        self, labels: Sequence[Label], *, one_line: bool, accepts: Callable[[str], bool] | None
    ) -> Iterator[tuple[Found, Label]]:
        """Yield what stands next to every occurrence of ``labels``."""

        for block in self.blocks:
            folded = fold(block.text)
            start = 0
            cells: list[tuple[int, int]] = []
            for gap in _CELL_BREAK.finditer(folded):
                cells.append((start, gap.start()))
                start = gap.end()
            cells.append((start, len(folded)))
            for first, last in cells:
                yield from self._in_cell(block, folded, first, last, labels, one_line, accepts)

    def _in_cell(
        self,
        block: Block,
        folded: str,
        first: int,
        last: int,
        labels: Sequence[Label],
        one_line: bool,
        accepts: Callable[[str], bool] | None,
    ) -> Iterator[tuple[Found, Label]]:
        whole_block = last == len(folded)
        for label in labels:
            match = label.pattern.match(folded, first, last)
            if match is None:
                continue
            separator = re.compile(_SEPARATOR).match(folded, match.end(), last)
            value = trimmed(block, separator.end() if separator else match.end(), last)
            if value is None or not value.text.strip(" :=-"):
                if whole_block:
                    for found in self._from_cells(block, one_line, accepts):
                        yield found, label
                return
            # Without a separator, "Rev. C" is a value and "Title page" is not.
            if separator or (accepts is not None and accepts(value.text)):
                found = self._short(value, "line") if one_line else self._whole(value, "line")
                yield found, label
            return
        for label in labels:
            for match in label.pattern.finditer(folded, first, last):
                separator = re.compile(_SEPARATOR).match(folded, match.end(), last)
                if match.start() == first or folded[match.start() - 1].isalnum() or not separator:
                    continue
                word = re.compile(r"[^\s,;)]+").match(folded, separator.end(), last)
                if word is not None:
                    piece = Piece(block, word.start(), word.end())
                    yield Found((piece,), "sentence"), label

    def _from_cells(
        self, block: Block, one_line: bool, accepts: Callable[[str], bool] | None
    ) -> Iterator[Found]:
        right = self._beside(block)
        if right is not None and not self.is_label(right.text):
            piece = trimmed(right, 0, len(right.text))
            if piece is not None:
                yield self._short(piece, "right") if one_line else self._whole(piece, "right")
            return
        column = self._under(block)
        if not column or self.is_label(column[0].text):
            return
        piece = trimmed(column[0], 0, len(column[0].text))
        if piece is None:
            return
        if not one_line:
            yield self._whole(piece, "below")
            return
        rows = [line for line in column if accepts is None or accepts(line.text.strip())]
        place: Place = "history" if len(rows) > 1 else "below"
        yield self._short(piece, place)


def page_readers(document: Document, labels: Sequence[Label]) -> list[PageReader]:
    """Return one reader per page, in page order."""

    pages = sorted(document.pages, key=lambda page: page.number)
    return [PageReader(page.blocks, labels) for page in pages]
