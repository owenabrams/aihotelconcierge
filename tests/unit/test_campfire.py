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
"""Tests for `app/campfire.py` — post-trip prompt scheduling & delivery pipeline.

Runs against a fresh tmp-file sqlite DB per test (async, pytest-asyncio),
mirroring `tests/unit/test_repository.py`.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from app.campfire import (
    CAMPFIRE_PROMPTS,
    SCHEDULE,
    process_campfire_schedule,
    tick_campfire,
)
from app.db import CaseRepository, create_all_tables, ensure_default_company, get_session_factory
from app.resume_handler import SafariResumeHandler
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep, _utcnow


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file, tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def repo(db_url: str) -> CaseRepository:
    """A `CaseRepository` bound to a fresh session on `db_url`."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        yield CaseRepository(session)


def _make_post_trip_case(*, trip_ended_at) -> SafariCase:
    """A SafariCase already in POST_TRIP with the given trip_ended_at."""
    return SafariCase(
        user_id="user-1",
        current_step=SafariJourneyStep.POST_TRIP,
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
        trip_ended_at=trip_ended_at,
    )


async def test_deliver_due_2h_prompt_and_chain_24h(repo: CaseRepository) -> None:
    """A due 2h prompt is delivered and the 24h prompt is scheduled."""
    # Trip ended 3h ago — the 2h delay has elapsed, 24h has not.
    trip_ended = _utcnow() - timedelta(hours=3)
    case = await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 1
    prompts = await repo.get_campfire_prompts(case.id)
    by_kind = {p["schedule_kind"]: p for p in prompts}
    # The 2h prompt is now delivered. The case has a client email and the
    # (console, in this test env) email provider is reachable, so the best-
    # effort email fallback succeeds and `delivery_channel` records "email"
    # rather than the "in_app_chat" label used when no email is on file or
    # the send fails — see `test_email_fallback_used_when_no_client_email`.
    assert by_kind["2h"]["delivered_at"] is not None
    assert by_kind["2h"]["delivery_channel"] == "email"
    # The next prompt in the sequence was scheduled and is still undelivered.
    assert "24h" in by_kind
    assert by_kind["24h"]["delivered_at"] is None
    assert by_kind["24h"]["prompt_text"] == CAMPFIRE_PROMPTS["24h"]


async def test_not_due_prompt_is_left_undelivered(repo: CaseRepository) -> None:
    """A prompt whose schedule delay has not elapsed is not delivered."""
    # Trip ended 1h ago — the 2h delay has NOT elapsed.
    trip_ended = _utcnow() - timedelta(hours=1)
    case = await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 0
    prompts = await repo.get_campfire_prompts(case.id)
    assert len(prompts) == 1
    assert prompts[0]["delivered_at"] is None
    assert "24h" not in {p["schedule_kind"] for p in prompts}


async def test_no_undelivered_prompts_returns_zero(repo: CaseRepository) -> None:
    """With no undelivered prompts the tick is a no-op returning 0."""
    trip_ended = _utcnow() - timedelta(hours=3)
    await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 0


async def test_tick_campfire_returns_summary(repo: CaseRepository) -> None:
    """`tick_campfire` wraps the pipeline and returns a delivered/timestamp summary."""
    trip_ended = _utcnow() - timedelta(hours=3)
    case = await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")

    result = await tick_campfire(repo._session)

    assert result["delivered"] == 1
    assert isinstance(result["timestamp"], str)


async def test_terminal_30d_prompt_schedules_no_next(repo: CaseRepository) -> None:
    """Delivering the terminal 30d prompt does not chain a further prompt."""
    # 30d ago is well past every delay, so the 30d prompt is immediately due.
    trip_ended = _utcnow() - timedelta(days=31)
    case = await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["30d"], "30d")

    assert SCHEDULE["30d"][1] is None  # terminal by construction

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 1
    prompts = await repo.get_campfire_prompts(case.id)
    assert len(prompts) == 1
    assert prompts[0]["schedule_kind"] == "30d"
    assert prompts[0]["delivered_at"] is not None


async def test_no_client_email_falls_back_to_in_app_chat(repo: CaseRepository) -> None:
    """A case with no client email keeps the "in_app_chat" delivery label."""
    trip_ended = _utcnow() - timedelta(hours=3)
    case = SafariCase(
        user_id="user-1",
        current_step=SafariJourneyStep.POST_TRIP,
        client=ClientProfile(name="No Email Guy", email=None),
        trip_ended_at=trip_ended,
    )
    case = await repo.create(case)
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 1
    prompts = await repo.get_campfire_prompts(case.id)
    by_kind = {p["schedule_kind"]: p for p in prompts}
    assert by_kind["2h"]["delivery_channel"] == "in_app_chat"


