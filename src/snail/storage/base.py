"""Artifact-store contract for immutable source files and derived outputs.

Planned baseline: local filesystem store with SHA-256 addressed blobs plus
SQLite metadata. Adapters must treat blobs as immutable and verify the digest
on retrieval before downstream parsing or export.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ArtifactStore(Protocol):
    """Protocol for content-addressed binary artifact storage."""

    def put_bytes(self, data: bytes) -> str:
        """Store ``data`` and return its lowercase SHA-256 hex digest."""
        ...

    def get_bytes(self, sha256: str) -> bytes:
        """Return the blob for ``sha256`` or raise ``FileNotFoundError``."""
        ...

    def exists(self, sha256: str) -> bool:
        """Return whether a blob with this digest is present."""
        ...
