"""Command-line interface for Snail."""

from __future__ import annotations

import json
import platform
from pathlib import Path

import typer

from snail import __version__
from snail.application import build_parser, process_pdf, write_export
from snail.config import Settings
from snail.errors import SnailError
from snail.extraction import load_schema
from snail.storage.artifacts import LocalArtifactStore
from snail.storage.repository import SnailRepository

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
        "vision_model": settings.vlm_model,
        "vision_model_may_be_remote": settings.vlm_allow_remote,
    }
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command()
def parse(
    pdf: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="PDF file to parse.",
    ),
    out: Path = typer.Option(
        ...,
        "--out",
        "-o",
        help="Path for the exported JSON result.",
    ),
    schema: Path | None = typer.Option(
        None,
        "--schema",
        exists=True,
        dir_okay=False,
        readable=True,
        help="Optional JSON Schema containing x-snail-extract rules.",
    ),
    data_dir: Path | None = typer.Option(
        None,
        "--data-dir",
        help="Override SNAIL_DATA_DIR for this invocation.",
    ),
) -> None:
    """Parse a PDF, extract fields, persist the run, and export JSON."""

    settings = Settings(data_dir=data_dir) if data_dir is not None else Settings()
    try:
        extraction_schema = load_schema(schema)
        blob_store = LocalArtifactStore(settings.data_dir / "blobs")
        outcome = process_pdf(
            pdf,
            blob_store=blob_store,
            max_upload_bytes=settings.max_upload_mb * 1024 * 1024,
            parser=build_parser(settings),
            schema=extraction_schema,
        )
        repository = SnailRepository(settings.data_dir / "snail.sqlite3")
        try:
            repository.save_execution(context=outcome.context, run=outcome.run)
        finally:
            repository.close()

        if outcome.run.status != "succeeded":
            failed = next(
                (stage for stage in outcome.run.stages if stage.status == "failed"),
                None,
            )
            detail = failed.error if failed is not None else "unknown pipeline error"
            typer.echo(f"Pipeline failed: {detail}", err=True)
            raise typer.Exit(code=1)

        write_export(out, outcome)
    except (SnailError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    needs_review = sum(
        1 for field in outcome.context.extracted_fields if field.status == "needs_review"
    )
    summary = {
        "output": str(out),
        "document_id": outcome.context.document.id,
        "run_id": outcome.run.id,
        "status": outcome.run.status,
        "fields": len(outcome.context.extracted_fields),
        "needs_review": needs_review,
        "tables": len(outcome.context.document.tables),
        "unread_pages": outcome.context.document.metadata.get("unread_pages", []),
        "document_path": str(settings.data_dir / "snail.sqlite3"),
    }
    typer.echo(json.dumps(summary, sort_keys=True))


@app.command()
def review(
    data_dir: Path | None = typer.Option(
        None,
        "--data-dir",
        help="Override SNAIL_DATA_DIR for this invocation.",
    ),
) -> None:
    """List the open review items as JSON, newest document first."""

    settings = Settings(data_dir=data_dir) if data_dir is not None else Settings()
    database = settings.data_dir / "snail.sqlite3"
    if not database.is_file():
        typer.echo(f"Error: no document was parsed in {settings.data_dir}", err=True)
        raise typer.Exit(code=1)
    repository = SnailRepository(database)
    try:
        items = repository.list_open_reviews()
    finally:
        repository.close()
    typer.echo(json.dumps(items, indent=2, ensure_ascii=False))


@app.command()
def serve(
    port: int = typer.Option(8000, min=1, max=65535, help="Port on this computer."),
    data_dir: Path | None = typer.Option(
        None,
        "--data-dir",
        help="Override SNAIL_DATA_DIR for this invocation.",
    ),
) -> None:
    """Open the review workspace on this computer only (needs the 'api' extra)."""

    try:
        import uvicorn

        from snail.api import create_app
    except ImportError as exc:
        typer.echo('Error: install the review workspace with pip install -e ".[api]"', err=True)
        raise typer.Exit(code=1) from exc
    settings = Settings(data_dir=data_dir) if data_dir is not None else Settings()
    try:
        api = create_app(settings)
    except SnailError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Snail is open on http://127.0.0.1:{port}")
    # There is no login yet, so the server never listens on the network.
    uvicorn.run(api, host="127.0.0.1", port=port, log_level="warning")


@app.command()
def evaluate(
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Optional path to write the full JSON report.",
    ),
    realistic: bool = typer.Option(
        False,
        "--realistic",
        help="Use the realistic held-out documents (needs the 'ocr' extra).",
    ),
) -> None:
    """Run a golden corpus (synthetic by default) and print quality metrics."""

    from snail.evaluation.harness import run_evaluation
    from snail.evaluation.realistic import run_realistic

    report = run_realistic("held_out") if realistic else run_evaluation().to_dict()
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered + "\n", encoding="utf-8")
    typer.echo(rendered)


@app.command()
def benchmark(
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Optional path to write the full JSON benchmark report.",
    ),
    markdown: Path | None = typer.Option(
        None,
        "--markdown",
        help="Optional path to write a Markdown benchmark summary.",
    ),
    digital_only: bool = typer.Option(
        False,
        "--digital-only",
        help="Skip scanned/OCR benchmark scenarios.",
    ),
) -> None:
    """Benchmark parser scenarios on the synthetic golden corpus."""

    from snail.evaluation.benchmark import render_markdown, run_benchmark, write_report

    try:
        report = run_benchmark(include_scanned=not digital_only)
        rendered = json.dumps(report.to_dict(), indent=2, sort_keys=True)
        if out is not None:
            write_report(report, out)
        if markdown is not None:
            markdown.parent.mkdir(parents=True, exist_ok=True)
            markdown.write_text(render_markdown(report), encoding="utf-8")
    except (SnailError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(rendered)


if __name__ == "__main__":
    app()
