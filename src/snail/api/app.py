"""FastAPI application: the review workspace and its JSON API.

There is no login yet, so only requests addressed to this computer are served,
and pages of other sites cannot send decisions or documents.
"""

from __future__ import annotations

import getpass
import io
from collections.abc import Awaitable, Callable
from pathlib import Path
from threading import Lock
from typing import Annotated, Any
from urllib.parse import unquote, urlsplit

import pypdfium2 as pdfium
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from snail import __version__
from snail.application import build_parser, execute_document, ingest_bytes
from snail.config import Settings
from snail.errors import (
    ArtifactIntegrityError,
    DecisionConflictError,
    DecisionError,
    FileTooLargeError,
    SnailError,
)
from snail.evaluation.realistic import load_realistic
from snail.review.workspace import DecisionRequest, ReviewWorkspace
from snail.storage.artifacts import LocalArtifactStore
from snail.storage.repository import SnailRepository

STATIC = Path(__file__).parent / "static"
_LOCAL_HOSTS = ["localhost", "127.0.0.1"]
_MAX_PIXELS = 12_000_000
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class _Service:
    """Open the data folder on first use, and run one PDF task at a time.

    PDFium must not be called from two threads at once.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.max_bytes = settings.max_upload_mb * 1024 * 1024
        self.blobs = LocalArtifactStore(settings.data_dir / "blobs")
        self.parser = build_parser(settings)
        self._pdf = Lock()
        self._opening = Lock()
        self._repository: SnailRepository | None = None

    @property
    def repository(self) -> SnailRepository:
        with self._opening:
            if self._repository is None:
                self._repository = SnailRepository(self.settings.data_dir / "snail.sqlite3")
            return self._repository

    @property
    def workspace(self) -> ReviewWorkspace:
        reviewer = self.settings.reviewer or getpass.getuser()
        return ReviewWorkspace(self.repository, reviewer=reviewer)

    def add(self, data: bytes, filename: str) -> dict[str, Any]:
        source = ingest_bytes(data, filename, self.blobs, max_upload_bytes=self.max_bytes)
        with self._pdf:
            known = next(
                (e for e in self.workspace.overview() if e["sha256"] == source.sha256), None
            )
            if known is not None:
                return {"run_id": known["run_id"], "already_known": True}
            outcome = execute_document(source, parser=self.parser)
        self.repository.save_execution(context=outcome.context, run=outcome.run)
        if outcome.run.status != "succeeded":
            raise SnailError("The document was read but its fields could not be extracted")
        return {"run_id": outcome.run.id, "already_known": False}

    def page_image(
        self, digest: str, number: int, width: int, turned: int = 0
    ) -> bytes | None:
        """Picture of a page, upright: ``width`` is the width once it is turned."""

        data = self.blobs.get_bytes(digest)
        with self._pdf:
            pdf = pdfium.PdfDocument(data)
            try:
                if number > len(pdf):
                    return None
                page = pdf[number - 1]
                page_width, page_height = page.get_size()
                across = page_height if turned else page_width
                scale = min(
                    width / across, (_MAX_PIXELS / (page_width * page_height)) ** 0.5
                )
                image = page.render(scale=scale).to_pil().convert("RGB")
                if turned:
                    image = image.rotate(turned, expand=True)
            finally:
                pdf.close()
        buffer = io.BytesIO()
        image.save(buffer, "WEBP", quality=80, method=1)  # three times faster than by default
        return buffer.getvalue()


def _found(value: Any) -> Any:
    if value is None:
        raise HTTPException(404, "Not found")
    return value


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API application."""

    service = _Service(settings or Settings())
    app = FastAPI(
        title="Snail Document Intelligence",
        version=__version__,
        description="Evidence-first document intelligence API.",
        docs_url=None,  # the documentation page loads scripts from another site
        redoc_url=None,
    )

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        if (
            request.method not in ("GET", "HEAD")
            and origin is not None
            and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Request from another site"}, 403)
        response = await call_next(request)
        for name, value in _HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_LOCAL_HOSTS)

    @app.exception_handler(SnailError)
    def refused(_: Request, exc: SnailError) -> JSONResponse:
        body: dict[str, Any] = {"detail": str(exc)}
        if isinstance(exc, DecisionError):
            body |= {"code": exc.code, "candidates": list(exc.candidates)}
        status = 422
        if isinstance(exc, DecisionConflictError):
            status = 409
        elif isinstance(exc, FileTooLargeError):
            status = 413
        elif isinstance(exc, ArtifactIntegrityError):
            status = 500
        return JSONResponse(body, status)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Liveness probe used by local tooling and future containers."""

        return {"status": "ok", "version": __version__}

    @app.get("/api/documents", tags=["review"])
    def documents(
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
    ) -> dict[str, Any]:
        """The documents, those with a doubt first."""

        entries = service.workspace.overview()
        return {"total": len(entries), "documents": entries[offset : offset + limit]}

    @app.post("/api/documents", status_code=201, tags=["review"])
    async def add_document(request: Request) -> dict[str, Any]:
        """Read a PDF sent as the body; ``X-Filename`` is its percent-encoded name."""

        if request.headers.get("content-type", "").split(";")[0] != "application/pdf":
            raise HTTPException(415, "Only PDF files are supported")
        name = unquote(request.headers.get("x-filename", "")).replace("\\", "/")
        name = "".join(char for char in name.split("/")[-1] if char.isprintable())[-200:]
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > service.max_bytes:
                raise FileTooLargeError(
                    f"The file is larger than {service.settings.max_upload_mb} MB"
                )
        return await run_in_threadpool(service.add, bytes(data), name or "document.pdf")

    @app.get("/api/samples", tags=["review"])
    def samples() -> list[str]:
        """The fictional documents that come with Snail."""

        return [item.id for item in load_realistic()]

    @app.post("/api/samples/{sample_id}", status_code=201, tags=["review"])
    def add_sample(sample_id: str) -> dict[str, Any]:
        """Read one of the fictional documents."""

        path = _found(next((s.path for s in load_realistic() if s.id == sample_id), None))
        return service.add(path.read_bytes(), path.name)

    @app.get("/api/runs/{run_id}", tags=["review"])
    def run(run_id: str) -> Any:
        """The fields of a document, their evidence and their history."""

        return _found(service.workspace.detail(run_id))

    @app.post("/api/runs/{run_id}/decisions", tags=["review"])
    def decide(
        run_id: str,
        decisions: Annotated[list[DecisionRequest], Body(min_length=1, max_length=100)],
    ) -> Any:
        """Record decisions on one document, all or none."""

        return _found(service.workspace.decide(run_id, decisions))

    @app.get("/api/runs/{run_id}/pages/{number}", tags=["review"])
    def page(
        run_id: str, number: int, width: Annotated[int, Query(ge=100, le=2400)] = 1600
    ) -> Response:
        """The picture of a page."""

        digest, turned = _found(service.workspace.page_source(run_id, number))
        image = _found(service.page_image(digest, number, width, turned))
        return Response(
            image, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"}
        )

    @app.get("/api/runs/{run_id}/export", tags=["review"])
    def export(run_id: str) -> Response:
        """Download the reviewed fields, the proposals and the decision log."""

        return JSONResponse(
            _found(service.workspace.export(run_id)),
            headers={"Content-Disposition": f'attachment; filename="snail-{run_id[:12]}.json"'},
        )

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")
    return app


app = create_app()
