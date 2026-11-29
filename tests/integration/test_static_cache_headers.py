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
"""`CacheControlledStaticFiles` (app/fast_api_app.py): verifies the
`/client`, `/ops`, `/admin` static mounts set the correct `Cache-Control`
tier -- `no-cache` for `index.html`/`sw.js`/`*.webmanifest` (always
revalidate, so a new deploy is picked up on next load) and
`public, max-age=31536000, immutable` for everything else (safe because
Vite ships content-hashed filenames). Getting this backwards (or unset, as
plain `StaticFiles` leaves it) is exactly the class of bug that let a
stale JS bundle keep being served after an explicit page reload.
"""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_index_html_is_never_cached(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/client/")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.asyncio
async def test_sw_js_is_never_cached(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/client/sw.js")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.asyncio
async def test_manifest_webmanifest_is_never_cached(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/client/manifest.webmanifest")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.asyncio
async def test_hashed_asset_is_immutable_long_cache(api_client: httpx.AsyncClient) -> None:
    # Find whatever hashed JS bundle the real build produced under
    # app/static/client-portal/assets/ (falls back to skip if the portal
    # hasn't been built in this environment).
    from pathlib import Path

    assets_dir = Path(__file__).resolve().parents[2] / "app" / "static" / "client-portal" / "assets"
    js_files = list(assets_dir.glob("*.js")) if assets_dir.exists() else []
    if not js_files:
        pytest.skip("client-portal not built in this environment (no assets/*.js)")
    resp = await api_client.get(f"/client/assets/{js_files[0].name}")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.asyncio
async def test_ops_and_admin_mounts_use_same_cache_policy(api_client: httpx.AsyncClient) -> None:
    for mount in ("/ops/", "/admin/"):
        resp = await api_client.get(mount)
        assert resp.status_code == 200
        assert resp.headers["cache-control"] == "no-cache"
