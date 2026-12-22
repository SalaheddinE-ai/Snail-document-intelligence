"""Layout reconstruction package.

M1 provides a deterministic baseline reading-order pass for position-aware
blocks. Section hierarchy, table/figure structures, and cross-page stitching
remain planned for later milestones.
"""

from snail.layout.ordering import (
    LayoutStage,
    order_blocks,
    order_page_blocks,
    reconstruct_layout,
)

__all__ = [
    "LayoutStage",
    "order_blocks",
    "order_page_blocks",
    "reconstruct_layout",
]