async def test_db_backed_definitions_drive_delay_and_chain(repo: CaseRepository) -> None:
    """Admin-defined `CampfirePromptDefinitionORM` rows drive delay/chaining,
    not the hardcoded `SCHEDULE`/`CAMPFIRE_PROMPTS` dicts — proving the CRUD
    "add"/"remove"/reorder verbs actually change delivery behaviour: a
    company can add a brand-new 6th prompt with an arbitrary `delay_hours`
    and it chains correctly by `sort_order`, independent of the fixed
    2h/24h/3d/7d/30d kinds.
    """
    from app.admin_repo import AdminRepository
    from app.settings import get_settings

    settings = get_settings()
    company_id = settings.DEFAULT_COMPANY_ID
    admin_repo = AdminRepository(repo._session)
    await admin_repo.create_campfire_prompt_definition(
        company_id=company_id,
        schedule_kind="custom-1h",
        delay_hours=1.0,
        prompt_text="Custom first prompt",
        sort_order=0,
    )
    await admin_repo.create_campfire_prompt_definition(
        company_id=company_id,
        schedule_kind="custom-6h",
        delay_hours=6.0,
        prompt_text="Custom second prompt",
        sort_order=1,
    )

    trip_ended = _utcnow() - timedelta(hours=2)
    case = await repo.create(_make_post_trip_case(trip_ended_at=trip_ended))
    case.company_id = company_id
    await repo.add_campfire_prompt(case.id, "Custom first prompt", "custom-1h")

    delivered = await process_campfire_schedule(repo._session)

    assert delivered == 1
    prompts = await repo.get_campfire_prompts(case.id)
    by_kind = {p["schedule_kind"]: p for p in prompts}
    assert by_kind["custom-1h"]["delivered_at"] is not None
    assert "custom-6h" in by_kind
    assert by_kind["custom-6h"]["delivered_at"] is None
    assert by_kind["custom-6h"]["prompt_text"] == "Custom second prompt"


async def test_first_prompt_uses_lowest_active_definition(repo: CaseRepository) -> None:
    """Entering POST_TRIP starts from authored order, not hardcoded ``2h``."""
    from app.admin_repo import AdminRepository
    from app.settings import get_settings

    company_id = get_settings().DEFAULT_COMPANY_ID
    admin = AdminRepository(repo._session)
    await admin.create_campfire_prompt_definition(
        company_id, "later", 24, "Later prompt", sort_order=5
    )
    first = await admin.create_campfire_prompt_definition(
        company_id, "welcome-home", 0, "Operator's first reflection", sort_order=0
    )
    case = await repo.create(_make_post_trip_case(trip_ended_at=_utcnow()))
    case.company_id = company_id

    await SafariResumeHandler(repo)._schedule_first_campfire(case)

    prompts = await repo.get_campfire_prompts(case.id)
    assert len(prompts) == 1
    assert prompts[0]["definition_id"] == first.id
    assert prompts[0]["schedule_kind"] == "welcome-home"
    assert prompts[0]["prompt_text"] == "Operator's first reflection"


async def test_renamed_definition_keeps_identity_chain(repo: CaseRepository) -> None:
    """Changing a display label does not orphan a scheduled definition prompt."""
    from app.admin_repo import AdminRepository
    from app.settings import get_settings

    admin = AdminRepository(repo._session)
    company_id = get_settings().DEFAULT_COMPANY_ID
    first = await admin.create_campfire_prompt_definition(
        company_id, "before-rename", 0, "First", sort_order=0
    )
    second = await admin.create_campfire_prompt_definition(
        company_id, "second", 1, "Second", sort_order=1
    )
    case = await repo.create(_make_post_trip_case(trip_ended_at=_utcnow() - timedelta(hours=2)))
    case.company_id = company_id
    await repo.add_campfire_prompt(case.id, "First", "before-rename", first.id)
    await admin.update_campfire_prompt_definition(first.id, schedule_kind="renamed")

    assert await process_campfire_schedule(repo._session) == 1
    prompts = await repo.get_campfire_prompts(case.id)
    next_prompt = next(prompt for prompt in prompts if prompt["definition_id"] == second.id)
    assert next_prompt["prompt_text"] == "Second"


async def test_deactivated_definition_is_not_delivered_or_fallback(repo: CaseRepository) -> None:
    """An admin deactivation suppresses its scheduled prompt rather than legacy fallback."""
    from app.admin_repo import AdminRepository
    from app.settings import get_settings

    admin = AdminRepository(repo._session)
    definition = await admin.create_campfire_prompt_definition(
        get_settings().DEFAULT_COMPANY_ID, "custom", 0, "Do not send", sort_order=0
    )
    case = await repo.create(_make_post_trip_case(trip_ended_at=_utcnow() - timedelta(hours=2)))
    await repo.add_campfire_prompt(case.id, "Do not send", "custom", definition.id)
    await admin.update_campfire_prompt_definition(definition.id, is_active=False)

    assert await process_campfire_schedule(repo._session) == 0
    assert (await repo.get_campfire_prompts(case.id))[0]["delivered_at"] is None


async def test_no_successful_channel_leaves_prompt_pending(repo: CaseRepository, monkeypatch) -> None:
    """Delivery state changes only after in-app chat or email actually succeeds."""
    import app.campfire as campfire

    case = await repo.create(_make_post_trip_case(trip_ended_at=_utcnow() - timedelta(hours=3)))
    await repo.add_campfire_prompt(case.id, CAMPFIRE_PROMPTS["2h"], "2h")

    async def unavailable(*args, **kwargs):
        return False

    monkeypatch.setattr(campfire, "_deliver_in_app_chat", unavailable)
    monkeypatch.setattr(campfire, "_send_campfire_email", unavailable)
    assert await process_campfire_schedule(repo._session) == 0
    prompt = (await repo.get_campfire_prompts(case.id))[0]
    assert prompt["delivered_at"] is None
    assert prompt["delivery_channel"] is None
