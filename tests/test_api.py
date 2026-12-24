"""API smoke tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from snail import __version__
from snail.api import create_app


def test_health_endpoint() -> None:
    client = TestClient(create_app(), base_url="http://localhost")

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
