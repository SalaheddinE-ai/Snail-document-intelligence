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

MAX_EXTRA_LINES = 5
_ALIGNED = 0.012
# Largest space between two lines of one value, in line heights. OCR boxes are
# drawn around the line and leave less space than the boxes of the letters.
_LINE_GAP = 0.75
_OCR_LINE_GAP = 0.25
_CELL_BREAK = re.compile(r"\s{2,}|\t|\s\|\s")
_LABEL_LIKE = re.compile(r"[^\W\d][\w .°'’/()-]{0,34}\s?:(?!//)")
_SEPARATOR = r"(?P<sep>\s*[:=]\s*|\s+[-–—]\s+)"

# A cell that holds one of these words is the header of a table, not a value.
_HEADERS = frozenset(
    [
        "change", "changes", "changed", "date", "dates", "description", "motif", "nature",
        "page", "pages", "reason", "remarks", "status", "title", "titre", "version",
        "revision", "indice", "modifications", "objet",
    ]
)
_SIGNATURE = re.compile(
    r"\b(prepared|approved|reviewed|checked|verified|written|signed|signature|issued) ?(by|:|$)"
    r"|\b(redacteur|redige|verificateur|verifie|approbateur|approuve|controleur|visa)"
)

Place = Literal["line", "right", "below", "history", "signature", "sentence", "cover"]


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
        parts = re.split(r"\s/\s", folded)
        if len(parts) > 1:
            return all(self.is_label(part) for part in parts)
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

    def follows_label(self, block: Block) -> bool:
        """Whether the text on the left names ``block``, as in ``Contract No. | X``."""

        left = self._beside(block, left=True)
        return left is not None and bool(re.search(r"(?:\bno\.?|n°|:|#)\s*$", fold(left.text)))

    def _hanging(self, block: Block, start: int) -> Block | None:
        """The next line, when it is aligned with the value and not with its label."""

        box = block.bbox
        if box is None or not start:
            return None
        value_x = box.x0 + (box.x1 - box.x0) * start / len(block.text)
        below = [
            other
            for other in self.blocks
            if other.bbox is not None
            and box.x0 + _ALIGNED < other.bbox.x0
            and abs(other.bbox.x0 - value_x) <= 0.035
            and other.bbox.y0 > box.y0 + 0.5 * _height(box)
        ]
        return min(below, key=lambda other: other.bbox.y0 if other.bbox else 1.0, default=None)

    def continuation(self, block: Block, start: int = 0) -> tuple[list[Block], bool]:
        """Lines that go on after ``block``, and whether the end is certain.

        ``start`` is where the value begins when its label is in the same line.
        """

        if block.bbox is None:
            return [], True
        lines = [block]
        next_row = False
        while True:
            hanging = self._hanging(block, start) if len(lines) == 1 else None
            following = self._next_line(lines[-1])
            if hanging is not None and hanging.bbox is not None and (
                following is None
                or following.bbox is None
                or hanging.bbox.y0 < following.bbox.y0
            ):
                following = hanging
            if following is None:
                break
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
            # A line under the value, further right than the label, always goes on.
            hangs = start > 0 and box.x0 > lines[0].bbox.x0 + _ALIGNED if lines[0].bbox else False
            if last.x1 + 0.9 * room < right and not hangs:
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

    def _same_phrase(self, label: Block, right: Block) -> bool:
        """Whether a scan only spread out the words, as in ``SUBJECT  TERMS``."""

        box, cell = label.bbox, right.bbox
        if box is None or cell is None or label.confidence is not None:
            return False
        close = cell.x0 - box.x1 < max(0.015, 1.2 * _height(box))
        return (
            close
            and not label.text.rstrip().endswith((":", ".", "°"))
            and not right.metadata.get("ruled_above")
            and len(right.text) > 3
            and right.text.isalpha()
            and label.text.isupper() == right.text.isupper()
        )

    def _lists_changes(self, header: Block) -> bool:
        """Whether a header row is the one of a history of changes."""

        box = header.bbox
        assert box is not None
        return any(
            re.match(r"(description|nature|motif|changes?|modifications?)\b", fold(other.text))
            for other in self.blocks
            if other.bbox is not None and abs(other.bbox.y0 - box.y0) < 0.5 * _height(box)
        )

    def _in_column(self, header: Block) -> list[Block]:
        """Lines under the header of a table, whose text is centred."""

        column: list[Block] = []
        above = header.bbox
        assert above is not None
        middle, bottom, height = (above.x0 + above.x1) / 2, above.y1, _height(above)
        for block in sorted(self.blocks, key=lambda item: item.bbox.y0 if item.bbox else 1.0):
            box = block.bbox
            if box is None or box.y0 < bottom or abs((box.x0 + box.x1) / 2 - middle) > 0.02:
                continue
            if box.y0 - bottom > 4 * height or self.is_label(block.text):
                break
            column.append(block)
            bottom = box.y1
        return column

    def _whole(self, piece: Piece, place: Place) -> Found:
        if piece.end != len(piece.block.text.rstrip()):
            # Another label follows on the same line: the rest may be below.
            under = self._next_line(piece.block)
            rest = trimmed(under, 0, len(under.text)) if under is not None else None
            if under is None or rest is None or self.is_label(rest.text):
                return Found((piece,), place, cut=True)
            box, last = under.bbox, piece.block.bbox
            assert box is not None and last is not None
            near = box.y0 - last.y1 <= _LINE_GAP * max(_height(box), _height(last))
            return Found((piece, rest) if near else (piece,), place, cut=True)
        lines, certain = self.continuation(piece.block, piece.start)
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
            after = self._translated(label, folded, match.end(), last)
            if after != match.end():
                separator = re.compile(_SEPARATOR).match(folded, after, last)
            start = separator.end() if separator else after
            end = self._next_label(folded, start, last)
            value = trimmed(block, start, end)
            if value is None or not value.text.strip(" :=-"):
                if whole_block and end == last:
                    for found in self._from_cells(block, one_line, accepts):
                        if fold(found.text) not in _HEADERS:
                            yield self._signed(found, block), label
                return
            # Without a separator, "Rev. C" is a value and "Title page" is not.
            if separator or (accepts is not None and accepts(value.text)):
                found = self._short(value, "line") if one_line else self._whole(value, "line")
                if fold(found.text) not in _HEADERS:
                    yield self._signed(found, block), label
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

    def _translated(self, label: Label, folded: str, end: int, last: int) -> int:
        """Skip the same label in another language: ``Title / Titre``."""

        slash = re.compile(r"\s*/\s*").match(folded, end, last)
        if slash is None:
            return end
        for other in self._labels:
            if other.field == label.field and other.language != label.language:
                match = other.pattern.match(folded, slash.end(), last)
                if match is not None:
                    return match.end()
        return end

    def _next_label(self, folded: str, start: int, last: int) -> int:
        """Where the next ``Label:`` of the same line starts, or ``last``."""

        starts = [
            match.start()
            for label in self._labels
            for match in re.finditer(
                r"(?<=\s)" + label.pattern.pattern + r"\s*:", folded[start:last]
            )
        ]
        return start + min(starts) if starts else last

    def _signed(self, found: Found, label: Block) -> Found:
        """Mark a value whose row is a signature: ``Approved by … Date …``."""

        left = self._beside(label, left=True)
        while left is not None:
            if _SIGNATURE.search(fold(left.text)):
                return Found(found.pieces, "signature", found.cut)
            left = self._beside(left, left=True)
        return found

    def _from_cells(
        self, block: Block, one_line: bool, accepts: Callable[[str], bool] | None
    ) -> Iterator[Found]:
        right = self._beside(block)
        header_row = (
            one_line
            and right is not None
            and fold(right.text).split(" ")[0].strip(" :") in _HEADERS
            and ":" not in block.text + right.text
        )
        if right is not None and self._same_phrase(block, right):
            return
        if right is not None and not header_row and not self.is_label(right.text):
            piece = trimmed(right, 0, len(right.text))
            if piece is not None:
                yield self._short(piece, "right") if one_line else self._whole(piece, "right")
            return
        column = self._in_column(block) if header_row else self._under(block)
        if not column or self.is_label(column[0].text):
            return
        piece = trimmed(column[0], 0, len(column[0].text))
        if piece is None:
            return
        if not one_line:
            yield self._whole(piece, "below")
            return
        rows = [line for line in column if accepts is None or accepts(line.text.strip())]
        if len(rows) < 2 and not self._lists_changes(block):
            yield self._short(piece, "below")
            return
        for row in rows:
            piece = trimmed(row, 0, len(row.text))
            if piece is not None:
                yield self._short(piece, "history")


def page_readers(document: Document, labels: Sequence[Label]) -> list[PageReader]:
    """Return one reader per page, in page order."""

    pages = sorted(document.pages, key=lambda page: page.number)
    return [PageReader(page.blocks, labels) for page in pages]
