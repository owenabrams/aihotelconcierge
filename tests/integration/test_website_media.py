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
"""Integration tests for the Phase 2 website media library routes.

The `api_client` fixture runs with a fresh sqlite DB + `AUTH_DISABLED=true`
(synthetic super-admin), so uploads scope to the seeded default company.
"""

from __future__ import annotations

import uuid
from io import BytesIO

from PIL import Image

from app.db import session_scope
from app.settings import get_settings
from app.website_models import WebsiteLandingRevisionORM


def _png(width: int = 64, height: int = 48) -> bytes:
    image = Image.new("RGBA", (width, height), (255, 0, 0, 255))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def test_upload_serve_list_update_delete_roundtrip(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/website/media",
        files={"file": ("hero.png", _png(), "image/png")},
        data={"kind": "image", "alt_text": "A hero"},
    )
    assert resp.status_code == 201, resp.text
    media = resp.json()
    assert len(media["id"]) == 32
    assert media["kind"] == "image"
    assert media["alt_text"] == "A hero"
    assert media["width"] == 64
    assert media["height"] == 48
    assert media["urls"]["src800"].startswith("/api/landing/media/")
    assert media["urls"]["src800"].endswith("/src800")

    served = await api_client.get(media["urls"]["src800"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"
    assert served.headers["cache-control"].startswith("public, max-age=31536000")
    assert served.headers["etag"].strip('"') == media["sha256"]

    listed = await api_client.get("/api/admin/website/media")
    assert listed.status_code == 200
    assert media["id"] in [item["id"] for item in listed.json()]

    updated = await api_client.put(
        f"/api/admin/website/media/{media['id']}", json={"alt_text": "Updated"}
    )
    assert updated.status_code == 200
    assert updated.json()["alt_text"] == "Updated"

    deleted = await api_client.delete(f"/api/admin/website/media/{media['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    gone = await api_client.get(media["urls"]["src800"])
    assert gone.status_code == 404


async def test_upload_validation_errors(api_client, monkeypatch) -> None:
    bad_file = await api_client.post(
        "/api/admin/website/media",
        files={"file": ("notes.txt", b"not an image", "text/plain")},
        data={"kind": "image"},
    )
    assert bad_file.status_code == 415

    bad_kind = await api_client.post(
        "/api/admin/website/media",
        files={"file": ("hero.png", _png(), "image/png")},
        data={"kind": "video"},
    )
    assert bad_kind.status_code == 422

    monkeypatch.setenv("MEDIA_MAX_BYTES", "10")
    get_settings.cache_clear()
    too_big = await api_client.post(
        "/api/admin/website/media", files={"file": ("hero.png", _png(), "image/png")}
    )
    assert too_big.status_code == 413


async def test_unknown_variant_and_id_404(api_client) -> None:
    assert (await api_client.get("/api/landing/media/ffffffffffffffffffffffffffffffff/evil")).status_code == 404
    assert (await api_client.get("/api/landing/media/ffffffffffffffffffffffffffffffff/src800")).status_code == 404


async def test_delete_refuses_while_referenced(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/website/media", files={"file": ("hero.png", _png(), "image/png")}
    )
    assert resp.status_code == 201
    media = resp.json()

    company_id = get_settings().DEFAULT_COMPANY_ID
    async with session_scope() as session:
        session.add(
            WebsiteLandingRevisionORM(
                id=f"rev-{uuid.uuid4().hex}",
                company_id=company_id,
                version=42,
                status="published",
                content={"brand": {"logoUrl": f"/api/landing/media/{media['id']}/src800"}},
            )
        )
        await session.commit()

    refused = await api_client.delete(f"/api/admin/website/media/{media['id']}")
    assert refused.status_code == 409
