# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
"""Focused durable artifact-storage tests.

The GCS tests use a small in-memory client surface: no credentials or network
are required, while the no-local-fallback production contract is exercised.
"""

from __future__ import annotations

import hashlib

import pytest
from fastapi import HTTPException

from app.adapters.artifacts import (
    GcsArtifactStorage,
    LocalArtifactStorage,
    content_addressed_artifact_id,
    get_artifact_storage,
)
from app.settings import Settings


class _Blob:
    def __init__(self, bucket: _Bucket, name: str) -> None:
        self._bucket = bucket
        self.name = name
        self.content_type: str | None = None
        self.metadata: dict[str, str] | None = None
        self.size: int | None = None

    def exists(self) -> bool:
        return self.name in self._bucket.objects

    def reload(self) -> None:
        data, content_type, metadata = self._bucket.objects[self.name]
        self.size = len(data)
        self.content_type = content_type
        self.metadata = metadata.copy()

    def upload_from_string(
        self, data: bytes, content_type: str | None = None, if_generation_match: int | None = None
    ) -> None:
        if if_generation_match == 0 and self.exists():
            raise RuntimeError("already exists")
        self._bucket.objects[self.name] = (data, content_type, (self.metadata or {}).copy())
        self.size = len(data)
        self.content_type = content_type

    def download_as_bytes(self) -> bytes:
        return self._bucket.objects[self.name][0]


class _Bucket:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str | None, dict[str, str]]] = {}

    def blob(self, name: str) -> _Blob:
        return _Blob(self, name)


class _Client:
    def __init__(self) -> None:
        self.bucket_instance = _Bucket()

    def bucket(self, name: str) -> _Bucket:
        return self.bucket_instance


async def test_local_round_trip_records_integrity_metadata(tmp_path) -> None:
    storage = LocalArtifactStorage(root=tmp_path)

    metadata = await storage.put(
        "case-1",
        "proposal-v1",
        b"<html>proposal</html>",
        content_type="text/html",
        title="Proposal",
        kind="proposal",
        renderer_version="renderer-1",
        schema_version="schema-1",
    )

    assert metadata.sha256 == hashlib.sha256(b"<html>proposal</html>").hexdigest()
    assert metadata.byte_length == len(b"<html>proposal</html>")
    assert metadata.availability == "available"
    assert (tmp_path / "case-1" / "proposal-v1.html.metadata.json").is_file()
    assert await storage.head("case-1", "proposal-v1", content_type="text/html") == metadata
    data, fetched = await storage.get("case-1", "proposal-v1", content_type="text/html")
    assert data == b"<html>proposal</html>"
    assert fetched == metadata


async def test_local_artifact_keys_are_immutable_and_missing_is_distinct(tmp_path) -> None:
    storage = LocalArtifactStorage(root=tmp_path)
    await storage.put(
        "case-1", "proposal-v1", b"first", content_type="text/html", title="P", kind="proposal"
    )
    # Identical retries are safe and do not rewrite a proposal revision.
    await storage.put(
        "case-1", "proposal-v1", b"first", content_type="text/html", title="P", kind="proposal"
    )
    with pytest.raises(HTTPException) as conflict:
        await storage.put(
            "case-1",
            "proposal-v1",
            b"changed",
            content_type="text/html",
            title="P",
            kind="proposal",
        )
    assert conflict.value.status_code == 409
    assert await storage.head("case-1", "missing", content_type="text/html") is None
    with pytest.raises(FileNotFoundError):
        await storage.get("case-1", "missing", content_type="text/html")


def test_selects_gcs_without_any_local_fallback() -> None:
    gcs_settings = Settings(ARTIFACTS_BUCKET="artifacts", _env_file=None)
    local_settings = Settings(ARTIFACTS_BUCKET=None, _env_file=None)
    assert isinstance(get_artifact_storage(gcs_settings), GcsArtifactStorage)
    assert isinstance(get_artifact_storage(local_settings), LocalArtifactStorage)


async def test_gcs_round_trip_and_failure_do_not_use_local_storage(monkeypatch, tmp_path) -> None:
    from google.cloud import storage

    client = _Client()
    monkeypatch.setattr(storage, "Client", lambda: client)
    adapter = GcsArtifactStorage(Settings(ARTIFACTS_BUCKET="artifacts", _env_file=None))

    metadata = await adapter.put(
        "case-7", "proposal-v2", b"durable", content_type="text/html", title="P", kind="proposal"
    )
    assert metadata.object_key == "safari/case-7/proposal-v2.html"
    data, fetched = await adapter.get("case-7", "proposal-v2", content_type="text/html")
    assert data == b"durable"
    assert fetched.sha256 == hashlib.sha256(b"durable").hexdigest()

    class _BrokenBucket:
        def blob(self, name: str):
            raise RuntimeError("GCS unavailable")

    class _BrokenClient:
        def bucket(self, name: str):
            return _BrokenBucket()

    monkeypatch.setattr(storage, "Client", lambda: _BrokenClient())
    with pytest.raises(HTTPException) as unavailable:
        await adapter.put(
            "case-7",
            "proposal-v3",
            b"no-local-copy",
            content_type="text/html",
            title="P",
            kind="proposal",
        )
    assert unavailable.value.status_code == 503
    assert not (tmp_path / "case-7").exists()


def test_content_addressed_id_allows_changed_retry_without_reusing_logical_key() -> None:
    first = content_addressed_artifact_id("proposal-v1", b"first render")
    retry = content_addressed_artifact_id("proposal-v1", b"second render")

    assert first.startswith("proposal-v1-")
    assert retry.startswith("proposal-v1-")
    assert first != retry


async def test_gcs_path_serves_artifacts_without_local_files(monkeypatch, tmp_path) -> None:
    from google.cloud import storage

    client = _Client()
    monkeypatch.setattr(storage, "Client", lambda: client)
    adapter = GcsArtifactStorage(Settings(ARTIFACTS_BUCKET="artifacts", _env_file=None))
    await adapter.put(
        "case-gcs",
        "trip-brief-v1-content",
        b"<html>from gcs</html>",
        content_type="text/html",
        title="Trip Brief",
        kind="trip_brief",
    )

    # The authoritative object exists solely in the fake bucket, not at the
    # local development location that the pre-gate reader used.
    assert not (tmp_path / "case-gcs").exists()
    data, metadata = await adapter.get(
        "case-gcs", "trip-brief-v1-content", content_type="text/html"
    )
    assert data == b"<html>from gcs</html>"
    assert metadata.object_key == "safari/case-gcs/trip-brief-v1-content.html"
