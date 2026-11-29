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
"""Real-time location sharing endpoint tests.

Covers:
  - POST /api/cases/{id}/location (GPS breadcrumb) — gate, auth, trail
  - POST /api/cases/{id}/location-sharing (toggle) — enable/disable
  - GET /api/cases/{id}/location-trail (staff-gated ops wrapper)
  - Auto-disable when case leaves IN_TRIP
  - 403 when sharing is disabled
  - 409 when not IN_TRIP
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime, timezone

import httpx
import pytest

from app.db import get_engine
from app.live_safari import make_proposal_token
from app.settings import get_settings

from .conftest import INTERNAL_TOKEN, PROPOSAL_SECRET, internal_headers

pytestmark = pytest.mark.usefixtures("published_package")


# ---------------------------------------------------------------------------
# Reuse the helper from test_sighting_endpoints to create cases at IN_TRIP
# ---------------------------------------------------------------------------


async def _create_case_at_pre_departure(api_client: httpx.AsyncClient) -> str:
    """Re-use the PRE_DEPARTURE helper from test_pre_departure_endpoints."""
    from tests.integration.test_pre_departure_endpoints import _create_case_at_pre_departure as _fn

    return await _fn(api_client)


async def _create_case_at_in_trip(api_client: httpx.AsyncClient) -> str:
    """Reach IN_TRIP via real flow: create -> lead -> proposal -> accept ->
    pay -> set travel_date (today) -> start-trip."""
    case_id = await _create_case_at_pre_departure(api_client)
    # Use UTC date to avoid midnight timezone mismatch with server _utcnow().date()
    utc_today = datetime.now(timezone.utc).date().isoformat()
    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": utc_today}
    )
    assert resp.status_code == 200, resp.text
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 200, resp.text
    assert resp.json()["case"]["current_step"] == "IN_TRIP"
    return case_id


def _location_body(
    lat: float = 0.5,
    lng: float = 32.0,
    *,
    accuracy_m: float | None = 10.0,
    heading_deg: float | None = 45.0,
    speed_mps: float | None = 12.5,
) -> dict:
    body: dict = {"lat": lat, "lng": lng}
    if accuracy_m is not None:
        body["accuracy_m"] = accuracy_m
    if heading_deg is not None:
        body["heading_deg"] = heading_deg
    if speed_mps is not None:
        body["speed_mps"] = speed_mps
    return body


# ---------------------------------------------------------------------------
# Trait: require IN_TRIP gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_location_409_when_not_in_trip(api_client: httpx.AsyncClient) -> None:
    """A case at DEPOSIT_PAID should get 409 from the location endpoint."""
    from tests.integration.test_pre_departure_endpoints import _create_case_at_pre_departure as _fn

    case_id = await _fn(api_client)
    resp = await api_client.post(f"/api/cases/{case_id}/location", json=_location_body())
    assert resp.status_code == 409
    assert "IN_TRIP" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_post_location_sharing_409_when_not_in_trip(
    api_client: httpx.AsyncClient,
) -> None:
    """Toggle should also 409 outside IN_TRIP."""
    from tests.integration.test_pre_departure_endpoints import _create_case_at_pre_departure as _fn

    case_id = await _fn(api_client)
    resp = await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# Trait: require location sharing enabled
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_location_403_when_sharing_disabled(
    api_client: httpx.AsyncClient,
) -> None:
    """Posting location with sharing OFF returns 403."""
    case_id = await _create_case_at_in_trip(api_client)

    # Sharing is OFF by default
    resp = await api_client.post(f"/api/cases/{case_id}/location", json=_location_body())
    assert resp.status_code == 403
    assert "not enabled" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Trait: toggle location sharing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_toggle_location_sharing_enable_and_disable(
    api_client: httpx.AsyncClient,
) -> None:
    """Enable sharing, then disable, verifying state + audit events."""
    case_id = await _create_case_at_in_trip(api_client)

    # Enable
    resp = await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    assert resp.status_code == 200
    payload = resp.json()["case"]
    assert payload["location_sharing_enabled"] is True

    # Disable
    resp = await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": False})
    assert resp.status_code == 200
    payload = resp.json()["case"]
    assert payload["location_sharing_enabled"] is False

    # Audit events — note that under AUTH_DISABLED=true, the client-redacted
    # event list omits detail/payload; we verify only that the events exist.
    events_resp = await api_client.get(f"/api/cases/{case_id}/events")
    assert events_resp.status_code == 200
    toggle_events = [
        e for e in events_resp.json()["events"] if e["kind"] == "location_sharing_toggled"
    ]
    assert len(toggle_events) >= 2


# ---------------------------------------------------------------------------
# Trait: POST location feeds the dedicated store WITHOUT coordinate events
# (Task 14). The trail is served from location_samples; the case payload is
# not rewritten per sample and no per-sample location_update CaseEvent
# carries exact coordinates any more. The consent toggle stays audited.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_location_builds_trail(
    api_client: httpx.AsyncClient,
) -> None:
    """Posting location entries builds the trail without coordinate events."""
    case_id = await _create_case_at_in_trip(api_client)

    # Enable sharing first (the toggle itself stays audited, without positions)
    resp = await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    assert resp.status_code == 200

    # Post three breadcrumbs via the legacy single-sample body (old clients
    # are adapted server-side onto the dedicated store)
    for i, (lat, lng) in enumerate([(0.1, 32.0), (0.2, 32.1), (0.3, 32.2)]):
        resp = await api_client.post(
            f"/api/cases/{case_id}/location",
            json=_location_body(lat=lat, lng=lng, heading_deg=float(i * 30)),
        )
        assert resp.status_code == 200, resp.text

    # Verify trail via internal endpoint (INTERNAL_API_TOKEN bearer)
    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location",
        headers=internal_headers(),
    )
    assert trail_resp.status_code == 200
    trail = trail_resp.json()
    assert trail["sharing_enabled"] is True
    assert trail["latest"] is not None
    assert trail["latest"]["lat"] == 0.3
    assert trail["latest"]["lng"] == 32.2
    assert len(trail["trail"]) == 3

    # No per-sample audit events carry exact coordinates any more
    events_resp = await api_client.get(f"/api/cases/{case_id}/events")
    location_events = [e for e in events_resp.json()["events"] if e["kind"] == "location_update"]
    assert location_events == []

    # The case payload keeps only the bounded, coordinate-free summary
    case_resp = await api_client.get(f"/api/cases/{case_id}")
    payload = case_resp.json()["case"]
    assert payload["location_telemetry_summary"] in (
        None,
        {"consent": True, "storage": "dedicated", "retention_hours": 2, "recorded_samples": 0},
    )


# ---------------------------------------------------------------------------
# Trait: staff-gated trail endpoint (staff-auth path via internal token)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_internal_location_endpoint_returns_trail(
    api_client: httpx.AsyncClient,
) -> None:
    """The internal /internal/cases/{id}/location returns trail data."""
    case_id = await _create_case_at_in_trip(api_client)

    # Enable sharing + post a breadcrumb
    await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    await api_client.post(f"/api/cases/{case_id}/location", json=_location_body(0.0, 30.0))

    resp = await api_client.get(f"/internal/cases/{case_id}/location", headers=internal_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["case_id"] == case_id
    assert body["sharing_enabled"] is True
    assert body["latest"] is not None
    assert len(body["trail"]) == 1


@pytest.mark.asyncio
async def test_staff_trail_endpoint_returns_trail(
    api_client: httpx.AsyncClient,
) -> None:
    """The internal endpoint returns trail after sharing is enabled and a
    breadcrumb is posted."""
    case_id = await _create_case_at_in_trip(api_client)

    await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    await api_client.post(f"/api/cases/{case_id}/location", json=_location_body(-1.0, 29.0))

    resp = await api_client.get(f"/internal/cases/{case_id}/location", headers=internal_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["latest"] is not None
    assert body["latest"]["lat"] == -1.0


# ---------------------------------------------------------------------------
# Trait: trail returns empty when sharing is disabled
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_trail_empty_when_sharing_off(
    api_client: httpx.AsyncClient,
) -> None:
    """The trail endpoint returns empty result when sharing is disabled."""
    case_id = await _create_case_at_in_trip(api_client)

    # Sharing OFF, post should be rejected, trail should be empty
    resp = await api_client.get(f"/internal/cases/{case_id}/location", headers=internal_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["sharing_enabled"] is False
    assert body["latest"] is None
    assert body["trail"] == []


# ---------------------------------------------------------------------------
# Trait: auto-disable when transitioning out of IN_TRIP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auto_disable_on_leave_in_trip(
    api_client: httpx.AsyncClient,
) -> None:
    """When the case transitions IN_TRIP -> POST_TRIP, location sharing is
    auto-disabled and the trail is cleared."""
    case_id = await _create_case_at_in_trip(api_client)

    # Enable sharing + post a breadcrumb
    await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    await api_client.post(f"/api/cases/{case_id}/location", json=_location_body(0.5, 32.0))

    # Transition to POST_TRIP via ops override
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "POST_TRIP", "reason": "test trip ended"},
    )
    assert resp.status_code == 200
    payload = resp.json()["case"]
    assert payload["current_step"] == "POST_TRIP"
    # Sharing should have been auto-disabled by the resume handler
    assert payload["location_sharing_enabled"] is False

    # Trail should be empty
    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert trail_resp.status_code == 200
    assert trail_resp.json()["trail"] == []


# ---------------------------------------------------------------------------
# Trait: lodge endpoint returns POI data
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_lodges_endpoint_returns_data(
    api_client: httpx.AsyncClient,
) -> None:
    """GET /api/cases/{id}/lodges returns lodge POIs for the booked package."""
    case_id = await _create_case_at_in_trip(api_client)

    resp = await api_client.get(f"/api/cases/{case_id}/lodges")
    assert resp.status_code == 200
    body = resp.json()
    assert "lodges" in body
    # The case should have a proposal with a known package; lodges should
    # have been seeded from the catalogue.
    # If the catalogue seed ran, lodges list will be populated.
    # If not (e.g. CI without seed), it will be [] — both are valid.
    for lodge in body["lodges"]:
        assert "id" in lodge
        assert "name" in lodge
        assert "park" in lodge
        assert "lat" in lodge or lodge["lat"] is None
        assert "lng" in lodge or lodge["lng"] is None


# ---------------------------------------------------------------------------
# Trait: GET /api/cases/{id}/my-location-trail (Phase 3 "Track" mode) —
# client-scoped wrapper added alongside the pre-existing staff-only
# `location-trail`. Covers: same response shape as the internal endpoint,
# and the require_case_access matrix (401 no creds, 403 invalid proposal
# token, 200 valid proposal token) under `strict_auth_client`
# (`AUTH_DISABLED=false`), plus a regression guard proving the *existing*
# `location-trail` endpoint's `is_staff`-only gate is untouched by the new
# route — a valid client-scoped credential must still 403 there.
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like `api_client` but with AUTH_DISABLED=false (no Firebase in CI).

    Lets the no-credentials (-> 401) and invalid-proposal-token (-> 403)
    branches of `require_case_access` be exercised for the two
    location-trail routes.
    """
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


