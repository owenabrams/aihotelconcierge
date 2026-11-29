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
"""Shared "notify the client even when they're not actively in the app"
dispatch module (Phase 4 of the map/memoir rollout).

This is deliberately generic infrastructure, not a POI-proximity-only
helper: it exists so that BOTH the new POI-proximity push notifications
AND any future campfire-prompt push delivery can fan out through the same
subscription storage + send path, instead of duplicating dispatch logic.
`app/campfire.py`'s existing best-effort email fallback
(`_send_campfire_email`) is untouched by this module — it already has its
own working swallow-failure semantics and its own Jinja2 template. A
future round MAY additionally call `send_push_to_case()` from
`process_campfire_schedule()` to add a push channel alongside the existing
email fallback; that is intentionally left as a follow-up so this task
doesn't risk regressing the passing `tests/unit/test_campfire.py` suite.

Web Push (VAPID) primer for future readers:
  - A VAPID keypair is self-generated (not issued by a third party) and
    identifies *this server* to push services (FCM, Mozilla autopush,
    etc.) so they can rate-limit/attribute traffic. See
    `generate_vapid_keypair()` / `get_vapid_keys()` below.
  - A "subscription" is an opaque object the BROWSER hands back after
    `PushManager.subscribe({applicationServerKey: <our public key>})` —
    it contains a per-browser `endpoint` URL plus `keys.p256dh`/`keys.auth`
    used to encrypt the payload. We store one `PushSubscriptionORM` row per
    subscription (see `app/state_schema.py`).
  - Sending a push never talks to the client's app directly — `webpush()`
    POSTs an encrypted payload to the subscription's `endpoint`; the
    browser's push service wakes the service worker, which fires our
    `push` event listener (see
    `frontend/client-portal/public/push-sw-extra.js`).
"""

from __future__ import annotations

import base64
import json
import logging

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import PushSubscriptionORM, _new_id, _utcnow

logger = logging.getLogger(__name__)


def generate_vapid_keypair() -> dict[str, str]:
    """Generate a fresh, self-signed VAPID EC keypair.

    Returns ``{"private_pem": ..., "public_key": ...}`` — ``private_pem`` is
    a PEM-encoded EC private key suitable for
    ``Settings.VAPID_PRIVATE_KEY_PEM``, ``public_key`` is the base64url
    (no-padding, uncompressed-point) string suitable for both
    ``Settings.VAPID_PUBLIC_KEY`` and the browser's
    ``PushManager.subscribe({applicationServerKey: ...})``.

    Callers wanting a stable keypair across restarts should generate one
    once (e.g. via ``uv run python -c "from app.notifications import
    generate_vapid_keypair; print(generate_vapid_keypair())"``) and pin the
    result into ``VAPID_PRIVATE_KEY_PEM`` / ``VAPID_PUBLIC_KEY`` in `.env` —
    browser push subscriptions are bound to the public key that created
    them, so rotating it invalidates every existing subscription.
    """
    from py_vapid import Vapid02

    vapid = Vapid02()
    vapid.generate_keys()
    private_pem = vapid.private_pem().decode("utf-8")
    public_key = _derive_public_key_b64url(vapid)
    return {"private_pem": private_pem, "public_key": public_key}


