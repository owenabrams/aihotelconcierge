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
"""Phase 6 (map/memoir rollout): offline map tiles + downloadable offline guide.

Covers:
  - `GET /api/map-tile/mapbox/{z}/{x}/{y}` — same-origin tile proxy: 404 when
    no token is configured (this sandbox's `.env` is deliberately untouched),
    and never leaks a token in any response it could produce.
  - `POST /api/cases/{id}/offline-map/prepare` — manifest shape, `available:
    false` with no resolvable route, proxy-only tile URLs (no raw Mapbox URL
    or token ever appears), and the client-scoping matrix mirroring
    `my-location-trail`/`crowdsourced-trails`.
  - `GET /api/cases/{id}/offline-guide` — payload shape (FAQs + itinerary),
    scoping, and graceful degradation when there is no booked package yet.
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.db import CaseRepository, get_engine, session_scope
from app.live_safari import make_proposal_token
from app.settings import get_settings
from app.state_schema import ProposalRecord, SafariJourneyStep

from .conftest import INTERNAL_TOKEN, PROPOSAL_SECRET, internal_headers

pytestmark = pytest.mark.asyncio

# A real catalogue package id (mirrors `test_sighting_endpoints.PACKAGE_ID`) —
# used only by `_create_case_at_proposal_sent` below, which goes through the
# real `/internal/cases/{id}/proposals` route and therefore needs a package
# id that actually resolves in the seeded catalogue. The manifest/route-map
# tests use `_seed_case_with_package`, which writes a `ProposalRecord`
# directly to the case row (mirroring `test_memoir_endpoints`/
# `test_trail_sharing`'s seeding style) and does not need a real catalogue
# package unless the test itself resolves one via `/api/admin/packages`.
PACKAGE_ID = "tz-serengeti-budget-camping-6d"


# ---------------------------------------------------------------------------
# GET /api/map-tile/mapbox/{z}/{x}/{y}
# ---------------------------------------------------------------------------


async def test_mapbox_tile_proxy_404s_when_token_not_configured(api_client: httpx.AsyncClient):
    """This sandbox's `.env` is deliberately untouched (no live Mapbox token
    wired into the test settings), so the proxy must degrade to a clean 404
    rather than crash — the exact behavior documented in
    `get_mapbox_tile_proxy`'s docstring for a missing/misconfigured token."""
    resp = await api_client.get("/api/map-tile/mapbox/10/5/6")
    assert resp.status_code == 404
    assert "not configured" in resp.json()["detail"].lower() or "unavailable" in resp.json()["detail"].lower()


async def test_mapbox_tile_proxy_never_leaks_a_token_value(
    api_client: httpx.AsyncClient, monkeypatch
) -> None:
    """Even when a token IS configured, an upstream failure must never leak
    the token value anywhere in the response body."""
    monkeypatch.setenv("MAPBOX_ACCESS_TOKEN", "fake-token-should-never-appear")
    get_settings.cache_clear()
    try:
        resp = await api_client.get("/api/map-tile/mapbox/10/5/6")
        # No live network in CI -> the real upstream call will fail (DNS/
        # network disabled or genuinely 404s for bogus coordinates at worst)
        # and the proxy must turn that into a clean 404 with no token leak.
        assert "fake-token-should-never-appear" not in resp.text
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# POST /api/cases/{id}/offline-map/prepare
# ---------------------------------------------------------------------------


async def _seed_case_with_package(
    api_client: httpx.AsyncClient, *, package_id: str | None = PACKAGE_ID
) -> str:
    resp = await api_client.post(
        "/api/cases", json={"name": "Amara", "email": "amara@example.com"}
    )
    assert resp.status_code == 200, resp.text
    case_id = resp.json()["case"]["id"]

    if package_id is not None:
        async with session_scope() as session:
            repo = CaseRepository(session)
            case = await repo.get(case_id)
            assert case is not None
            seeded = case.model_copy(
                update={
                    "proposals": [
                        ProposalRecord(
                            version=1,
                            package_id=package_id,
                            price_usd=4200.0,
                            html_artifact_id="proposal-v1",
                            token="tok-1",
                        )
                    ]
                }
            )
            await repo.save(seeded)

    return case_id


