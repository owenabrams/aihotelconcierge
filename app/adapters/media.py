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
"""Media storage adapter — `MediaStorage` protocol, `LocalMediaStorage`,
`GcsMediaStorage`.

Same Protocol + env-selection shape as `app/adapters/payments.py` /
`email.py`. Selected by `settings.MEDIA_PROVIDER` ("local" | "gcs") via
`get_media_storage()`. Sighting photos (Phase B) are stored out-of-band of the
case payload — the payload holds only an `artifact_id` reference; the bytes go
here.

Durability design call: unlike the HTML-artifact path in
`app/live_safari.py::store_artifact`, `GcsMediaStorage` does **not** fall back
to local storage on a `put` failure. A lost sighting photo is worse than a
retry, so `put` raises HTTP 503 and the sighting sync endpoint lets the client
outbox replay later — the one intentional divergence from the best-effort
artifact pattern.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Protocol

from fastapi import HTTPException

from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)

_LOCAL_ROOT = Path("local_artifacts") / "safari"

# content type -> filename extension (the small map from plan §2). An unknown
# content type falls back to `.bin`; `get` reverse-maps the extension back to a
# content type, defaulting to `application/octet-stream`.
_CONTENT_TYPE_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}
_EXT_TO_CONTENT_TYPE: dict[str, str] = {v: k for k, v in _CONTENT_TYPE_TO_EXT.items()}
_DEFAULT_EXT = ".bin"
_DEFAULT_CONTENT_TYPE = "application/octet-stream"


def _ext_for_content_type(content_type: str) -> str:
    """Return the filename extension for `content_type` (parameters stripped)."""
    base = content_type.split(";", 1)[0].strip().lower()
    return _CONTENT_TYPE_TO_EXT.get(base, _DEFAULT_EXT)


def _content_type_for_ext(ext: str) -> str:
    """Reverse-map a filename extension to a content type (default for unknown)."""
    return _EXT_TO_CONTENT_TYPE.get(ext.lower(), _DEFAULT_CONTENT_TYPE)


class MediaStorage(Protocol):
    """External media storage boundary for sighting photos (and future media).

    Keys are `(case_id, artifact_id)`; the provider chooses the on-disk / in-bucket
    layout and extension. `put` returns the storage location (a local path or a
    `gs://` URI); `get` returns `(data, content_type)` and raises
    `FileNotFoundError` when the artifact is absent.
    """

    async def put(self, case_id: str, artifact_id: str, data: bytes, content_type: str) -> str:
        """Store `data` for `case_id`/`artifact_id`, returning the storage location."""
        ...

    async def get(self, case_id: str, artifact_id: str) -> tuple[bytes, str]:
        """Return `(data, content_type)` for the stored artifact.

        Raises `FileNotFoundError` when the artifact does not exist.
        """
        ...

    async def exists(self, case_id: str, artifact_id: str) -> bool:
        """Return whether an artifact exists for `case_id`/`artifact_id`."""
        ...

    def resolve_object_key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        """Return the deterministic storage location the other methods will use.

        For the local implementation this is the on-disk path; for GCS it is a
        ``gs://`` URI. Exists so the media pipeline can record a source
        ``storage_ref`` before the bytes actually arrive via a signed upload.
        """
        ...

    def signed_upload_url(
        self, case_id: str, artifact_id: str, content_type: str, *, expires_in: int
    ) -> str | None:
        """Return an upload URL for a direct client PUT, or ``None`` when the
        provider does not support direct signed uploads (callers then stream
        bytes through ``put`` instead)."""
        ...

    def signed_read_url(
        self, case_id: str, artifact_id: str, *, content_type: str, expires_in: int
    ) -> str | None:
        """Return a short-lived read URL, or ``None`` for non-public/streaming
        providers (callers then serve bytes through an authorized route)."""
        ...

    def public_url(self, case_id: str, artifact_id: str, *, content_type: str) -> str | None:
        """Return a public CDN/object URL, or ``None`` when public delivery is
        unavailable for the configured provider."""
        ...

    async def set_cache_control(
        self, case_id: str, artifact_id: str, content_type: str, cache_control: str
    ) -> None:
        """Apply a Cache-Control value to a stored object (best-effort). Local
        storage is a no-op; GCS updates the object metadata used by the CDN."""
        ...


class LocalMediaStorage:
    """Local-filesystem `MediaStorage` for dev/test/demo.

    Writes to `local_artifacts/safari/{case_id}/media/{artifact_id}.{ext}`,
    next to the existing HTML artifacts (`app/live_safari.py`). The extension is
    derived from `content_type`; an unknown type falls back to `.bin`.
    `get`/`exists` discover the file by stem (the lookup does not know the
    content type), and `get` reverse-maps the extension back to a content type.
    """

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or _LOCAL_ROOT

    def _media_dir(self, case_id: str) -> Path:
        return self._root / case_id / "media"

    def _find_path(self, case_id: str, artifact_id: str) -> Path | None:
        media_dir = self._media_dir(case_id)
        if not media_dir.exists():
            return None
        for path in media_dir.iterdir():
            if path.is_file() and path.stem == artifact_id:
                return path
        return None

    async def put(self, case_id: str, artifact_id: str, data: bytes, content_type: str) -> str:
        media_dir = self._media_dir(case_id)
        media_dir.mkdir(parents=True, exist_ok=True)
        ext = _ext_for_content_type(content_type)
        path = media_dir / f"{artifact_id}{ext}"
        path.write_bytes(data)
        logger.info(
            "stored media artifact %s for case %s at %s (%s, %d bytes)",
            artifact_id,
            case_id,
            path,
            content_type,
            len(data),
        )
        return str(path)

    async def get(self, case_id: str, artifact_id: str) -> tuple[bytes, str]:
        path = self._find_path(case_id, artifact_id)
        if path is None:
            raise FileNotFoundError(
                f"media artifact {artifact_id!r} not found for case {case_id!r}"
            )
        data = path.read_bytes()
        return data, _content_type_for_ext(path.suffix)

    async def exists(self, case_id: str, artifact_id: str) -> bool:
        return self._find_path(case_id, artifact_id) is not None

    def resolve_object_key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        ext = _ext_for_content_type(content_type)
        return str(self._media_dir(case_id) / f"{artifact_id}{ext}")

    def signed_upload_url(
        self, case_id: str, artifact_id: str, content_type: str, *, expires_in: int
    ) -> str | None:
        del case_id, artifact_id, content_type, expires_in
        return None

    def signed_read_url(
        self, case_id: str, artifact_id: str, *, content_type: str, expires_in: int
    ) -> str | None:
        del case_id, artifact_id, content_type, expires_in
        return None

    def public_url(self, case_id: str, artifact_id: str, *, content_type: str) -> str | None:
        del case_id, artifact_id, content_type
        return None

    async def set_cache_control(
        self, case_id: str, artifact_id: str, content_type: str, cache_control: str
    ) -> None:
        del case_id, artifact_id, content_type, cache_control


class GcsMediaStorage:
    """GCS-backed `MediaStorage` for prod sighting photos.

    Objects live at `gs://{MEDIA_BUCKET}/safari/{case_id}/media/{artifact_id}.{ext}`.
    `google-cloud-storage` is imported lazily (mirrors `store_artifact` in
    `app/live_safari.py`).

    Durability design call: this adapter does **not** fall back to local storage
    on a `put` failure — a lost sighting photo is worse than a retry, so `put`
    raises HTTP 503 and the caller (the sighting sync endpoint) lets the client
    outbox replay later. `get`/`exists` raise `FileNotFoundError` / return False
    for a missing object so the photo route can answer 404 cleanly.
    """

    def __init__(self, settings: Settings) -> None:
        bucket = settings.MEDIA_BUCKET
        if not bucket:
            raise ValueError("MEDIA_BUCKET is required when MEDIA_PROVIDER='gcs'")
        self._bucket_name = bucket

    def _client(self):
        from google.cloud import storage  # noqa: PLC0415 - optional dependency

        return storage.Client()

    def _bucket(self):
        return self._client().bucket(self._bucket_name)

    def _object_key(self, case_id: str, artifact_id: str, ext: str) -> str:
        return f"safari/{case_id}/media/{artifact_id}{ext}"

    def _find_blob(self, case_id: str, artifact_id: str):  # GCS Blob | None (lazy type)
        # `get`/`exists` don't receive the content type, so the extension is
        # discovered by listing the per-artifact prefix and matching the stem.
        prefix = f"safari/{case_id}/media/{artifact_id}."
        for blob in self._bucket().list_blobs(prefix=prefix, max_results=10):
            base = blob.name.rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0] if "." in base else base
            if stem == artifact_id:
                return blob
        return None

    async def put(self, case_id: str, artifact_id: str, data: bytes, content_type: str) -> str:
        key = self._object_key(case_id, artifact_id, _ext_for_content_type(content_type))
        try:
            blob = self._bucket().blob(key)
            blob.upload_from_string(data, content_type=content_type)
        except Exception as exc:  # noqa: BLE001 - fail loudly, no local fallback
            logger.error(
                "GCS media put failed for case %s artifact %s: %s", case_id, artifact_id, exc
            )
            raise HTTPException(
                status_code=503, detail="media storage temporarily unavailable"
            ) from exc
        logger.info(
            "stored media artifact %s for case %s in gs://%s (%s, %d bytes)",
            artifact_id,
            case_id,
            self._bucket_name,
            content_type,
            len(data),
        )
        return f"gs://{self._bucket_name}/{key}"

    async def get(self, case_id: str, artifact_id: str) -> tuple[bytes, str]:
        blob = self._find_blob(case_id, artifact_id)
        if blob is None:
            raise FileNotFoundError(
                f"media artifact {artifact_id!r} not found for case {case_id!r}"
            )
        data = blob.download_as_bytes()
        ext = ("." + blob.name.rsplit(".", 1)[-1]) if "." in blob.name else ""
        return data, _content_type_for_ext(ext)

    async def exists(self, case_id: str, artifact_id: str) -> bool:
        return self._find_blob(case_id, artifact_id) is not None

    def _key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        return self._object_key(case_id, artifact_id, _ext_for_content_type(content_type))

    def resolve_object_key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        return f"gs://{self._bucket_name}/{self._key(case_id, artifact_id, content_type)}"

    def signed_upload_url(
        self, case_id: str, artifact_id: str, content_type: str, *, expires_in: int
    ) -> str:
        key = self._key(case_id, artifact_id, content_type)
        return self._bucket().blob(key).generate_signed_url(
            version="v4",
            expiration=timedelta(seconds=expires_in),
            method="PUT",
            content_type=content_type,
        )

    def signed_read_url(
        self, case_id: str, artifact_id: str, *, content_type: str, expires_in: int
    ) -> str:
        key = self._key(case_id, artifact_id, content_type)
        return self._bucket().blob(key).generate_signed_url(
            version="v4",
            expiration=timedelta(seconds=expires_in),
            method="GET",
        )

    def public_url(self, case_id: str, artifact_id: str, *, content_type: str) -> str:
        key = self._key(case_id, artifact_id, content_type)
        return f"https://storage.googleapis.com/{self._bucket_name}/{key}"

    async def set_cache_control(
        self, case_id: str, artifact_id: str, content_type: str, cache_control: str
    ) -> None:
        try:
            blob = self._bucket().blob(self._key(case_id, artifact_id, content_type))
            blob.cache_control = cache_control
            blob.patch()
        except Exception as exc:  # noqa: BLE001 - best-effort CDN metadata only
            logger.warning(
                "could not set Cache-Control on %s/%s: %s", case_id, artifact_id, exc
            )


def get_media_storage(settings: Settings | None = None) -> MediaStorage:
    """Return the configured `MediaStorage` (`settings.MEDIA_PROVIDER`)."""
    settings = settings or get_settings()
    if settings.MEDIA_PROVIDER == "local":
        return LocalMediaStorage()
    if settings.MEDIA_PROVIDER == "gcs":
        return GcsMediaStorage(settings)
    raise ValueError(f"unknown MEDIA_PROVIDER: {settings.MEDIA_PROVIDER!r}")
