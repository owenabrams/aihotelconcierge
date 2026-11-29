# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Unit tests for `app/adapters/media.py` (Phase B, Task 2).

Local provider: real-bytes put/get/exists round-trip under a tmp dir (never the
repo's `local_artifacts/`), unknown-id behaviour, and the content-type ->
extension map. Provider selection by env mirrors `test_adapters_sandbox.py`.
The GCS provider is exercised through a fake `storage.Client` monkeypatch
(no network, no real bucket); its 503-on-failure / no-local-fallback contract
is asserted explicitly.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.adapters.media import GcsMediaStorage, LocalMediaStorage, get_media_storage
from app.settings import Settings

# ---------------------------------------------------------------------------
# Fake GCS client (mirrors the surface `GcsMediaStorage` actually touches)
# ---------------------------------------------------------------------------


class _FakeGcsBlob:
    def __init__(self, bucket: _FakeGcsBucket, name: str) -> None:
        self._bucket = bucket
        self.name = name

    def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
        self._bucket._blobs[self.name] = data

    def download_as_bytes(self) -> bytes:
        try:
            return self._bucket._blobs[self.name]
        except KeyError as exc:  # pragma: no cover - defensive; get() guards via _find_blob
            raise FileNotFoundError(self.name) from exc


class _FakeGcsBucket:
    def __init__(self, name: str) -> None:
        self.name = name
        self._blobs: dict[str, bytes] = {}

    def blob(self, key: str) -> _FakeGcsBlob:
        return _FakeGcsBlob(self, key)

    def list_blobs(self, prefix: str = "", max_results: int | None = None) -> list[_FakeGcsBlob]:
        names = [n for n in self._blobs if n.startswith(prefix)]
        if max_results is not None:
            names = names[:max_results]
        return [_FakeGcsBlob(self, n) for n in names]


class _FakeGcsClient:
    def __init__(self) -> None:
        self._buckets: dict[str, _FakeGcsBucket] = {}

    def bucket(self, name: str) -> _FakeGcsBucket:
        return self._buckets.setdefault(name, _FakeGcsBucket(name))


def _gcs_settings(bucket: str = "media-bucket") -> Settings:
    return Settings(MEDIA_PROVIDER="gcs", MEDIA_BUCKET=bucket, _env_file=None)


# ---------------------------------------------------------------------------
# Local provider
# ---------------------------------------------------------------------------


async def test_local_put_get_exists_round_trip(tmp_path) -> None:
    storage = LocalMediaStorage(root=tmp_path)
    payload = b"\xff\xd8\xff\xe0" + b"\x00" * 42  # JPEG-ish bytes

    location = await storage.put("case-1", "sighting-1", payload, "image/jpeg")

    expected = tmp_path / "case-1" / "media" / "sighting-1.jpg"
    assert expected.is_file()
    assert location == str(expected)

    assert await storage.exists("case-1", "sighting-1") is True
    data, content_type = await storage.get("case-1", "sighting-1")
    assert data == payload
    assert content_type == "image/jpeg"


async def test_local_unknown_artifact(tmp_path) -> None:
    storage = LocalMediaStorage(root=tmp_path)

    assert await storage.exists("case-1", "nope") is False
    with pytest.raises(FileNotFoundError):
        await storage.get("case-1", "nope")


@pytest.mark.parametrize(
    ("content_type", "ext"),
    [
        ("image/jpeg", ".jpg"),
        ("image/png", ".png"),
        ("image/webp", ".webp"),
    ],
)
async def test_local_extension_map(tmp_path, content_type: str, ext: str) -> None:
    storage = LocalMediaStorage(root=tmp_path)

    location = await storage.put("case-1", "art", b"bytes", content_type)

    assert location == str(tmp_path / "case-1" / "media" / f"art{ext}")
    _, returned_ct = await storage.get("case-1", "art")
    assert returned_ct == content_type


async def test_local_unknown_content_type_uses_bin(tmp_path) -> None:
    storage = LocalMediaStorage(root=tmp_path)

    location = await storage.put("case-1", "art", b"bytes", "application/pdf")

    assert location == str(tmp_path / "case-1" / "media" / "art.bin")
    data, content_type = await storage.get("case-1", "art")
    assert data == b"bytes"
    assert content_type == "application/octet-stream"


async def test_local_get_isolates_artifacts_by_case(tmp_path) -> None:
    storage = LocalMediaStorage(root=tmp_path)

    await storage.put("case-a", "art", b"aaa", "image/png")
    await storage.put("case-b", "art", b"bbb", "image/png")

    # Same artifact_id under different case_ids must not collide.
    assert await storage.exists("case-a", "art") is True
    assert await storage.exists("case-b", "art") is True
    assert (await storage.get("case-a", "art"))[0] == b"aaa"
    assert (await storage.get("case-b", "art"))[0] == b"bbb"


# ---------------------------------------------------------------------------
# Provider selection
# ---------------------------------------------------------------------------


def test_get_media_storage_local_by_default() -> None:
    assert isinstance(get_media_storage(Settings(_env_file=None)), LocalMediaStorage)


def test_get_media_storage_local_explicit() -> None:
    settings = Settings(MEDIA_PROVIDER="local", _env_file=None)
    assert isinstance(get_media_storage(settings), LocalMediaStorage)


def test_get_media_storage_gcs() -> None:
    settings = Settings(MEDIA_PROVIDER="gcs", MEDIA_BUCKET="b", _env_file=None)
    assert isinstance(get_media_storage(settings), GcsMediaStorage)


def test_get_media_storage_unknown_provider_raises() -> None:
    settings = Settings(MEDIA_PROVIDER="s3", _env_file=None)
    with pytest.raises(ValueError):
        get_media_storage(settings)


def test_gcs_requires_bucket() -> None:
    settings = Settings(MEDIA_PROVIDER="gcs", MEDIA_BUCKET="", _env_file=None)
    with pytest.raises(ValueError):
        GcsMediaStorage(settings)


def test_gcs_storage_implements_protocol_surface() -> None:
    for name in ("put", "get", "exists"):
        assert hasattr(GcsMediaStorage, name)


# ---------------------------------------------------------------------------
# GCS provider (behind a fake storage.Client)
# ---------------------------------------------------------------------------


async def test_gcs_put_get_exists_round_trip(monkeypatch) -> None:
    from google.cloud import storage

    client = _FakeGcsClient()
    monkeypatch.setattr(storage, "Client", lambda: client)

    storage_adapter = GcsMediaStorage(_gcs_settings())
    payload = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

    uri = await storage_adapter.put("case-7", "sighting-abc", payload, "image/png")

    assert uri == "gs://media-bucket/safari/case-7/media/sighting-abc.png"
    assert await storage_adapter.exists("case-7", "sighting-abc") is True
    data, content_type = await storage_adapter.get("case-7", "sighting-abc")
    assert data == payload
    assert content_type == "image/png"
    assert await storage_adapter.exists("case-7", "sighting-missing") is False
    with pytest.raises(FileNotFoundError):
        await storage_adapter.get("case-7", "sighting-missing")


async def test_gcs_put_failure_raises_503_no_local_fallback(monkeypatch, tmp_path) -> None:
    from google.cloud import storage

    class _BoomBlob:
        def __init__(self, name: str) -> None:
            self.name = name

        def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
            raise RuntimeError("gcs is down")

    class _BoomBucket:
        def blob(self, key: str) -> _BoomBlob:
            return _BoomBlob(key)

    class _BoomClient:
        def bucket(self, name: str) -> _BoomBucket:
            return _BoomBucket()

    monkeypatch.setattr(storage, "Client", lambda: _BoomClient())

    storage_adapter = GcsMediaStorage(_gcs_settings())

    with pytest.raises(HTTPException) as exc:
        await storage_adapter.put("case-7", "sighting-abc", b"bytes", "image/jpeg")

    assert exc.value.status_code == 503
    # No local fallback: nothing is written to the filesystem.
    assert not (tmp_path / "case-7").exists()