def _derive_public_key_b64url(vapid) -> str:
    """Base64url (uncompressed point, no padding) encoding of a Vapid02's public key."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw = vapid.public_key.public_bytes(
        encoding=Encoding.X962,
        format=PublicFormat.UncompressedPoint,
    )
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


_cached_vapid_keys: dict[str, str] | None = None


def get_vapid_keys(settings) -> tuple[str, str]:
    """Resolve ``(private_pem, public_key)`` for VAPID-signing push requests.

    Prefers `settings.VAPID_PRIVATE_KEY_PEM` / `VAPID_PUBLIC_KEY` when both
    are set (the pinned/stable path — required for subscriptions to survive
    a process restart). Otherwise generates a keypair once per process and
    caches it in-module, logging a warning that it is ephemeral.
    """
    global _cached_vapid_keys

    if settings.VAPID_PRIVATE_KEY_PEM and settings.VAPID_PUBLIC_KEY:
        return settings.VAPID_PRIVATE_KEY_PEM, settings.VAPID_PUBLIC_KEY

    if _cached_vapid_keys is None:
        logger.warning(
            "VAPID_PRIVATE_KEY_PEM/VAPID_PUBLIC_KEY not set — generating an "
            "ephemeral in-process VAPID keypair. Existing push subscriptions "
            "will stop working on the next restart; set both env vars to a "
            "pinned keypair (see app/notifications.py::generate_vapid_keypair) "
            "for stable subscriptions across restarts/deploys."
        )
        _cached_vapid_keys = generate_vapid_keypair()

    return _cached_vapid_keys["private_pem"], _cached_vapid_keys["public_key"]


async def add_subscription(
    session: AsyncSession,
    *,
    case_id: str,
    endpoint: str,
    keys_p256dh: str,
    keys_auth: str,
    user_agent: str | None = None,
) -> dict:
    """Upsert a browser push subscription for *case_id*.

    ``endpoint`` is unique across the table (one row per browser/device); a
    re-subscribe from the same browser (endpoint unchanged, keys rotated by
    the browser) updates the existing row rather than duplicating it, and
    re-parents it to the current case if the client resubscribes on a later
    trip. Returns the stored row as a plain dict.
    """
    stmt = select(PushSubscriptionORM).where(PushSubscriptionORM.endpoint == endpoint)
    result = await session.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing is not None:
        existing.case_id = case_id
        existing.keys_p256dh = keys_p256dh
        existing.keys_auth = keys_auth
        existing.user_agent = user_agent
        row = existing
    else:
        row = PushSubscriptionORM(
            id=_new_id(),
            case_id=case_id,
            endpoint=endpoint,
            keys_p256dh=keys_p256dh,
            keys_auth=keys_auth,
            user_agent=user_agent,
            created_at=_utcnow(),
        )
        session.add(row)

    await session.commit()
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


async def remove_subscription(session: AsyncSession, *, endpoint: str) -> bool:
    """Delete a subscription by endpoint (client-initiated unsubscribe).

    Returns True if a row was deleted, False if no matching row existed.
    """
    stmt = delete(PushSubscriptionORM).where(PushSubscriptionORM.endpoint == endpoint)
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount > 0


async def get_subscriptions_for_case(
    session: AsyncSession, case_id: str
) -> list[PushSubscriptionORM]:
    """All push subscriptions registered for *case_id* (may be empty)."""
    stmt = select(PushSubscriptionORM).where(PushSubscriptionORM.case_id == case_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


def send_push(
    subscription: PushSubscriptionORM,
    *,
    title: str,
    body: str,
    url: str | None = None,
    settings=None,
) -> tuple[bool, bool]:
    """Send a single Web Push notification. Never raises.

    Returns ``(sent, is_stale)``:
      - ``sent=True`` on a successful send.
      - ``is_stale=True`` when the push service reported the subscription
        is permanently gone (HTTP 404/410) — the caller should delete the
        subscription row. Any other failure (network blip, 5xx, missing
        pywebpush) returns ``(False, False)`` so a transient error never
        deletes a subscription that would have worked on the next attempt.
    """
    from pywebpush import WebPushException, webpush

    if settings is None:
        from app.settings import get_settings

        settings = get_settings()

    private_pem, _public_key = get_vapid_keys(settings)
    payload = json.dumps({"title": title, "body": body, "url": url})

    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {
                    "p256dh": subscription.keys_p256dh,
                    "auth": subscription.keys_auth,
                },
            },
            data=payload,
            vapid_private_key=private_pem,
            vapid_claims={"sub": settings.VAPID_CLAIMS_SUB},
        )
        return True, False
    except WebPushException as exc:  # noqa: BLE001 - best-effort, must not crash callers
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        is_stale = status_code in (404, 410)
        logger.warning(
            "push send failed for subscription %s (status=%s): %s",
            subscription.id,
            status_code,
            exc,
        )
        return False, is_stale
    except Exception as exc:  # noqa: BLE001 - best-effort, must not crash callers
        logger.warning(
            "push send raised unexpectedly for subscription %s: %s", subscription.id, exc
        )
        return False, False


async def send_push_to_case(
    session: AsyncSession,
    case_id: str,
    *,
    title: str,
    body: str,
    url: str | None = None,
    settings=None,
) -> int:
    """Fan a push notification out to every subscription registered for a case.

    Prunes subscriptions whose push service reports the endpoint is
    permanently gone (HTTP 404/410); everything else is left in place for
    the next attempt (see `send_push`'s `is_stale` semantics).

    Returns the number of subscriptions that were sent to successfully.
    """
    subscriptions = await get_subscriptions_for_case(session, case_id)
    sent = 0
    stale_ids: list[str] = []

    for sub in subscriptions:
        ok, is_stale = send_push(sub, title=title, body=body, url=url, settings=settings)
        if ok:
            sent += 1
        elif is_stale:
            stale_ids.append(sub.id)

    if stale_ids:
        await session.execute(
            delete(PushSubscriptionORM).where(PushSubscriptionORM.id.in_(stale_ids))
        )
        await session.commit()

    return sent
