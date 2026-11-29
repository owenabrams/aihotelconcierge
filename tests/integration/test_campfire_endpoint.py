# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Integration tests for `POST /internal/campfire/tick` (Phase C cron endpoint).

Case + prompt setup is seeded directly into the per-test DB via the shared
session factory, then the bearer-protected cron endpoint is exercised over
HTTP through the ASGI client — proving the endpoint wiring (session scope,
token guard, pipeline call) works end to end.
"""

from __future__ import annotations

from datetime import timedelta

import httpx

from app.admin_repo import AdminRepository
from app.campfire import CAMPFIRE_PROMPTS
from app.db import CaseRepository, get_session_factory, session_scope
from app.settings import get_settings
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep, _utcnow

from .conftest import internal_headers


async def _seed_due_2h_prompt() -> tuple[str, CaseRepository]:
    """Create a POST_TRIP case (trip ended 3h ago) + an undelivered 2h prompt."""
    factory = get_session_factory()
    session = factory()
    repo = CaseRepository(session)
    case = SafariCase(
        user_id="user-1",
        current_step=SafariJourneyStep.POST_TRIP,
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
        trip_ended_at=_utcnow() - timedelta(hours=3),
    )
    await repo.create(case)
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")
    return case.id, repo


async def test_campfire_tick_delivers_and_chains(api_client: httpx.AsyncClient) -> None:
    """A due 2h prompt is delivered and the 24h prompt is scheduled via the cron endpoint."""
    case_id, repo = await _seed_due_2h_prompt()
    try:
        resp = await api_client.post("/internal/campfire/tick", headers=internal_headers())
    finally:
        await repo._session.close()

    assert resp.status_code == 200
    body = resp.json()
    assert body["delivered"] == 1
    assert isinstance(body["timestamp"], str)

    # Verify persistence through a fresh session.
    factory = get_session_factory()
    async with factory() as session:
        verify_repo = CaseRepository(session)
        prompts = await verify_repo.get_campfire_prompts(case_id)
    by_kind = {p["schedule_kind"]: p for p in prompts}
    assert by_kind["2h"]["delivered_at"] is not None
    # The seeded case has a client email and the (console, in this test env)
    # email provider is reachable, so the best-effort email fallback
    # succeeds and `delivery_channel` records "email" rather than the
    # "in_app_chat" label used when no email is on file or the send fails.
    assert by_kind["2h"]["delivery_channel"] == "email"
    assert by_kind["24h"]["delivered_at"] is None


async def test_campfire_tick_requires_bearer_token(api_client: httpx.AsyncClient) -> None:
    """The cron endpoint rejects calls without the internal bearer token."""
    resp = await api_client.post("/internal/campfire/tick")
    assert resp.status_code == 401


async def test_campfire_tick_noop_when_nothing_due(api_client: httpx.AsyncClient) -> None:
    """With no undelivered prompts the tick returns delivered=0."""
    resp = await api_client.post("/internal/campfire/tick", headers=internal_headers())
    assert resp.status_code == 200
    assert resp.json()["delivered"] == 0


async def test_durable_campfire_save_history_and_memoir_inclusion(
    api_client: httpx.AsyncClient,
) -> None:
    """The post-trip thread saves before its terminal SSE frame and is editable later."""
    settings = get_settings()
    settings.STORY_EXPERIENCE_ENABLED = True
    async with session_scope() as session:
        await AdminRepository(session).update_tenant_controls(
            settings.DEFAULT_COMPANY_ID,
            story_experience_enabled=True,
            zaabu_post_trip_enabled=True,
        )
    case_id, repo = await _seed_due_2h_prompt()
    try:
        created = await api_client.post(
            f"/api/cases/{case_id}/campfire/messages",
            json={
                "client_turn_id": "campfire-save-1",
                "message": "The sunset over camp was unforgettable.",
                "mode": "save_only",
            },
        )
        assert created.status_code == 200
        assert '"type": "case_update"' in created.text

        history = await api_client.get(f"/api/cases/{case_id}/campfire/messages")
        assert history.status_code == 200
        messages = history.json()["messages"]
        assert len(messages) == 1
        assert messages[0]["text"] == "The sunset over camp was unforgettable."

        included = await api_client.patch(
            f"/api/cases/{case_id}/campfire/messages/{messages[0]['id']}",
            json={"expected_revision": 0, "include_in_memoir": True},
        )
    finally:
        await repo._session.close()

    assert included.status_code == 200
    assert included.json()["message"]["include_in_memoir"] is True
    factory = get_session_factory()
    async with factory() as session:
        events = await CaseRepository(session).list_events(case_id)
    assert any(event.kind == "campfire_response" for event in events)
