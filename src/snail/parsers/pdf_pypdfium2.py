"""Digital PDF parser adapter backed by pypdfium2.

License: pypdfium2 is distributed under Apache-2.0 / BSD-3-Clause (with
PDFium's BSD-style license); verified before adoption for the MIT core.

The adapter extracts text runs (segments) grouped by vertical position and
split on large horizontal gaps, so two-column lines become separate blocks with
normalized bounding boxes. Coordinates are normalized to ``[0, 1]`` with a
top-left origin.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from snail.domain.models import BBox, Block, Document, Page
from snail.errors import DocumentParseError
from snail.parsers.base import SourceBlob

ENGINE_NAME = "pypdfium2:text"

# Normalized page-space thresholds (page dimensions are 1.0).
_BASELINE_TOLERANCE = 0.004
_BASELINE_HEIGHT_FACTOR = 0.35
_HORIZONTAL_GAP_TOLERANCE = 0.03
# A gap as wide as a letter is high separates two cells, a space never is.
_GAP_PER_HEIGHT = 1.35
_MIN_GAP_POINTS = 7.0
_RULE_POINTS = 2.0
_MAX_BORDER_SEGMENTS = 16
# A page with more lines than this is a drawing, not a page of tables.
_MAX_RULES = 6000
_LINE_BREAK_HYPHEN = "\ufffe"
_MIN_PICTURE_AREA = 0.05
_MIN_TEXT_OVER_PICTURE = 20


def _package_version(distribution: str) -> str:
    try:
        return version(distribution)
    except PackageNotFoundError:  # pragma: no cover - package is a dependency
        return "unknown"


_ENGINE_VERSION = _package_version("pypdfium2")


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _normalize_box(
    left: float,
    bottom: float,
    right: float,
    top: float,
    page_width: float,
    page_height: float,
) -> BBox | None:
    if right <= left or top <= bottom:
        return None
    x0 = _clamp(left / page_width)
    x1 = _clamp(right / page_width)
    y0 = _clamp((page_height - top) / page_height)
    y1 = _clamp((page_height - bottom) / page_height)
    if x1 <= x0 or y1 <= y0:
        return None
    return BBox(x0=x0, y0=y0, x1=x1, y1=y1)


def _union_box(boxes: list[BBox]) -> BBox | None:
    if not boxes:
        return None
    return BBox(
        x0=min(box.x0 for box in boxes),
        y0=min(box.y0 for box in boxes),
        x1=max(box.x1 for box in boxes),
        y1=max(box.y1 for box in boxes),
    )


@dataclass
class _SegmentBuilder:
    """Accumulates characters belonging to one line segment/block."""

    parts: list[str] = field(default_factory=list)
    boxes: list[BBox] = field(default_factory=list)
    turned: bool = False
    """Whether the text runs up or down the page."""

    def add(self, text: str, box: BBox | None) -> None:
        self.parts.append(text)
        if box is not None:
            self.boxes.append(box)

    def baseline_y(self) -> float | None:
        # Normalized bottom edge (larger y is lower on the page). Comparing
        # baselines instead of bbox centers avoids splitting punctuation such
        # as '.' or '-' whose glyph boxes sit on the baseline.
        if not self.boxes:
            return None
        return max(box.y1 for box in self.boxes)

    def height(self) -> float:
        if not self.boxes:
            return 0.0
        return max(box.y1 for box in self.boxes) - min(box.y0 for box in self.boxes)

    def build(self) -> tuple[str, BBox | None] | None:
        text = "".join(self.parts).strip()
        if not text:
            return None
        return text, _union_box(self.boxes)


class _Rules:
    """Ruled lines of a page: a table border always separates two texts."""

    def __init__(self, page: Any, page_width: float, page_height: float) -> None:
        self._vertical: list[tuple[float, float, float]] = []
        self._horizontal: list[tuple[float, float, float]] = []
        for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]):
            if pdfium_c.FPDFPath_CountSegments(item.raw) > _MAX_BORDER_SEGMENTS:
                continue  # a drawing: its outline is not the border of a cell
            left, bottom, right, top = _bounds(item)
            x0, x1 = left / page_width, right / page_width
            y0, y1 = 1 - top / page_height, 1 - bottom / page_height
            if right - left > _RULE_POINTS and top - bottom > _RULE_POINTS:
                self._vertical += [(x0, y0, y1), (x1, y0, y1)]
                self._horizontal += [(y0, x0, x1), (y1, x0, x1)]
            elif top - bottom > _RULE_POINTS:
                self._vertical.append(((x0 + x1) / 2, y0, y1))
            elif right - left > _RULE_POINTS:
                self._horizontal.append(((y0 + y1) / 2, x0, x1))
        self._vertical.sort()
        self._horizontal.sort()

    def lines(self) -> dict[str, list[tuple[float, float, float]]] | None:
        """Lines as ``(place, start, end)``, or ``None`` when there are too many."""

        if len(self._vertical) + len(self._horizontal) > _MAX_RULES:
            return None
        return {"vertical": self._vertical, "horizontal": self._horizontal}

    @staticmethod
    def _crossed(
        rules: list[tuple[float, float, float]], low: float, high: float, at: float
    ) -> bool:
        for index in range(bisect_left(rules, (low,)), len(rules)):
            place, start, end = rules[index]
            if place > high:
                return False
            if start <= at <= end:
                return True
        return False

    def between(self, left: BBox, right: BBox) -> bool:
        """Whether a vertical line separates two boxes of the same row."""

        # A border runs along the whole text; short strokes are a decoration.
        return any(
            start <= right.y0 and end >= right.y1
            for place, start, end in self._vertical[
                bisect_left(self._vertical, (left.x1,)) : bisect_right(
                    self._vertical, (right.x0, 1.0, 1.0)
                )
            ]
        )

    def above(self, box: BBox) -> bool:
        """Whether a horizontal line runs just above ``box``."""

        reach = box.y1 - box.y0
        return self._crossed(self._horizontal, box.y0 - reach, box.y0, (box.x0 + box.x1) / 2)


def _is_turned(textpage: Any, index: int) -> bool:
    """Whether a character is written sideways, a quarter turn either way."""

    angle = float(pdfium_c.FPDFText_GetCharAngle(textpage.raw, index))
    return abs(math.sin(angle)) > 0.9


def _bounds(item: Any) -> tuple[float, ...]:
    get_bounds = getattr(item, "get_bounds", None) or item.get_pos
    return tuple(float(value) for value in get_bounds())


class _PageExtractor:
    """Convert PDFium characters into normalized text blocks for one page."""

    def __init__(self, page_width: float, page_height: float, rules: _Rules) -> None:
        self._rules = rules
        self._page_width = page_width
        self._page_height = page_height
        self._page_number = 1
        self._blocks: list[Block] = []
        self._segment = _SegmentBuilder()
        self._last_visible_box: BBox | None = None

    def flush(self) -> None:
        built = self._segment.build()
        if built is not None:
            text, bbox = built
            self._blocks.append(
                Block(
                    page_number=self._page_number,
                    kind="paragraph",
                    text=text,
                    bbox=bbox,
                    engine=ENGINE_NAME,
                    metadata=(
                        {"turned": True}
                        if self._segment.turned
                        else {"ruled_above": True}
                        if bbox and self._rules.above(bbox)
                        else {}
                    ),
                )
            )
        self._segment = _SegmentBuilder()
        self._last_visible_box = None

    def extract(self, page_number: int, textpage: Any) -> list[Block]:
        self._page_number = page_number
        char_count = int(textpage.count_chars())
        for index in range(char_count):
            text = str(textpage.get_text_range(index, 1))
            if not text:
                continue
            if text == _LINE_BREAK_HYPHEN:
                text = "-"
            if text in ("\r", "\n"):
                self.flush()
                continue
            if not text.strip():
                # Whitespace glyphs often have degenerate boxes (e.g. a
                # zero-height box at the baseline); keep the text but do not
                # use it for line/gap geometry.
                self._segment.add(text, None)
                continue

            left, bottom, right, top = (float(value) for value in textpage.get_charbox(index))
            box = _normalize_box(
                left,
                bottom,
                right,
                top,
                self._page_width,
                self._page_height,
            )

            turned = _is_turned(textpage, index)
            if turned != self._segment.turned:
                self.flush()
                self._segment.turned = turned
            elif turned:
                if self._leaves_turned_line(box):
                    self.flush()
                    self._segment.turned = True
            elif self._should_start_new_block(text, box):
                self.flush()
            self._segment.add(text, box)
            if box is not None and text.strip():
                self._last_visible_box = box

        self.flush()
        return self._blocks

    def _leaves_turned_line(self, box: BBox | None) -> bool:
        """Whether ``box`` is out of the vertical line being read."""

        last = self._last_visible_box
        if box is None or last is None:
            return False
        width = max(box.x1 - box.x0, last.x1 - last.x0)
        apart = max(box.y0 - last.y1, last.y0 - box.y1)
        return min(box.x1, last.x1) <= max(box.x0, last.x0) or apart > 2 * width

    def _should_start_new_block(self, text: str, box: BBox | None) -> bool:
        if box is None or self._last_visible_box is None:
            return False
        if not "".join(self._segment.parts).strip():
            return False

        baseline = self._segment.baseline_y()
        segment_height = self._segment.height()
        if baseline is not None and segment_height > 0:
            tolerance = max(
                _BASELINE_TOLERANCE,
                _BASELINE_HEIGHT_FACTOR * segment_height,
            )
            # An apostrophe or a quote hangs high but stays inside the line.
            inside = box.y1 <= baseline and box.y0 >= baseline - 1.3 * segment_height
            if abs(box.y1 - baseline) > tolerance and not inside:
                return True

        horizontal_gap = box.x0 - self._last_visible_box.x1
        letter = _GAP_PER_HEIGHT * segment_height * self._page_height
        limit = min(
            _HORIZONTAL_GAP_TOLERANCE, max(_MIN_GAP_POINTS, letter) / self._page_width
        )
        return horizontal_gap > limit or (
            horizontal_gap > 0 and self._rules.between(self._last_visible_box, box)
        )


def _unread_pictures(
    page: Any, blocks: list[Block], page_width: float, page_height: float
) -> list[BBox]:
    """Return the large pictures that have no text layer over them."""

    regions: list[BBox] = []
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = _bounds(item)
        box = _normalize_box(left, bottom, right, top, page_width, page_height)
        if box is None or (box.x1 - box.x0) * (box.y1 - box.y0) < _MIN_PICTURE_AREA:
            continue
        text = "".join(block.text for block in blocks if block.bbox and box.holds(block.bbox))
        if len("".join(text.split())) < _MIN_TEXT_OVER_PICTURE:
            regions.append(box)
    return regions


@dataclass(frozen=True)
class Pypdfium2Parser:
    """Parse digital PDFs into the canonical document contract."""

    @property
    def name(self) -> str:
        return ENGINE_NAME

    @property
    def strategy(self) -> str:
        return "digital"

    def supports(self, media_type: str) -> bool:
        return media_type.split(";", 1)[0].strip().lower() == "application/pdf"

    def parse(self, source: SourceBlob) -> Document:
        try:
            pdf = pdfium.PdfDocument(str(source.path))
        except Exception as exc:  # PDFium raises its own error hierarchy
            raise DocumentParseError(
                f"Could not open PDF {source.filename!r}: {exc}"
            ) from exc

        try:
            page_count = len(pdf)
            if page_count <= 0:
                raise DocumentParseError(f"PDF {source.filename!r} has no pages")
            pages: list[Page] = []
            pictures: dict[str, list[dict[str, float]]] = {}
            ruled: dict[str, dict[str, list[tuple[float, float, float]]] | None] = {}
            for page_index in range(page_count):
                page = pdf[page_index]
                try:
                    width, height = (float(v) for v in page.get_size())
                    if width <= 0 or height <= 0:
                        raise DocumentParseError(
                            f"PDF {source.filename!r} page {page_index + 1} has invalid size"
                        )
                    blocks, rules = self._extract_page_blocks(
                        page,
                        page_number=page_index + 1,
                        page_width=width,
                        page_height=height,
                    )
                    lines = rules.lines()
                    if lines is None or (lines["vertical"] and lines["horizontal"]):
                        ruled[str(page_index + 1)] = lines
                    regions = _unread_pictures(page, blocks, width, height)
                    if regions:
                        pictures[str(page_index + 1)] = [box.model_dump() for box in regions]
                finally:
                    page.close()
                pages.append(
                    Page(
                        number=page_index + 1,
                        width=width,
                        height=height,
                        blocks=blocks,
                    )
                )
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError(
                f"Failed to parse PDF {source.filename!r}: {exc}"
            ) from exc
        finally:
            pdf.close()

        return Document(
            source_uri=source.path.resolve().as_uri(),
            filename=source.filename,
            media_type=source.media_type,
            sha256=source.sha256,
            page_count=page_count,
            pages=pages,
            metadata={
                "parser": ENGINE_NAME,
                "parser_version": _ENGINE_VERSION,
                "unread_pictures": pictures,
                "rules": ruled,
            },
        )

    def _extract_page_blocks(
        self,
        page: Any,
        *,
        page_number: int,
        page_width: float,
        page_height: float,
    ) -> tuple[list[Block], _Rules]:
        textpage = page.get_textpage()
        try:
            rules = _Rules(page, page_width, page_height)
            extractor = _PageExtractor(page_width, page_height, rules)
            return extractor.extract(page_number, textpage), rules
        finally:
            textpage.close()
