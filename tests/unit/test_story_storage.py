"""Focused durable storage, deletion, and evidence-only backfill tests."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.state_schema import (
    CampfirePromptORM,
    CaseEvent,
    CaseEventORM,
    CaseORM,
    ClientProfile,
    SafariCase,
)
from app.story_models import CampfireMessageORM, CampfireTurnORM, CaseRatingORM, MemoirEditionORM
from app.story_repository import StoryConflictError, StoryRepository


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"story_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


async def _case(factory) -> SafariCase:
    async with factory() as session:
        case = SafariCase(user_id="story-user", client=ClientProfile(email="story@example.com"))
        await CaseRepository(session).create(case)
        return case


async def test_turn_idempotency_and_progress_optimistic_revision(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = await _case(factory)
    async with factory() as session:
        repository = StoryRepository(session)
        turn = await repository.create_turn(
            case_id=case.id, tenant_id=None, client_turn_id="device-uuid", request_digest="a" * 64
        )
        turn_id = turn.id
        duplicate = await repository.create_turn(
            case_id=case.id, tenant_id=None, client_turn_id="device-uuid", request_digest="a" * 64
        )
        assert duplicate.id == turn.id
        with pytest.raises(StoryConflictError, match="different request"):
            await repository.create_turn(
                case_id=case.id,
                tenant_id=None,
                client_turn_id="device-uuid",
                request_digest="b" * 64,
            )
        with pytest.raises(StoryConflictError, match="another chat turn"):
            await repository.create_turn(
                case_id=case.id,
                tenant_id=None,
                client_turn_id="parallel-device-uuid",
                request_digest="c" * 64,
            )
        await repository.update_turn(turn_id, status="completed")
        next_turn = await repository.create_turn(
            case_id=case.id,
            tenant_id=None,
            client_turn_id="next-device-uuid",
            request_digest="d" * 64,
        )
        assert next_turn.id != turn_id
        progress = await repository.update_progress(
            case_id=case.id, expected_revision=1, last_stop_id="day-1"
        )
        assert progress.revision == 1
        progress = await repository.update_progress(
            case_id=case.id, expected_revision=1, replay_completed_revision="story-v1"
        )
        assert progress.revision == 2
        with pytest.raises(StoryConflictError):
            await repository.update_progress(
                case_id=case.id, expected_revision=1, last_stop_id="day-2"
            )


async def test_case_delete_removes_story_rows_and_jobs(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = await _case(factory)
    async with factory() as session:
        story = StoryRepository(session)
        turn = await story.create_turn(
            case_id=case.id, tenant_id=None, client_turn_id="delete-turn", request_digest="d" * 64
        )
        await story.add_message(
            case_id=case.id, turn_id=turn.id, ordinal=0, role="traveler", text="Remember this"
        )
        await story.create_memoir_job(
            case_id=case.id, source_revision="v1", request_key="delete-job"
        )
        assert await CaseRepository(session).delete(case.id)
        assert (await session.execute(select(CampfireTurnORM))).scalars().all() == []
        assert (await session.execute(select(CampfireMessageORM))).scalars().all() == []


def _backfill_module():
    path = Path(__file__).parents[2] / "scripts" / "backfill_safari_story.py"
    spec = importlib.util.spec_from_file_location("backfill_safari_story_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_backfill_uses_only_attributable_legacy_evidence(db_url: str, monkeypatch) -> None:
    factory = get_session_factory(db_url)
    case = await _case(factory)
    async with factory() as session:
        case_row = await session.get(CaseORM, case.id)
        assert case_row is not None
        case_row.payload = {
            **case_row.payload,
            "memoir_artifact_id": "memoir-v3",
            "memoir_version": 3,
        }
        session.add(
            CampfirePromptORM(
                id="prompt-1",
                case_id=case.id,
                prompt_text="What stayed with you?",
                schedule_kind="24h",
                delivered_at=datetime.now(timezone.utc),
            )
        )
        valid = CaseEvent(
            actor="client", kind="campfire_response", payload={"text": "The lions at dusk."}
        )
        invalid = CaseEvent(
            actor="agent", kind="campfire_response", payload={"text": "invented assistant prose"}
        )
        rating = CaseEvent(
            actor="client", kind="rating_submitted", payload={"stars": 5, "comment": "Wonderful"}
        )
        later_rating = CaseEvent(actor="client", kind="rating_submitted", payload={"stars": 1})
        for event in (valid, invalid, rating, later_rating):
            session.add(
                CaseEventORM(
                    id=event.id,
                    case_id=case.id,
                    ts=event.ts,
                    actor=event.actor,
                    kind=event.kind,
                    payload=event.model_dump(mode="json"),
                )
            )
        await session.commit()

    module = _backfill_module()
    monkeypatch.setattr(module, "get_session_factory", lambda: factory)
    dry_counts = await module.run(apply=False, batch_size=10, reset_checkpoint=True)
    assert dry_counts == {"editions": 1, "prompts": 1, "reflections": 1, "ratings": 1}
    counts = await module.run(apply=True, batch_size=10, reset_checkpoint=True)
    assert counts == dry_counts

    async with factory() as session:
        assert (
            await session.execute(select(MemoirEditionORM))
        ).scalars().one().completeness == "unknown"
        messages = (await session.execute(select(CampfireMessageORM))).scalars().all()
        assert [message.text for message in messages if message.role == "traveler"] == [
            "The lions at dusk."
        ]
        assert (await session.execute(select(CaseRatingORM))).scalars().one().stars == 5
