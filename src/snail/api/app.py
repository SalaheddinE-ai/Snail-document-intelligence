"""FastAPI application factory.

Only the health endpoint exists in the foundation scaffold. Document upload,
job status, review, and export endpoints are planned in the backlog; they will
be added behind explicit authentication and size-limit controls.
"""

from fastapi import FastAPI

from snail import __version__


def create_app() -> FastAPI:
    """Build the API application."""

    app = FastAPI(
        title="Snail Document Intelligence",
        version=__version__,
        description="Evidence-first document intelligence API.",
    )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Liveness probe used by local tooling and future containers."""

        return {"status": "ok", "version": __version__}

    return app


app = create_app()
