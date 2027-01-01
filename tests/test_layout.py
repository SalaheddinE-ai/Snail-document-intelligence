"""Baseline reading-order reconstruction tests (SNL-104)."""

from __future__ import annotations

from snail.domain.models import BBox, Block, Document, Page
from snail.layout.ordering import (
    LayoutStage,
    order_blocks,
    order_page_blocks,
    reconstruct_layout,
)
from snail.pipeline import PipelineContext


def _block(
    name: str,
    *,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page: int = 1,
) -> Block:
    return Block(
        id=name,
        page_number=page,
        text=name,
        bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1),
    )


def _texts(blocks: list[Block]) -> list[str]:
    return [block.text for block in blocks]


def test_plain_blocks_are_ordered_top_to_bottom() -> None:
    blocks = [
        _block("bottom", x0=0.1, y0=0.5, x1=0.4, y1=0.55),
        _block("top", x0=0.1, y0=0.1, x1=0.4, y1=0.15),
        _block("middle", x0=0.1, y0=0.3, x1=0.4, y1=0.35),
    ]

    ordered = order_blocks(blocks)

    assert _texts(ordered) == ["top", "middle", "bottom"]


def test_same_row_orders_left_to_right() -> None:
    blocks = [
        _block("right", x0=0.5, y0=0.1, x1=0.6, y1=0.12),
        _block("left", x0=0.1, y0=0.1, x1=0.2, y1=0.12),
    ]

    assert _texts(order_blocks(blocks)) == ["left", "right"]


def test_two_columns_are_emitted_column_by_column() -> None:
    blocks = [
        _block("right-top", x0=0.55, y0=0.20, x1=0.80, y1=0.22),
        _block("left-top", x0=0.10, y0=0.20, x1=0.40, y1=0.22),
        _block("right-bottom", x0=0.55, y0=0.30, x1=0.80, y1=0.32),
        _block("left-bottom", x0=0.10, y0=0.30, x1=0.40, y1=0.32),
    ]

    ordered = order_blocks(blocks)

    assert _texts(ordered) == [
        "left-top",
        "left-bottom",
        "right-top",
        "right-bottom",
    ]


def test_spanner_splits_segments_and_is_an_anchor() -> None:
    blocks = [
        _block("title", x0=0.10, y0=0.05, x1=0.90, y1=0.09),
        _block("right-top", x0=0.55, y0=0.20, x1=0.80, y1=0.22),
        _block("left-top", x0=0.10, y0=0.20, x1=0.40, y1=0.22),
        _block("right-body", x0=0.55, y0=0.40, x1=0.90, y1=0.44),
        _block("left-body", x0=0.10, y0=0.40, x1=0.45, y1=0.44),
        _block("footer", x0=0.10, y0=0.90, x1=0.90, y1=0.94),
    ]

    ordered = order_blocks(blocks)

    assert _texts(ordered) == [
        "title",
        "left-top",
        "left-body",
        "right-top",
        "right-body",
        "footer",
    ]


def test_single_block_column_falls_back_to_row_order() -> None:
    blocks = [
        _block("right", x0=0.60, y0=0.20, x1=0.80, y1=0.22),
        _block("left", x0=0.10, y0=0.30, x1=0.40, y1=0.32),
    ]

    assert _texts(order_blocks(blocks)) == ["right", "left"]


def test_ordering_is_stable_for_equal_positions() -> None:
    blocks = [
        _block("b", x0=0.2, y0=0.2, x1=0.3, y1=0.22),
        _block("a", x0=0.2, y0=0.2, x1=0.3, y1=0.22),
        _block("c", x0=0.2, y0=0.2, x1=0.3, y1=0.22),
    ]

    first = order_blocks(blocks)
    repeated = order_blocks(blocks)
    reversed_input = order_blocks(list(reversed(blocks)))

    # Ties preserve the input sequence rather than an arbitrary hash order.
    assert _texts(first) == ["b", "a", "c"]
    assert _texts(repeated) == _texts(first)
    assert _texts(reversed_input) == ["c", "a", "b"]


