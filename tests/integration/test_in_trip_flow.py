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
"""Phase B Task 8: the full Offline Field Companion journey, IN_TRIP onward.

Complements `test_sighting_endpoints.py` (the per-route auth / validation /
idempotency matrix) with a single, story-shaped walk through everything Phase B
activates once a paid case reaches its travel date: the client starts the trip
from the portal, syncs two sightings (one with a real JPEG photo built in-test
via Pillow, one text-only in the offline style with client-reported GPS),
replays a duplicate sync as a clean no-op, ops reconstructs the trail's gap
days, the internal journal surfaces sightings + gaps, the `journal_empty`
pending-signal clears once sightings land, and the ops pipeline list picks the
IN_TRIP case up.

The flow is driven through the real create -> lead -> proposal -> accept ->
sandbox-stripe-webhook -> set-travel-date -> start-trip chain so the gate, audit
trail, and seeded checklist are all exercised end-to-end rather than hand-built.
A past `travel_date` (a few days before today, via the same past-tolerant
`_validate_travel_date` neutralization `test_sighting_endpoints.py` uses) is
required so the booked itinerary has past gap days for trail reconstruction to
fill — the start-trip gate still verifies `today >= travel_date`, which holds
for a past date, so the test stays deterministic without depending on a future
date. The post-sync background reconstruction hook is neutralized so the staff
`reconstruct-trail` route is the sole, explicit creator of `trail_reconstructed`
events (the background path is covered separately in `test_sighting_endpoints`).
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.adapters.payments import make_sandbox_event

from .conftest import INTERNAL_TOKEN, internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"  # 5 itinerary nights (1 + 3 + 1)


# ---------------------------------------------------------------------------
# Fixture-image + multipart helpers (built in-test via Pillow — no binary
# fixtures in the repo, same convention as test_sighting_endpoints.py).
# ---------------------------------------------------------------------------


def _jpeg_bytes(color: str = "red", size: tuple[int, int] = (48, 48)) -> bytes:
    """A plain decodable JPEG (no EXIF) for the photo round-trip."""
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _sighting_payload(
    sighting_id: str,
    *,
    captured_at: datetime,
    note: str | None = "A big cat near the river",
    lat: float | None = -2.333,
    lng: float | None = 34.833,
    accuracy_m: float | None = None,
    heading_deg: float | None = None,
) -> str:
    """The JSON string for the multipart `payload` form field."""
    body: dict = {
        "sighting_id": sighting_id,
        "captured_at": captured_at.isoformat(),
        "note": note,
    }
    if lat is not None:
        body["lat"] = lat
    if lng is not None:
        body["lng"] = lng
    if accuracy_m is not None:
        body["accuracy_m"] = accuracy_m
    if heading_deg is not None:
        body["heading_deg"] = heading_deg
    return json.dumps(body)


async def _sync_sighting(
    api_client: httpx.AsyncClient,
    case_id: str,
    sighting_id: str,
    *,
    captured_at: datetime,
    note: str | None,
    photo: bytes | None,
    lat: float | None = None,
    lng: float | None = None,
    accuracy_m: float | None = None,
    heading_deg: float | None = None,
) -> httpx.Response:
    """POST a sighting sync (multipart `payload` + optional `photo`); return it."""
    payload = _sighting_payload(
        sighting_id,
        captured_at=captured_at,
        note=note,
        lat=lat,
        lng=lng,
        accuracy_m=accuracy_m,
        heading_deg=heading_deg,
    )
    kwargs: dict = {"data": {"payload": payload}}
    if photo is not None:
        kwargs["files"] = {"photo": ("photo.jpg", photo, "image/jpeg")}
    return await api_client.post(f"/api/cases/{case_id}/sightings", **kwargs)


async def _count_events(api_client: httpx.AsyncClient, case_id: str, kind: str) -> int:
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    assert resp.status_code == 200
    return sum(1 for e in resp.json()["events"] if e["kind"] == kind)


# ---------------------------------------------------------------------------
# Full IN_TRIP journey
# ---------------------------------------------------------------------------


async def test_full_in_trip_journey(api_client, monkeypatch) -> None:
    today = date.today()
    travel_date = today - timedelta(days=4)  # 5-night itinerary: travel_date..today

    # The travel-date PUT routes reject past dates; neutralize that guard so the
    # itinerary has past gap days to reconstruct. The start-trip gate still
    # verifies today >= travel_date (holds for a past date). Also neutralize the
    # post-sync background reconstruction hook so the staff reconstruct-trail
    # route (step 6) is the sole, explicit creator of trail_reconstructed events.
    import app.fast_api_app as fast_api_app_module

    monkeypatch.setattr(fast_api_app_module, "_validate_travel_date", lambda d, **_kw: None)

    async def _noop_background_reconstruct(_case_id: str) -> None:
        return None

    monkeypatch.setattr(
        fast_api_app_module, "_reconstruct_trail_background", _noop_background_reconstruct
    )

    # 1. Create case -> qualify -> proposal -> accept -> payment -> webhook
    #    (auto-advances NEGOTIATING -> DEPOSIT_PAID -> PRE_DEPARTURE).
    resp = await api_client.post(
        "/api/cases", json={"name": "Jabari Traveler", "email": "jabari@example.com"}
    )
    assert resp.status_code == 200
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Jabari Traveler", "email": "jabari@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "QUALIFYING"

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-it-accept"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "NEGOTIATING"

    resp = await api_client.post(
        f"/internal/cases/{case_id}/payment-link",
        json={"amount_usd": 500},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    checkout_session_id = resp.json()["checkout_session_id"]

    payload, sig_header = make_sandbox_event(
        case_id, amount=50000, checkout_session_id=checkout_session_id, secret=INTERNAL_TOKEN
    )
    resp = await api_client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sig_header, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["current_step"] == "PRE_DEPARTURE"

    # 2. Set the travel date (past-tolerant path: a few days before today so the
    #    itinerary has past gap days; see the module docstring for why).
    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": travel_date.isoformat()}
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["travel_date"] == travel_date.isoformat()

    # 3. Client starts the trip -> IN_TRIP, with a `trip_started` audit event
    #    and the `journal_empty` pending-signal present (no sightings yet).
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["current_step"] == "IN_TRIP"
    assert case["trip_started_at"] is not None
    assert "journal_empty" in case["pending_signals"]

    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "trip_started" for e in events)
    assert any(e["kind"] == "state_transition" for e in events)

    # 4. Sync two sightings: one with a real JPEG photo (built in-test via
    #    Pillow), one text-only in the offline style with client-reported GPS.
    #    The sync route returns the fresh authoritative case payload (HTTP 200,
    #    the established contract — see test_sighting_endpoints.py), not 201.
    day1_at = datetime.combine(travel_date, datetime.min.time(), tzinfo=timezone.utc) + timedelta(
        hours=10
    )
    day3_at = datetime.combine(
        travel_date + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=14)

    photo_bytes = _jpeg_bytes(color="#3a7d44")
    photo_sid = str(uuid.uuid4())
    resp = await _sync_sighting(
        api_client,
        case_id,
        photo_sid,
        captured_at=day1_at,
        note="Lioness and cubs near the river at dawn",
        photo=photo_bytes,
        lat=-2.333,
        lng=34.833,
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert len(case["sightings"]) == 1
    photo_sighting = case["sightings"][0]
    assert photo_sighting["id"] == photo_sid
    assert photo_sighting["photo"] == {
        "has_photo": True,
        "url": f"/api/cases/{case_id}/sightings/{photo_sid}/photo",
    }
    assert photo_sighting["location_source"] == "client_gps"
    assert photo_sighting["recorded_by"] == "client"

    text_sid = str(uuid.uuid4())
    resp = await _sync_sighting(
        api_client,
        case_id,
        text_sid,
        captured_at=day3_at,
        note="Elephant herd crossing the plain",
        photo=None,
        lat=-2.5,
        lng=35.0,
        accuracy_m=12.0,
        heading_deg=270.0,
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert len(case["sightings"]) == 2
    text_sighting = next(s for s in case["sightings"] if s["id"] == text_sid)
    assert text_sighting["photo"] == {"has_photo": False, "url": None}
    assert text_sighting["location_source"] == "client_gps"
    assert text_sighting["note"] == "Elephant herd crossing the plain"

    # One `sighting_recorded` audit event per sighting; the photo bytes stream
    # back through the gated GET route unchanged.
    assert await _count_events(api_client, case_id, "sighting_recorded") == 2
    resp = await api_client.get(f"/api/cases/{case_id}/sightings/{photo_sid}/photo")
    assert resp.status_code == 200
    assert resp.content == photo_bytes
    assert resp.headers["content-type"] == "image/jpeg"

    # 5. Duplicate replay: resend the same sighting_id -> 200 with
    #    `deduplicated: true`, no second event and no second sighting entry.
    resp = await _sync_sighting(
        api_client,
        case_id,
        photo_sid,
        captured_at=day1_at,
        note="Lioness and cubs near the river at dawn",
        photo=photo_bytes,
        lat=-2.333,
        lng=34.833,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["deduplicated"] is True
    assert len(body["case"]["sightings"]) == 2
    assert await _count_events(api_client, case_id, "sighting_recorded") == 2

    # 6. Staff reconstruct-trail -> 200; the two past gap days (day 2 and day 4
    #    of the itinerary, which have no sighting) get `trail_reconstructed`
    #    events. The background hook is neutralized, so this staff route is the
    #    sole creator.
    resp = await api_client.post(f"/api/cases/{case_id}/reconstruct-trail")
    assert resp.status_code == 200
    trail_body = resp.json()
    assert [d["date"] for d in trail_body["reconstructed"]] == [
        (travel_date + timedelta(days=1)).isoformat(),
        (travel_date + timedelta(days=3)).isoformat(),
    ]
    assert trail_body["skipped_existing"] == 0
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 2

    # 7. Internal journal -> sightings (agent-safe shape) + gaps (the same two
    #    uncovered past days; gaps are derived from sightings, so they persist
    #    even after reconstruction).
    resp = await api_client.get(
        f"/internal/cases/{case_id}/journal", headers=internal_headers()
    )
    assert resp.status_code == 200
    journal = resp.json()
    assert journal["count"] == 2
    assert journal["last_sighting_at"] == day3_at.isoformat()
    assert [g["date"] for g in journal["gaps"]] == [
        (travel_date + timedelta(days=1)).isoformat(),
        (travel_date + timedelta(days=3)).isoformat(),
    ]
    assert {s["id"] for s in journal["sightings"]} == {photo_sid, text_sid}

    # 8. GET .../cases/{id}: `journal_empty` cleared once sightings landed. The
    #    trip is mid-itinerary (today < travel_date + duration_days), so
    #    `trip_end_reached` is not emitted either -> pending_signals is empty.
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert "journal_empty" not in case["pending_signals"]
    assert case["pending_signals"] == []

    # 9. Ops pipeline list filters the IN_TRIP case in.
    resp = await api_client.get("/api/cases", params={"step": "IN_TRIP"})
    assert resp.status_code == 200
    in_trip_ids = [c["id"] for c in resp.json()["cases"]]
    assert case_id in in_trip_ids
