from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.adapters.media import LocalMediaStorage
from app.db import CaseRepository
from app.fast_api_app import app
from app.live_safari import verify_proposal_token
from app.showcase_seed import (
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_POST_TRIP_ID,
    SHOWCASE_PRE_DEPARTURE_ID,
    SHOWCASE_SAFARI_CASE_IDS,
    ensure_showcase_safari_cases,
)
from app.state_schema import Base


@pytest.mark.asyncio
async def test_ensure_showcase_safari_cases_seeds_and_is_idempotent(tmp_path: Path):
    db_path = tmp_path / "showcase_seed.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    storage = LocalMediaStorage(root=tmp_path / "media")

    try:
        async with session_factory() as session:
            seeded = await ensure_showcase_safari_cases(
                session, media_storage=storage, company_id="default"
            )
            assert set(SHOWCASE_SAFARI_CASE_IDS) == set(seeded)

            repo = CaseRepository(session)
            in_trip = await repo.get(SHOWCASE_IN_TRIP_ID)
            pre_dep = await repo.get(SHOWCASE_PRE_DEPARTURE_ID)
            post_trip = await repo.get(SHOWCASE_POST_TRIP_ID)

            assert in_trip is not None and in_trip.current_step.value == "IN_TRIP"
            assert pre_dep is not None and pre_dep.current_step.value == "PRE_DEPARTURE"
            assert post_trip is not None and post_trip.current_step.value == "POST_TRIP"
            assert len(in_trip.sightings) == 7
            assert len(post_trip.sightings) == 4
            assert verify_proposal_token(in_trip.id, 1, in_trip.proposals[0].token)
            assert verify_proposal_token(pre_dep.id, 1, pre_dep.proposals[0].token)
            assert verify_proposal_token(post_trip.id, 1, post_trip.proposals[0].token)

            assert await storage.exists(
                SHOWCASE_IN_TRIP_ID,
                in_trip.sightings[0].photo.artifact_id,
            )

            modified = pre_dep.model_copy(
                update={"client": pre_dep.client.model_copy(update={"name": "Custom Name"})}
            )
            await repo.save(modified)

            seeded_again = await ensure_showcase_safari_cases(
                session, media_storage=storage, company_id="default"
            )
            assert seeded_again == []
            reloaded = await repo.get(SHOWCASE_PRE_DEPARTURE_ID)
            assert reloaded is not None
            assert reloaded.client.name == "Custom Name"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_public_showcase_links_endpoint_returns_allowlisted_links():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/public/showcase-links")
    assert resp.status_code == 200
    body = resp.json()
    ids = [item["id"] for item in body["cases"]]
    assert ids == list(SHOWCASE_SAFARI_CASE_IDS)
    for item in body["cases"]:
        assert verify_proposal_token(item["id"], 1, item["token"])
        assert item["path"].startswith(f"/client/?case_id={item['id']}&t=")
