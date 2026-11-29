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
"""Tests for `app/live_safari.py::LiveSafariManager` (Task 5).

Runs against a fresh tmp-file sqlite DB per test (async, pytest-asyncio),
mirroring `tests/unit/test_repository.py`'s fixture style.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.live_safari import (
    LiveSafariManager,
    make_case_access_token,
    make_proposal_token,
    verify_case_access_token,
)
from app.settings import Settings
from app.state_schema import (
    ClientProfile,
    ProposalRecord,
    SafariJourneyStep,
    SightingPhoto,
    SightingRecord,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def repo(db_url: str) -> CaseRepository:
    factory = get_session_factory(db_url)
    async with factory() as session:
        yield CaseRepository(session)


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.chdir(tmp_path)
    return Settings(
        PROPOSAL_TOKEN_SECRET="test-secret",  # noqa: S106
        PUBLIC_BASE_URL="https://safari.example.com",
    )


@pytest.fixture
def manager(repo: CaseRepository, settings: Settings) -> LiveSafariManager:
    return LiveSafariManager(repo, session_service=None, settings=settings)


async def test_create_case_persists_inquiry_received(
    manager: LiveSafariManager, repo: CaseRepository
) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")

    assert case.current_step == SafariJourneyStep.INQUIRY_RECEIVED
    assert case.session_id is None  # no session_service configured

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.INQUIRY_RECEIVED
    assert fetched.client.email == "jane@example.com"


async def test_create_case_generates_unique_ids(manager: LiveSafariManager) -> None:
    client = ClientProfile(name="A", email="a@example.com")
    case1 = await manager.create_case(client, source="website")
    case2 = await manager.create_case(client, source="website")
    assert case1.id != case2.id


async def test_store_artifact_writes_local_file(
    manager: LiveSafariManager, tmp_path
) -> None:
    path_str = await manager.store_artifact(
        "case-abc", "proposal-v1", "<html>hi</html>", title="Proposal v1", kind="proposal"
    )
    from pathlib import Path

    path = Path(path_str)
    assert path.exists()
    assert path.read_text(encoding="utf-8") == "<html>hi</html>"
    assert "case-abc" in str(path)


async def test_case_payload_shape_includes_time_in_state(
    manager: LiveSafariManager, repo: CaseRepository
) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")

    payload = await manager.case_payload(case)

    assert payload["id"] == case.id
    assert payload["current_step"] == "INQUIRY_RECEIVED"
    assert payload["time_in_state_seconds"] >= 0
    assert payload["latest_proposal_url"] is None
    assert payload["open_escalations"] == []
    assert payload["redacted_for_client"] is False
    # `access_token` (case-access bearer, see make_case_access_token) grants a
    # brand-new, proposal-less case's client immediate chat access with no
    # login — must be present on every case_payload, not just cases with a
    # proposal (which get a *separate*, version-scoped proposal token).
    assert payload["access_token"] == make_case_access_token(
        case.id, secret=manager._settings.PROPOSAL_TOKEN_SECRET
    )


def test_case_access_token_roundtrip() -> None:
    secret = "test-secret"  # noqa: S105
    token = make_case_access_token("case-abc", secret=secret)
    assert token.startswith("case-access:case-abc:")
    assert verify_case_access_token("case-abc", token, secret=secret)
    # Wrong case id, wrong secret, and garbage all fail closed (never raise).
    assert not verify_case_access_token("case-xyz", token, secret=secret)
    assert not verify_case_access_token("case-abc", token, secret="other-secret")
    assert not verify_case_access_token("case-abc", "not-a-token", secret=secret)
    assert not verify_case_access_token("case-abc", "", secret=secret)


async def test_case_payload_includes_latest_proposal_url(
    manager: LiveSafariManager, settings: Settings
) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    case_with_proposal = case.model_copy(
        update={
            "proposals": [
                ProposalRecord(
                    version=1,
                    package_id="tz-serengeti-budget-camping-6d",
                    price_usd=2900.0,
                    html_artifact_id="proposal-v1",
                    token=make_proposal_token(case.id, 1, secret=settings.PROPOSAL_TOKEN_SECRET),
                )
            ]
        }
    )

    payload = await manager.case_payload(case_with_proposal)

    assert payload["latest_proposal_url"] is not None
    assert payload["latest_proposal_url"].startswith("https://safari.example.com/api/proposals/")
    assert f"/{case.id}/1?t=" in payload["latest_proposal_url"]


async def test_proposal_url_token_verifies(
    manager: LiveSafariManager, settings: Settings
) -> None:
    from app.live_safari import verify_proposal_token

    url = await manager.proposal_url("case-xyz", 3)
    token = url.split("t=")[-1]
    assert verify_proposal_token("case-xyz", 3, token, secret=settings.PROPOSAL_TOKEN_SECRET)


async def test_artifact_response_requires_valid_proposal_token(
    manager: LiveSafariManager, settings: Settings
) -> None:
    await manager.store_artifact("case-tok", "proposal-v1", "<html>secret</html>", "p", "proposal")

    good_token = make_proposal_token("case-tok", 1, secret=settings.PROPOSAL_TOKEN_SECRET)
    response = await manager.artifact_response("case-tok", "proposal-v1", good_token)
    assert response.body.decode("utf-8") == "<html>secret</html>"

    with pytest.raises(HTTPException) as exc_info:
        await manager.artifact_response("case-tok", "proposal-v1", "wrong-token")
    assert exc_info.value.status_code == 403


async def test_missing_legacy_artifact_is_unavailable(manager: LiveSafariManager) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await manager.artifact_response("case-none", "email-welcome-20260101", "irrelevant")
    assert exc_info.value.status_code == 410


async def test_artifact_response_marks_missing_proposal_unavailable(
    manager: LiveSafariManager, settings: Settings
) -> None:
    good_token = make_proposal_token("case-none", 9, secret=settings.PROPOSAL_TOKEN_SECRET)
    with pytest.raises(HTTPException) as exc_info:
        await manager.artifact_response("case-none", "proposal-v9", good_token)
    assert exc_info.value.status_code == 410


# ---------------------------------------------------------------------------
# Phase B: case_payload sightings + trip_started_at + redact preservation
# ---------------------------------------------------------------------------


def _sighting_with_photo(case_id: str, sid: str = "s1") -> SightingRecord:
    return SightingRecord(
        id=sid,
        captured_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc),
        note="Lions at the river",
        lat=-2.3,
        lng=34.8,
        photo=SightingPhoto(
            artifact_id=f"sighting-{sid}",
            content_type="image/jpeg",
            size_bytes=1234,
        ),
    )


async def test_case_payload_renders_sighting_photo_as_has_photo_and_url(
    manager: LiveSafariManager, settings: Settings
) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    in_trip = case.model_copy(
        update={
            "current_step": SafariJourneyStep.IN_TRIP,
            "sightings": [_sighting_with_photo(case.id)],
        }
    )

    payload = await manager.case_payload(in_trip)

    assert payload["current_step"] == "IN_TRIP"
    assert payload["trip_started_at"] is not None
    assert payload["sightings"][0]["id"] == "s1"
    assert payload["sightings"][0]["note"] == "Lions at the river"
    assert payload["sightings"][0]["photo"] == {
        "has_photo": True,
        "url": f"/api/cases/{case.id}/sightings/s1/photo",
    }
    assert payload["sightings"][0]["media"] == []


async def test_case_payload_includes_only_active_case_owned_sighting_media(
    manager: LiveSafariManager, repo: CaseRepository
) -> None:
    from app.admin_repo import AdminRepository

    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    sighting = _sighting_with_photo(case.id)
    await AdminRepository(repo._session).create_media_asset(
        entity_type="sighting",
        entity_id=sighting.id,
        asset_kind="gallery",
        usage="moment_player",
        storage_url="ignored-private-url",
        case_id=case.id,
        media_id="media-1",
    )
    other_case = await manager.create_case(client, source="website")
    await AdminRepository(repo._session).create_media_asset(
        entity_type="sighting",
        entity_id=sighting.id,
        asset_kind="gallery",
        usage="moment_player",
        storage_url="ignored-cross-case-url",
        case_id=other_case.id,
        media_id="media-other-case",
    )

    payload = await manager.case_payload(
        case.model_copy(update={"current_step": SafariJourneyStep.IN_TRIP, "sightings": [sighting]})
    )

    assert payload["sightings"][0]["media"] == [
        {
            "id": "media-1",
            "usage": "moment_player",
            "storage_url": f"/api/cases/{case.id}/sightings/s1/media/media-1/file",
            "alt_text": None,
            "sort_order": 0,
        }
    ]


async def test_case_payload_sighting_without_photo(manager: LiveSafariManager) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    in_trip = case.model_copy(
        update={
            "current_step": SafariJourneyStep.IN_TRIP,
            "sightings": [
                SightingRecord(
                    id="s2",
                    captured_at=datetime(2026, 8, 18, 9, tzinfo=timezone.utc),
                    note="text only",
                )
            ],
        }
    )

    payload = await manager.case_payload(in_trip)
    assert payload["sightings"][0]["photo"] == {"has_photo": False, "url": None}


async def test_case_payload_trip_started_at_none_outside_in_trip(
    manager: LiveSafariManager
) -> None:
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    payload = await manager.case_payload(case)
    assert payload["trip_started_at"] is None
    assert payload["sightings"] == []


async def test_redact_for_client_preserves_sightings(
    manager: LiveSafariManager, settings: Settings
) -> None:
    """Sightings are the client's own data and must survive redaction (§4)."""
    client = ClientProfile(name="Jane Client", email="jane@example.com")
    case = await manager.create_case(client, source="website")
    in_trip = case.model_copy(
        update={
            "current_step": SafariJourneyStep.IN_TRIP,
            "sightings": [_sighting_with_photo(case.id)],
        }
    )

    payload = await manager.case_payload(in_trip)
    redacted = manager.redact_for_client(payload)

    assert redacted["redacted_for_client"] is True
    assert redacted["sightings"] == payload["sightings"]
    assert redacted["trip_started_at"] == payload["trip_started_at"]
