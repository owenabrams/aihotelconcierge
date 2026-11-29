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
"""Repository/service immutability tests for authored replay snapshots."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.journey_story import build_journey_story
from app.scenes.director import AuthoredShot, direct_shots
from app.scenes.repository import ReplayConflictError, SceneRepository
from app.scenes.service import SceneDirectorService, ScenesDisabledError
from app.settings import Settings
from app.state_schema import (
    CaseEvent,
    ClientProfile,
    SafariCase,
    TripPreferences,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
def factory(db_url: str):
    return get_session_factory(db_url)


def _shot(kind: str, ordinal: int, *, stop_id: str | None = None) -> AuthoredShot:
    return AuthoredShot(
        ordinal=ordinal,
        kind=kind,
        stop_id=stop_id,
        camera_intent={"mode": "follow", "transition": "cut", "altitude_basis": "ground_clamp"},
        duration_ms=1000,
    )


def _case() -> SafariCase:
    return SafariCase(
        id="case-scenes",
        user_id="user-scenes",
        client=ClientProfile(name="Traveler", email="traveler@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
    )


async def _seed_case(session, case_id: str) -> None:
    """Insert a real ``cases`` row so child replay rows satisfy the FK."""
    case = SafariCase(
        id=case_id,
        user_id="user-seed",
        client=ClientProfile(name="Seed", email="seed@example.com"),
    )
    await CaseRepository(session).create(case)


async def test_create_and_read_roundtrip(factory) -> None:
    async with factory() as session:
        await _seed_case(session, "case-a")
        repo = SceneRepository(session)
        replay = await repo.create_replay(
            case_id="case-a",
            source_revision="rev-1",
            source_digest="digest-1",
            shots=[_shot("overview", 0), _shot("hold", 1, stop_id="day:1")],
        )
        rows = await repo.list_replay_shots(replay.id)
    assert [row.ordinal for row in rows] == [0, 1]
    assert [row.kind for row in rows] == ["overview", "hold"]


async def test_published_snapshots_are_immutable(factory) -> None:
    async with factory() as session:
        await _seed_case(session, "case-a")
        repo = SceneRepository(session)
        replay = await repo.create_replay(
            case_id="case-a",
            source_revision="rev-1",
            source_digest="d",
            shots=[_shot("overview", 0)],
        )
        published = await repo.publish_replay(replay.id)
        assert published.status == "published"
        with pytest.raises(ReplayConflictError):
            await repo.publish_replay(replay.id)  # already published
        with pytest.raises(ReplayConflictError):
            await repo.replace_replay_shots(replay.id, [_shot("hold", 1, stop_id="x")])


async def test_draft_regeneration_is_allowed(factory) -> None:
    async with factory() as session:
        await _seed_case(session, "case-a")
        repo = SceneRepository(session)
        replay = await repo.create_replay(
            case_id="case-a",
            source_revision="rev-1",
            source_digest="d",
            shots=[_shot("overview", 0)],
        )
        await repo.replace_replay_shots(
            replay.id, [_shot("overview", 0), _shot("travel", 1, stop_id="recorded:1")]
        )
        rows = await repo.list_replay_shots(replay.id)
    assert [row.kind for row in rows] == ["overview", "travel"]


async def test_service_authorize_is_disabled_by_default(factory) -> None:
    async with factory() as session:
        service = SceneDirectorService(session, settings=Settings())
        with pytest.raises(ScenesDisabledError):
            await service.authorize(_case(), [])


async def test_service_authorize_and_publish(factory) -> None:
    async with factory() as session:
        await _seed_case(session, "case-scenes")
        service = SceneDirectorService(
            session,
            settings=Settings(SCENES_ENABLED=True, SCENE_PUBLISHING_ENABLED=True),
        )
        events = [
            CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": True}),
            CaseEvent(actor="client", kind="location_update", payload={"lat": 1, "lng": 2}),
            CaseEvent(actor="client", kind="location_update", payload={"lat": 1.1, "lng": 2.1}),
        ]
        case = _case()
        replay, _ = await service.authorize(case, events)
        assert replay.status == "draft"
        # Idempotent for the same revision: no duplicate snapshot row.
        replay_again, shots_again = await service.authorize(case, events)
        assert replay_again.id == replay.id
        assert [shot.kind for shot in shots_again] == ["overview", "travel"]
        published = await service.publish(replay.id)
        assert published.status == "published"


def test_director_uses_service_source_revision() -> None:
    case = _case()
    from app.memoir_jobs import source_revision_for

    events: list[CaseEvent] = []
    page = build_journey_story(case, events)
    assert direct_shots(page)
    assert len(source_revision_for(case)) == 64


def test_service_serialize_never_leaks_numbers() -> None:
    from app.scenes.service import serialize_shot

    payload = serialize_shot(_shot("travel", 0, stop_id="recorded:1"))
    assert set(payload["camera_intent"]) <= {"mode", "transition", "altitude_basis"}
    assert all(isinstance(value, str) for value in payload["camera_intent"].values())
