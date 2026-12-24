"""The review workspace in a real browser.

Uses the Chromium of Playwright, or the browser named by ``SNAIL_E2E_CHANNEL``
(for example ``msedge``).
"""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest

pytest.importorskip("playwright")
import uvicorn  # noqa: E402
from playwright.sync_api import Browser, Page, expect, sync_playwright  # noqa: E402
from test_public_documents import write_pdf  # noqa: E402

from snail.api import create_app  # noqa: E402
from snail.config import Settings  # noqa: E402
from snail.evaluation.realistic import load_realistic  # noqa: E402

pytestmark = pytest.mark.e2e
SAMPLES = {item.id: item.path for item in load_realistic()}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as play:
        browser = play.chromium.launch(channel=os.environ.get("SNAIL_E2E_CHANNEL"))
        yield browser
        browser.close()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(Settings(data_dir=tmp_path, reviewer="Rita"))
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()


@pytest.fixture
def page(browser: Browser, server: str) -> Iterator[Page]:
    context = browser.new_context(
        base_url=server, locale="en-GB", reduced_motion="reduce",
        viewport={"width": 1280, "height": 800},
    )
    page = context.new_page()
    page.set_default_timeout(6000)
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    yield page
    context.close()
    assert problems == []


def add(server: str, *names: str) -> list[str]:
    return [httpx.post(f"{server}/api/samples/{n}", timeout=60).json()["run_id"] for n in names]


def state(server: str, run: str) -> dict[str, Any]:
    fields = httpx.get(f"{server}/api/runs/{run}").json()["fields"]
    return {field["name"]: (field["status"], field["value"]) for field in fields}


def test_from_the_shell_to_a_decision_and_back(page: Page, server: str) -> None:
    sure, doubt = add(server, "dev-01", "test-07")
    page.goto("/")
    expect(page.locator("h1")).to_have_text("1 doubt to settle")
    expect(page.locator(".chamber")).to_have_count(2)
    page.locator(f".chamber[data-run='{doubt}']").click()
    expect(page.locator(".mark.on.q")).to_have_count(1)
    expect(page.locator(".paths path")).to_have_count(3 + 3)
    page.get_by_role("button", name="3 April 2026").click()
    expect(page.locator(".sum")).to_have_text("Nothing left to settle")
    assert state(server, doubt)["issue_date"] == ("edited", "2026-04-03")
    page.reload()
    expect(page.locator(".box").last).to_contain_text("Corrected")
    page.locator(".box .fld").last.click()
    page.get_by_text("History (1)").click()
    expect(page.locator("details")).to_contain_text("Rita corrected 2026-04-03")
    page.get_by_role("button", name="Back to the shell").click()
    expect(page.locator("h1")).to_have_text("Nothing left to settle")
    assert state(server, sure)["title"][0] == "proposed"


def test_pointing_at_the_page_then_undoing_everything(
    page: Page, server: str, tmp_path: Path
) -> None:
    lines = ("BIL-2026-012", "Boiler start-up checklist", "E", "2026-06-08")  # no label
    drawn = (f"BT /F 14 Tf 80 {700 - 60 * n} Td ({text}) Tj ET" for n, text in enumerate(lines))
    page.goto("/")
    page.set_input_files("input[type=file]", write_pdf(tmp_path / "bare.pdf", " ".join(drawn)))
    expect(page.locator("h1")).to_have_text("4 doubts to settle", timeout=30_000)
    (run,) = [item["run_id"] for item in httpx.get(f"{server}/api/documents").json()["documents"]]
    page.goto(f"/#/document/{run}")
    for left, text in zip(("3 doubts", "2 doubts", "1 doubt", "Nothing left"), lines, strict=True):
        page.get_by_role("button", name=f"Use: {text}", exact=True).click()
        expect(page.locator(".sum")).to_contain_text(left)
        expect(page.locator(".mark", has_text="")).not_to_have_count(0)
        expect(page.locator(".fld b", has_text=re.compile(f"^{text}$"))).to_be_visible()
    settled = state(server, run)
    names = ("reference", "title", "revision", "issue_date")
    assert tuple(settled[name][1] for name in names) == lines
    for left in (1, 2, 3, 4):
        page.keyboard.press("Control+z")
        expect(page.locator(".sum")).to_contain_text(f"{left} doubt")
    assert {status for status, _ in state(server, run).values()} == {"needs_review"}


def test_a_wrong_line_explains_why_and_lets_the_person_write(page: Page, server: str) -> None:
    (run,) = add(server, "dev-10")
    page.goto(f"/#/document/{run}")
    page.locator("[data-field=issue_date].fld").click()
    page.locator(".ln").last.click()
    expect(page.get_by_role("alert")).to_have_text("This is not a valid value for this field.")
    page.locator("#value").fill("03/04/2026")
    page.keyboard.press("Enter")
    expect(page.get_by_role("alert")).to_contain_text("two ways")
    page.get_by_role("button", name="4 March 2026").click()
    expect(page.locator("[data-field=issue_date].fld")).to_contain_text("no place in the document")
    assert state(server, run)["issue_date"] == ("edited", "2026-03-04")


