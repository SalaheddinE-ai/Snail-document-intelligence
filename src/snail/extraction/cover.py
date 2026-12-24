"""Suggest values that a document prints without any label.

Many real covers show a number, a title and a date with nothing next to them.
What is found here is offered to a person, who chooses. One case is certain
enough to be proposed: a number with its revision, alone on a line, repeated
from page to page ("PRC-0005 Rev. I").
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence

from snail.domain.models import BBox, Block
from snail.extraction.reading import Found, Label, PageReader, Piece, trimmed
from snail.extraction.values import fold

COVER_PAGES = 3
MAX_CHOICES = 4
_CODE = r"(?=[^\s]*\d)(?=[^\s]*[A-Z])[A-Z0-9#]+(?:[-/._#]+[A-Z0-9#]+)+"
_CODE_LINE = re.compile(_CODE)
_MONTHS = (
    r"jan(?:uary|vier)?|feb(?:ruary)?|fevrier|mar(?:ch|s)?|apr(?:il)?|avril|may|mai|june?|juin"
    r"|july?|juillet|aug(?:ust)?|aout|sept?(?:ember|embre)?|oct(?:ober|obre)?"
    r"|nov(?:ember|embre)?|dec(?:ember|embre)?"
)
_DATE_LINE = re.compile(
    rf"\d{{4}}-\d\d-\d\d|\d{{1,2}}([/.-])\d{{1,2}}\1(?:\d{{4}}|\d\d)"
    rf"|(?:\d{{1,2}}(?:er|st|nd|rd|th)? )?(?:{_MONTHS})\.? (?:\d{{1,2}}(?:st|nd|rd|th)?, ?)?\d{{4}}"
)
_REPLACED = re.compile(r"\b(supersed\w+|replaces|cancels|annule|remplace)\b")
_BODY = re.compile(
    r"\b(administration|agency|branch|center|company|corporation|department|directorate|division"
    r"|disclaimer|inc|institute|laborator(?:y|ies)|office|agence|centre|direction|ministere"
    r"|societe|copyright|confidentiel|page|www)\b"
)


def _height(box: BBox) -> float:
    return box.y1 - box.y0


def _middle(box: BBox) -> float:
    return (box.x0 + box.x1) / 2


def _whole_line(block: Block) -> Piece | None:
    return trimmed(block, 0, len(block.text))


def _rows(reader: PageReader) -> list[Found]:
    """Lines of the page, with the words that a scan spread out joined again."""

    rows: list[list[Block]] = []
    for block in sorted(
        (item for item in reader.blocks if item.bbox and item.text.strip()),
        key=lambda item: (item.bbox.x0 if item.bbox else 0.0),
    ):
        box = block.bbox
        assert box is not None
        for row in rows:
            last = row[-1].bbox
            assert last is not None
            size = max(_height(last), _height(box))
            shared = min(last.y1, box.y1) - max(last.y0, box.y0)
            if (
                shared >= 0.6 * min(_height(last), _height(box))
                and min(_height(last), _height(box)) > 0.6 * size
                and -0.005 <= box.x0 - last.x1 <= 4.5 * size
            ):
                row.append(block)
                break
        else:
            rows.append([block])
    lines = [
        Found(tuple(piece for block in row if (piece := _whole_line(block))), "cover")
        for row in rows
    ]
    return sorted(lines, key=lambda line: _box(line).y0)


def _box(found: Found) -> BBox:
    boxes = [piece.block.bbox for piece in found.pieces if piece.block.bbox]
    return BBox(
        x0=min(box.x0 for box in boxes),
        y0=min(box.y0 for box in boxes),
        x1=max(box.x1 for box in boxes),
        y1=max(box.y1 for box in boxes),
    )


def running_codes(
    readers: Sequence[PageReader], labels: Sequence[Label]
) -> list[tuple[Label, Found, Found]]:
    """Numbers printed with a labelled value, alone on a line of several pages.

    Returns the label with the number and the value of every page, or nothing
    when the pages do not agree.
    """

    seen: list[tuple[int, Label, Found, Found]] = []
    for index, reader in enumerate(readers):
        for block in reader.blocks:
            code = _CODE_LINE.match(block.text)
            if code is None:
                continue
            folded = fold(block.text)
            gap = re.compile(r"\s*[-–,]?\s+").match(folded, code.end())
            if gap is None:
                continue
            for label in labels:
                match = label.pattern.match(folded, gap.end())
                value = match and re.compile(r"\s*:?\s*([A-Z0-9.]{1,6})\s*").fullmatch(
                    block.text, match.end()
                )
                if value:
                    number = Found((Piece(block, 0, code.end()),), "line")
                    seen.append(
                        (index, label, number, Found((Piece(block, *value.span(1)),), "line"))
                    )
                    break
    agreed = {(label.field, code.text, value.text) for _, label, code, value in seen}
    if len(agreed) != 1 or len({index for index, *_ in seen}) < 2:
        return []
    return [(label, code, value) for _, label, code, value in seen]


def codes(readers: Sequence[PageReader]) -> list[Found]:
    """Lines of the first pages that are only a document number."""

    everywhere = Counter(
        block.text.strip() for reader in readers for block in reader.blocks
    )
    ranked: dict[str, tuple[float, Found]] = {}
    for page, reader in enumerate(readers[:COVER_PAGES]):
        for block in reader.blocks:
            piece = _whole_line(block)
            if piece is None or not _CODE_LINE.fullmatch(piece.text) or len(piece.text) < 5:
                continue
            if _DATE_LINE.fullmatch(fold(piece.text)) or reader.follows_label(block):
                continue
            score = min(everywhere[piece.text], 5) - 2 * page
            if piece.text not in ranked or ranked[piece.text][0] < score:
                ranked[piece.text] = (score, Found((piece,), "cover"))
    best = sorted(ranked.values(), key=lambda item: -item[0])
    return [found for _, found in best[:MAX_CHOICES]]


def dates(readers: Sequence[PageReader]) -> list[Found]:
    """Lines of the first pages that are only a date, complete or not."""

    for reader in readers[:COVER_PAGES]:
        rows = _rows(reader)
        old = [_box(row) for row in rows if _REPLACED.search(fold(row.text))]
        lines = [
            row
            for row in rows
            if _DATE_LINE.fullmatch(fold(row.text))
            and not any(-0.005 < _box(row).y0 - box.y1 < 2 * _height(box) for box in old)
        ]
        if lines:
            return lines[:MAX_CHOICES]
    return []


def _paragraphs(reader: PageReader) -> Iterator[Found]:
    """Lines of one size that follow each other, aligned or centred."""

    lines = _rows(reader)
    used: set[int] = set()
    for index, first in enumerate(lines):
        if index in used:
            continue
        group = [first]
        used.add(index)
        for other in range(index + 1, len(lines)):
            last, box = _box(group[-1]), _box(lines[other])
            if other in used or box.y0 < last.y1 - 0.3 * _height(last):
                continue
            size = max(_height(last), _height(box))
            if box.y0 - last.y1 > 1.8 * size:
                break
            aligned = abs(box.x0 - last.x0) < 0.012 or abs(_middle(box) - _middle(last)) < 0.04
            if aligned and min(_height(last), _height(box)) > 0.7 * size:
                if reader.is_label(lines[other].text) or len(group) == 6:
                    break
                group.append(lines[other])
                used.add(other)
        yield Found(tuple(piece for line in group for piece in line.pieces), "cover")


def titles(readers: Sequence[PageReader]) -> list[Found]:
    """The texts of the first pages that look most like a title."""

    def plain(text: str) -> str:
        return " ".join(re.findall(r"\w+", fold(text)))

    whole = [plain(" ".join(block.text for block in reader.blocks)) for reader in readers[:8]]
    ranked: dict[str, tuple[float, Found]] = {}
    for page, reader in enumerate(readers[:COVER_PAGES]):
        heights = sorted(_height(block.bbox) for block in reader.blocks if block.bbox)
        if len(heights) < 3:
            continue
        usual = heights[len(heights) // 2]
        cover = len(heights) <= 60
        for found in _paragraphs(reader):
            text = found.text
            words = plain(text)
            if (
                not re.search(r"[^\W\d_]{4}", text)
                or sum(char.isalpha() for char in text) < 5
                or _box(found).y0 > 0.8
                or any(piece.block.metadata.get("turned") for piece in found.pieces)
                or reader.is_label(text)
                or ((code := _CODE_LINE.match(text)) and len(text) - code.end() < 8)
                or _REPLACED.search(words)
                or _DATE_LINE.fullmatch(fold(text))
            ):
                continue
            sizes = [_height(piece.block.bbox) for piece in found.pieces if piece.block.bbox]
            count = len(words.split())
            repeated = count >= 3 and any(
                words in other for index, other in enumerate(whole) if index != page
            )
            score = max(sizes) / usual
            score *= 1.7 if repeated else 1.0
            score *= 1.2 if text.isupper() else 1.0
            score *= 0.6 if count < 3 else 0.5 if count > 30 or text.endswith((".", ",")) else 1.0
            score *= 0.45 if _BODY.search(words) else 1.0
            score *= 1 - 0.1 * page
            if score >= (0.9 if cover else 1.3) and (
                words not in ranked or ranked[words][0] < score
            ):
                ranked[words] = (score, found)
    best = sorted(ranked.values(), key=lambda item: -item[0])
    return [found for _, found in best[:MAX_CHOICES]]
