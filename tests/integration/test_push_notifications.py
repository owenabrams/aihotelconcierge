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
"""Phase 4 (map/memoir rollout): Web Push subscription storage + dispatch.

Covers:
  - `app/notifications.py`'s subscription CRUD (`add_subscription`,
    `remove_subscription`, `get_subscriptions_for_case`) directly.
  - `app/notifications.py`'s dispatch (`send_push`, `send_push_to_case`) with
    `pywebpush.webpush` MOCKED — no live browser push endpoint required.
  - The HTTP surface: `GET /api/push/vapid-public-key`,
    `POST/DELETE /api/cases/{id}/push-subscription`,
    `POST /api/cases/{id}/poi-proximity-notify`.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.db import session_scope
from app.notifications import (
    add_subscription,
    generate_vapid_keypair,
    get_subscriptions_for_case,
    remove_subscription,
    send_push,
    send_push_to_case,
)
from app.settings import get_settings
from app.state_schema import PushSubscriptionORM

pytestmark = pytest.mark.usefixtures("published_package")


async def _create_case(api_client, *, email: str = "amara@example.com") -> str:
    resp = await api_client.post("/api/cases", json={"name": "Amara", "email": email})
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


# ---------------------------------------------------------------------------
# Subscription CRUD (unit, direct module calls)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_add_subscription_creates_row(api_client) -> None:
    case_id = await _create_case(api_client)
    async with session_scope() as session:
        row = await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/abc123",
            keys_p256dh="p256dh-key",
            keys_auth="auth-key",
            user_agent="pytest-agent/1.0",
        )
    assert row["case_id"] == case_id
    assert row["endpoint"] == "https://push.example.com/ep/abc123"
    assert row["user_agent"] == "pytest-agent/1.0"


@pytest.mark.asyncio
async def test_add_subscription_upserts_by_endpoint(api_client) -> None:
    """Re-subscribing the same browser (same endpoint) updates the existing
    row rather than duplicating it, and can re-parent to a new case."""
    case_a = await _create_case(api_client, email="a@example.com")
    case_b = await _create_case(api_client, email="b@example.com")
    endpoint = "https://push.example.com/ep/same-browser"

    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_a,
            endpoint=endpoint,
            keys_p256dh="key-1",
            keys_auth="auth-1",
        )
        row2 = await add_subscription(
            session,
            case_id=case_b,
            endpoint=endpoint,
            keys_p256dh="key-2",
            keys_auth="auth-2",
        )

    assert row2["case_id"] == case_b
    assert row2["keys_p256dh"] == "key-2"

    async with session_scope() as session:
        subs_a = await get_subscriptions_for_case(session, case_a)
        subs_b = await get_subscriptions_for_case(session, case_b)
    assert subs_a == []
    assert len(subs_b) == 1
    assert subs_b[0].endpoint == endpoint


@pytest.mark.asyncio
async def test_remove_subscription(api_client) -> None:
    case_id = await _create_case(api_client)
    endpoint = "https://push.example.com/ep/to-remove"
    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_id,
            endpoint=endpoint,
            keys_p256dh="k",
            keys_auth="a",
        )

    async with session_scope() as session:
        removed = await remove_subscription(session, endpoint=endpoint)
        assert removed is True
        removed_again = await remove_subscription(session, endpoint=endpoint)
        assert removed_again is False

        subs = await get_subscriptions_for_case(session, case_id)
    assert subs == []


# ---------------------------------------------------------------------------
# VAPID keypair generation
# ---------------------------------------------------------------------------


def test_generate_vapid_keypair_produces_usable_keys() -> None:
    keys = generate_vapid_keypair()
    assert "private_pem" in keys and "public_key" in keys
    assert keys["private_pem"].strip().startswith("-----BEGIN")
    assert len(keys["public_key"]) > 20


# ---------------------------------------------------------------------------
# send_push / send_push_to_case — pywebpush.webpush MOCKED
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_push_success_mocked(api_client) -> None:
    case_id = await _create_case(api_client)
    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/ok",
            keys_p256dh="k",
            keys_auth="a",
        )
        subs = await get_subscriptions_for_case(session, case_id)

    settings = get_settings()
    with patch("pywebpush.webpush") as mock_webpush:
        mock_webpush.return_value = None
        sent, is_stale = send_push(
            subs[0], title="Hello", body="World", settings=settings
        )
    assert sent is True
    assert is_stale is False
    mock_webpush.assert_called_once()


@pytest.mark.asyncio
async def test_send_push_stale_subscription_mocked(api_client) -> None:
    """A 410 Gone from the push service marks the subscription stale."""
    from pywebpush import WebPushException

    case_id = await _create_case(api_client)
    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/gone",
            keys_p256dh="k",
            keys_auth="a",
        )
        subs = await get_subscriptions_for_case(session, case_id)

    class _FakeResponse:
        status_code = 410

    settings = get_settings()
    with patch("pywebpush.webpush") as mock_webpush:
        mock_webpush.side_effect = WebPushException("gone", response=_FakeResponse())
        sent, is_stale = send_push(
            subs[0], title="Hello", body="World", settings=settings
        )
    assert sent is False
    assert is_stale is True


@pytest.mark.asyncio
async def test_send_push_transient_failure_not_marked_stale(api_client) -> None:
    """A non-404/410 failure (e.g. network blip / 500) must NOT delete the
    subscription — only permanent-gone statuses do."""
    from pywebpush import WebPushException

    case_id = await _create_case(api_client)
    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/flaky",
            keys_p256dh="k",
            keys_auth="a",
        )
        subs = await get_subscriptions_for_case(session, case_id)

    class _FakeResponse:
        status_code = 500

    settings = get_settings()
    with patch("pywebpush.webpush") as mock_webpush:
        mock_webpush.side_effect = WebPushException("server error", response=_FakeResponse())
        sent, is_stale = send_push(
            subs[0], title="Hello", body="World", settings=settings
        )
    assert sent is False
    assert is_stale is False


@pytest.mark.asyncio
async def test_send_push_to_case_fans_out_and_prunes_stale(api_client) -> None:
    """Two subscriptions: one succeeds, one is stale (410) and gets pruned;
    the stale one is deleted from storage, the healthy one is left in place."""
    from pywebpush import WebPushException

    case_id = await _create_case(api_client)
    async with session_scope() as session:
        await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/healthy",
            keys_p256dh="k1",
            keys_auth="a1",
        )
        await add_subscription(
            session,
            case_id=case_id,
            endpoint="https://push.example.com/ep/stale",
            keys_p256dh="k2",
            keys_auth="a2",
        )

    class _FakeResponse:
        status_code = 404

    def _side_effect(*, subscription_info, **kwargs):
        if "stale" in subscription_info["endpoint"]:
            raise WebPushException("gone", response=_FakeResponse())
        return None

    async with session_scope() as session:
        with patch("pywebpush.webpush", side_effect=_side_effect):
            sent_count = await send_push_to_case(
                session, case_id, title="Near a POI", body="Check it out"
            )
    assert sent_count == 1

    async with session_scope() as session:
        remaining = await get_subscriptions_for_case(session, case_id)
    assert len(remaining) == 1
    assert remaining[0].endpoint == "https://push.example.com/ep/healthy"


# ---------------------------------------------------------------------------
# HTTP surface
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_vapid_public_key_endpoint_no_auth(api_client) -> None:
    resp = await api_client.get("/api/push/vapid-public-key")
    assert resp.status_code == 200
    body = resp.json()
    assert "public_key" in body and len(body["public_key"]) > 20


@pytest.mark.asyncio
async def test_register_and_unregister_push_subscription(api_client) -> None:
    case_id = await _create_case(api_client)

    resp = await api_client.post(
        f"/api/cases/{case_id}/push-subscription",
        json={
            "endpoint": "https://push.example.com/ep/http-test",
            "keys_p256dh": "p256dh",
            "keys_auth": "auth",
            "user_agent": "pytest",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["case_id"] == case_id

    async with session_scope() as session:
        subs = await get_subscriptions_for_case(session, case_id)
    assert len(subs) == 1

    resp = await api_client.request(
        "DELETE",
        f"/api/cases/{case_id}/push-subscription",
        json={"endpoint": "https://push.example.com/ep/http-test"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"removed": True}

    async with session_scope() as session:
        subs = await get_subscriptions_for_case(session, case_id)
    assert subs == []


@pytest.mark.asyncio
async def test_poi_proximity_notify_within_threshold_sends_push(api_client) -> None:
    """A client within 500m of a POI gets `notified=True`, and the (mocked)
    push actually fans out to their registered subscription."""
    from tests.integration.test_location import _create_case_at_in_trip

    case_id = await _create_case_at_in_trip(api_client)

    poi_resp = await api_client.post(
        "/api/admin/points-of-interest",
        json={
            "name": "Hippo Pool Viewpoint",
            "category": "viewpoint",
            "park": "Queen Elizabeth NP",
            "description": "Overlook above the Kazinga Channel hippo pool.",
            "location_lat": -0.1957,
            "location_lng": 29.8916,
        },
    )
    assert poi_resp.status_code == 200, poi_resp.text

    resp = await api_client.post(
        f"/api/cases/{case_id}/push-subscription",
        json={
            "endpoint": "https://push.example.com/ep/proximity-test",
            "keys_p256dh": "p256dh",
            "keys_auth": "auth",
        },
    )
    assert resp.status_code == 200, resp.text

    with patch("pywebpush.webpush") as mock_webpush:
        mock_webpush.return_value = None
        # ~50m away from the POI.
        resp = await api_client.post(
            f"/api/cases/{case_id}/poi-proximity-notify",
            json={"lat": -0.1961, "lng": 29.8920},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["notified"] is True
    assert body["poi"]["name"] == "Hippo Pool Viewpoint"
    mock_webpush.assert_called_once()


@pytest.mark.asyncio
async def test_poi_proximity_notify_outside_threshold_no_notification(api_client) -> None:
    from tests.integration.test_location import _create_case_at_in_trip

    case_id = await _create_case_at_in_trip(api_client)

    poi_resp = await api_client.post(
        "/api/admin/points-of-interest",
        json={
            "name": "Far Away Ranger Post",
            "category": "ranger_post",
            "park": "Serengeti NP",
            "location_lat": -2.3333,
            "location_lng": 34.8333,
        },
    )
    assert poi_resp.status_code == 200, poi_resp.text

    # Roughly 100+ km away — well outside the 500m threshold.
    resp = await api_client.post(
        f"/api/cases/{case_id}/poi-proximity-notify",
        json={"lat": 0.3476, "lng": 32.5825},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["notified"] is False
    assert body["poi"] is None