def test_absences_are_confirmed_together_and_undone_together(page: Page, server: str) -> None:
    (run,) = add(server, "test-19")
    page.goto(f"/#/document/{run}")
    page.get_by_role("button", name="Confirm the 4 absences").click()
    expect(page.locator(".sum")).to_have_text("Nothing left to settle")
    page.get_by_role("button", name="Undo").click()
    expect(page.locator(".sum")).to_have_text("4 doubts in this document")


def test_a_change_made_in_another_window_is_shown(page: Page, server: str) -> None:
    (run,) = add(server, "test-07")
    page.goto(f"/#/document/{run}")
    expect(page.locator(".box.on")).to_contain_text("Day and month may be swapped")
    body = [{"field": "issue_date", "action": "edit", "revision": 0, "value": "2026-03-04"}]
    httpx.post(f"{server}/api/runs/{run}/decisions", json=body).raise_for_status()
    page.get_by_role("button", name="3 April 2026").click()
    expect(page.locator(".message")).to_contain_text("changed in another window")
    expect(page.locator(".box.on b")).to_have_text("2026-03-04")


def test_adding_files_and_a_hostile_name(page: Page, server: str) -> None:
    page.goto("/")
    expect(page.locator("h1")).to_have_text("The shell is empty")
    pdf = SAMPLES["dev-02"].read_bytes()
    page.locator("input[type=file]").set_input_files([
        {"name": "good.pdf", "mimeType": "application/pdf", "buffer": pdf},
        {"name": "broken.pdf", "mimeType": "application/pdf", "buffer": b"nothing"},
    ])
    expect(page.locator(".message")).to_contain_text("broken.pdf")
    expect(page.locator(".docs a")).to_have_count(1)
    name = "<img src=x onerror=alert(1)>.pdf"
    headers = {"Content-Type": "application/pdf", "X-Filename": quote(name)}
    other = SAMPLES["test-07"].read_bytes()
    httpx.post(f"{server}/api/documents", content=other, headers=headers).raise_for_status()
    page.reload()
    page.locator(".docs a", has_text=name).click()
    expect(page.locator("h1")).to_have_text(name)


def test_the_keyboard_is_enough(page: Page, server: str) -> None:
    add(server, "dev-01", "test-07")
    page.goto("/")
    page.locator(".chamber").first.wait_for()
    page.locator(".chamber[tabindex='0']").focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Enter")
    expect(page.locator(".box.on .fld")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.locator(".sum")).to_have_text("Nothing left to settle")


def test_search_bands_pages_zoom_and_language(page: Page, server: str) -> None:
    add(server, "dev-01", "test-07", "test-06")
    page.goto("/")
    page.get_by_role("searchbox").fill("gasket")
    expect(page.locator(".docs a")).to_have_count(1)
    page.get_by_role("searchbox").fill("")
    page.get_by_role("button", name="Title").click()
    expect(page.locator(".docs")).to_contain_text("No document matches")
    page.get_by_role("button", name="Title").click()
    page.locator(".docs a", has_text="test-06.pdf").click()
    page.get_by_role("button", name="Next page").click()
    expect(page.locator(".view")).to_contain_text("Page 2 of 3")
    before = page.locator(".sheet").bounding_box()
    page.get_by_role("button", name="Larger").click()
    after = page.locator(".sheet").bounding_box()
    assert before and after and after["width"] > before["width"]
    with page.expect_download() as download:
        page.get_by_role("link", name="Export").click()
    exported = json.loads(Path(download.value.path()).read_text("utf-8"))
    assert exported["document"]["filename"] == "test-06.pdf"
    page.get_by_role("button", name="Back to the shell").click()
    page.get_by_role("button", name="Français").click()
    expect(page.locator("h1")).to_have_text("1 doute à trancher")
    page.reload()
    expect(page.locator("html")).to_have_attribute("lang", "fr")


def test_an_unknown_document_and_a_stopped_server(page: Page) -> None:
    page.goto("/#/document/nope")
    expect(page.locator(".message")).to_have_text(re.compile("does not exist"))
    page.route("**/api/**", lambda route: route.abort())
    page.reload()
    expect(page.locator(".message")).to_contain_text("Is it still running?")


@pytest.mark.parametrize("width", [360, 768, 1024])
def test_nothing_overflows_on_small_screens(page: Page, server: str, width: int) -> None:
    (run, _) = add(server, "test-18", "test-07")
    page.set_viewport_size({"width": width, "height": 780})
    for path in ("/", f"/#/document/{run}"):
        page.goto(path)
        page.locator(".chamber, .trace").first.wait_for()
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 0, path
