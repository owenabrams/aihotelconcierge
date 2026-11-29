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
"""CRUD + audit log + webhook dedupe tests for `app/db.py::CaseRepository`.

Runs against a fresh tmp-file sqlite DB per test (async, pytest-asyncio).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.state_schema import (
    CaseEvent,
    ClientProfile,
    SafariCase,
    SafariJourneyStep,
    SightingPhoto,
    SightingRecord,
)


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
        yield CaseRepository(session)


def _make_case(**overrides) -> SafariCase:
    defaults = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


async def test_create_and_get_roundtrip(repo: CaseRepository) -> None:
    case = _make_case()
    created = await repo.create(case)
    assert created.id == case.id

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.id == case.id
    assert fetched.client.email == "jane@example.com"
    assert fetched.current_step == SafariJourneyStep.INQUIRY_RECEIVED


async def test_get_missing_case_returns_none(repo: CaseRepository) -> None:
    assert await repo.get("does-not-exist") is None


async def test_get_by_session(repo: CaseRepository) -> None:
    case = _make_case(session_id="session-abc")
    await repo.create(case)

    fetched = await repo.get_by_session("session-abc")
    assert fetched is not None
    assert fetched.id == case.id

    assert await repo.get_by_session("no-such-session") is None


async def test_save_updates_case_and_bumps_updated_at(repo: CaseRepository) -> None:
    case = await repo.create(_make_case())
    original_updated_at = case.updated_at

    case.current_step = SafariJourneyStep.QUALIFYING
    await repo.save(case)

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.QUALIFYING
    assert fetched.updated_at >= original_updated_at


async def test_save_rejects_stale_optimistic_concurrency(repo: CaseRepository) -> None:
    case = await repo.create(_make_case())

    # Simulate another writer having already saved with a fresh updated_at,
    # while `case` (our local copy) still has the original updated_at.
    stale_copy = case.model_copy()
    case.current_step = SafariJourneyStep.QUALIFYING
    await repo.save(case)

    stale_copy.current_step = SafariJourneyStep.QUALIFYING
    with pytest.raises(ValueError):
        await repo.save(stale_copy)


async def test_save_with_retry_survives_a_concurrent_writer(repo: CaseRepository) -> None:
    """Covers a real prod bug: ADK dispatches every tool call in a turn
    concurrently, so two `/internal/*` routes (e.g. `capture_lead` and
    `add_to_wishlist`) commonly read the same case row and race to save their
    own update. `save_with_retry` must succeed for both, applying `mutate` to
    whatever the freshest row holds rather than losing an update or raising."""
    case = await repo.create(_make_case())

    # Simulate a concurrent writer landing its own save first (same shape as
    # `test_save_rejects_stale_optimistic_concurrency` above, but this time
    # our own write goes through `save_with_retry` instead of a bare `save`).
    concurrent_writer_copy = case.model_copy()
    concurrent_writer_copy.current_step = SafariJourneyStep.QUALIFYING
    await repo.save(concurrent_writer_copy)

    def _add_wishlist_item(current: SafariCase) -> SafariCase:
        return current.model_copy(update={"wishlist": [*current.wishlist, "hot air balloon"]})

    updated = await repo.save_with_retry(case.id, _add_wishlist_item)
    assert updated.wishlist == ["hot air balloon"]

    fetched = await repo.get(case.id)
    assert fetched is not None
    # The concurrent writer's step change survived (save_with_retry reloaded
    # the freshest row before re-applying `mutate`, so it didn't clobber it).
    assert fetched.current_step == SafariJourneyStep.QUALIFYING
    assert fetched.wishlist == ["hot air balloon"]


async def test_save_with_retry_raises_for_unknown_case(repo: CaseRepository) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        await repo.save_with_retry("no-such-case", lambda c: c)


async def test_list_filters_by_step(repo: CaseRepository) -> None:
    case_a = await repo.create(_make_case(client=ClientProfile(email="a@example.com")))
    case_b = await repo.create(_make_case(client=ClientProfile(email="b@example.com")))
    case_b.current_step = SafariJourneyStep.QUALIFYING
    await repo.save(case_b)

    inquiry_cases = await repo.list(step=SafariJourneyStep.INQUIRY_RECEIVED)
    assert {c.id for c in inquiry_cases} == {case_a.id}

    qualifying_cases = await repo.list(step=SafariJourneyStep.QUALIFYING)
    assert {c.id for c in qualifying_cases} == {case_b.id}

    all_cases = await repo.list()
    assert {c.id for c in all_cases} == {case_a.id, case_b.id}


async def test_append_event_and_list_events(repo: CaseRepository) -> None:
    case = await repo.create(_make_case())

    event_one = CaseEvent(actor="system", kind="case_created", detail="created")
    event_two = CaseEvent(actor="agent", kind="lead_captured", detail="captured")
    await repo.append_event(case.id, event_one)
    await repo.append_event(case.id, event_two)

    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["case_created", "lead_captured"]


async def test_list_events_empty_for_unknown_case(repo: CaseRepository) -> None:
    assert await repo.list_events("no-such-case") == []


async def test_webhook_dedupe_second_mark_returns_false(repo: CaseRepository) -> None:
    assert await repo.was_webhook_processed("stripe", "evt_123") is False

    first = await repo.mark_webhook_processed("stripe", "evt_123")
    assert first is True
    assert await repo.was_webhook_processed("stripe", "evt_123") is True

    second = await repo.mark_webhook_processed("stripe", "evt_123")
    assert second is False


async def test_webhook_dedupe_distinguishes_provider(repo: CaseRepository) -> None:
    assert await repo.mark_webhook_processed("stripe", "evt_shared_id") is True
    # Same event_id, different provider — not a duplicate.
    assert await repo.mark_webhook_processed("sendgrid", "evt_shared_id") is True


async def test_case_with_sightings_roundtrips_through_repo(
    repo: CaseRepository,
) -> None:
    """A SafariCase carrying SightingRecords (one with a photo) survives the
    JSON payload dump/revalidate round-trip the repository performs
    (`model_dump(mode="json")` into the `payload` column, then
    `model_validate` on read)."""
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        sightings=[
            SightingRecord(
                id="sight-photo",
                captured_at=datetime(2026, 8, 18, 9, 30, tzinfo=timezone.utc),
                note="Lion at dawn near the river",
                lat=-2.3333,
                lng=34.8333,
                accuracy_m=12.0,
                heading_deg=180.0,
                photo=SightingPhoto(
                    artifact_id="sighting-sight-photo",
                    content_type="image/jpeg",
                    size_bytes=2_048_576,
                    exif_taken_at=datetime(2026, 8, 18, 9, 28),  # tz-naive trip-local
                    exif_lat=-2.3339,
                    exif_lng=34.8341,
                ),
                location_source="client_gps",
                location_discrepancy=True,
            ),
            SightingRecord(
                id="sight-text",
                captured_at=datetime(2026, 8, 18, 14, 5, tzinfo=timezone.utc),
                note="Elephant herd crossing the road",
            ),
        ],
    )

    await repo.create(case)
    fetched = await repo.get(case.id)
    assert fetched is not None

    sightings = fetched.sightings
    assert [s.id for s in sightings] == ["sight-photo", "sight-text"]

    photo_sighting = sightings[0]
    assert photo_sighting.note == "Lion at dawn near the river"
    assert photo_sighting.lat == pytest.approx(-2.3333)
    assert photo_sighting.location_source == "client_gps"
    assert photo_sighting.location_discrepancy is True
    assert photo_sighting.photo is not None
    assert photo_sighting.photo.artifact_id == "sighting-sight-photo"
    assert photo_sighting.photo.content_type == "image/jpeg"
    assert photo_sighting.photo.size_bytes == 2_048_576
    # tz-naive EXIF timestamp survives the JSON round-trip unchanged.
    assert photo_sighting.photo.exif_taken_at == datetime(2026, 8, 18, 9, 28)
    assert photo_sighting.photo.exif_lat == pytest.approx(-2.3339)

    text_sighting = sightings[1]
    assert text_sighting.photo is None
    assert text_sighting.note == "Elephant herd crossing the road"
    # Server-derived / default fields hold their defaults after revalidation.
    assert text_sighting.location_source == "none"
    assert text_sighting.location_discrepancy is False
    assert text_sighting.recorded_by == "client"
    assert text_sighting.synced_at is not None
