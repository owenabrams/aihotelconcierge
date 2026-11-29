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
"""Persistence for authored replay snapshots and their shots.

``JourneyReplayORM`` is an immutable source snapshot; once published it is never
mutated. Draft snapshots may be regenerated in place, but publishing is a
one-way transition and shot replacement on a published snapshot is refused.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.scenes.director import AuthoredShot
from app.story_models import JourneyReplayORM, JourneyReplayShotORM


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ReplayConflictError(ValueError):
    """Raised when a draft/published transition is invalid (e.g. mutating a
    published snapshot or publishing one that is not a draft)."""


class SceneRepository:
    """Read/write access to ``journey_replays`` / ``journey_replay_shots``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- snapshot -----------------------------------------------------------

    async def create_replay(
        self,
        *,
        case_id: str,
        source_revision: str,
        source_digest: str,
        shots: list[AuthoredShot],
        status: str = "draft",
    ) -> JourneyReplayORM:
        replay = JourneyReplayORM(
            case_id=case_id,
            source_revision=source_revision,
            source_digest=source_digest,
            status=status,
        )
        self._session.add(replay)
        await self._session.flush()
        for shot in shots:
            self._session.add(
                JourneyReplayShotORM(replay_id=replay.id, **shot.as_orm_kwargs())
            )
        await self._session.commit()
        return replay

    async def get_replay(self, replay_id: str) -> JourneyReplayORM | None:
        return await self._session.get(JourneyReplayORM, replay_id)

    async def get_replay_for_case(
        self, case_id: str, source_revision: str
    ) -> JourneyReplayORM | None:
        result = await self._session.execute(
            select(JourneyReplayORM)
            .where(
                JourneyReplayORM.case_id == case_id,
                JourneyReplayORM.source_revision == source_revision,
            )
            .order_by(JourneyReplayORM.created_at.desc())
        )
        return result.scalars().first()

    async def get_replay_for_case_latest(self, case_id: str) -> JourneyReplayORM | None:
        result = await self._session.execute(
            select(JourneyReplayORM)
            .where(JourneyReplayORM.case_id == case_id)
            .order_by(JourneyReplayORM.created_at.desc())
        )
        return result.scalars().first()

    async def list_replay_shots(self, replay_id: str) -> list[JourneyReplayShotORM]:
        result = await self._session.execute(
            select(JourneyReplayShotORM)
            .where(JourneyReplayShotORM.replay_id == replay_id)
            .order_by(JourneyReplayShotORM.ordinal.asc())
        )
        return list(result.scalars())

    # -- mutation (drafts only) ---------------------------------------------

    async def replace_replay_shots(
        self, replay_id: str, shots: list[AuthoredShot]
    ) -> JourneyReplayORM:
        """Atomic shot replacement for a *draft* snapshot.

        Published snapshots are immutable and raise ``ReplayConflictError``.
        """
        replay = await self._session.get(JourneyReplayORM, replay_id)
        if replay is None:
            raise KeyError(replay_id)
        if replay.status == "published":
            raise ReplayConflictError("published replay snapshots are immutable")
        await self._session.execute(
            delete(JourneyReplayShotORM).where(JourneyReplayShotORM.replay_id == replay_id)
        )
        for shot in shots:
            self._session.add(
                JourneyReplayShotORM(replay_id=replay_id, **shot.as_orm_kwargs())
            )
        await self._session.commit()
        return replay

    async def publish_replay(self, replay_id: str) -> JourneyReplayORM:
        """One-way publish transition (draft -> published)."""
        replay = await self._session.get(JourneyReplayORM, replay_id)
        if replay is None:
            raise KeyError(replay_id)
        if replay.status == "published":
            raise ReplayConflictError("replay snapshot is already published")
        if replay.status != "draft":
            raise ReplayConflictError("only draft replay snapshots can be published")
        replay.status = "published"
        await self._session.commit()
        return replay


__all__ = ["ReplayConflictError", "SceneRepository"]
