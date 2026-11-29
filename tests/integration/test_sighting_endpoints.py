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
"""Phase B Task 4: sighting sync + photo + start-trip + journal endpoint suite.

Covers §4 of the plan: the public multipart sync route (auth matrix,
idempotent replay, 409/413/415/422 validation, photo round-trip), the photo
streaming route, the client-triggered start-trip route, the internal
journal/sighting/reconstruct-trail routes, the staff reconstruct-trail route,
and the `GET /internal/.../status` Phase B additions.

Cases are driven to IN_TRIP through the real create -> lead -> proposal ->
accept -> sandbox-stripe-webhook -> set-travel-date -> start-trip chain (the
same path `test_pre_departure_endpoints.py` uses to reach PRE_DEPARTURE), so
the gate, audit trail, and seeded checklist are all exercised end-to-end
rather than hand-built.

A `strict_auth_client` fixture (``AUTH_DISABLED=false``) exercises the
`require_case_access` enforcement paths that the default
``AUTH_DISABLED=true`` fixture bypasses: no-credentials -> 401, a valid
proposal token -> access granted (gate 409), an invalid token -> 403. Real
Identity Platform bearer tokens are not exercised here (no Firebase in CI),
consistent with the rest of the integration suite.
"""

from __future__ import annotations

import importlib
import json
import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import httpx
import pytest
from PIL import ExifTags, Image

from app.adapters.payments import make_sandbox_event
from app.db import get_engine
from app.live_safari import make_proposal_token
from app.settings import get_settings

from .conftest import INTERNAL_TOKEN, PROPOSAL_SECRET, internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


# ---------------------------------------------------------------------------
# Fixture image helpers (built in-test via Pillow — no binary fixtures in repo)
# ---------------------------------------------------------------------------


def _jpeg_bytes(color: str = "red", size: tuple[int, int] = (48, 48)) -> bytes:
    """A plain decodable JPEG (no EXIF) for round-trip / size / decode tests."""
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _jpeg_with_exif(taken_at: datetime) -> bytes:
    """A JPEG carrying a tz-naive `DateTimeOriginal` EXIF tag."""
    buf = BytesIO()
    img = Image.new("RGB", (40, 40), "green")
    exif = img.getexif()
    exif[ExifTags.Base.DateTimeOriginal] = taken_at.strftime("%Y:%m:%d %H:%M:%S")
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def _sighting_payload(
    sighting_id: str,
    *,
    captured_at: datetime | None = None,
    note: str | None = "A big cat near the river",
    lat: float | None = -2.333,
    lng: float | None = 34.833,
) -> str:
    """The JSON string for the multipart `payload` form field."""
    captured = captured_at or datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc)
    return json.dumps(
        {
            "sighting_id": sighting_id,
            "captured_at": captured.isoformat(),
            "note": note,
            "lat": lat,
            "lng": lng,
        }
    )


def _sync_files(payload: str, photo: bytes | None = None, photo_name: str = "photo.jpg"):
    """Build the httpx multipart `data`/`files` kwargs for a sighting sync."""
    data = {"payload": payload}
    if photo is None:
        return {"data": data}
    return {"data": data, "files": {"photo": (photo_name, photo, "image/jpeg")}}


# ---------------------------------------------------------------------------
# Flow helpers
# ---------------------------------------------------------------------------


async def _create_case_at_pre_departure(api_client: httpx.AsyncClient) -> str:
    """Walk a fresh case through the full flow to PRE_DEPARTURE; return its id."""
    resp = await api_client.post(
        "/api/cases", json={"name": "Safari Client", "email": "safari@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Safari Client", "email": "safari@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-accept-1"},
    )
    assert resp.status_code == 200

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

    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.json()["case"]["current_step"] == "PRE_DEPARTURE"
    return case_id


async def _create_case_at_in_trip(api_client: httpx.AsyncClient) -> str:
    """Reach IN_TRIP via the real flow + set travel_date (today) + start-trip."""
    case_id = await _create_case_at_pre_departure(api_client)
    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": date.today().isoformat()}
    )
    assert resp.status_code == 200
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "IN_TRIP"
    return case_id


