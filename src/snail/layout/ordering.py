"""Baseline column-aware reading-order reconstruction.

The algorithm favours deterministic, testable behaviour over a learned layout
model:

1. Blocks without geometry keep their relative order after positioned blocks.
2. Wide "spanner" blocks (title, footer, full-width paragraph) are processed in
   top-to-bottom order and act as anchors.
3. Between spanners, blocks are clustered by horizontal overlap. If the segment
   forms at least two real columns (each with at least two blocks), columns are
   emitted left-to-right and each column top-to-bottom; otherwise the segment is
   ordered top-to-bottom, then left-to-right.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from snail.domain.models import BBox, Block, Document, Table
from snail.layout.stitching import (
    mark_running,
    running_blocks,
    stitch_paragraphs,
    stitch_tables,
)
from snail.layout.tables import page_tables
from snail.pipeline.base import PipelineContext

SPANNER_WIDTH = 0.60
COLUMN_GAP = 0.03
MIN_BLOCKS_PER_COLUMN = 2
# Columns of running text may stand closer, but then they are many lines high.
NARROW_GAP = 0.015
MIN_LINES_NARROW = 8


@dataclass(frozen=True)
class _Item:
    index: int
    block: Block
    bbox: BBox


def _clusters(items: list[_Item], gap: float) -> list[list[_Item]]:
    """Group blocks that overlap from left to right, split where a gap is free."""

    clusters: list[list[_Item]] = []
    reach = 0.0
    for item in sorted(items, key=lambda item: (item.bbox.x0, item.bbox.y0, item.index)):
        if clusters and item.bbox.x0 <= reach + gap:
            clusters[-1].append(item)
            reach = max(reach, item.bbox.x1)
        else:
            clusters.append([item])
            reach = item.bbox.x1
    return clusters


def _order_segment(
    items: list[_Item],
    *,
    column_gap: float,
    min_blocks_per_column: int,
) -> list[_Item]:
    if len(items) <= 1:
        return list(items)

    for gap, fewest in (
        (column_gap, min_blocks_per_column),
        (min(column_gap, NARROW_GAP), max(min_blocks_per_column, MIN_LINES_NARROW)),
    ):
        clusters = _clusters(items, gap)
        if len(clusters) >= 2 and all(len(cluster) >= fewest for cluster in clusters):
            return [
                item
                for cluster in clusters
                for item in sorted(
                    cluster, key=lambda item: (item.bbox.y0, item.bbox.x0, item.index)
                )
            ]

    return sorted(items, key=lambda item: (item.bbox.y0, item.bbox.x0, item.index))


def order_blocks(
    blocks: Sequence[Block],
    *,
    spanner_width: float = SPANNER_WIDTH,
    column_gap: float = COLUMN_GAP,
    min_blocks_per_column: int = MIN_BLOCKS_PER_COLUMN,
) -> list[Block]:
    """Return blocks in deterministic reading order."""

    positioned: list[_Item] = []
    unpositioned: list[tuple[int, Block]] = []
    for index, block in enumerate(blocks):
        if block.bbox is None:
            unpositioned.append((index, block))
        else:
            positioned.append(_Item(index=index, block=block, bbox=block.bbox))

    positioned.sort(key=lambda item: (item.bbox.y0, item.bbox.x0, item.index))

    ordered: list[_Item] = []
    segment: list[_Item] = []
    for item in positioned:
        width = item.bbox.x1 - item.bbox.x0
        if width >= spanner_width:
            ordered.extend(
                _order_segment(
                    segment,
                    column_gap=column_gap,
                    min_blocks_per_column=min_blocks_per_column,
                )
            )
            segment = []
            ordered.append(item)
        else:
            segment.append(item)
    ordered.extend(
        _order_segment(
            segment,
            column_gap=column_gap,
            min_blocks_per_column=min_blocks_per_column,
        )
    )

    return [item.block for item in ordered] + [block for _, block in unpositioned]


def order_page_blocks(blocks: Sequence[Block]) -> list[Block]:
    """Order one page's blocks and assign sequential ``reading_order`` values."""

    ordered = order_blocks(blocks)
    return [
        block.model_copy(update={"reading_order": index})
        for index, block in enumerate(ordered)
    ]


def reconstruct_layout(document: Document) -> Document:
    """Return a copy of ``document`` with its reading order and structure.

    The printed lines that the parser left in ``metadata["rules"]`` are used here
    and dropped. Pages with too many lines to look for a table are listed in
    ``metadata["tables_not_read"]``.
    """

    metadata = dict(document.metadata)
    rules = metadata.pop("rules", {})
    pages = [
        page.model_copy(update={"blocks": order_page_blocks(page.blocks)})
        for page in document.pages
    ]
    tables: list[Table] = []
    not_read: list[int] = []
    for page in pages:
        key = str(page.number)
        found, complete = page_tables(page, rules.get(key))
        tables += found
        if not complete or (key in rules and rules[key] is None):
            not_read.append(page.number)
    if not_read:
        metadata["tables_not_read"] = not_read

    running = running_blocks(pages, tables)
    tables = stitch_tables(pages, tables, running)
    ordered = document.model_copy(update={"pages": pages})
    return ordered.model_copy(
        update={
            "pages": mark_running(ordered, running),
            "tables": tables,
            "passages": stitch_paragraphs(pages, tables, running),
            "metadata": metadata,
        }
    )


@dataclass
class LayoutStage:
    """Pipeline stage that orders blocks and finds tables and page breaks."""

    name: str = "layout"

    def run(self, context: PipelineContext) -> PipelineContext:
        return context.model_copy(
            update={"document": reconstruct_layout(context.document)}
        )