async def test_offline_map_prepare_returns_unavailable_with_no_route(
    api_client: httpx.AsyncClient,
) -> None:
    """A brand-new case with no proposal/trail/package has nothing to
    download yet — the endpoint degrades to `available: false` rather than
    erroring."""
    case_id = await _seed_case_with_package(api_client, package_id=None)

    resp = await api_client.post(f"/api/cases/{case_id}/offline-map/prepare")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is False
    assert "reason" in body


async def test_offline_map_prepare_manifest_shape_and_proxy_only_urls(
    api_client: httpx.AsyncClient,
) -> None:
    """With a real booked package (seeded from the startup catalogue),
    `_build_route_waypoints`'s lodge/park fallback gives the manifest real
    waypoints to work with — mirrors
    `test_memoir_endpoints.test_memoir_html_includes_route_map_and_carousel`'s
    setup. Every tile URL must be a same-origin proxy path; the raw Mapbox
    tile host and any access token must never appear anywhere in the
    response."""
    resp = await api_client.get("/api/admin/packages")
    assert resp.status_code == 200, resp.text
    packages = resp.json()["packages"]
    assert packages, "expected the startup catalogue seed to have run"
    package_id = packages[0]["id"]

    case_id = await _seed_case_with_package(api_client, package_id=package_id)

    resp = await api_client.post(f"/api/cases/{case_id}/offline-map/prepare")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["available"] is True
    assert body["case_id"] == case_id
    for key in ("min_lat", "min_lng", "max_lat", "max_lng"):
        assert key in body["bbox"]
    assert isinstance(body["zoom_levels"], list) and body["zoom_levels"]
    assert isinstance(body["tile_count"], int) and body["tile_count"] > 0
    assert body["tile_count"] == len(body["tiles"])
    assert isinstance(body["estimated_bytes"], int) and body["estimated_bytes"] > 0
    assert isinstance(body["capped"], bool)
    assert "Mapbox" in body["attribution"]

    for tile in body["tiles"]:
        assert tile["url"].startswith("/api/map-tile/mapbox/")
        assert "access_token" not in tile["url"]
        assert "api.mapbox.com" not in tile["url"]
    # The attribution text legitimately links to mapbox.com; only the tile
    # URLs and any access-token value must never appear in the response.
    assert "access_token" not in resp.text


async def test_offline_map_prepare_no_credentials_401_under_strict_auth(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)

    resp = await strict_auth_client.post(f"/api/cases/{case_id}/offline-map/prepare")
    assert resp.status_code == 401, resp.text


async def test_offline_map_prepare_authenticates_before_legacy_booking_cutover(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        await repo.save(case.model_copy(update={"current_step": SafariJourneyStep.NEGOTIATING}))

    resp = await strict_auth_client.post(f"/api/cases/{case_id}/offline-map/prepare")
    assert resp.status_code == 401, resp.text

    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        assert case.booking is None
        assert not any(
            event.kind == "booking_legacy_normalized" for event in await repo.list_events(case_id)
        )


async def test_offline_map_prepare_valid_proposal_token_grants_access(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)

    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/offline-map/prepare", params={"t": token}
    )
    assert resp.status_code == 200, resp.text


async def test_offline_map_prepare_invalid_proposal_token_403(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)

    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/offline-map/prepare", params={"t": "not-a-real-token"}
    )
    assert resp.status_code == 403, resp.text


# ---------------------------------------------------------------------------
# GET /api/cases/{id}/offline-guide
# ---------------------------------------------------------------------------


