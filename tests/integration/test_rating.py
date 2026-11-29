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
"""Integration tests for `POST /api/cases/{id}/rating` (Phase C rating endpoint).

The endpoint persists the client's post-trip star rating as an append-only
`rating_submitted` `CaseEvent` (one per case), gated by the shared
`require_case_access` rules (bearer or proposal token). Cases are seeded to
POST_TRIP directly via the per-test DB session (mirroring
`test_memoir_endpoints.py`) so the gate, validation, and audit trail are
exercised without driving the full create -> ... -> POST_TRIP chain.

A `strict_auth_client` fixture (``AUTH_DISABLED=false``) exercises the
`require_case_access` enforcement paths the default ``AUTH_DISABLED=true``
fixture bypasses: no credentials -> 401, an invalid proposal token -> 403.
"""

from __future__ import annotations

import importlib
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import httpx
import pytest

from app.db import CaseRepository, get_engine, session_scope
from app.settings import get_settings
from app.state_schema import SafariJourneyStep

pytestmark = pytest.mark.asyncio

PROPOSAL_SECRET = "test-proposal-secret"  # noqa: S105
INTERNAL_TOKEN = "test-internal-token"  # noqa: S105


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_case(api_client: httpx.AsyncClient, *, name: str = "Amara") -> str:
    """Create a case via the public route and return its id (INQUIRY_RECEIVED)."""
    resp = await api_client.post("/api/cases", json={"name": name, "email": "amara@example.com"})
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


async def _seed_post_trip(api_client: httpx.AsyncClient, case_id: str) -> None:
    """Mark `case_id` as POST_TRIP directly in the per-test DB."""
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        seeded = case.model_copy(
            update={
                "current_step": SafariJourneyStep.POST_TRIP,
                "trip_ended_at": datetime(2026, 7, 12, 18, 0, tzinfo=timezone.utc),
            }
        )
        await repo.save(seeded)


async def _rating_events(case_id: str) -> list:
    """Full `rating_submitted` events read via the repo (the events route
    redacts `detail`/`payload` for non-staff under AUTH_DISABLED=true)."""
    async with session_scope() as session:
        events = await CaseRepository(session).list_events(case_id)
    return [e for e in events if e.kind == "rating_submitted"]


async def _submit_rating(
    api_client: httpx.AsyncClient,
    case_id: str,
    *,
    stars: int,
    comment: str | None = None,
    params: dict | None = None,
) -> httpx.Response:
    body: dict = {"stars": stars}
    if comment is not None:
        body["comment"] = comment
    return await api_client.post(f"/api/cases/{case_id}/rating", json=body, params=params)


# ---------------------------------------------------------------------------
# strict_auth_client — AUTH_DISABLED=false, for the require_case_access matrix
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like `api_client` but with AUTH_DISABLED=false (no Firebase in CI).

    Lets the no-credentials (-> 401) and invalid-proposal-token (-> 403)
    branches of `require_case_access` be exercised.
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


async def test_submit_rating_with_comment(api_client: httpx.AsyncClient) -> None:
    """A 5-star rating with a comment is persisted as a rating_submitted event."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await _submit_rating(api_client, case_id, stars=5, comment="Amazing trip!")
    assert resp.status_code == 200, resp.text
    case = resp.json()["case"]
    assert case["current_step"] == "POST_TRIP"

    events = await _rating_events(case_id)
    assert len(events) == 1
    event = events[0]
    assert event.actor == "client"
    assert event.kind == "rating_submitted"
    assert event.detail == json.dumps(
        {"stars": 5, "comment": "Amazing trip!", "share_trail_consent": False}
    )
    assert event.payload == {
        "stars": 5,
        "comment": "Amazing trip!",
        "share_trail_consent": False,
    }


async def test_submit_rating_without_comment(api_client: httpx.AsyncClient) -> None:
    """A rating with no comment stores a null comment in the event detail."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await _submit_rating(api_client, case_id, stars=4)
    assert resp.status_code == 200, resp.text

    events = await _rating_events(case_id)
    assert len(events) == 1
    assert events[0].detail == json.dumps(
        {"stars": 4, "comment": None, "share_trail_consent": False}
    )
    assert events[0].payload == {
        "stars": 4,
        "comment": None,
        "share_trail_consent": False,
    }


