"""Content-addressed local artifact store tests (SNL-101)."""

from __future__ import annotations

import hashlib

import pytest

from snail.errors import ArtifactIntegrityError
from snail.storage.artifacts import LocalArtifactStore


def test_put_get_roundtrip_and_layout(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    data = b"synthetic document bytes"

    digest = store.put_bytes(data)

    assert digest == hashlib.sha256(data).hexdigest()
    assert store.get_bytes(digest) == data
    assert store.exists(digest) is True
    assert store.path_for(digest) == (
        tmp_path / "blobs" / digest[:2] / digest[2:4] / digest
    )
    assert store.path_for(digest).read_bytes() == data


def test_duplicate_put_is_idempotent(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    data = b"same content"

    first = store.put_bytes(data)
    path = store.path_for(first)
    mtime_before = path.stat().st_mtime_ns
    second = store.put_bytes(data)

    assert first == second
    assert path.stat().st_mtime_ns == mtime_before


def test_put_refuses_to_overwrite_corrupted_blob(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    data = b"original content"
    digest = store.put_bytes(data)
    store.path_for(digest).write_bytes(b"tampered")

    with pytest.raises(ArtifactIntegrityError):
        store.put_bytes(data)


def test_get_detects_corruption(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    digest = store.put_bytes(b"original content")
    store.path_for(digest).write_bytes(b"tampered")

    with pytest.raises(ArtifactIntegrityError):
        store.get_bytes(digest)


def test_missing_blob_raises_file_not_found(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")
    digest = hashlib.sha256(b"absent").hexdigest()

    assert store.exists(digest) is False
    with pytest.raises(FileNotFoundError):
        store.get_bytes(digest)


@pytest.mark.parametrize("digest", ["", "abc", "A" * 64, "g" * 64, "../" + "0" * 61])
def test_invalid_digest_is_rejected(tmp_path, digest: str) -> None:
    store = LocalArtifactStore(tmp_path / "blobs")

    with pytest.raises(ValueError):
        store.path_for(digest)
