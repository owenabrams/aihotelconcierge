"""Unit tests for signature 3D expeditions, Nepal-style replay scenes, Cesium precedence, and live contacts."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables, session_scope
from app.expedition_seed import ensure_signature_3d_expeditions
from app.fast_api_app import app
from app.live_safari import make_proposal_token
from app.production_hygiene import _ensure_map_providers_and_models
from app.settings import get_settings
from app.showcase_seed import SHOWCASE_IN_TRIP_ID, ensure_showcase_safari_cases


@pytest.fixture(autouse=True)
async def _init_tables():
    await create_all_tables()


@pytest.mark.asyncio
async def test_signature_3d_expeditions_nepal_scenes_and_cesium_map_config(monkeypatch):
    monkeypatch.setenv("STORY_EXPERIENCE_ENABLED", "true")
    monkeypatch.setenv("IMMERSIVE_MAP_ENABLED", "true")
    monkeypatch.setenv("IMMERSIVE_MAP_PROVIDERS_ENABLED", "true")
    monkeypatch.setenv("IMMERSIVE_MAP_TERRAIN_ENABLED", "true")
    monkeypatch.setenv("SCENES_ENABLED", "true")
    monkeypatch.setenv("SCENE_PUBLISHING_ENABLED", "true")
    monkeypatch.setenv("LIVE_COMMUNITY_ENABLED", "true")
    monkeypatch.setenv("PRESENCE_ENABLED", "true")
    get_settings.cache_clear()

    try:
        async with session_scope() as session:
            now = datetime.now(timezone.utc)
            await ensure_showcase_safari_cases(session, company_id="default")
            await _ensure_map_providers_and_models(session, "default", now)
            res1 = await ensure_signature_3d_expeditions(session, company_id="default")
            # Running a second time must be cleanly idempotent (zero duplicate scene/case errors)
            res2 = await ensure_signature_3d_expeditions(session, company_id="default")
            assert res2["expeditions_seeded"] == []
            assert res1 is not None

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # 1. Rwenzori Margherita Summit (8 beats + Clara encounter + published Nepal scenes + contacts)
            rw_token = make_proposal_token("case_rwenzori_margherita_summit", 1)

            cfg_res = await ac.get(
                f"/api/cases/case_rwenzori_margherita_summit/map-config?t={rw_token}"
            )
            assert cfg_res.status_code == 200
            cfg = cfg_res.json()
            assert cfg["immersiveEnabled"] is True
            assert cfg["capabilities"]["terrain"] is True
            assert cfg["capabilities"]["live_community"] is True
            assert cfg["capabilities"]["scene_publishing"] is True
            # Cesium 3D source (e.g. google-photoreal-direct or esri-satellite) must lead precedence
            prec = cfg["precedence"]
            assert prec, "expected at least one ready provider"
            assert prec[0] in (
                "google-photoreal-direct",
                "google-photoreal-ion",
                "ion-bing-aerial",
                "esri-satellite",
            )
            assert "esri-satellite" in prec or "google-photoreal-direct" in prec
            if "esri-satellite" in prec and "osm-standard" in prec:
                assert prec.index("esri-satellite") < prec.index("osm-standard")

            story_res = await ac.get(
                f"/api/cases/case_rwenzori_margherita_summit/story?t={rw_token}"
            )
            assert story_res.status_code == 200
            items = story_res.json()["items"]
            assert any("Margherita Peak" in (i.get("title") or i.get("description") or "") for i in items)

            scenes_res = await ac.get(
                f"/api/cases/case_rwenzori_margherita_summit/scenes?t={rw_token}"
            )
            assert scenes_res.status_code == 200
            scenes = scenes_res.json()["scenes"]
            assert len(scenes) >= 1
            assert len(scenes[0]["shots"]) >= 3

            shots_res = await ac.get(
                f"/api/cases/case_rwenzori_margherita_summit/replay-shots?t={rw_token}"
            )
            assert shots_res.status_code == 200
            assert len(shots_res.json()["shots"]) >= 1

            comp_res = await ac.get(
                f"/api/cases/case_rwenzori_margherita_summit/trail-companions?t={rw_token}"
            )
            assert comp_res.status_code == 200
            comp_data = comp_res.json()
            assert comp_data["sharing_enabled"] is True
            assert comp_data["count"] >= 1

            # 2. Jinja White Nile Rafting (both showcase token and pinned token)
            jn_token = make_proposal_token("case_jinja_nile_rafting_extreme", 1)
            jn_story = await ac.get(
                f"/api/cases/case_jinja_nile_rafting_extreme/story?t={jn_token}"
            )
            assert jn_story.status_code == 200
            assert len(jn_story.json()["items"]) >= 3

            jn_pinned = await ac.get(
                "/api/cases/case_jinja_nile_rafting_extreme/story?t=jinja_rafting_token_2026"
            )
            assert jn_pinned.status_code == 200

            jn_scenes = await ac.get(
                f"/api/cases/case_jinja_nile_rafting_extreme/scenes?t={jn_token}"
            )
            assert jn_scenes.status_code == 200
            assert len(jn_scenes.json()["scenes"]) >= 1

            # 3. Flagship Uganda IN_TRIP case must also share Contacts & Nepal scenes
            ug_token = make_proposal_token(SHOWCASE_IN_TRIP_ID, 1)
            ug_comp = await ac.get(
                f"/api/cases/{SHOWCASE_IN_TRIP_ID}/trail-companions?t={ug_token}"
            )
            assert ug_comp.status_code == 200
            assert ug_comp.json()["sharing_enabled"] is True
            assert ug_comp.json()["count"] >= 1
    finally:
        for var in (
            "STORY_EXPERIENCE_ENABLED",
            "IMMERSIVE_MAP_ENABLED",
            "IMMERSIVE_MAP_PROVIDERS_ENABLED",
            "IMMERSIVE_MAP_TERRAIN_ENABLED",
            "SCENES_ENABLED",
            "SCENE_PUBLISHING_ENABLED",
            "LIVE_COMMUNITY_ENABLED",
            "PRESENCE_ENABLED",
        ):
            monkeypatch.delenv(var, raising=False)
        get_settings.cache_clear()
