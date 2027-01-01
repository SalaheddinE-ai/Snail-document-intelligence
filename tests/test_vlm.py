# ruff: noqa: E501
"""Vision model adapter: nothing leaves without consent, nothing is believed blindly."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from conftest import sha256_of, write_ruled_pdf
from typer.testing import CliRunner

from snail.application import build_parser, execute_document
from snail.cli import app
from snail.config import Settings
from snail.domain.models import Document
from snail.errors import VisionModelError
from snail.parsers import (
    OpenAiVisionModel,
    ParserRouter,
    Pypdfium2Parser,
    SourceBlob,
    VisionPageParser,
    VisionReply,
)
from snail.verification import verify_evidence

# Large text drawn at the place that the answers below name.
LINES = ["Document ID: SPC-2026-101", "Title: Pump manual", "Revision: 2.1",
         "Issue date: 2026-03-14"]


def answer(*lines: tuple[str, list[int]]) -> str:
    return json.dumps({"lines": [{"text": text, "box": box} for text, box in lines]})


GOOD = answer(*[(text, [80, 115 + 25 * index, 400, 135 + 25 * index])
                for index, text in enumerate(LINES)])


class FakeModel:
    model = "fake-vision"
    server = "fixture"

    def __init__(self, text: str | Callable[[int], str] = GOOD) -> None:
        self.text = text
        self.pictures: list[bytes] = []

    def read(self, png: bytes, prompt: str) -> VisionReply:
        self.pictures.append(png)
        text = self.text if isinstance(self.text, str) else self.text(len(self.pictures))
        return VisionReply(text, 900, 80)


def source(path: Path, pages: int = 1, *, blank: tuple[int, ...] = ()) -> SourceBlob:
    write_ruled_pdf(path, [
        ([] if number in blank else [(50, 105 + 20 * i, text) for i, text in enumerate(LINES)], [])
        for number in range(1, pages + 1)
    ])
    return SourceBlob(path, sha256_of(path), path.name, "application/pdf", path.stat().st_size)


class Unreadable:
    """An OCR engine that reads only the pages it is given."""

    name = "fake:ocr"
    strategy = "ocr"

    def __init__(self, *reads: int) -> None:
        self.reads = reads

    def supports(self, media_type: str) -> bool:
        return True

    def parse(self, blob: SourceBlob) -> Document:
        document = Pypdfium2Parser().parse(blob)
        return document.model_copy(update={"metadata": {}, "pages": [
            page if page.number in self.reads else page.model_copy(update={"blocks": []})
            for page in document.pages]})


def test_lines_become_blocks_with_their_origin(tmp_path: Path) -> None:
    document = VisionPageParser(FakeModel()).parse(source(tmp_path / "a.pdf"))

    assert [block.text for block in document.pages[0].blocks] == LINES
    block = document.pages[0].blocks[0]
    assert block.bbox is not None and block.bbox.x0 == 0.08
    assert (block.engine, block.confidence) == ("vlm:page", None)
    assert block.metadata == {"generated": True, "model": "fake-vision"}
    usage = document.metadata["usage"]["1"]
    assert (usage["input_tokens"], usage["output_tokens"], usage["sent"]) == (900, 80, True)
    assert usage["latency_ms"] >= 0


@pytest.mark.parametrize("text", [
    "Here is the page: Document ID", "[]", '{"lines": [{"text": "a"}]}',
    answer(("a", [0, 0, 1200, 10])), answer(("a", [500, 0, 100, 10])), answer(("  ", [0, 0, 9, 9])),
    '{"lines": [], "tool": "delete"}', '{"lines": [{"text": 5, "box": [0, 0, 9, 9]}]}',
    '{"lines": [{"text": "a", "box": [NaN, 0, 9, 9]}]}',
])
def test_an_answer_of_another_form_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(VisionModelError, match="did not answer as asked"):
        VisionPageParser(FakeModel(text)).parse(source(tmp_path / "a.pdf"))


def test_a_code_fence_around_the_answer_is_accepted(tmp_path: Path) -> None:
    document = VisionPageParser(FakeModel(f"```json\n{GOOD}\n```")).parse(source(tmp_path / "a.pdf"))
    assert len(document.pages[0].blocks) == 4


def test_a_line_on_blank_paper_is_dropped_and_counted(tmp_path: Path) -> None:
    text = answer((LINES[0], [80, 115, 400, 135]), ("Approved", [600, 800, 900, 850]))
    document = VisionPageParser(FakeModel(text)).parse(source(tmp_path / "a.pdf"))
    assert [block.text for block in document.pages[0].blocks] == LINES[:1]
    assert document.metadata["usage"]["1"]["lines_without_ink"] == 1


def test_only_the_pages_that_nobody_read_are_sent(tmp_path: Path) -> None:
    """Page 2 is read by OCR and page 3 is blank: neither leaves the computer."""

    model = FakeModel()
    router = ParserRouter(engines=[Unreadable(), Unreadable(2), VisionPageParser(model)])
    document = router.parse(source(tmp_path / "a.pdf", 3, blank=(3,)))

    assert len(model.pictures) == 1
    decisions = document.metadata["routing"]["decisions"]
    assert [item["selected"]["name"] for item in decisions] == ["vlm:page", "fake:ocr", "fake:ocr"]
    assert decisions[0]["attempts"][-1]["usage"]["input_tokens"] == 900
    assert document.metadata["pages_without_text"] == [3]


def test_one_bad_answer_does_not_lose_the_other_pages(tmp_path: Path) -> None:
    model = FakeModel(lambda call: GOOD if call != 2 else "sorry")
    router = ParserRouter(engines=[Unreadable(), VisionPageParser(model)])
    document = router.parse(source(tmp_path / "a.pdf", 3))
    assert [bool(page.blocks) for page in document.pages] == [True, False, True]
    assert document.metadata["unread_pages"] == [2]


def test_the_number_of_pages_sent_is_limited(tmp_path: Path) -> None:
    model = FakeModel()
    router = ParserRouter(engines=[Unreadable(), VisionPageParser(model, page_limit=2)])
    document = router.parse(source(tmp_path / "a.pdf", 4))
    assert len(model.pictures) == 2
    assert document.metadata["unread_pages"] == [3, 4]
    attempt = document.metadata["routing"]["decisions"][3]["attempts"][-1]
    assert "limit of 2 pages" in attempt["error"]


def test_what_a_model_wrote_always_goes_to_a_person(tmp_path: Path) -> None:
    router = ParserRouter(engines=[Unreadable(), VisionPageParser(FakeModel())])
    outcome = execute_document(source(tmp_path / "a.pdf"), parser=router)
    fields = {field.name: field for field in outcome.context.extracted_fields}

    assert fields["reference"].value == "SPC-2026-101"
    assert {field.status for field in fields.values()} == {"needs_review"}
    assert fields["reference"].metadata["reason"] == "low_confidence"
    assert len(outcome.context.review_items) == len(fields)
    for field in fields.values():
        assert verify_evidence(outcome.context.document, field) == []


# The client -----------------------------------------------------------------------------


@contextmanager
def server(status: int = 200, body: Any = None, **headers: str) -> Iterator[tuple[str, list[Any]]]:
    seen: list[Any] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(length))))
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: Any) -> None:
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}/v1", seen
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def reply(text: Any, **choice: Any) -> dict[str, Any]:
    return {"choices": [{"message": {"content": text}, **choice}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


def test_the_client_speaks_the_openai_format() -> None:
    with server(body=reply("hello")) as (url, seen):
        answered = OpenAiVisionModel(url, "m", api_key="k-123").read(b"png", "read")
    assert answered == VisionReply("hello", 12, 3)
    path, headers, body = seen[0]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer k-123"
    assert body["model"] == "m"
    assert body["messages"][0]["content"][1]["image_url"]["url"] == "data:image/png;base64,cG5n"


def test_errors_never_repeat_the_server_or_the_key() -> None:
    cases: list[tuple[int, Any]] = [
        (500, {"error": "k-123 secret page"}), (200, b"k-123 not json"), (200, {"choices": []}),
        (200, []), (200, reply(None)), (200, reply("{", finish_reason="length")),
    ]
    for status, body in cases:
        with server(status, body) as (url, _):
            with pytest.raises(VisionModelError) as caught:
                OpenAiVisionModel(url, "m", api_key="k-123").read(b"png", "read")
            assert "k-123" not in str(caught.value) and "secret" not in str(caught.value)
    assert "k-123" not in repr(OpenAiVisionModel("http://localhost:1/v1", "m", api_key="k-123"))


def test_a_redirection_is_not_followed() -> None:
    with server(body=reply("x")) as (other, reached), server(307, {}, Location=other) as (url, _):
        with pytest.raises(VisionModelError, match="307"):
            OpenAiVisionModel(url, "m").read(b"png", "read")
        assert reached == []


def test_a_server_that_is_off_is_an_error() -> None:
    with server() as (url, _):
        pass
    with pytest.raises(VisionModelError, match="no vision model answers"):
        OpenAiVisionModel(url, "m", timeout=5).read(b"png", "read")


@pytest.mark.parametrize(("url", "remote", "message"), [
    ("https://example.com/v1", False, "another computer"),
    ("http://192.168.1.5:11434/v1", False, "another computer"),
    ("http://127.0.0.1.example.com/v1", False, "another computer"),
    ("http://example.com/v1", True, "needs https"),
    ("file:///etc/passwd", True, "http or https"),
    ("http://user:secret@localhost/v1", False, "must not hold a password"),
])
def test_addresses_that_are_refused(url: str, remote: bool, message: str) -> None:
    with pytest.raises(VisionModelError, match=message) as caught:
        OpenAiVisionModel(url, "m", allow_remote=remote)
    assert "secret" not in str(caught.value)


def test_a_remote_server_needs_consent_only() -> None:
    assert OpenAiVisionModel("https://example.com/v1", "m", allow_remote=True).server == "example.com"


# Configuration --------------------------------------------------------------------------


def test_no_vision_model_is_used_unless_configured() -> None:
    def names(settings: Settings) -> list[str]:
        return [engine.name for engine in build_parser(settings).engines or ()]

    assert names(Settings(_env_file=None)) == ["pypdfium2:text", "rapidocr:ocr"]
    local = Settings(_env_file=None, vlm_url="http://localhost:11434/v1", vlm_model="m")
    assert names(local)[-1] == "vlm:page"
    with pytest.raises(ValueError, match="go together"):
        Settings(_env_file=None, vlm_url="http://localhost:11434/v1")


def test_doctor_shows_the_model_and_hides_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNAIL_VLM_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("SNAIL_VLM_MODEL", "my-model")
    monkeypatch.setenv("SNAIL_VLM_API_KEY", "k-123")
    result = CliRunner().invoke(app, ["doctor"])
    assert json.loads(result.stdout)["vision_model"] == "my-model"
    assert "k-123" not in result.stdout


@pytest.mark.parametrize("command", ["serve", "parse"])
def test_a_refused_address_stops_the_command_with_a_reason(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SNAIL_VLM_URL", "https://example.com/v1")
    monkeypatch.setenv("SNAIL_VLM_MODEL", "my-model")
    options = [] if command == "serve" else [
        str(source(tmp_path / "a.pdf").path), "--out", str(tmp_path / "a.json")]
    result = CliRunner().invoke(app, [command, *options, "--data-dir", str(tmp_path / "data")])
    assert result.exit_code == 1
    assert "SNAIL_VLM_ALLOW_REMOTE" in result.output
