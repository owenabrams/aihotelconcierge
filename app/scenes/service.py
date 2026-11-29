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
"""Authored replay scene service: authoring, read, and immutable publishing."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.journey_story import build_journey_story
from app.memoir_jobs import source_revision_for
from app.scenes.director import AuthoredShot, direct_shots
from app.scenes.repository import SceneRepository
from app.settings import Settings, get_settings
from app.state_schema import CaseEvent, SafariCase
from app.story_models import JourneyReplayORM

# Camera-intent keys allowed on the wire. The director only ever emits these,
# and they are all reference/enum values — no numbers, so no coordinate can
# leave this layer even by accident.
_CAMERA_INTENT_KEYS = frozenset({"mode", "transition", "altitude_basis"})


class ScenesDisabledError(RuntimeError):
    """Raised when authored replay scenes are disabled (global fail-closed)."""


def serialize_shot(shot: AuthoredShot) -> dict:
    """Serialize one authored shot for an authorized read, coordinate-free."""
    intent = {
        key: shot.camera_intent[key]
        for key in _CAMERA_INTENT_KEYS
        if key in shot.camera_intent
    }
    return {
        "ordinal": shot.ordinal,
        "kind": shot.kind,
        "stop_id": shot.stop_id,
        "camera_intent": intent,
        "source_refs": list(shot.source_refs),
        "duration_ms": shot.duration_ms,
    }


class SceneDirectorService:
    """Author and serve an immutable replay snapshot from the story read model."""

    def __init__(self, session: AsyncSession, *, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._repo = SceneRepository(session)

    @property
    def enabled(self) -> bool:
        """Fail closed: authored scenes need the global kill switch on."""
        return bool(self._settings.SCENES_ENABLED)

    async def authorize(
        self, case: SafariCase, events: list[CaseEvent]
    ) -> tuple[JourneyReplayORM, list[AuthoredShot]]:
        """Author (or reuse) the deterministic shot list for one case.

        One snapshot per source revision. Authoring is deterministic and
        idempotent: a matching revision returns the existing snapshot instead
        of rewriting history. A changed case mints a new revision, which mints
        a new snapshot row rather than mutating a published one.
        """
        if not self.enabled:
            raise ScenesDisabledError("authored replay scenes are disabled")
        source_revision = source_revision_for(case)
        page = build_journey_story(case, events)
        source_digest = page.revision
        shots = direct_shots(page)

        existing = await self._repo.get_replay_for_case(case.id, source_revision)
        if existing is not None:
            shots_rows = await self._repo.list_replay_shots(existing.id)
            return existing, [self._shot_from_row(row) for row in shots_rows]

        replay = await self._repo.create_replay(
            case_id=case.id,
            source_revision=source_revision,
            source_digest=source_digest,
            shots=shots,
        )
        return replay, shots

    async def get_latest(
        self, case_id: str
    ) -> tuple[JourneyReplayORM | None, list[dict]]:
        """Return the latest snapshot (draft or published) and its shots."""
        replay = await self._repo.get_replay_for_case_latest(case_id)
        if replay is None:
            return None, []
        rows = await self._repo.list_replay_shots(replay.id)
        return replay, [self._shot_row_dict(row) for row in rows]

    async def publish(self, replay_id: str) -> JourneyReplayORM:
        """Publish the snapshot (one-way, immutable)."""
        if not self.enabled:
            raise ScenesDisabledError("authored replay scenes are disabled")
        try:
            return await self._repo.publish_replay(replay_id)
        except KeyError as exc:
            raise KeyError(replay_id) from exc

    # -- row -> shot helpers ------------------------------------------------

    @staticmethod
    def _shot_from_row(row) -> AuthoredShot:
        return AuthoredShot(
            ordinal=row.ordinal,
            kind=row.kind,
            stop_id=row.stop_id,
            camera_intent=dict(row.camera_intent or {}),
            source_refs=list(row.source_refs or []),
            duration_ms=row.duration_ms,
        )

    @staticmethod
    def _shot_row_dict(row) -> dict:
        return serialize_shot(SceneDirectorService._shot_from_row(row))


__all__ = [
    "ScenesDisabledError",
    "SceneDirectorService",
    "serialize_shot",
]
