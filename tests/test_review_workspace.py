"""Decisions: checked, linked to the document, and never overwritten."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from snail.api import create_app
from snail.application import process_pdf
from snail.config import Settings
from snail.errors import DecisionConflictError
from snail.evaluation.realistic import load_realistic
from snail.storage.artifacts import LocalArtifactStore
from snail.storage.repository import SnailRepository

SAMPLES = {item.id: item.path for item in load_realistic()}


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(data_dir=tmp_path, reviewer="Rita", max_upload_mb=1)
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as client:
        yield client


def add(client: TestClient, name: str) -> str:
    response = client.post(f"/api/samples/{name}")
    assert response.status_code == 201, response.text
    return str(response.json()["run_id"])


def field(run: dict[str, Any], name: str) -> dict[str, Any]:
    return next(item for item in run["fields"] if item["name"] == name)


def line(run: dict[str, Any], text: str) -> str:
    return next(
        str(item["id"]) for page in run["pages"] for item in page["lines"] if text in item["text"]
    )


def decide(client: TestClient, run_id: str, *items: dict[str, Any], status: int = 200) -> Any:
    response = client.post(f"/api/runs/{run_id}/decisions", json=list(items))
    assert response.status_code == status, response.text
    return response.json()


def quotes(item: dict[str, Any]) -> list[str]:
    return [span["quote"] for span in item["evidence"]]


def test_choosing_a_day_keeps_the_link_to_the_ambiguous_date(client: TestClient) -> None:
    run_id = add(client, "test-07")
    before = field(client.get(f"/api/runs/{run_id}").json(), "issue_date")
    assert (before["reason"], before["candidates"]) == ("ambiguous", ["2026-04-03", "2026-03-04"])
    refused = decide(
        client, run_id, {"field": "issue_date", "action": "accept", "revision": 0}, status=422
    )
    assert refused["candidates"] == before["candidates"]
    edit = {"field": "issue_date", "action": "edit", "revision": 0, "value": "2026-04-03"}
    after = field(decide(client, run_id, edit), "issue_date")
    assert (after["status"], after["value"], quotes(after)) == (
        "edited", "2026-04-03", ["03/04/2026"])
    assert after["history"][0]["reviewer"] == "Rita"
    assert after["proposed"] == {"status": "needs_review", "value": "03/04/2026"}


@pytest.mark.parametrize(("name", "text", "value"), [
    ("reference", "BIL-2026-012", "BIL-2026-012"),
    ("reference", "Document No. /", "BIL-2026-012"),
    ("title", "Title /", "Boiler start-up checklist"),
    ("title", "Boiler start-up", "Boiler start-up checklist"),
    ("revision", "Rev. /", "E"),
    ("issue_date", "2026-06-08", "2026-06-08"),
])
def test_pointing_at_a_line_or_its_label_reads_the_value(
    client: TestClient, name: str, text: str, value: str
) -> None:
    run_id = add(client, "test-18")
    run = client.get(f"/api/runs/{run_id}").json()
    request = {"field": name, "action": "edit", "revision": 0, "block_id": line(run, text)}
    after = field(decide(client, run_id, request), name)
    assert (after["value"], quotes(after)) == (value, [value])


def test_a_line_that_cannot_be_the_value_is_refused(client: TestClient) -> None:
    run_id = add(client, "test-18")
    run = client.get(f"/api/runs/{run_id}").json()
    for name in ("reference", "issue_date"):
        request = {"field": name, "action": "edit", "revision": 0,
                   "block_id": line(run, "The pump")}
        assert decide(client, run_id, request, status=422)["code"] == "schema_violation"
    request = {"field": "title", "action": "edit", "revision": 0, "block_id": "nope"}
    assert decide(client, run_id, request, status=422)["code"] == "unknown_line"


def test_impossible_and_empty_values_are_refused(client: TestClient) -> None:
    run_id = add(client, "dev-10")
    date = {"field": "issue_date", "revision": 0}
    assert decide(client, run_id, {**date, "action": "accept"}, status=422)["code"] == (
        "schema_violation")
    for value in ("2026-02-30", "  ", None):
        decide(client, run_id, {**date, "action": "edit", "value": value}, status=422)
    revision = {"field": "revision", "revision": 0, "action": "accept"}
    decide(client, run_id, revision, status=422)
    typed = field(decide(client, run_id, {**date, "action": "edit", "value": "2026-01-05"}),
                  "issue_date")
    assert (typed["value"], typed["evidence"]) == ("2026-01-05", [])


def test_history_is_kept_and_an_earlier_revision_can_be_restored(client: TestClient) -> None:
    run_id = add(client, "dev-01")
    original = field(client.get(f"/api/runs/{run_id}").json(), "title")
    decide(client, run_id, {"field": "title", "action": "edit", "revision": 0, "value": "One"})
    decide(client, run_id, {"field": "title", "action": "reject", "revision": 1})
    restore = {"field": "title", "action": "restore", "revision": 2, "to_revision": 1}
    assert field(decide(client, run_id, restore), "title")["value"] == "One"
    restore |= {"revision": 3, "to_revision": 0}
    last = field(decide(client, run_id, restore), "title")
    assert [item["action"] for item in last["history"]] == ["edit", "reject", "restore", "restore"]
    assert {k: last[k] for k in ("value", "status", "evidence")} == {
        k: original[k] for k in ("value", "status", "evidence")}
    decide(client, run_id, {**restore, "revision": 4, "to_revision": 4}, status=422)


def test_a_decision_made_on_an_old_screen_is_refused(client: TestClient) -> None:
    run_id = add(client, "dev-01")
    edit = {"field": "title", "action": "edit", "revision": 0, "value": "One"}
    decide(client, run_id, edit)
    decide(client, run_id, {**edit, "value": "Two"}, status=409)


def test_several_decisions_are_recorded_together_or_not_at_all(
    client: TestClient, tmp_path: Path
) -> None:
    run_id = add(client, "test-19")
    names = ["reference", "title", "revision", "issue_date"]
    items = [{"field": name, "action": "reject", "revision": 0} for name in names]
    decide(client, run_id, *items[:3], {**items[3], "revision": 7}, status=409)
    decide(client, run_id, items[0], items[0], status=422)
    assert all(f["revision"] == 0 for f in client.get(f"/api/runs/{run_id}").json()["fields"])
    repository = SnailRepository(tmp_path / "snail.sqlite3")
    assert len(repository.list_open_reviews()) == 4
    decide(client, run_id, *items)
    assert repository.list_open_reviews() == []
    assert {item.reviewer for item in repository.get_review_items(run_id)} == {"Rita"}
    decide(client, run_id, {**items[0], "action": "restore", "revision": 1, "to_revision": 0})
    assert [item["field"] for item in repository.list_open_reviews()] == ["reference"]
    assert repository.get_fields(run_id)[0].status == "needs_review"  # the proposal is untouched
    repository.close()


def test_two_writes_of_the_same_revision_cannot_both_succeed(
    client: TestClient, tmp_path: Path
) -> None:
    run_id = add(client, "dev-01")
    repository = SnailRepository(tmp_path / "snail.sqlite3")
    decide(client, run_id, {"field": "title", "action": "accept", "revision": 0})
    (first,) = repository.get_decisions(run_id)
    other = first.model_copy(update={"field_name": "revision"})
    with pytest.raises(DecisionConflictError):
        repository.add_decisions([other, first])
    assert repository.get_decisions(run_id) == [first]
    repository.close()


def test_a_database_made_before_the_decision_log_still_opens(
    client: TestClient, tmp_path: Path
) -> None:
    run_id = add(client, "test-07")
    with sqlite3.connect(tmp_path / "snail.sqlite3") as old:
        old.execute("DROP TABLE review_decisions")
        old.execute("UPDATE runs SET metadata_json = '{}'")
        old.execute("PRAGMA user_version = 1")
    old.close()
    settings = Settings(data_dir=tmp_path, reviewer="Rita")
    again = TestClient(create_app(settings), base_url="http://localhost")
    edit = {"field": "issue_date", "action": "edit", "revision": 0}
    decide(again, run_id, {**edit, "value": "2026-02-30"}, status=422)
    decide(again, run_id, {**edit, "value": "2026-04-03"})


def test_the_export_says_what_is_unresolved(client: TestClient) -> None:
    run_id = add(client, "dev-10")
    decide(client, run_id, {"field": "revision", "action": "reject", "revision": 0, "note": "x"})
    exported = client.get(f"/api/runs/{run_id}/export").json()
    assert exported["unresolved"] == ["issue_date"]
    assert [(d["field_name"], d["note"]) for d in exported["decisions"]] == [("revision", "x")]
    assert exported["extracted_fields"][2]["status"] == "needs_review"


def test_documents_with_a_doubt_come_first_and_do_not_move(client: TestClient) -> None:
    ids = [add(client, name) for name in ("test-07", "dev-01", "dev-02")]
    order = [d["run_id"] for d in client.get("/api/documents").json()["documents"]]
    assert order == [ids[0], ids[2], ids[1]]
    edit = {"field": "issue_date", "action": "edit", "revision": 0, "value": "2026-04-03"}
    decide(client, ids[0], edit)
    after = client.get("/api/documents?limit=1").json()
    assert (after["total"], after["documents"][0]["run_id"]) == (3, ids[0])


def test_parsing_a_pdf_again_does_not_hide_its_decisions(
    client: TestClient, tmp_path: Path
) -> None:
    run_id = add(client, "dev-01")
    decide(client, run_id, {"field": "title", "action": "accept", "revision": 0})
    again = client.post("/api/samples/dev-01").json()
    assert again == {"run_id": run_id, "already_known": True}
    outcome = process_pdf(SAMPLES["dev-01"], blob_store=LocalArtifactStore(tmp_path / "blobs"),
                          max_upload_bytes=10**8)
    repository = SnailRepository(tmp_path / "snail.sqlite3")
    repository.save_execution(context=outcome.context, run=outcome.run)
    repository.close()
    assert [d["run_id"] for d in client.get("/api/documents").json()["documents"]] == [run_id]


def test_upload_and_page_pictures(client: TestClient) -> None:
    data = SAMPLES["dev-01"].read_bytes()
    pdf = {"Content-Type": "application/pdf", "X-Filename": "..%2Fplan%20%C3%A9t%C3%A9.pdf"}
    run_id = client.post("/api/documents", content=data, headers=pdf).json()["run_id"]
    assert client.get(f"/api/runs/{run_id}").json()["filename"] == "plan été.pdf"
    picture = client.get(f"/api/runs/{run_id}/pages/1?width=300")
    assert picture.headers["content-type"] == "image/webp"
    assert picture.content[8:12] == b"WEBP"
    for path in ("pages/2", "pages/0", "nothing"):
        assert client.get(f"/api/runs/{run_id}/{path}").status_code == 404
    for path in ("/api/runs/nope", "/api/runs/nope/export", "/api/runs/nope/pages/1"):
        assert client.get(path).status_code == 404
    assert client.post("/api/samples/nope").status_code == 404

    def send(content: bytes, **headers: str) -> int:
        return client.post("/api/documents", content=content, headers=pdf | headers).status_code

    assert send(b"") == send(b"not a pdf") == 422
    assert send(b"0" * (1024 * 1024 + 1)) == 413
    assert send(data, **{"Content-Type": "text/plain"}) == 415


def test_other_sites_and_other_hosts_are_refused(client: TestClient) -> None:
    run_id = add(client, "dev-01")
    body = [{"field": "title", "action": "accept", "revision": 0}]
    path = f"/api/runs/{run_id}/decisions"
    for origin in ("https://evil.example", "http://127.0.0.1:9999", "null"):
        assert client.post(path, json=body, headers={"Origin": origin}).status_code == 403
    assert client.get("/api/documents", headers={"Host": "evil.example"}).status_code == 400
    same = client.post(path, json=body, headers={"Origin": "http://127.0.0.1:8000"})
    assert same.status_code == 200
    assert "frame-ancestors 'none'" in same.headers["content-security-policy"]
