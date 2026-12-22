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

from snail.domain.models import BBox, Block, Document
from snail.pipeline.base import PipelineContext

SPANNER_WIDTH = 0.60
COLUMN_GAP = 0.03
MIN_BLOCKS_PER_COLUMN = 2


@dataclass(frozen=True)
class _Item:
    index: int
    block: Block
    bbox: BBox


def _order_segment(
    items: list[_Item],
    *,
    column_gap: float,
    min_blocks_per_column: int,
) -> list[_Item]:
    if len(items) <= 1:
        return list(items)

    by_x = sorted(items, key=lambda item: (item.bbox.x0, item.bbox.y0, item.index))
    clusters: list[list[_Item]] = []
    current: list[_Item] = []
    current_max_x1 = 0.0
    for item in by_x:
        if current and item.bbox.x0 > current_max_x1 + column_gap:
            clusters.append(current)
            current = [item]
            current_max_x1 = item.bbox.x1
        else:
            current.append(item)
            current_max_x1 = max(current_max_x1, item.bbox.x1)
    if current:
        clusters.append(current)

    if len(clusters) >= 2 and all(
        len(cluster) >= min_blocks_per_column for cluster in clusters
    ):
        ordered: list[_Item] = []
        for cluster in clusters:
            ordered.extend(
                sorted(cluster, key=lambda item: (item.bbox.y0, item.bbox.x0, item.index))
            )
        return ordered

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
    """Return a copy of ``document`` with reading order assigned per page."""

    pages = [
        page.model_copy(update={"blocks": order_page_blocks(page.blocks)})
        for page in document.pages
    ]
    return document.model_copy(update={"pages": pages})


@dataclass
class LayoutStage:
    """Pipeline stage applying the baseline layout ordering."""

    name: str = "layout"

    def run(self, context: PipelineContext) -> PipelineContext:
        return context.model_copy(
            update={"document": reconstruct_layout(context.document)}
        )
