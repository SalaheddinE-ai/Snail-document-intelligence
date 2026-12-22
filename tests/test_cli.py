"""CLI and settings tests."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from snail import __version__
from snail.cli import app
from snail.config import Settings

runner = CliRunner()


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_doctor_reads_environment_overrides(monkeypatch, tmp_path) -> None:
    data_dir = tmp_path / "snail-data"
    monkeypatch.setenv("SNAIL_DATA_DIR", str(data_dir))
    monkeypatch.setenv("SNAIL_ENVIRONMENT", "test")
    monkeypatch.setenv("SNAIL_MAX_UPLOAD_MB", "42")

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["version"] == __version__
    assert payload["environment"] == "test"
    assert payload["data_dir"] == str(data_dir.resolve())
    assert payload["data_dir_exists"] is False
    assert payload["max_upload_mb"] == 42


def test_settings_reject_invalid_upload_limit() -> None:
    try:
        Settings(max_upload_mb=0)
    except ValueError:
        pass
    else:
        raise AssertionError("max_upload_mb=0 should be rejected")