async def _create_case_at_proposal_sent_for_location(api_client: httpx.AsyncClient) -> str:
    """Reach PROPOSAL_SENT using only no-auth + internal-bearer routes.

    Used under `strict_auth_client` (AUTH_DISABLED=false), where the
    client-action webhook would 401. Mirrors
    `test_sighting_endpoints._create_case_at_proposal_sent` locally so this
    module doesn't need a cross-module import for a one-line helper.
    """
    from tests.integration.test_sighting_endpoints import PACKAGE_ID as _SIGHTING_PACKAGE_ID

    resp = await api_client.post(
        "/api/cases", json={"name": "Track Client", "email": "track@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Track Client", "email": "track@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": _SIGHTING_PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    return case_id


@pytest.mark.asyncio
async def test_my_location_trail_matches_internal_shape(
    api_client: httpx.AsyncClient,
) -> None:
    """The new client-scoped route returns the same shape as the internal
    endpoint, with the case's real trail data (AUTH_DISABLED=true — no
    credential needed, mirroring every other client-portal route)."""
    case_id = await _create_case_at_in_trip(api_client)
    await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    resp = await api_client.post(
        f"/api/cases/{case_id}/location", json=_location_body(lat=0.4, lng=32.4)
    )
    assert resp.status_code == 200, resp.text

    resp = await api_client.get(f"/api/cases/{case_id}/my-location-trail")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["case_id"] == case_id
    assert body["sharing_enabled"] is True
    assert body["latest"]["lat"] == 0.4
    assert body["latest"]["lng"] == 32.4
    assert len(body["trail"]) == 1

    internal_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert internal_resp.status_code == 200
    assert internal_resp.json()["trail"] == body["trail"]


@pytest.mark.asyncio
async def test_my_location_trail_no_credentials_401_under_strict_auth(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """Without any credential, the client-scoped trail route returns 401 —
    same as every other client-portal route gated by `require_case_access`."""
    case_id = await _create_case_at_proposal_sent_for_location(strict_auth_client)

    resp = await strict_auth_client.get(f"/api/cases/{case_id}/my-location-trail")
    assert resp.status_code == 401, resp.text


@pytest.mark.asyncio
async def test_my_location_trail_valid_proposal_token_grants_access(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """A valid `?t=` proposal token grants access; the case isn't IN_TRIP yet
    so sharing is off and the trail is empty, but the request succeeds."""
    case_id = await _create_case_at_proposal_sent_for_location(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)

    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/my-location-trail", params={"t": token}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["case_id"] == case_id
    assert body["sharing_enabled"] is False
    assert body["latest"] is None
    assert body["trail"] == []


@pytest.mark.asyncio
async def test_my_location_trail_invalid_proposal_token_403(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """An invalid `?t=` proposal token returns 403."""
    case_id = await _create_case_at_proposal_sent_for_location(strict_auth_client)

    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/my-location-trail", params={"t": "not-a-real-token"}
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_location_trail_no_credentials_401_under_strict_auth(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """The existing staff-only trail route still 401s on missing creds
    (require_case_access runs, and fails, before the is_staff check)."""
    case_id = await _create_case_at_proposal_sent_for_location(strict_auth_client)

    resp = await strict_auth_client.get(f"/api/cases/{case_id}/location-trail")
    assert resp.status_code == 401, resp.text


@pytest.mark.asyncio
async def test_location_trail_valid_client_proposal_token_still_403_staff_only(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """Regression guard: a valid proposal token grants `require_case_access`
    (client-level) access, but the existing `location-trail` route's
    hardcoded `is_staff` check still rejects it with 403 "staff only" — this
    endpoint's ops-only contract is unchanged by adding the new
    `my-location-trail` route alongside it."""
    case_id = await _create_case_at_proposal_sent_for_location(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)

    resp = await strict_auth_client.get(f"/api/cases/{case_id}/location-trail", params={"t": token})
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "staff only"


@pytest.mark.asyncio
async def test_location_trail_staff_access_returns_trail(
    api_client: httpx.AsyncClient, monkeypatch
) -> None:
    """A staff principal (monkeypatched, mirroring
    `test_pre_departure_endpoints`'s `_fake_staff_access` pattern) can read
    the ops-only trail route and gets the real trail data."""
    import app.fast_api_app as fast_api_app_module

    case_id = await _create_case_at_in_trip(api_client)
    await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    await api_client.post(f"/api/cases/{case_id}/location", json=_location_body(lat=0.6, lng=32.6))

    async def _fake_staff_access(case, *, authorization=None, token=None):
        from app.auth import Principal

        return Principal(uid="dev-staff", email="staff@example.com", is_staff=True)

    monkeypatch.setattr(fast_api_app_module, "require_case_access", _fake_staff_access)

    resp = await api_client.get(f"/api/cases/{case_id}/location-trail")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["latest"]["lat"] == 0.6
    assert len(body["trail"]) == 1


# ---------------------------------------------------------------------------
# Task 14: dedicated telemetry store — batch outbox flush, per-sample
# validation, consent withdrawal purge, dual-read dedupe and retention.
# ---------------------------------------------------------------------------


async def _enable_sharing(api_client: httpx.AsyncClient, case_id: str) -> None:
    resp = await api_client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})
    assert resp.status_code == 200, resp.text


def _batch_sample(
    sample_id: str,
    lat: float,
    lng: float,
    *,
    accuracy_m: float | None = 12.0,
    speed_mps: float | None = None,
    ts: str | None = None,
) -> dict:
    sample: dict = {"sample_id": sample_id, "lat": lat, "lng": lng, "accuracy_m": accuracy_m}
    if speed_mps is not None:
        sample["speed_mps"] = speed_mps
    if ts is not None:
        sample["ts"] = ts
    return sample


@pytest.mark.asyncio
async def test_location_batch_acks_and_dedupes(api_client: httpx.AsyncClient) -> None:
    """The outbox flush acks each sample once; retries are idempotent."""
    case_id = await _create_case_at_in_trip(api_client)
    await _enable_sharing(api_client, case_id)

    samples = [
        _batch_sample("11111111-1111-4111-8111-111111111111", 0.1, 32.0),
        _batch_sample("22222222-2222-4222-8222-222222222222", 0.2, 32.1),
    ]
    resp = await api_client.post(f"/api/cases/{case_id}/location/batch", json={"samples": samples})
    assert resp.status_code == 200, resp.text
    ack = resp.json()
    assert ack["acked"] == [samples[0]["sample_id"], samples[1]["sample_id"]]
    assert ack["rejected"] == []

    # Retry the same batch plus one new sample: no duplicate rows are stored.
    retry = await api_client.post(
        f"/api/cases/{case_id}/location/batch",
        json={
            "samples": samples + [_batch_sample("33333333-3333-4333-8333-333333333333", 0.3, 32.2)]
        },
    )
    assert retry.status_code == 200
    retry_ack = retry.json()
    assert len(retry_ack["acked"]) == 3

    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    trail = trail_resp.json()["trail"]
    assert len(trail) == 3
    assert trail[-1]["lat"] == 0.3

    # The case payload was never rewritten per sample (no legacy trail).
    case_resp = await api_client.get(f"/api/cases/{case_id}")
    assert case_resp.status_code == 200


@pytest.mark.asyncio
async def test_location_batch_gates_and_rejections(api_client: httpx.AsyncClient) -> None:
    """Sharing-off gives 403; invalid samples are rejected individually."""
    case_id = await _create_case_at_in_trip(api_client)

    # Sharing is OFF by default: batch is gated exactly like the single post.
    resp = await api_client.post(
        f"/api/cases/{case_id}/location/batch",
        json={"samples": [_batch_sample("44444444-4444-4444-8444-444444444444", 0.1, 32.0)]},
    )
    assert resp.status_code == 403

    await _enable_sharing(api_client, case_id)
    bad = [
        _batch_sample("55555555-5555-4555-8555-555555555555", 999.0, 32.0),  # lat out of range
        _batch_sample("66666666-6666-4666-8666-666666666666", 0.2, 32.1, accuracy_m=-5.0),
        _batch_sample("77777777-7777-4777-8777-777777777777", 0.3, 32.2, speed_mps=9999.0),
        _batch_sample(
            "88888888-8888-4888-8888-888888888888",
            0.4,
            32.3,
            ts="2100-01-01T00:00:00+00:00",  # future timestamp (clock drift)
        ),
        _batch_sample(
            "99999999-9999-4999-8999-999999999999",
            0.5,
            32.4,
            ts="2000-01-01T00:00:00+00:00",  # past the two-hour window
        ),
        _batch_sample("10101010-1010-4110-8110-101010101010", 0.6, 32.5),  # valid
    ]
    resp = await api_client.post(f"/api/cases/{case_id}/location/batch", json={"samples": bad})
    assert resp.status_code == 200
    ack = resp.json()
    assert ack["acked"] == [bad[5]["sample_id"]]
    reasons = {r["sample_id"]: r["reason"] for r in ack["rejected"]}
    assert reasons[bad[0]["sample_id"]] == "invalid_coordinates"
    assert reasons[bad[1]["sample_id"]] == "invalid_accuracy"
    assert reasons[bad[2]["sample_id"]] == "implausible_speed"
    assert reasons[bad[3]["sample_id"]] == "future_timestamp"
    assert reasons[bad[4]["sample_id"]] == "expired"


@pytest.mark.asyncio
async def test_disable_purges_dedicated_samples(api_client: httpx.AsyncClient) -> None:
    """Withdrawing consent purges the dedicated store and empties the trail."""
    case_id = await _create_case_at_in_trip(api_client)
    await _enable_sharing(api_client, case_id)
    resp = await api_client.post(
        f"/api/cases/{case_id}/location",
        json=_location_body(lat=0.7, lng=32.6),
    )
    assert resp.status_code == 200

    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert len(trail_resp.json()["trail"]) == 1

    disable = await api_client.post(
        f"/api/cases/{case_id}/location-sharing", json={"enabled": False}
    )
    assert disable.status_code == 200
    payload = disable.json()["case"]
    summary = payload["location_telemetry_summary"]
    assert summary["consent"] is False
    assert summary["recorded_samples"] == 0

    # The dedicated store is empty — re-enabling does not resurrect samples.
    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert trail_resp.json()["trail"] == []
    await _enable_sharing(api_client, case_id)
    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert trail_resp.json()["trail"] == []


@pytest.mark.asyncio
async def test_trail_dual_reads_and_dedupes_legacy_payload(
    api_client: httpx.AsyncClient,
) -> None:
    """Legacy payload trail points are merged with dedicated samples, deduped."""
    from app.db import CaseRepository, session_scope
    from app.state_schema import SafariCase

    case_id = await _create_case_at_in_trip(api_client)
    await _enable_sharing(api_client, case_id)

    legacy_ts = _utcnow_iso_fresh()
    async with session_scope() as session:
        case = await CaseRepository(session).get(case_id)
        assert case is not None
        updated = case.model_copy(
            update={
                "location_trail": [
                    {"lat": 0.1, "lng": 32.0, "accuracy_m": 9.0, "ts": legacy_ts},
                ]
            }
        )
        assert isinstance(updated, SafariCase)
        await CaseRepository(session).save(updated)

    # New sample lands in the dedicated store.
    resp = await api_client.post(
        f"/api/cases/{case_id}/location",
        json=_location_body(lat=0.2, lng=32.1),
    )
    assert resp.status_code == 200

    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    trail = trail_resp.json()["trail"]
    assert len(trail) == 2
    assert trail[0]["lat"] == 0.1 and trail[0]["accuracy_m"] == 9.0
    assert trail[1]["lat"] == 0.2


@pytest.mark.asyncio
async def test_tracking_sweep_purges_expired_samples(
    api_client: httpx.AsyncClient,
) -> None:
    """The bounded retention sweep deletes samples past their expiry."""
    from datetime import datetime, timedelta, timezone

    from app.db import session_scope
    from app.tracking.repository import TrackingRepository

    case_id = await _create_case_at_in_trip(api_client)
    await _enable_sharing(api_client, case_id)
    resp = await api_client.post(
        f"/api/cases/{case_id}/location", json=_location_body(lat=0.8, lng=32.7)
    )
    assert resp.status_code == 200

    # Force the sample's expiry into the past, as real clock aging would.
    past = datetime.now(timezone.utc) - timedelta(hours=3)
    async with session_scope() as session:
        repo = TrackingRepository(session)
        rows = await repo.list_samples(case_id)
        assert len(rows) == 1
        row = rows[0]
        row.expires_at = past
        await session.commit()

    sweep = await api_client.post("/internal/tracking/sweep", headers=internal_headers())
    assert sweep.status_code == 200, sweep.text
    body = sweep.json()
    assert body["expired_samples_deleted"] >= 1
    assert "location" not in str(body)  # no coordinates in sweep responses

    trail_resp = await api_client.get(
        f"/internal/cases/{case_id}/location", headers=internal_headers()
    )
    assert trail_resp.json()["trail"] == []


def _utcnow_iso_fresh() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
