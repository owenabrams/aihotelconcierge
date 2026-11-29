import uuid
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.fast_api_app import app
from app.db import create_all_tables, get_session_factory, ensure_default_company
from app.hotel_seed import ensure_hotel_seed_data


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_prop_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.mark.asyncio
async def test_property_crud_lifecycle(session: AsyncSession):
    """Verify creating, getting, updating, and deactivating a hotel property."""
    company = await ensure_default_company(session)
    await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. List existing properties (includes seeded KHotels)
            res_list = await client.get("/api/properties")
            assert res_list.status_code == 200
            props = res_list.json()
            assert any(p["id"] == "prop_khotels_entebbe" for p in props)

            # 2. Create a new luxury safari lodge
            create_payload = {
                "name": "Chobe Safari Lodge Murchison",
                "slug": "chobe-safari-lodge-murchison",
                "property_kind": "safari_lodge",
                "address": "Murchison Falls National Park, Uganda",
                "city": "Pakwach",
                "country": "Uganda",
                "check_in_time": "13:00",
                "check_out_time": "10:30",
                "currency": "USD",
                "timezone": "Africa/Kampala",
                "concierge_name": "Kefa the Safari Concierge",
                "seed_defaults": True,
            }
            res_create = await client.post("/api/properties", json=create_payload)
            assert res_create.status_code == 200, res_create.text
            created_prop = res_create.json()
            new_prop_id = created_prop["id"]
            assert "chobe-safari-lodge" in new_prop_id
            assert created_prop["name"] == "Chobe Safari Lodge Murchison"

            # 3. Retrieve new property details
            res_get = await client.get(f"/api/properties/{new_prop_id}")
            assert res_get.status_code == 200
            prop_data = res_get.json()
            assert prop_data["name"] == "Chobe Safari Lodge Murchison"
            assert prop_data["concierge_name"] == "Kefa the Safari Concierge"

            # 4. Update property settings (e.g. adjust check-in time and concierge name)
            update_payload = {
                "name": "Chobe Safari Lodge & Spa",
                "concierge_name": "Zaabu & Kefa Concierge Team",
                "check_in_time": "14:00",
            }
            res_update = await client.put(f"/api/properties/{new_prop_id}", json=update_payload)
            assert res_update.status_code == 200
            updated_prop = res_update.json()
            assert updated_prop["name"] == "Chobe Safari Lodge & Spa"
            assert updated_prop["concierge_name"] == "Zaabu & Kefa Concierge Team"
            assert updated_prop["check_in_time"] == "14:00"

            # 5. Soft-deactivate property
            res_del = await client.delete(f"/api/properties/{new_prop_id}")
            assert res_del.status_code == 200
            assert res_del.json()["status"] == "deactivated"

            # Verify it is no longer listed in active properties
            res_list_after = await client.get("/api/properties")
            active_props = res_list_after.json()
            assert not any(p["id"] == new_prop_id for p in active_props)


@pytest.mark.asyncio
async def test_seed_isolation_multi_property(session: AsyncSession):
    """Verify ensure_hotel_seed_data runs idempotently across multiple properties without key collisions."""
    company = await ensure_default_company(session)
    await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Create second property
            payload = {
                "name": "Paraa Safari Lodge",
                "slug": "paraa-safari-lodge-murchison",
                "property_kind": "safari_lodge",
                "seed_defaults": True,
            }
            res = await client.post("/api/properties", json=payload)
            assert res.status_code == 200
            prop_id = res.json()["id"]

            # Run ensure_hotel_seed_data directly on this new property to test idempotence
            seeded = await ensure_hotel_seed_data(session, company.id, target_prop_id=prop_id)
            assert seeded.id == prop_id