async def _sync_sighting(
    api_client: httpx.AsyncClient,
    case_id: str,
    sighting_id: str | None = None,
    *,
    photo: bytes | None = None,
    note: str | None = "A big cat near the river",
    captured_at: datetime | None = None,
    photo_name: str = "photo.jpg",
):
    """POST a sighting sync; return the response."""
    sid = sighting_id or str(uuid.uuid4())
    payload = _sighting_payload(sid, captured_at=captured_at, note=note)
    return sid, await api_client.post(
        f"/api/cases/{case_id}/sightings", **_sync_files(payload, photo, photo_name)
    )


async def _count_events(api_client: httpx.AsyncClient, case_id: str, kind: str) -> int:
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    assert resp.status_code == 200
    return sum(1 for e in resp.json()["events"] if e["kind"] == kind)


async def _trail_event_payloads(api_client: httpx.AsyncClient, case_id: str) -> list[dict]:
    """Full `trail_reconstructed` event payloads (the events route redacts
    `payload` for non-staff under AUTH_DISABLED=true, so read via the repo)."""
    from app.db import CaseRepository, session_scope

    async with session_scope() as session:
        repo = CaseRepository(session)
        events = await repo.list_events(case_id)
    return [e.payload for e in events if e.kind == "trail_reconstructed"]


async def _create_in_trip_case_dated(
    api_client: httpx.AsyncClient, travel_date: date, monkeypatch: pytest.MonkeyPatch
) -> str:
    """Reach IN_TRIP with an arbitrary (incl. past) `travel_date`.

    The travel-date PUT routes reject past dates (`_validate_travel_date`), so
    for gap-reconstruction tests that need past itinerary days we neutralize
    that guard for the duration of the test. The start-trip gate still
    verifies `today >= travel_date`, which holds for a past date.
    """
    import app.fast_api_app as fast_api_app_module

    monkeypatch.setattr(fast_api_app_module, "_validate_travel_date", lambda d, **_kw: None)
    case_id = await _create_case_at_pre_departure(api_client)
    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": travel_date.isoformat()}
    )
    assert resp.status_code == 200, resp.text
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 200, resp.text
    assert resp.json()["case"]["current_step"] == "IN_TRIP"
    return case_id


