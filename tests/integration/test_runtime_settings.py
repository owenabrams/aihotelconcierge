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
"""Runtime settings integration tests for ``GET/PUT /api/admin/runtime-settings``.

The endpoint lets the admin portal control infrastructure toggles
(Agent Engine, reasoning model id, database URL) without touching code.
Default rows are created idempotently on first GET. Staff-gated.
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.auth import Principal, require_staff
from app.db import get_engine
from app.settings import get_settings

pytestmark = pytest.mark.asyncio

INTERNAL_TOKEN = "test-internal-token"  # noqa: S105


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _staff_headers() -> dict[str, str]:
    """Bearer-auth header matching the fixture's INTERNAL_API_TOKEN."""
    return {"Authorization": f"Bearer {INTERNAL_TOKEN}"}


async def _get(api_client: httpx.AsyncClient) -> tuple[int, dict]:
    resp = await api_client.get("/api/admin/runtime-settings", headers=_staff_headers())
    return resp.status_code, (resp.json() if resp.status_code == 200 else {})


async def _put(api_client: httpx.AsyncClient, body: dict) -> tuple[int, dict]:
    resp = await api_client.put(
        "/api/admin/runtime-settings",
        json=body,
        headers=_staff_headers(),
    )
    return resp.status_code, (resp.json() if resp.status_code == 200 else {})


# ---------------------------------------------------------------------------
# strict_auth_client — AUTH_DISABLED=false
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like ``api_client`` but with ``AUTH_DISABLED=false`` for auth tests."""
    db_path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("PROPOSAL_TOKEN_SECRET", "test-proposal-secret")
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


async def test_get_creates_default_row(api_client: httpx.AsyncClient) -> None:
    """First GET creates an idempotent default row with all toggles off."""
    status, data = await _get(api_client)
    assert status == 200
    assert data["company_id"] == get_settings().DEFAULT_COMPANY_ID
    assert data["agent_engine_enabled"] is False
    assert data["agent_model_reasoning"] is None
    assert data["database_url"] is None
    assert data["updated_at"] is not None


async def test_get_is_idempotent(api_client: httpx.AsyncClient) -> None:
    """Multiple GETs return the same row (same company_id and settings)."""
    _, a = await _get(api_client)
    _, b = await _get(api_client)
    assert a["company_id"] == b["company_id"]
    assert a["agent_engine_enabled"] == b["agent_engine_enabled"]
    assert a["agent_model_reasoning"] == b["agent_model_reasoning"]


async def test_update_agent_engine_enabled(api_client: httpx.AsyncClient) -> None:
    """Enable Agent Engine and see it reflected."""
    # Default is off
    _, before = await _get(api_client)
    assert before["agent_engine_enabled"] is False

    status, after = await _put(api_client, {"agent_engine_enabled": True})
    assert status == 200
    assert after["agent_engine_enabled"] is True

    # Verify it persists
    _, check = await _get(api_client)
    assert check["agent_engine_enabled"] is True


async def test_update_agent_model_reasoning(api_client: httpx.AsyncClient) -> None:
    """Set and clear the reasoning model override."""
    # Set it
    status, data = await _put(api_client, {"agent_model_reasoning": "gemini-2.5-pro"})
    assert status == 200
    assert data["agent_model_reasoning"] == "gemini-2.5-pro"

    # Clear it (set to None / empty)
    status, data = await _put(api_client, {"agent_model_reasoning": None})
    assert status == 200
    assert data["agent_model_reasoning"] is None


async def test_update_database_url(api_client: httpx.AsyncClient) -> None:
    """Store a database URL reference."""
    neon_url = "postgresql+asyncpg://user:pass@ep-xyz.us-east-2.aws.neon.tech/safari"
    status, data = await _put(api_client, {"database_url": neon_url})
    assert status == 200
    assert data["database_url"] == neon_url


async def test_partial_update_preserves_other_fields(api_client: httpx.AsyncClient) -> None:
    """Updating one field doesn't touch the others."""
    # Set everything
    await _put(api_client, {
        "agent_engine_enabled": True,
        "agent_model_reasoning": "gemini-2.5-pro",
        "database_url": "postgresql://...",
    })

    # Partial update only agent_engine_enabled
    status, data = await _put(api_client, {"agent_engine_enabled": False})
    assert status == 200
    assert data["agent_engine_enabled"] is False
    assert data["agent_model_reasoning"] == "gemini-2.5-pro"
    assert data["database_url"] == "postgresql://..."


async def test_company_scoped_staff_cannot_read_or_update_runtime_settings(
    api_client: httpx.AsyncClient,
) -> None:
    """Platform credentials stay server-side for company-scoped administrators."""
    import app.fast_api_app as fast_api_app_module

    status, settings = await _put(
        api_client,
        {
            "google_maps_api_key": "maps-secret-must-not-leak",
            "database_url": "postgresql://user:password@db.example/safari",
        },
    )
    assert status == 200
    # Google Maps credentials are write-only, including for super-admin GET/PUT
    # responses, so a browser never receives a recoverable secret.
    assert settings["google_maps_api_key"] is None
    assert settings["google_maps_api_key_configured"] is True

    async def _company_scoped_staff() -> Principal:
        return Principal(
            uid="company-admin",
            email="company-admin@example.com",
            is_staff=True,
            company_id="company-1",
        )

    fast_api_app_module.app.dependency_overrides[require_staff] = _company_scoped_staff
    try:
        get_response = await api_client.get("/api/admin/runtime-settings")
        put_response = await api_client.put(
            "/api/admin/runtime-settings",
            json={"database_url": "postgresql://should-not-be-written"},
        )
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert get_response.status_code == 403
    assert put_response.status_code == 403
    assert "maps-secret-must-not-leak" not in get_response.text
    assert "password@db.example" not in get_response.text



# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


async def test_unauthenticated_returns_401(strict_auth_client: httpx.AsyncClient) -> None:
    """Without staff credentials, GET returns 401."""
    resp = await strict_auth_client.get("/api/admin/runtime-settings")
    assert resp.status_code == 401, resp.text

    resp = await strict_auth_client.put(
        "/api/admin/runtime-settings",
        json={"agent_engine_enabled": True},
    )
    assert resp.status_code == 401, resp.text
