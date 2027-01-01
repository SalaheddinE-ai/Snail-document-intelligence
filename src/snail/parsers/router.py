"""Per-page parser router with explicit, recorded fallback.

The router runs the configured engines (digital text, OCR, an optional vision model) over the
source blob and checks each page for a minimum amount of usable text. Pages
below that threshold are replaced by the first fallback engine that produces a
usable version of the same page. Every decision and failed attempt is recorded
in ``Document.metadata["routing"]`` and surfaced in the pipeline's parse stage.

Safety rules:

- Total failure raises ``ParserRoutingError``; an empty document is never
  returned as success.
- A page without text (blank, or only a drawing) does not reject the document:
  it is listed in ``metadata["pages_without_text"]``. When an engine failed on
  it, it is listed in ``metadata["unread_pages"]`` instead. A document without
  any usable page is still an error, unless ``allow_empty_pages`` is set.
- A page with usable text can still hold a scanned picture. The picture is read
  by the fallback engines and its lines are added to the page; when none can
  read it, the page is listed in ``metadata["unread_pages"]`` so that missing
  fields say why.
- A vision model is asked for one page at a time, and only for the pages that no
  engine before it could read, up to its ``page_limit``.
- Fallback engine parses are cached per document so a multi-page scan does not
  re-render the whole PDF once per weak page.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from snail.domain.models import BBox, Block, Document, Page
from snail.errors import ParserRoutingError, UnsupportedMediaTypeError
from snail.parsers.base import DocumentParser, SourceBlob
from snail.parsers.ocr_rapidocr import RapidOcrParser
from snail.parsers.pdf_pypdfium2 import Pypdfium2Parser

ENGINE_NAME = "parser-router"
DEFAULT_MIN_PAGE_CHARS = 20


def _text_chars(page: Page) -> int:
    """Return the number of non-whitespace characters on ``page``."""

    return sum(
        len("".join(block.text.split()))
        for block in page.blocks
    )


def _engine_info(engine: DocumentParser) -> dict[str, str]:
    return {"name": engine.name, "strategy": engine.strategy}


def _error_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _usage(document: Document, number: int) -> dict[str, Any]:
    """Time and tokens that a model needed for one page, when it says so."""

    usage = document.metadata.get("usage", {}).get(str(number))
    return {"usage": usage} if usage else {}


def _picture_blocks(read: Page, page: Page, regions: list[BBox]) -> list[Block]:
    """Keep the lines inside ``regions`` that the page does not already have."""

    return [
        block
        for block in read.blocks
        if block.bbox is not None
        and any(region.holds(block.bbox) for region in regions)
        and not any(
            known.bbox is not None and known.bbox.holds(block.bbox) for known in page.blocks
        )
    ]


@dataclass(frozen=True)
class ParserRouter:
    """Route document pages across ordered parser engines.

    ``engines`` defaults to the digital PDFium parser followed by local OCR.
    Additional engines (for example ``VisionPageParser``) can be appended and will
    be tried in order for pages that remain below the text threshold.
    """

    engines: Sequence[DocumentParser] | None = None
    min_page_chars: int = DEFAULT_MIN_PAGE_CHARS
    allow_empty_pages: bool = False

    def __post_init__(self) -> None:
        engines = (
            (Pypdfium2Parser(), RapidOcrParser())
            if self.engines is None
            else tuple(self.engines)
        )
        if not engines:
            raise ValueError("ParserRouter requires at least one parser engine")
        if self.min_page_chars < 1:
            raise ValueError("min_page_chars must be at least 1")
        object.__setattr__(self, "engines", engines)

    @property
    def name(self) -> str:
        return ENGINE_NAME

    @property
    def strategy(self) -> str:
        return "router"

    def supports(self, media_type: str) -> bool:
        assert self.engines is not None  # set in __post_init__
        return any(engine.supports(media_type) for engine in self.engines)

    def parse(self, source: SourceBlob) -> Document:
        assert self.engines is not None  # set in __post_init__
        candidates = [
            engine for engine in self.engines if engine.supports(source.media_type)
        ]
        if not candidates:
            raise UnsupportedMediaTypeError(
                f"No configured parser engine supports {source.media_type!r} "
                f"for {source.filename!r}"
            )

        results: dict[int, Document] = {}
        failures: dict[int, str] = {}
        document_fallbacks: list[dict[str, str]] = []

        base_index: int | None = None
        base_document: Document | None = None
        for index, engine in enumerate(candidates):
            try:
                parsed = engine.parse(source)
            except Exception as exc:
                error = _error_text(exc)
                failures[index] = error
                document_fallbacks.append({**_engine_info(engine), "error": error})
                continue
            results[index] = parsed
            base_index = index
            base_document = parsed
            break

        if base_index is None or base_document is None:
            summary = "; ".join(
                f"{entry['name']}: {entry['error']}" for entry in document_fallbacks
            )
            raise ParserRoutingError(
                f"All parser engines failed for {source.filename!r}: {summary}"
            )

        if base_document.page_count < 1 or not base_document.pages:
            raise ParserRoutingError(
                f"Parser {candidates[base_index].name!r} returned no pages for "
                f"{source.filename!r}"
            )
        if len(base_document.pages) != base_document.page_count:
            raise ParserRoutingError(
                f"Parser {candidates[base_index].name!r} reported "
                f"{base_document.page_count} pages but returned "
                f"{len(base_document.pages)} for {source.filename!r}"
            )

        pictures: dict[int, list[BBox]] = {
            int(number): [BBox(**box) for box in boxes]
            for number, boxes in base_document.metadata.get("unread_pictures", {}).items()
        }
        wanted = {
            page.number
            for page in base_document.pages
            if page.number in pictures or _text_chars(page) < self.min_page_chars
        }

        asked: dict[int, int] = {}

        def load_page(index: int, number: int) -> tuple[Document | None, str | None]:
            """Ask an engine that reads page by page, within its limit."""

            engine = candidates[index]
            limit = getattr(engine, "page_limit", None)
            if limit is not None and asked.get(index, 0) >= limit:
                return None, f"the limit of {limit} pages per document was reached"
            asked[index] = asked.get(index, 0) + 1
            try:
                return engine.parse_pages(source, {number}), None  # type: ignore[attr-defined]
            except Exception as exc:
                return None, _error_text(exc)

        def load_fallback(index: int, number: int) -> tuple[Document | None, str | None]:
            if getattr(candidates[index], "page_by_page", False):
                return load_page(index, number)
            if index in results:
                return results[index], None
            if index in failures:
                return None, failures[index]
            engine = candidates[index]
            only_pages = getattr(engine, "parse_pages", None)
            try:
                parsed = only_pages(source, wanted) if only_pages else engine.parse(source)
            except Exception as exc:
                error = _error_text(exc)
                failures[index] = error
                return None, error
            results[index] = parsed
            return parsed, None

        decisions: list[dict[str, Any]] = []
        selected_pages: list[Page] = []
        fallback_count = 0
        unread_pages: list[int] = []
        without_text: list[int] = []
        problems: list[str] = []

        def read_pictures(page: Page) -> tuple[Page, dict[str, Any]]:
            """Add the text of the pictures of ``page``, if an engine can read it."""

            regions = pictures[page.number]
            report: dict[str, Any] = {"count": len(regions), "added_blocks": 0}
            for index in range(base_index + 1, len(candidates)):
                parsed, error = load_fallback(index, page.number)
                read = next(
                    (item for item in parsed.pages if item.number == page.number), None
                ) if parsed is not None else None
                if read is None:
                    report["error"] = error or "the page was not returned"
                    continue
                added = _picture_blocks(read, page, regions)
                report.pop("error", None)
                report |= {"read_by": candidates[index].name, "added_blocks": len(added)}
                report |= _usage(parsed, page.number) if parsed is not None else {}
                return page.model_copy(update={"blocks": [*page.blocks, *added]}), report
            unread_pages.append(page.number)
            return page, report

        base_engine = candidates[base_index]

        for page in base_document.pages:
            primary_chars = _text_chars(page)
            primary_usable = bool(page.blocks) and primary_chars >= self.min_page_chars
            attempts: list[dict[str, Any]] = [
                {
                    **_engine_info(base_engine),
                    "outcome": "usable" if primary_usable else "insufficient_text",
                    "text_chars": primary_chars,
                }
            ]
            selected_page: Page | None = page if primary_usable else None
            selected_index = base_index
            selected_source = "primary"

            if selected_page is None:
                for index in range(base_index + 1, len(candidates)):
                    engine = candidates[index]
                    fallback_doc, fallback_error = load_fallback(index, page.number)
                    if fallback_doc is None:
                        attempts.append(
                            {
                                **_engine_info(engine),
                                "outcome": "failed",
                                "text_chars": 0,
                                "error": fallback_error,
                            }
                        )
                        continue
                    candidate_page = next(
                        (
                            item
                            for item in fallback_doc.pages
                            if item.number == page.number
                        ),
                        None,
                    )
                    if candidate_page is None:
                        attempts.append(
                            {
                                **_engine_info(engine),
                                "outcome": "missing_page",
                                "text_chars": 0,
                                "error": f"parser returned no page {page.number}",
                            }
                        )
                        continue
                    chars = _text_chars(candidate_page)
                    usable = bool(candidate_page.blocks) and chars >= self.min_page_chars
                    attempts.append(
                        {
                            **_engine_info(engine),
                            "outcome": "usable" if usable else "insufficient_text",
                            "text_chars": chars,
                            **_usage(fallback_doc, page.number),
                        }
                    )
                    if usable:
                        selected_page = candidate_page
                        selected_index = index
                        selected_source = "fallback"
                        break

            if selected_page is None and self.allow_empty_pages and not page.blocks:
                selected_page = page
                selected_index = base_index
                selected_source = "empty_allowed"

            if selected_page is None:
                selected_page = page
                selected_source = "without_text"
                summary = "; ".join(
                    f"{attempt['name']}={attempt['outcome']}" for attempt in attempts
                )
                problems.append(
                    f"Page {page.number} of {source.filename!r} has insufficient "
                    f"text ({primary_chars} < {self.min_page_chars} chars) and no "
                    f"fallback produced usable text ({summary})"
                )
                read_by_all = len(attempts) > 1 and all(
                    attempt["outcome"] == "insufficient_text" for attempt in attempts
                )
                (without_text if read_by_all else unread_pages).append(page.number)

            if selected_source == "fallback":
                fallback_count += 1
            picture_report: dict[str, Any] = {}
            if selected_source == "primary" and page.number in pictures:
                selected_page, report = read_pictures(selected_page)
                picture_report = {"pictures": report}
            selected_pages.append(selected_page)
            decisions.append(
                {
                    "page_number": page.number,
                    "selected": _engine_info(candidates[selected_index]),
                    "source": selected_source,
                    "text_chars": _text_chars(selected_page),
                    "attempts": attempts,
                    **picture_report,
                }
            )

        if len(problems) == len(base_document.pages):
            raise ParserRoutingError(problems[0])

        rules = base_document.metadata.get("rules", {})
        engine_infos = [_engine_info(engine) for engine in candidates]
        routing: dict[str, Any] = {
            "primary": {
                **_engine_info(base_engine),
                "metadata": {
                    key: value
                    for key, value in base_document.metadata.items()
                    if key != "rules"
                },
            },
            "engines": engine_infos,
            "document_fallbacks": document_fallbacks,
            "decisions": decisions,
            "fallback_count": fallback_count,
            "min_page_chars": self.min_page_chars,
            "allow_empty_pages": self.allow_empty_pages,
        }
        return base_document.model_copy(
            update={
                "pages": selected_pages,
                "metadata": {
                    "parser": ENGINE_NAME,
                    "strategy": self.strategy,
                    "engines": engine_infos,
                    "routing": routing,
                    "unread_pages": sorted(unread_pages),
                    "pages_without_text": without_text,
                    "rules": {
                        str(decision["page_number"]): rules[str(decision["page_number"])]
                        for decision in decisions
                        if decision["source"] != "fallback"
                        and str(decision["page_number"]) in rules
                    },
                },
            }
        )