def test_unpositioned_blocks_keep_order_after_positioned() -> None:
    positioned = _block("positioned", x0=0.1, y0=0.5, x1=0.4, y1=0.55)
    plain_one = Block(id="plain-1", page_number=1, text="plain-1")
    plain_two = Block(id="plain-2", page_number=1, text="plain-2")

    ordered = order_blocks([plain_one, positioned, plain_two])

    assert _texts(ordered) == ["positioned", "plain-1", "plain-2"]


def test_order_page_blocks_assigns_sequential_reading_order() -> None:
    blocks = [
        _block("second", x0=0.1, y0=0.2, x1=0.4, y1=0.25),
        _block("first", x0=0.1, y0=0.1, x1=0.4, y1=0.15),
    ]

    ordered = order_page_blocks(blocks)

    assert _texts(ordered) == ["first", "second"]
    assert [block.reading_order for block in ordered] == [0, 1]


def test_reconstruct_layout_orders_each_page_independently() -> None:
    document = Document(
        source_uri="fixture://two.pdf",
        filename="two.pdf",
        media_type="application/pdf",
        sha256="c" * 64,
        page_count=2,
        pages=[
            Page(
                number=1,
                width=612,
                height=792,
                blocks=[
                    _block("p1-late", x0=0.1, y0=0.5, x1=0.4, y1=0.55, page=1),
                    _block("p1-early", x0=0.1, y0=0.1, x1=0.4, y1=0.15, page=1),
                ],
            ),
            Page(
                number=2,
                width=612,
                height=792,
                blocks=[
                    _block("p2-late", x0=0.1, y0=0.6, x1=0.4, y1=0.65, page=2),
                    _block("p2-early", x0=0.1, y0=0.2, x1=0.4, y1=0.25, page=2),
                ],
            ),
        ],
    )

    result = reconstruct_layout(document)

    assert _texts(result.pages[0].blocks) == ["p1-early", "p1-late"]
    assert _texts(result.pages[1].blocks) == ["p2-early", "p2-late"]
    assert [b.reading_order for b in result.pages[0].blocks] == [0, 1]
    assert [b.reading_order for b in result.pages[1].blocks] == [0, 1]
    assert document.pages[0].blocks[0].text == "p1-late"


def test_layout_stage_updates_context_document() -> None:
    document = Document(
        source_uri="fixture://one.pdf",
        filename="one.pdf",
        media_type="application/pdf",
        sha256="d" * 64,
        page_count=1,
        pages=[
            Page(
                number=1,
                width=612,
                height=792,
                blocks=[
                    _block("late", x0=0.1, y0=0.5, x1=0.4, y1=0.55),
                    _block("early", x0=0.1, y0=0.1, x1=0.4, y1=0.15),
                ],
            )
        ],
    )
    context = PipelineContext(document=document)

    updated = LayoutStage().run(context)

    assert updated is not context
    assert _texts(updated.document.pages[0].blocks) == ["early", "late"]
    assert _texts(document.pages[0].blocks) == ["late", "early"]


def test_columns_of_text_with_a_narrow_gutter_are_read_one_after_the_other() -> None:
    blocks = [
        Block(id=f"{side}{row}", page_number=1, text="line",
              bbox=BBox(x0=x, y0=0.1 + 0.02 * row, x1=x + 0.38, y1=0.11 + 0.02 * row))
        for row in range(8)
        for side, x in (("l", 0.1), ("r", 0.505))
    ]
    wanted = [f"{side}{row}" for side in "lr" for row in range(8)]
    assert [block.id for block in order_page_blocks(blocks)] == wanted
    # A few lines so close together are the rows of a form.
    few = [block for block in blocks if int(block.id[1]) < 3]
    assert [block.id for block in order_page_blocks(few)][:2] == ["l0", "r0"]
