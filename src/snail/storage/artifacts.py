"""Local content-addressed artifact storage."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from pathlib import Path
from uuid import uuid4

from snail.errors import ArtifactIntegrityError

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_digest(digest: str) -> None:
    if not _DIGEST_RE.fullmatch(digest):
        raise ValueError(f"Invalid SHA-256 digest: {digest!r}")


class LocalArtifactStore:
    """Store immutable blobs on the local filesystem by SHA-256 digest.

    Layout: ``<root>/<first two hex>/<next two hex>/<sha256>``. Writes use a
    temporary file in the destination directory followed by ``os.replace`` so
    readers never observe a partially written blob. Existing blobs are verified
    against their digest instead of silently overwritten.
    """

    def __init__(self, root: Path) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, sha256: str) -> Path:
        """Return the storage path for a validated digest."""

        _validate_digest(sha256)
        return self._root / sha256[:2] / sha256[2:4] / sha256

    def put_bytes(self, data: bytes) -> str:
        """Store ``data`` atomically and return its SHA-256 hex digest."""

        digest = hashlib.sha256(data).hexdigest()
        path = self.path_for(digest)
        if path.exists():
            self._verify_existing(path, digest)
            return digest

        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{digest}.{uuid4().hex}.tmp")
        try:
            with temporary.open("wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                with contextlib.suppress(OSError):
                    temporary.unlink()
        return digest

    def get_bytes(self, sha256: str) -> bytes:
        """Return a blob and verify its SHA-256 digest on read."""

        path = self.path_for(sha256)
        if not path.is_file():
            raise FileNotFoundError(path)
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != sha256:
            raise ArtifactIntegrityError(
                f"Artifact {sha256} failed integrity check (got {actual})"
            )
        return data

    def exists(self, sha256: str) -> bool:
        """Return whether a blob with the validated digest exists."""

        return self.path_for(sha256).is_file()

    @staticmethod
    def _verify_existing(path: Path, digest: str) -> None:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            raise ArtifactIntegrityError(
                f"Existing artifact {digest} is corrupted (got {actual})"
            )
