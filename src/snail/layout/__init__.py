"""Layout reconstruction package.

A deterministic pass orders the blocks of each page, describes its tables, marks
headers and footers, and joins the tables and paragraphs that a page break cuts.
Section hierarchy and figures remain planned.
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