async def test_offline_guide_payload_shape_with_faqs_and_itinerary(
    api_client: httpx.AsyncClient,
) -> None:
    resp = await api_client.get("/api/admin/packages")
    packages = resp.json()["packages"]
    assert packages
    package_id = packages[0]["id"]

    resp = await api_client.post(
        "/api/admin/faq",
        json={"question": "What should I pack?", "answer": "Neutral colors, layers.", "sort_order": 1},
    )
    assert resp.status_code == 200, resp.text

    case_id = await _seed_case_with_package(api_client, package_id=package_id)

    resp = await api_client.get(f"/api/cases/{case_id}/offline-guide")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["case_id"] == case_id
    assert body["client_name"] == "Amara"
    assert "generated_at" in body
    assert isinstance(body["itinerary"], list)
    assert isinstance(body["faqs"], list)
    assert any(faq["question"] == "What should I pack?" for faq in body["faqs"])
    if body["itinerary"]:
        entry = body["itinerary"][0]
        for key in ("id", "name", "park", "country", "nights"):
            assert key in entry


async def test_offline_guide_degrades_gracefully_with_no_package(
    api_client: httpx.AsyncClient,
) -> None:
    """No booked package yet -> itinerary is an empty list, not an error."""
    case_id = await _seed_case_with_package(api_client, package_id=None)

    resp = await api_client.get(f"/api/cases/{case_id}/offline-guide")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["itinerary"] == []


async def test_offline_guide_no_credentials_401_under_strict_auth(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)

    resp = await strict_auth_client.get(f"/api/cases/{case_id}/offline-guide")
    assert resp.status_code == 401, resp.text


async def test_offline_guide_authenticates_before_legacy_booking_cutover(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        await repo.save(case.model_copy(update={"current_step": SafariJourneyStep.NEGOTIATING}))

    resp = await strict_auth_client.get(f"/api/cases/{case_id}/offline-guide")
    assert resp.status_code == 401, resp.text

    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        assert case.booking is None
        assert not any(
            event.kind == "booking_legacy_normalized" for event in await repo.list_events(case_id)
        )


async def test_offline_guide_valid_proposal_token_grants_access(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)

    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/offline-guide", params={"t": token}
    )
    assert resp.status_code == 200, resp.text


async def test_offline_guide_invalid_proposal_token_403(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)

    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/offline-guide", params={"t": "not-a-real-token"}
    )
    assert resp.status_code == 403, resp.text


# ---------------------------------------------------------------------------
# strict_auth_client fixture + helper — mirrors test_location.py's fixture of
# the same name/shape so the 401/403 branches of `require_case_access` can be
# exercised (AUTH_DISABLED=false, no Firebase in CI).
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    db_path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("PROPOSAL_TOKEN_SECRET", PROPOSAL_SECRET)
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("INTERNAL_API_TOKEN", INTERNAL_TOKEN)
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    monkeypatch.setenv("CRM_PROVIDER", "sandbox")
    monkeypatch.setenv("RESERVATION_PROVIDER", "sandbox")
    monkeypatch.delenv("ALLOW_ORIGINS", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    get_settings.cache_clear()
    get_engine.cache_clear()

    import app.fast_api_app as fast_api_app_module

    importlib.reload(fast_api_app_module)

    async with fast_api_app_module.app.router.lifespan_context(fast_api_app_module.app):
        from tests.integration.conftest import publish_test_package

        await publish_test_package()
        transport = httpx.ASGITransport(app=fast_api_app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client

    get_settings.cache_clear()
    get_engine.cache_clear()


async def _create_case_at_proposal_sent(api_client: httpx.AsyncClient) -> str:
    """Reach PROPOSAL_SENT using only no-auth + internal-bearer routes.

    Mirrors `test_location._create_case_at_proposal_sent_for_location`.
    """
    resp = await api_client.post(
        "/api/cases", json={"name": "Guide Client", "email": "guide@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Guide Client", "email": "guide@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    return case_id
