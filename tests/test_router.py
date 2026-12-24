"""Per-page parser router and fallback-policy tests (SNL-201)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from conftest import write_pdf

from snail.domain.models import BBox, Block, Document, Page
from snail.errors import DocumentParseError, ParserRoutingError, UnsupportedMediaTypeError
from snail.parsers import (
    DocumentParser,
    ParserRouter,
    Pypdfium2Parser,
    SourceBlob,
)

_LONG_TEXT = "Synthetic page content with enough characters for the router."
_OCR_TEXT = "Document ID: SPC-2026-101\nTitle: Thermal Control Specification"
_VLM_TEXT = "Recovered by the vision-language adapter with enough characters."


def _source(tmp_path: Path) -> SourceBlob:
    path = tmp_path / "fixture.pdf"
    data = b"%PDF-1.4\n% synthetic router fixture\n%%EOF\n"
    path.write_bytes(data)
    return SourceBlob(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        filename=path.name,
        media_type="application/pdf",
        size_bytes=len(data),
    )


def _document(
    source: SourceBlob,
    *,
    pages: list[list[str]],
    engine: str,
    strategy: str,
) -> Document:
    built_pages = []
    for index, texts in enumerate(pages, start=1):
        blocks = [
            Block(
                page_number=index,
                text=text,
                bbox=BBox(x0=0.1, y0=0.1, x1=0.8, y1=0.12),
                engine=engine,
            )
            for text in texts
        ]
        built_pages.append(
            Page(number=index, width=612.0, height=792.0, blocks=blocks)
        )
    return Document(
        source_uri=source.path.as_uri(),
        filename=source.filename,
        media_type=source.media_type,
        sha256=source.sha256,
        page_count=len(pages),
        pages=built_pages,
        metadata={"parser": engine, "parser_version": "1.0-test"},
    )


class FakeParser:
    def __init__(
        self,
        name: str,
        strategy: str,
        pages: list[list[str]] | Exception,
        *,
        media_type: str = "application/pdf",
    ) -> None:
        self._name = name
        self._strategy = strategy
        self._pages = pages
        self._media_type = media_type
        self.calls = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def strategy(self) -> str:
        return self._strategy

    def supports(self, media_type: str) -> bool:
        return media_type.split(";", 1)[0].strip().lower() == self._media_type

    def parse(self, source: SourceBlob) -> Document:
        self.calls += 1
        if isinstance(self._pages, Exception):
            raise self._pages
        return _document(
            source,
            pages=self._pages,
            engine=self.name,
            strategy=self.strategy,
        )


def test_router_keeps_usable_primary_pages_without_fallback(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[_LONG_TEXT], [_LONG_TEXT]])
    fallback = FakeParser("ocr:test", "ocr", [[_OCR_TEXT], [_OCR_TEXT]])
    router = ParserRouter(engines=(digital, fallback))

    assert isinstance(router, DocumentParser)
    assert router.supports("application/pdf") is True
    assert router.strategy == "router"

    document = router.parse(source)

    assert fallback.calls == 0
    assert [page.number for page in document.pages] == [1, 2]
    assert all(
        block.engine == "digital:test"
        for page in document.pages
        for block in page.blocks
    )
    routing = document.metadata["routing"]
    assert routing["fallback_count"] == 0
    assert routing["primary"]["name"] == "digital:test"
    assert routing["primary"]["metadata"]["parser_version"] == "1.0-test"
    assert [decision["source"] for decision in routing["decisions"]] == [
        "primary",
        "primary",
    ]


def test_router_falls_back_per_page_and_records_attempts(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser(
        "digital:test",
        "digital",
        [[_LONG_TEXT], [], [_LONG_TEXT]],
    )
    ocr = FakeParser(
        "ocr:test",
        "ocr",
        [[_LONG_TEXT], [_OCR_TEXT], [_LONG_TEXT]],
    )
    router = ParserRouter(engines=(digital, ocr))

    document = router.parse(source)

    assert document.page_count == 3
    assert document.pages[0].blocks[0].engine == "digital:test"
    assert document.pages[1].blocks[0].engine == "ocr:test"
    assert document.pages[1].blocks[0].text == _OCR_TEXT
    assert document.pages[2].blocks[0].engine == "digital:test"
    assert ocr.calls == 1

    routing = document.metadata["routing"]
    assert routing["fallback_count"] == 1
    second = routing["decisions"][1]
    assert second["page_number"] == 2
    assert second["source"] == "fallback"
    assert second["selected"] == {"name": "ocr:test", "strategy": "ocr"}
    assert [attempt["name"] for attempt in second["attempts"]] == [
        "digital:test",
        "ocr:test",
    ]
    assert second["attempts"][0]["outcome"] == "insufficient_text"
    assert second["attempts"][1]["outcome"] == "usable"
    assert document.metadata["parser"] == "parser-router"
    assert document.metadata["strategy"] == "router"


def test_router_tries_ocr_then_vlm_when_ocr_fails_or_is_empty(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[_LONG_TEXT], []])
    ocr = FakeParser("ocr:test", "ocr", RuntimeError("OCR engine unavailable"))
    vlm = FakeParser(
        "vlm:test",
        "vlm",
        [[_LONG_TEXT], [_VLM_TEXT]],
    )
    router = ParserRouter(engines=(digital, ocr, vlm))

    document = router.parse(source)

    assert document.pages[1].blocks[0].engine == "vlm:test"
    assert document.pages[1].blocks[0].text == _VLM_TEXT
    assert ocr.calls == 1
    assert vlm.calls == 1
    decision = document.metadata["routing"]["decisions"][1]
    assert decision["source"] == "fallback"
    assert decision["selected"] == {"name": "vlm:test", "strategy": "vlm"}
    assert decision["attempts"][1]["outcome"] == "failed"
    assert "OCR engine unavailable" in decision["attempts"][1]["error"]
    assert decision["attempts"][2]["outcome"] == "usable"


def test_router_records_insufficient_ocr_before_vlm(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[_LONG_TEXT], []])
    ocr = FakeParser("ocr:test", "ocr", [[_LONG_TEXT], ["short"]])
    vlm = FakeParser("vlm:test", "vlm", [[_LONG_TEXT], [_VLM_TEXT]])

    document = ParserRouter(engines=(digital, ocr, vlm)).parse(source)

    decision = document.metadata["routing"]["decisions"][1]
    assert decision["selected"]["name"] == "vlm:test"
    assert decision["attempts"][1]["outcome"] == "insufficient_text"
    assert decision["attempts"][1]["text_chars"] == len("short")
    assert decision["attempts"][2]["outcome"] == "usable"


def test_router_caches_fallback_document_across_weak_pages(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[], [], []])
    ocr = FakeParser(
        "ocr:test",
        "ocr",
        [[_OCR_TEXT], [_OCR_TEXT], [_OCR_TEXT]],
    )

    document = ParserRouter(engines=(digital, ocr)).parse(source)

    assert ocr.calls == 1
    assert document.metadata["routing"]["fallback_count"] == 3
    assert all(
        block.engine == "ocr:test"
        for page in document.pages
        for block in page.blocks
    )


def test_a_page_without_text_does_not_reject_the_document(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[_LONG_TEXT], []])
    ocr = FakeParser("ocr:test", "ocr", [[_LONG_TEXT], []])

    document = ParserRouter(engines=(digital, ocr)).parse(source)

    assert [page.number for page in document.pages] == [1, 2]
    assert document.metadata["pages_without_text"] == [2]
    assert document.metadata["unread_pages"] == []


def test_a_page_that_no_engine_could_read_is_reported(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[_LONG_TEXT], []])
    ocr = FakeParser("ocr:test", "ocr", RuntimeError("no OCR runtime"))

    document = ParserRouter(engines=(digital, ocr)).parse(source)

    assert document.metadata["unread_pages"] == [2]
    assert document.metadata["pages_without_text"] == []


def test_router_raises_when_no_page_has_text(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[], []])
    ocr = FakeParser("ocr:test", "ocr", [[], []])

    with pytest.raises(ParserRoutingError) as exc_info:
        ParserRouter(engines=(digital, ocr)).parse(source)

    message = str(exc_info.value)
    assert "Page 1" in message
    assert "insufficient text" in message
    assert "ocr:test=insufficient_text" in message


def test_router_raises_when_all_full_document_parses_fail(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser(
        "digital:test",
        "digital",
        DocumentParseError("corrupt PDF"),
    )
    ocr = FakeParser("ocr:test", "ocr", RuntimeError("no OCR runtime"))

    with pytest.raises(ParserRoutingError) as exc_info:
        ParserRouter(engines=(digital, ocr)).parse(source)

    message = str(exc_info.value)
    assert "All parser engines failed" in message
    assert "digital:test" in message
    assert "corrupt PDF" in message
    assert "ocr:test" in message
    assert "no OCR runtime" in message


def test_router_uses_later_engine_when_primary_parse_fails(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", RuntimeError("cannot open"))
    ocr = FakeParser("ocr:test", "ocr", [[_OCR_TEXT]])
    router = ParserRouter(engines=(digital, ocr))

    document = router.parse(source)

    assert document.pages[0].blocks[0].engine == "ocr:test"
    routing = document.metadata["routing"]
    assert routing["primary"]["name"] == "ocr:test"
    assert routing["document_fallbacks"][0]["name"] == "digital:test"
    assert "cannot open" in routing["document_fallbacks"][0]["error"]
    assert routing["decisions"][0]["source"] == "primary"


def test_router_optional_empty_pages_for_blank_documents(tmp_path: Path) -> None:
    source = _source(tmp_path)
    digital = FakeParser("digital:test", "digital", [[]])
    ocr = FakeParser("ocr:test", "ocr", [[]])

    strict = ParserRouter(engines=(digital, ocr))
    with pytest.raises(ParserRoutingError):
        strict.parse(source)

    relaxed = ParserRouter(engines=(digital, ocr), allow_empty_pages=True)
    document = relaxed.parse(source)

    assert document.pages[0].blocks == []
    decision = document.metadata["routing"]["decisions"][0]
    assert decision["source"] == "empty_allowed"
    assert document.metadata["routing"]["fallback_count"] == 0


def test_router_rejects_missing_or_mismatched_pages(tmp_path: Path) -> None:
    source = _source(tmp_path)
    one_page = FakeParser("digital:test", "digital", [[_LONG_TEXT]])
    routing = ParserRouter(engines=(one_page,))

    original_parse = one_page.parse

    def mismatch_parse(src: SourceBlob) -> Document:
        document = original_parse(src)
        return document.model_copy(update={"page_count": 2})

    one_page.parse = mismatch_parse  # type: ignore[method-assign]
    with pytest.raises(ParserRoutingError, match="reported 2 pages"):
        routing.parse(source)

    no_pages = FakeParser("empty:test", "digital", [])
    with pytest.raises(ParserRoutingError, match="returned no pages"):
        ParserRouter(engines=(no_pages,)).parse(source)


def test_router_validation_unsupported_media_and_digital_only_blank_page(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError):
        ParserRouter(engines=())
    with pytest.raises(ValueError):
        ParserRouter(min_page_chars=0)

    source = _source(tmp_path)
    no_support = FakeParser("text-only:test", "digital", [[_LONG_TEXT]], media_type="text/plain")
    with pytest.raises(UnsupportedMediaTypeError):
        ParserRouter(engines=(no_support,)).parse(source)

    blank_pdf = write_pdf(tmp_path / "blank.pdf", [[]])
    data = blank_pdf.read_bytes()
    blank_source = SourceBlob(
        path=blank_pdf,
        sha256=hashlib.sha256(data).hexdigest(),
        filename=blank_pdf.name,
        media_type="application/pdf",
        size_bytes=len(data),
    )
    with pytest.raises(ParserRoutingError, match="Page 1"):
        ParserRouter(engines=(Pypdfium2Parser(),)).parse(blank_source)
