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
"""Durable rendered-artifact storage for proposals and trip briefs.

The configured provider is deliberately selected by ``ARTIFACTS_BUCKET``:
local storage is appropriate for development and tests, while a configured GCS
bucket is authoritative. GCS failures never fall back to the instance
filesystem because Cloud Run local disk is ephemeral.

Artifacts are immutable by key. Repeating a write with the exact same bytes is
idempotent; a different payload for an existing key is rejected. Metadata is
kept alongside local objects and on GCS object metadata, avoiding a premature
proposal-schema migration while retaining the object key, checksum, media
metadata, versions, creation time, and availability state with each object.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from fastapi import HTTPException

from app.settings import Settings, get_settings

_LOCAL_ROOT = Path("local_artifacts") / "safari"


@dataclass(frozen=True)
class ArtifactMetadata:
    """Durability metadata stored with each immutable rendered artifact."""

    object_key: str
    content_type: str
    byte_length: int
    sha256: str
    renderer_version: str | None
    schema_version: str | None
    created_at: str
    availability: str = "available"
    title: str | None = None
    kind: str | None = None


class ArtifactStorage(Protocol):
    """Storage boundary for immutable proposal and trip-brief artifacts."""

    async def put(
        self,
        case_id: str,
        artifact_id: str,
        data: bytes,
        *,
        content_type: str,
        title: str,
        kind: str,
        renderer_version: str | None = None,
        schema_version: str | None = None,
    ) -> ArtifactMetadata:
        """Create an immutable artifact, or verify an identical existing object."""
        ...

    async def get(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> tuple[bytes, ArtifactMetadata]:
        """Return artifact bytes and metadata, raising ``FileNotFoundError`` when absent."""
        ...

    async def head(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> ArtifactMetadata | None:
        """Return metadata without fetching bytes, or ``None`` when absent."""
        ...


def _extension(content_type: str) -> str:
    normalized = content_type.split(";", 1)[0].strip().lower()
    if normalized == "text/html":
        return ".html"
    if normalized == "application/pdf":
        return ".pdf"
    return ".bin"


def _created_at() -> str:
    return datetime.now(timezone.utc).isoformat()


def content_addressed_artifact_id(prefix: str, data: bytes) -> str:
    """Return an immutable object id tied to the rendered bytes.

    Logical version labels remain in case projections, while the object key
    changes for changed output. An abandoned pre-commit write therefore cannot
    block a later retry of that logical version.
    """
    return f"{prefix}-{hashlib.sha256(data).hexdigest()[:16]}"


def _metadata(
    object_key: str,
    data: bytes,
    *,
    content_type: str,
    title: str,
    kind: str,
    renderer_version: str | None,
    schema_version: str | None,
) -> ArtifactMetadata:
    return ArtifactMetadata(
        object_key=object_key,
        content_type=content_type,
        byte_length=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        renderer_version=renderer_version,
        schema_version=schema_version,
        created_at=_created_at(),
        title=title,
        kind=kind,
    )


def _metadata_from_mapping(mapping: dict[str, Any]) -> ArtifactMetadata:
    return ArtifactMetadata(
        object_key=str(mapping["object_key"]),
        content_type=str(mapping["content_type"]),
        byte_length=int(mapping["byte_length"]),
        sha256=str(mapping["sha256"]),
        renderer_version=mapping.get("renderer_version") or None,
        schema_version=mapping.get("schema_version") or None,
        created_at=str(mapping["created_at"]),
        availability=str(mapping.get("availability") or "available"),
        title=mapping.get("title") or None,
        kind=mapping.get("kind") or None,
    )


class LocalArtifactStorage:
    """Filesystem implementation for development and tests."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root or _LOCAL_ROOT

    def _object_path(self, case_id: str, artifact_id: str, content_type: str) -> Path:
        return self._root / case_id / f"{artifact_id}{_extension(content_type)}"

    def _metadata_path(self, object_path: Path) -> Path:
        return object_path.with_name(f"{object_path.name}.metadata.json")

    def _read_metadata(self, object_path: Path) -> ArtifactMetadata | None:
        metadata_path = self._metadata_path(object_path)
        if not metadata_path.is_file():
            return None
        return _metadata_from_mapping(json.loads(metadata_path.read_text(encoding="utf-8")))

    async def put(
        self,
        case_id: str,
        artifact_id: str,
        data: bytes,
        *,
        content_type: str,
        title: str,
        kind: str,
        renderer_version: str | None = None,
        schema_version: str | None = None,
    ) -> ArtifactMetadata:
        object_path = self._object_path(case_id, artifact_id, content_type)
        if object_path.exists():
            existing = object_path.read_bytes()
            if existing != data:
                raise HTTPException(status_code=409, detail="immutable artifact already exists")
            metadata = self._read_metadata(object_path)
            if metadata is not None:
                return metadata
            # A legacy local object has no metadata but remains readable in
            # development. It is promoted only when its bytes are unchanged.
        object_path.parent.mkdir(parents=True, exist_ok=True)
        object_path.write_bytes(data)
        metadata = _metadata(
            str(object_path),
            data,
            content_type=content_type,
            title=title,
            kind=kind,
            renderer_version=renderer_version,
            schema_version=schema_version,
        )
        self._metadata_path(object_path).write_text(
            json.dumps(asdict(metadata), sort_keys=True), encoding="utf-8"
        )
        return metadata

    async def head(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> ArtifactMetadata | None:
        object_path = self._object_path(case_id, artifact_id, content_type)
        if not object_path.is_file():
            return None
        metadata = self._read_metadata(object_path)
        if metadata is not None:
            return metadata
        data = object_path.read_bytes()
        return _metadata(
            str(object_path),
            data,
            content_type=content_type,
            title="",
            kind="legacy",
            renderer_version=None,
            schema_version=None,
        )

    async def get(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> tuple[bytes, ArtifactMetadata]:
        object_path = self._object_path(case_id, artifact_id, content_type)
        if not object_path.is_file():
            raise FileNotFoundError(f"artifact {artifact_id!r} not found for case {case_id!r}")
        data = object_path.read_bytes()
        metadata = await self.head(case_id, artifact_id, content_type=content_type)
        assert metadata is not None  # object existence was checked above
        if hashlib.sha256(data).hexdigest() != metadata.sha256:
            raise HTTPException(status_code=503, detail="artifact integrity check failed")
        return data, metadata


class GcsArtifactStorage:
    """GCS implementation for configured production artifact storage.

    The object layout preserves the previous HTML key shape so existing durable
    proposal HTML objects remain discoverable. Unlike the old implementation,
    every GCS error is surfaced to the caller; no local fallback is possible.
    """

    def __init__(self, settings: Settings) -> None:
        if not settings.ARTIFACTS_BUCKET:
            raise ValueError("ARTIFACTS_BUCKET is required for GcsArtifactStorage")
        self._bucket_name = settings.ARTIFACTS_BUCKET

    def _client(self):
        from google.cloud import storage  # noqa: PLC0415 - optional at import time

        return storage.Client()

    def _bucket(self):
        return self._client().bucket(self._bucket_name)

    def _object_key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        return f"safari/{case_id}/{artifact_id}{_extension(content_type)}"

    def _metadata_from_blob(
        self, blob: Any, object_key: str, content_type: str
    ) -> ArtifactMetadata:
        custom = blob.metadata or {}
        # Objects created before this boundary had no custom metadata. They are
        # still read from GCS if present, but cannot claim integrity metadata.
        if custom.get("sha256"):
            return _metadata_from_mapping(
                {
                    "object_key": object_key,
                    "content_type": custom.get("content_type") or blob.content_type or content_type,
                    "byte_length": custom.get("byte_length") or blob.size or 0,
                    "sha256": custom["sha256"],
                    "renderer_version": custom.get("renderer_version"),
                    "schema_version": custom.get("schema_version"),
                    "created_at": custom.get("created_at") or "",
                    "availability": custom.get("availability") or "available",
                    "title": custom.get("title"),
                    "kind": custom.get("kind"),
                }
            )
        return ArtifactMetadata(
            object_key=object_key,
            content_type=blob.content_type or content_type,
            byte_length=int(blob.size or 0),
            sha256="",
            renderer_version=None,
            schema_version=None,
            created_at="",
            availability="available",
            kind="legacy",
        )

    async def put(
        self,
        case_id: str,
        artifact_id: str,
        data: bytes,
        *,
        content_type: str,
        title: str,
        kind: str,
        renderer_version: str | None = None,
        schema_version: str | None = None,
    ) -> ArtifactMetadata:
        object_key = self._object_key(case_id, artifact_id, content_type)
        try:
            blob = self._bucket().blob(object_key)
            if blob.exists():
                blob.reload()
                existing = blob.download_as_bytes()
                if existing != data:
                    raise HTTPException(status_code=409, detail="immutable artifact already exists")
                return self._metadata_from_blob(blob, object_key, content_type)
            metadata = _metadata(
                object_key,
                data,
                content_type=content_type,
                title=title,
                kind=kind,
                renderer_version=renderer_version,
                schema_version=schema_version,
            )
            blob.metadata = {
                key: str(value)
                for key, value in asdict(metadata).items()
                if value is not None
            }
            blob.upload_from_string(data, content_type=content_type, if_generation_match=0)
            return metadata
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - configured GCS must fail closed
            raise HTTPException(
                status_code=503, detail="artifact storage temporarily unavailable"
            ) from exc

    async def head(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> ArtifactMetadata | None:
        object_key = self._object_key(case_id, artifact_id, content_type)
        try:
            blob = self._bucket().blob(object_key)
            if not blob.exists():
                return None
            blob.reload()
            return self._metadata_from_blob(blob, object_key, content_type)
        except Exception as exc:  # noqa: BLE001 - do not make GCS outages look like missing files
            raise HTTPException(
                status_code=503, detail="artifact storage temporarily unavailable"
            ) from exc

    async def get(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> tuple[bytes, ArtifactMetadata]:
        metadata = await self.head(case_id, artifact_id, content_type=content_type)
        if metadata is None:
            raise FileNotFoundError(f"artifact {artifact_id!r} not found for case {case_id!r}")
        try:
            data = self._bucket().blob(metadata.object_key).download_as_bytes()
        except Exception as exc:  # noqa: BLE001 - do not use local storage when configured for GCS
            raise HTTPException(
                status_code=503, detail="artifact storage temporarily unavailable"
            ) from exc
        if metadata.sha256 and hashlib.sha256(data).hexdigest() != metadata.sha256:
            raise HTTPException(status_code=503, detail="artifact integrity check failed")
        return data, metadata


def get_artifact_storage(settings: Settings | None = None) -> ArtifactStorage:
    """Select local storage for dev/test and authoritative GCS when configured."""
    settings = settings or get_settings()
    if settings.ARTIFACTS_BUCKET:
        return GcsArtifactStorage(settings)
    return LocalArtifactStorage()


__all__ = [
    "ArtifactMetadata",
    "ArtifactStorage",
    "content_addressed_artifact_id",
    "GcsArtifactStorage",
    "LocalArtifactStorage",
    "get_artifact_storage",
]
