"""Command-line interface for Snail."""

from __future__ import annotations

import json
import platform

import typer

from snail import __version__
from snail.config import Settings

app = typer.Typer(
    help="Snail — evidence-first document intelligence.",
    no_args_is_help=True,
    add_completion=False,
)


@app.command()
def version() -> None:
    """Print the installed Snail version."""

    typer.echo(__version__)


@app.command()
def doctor() -> None:
    """Print runtime and configuration diagnostics as JSON."""

    settings = Settings()
    payload = {
        "name": "snail-document-intelligence",
        "version": __version__,
        "python": platform.python_version(),
        "environment": settings.environment,
        "data_dir": str(settings.data_dir.resolve()),
        "data_dir_exists": settings.data_dir.exists(),
        "log_level": settings.log_level,
        "max_upload_mb": settings.max_upload_mb,
    }
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    app()
