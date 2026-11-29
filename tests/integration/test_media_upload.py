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
"""Admin media file-upload endpoint (Item B).

Covers the real-file-upload contract added alongside the existing
paste-a-URL `admin_create_media_asset` route:

- `POST /api/admin/{entity_type}/{entity_id}/media/upload` — multipart file
  upload, stored via the `MediaStorage` adapter, creates a `MediaAssetORM`
  row whose `storage_url` points at the new serving route.
- `GET /api/admin/media/{media_id}/file` — serves the uploaded bytes back
  (no auth — a browser `<img src>` cannot attach a bearer token, matching
  the existing unauthenticated `storage_url` rendering contract).
- Oversized upload -> 413; non-image upload -> 415; unknown `asset_kind` ->
  400; unknown `media_id` on the serve route -> 404.

The `api_client` fixture runs with `AUTH_DISABLED=true` (synthetic
super-admin) and seeds the catalogue on startup, so the seeded
`tz-serengeti-budget-camping-6d` package is available to attach media to.
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image

_SEED_PKG = "tz-serengeti-budget-camping-6d"


def _tiny_png() -> bytes:
    """A minimal valid 2x2 red PNG, small enough to stay well under any size cap."""
    img = Image.new("RGB", (2, 2), color=(255, 0, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def test_media_upload_and_serve_roundtrip(api_client) -> None:
    png_bytes = _tiny_png()

    resp = await api_client.post(
        f"/api/admin/package/{_SEED_PKG}/media/upload",
        files={"file": ("hero.png", png_bytes, "image/png")},
        data={"asset_kind": "hero", "alt_text": "Uploaded hero", "sort_order": "0"},
    )
    assert resp.status_code == 200, resp.text
    asset = resp.json()
    assert asset["entity_type"] == "package"
    assert asset["entity_id"] == _SEED_PKG
    assert asset["asset_kind"] == "hero"
    assert asset["alt_text"] == "Uploaded hero"
    assert asset["storage_url"].startswith("/api/admin/media/")
    assert asset["storage_url"].endswith("/file")

    # GET-back the uploaded bytes through the serving route.
    served = await api_client.get(asset["storage_url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert served.content == png_bytes

    # It also shows up in the regular media listing for the package.
    listed = (
        await api_client.get(f"/api/admin/package/{_SEED_PKG}/media")
    ).json()
    assert any(m["id"] == asset["id"] for m in listed["media"])


async def test_media_upload_rejects_oversized_file(api_client, monkeypatch) -> None:
    from app.settings import get_settings

    monkeypatch.setenv("MEDIA_MAX_BYTES", "10")
    get_settings.cache_clear()
    try:
        png_bytes = _tiny_png()
        resp = await api_client.post(
            f"/api/admin/package/{_SEED_PKG}/media/upload",
            files={"file": ("hero.png", png_bytes, "image/png")},
            data={"asset_kind": "hero"},
        )
        assert resp.status_code == 413
    finally:
        get_settings.cache_clear()


async def test_media_upload_rejects_non_image_file(api_client) -> None:
    resp = await api_client.post(
        f"/api/admin/package/{_SEED_PKG}/media/upload",
        files={"file": ("notes.txt", b"not an image", "text/plain")},
        data={"asset_kind": "gallery"},
    )
    assert resp.status_code == 415


async def test_media_upload_rejects_unknown_asset_kind(api_client) -> None:
    png_bytes = _tiny_png()
    resp = await api_client.post(
        f"/api/admin/package/{_SEED_PKG}/media/upload",
        files={"file": ("hero.png", png_bytes, "image/png")},
        data={"asset_kind": "banner"},
    )
    assert resp.status_code == 400


async def test_media_serve_unknown_id_is_404(api_client) -> None:
    resp = await api_client.get("/api/admin/media/does-not-exist/file")
    assert resp.status_code == 404


async def test_media_serve_missing_file_returns_svg_placeholder(api_client, tmp_path) -> None:
    png_bytes = _tiny_png()
    resp = await api_client.post(
        f"/api/admin/package/{_SEED_PKG}/media/upload",
        files={"file": ("hero.png", png_bytes, "image/png")},
        data={"asset_kind": "hero", "alt_text": "Missing Test Hero"},
    )
    assert resp.status_code == 200
    asset = resp.json()
    media_id = asset["id"]
    storage_url = asset["storage_url"]

    # Delete the underlying physical file to simulate missing file on disk
    from pathlib import Path
    target_dir = Path("local_artifacts/safari/admin/package") / _SEED_PKG / "media"
    for f in target_dir.glob(f"{media_id}.*"):
        f.unlink()

    # Requesting the asset now returns 200 with SVG placeholder fallback
    fallback_resp = await api_client.get(storage_url)
    assert fallback_resp.status_code == 200
    assert fallback_resp.headers["content-type"] == "image/svg+xml"
    assert b"<svg" in fallback_resp.content
    assert b"Missing Test Hero" in fallback_resp.content

    # Soft-deleting the asset ensures it now returns 404
    del_resp = await api_client.delete(f"/api/admin/media/{media_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["is_active"] is False

    post_delete_resp = await api_client.get(storage_url)
    assert post_delete_resp.status_code == 404