async def test_submit_rating_all_star_values(api_client: httpx.AsyncClient) -> None:
    """Each valid star value 1–5 is accepted on its own case."""
    for stars in (1, 2, 3, 4, 5):
        case_id = await _create_case(api_client)
        await _seed_post_trip(api_client, case_id)
        resp = await _submit_rating(api_client, case_id, stars=stars)
        assert resp.status_code == 200, (stars, resp.text)
        events = await _rating_events(case_id)
        assert events[0].payload["stars"] == stars


async def test_submit_rating_whitespace_comment_normalized(
    api_client: httpx.AsyncClient,
) -> None:
    """A whitespace-only comment is stored as null (stripped to empty -> None)."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await _submit_rating(api_client, case_id, stars=3, comment="   ")
    assert resp.status_code == 200, resp.text
    events = await _rating_events(case_id)
    assert events[0].payload["comment"] is None


# ---------------------------------------------------------------------------
# Validation -> 422
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stars", [0, 6, -1])
async def test_submit_rating_invalid_stars_422(api_client: httpx.AsyncClient, stars: int) -> None:
    """Stars outside 1–5 (0, 6, negative) are rejected with 422 before the
    case is mutated — no rating_submitted event is appended."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await _submit_rating(api_client, case_id, stars=stars)
    assert resp.status_code == 422, (stars, resp.text)
    assert await _rating_events(case_id) == []


async def test_submit_rating_comment_too_long_422(
    api_client: httpx.AsyncClient,
) -> None:
    """A comment over 500 characters is rejected with 422."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await _submit_rating(api_client, case_id, stars=5, comment="x" * 501)
    assert resp.status_code == 422, resp.text
    assert await _rating_events(case_id) == []


async def test_submit_rating_missing_stars_422(
    api_client: httpx.AsyncClient,
) -> None:
    """A body without `stars` is rejected with 422."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    resp = await api_client.post(f"/api/cases/{case_id}/rating", json={"comment": "hi"})
    assert resp.status_code == 422, resp.text


# ---------------------------------------------------------------------------
# Wrong step -> 400
# ---------------------------------------------------------------------------


async def test_submit_rating_wrong_step_400(api_client: httpx.AsyncClient) -> None:
    """A rating on a case that is not POST_TRIP is rejected with 400."""
    case_id = await _create_case(api_client)  # INQUIRY_RECEIVED

    resp = await _submit_rating(api_client, case_id, stars=5, comment="ok")
    assert resp.status_code == 400, resp.text
    assert "POST_TRIP" in resp.json()["detail"]
    assert await _rating_events(case_id) == []


# ---------------------------------------------------------------------------
# Duplicate -> 409
# ---------------------------------------------------------------------------


async def test_submit_rating_duplicate_409(api_client: httpx.AsyncClient) -> None:
    """A second rating on an already-rated case is rejected with 409."""
    case_id = await _create_case(api_client)
    await _seed_post_trip(api_client, case_id)

    first = await _submit_rating(api_client, case_id, stars=5, comment="Great")
    assert first.status_code == 200, first.text

    second = await _submit_rating(api_client, case_id, stars=2, comment="Changed my mind")
    assert second.status_code == 409, second.text
    assert "already been rated" in second.json()["detail"]

    # Exactly one rating_submitted event was persisted (the first one).
    events = await _rating_events(case_id)
    assert len(events) == 1
    assert events[0].payload["stars"] == 5


# ---------------------------------------------------------------------------
# Access control -> 401 / 403
# ---------------------------------------------------------------------------


async def test_submit_rating_no_credentials_401_under_strict_auth(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """Without any credential the rating endpoint returns 401."""
    case_id = await _create_case(strict_auth_client)
    await _seed_post_trip(strict_auth_client, case_id)

    resp = await _submit_rating(strict_auth_client, case_id, stars=5, comment="ok")
    assert resp.status_code == 401, resp.text


async def test_submit_rating_invalid_proposal_token_403(
    strict_auth_client: httpx.AsyncClient,
) -> None:
    """An invalid proposal `?t=` token returns 403."""
    case_id = await _create_case(strict_auth_client)
    await _seed_post_trip(strict_auth_client, case_id)

    resp = await _submit_rating(
        strict_auth_client, case_id, stars=5, params={"t": "not-a-real-token"}
    )
    assert resp.status_code == 403, resp.text