async def _log_sighting_internal(
    api_client: httpx.AsyncClient,
    case_id: str,
    *,
    captured_at: datetime,
    note: str,
) -> str:
    """Record a text-only sighting via the internal agent route; return its id.

    Unlike the public sync route, the internal route does NOT schedule the
    background reconstruction hook, so gap-reconstruction tests can place
    sightings without the background task pre-filling gaps.
    """
    resp = await api_client.post(
        f"/internal/cases/{case_id}/sightings",
        json={"note": note, "captured_at": captured_at.isoformat()},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["sighting_id"]


# ---------------------------------------------------------------------------
# strict_auth_client — AUTH_DISABLED=false, for the require_case_access matrix
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like `api_client` but with AUTH_DISABLED=false (no Firebase in CI).

    Lets the proposal-token / no-credentials branches of `require_case_access`
    be exercised: no credentials -> 401, a valid proposal `?t=` token grants
    access, an invalid token -> 403.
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


async def _create_case_at_proposal_sent(api_client: httpx.AsyncClient) -> str:
    """Reach PROPOSAL_SENT using only no-auth + internal-bearer routes.

    Used under `strict_auth_client` (AUTH_DISABLED=false), where the
    client-action webhook would 401. The case has a proposal (v1), so a
    proposal token can be minted for the auth matrix.
    """
    resp = await api_client.post(
        "/api/cases", json={"name": "Strict Client", "email": "strict@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Strict Client", "email": "strict@example.com", "party_size": 2},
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


# ---------------------------------------------------------------------------
# POST /api/cases/{id}/sightings — happy path + multipart + idempotency
# ---------------------------------------------------------------------------


async def test_sync_sighting_with_photo_round_trips(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    photo = _jpeg_bytes()
    sid, resp = await _sync_sighting(api_client, case_id, photo=photo)

    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["current_step"] == "IN_TRIP"
    assert len(case["sightings"]) == 1
    sighting = case["sightings"][0]
    assert sighting["id"] == sid
    assert sighting["photo"] == {
        "has_photo": True,
        "url": f"/api/cases/{case_id}/sightings/{sid}/photo",
    }
    assert sighting["location_source"] == "client_gps"
    assert sighting["recorded_by"] == "client"

    # One sighting_recorded audit event was appended.
    assert await _count_events(api_client, case_id, "sighting_recorded") == 1

    # The photo bytes stream back through the gated GET route.
    resp = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/photo")
    assert resp.status_code == 200
    assert resp.content == photo
    assert resp.headers["content-type"] == "image/jpeg"


async def test_sighting_media_registry_coexists_with_legacy_photo_route(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    legacy_photo = _jpeg_bytes("red")
    sid, resp = await _sync_sighting(api_client, case_id, photo=legacy_photo)
    assert resp.status_code == 200

    registry_photo = _jpeg_bytes("blue")
    upload = await api_client.post(
        f"/api/cases/{case_id}/sightings/{sid}/media/upload",
        data={"usage": "moment_player", "make_primary": "true", "sort_order": "0"},
        files={"file": ("registry.jpg", registry_photo, "image/jpeg")},
    )
    assert upload.status_code == 200, upload.text
    media = upload.json()
    media_id = media["id"]
    assert media["storage_url"] == (
        f"/api/cases/{case_id}/sightings/{sid}/media/{media_id}/file"
    )

    listed = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/media")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["media"]] == [media_id]
    assert listed.json()["legacy_photo"] == {
        "has_photo": True,
        "url": f"/api/cases/{case_id}/sightings/{sid}/photo",
    }

    registry_file = await api_client.get(media["storage_url"])
    assert registry_file.status_code == 200
    assert registry_file.content == registry_photo
    legacy_file = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/photo")
    assert legacy_file.status_code == 200
    assert legacy_file.content == registry_photo

    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["sightings"][0]["media"] == [
        {
            "id": media_id,
            "usage": "moment_player",
            "storage_url": media["storage_url"],
            "alt_text": None,
            "sort_order": 0,
        }
    ]


def test_sighting_photo_and_media_route_shapes_are_distinct() -> None:
    import app.fast_api_app as fast_api_app_module

    routes = {
        (method, route.path)
        for route in fast_api_app_module.app.routes
        for method in getattr(route, "methods", set())
    }
    assert ("GET", "/api/cases/{case_id}/sightings/{sighting_id}/photo") in routes
    assert ("GET", "/api/cases/{case_id}/sightings/{sighting_id}/media") in routes
    assert (
        "GET",
        "/api/cases/{case_id}/sightings/{sighting_id}/media/{media_id}/file",
    ) in routes


async def test_sighting_media_upload_rejects_negative_sort_order(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    sid, resp = await _sync_sighting(api_client, case_id, photo=None)
    assert resp.status_code == 200
    upload = await api_client.post(
        f"/api/cases/{case_id}/sightings/{sid}/media/upload",
        data={"usage": "sighting_gallery", "sort_order": "-1"},
        files={"file": ("registry.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert upload.status_code == 422


async def test_sync_sighting_text_only_no_photo(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    sid, resp = await _sync_sighting(api_client, case_id, photo=None, note="Just a note")

    assert resp.status_code == 200
    sighting = resp.json()["case"]["sightings"][0]
    assert sighting["photo"] == {"has_photo": False, "url": None}
    assert sighting["note"] == "Just a note"


async def test_sync_sighting_idempotent_replay_deduplicates(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    photo = _jpeg_bytes()
    sid, resp = await _sync_sighting(api_client, case_id, photo=photo)
    assert resp.status_code == 200
    assert resp.json().get("deduplicated") is None

    # Replay the exact same sighting_id: deduplicated, no second event/photo.
    _, replay = await _sync_sighting(api_client, case_id, sighting_id=sid, photo=photo)
    assert replay.status_code == 200
    body = replay.json()
    assert body["deduplicated"] is True
    assert len(body["case"]["sightings"]) == 1

    assert await _count_events(api_client, case_id, "sighting_recorded") == 1

    # Photo still served (single write).
    resp = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/photo")
    assert resp.status_code == 200
    assert resp.content == photo


async def test_sync_sightings_kept_sorted_by_captured_at(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    later = datetime(2026, 8, 18, 12, 0, tzinfo=timezone.utc)
    earlier = datetime(2026, 8, 18, 8, 0, tzinfo=timezone.utc)

    _, r1 = await _sync_sighting(
        api_client, case_id, captured_at=later, note="noon", photo=None
    )
    assert r1.status_code == 200
    _, r2 = await _sync_sighting(
        api_client, case_id, captured_at=earlier, note="dawn", photo=None
    )
    assert r2.status_code == 200

    sightings = r2.json()["case"]["sightings"]
    assert [s["note"] for s in sightings] == ["dawn", "noon"]


# ---------------------------------------------------------------------------
# POST .../sightings — validation matrix (409 / 413 / 415 / 422)
# ---------------------------------------------------------------------------


async def test_sync_sighting_rejected_when_not_in_trip(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    _, resp = await _sync_sighting(api_client, case_id, photo=None)
    assert resp.status_code == 409


async def test_sync_sighting_413_oversized_photo(
    api_client, monkeypatch
) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    import app.fast_api_app as fast_api_app_module

    monkeypatch.setattr(fast_api_app_module, "SIGHTING_NOTE_MAX", 2000, raising=False)
    # Shrink the cap so a small real JPEG exceeds it without allocating 10 MB.
    monkeypatch.setattr(
        get_settings(), "MEDIA_MAX_BYTES", 256, raising=False
    )

    photo = _jpeg_bytes()  # ~1-3 KB JPEG -> over the 256-byte cap
    assert len(photo) > 256
    _, resp = await _sync_sighting(api_client, case_id, photo=photo)
    assert resp.status_code == 413
    assert await _count_events(api_client, case_id, "sighting_recorded") == 0


async def test_sync_sighting_415_non_image_photo(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    # A text payload under the size cap: passes 413, fails Pillow decode -> 415.
    text_bytes = b"not an image " * 200
    _, resp = await _sync_sighting(
        api_client, case_id, photo=text_bytes, photo_name="note.txt"
    )
    assert resp.status_code == 415
    assert await _count_events(api_client, case_id, "sighting_recorded") == 0


async def test_sync_sighting_422_oversized_note(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    _, resp = await _sync_sighting(
        api_client, case_id, photo=None, note="x" * 2001
    )
    assert resp.status_code == 422
    assert await _count_events(api_client, case_id, "sighting_recorded") == 0


async def test_sync_sighting_422_malformed_payload(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": "{not valid json"},
    )
    assert resp.status_code == 422


async def test_sync_sighting_422_missing_sighting_id(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    bad_payload = json.dumps({"captured_at": "2026-08-18T10:00:00+00:00"})
    resp = await api_client.post(
        f"/api/cases/{case_id}/sightings", data={"payload": bad_payload}
    )
    assert resp.status_code == 422


async def test_sync_sighting_cap_overflow_409(api_client, monkeypatch) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    import app.fast_api_app as fast_api_app_module

    monkeypatch.setattr(fast_api_app_module, "SIGHTING_CAP", 2, raising=False)

    _, r1 = await _sync_sighting(api_client, case_id, photo=None, note="one")
    assert r1.status_code == 200
    _, r2 = await _sync_sighting(api_client, case_id, photo=None, note="two")
    assert r2.status_code == 200
    assert len(r2.json()["case"]["sightings"]) == 2

    # Third sighting would exceed the cap -> 409, no new event, list unchanged.
    _, r3 = await _sync_sighting(api_client, case_id, photo=None, note="three")
    assert r3.status_code == 409
    assert await _count_events(api_client, case_id, "sighting_recorded") == 2


# ---------------------------------------------------------------------------
# POST .../sightings — auth matrix
# ---------------------------------------------------------------------------


async def test_sync_sighting_client_access_under_auth_disabled(api_client) -> None:
    """Default fixture (AUTH_DISABLED): a bare client caller can sync."""
    case_id = await _create_case_at_in_trip(api_client)
    _, resp = await _sync_sighting(api_client, case_id, photo=None, note="ok")
    assert resp.status_code == 200


async def test_sync_sighting_no_credentials_401_under_strict_auth(
    strict_auth_client,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    payload = _sighting_payload(str(uuid.uuid4()))
    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/sightings", data={"payload": payload}
    )
    assert resp.status_code == 401


async def test_sync_sighting_valid_proposal_token_grants_access(
    strict_auth_client,
) -> None:
    """A valid proposal token passes auth; the gate then 409s (case not IN_TRIP)."""
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)
    payload = _sighting_payload(str(uuid.uuid4()))
    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/sightings",
        params={"t": token},
        data={"payload": payload},
    )
    # Access was granted (not 401/403); the case is at PROPOSAL_SENT -> 409 gate.
    assert resp.status_code == 409


async def test_sync_sighting_invalid_proposal_token_403(strict_auth_client) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    payload = _sighting_payload(str(uuid.uuid4()))
    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/sightings",
        params={"t": "not-a-real-token"},
        data={"payload": payload},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# GET .../sightings/{sid}/photo — access control + 404s
# ---------------------------------------------------------------------------


async def test_photo_get_unknown_sighting_404(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.get(f"/api/cases/{case_id}/sightings/nope/photo")
    assert resp.status_code == 404


async def test_photo_get_sighting_without_photo_404(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    sid, resp = await _sync_sighting(api_client, case_id, photo=None)
    assert resp.status_code == 200
    resp = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/photo")
    assert resp.status_code == 404


async def test_photo_get_no_credentials_401_under_strict_auth(
    strict_auth_client,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    resp = await strict_auth_client.get(f"/api/cases/{case_id}/sightings/x/photo")
    assert resp.status_code == 401


async def test_photo_get_valid_proposal_token_then_404_for_missing_sighting(
    strict_auth_client,
) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    token = make_proposal_token(case_id, 1, secret=PROPOSAL_SECRET)
    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/sightings/missing/photo", params={"t": token}
    )
    # Access granted (not 401/403); sighting not found -> 404.
    assert resp.status_code == 404


async def test_photo_get_invalid_proposal_token_403(strict_auth_client) -> None:
    case_id = await _create_case_at_proposal_sent(strict_auth_client)
    resp = await strict_auth_client.get(
        f"/api/cases/{case_id}/sightings/x/photo", params={"t": "bad"}
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# POST /api/cases/{id}/start-trip
# ---------------------------------------------------------------------------


async def test_start_trip_success_enters_in_trip_and_audits(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": date.today().isoformat()}
    )

    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["current_step"] == "IN_TRIP"
    assert case["trip_started_at"] is not None
    assert "journal_empty" in case["pending_signals"]

    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "trip_started" for e in events)
    assert any(e["kind"] == "state_transition" for e in events)


async def test_start_trip_400_when_travel_date_not_set(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 400


async def test_start_trip_400_when_travel_date_not_reached(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    await api_client.put(
        f"/api/cases/{case_id}/travel-date",
        json={"travel_date": (date.today() + timedelta(days=30)).isoformat()},
    )
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 400


async def test_start_trip_409_when_already_in_trip(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 409


async def test_start_trip_409_when_not_in_pre_departure(api_client) -> None:
    """A case at PROPOSAL_SENT (travel_date reached) can't jump to IN_TRIP."""
    case_id = await _create_case_at_proposal_sent(api_client)
    await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": date.today().isoformat()}
    )
    resp = await api_client.post(f"/api/cases/{case_id}/start-trip")
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# Internal routes: journal / sightings / reconstruct-trail
# ---------------------------------------------------------------------------


async def test_internal_journal_shape_and_bearer_required(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    taken_at = datetime(2026, 8, 18, 9, 30)
    sid, _ = await _sync_sighting(
        api_client,
        case_id,
        photo=_jpeg_with_exif(taken_at),
        captured_at=datetime(2026, 8, 18, 9, 30, tzinfo=timezone.utc),
    )

    # Bearer required.
    resp = await api_client.get(f"/internal/cases/{case_id}/journal")
    assert resp.status_code == 401

    resp = await api_client.get(
        f"/internal/cases/{case_id}/journal", headers=internal_headers()
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 1
    assert body["gaps"] == []
    assert body["last_sighting_at"] is not None
    sighting = body["sightings"][0]
    assert sighting["id"] == sid
    assert sighting["photo"] == {"has_photo": True, "exif_taken_at": taken_at.isoformat()}


async def test_internal_journal_empty_when_no_sightings(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.get(
        f"/internal/cases/{case_id}/journal", headers=internal_headers()
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"sightings": [], "count": 0, "last_sighting_at": None, "gaps": []}


async def test_internal_log_sighting_text_only_agent_record(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/sightings",
        json={"note": "Elephant at the watering hole", "lat": -3.0, "lng": 35.0},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_photo"] is False
    assert body["count"] == 1
    assert body["sighting_id"]
    assert body["last_sighting_at"] is not None

    # The agent sighting shows up on the case payload with recorded_by=agent.
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["sightings"][0]["recorded_by"] == "agent"
    assert case["sightings"][0]["note"] == "Elephant at the watering hole"
    assert case["sightings"][0]["location_source"] == "client_gps"

    assert await _count_events(api_client, case_id, "sighting_recorded") == 1


async def test_internal_log_sighting_bearer_required(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/sightings", json={"note": "x"}
    )
    assert resp.status_code == 401


async def test_internal_log_sighting_409_when_not_in_trip(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/sightings",
        json={"note": "x"},
        headers=internal_headers(),
    )
    assert resp.status_code == 409


async def test_internal_log_sighting_422_oversized_note(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/sightings",
        json={"note": "y" * 2001},
        headers=internal_headers(),
    )
    assert resp.status_code == 422


async def test_internal_reconstruct_trail_noop_when_no_past_gaps(api_client) -> None:
    """A fresh IN_TRIP case (travel_date=today, no sightings) has no past gap
    days, so reconstruction is a clean no-op (bearer still required)."""
    case_id = await _create_case_at_in_trip(api_client)

    resp = await api_client.post(f"/internal/cases/{case_id}/reconstruct-trail")
    assert resp.status_code == 401

    resp = await api_client.post(
        f"/internal/cases/{case_id}/reconstruct-trail", headers=internal_headers()
    )
    assert resp.status_code == 200
    assert resp.json() == {"reconstructed": [], "skipped_existing": 0}


async def test_staff_reconstruct_trail_noop_when_no_past_gaps(api_client) -> None:
    """Staff route: same no-op shape for a fresh IN_TRIP case with no past gaps."""
    case_id = await _create_case_at_in_trip(api_client)
    resp = await api_client.post(f"/api/cases/{case_id}/reconstruct-trail")
    assert resp.status_code == 200
    assert resp.json() == {"reconstructed": [], "skipped_existing": 0}


# ---------------------------------------------------------------------------
# POST .../reconstruct-trail — gap reconstruction + per-day idempotency
# ---------------------------------------------------------------------------


async def test_internal_reconstruct_trail_fills_gaps_and_idempotent(
    api_client, monkeypatch
) -> None:
    """Plan Task 6 acceptance: sightings on days 1 & 3, today = day 5 → days 2 & 4."""
    today = date.today()
    travel_date = today - timedelta(days=4)  # 5-day itinerary: travel_date..today
    case_id = await _create_in_trip_case_dated(api_client, travel_date, monkeypatch)

    day1_at = datetime.combine(travel_date, datetime.min.time(), tzinfo=timezone.utc) + timedelta(
        hours=10
    )
    day3_at = datetime.combine(
        travel_date + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=10)
    sid1 = await _log_sighting_internal(api_client, case_id, captured_at=day1_at, note="day1")
    sid3 = await _log_sighting_internal(api_client, case_id, captured_at=day3_at, note="day3")

    resp = await api_client.post(
        f"/internal/cases/{case_id}/reconstruct-trail", headers=internal_headers()
    )
    assert resp.status_code == 200
    body = resp.json()
    # Gap days are day 2 (travel_date+1) and day 4 (travel_date+3).
    assert [d["date"] for d in body["reconstructed"]] == [
        (travel_date + timedelta(days=1)).isoformat(),
        (travel_date + timedelta(days=3)).isoformat(),
    ]
    assert body["skipped_existing"] == 0

    # Each payload is a clearly-labeled itinerary inference anchored to evidence.
    day2, day4 = body["reconstructed"]
    assert day2["inferred_from"] == "itinerary"
    assert day2["nearest_evidence"] == {
        "before": {"sighting_id": sid1, "ts": day1_at.isoformat()},
        "after": {"sighting_id": sid3, "ts": day3_at.isoformat()},
    }
    assert day4["nearest_evidence"] == {
        "before": {"sighting_id": sid3, "ts": day3_at.isoformat()},
        "after": None,
    }

    assert await _count_events(api_client, case_id, "trail_reconstructed") == 2

    # Second run is a full no-op: every gap day already reconstructed once.
    resp2 = await api_client.post(
        f"/internal/cases/{case_id}/reconstruct-trail", headers=internal_headers()
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["reconstructed"] == []
    assert body2["skipped_existing"] == 2
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 2


async def test_staff_reconstruct_trail_fills_gaps_and_idempotent(
    api_client, monkeypatch
) -> None:
    """Staff route hits the same runner + shared `trail_gap` dedupe table."""
    today = date.today()
    travel_date = today - timedelta(days=4)
    case_id = await _create_in_trip_case_dated(api_client, travel_date, monkeypatch)

    day1_at = datetime.combine(travel_date, datetime.min.time(), tzinfo=timezone.utc) + timedelta(
        hours=10
    )
    day3_at = datetime.combine(
        travel_date + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=10)
    await _log_sighting_internal(api_client, case_id, captured_at=day1_at, note="day1")
    await _log_sighting_internal(api_client, case_id, captured_at=day3_at, note="day3")

    resp = await api_client.post(f"/api/cases/{case_id}/reconstruct-trail")
    assert resp.status_code == 200
    body = resp.json()
    assert [d["date"] for d in body["reconstructed"]] == [
        (travel_date + timedelta(days=1)).isoformat(),
        (travel_date + timedelta(days=3)).isoformat(),
    ]
    assert body["skipped_existing"] == 0
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 2

    # The internal route observes the staff run's dedupe marks (shared table).
    resp2 = await api_client.post(
        f"/internal/cases/{case_id}/reconstruct-trail", headers=internal_headers()
    )
    assert resp2.status_code == 200
    assert resp2.json()["reconstructed"] == []
    assert resp2.json()["skipped_existing"] == 2
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 2


async def test_sighting_sync_background_reconstructs_gaps(api_client, monkeypatch) -> None:
    """The post-sync BackgroundTasks hook reconstructs gaps in its own session.

    Exercises the fresh-`session_scope` path (the request session is closed by
    the time background tasks run): a public sighting sync with a past
    travel_date triggers best-effort reconstruction of the uncovered past day,
    and the shared `trail_gap` dedupe makes a later explicit run a no-op.
    """
    today = date.today()
    travel_date = today - timedelta(days=2)  # day1=travel_date, day2=travel_date+1, day3=today
    case_id = await _create_in_trip_case_dated(api_client, travel_date, monkeypatch)

    day1_at = datetime.combine(travel_date, datetime.min.time(), tzinfo=timezone.utc) + timedelta(
        hours=10
    )
    _, resp = await _sync_sighting(
        api_client, case_id, captured_at=day1_at, note="day1", photo=None
    )
    assert resp.status_code == 200

    # The background hook already reconstructed the one past gap day (day 2).
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 1
    payloads = await _trail_event_payloads(api_client, case_id)
    assert len(payloads) == 1
    assert payloads[0]["date"] == (travel_date + timedelta(days=1)).isoformat()
    assert payloads[0]["inferred_from"] == "itinerary"
    # day 1's sighting anchors the "before" evidence; nothing after day 2 yet.
    assert payloads[0]["nearest_evidence"]["after"] is None

    # The explicit internal route sees the background's dedupe mark — a no-op.
    resp2 = await api_client.post(
        f"/internal/cases/{case_id}/reconstruct-trail", headers=internal_headers()
    )
    assert resp2.status_code == 200
    assert resp2.json()["reconstructed"] == []
    assert resp2.json()["skipped_existing"] == 1
    assert await _count_events(api_client, case_id, "trail_reconstructed") == 1


# ---------------------------------------------------------------------------
# GET /internal/cases/{id}/status — Phase B additions
# ---------------------------------------------------------------------------


async def test_internal_status_phase_b_fields_in_trip(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    captured = datetime(2026, 8, 18, 11, 0, tzinfo=timezone.utc)
    sid, _ = await _sync_sighting(
        api_client, case_id, photo=None, note="s1", captured_at=captured
    )

    resp = await api_client.get(
        f"/internal/cases/{case_id}/status", headers=internal_headers()
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["current_step"] == "IN_TRIP"
    assert body["sighting_count"] == 1
    assert body["last_sighting_at"] == captured.isoformat()
    assert body["trip_day"] == 0  # travel_date == today


async def test_internal_status_phase_b_fields_before_trip(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    resp = await api_client.get(
        f"/internal/cases/{case_id}/status", headers=internal_headers()
    )
    body = resp.json()
    assert body["sighting_count"] == 0
    assert body["last_sighting_at"] is None
    assert body["trip_day"] is None


# ---------------------------------------------------------------------------
# pending_signals surface through the case payload
# ---------------------------------------------------------------------------


async def test_pending_signals_journal_empty_then_cleared(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert "journal_empty" in case["pending_signals"]

    await _sync_sighting(api_client, case_id, photo=None, note="first")
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert "journal_empty" not in case["pending_signals"]


async def test_pending_signals_travel_date_reached_in_pre_departure(
    api_client,
) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": date.today().isoformat()}
    )
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert "travel_date_reached" in case["pending_signals"]
    assert "travel_date_missing" not in case["pending_signals"]


async def test_sync_sighting_with_video_and_range_streaming(api_client) -> None:
    case_id = await _create_case_at_in_trip(api_client)
    # Simulated MP4 video bytes with ftyp box
    video_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00isommp42\x00\x00\x00\x08free1234567890"
    sid, resp = await _sync_sighting(
        api_client, case_id, photo=video_bytes, photo_name="safari_clip.mp4", note="Leopard in tree video"
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    sighting = next(s for s in case["sightings"] if s["id"] == sid)
    assert sighting["photo"]["has_photo"] is True
    assert sighting["photo"]["is_video"] is True
    assert sighting["photo"]["content_type"] == "video/mp4"

    # Full video retrieval
    get_resp = await api_client.get(f"/api/cases/{case_id}/sightings/{sid}/photo")
    assert get_resp.status_code == 200
    assert get_resp.content == video_bytes
    assert get_resp.headers["content-type"] == "video/mp4"

    # Range request retrieval (HTTP 206)
    range_resp = await api_client.get(
        f"/api/cases/{case_id}/sightings/{sid}/photo",
        headers={"Range": "bytes=0-15"},
    )
    assert range_resp.status_code == 206
    assert range_resp.content == video_bytes[0:16]
    assert range_resp.headers["content-range"] == f"bytes 0-15/{len(video_bytes)}"

