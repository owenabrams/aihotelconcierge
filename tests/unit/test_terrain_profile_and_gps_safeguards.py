"""Unit tests for universal DEM Terrain Profiler, WGS84 GPS safeguards, and clean beat labels."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables, session_scope
from app.expedition_seed import ensure_signature_3d_expeditions
from app.fast_api_app import app
from app.live_safari import make_proposal_token
from app.terrain_profile import compute_terrain_profile, validate_wgs84_coord


@pytest.fixture(autouse=True)
async def _init_tables():
    await create_all_tables()


def test_validate_wgs84_rejects_null_island_and_bounds():
    assert validate_wgs84_coord(0.3855, 29.8719) == (0.3855, 29.8719)
    with pytest.raises(ValueError, match="Null Island"):
        validate_wgs84_coord(0.0, 0.0)
    with pytest.raises(ValueError, match="WGS84 range"):
        validate_wgs84_coord(95.0, 30.0)
    with pytest.raises(ValueError, match="finite"):
        validate_wgs84_coord(float("nan"), 30.0)


def test_compute_terrain_profile_distinguishes_alpine_river_and_plains():
    rwenzori = compute_terrain_profile(
        [(0.3486, 30.0250), (0.3595, 29.9650), (0.3855, 29.8719)],
        known_elevations=[1615.0, 2651.0, 5109.0],
        title="Rwenzori Margherita Summit",
    )
    assert rwenzori.archetype == "alpine"
    assert rwenzori.max_elev_m == 5109.0
    assert rwenzori.relief_m >= 3400.0
    assert rwenzori.recommended_cruise_agl_m >= 250.0
    assert len(rwenzori.sample_points) == 3

    jinja = compute_terrain_profile(
        [(0.4841, 33.1636), (0.5450, 33.0880), (0.5750, 33.0645)],
        known_elevations=[1135.0, 1132.0, 1128.0],
        title="Jinja White Nile Rafting",
    )
    assert jinja.archetype == "river_gorge"
    assert jinja.recommended_beat_agl_m < rwenzori.recommended_beat_agl_m
    assert jinja.recommended_cruise_agl_m < rwenzori.recommended_cruise_agl_m
    assert jinja.recommended_cruise_speed_mps <= 45.0

    plains = compute_terrain_profile(
        [(0.0512, 32.4637), (-0.5890, 29.7020), (-1.2850, 29.9850)],
        known_elevations=[1140.0, 1020.0, 1280.0],
        title="Uganda Grand Circuit",
    )
    assert plains.archetype == "savannah_plains"
    assert plains.recommended_overview_agl_m <= 7500.0


@pytest.mark.asyncio
async def test_story_includes_terrain_profile_clean_titles_and_studio_rejects_null_island():
    async with session_scope() as session:
        await ensure_signature_3d_expeditions(session, company_id="default")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        rw_token = make_proposal_token("case_rwenzori_margherita_summit", 1)
        story_res = await ac.get(
            f"/api/cases/case_rwenzori_margherita_summit/story?t={rw_token}"
        )
        assert story_res.status_code == 200
        data = story_res.json()
        assert data["terrain_profile"]["archetype"] == "alpine"
        assert data["terrain_profile"]["max_elev_m"] >= 5000.0

        sighting_titles = [
            it["title"] for it in data["items"] if it["kind"] == "sighting"
        ]
        assert sighting_titles
        assert all("_" not in t for t in sighting_titles), f"Raw underscore left in titles: {sighting_titles}"

        # Reject invalid (0, 0) Null Island coordinates on guest expedition creation
        bad_resp = await ac.post(
            "/api/expeditions/studio-create",
            json={
                "title": "Bad Null Island Trip",
                "country": "Uganda",
                "region": "auto",
                "duration_days": 2,
                "tier": "luxury",
                "client_name": "Test Explorer",
                "waypoints": [
                    {"name": "Start", "day": 1, "lat": 0.0, "lng": 0.0},
                    {"name": "End", "day": 2, "lat": 0.5, "lng": 33.1},
                ],
            },
        )
        assert bad_resp.status_code == 422

        # Valid custom guest journey auto-populates elevations and computes terrain profile
        good_resp = await ac.post(
            "/api/expeditions/studio-create",
            json={
                "title": "Sipi Gorge Rapids Trek",
                "country": "Uganda",
                "region": "auto",
                "duration_days": 2,
                "tier": "luxury",
                "client_name": "Guest Builder",
                "waypoints": [
                    {"name": "Sipi Ridge", "day": 1, "lat": 1.3412, "lng": 34.3644},
                    {"name": "Wagagai Rim", "day": 2, "lat": 1.1210, "lng": 34.5420},
                ],
            },
        )
        assert good_resp.status_code == 200
        created = good_resp.json()
        story2 = await ac.get(
            f"/api/cases/{created['case_id']}/story?t={created['token']}"
        )
        assert story2.status_code == 200
        assert story2.json()["terrain_profile"]["archetype"] == "alpine"
