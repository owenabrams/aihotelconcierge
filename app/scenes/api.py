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
"""Authored replay-scene routes (plan Task 16).

Follows the ``/api/admin`` and case-access conventions already established by
``app.map_admin_api``. Reads stay coordinate-free (the director references
story geometry by id), and publishing is permission- and flag-gated, writing an
immutable snapshot.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.auth import Principal, require_case_access, require_permission, require_staff
from app.db import CaseRepository, get_session_factory
from app.scenes.repository import ReplayConflictError
from app.scenes.service import SceneDirectorService, ScenesDisabledError, serialize_shot
from app.settings import get_settings
from app.tenant_permissions import CATALOGUE_PUBLISH

router = APIRouter()


def _new_session():
    return get_session_factory()()


@router.get("/api/cases/{case_id}/replay-shots")
async def case_replay_shots(
    case_id: str,
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Authorized, coordinate-free authored replay shots for one case.

    Non-staff callers only see a published snapshot; a draft snapshot is
    treated as unavailable rather than leaked.
    """
    async with _new_session() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
        principal = await require_case_access(case, authorization=authorization, token=t)
        if not get_settings().SCENES_ENABLED:
            return {"replay": None, "shots": []}
        service = SceneDirectorService(session)
        replay, shots = await service.get_latest(case_id)
    if replay is None or (not principal.is_staff and replay.status != "published"):
        return {"replay": None, "shots": []}
    return {
        "replay": {
            "replay_id": replay.id,
            "status": replay.status,
            "source_revision": replay.source_revision,
            "created_at": replay.created_at.isoformat() if replay.created_at else None,
        },
        "shots": shots,
    }


async def _author_response(case_id: str) -> dict[str, Any]:
    async with _new_session() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
        events = await repo.list_events(case_id)
        service = SceneDirectorService(session)
        replay, shots = await service.authorize(case, events)
    return {
        "replay": {
            "replay_id": replay.id,
            "status": replay.status,
            "source_revision": replay.source_revision,
            "source_digest": replay.source_digest,
        },
        "shots": [serialize_shot(shot) for shot in shots],
    }


@router.post("/api/admin/cases/{case_id}/replay-shots/author")
async def admin_author_replay_shots(
    case_id: str,
    principal: Principal = Depends(require_staff),
) -> dict[str, Any]:
    """Author (or reuse) the deterministic Nepal-style shot list for a case."""
    try:
        return await _author_response(case_id)
    except ScenesDisabledError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/admin/replays/{replay_id}/actions/publish")
async def admin_publish_replay(
    replay_id: str,
    principal: Principal = Depends(require_permission(CATALOGUE_PUBLISH)),
) -> dict[str, Any]:
    """Publish an authored replay snapshot (one-way, immutable)."""
    settings = get_settings()
    if not settings.SCENES_ENABLED:
        raise HTTPException(status_code=400, detail="authored replay scenes are disabled")
    if not settings.SCENE_PUBLISHING_ENABLED:
        raise HTTPException(status_code=400, detail="scene publishing is disabled")
    async with _new_session() as session:
        service = SceneDirectorService(session)
        try:
            replay = await service.publish(replay_id)
        except ScenesDisabledError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError:
            raise HTTPException(status_code=404, detail="replay snapshot not found") from None
        except ReplayConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "replay": {
            "replay_id": replay.id,
            "status": replay.status,
            "source_revision": replay.source_revision,
        }
    }


__all__ = ["router"]
