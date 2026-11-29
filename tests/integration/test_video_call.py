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
"""Video-call (Jitsi Meet) integration tests for ``POST /api/cases/{id}/video-call``.

The endpoint reads the company's Jitsi configuration from the ``companies``
table (``jitsi_enabled``, ``jitsi_domain``, ``jitsi_room_prefix``), returns a
full Jitsi URL with a deterministic room name, and records a
``video_call_created`` event on the case timeline. Requires case access (bearer
token or proposal token).

Coverage:
- Happy path: enabled company returns URL + domain + room_name with correct
  deterministic naming scheme.
- Disabled company → 400 (video calls not enabled).
- Enabled but missing domain → 400.
- Unknown case → 404.
- No credentials → 401 (require_case_access, AUTH_DISABLED=false).
- Invalid proposal token → 403 (require_case_access, AUTH_DISABLED=false).
- Idempotency: calling the endpoint twice returns the same room.
"""

from __future__ import annotations

import importlib
import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.db import CaseRepository, get_engine, session_scope
from app.admin_models import CompanyORM
from app.settings import get_settings

pytestmark = pytest.mark.asyncio

INTERNAL_TOKEN = "test-internal-token"  # noqa: S105
PROPOSAL_SECRET = "test-proposal-secret"  # noqa: S106


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_case(api_client: httpx.AsyncClient) -> str:
    """Create a case via the public route and return its id (INQUIRY_RECEIVED)."""
    resp = await api_client.post(
        "/api/cases",
        json={"name": "Mosi", "email": "mosi@example.com", "source": "website"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


async def _enable_jitsi(api_client: httpx.AsyncClient, domain: str = "meet.jit.si", prefix: str = "safari") -> None:
    """Enable Jitsi on the default company via the admin settings route.

    Under AUTH_DISABLED=true the caller is a synthetic super-admin, so the
    staff-gated PUT ``/api/admin/company/settings`` is reachable without a
    bearer token — same pattern as the other admin-route tests.
    """
    resp = await api_client.put(
        "/api/admin/company/settings",
        json={
            "jitsi_enabled": True,
            "jitsi_domain": domain,
            "jitsi_room_prefix": prefix,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["jitsi_enabled"] is True
    assert data["jitsi_domain"] == domain


async def _disable_jitsi(api_client: httpx.AsyncClient) -> None:
    """Disable Jitsi on the default company."""
    resp = await api_client.put(
        "/api/admin/company/settings",
        json={"jitsi_enabled": False},
    )
    assert resp.status_code == 200, resp.text


async def _clear_jitsi_domain(api_client: httpx.AsyncClient) -> None:
    """Set jitsi_enabled=true but jitsi_domain=null."""
    resp = await api_client.put(
        "/api/admin/company/settings",
        json={"jitsi_enabled": True, "jitsi_domain": None},
    )
    assert resp.status_code == 200, resp.text


async def _video_call_events(case_id: str) -> list:
    """Full video_call_created events read via the repo."""
    async with session_scope() as session:
        events = await CaseRepository(session).list_events(case_id)
    return [e for e in events if e.kind == "video_call_created"]


def _call(
    api_client: httpx.AsyncClient,
    case_id: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
) -> httpx.Response:
    """POST the video-call endpoint."""
    return api_client.post(
        f"/api/cases/{case_id}/video-call",
        params=params,
        headers=headers or {},
    )


# ---------------------------------------------------------------------------
# strict_auth_client — AUTH_DISABLED=false, for the require_case_access matrix
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like ``api_client`` but with ``AUTH_DISABLED=false`` (no Firebase in CI).

    Lets the no-credentials (→ 401) and invalid-proposal-token (→ 403) branches
    of ``require_case_access`` be exercised.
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
        transport = httpx.ASGITransport(app=fast_api_app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client

    get_settings.cache_clear()
    get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


async def test_create_video_call_room(api_client: httpx.AsyncClient) -> None:
    """An enabled company returns a Jitsi URL with a deterministic room name."""
    await _enable_jitsi(api_client, domain="meet.jit.si", prefix="safari")
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["domain"] == "meet.jit.si"
    assert data["room_name"].startswith("safari-")
    assert data["room_name"] == f"safari-{case_id[:8]}"
    assert data["url"] == f"https://meet.jit.si/safari-{case_id[:8]}#config.prejoinPageEnabled=false"

    # Video-call event is recorded
    events = await _video_call_events(case_id)
    assert len(events) == 1
    event = events[0]
    assert event.actor == "client"
    assert event.kind == "video_call_created"
    assert case_id[:8] in (event.detail or "")


async def test_create_video_call_custom_domain(api_client: httpx.AsyncClient) -> None:
    """A self-hosted domain yields a URL rooted at that domain."""
    await _enable_jitsi(api_client, domain="talk.bigtensafaris.travel", prefix="bigten")
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["domain"] == "talk.bigtensafaris.travel"
    assert data["room_name"].startswith("bigten-")
    assert data["url"].startswith("https://talk.bigtensafaris.travel/")


async def test_create_video_call_no_prefix(api_client: httpx.AsyncClient) -> None:
    """When no room prefix is set, it defaults to 'safari'."""
    await _enable_jitsi(api_client, domain="meet.jit.si", prefix="")
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["room_name"].startswith("safari-")


async def test_create_video_call_idempotent(api_client: httpx.AsyncClient) -> None:
    """Calling the endpoint twice returns the same room name."""
    await _enable_jitsi(api_client, domain="meet.jit.si")
    case_id = await _create_case(api_client)

    resp1 = await _call(api_client, case_id)
    assert resp1.status_code == 200
    resp2 = await _call(api_client, case_id)
    assert resp2.status_code == 200

    assert resp1.json()["room_name"] == resp2.json()["room_name"]
    assert resp1.json()["url"] == resp2.json()["url"]

    # Two events are recorded (one per call)
    events = await _video_call_events(case_id)
    assert len(events) == 2


async def test_domain_trailing_slash_stripped(api_client: httpx.AsyncClient) -> None:
    """A trailing slash on the domain is stripped so the URL is clean."""
    await _enable_jitsi(api_client, domain="meet.jit.si/")
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    # The endpoint strips trailing slashes from the domain for the response
    assert data["domain"] == "meet.jit.si"
    # The URL must not have a double slash
    assert "//" not in data["url"].split("https://", 1)[1]


# ---------------------------------------------------------------------------
# Disabled / misconfigured company
# ---------------------------------------------------------------------------


async def test_disabled_company_returns_400(api_client: httpx.AsyncClient) -> None:
    """A company with jitsi_enabled=False gets a 400 with a helpful message."""
    # Default company starts with jitsi_enabled=False
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "not enabled" in detail.lower() or "video" in detail.lower()


async def test_enabled_but_no_domain_returns_400(api_client: httpx.AsyncClient) -> None:
    """jitsi_enabled=True without a domain → 400."""
    await _clear_jitsi_domain(api_client)
    case_id = await _create_case(api_client)

    resp = await _call(api_client, case_id)
    assert resp.status_code == 400, resp.text


# ---------------------------------------------------------------------------
# Missing case
# ---------------------------------------------------------------------------


async def test_unknown_case_returns_404(api_client: httpx.AsyncClient) -> None:
    """A non-existent case_id returns 404."""
    await _enable_jitsi(api_client)
    fake_id = uuid.uuid4().hex
    resp = await _call(api_client, fake_id)
    assert resp.status_code == 404, resp.text


# ---------------------------------------------------------------------------
# Access control (AUTH_DISABLED=false)
# ---------------------------------------------------------------------------


async def test_no_credentials_returns_401(strict_auth_client: httpx.AsyncClient) -> None:
    """When auth is on, a request without credentials gets 401."""
    # Enable Jitsi on the default company first (strict_auth_client is AUTH_DISABLED=false,
    # but admin settings require staff; we must enable it before using the strict client).
    # Instead, create a case under the default (disabled) company — the 401 fires
    # before the 400, which is the correct precedence.
    case_id = await _create_case(strict_auth_client)
    # Even though the calls create cases under AUTH_DISABLED=false, the case
    # creation itself requires no auth, so a case exists. The video-call route
    # requires case_access which needs a bearer token.
    resp = await _call(strict_auth_client, case_id)
    assert resp.status_code == 401, resp.text


async def test_invalid_proposal_token_returns_403(strict_auth_client: httpx.AsyncClient) -> None:
    """A bad proposal token (?t=...) returns 403."""
    case_id = await _create_case(strict_auth_client)

    resp = await _call(strict_auth_client, case_id, params={"t": "not-a-real-proposal-token"})
    assert resp.status_code == 403, resp.text
