"""Privacy and link contracts for post-trip memoir maps."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.memoir import _build_route_waypoints, _valid_waypoint_coordinates
from app.state_schema import ClientProfile, SafariCase, SightingPhoto, SightingRecord


@pytest.mark.asyncio
async def test_invalid_sighting_coordinates_never_become_memoir_waypoints(tmp_path):
    from app.db import create_all_tables, get_session_factory

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'memoir_privacy.db'}"
    await create_all_tables(db_url)
    sighting = SightingRecord(
        id="invalid-location",
        captured_at=datetime(2026, 7, 5, tzinfo=timezone.utc),
        lat=91,
        lng=181,
        photo=SightingPhoto(artifact_id="photo", content_type="image/jpeg", size_bytes=10),
    )
    case = SafariCase(
        user_id="user-1",
        client=ClientProfile(name="Private Guest", email="private@example.com"),
    )
    async with get_session_factory(db_url)() as session:
        assert await _build_route_waypoints(case, [sighting], session) == []


def test_waypoint_coordinates_must_be_finite_wgs84_values():
    assert _valid_waypoint_coordinates(-2.33, 34.83)
    assert not _valid_waypoint_coordinates(None, 34.83)
    assert not _valid_waypoint_coordinates("not-a-coordinate", 34.83)
    assert not _valid_waypoint_coordinates(91, 34.83)
    assert not _valid_waypoint_coordinates(-2.33, 181)
