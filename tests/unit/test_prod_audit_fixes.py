"""Unit & regression tests for production audit fixes:
1. All 12 long text/JSON hotel columns use sqlalchemy Text (unbounded), and
   `_widen_postgres_text_columns` issues `ALTER TABLE ... ALTER COLUMN ... TYPE TEXT`
   for bounded VARCHAR columns on postgresql while being a no-op on sqlite / TEXT.
2. `POST /api/stays/{ref}/checkin` succeeds even when `raw_email_snippet` exceeds
   1,500 characters (preventing Postgres StringDataRightTruncationError).
3. `ensure_curated_catalogue_media` populates hero `MediaAssetORM` rows for
   seeded packages, lodges, and POIs, is idempotent, and respects soft-deletes.
4. `seed_hotel_facilities` and `ensure_hotel_seed_data` heal stale 404
   `rooftop-k-hotels-entebbe-uganda-12.webp` URLs in pre-existing DB rows.
"""

from __future__ import annotations

import base64
import json
import struct
import zlib
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import String, Text, select

from app.admin_models import LodgeORM, MediaAssetORM, PointOfInterestORM, TourPackageORM
from app.db import (
    _POSTGRES_TEXT_WIDENINGS,
    _widen_postgres_text_columns,
    create_all_tables,
    ensure_curated_catalogue_media,
    ensure_default_company,
    seed_catalogue_from_json,
    seed_structured_map_examples,
    session_scope,
)
from app.facility_catalog import ensure_facility_seed
from app.fast_api_app import app
from app.hotel_models import (
    ApprovalRequestORM,
    FlightArrivalTrackingORM,
    FolioChargeRecordORM,
    GuestServiceRequestORM,
    HotelFacilityPackageORM,
    HotelStkPushTransactionORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    RoomTypeORM,
    ScheduledActionORM,
)
from app.hotel_seed import ensure_hotel_seed_data
from app.settings import get_settings


def _sample_png_data_url() -> str:
    width, height = 120, 32
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            val = 20 if (abs(y - 16) <= 1 and 10 <= x <= 110) else 255
            rows.extend((val, val, val))

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows)))
        + _chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def test_hotel_text_columns_are_unbounded_text():
    """Verify all 12 widened hotel columns use sqlalchemy Text instead of bounded String(N)."""
    model_cols = [
        RoomTypeORM.description,
        HotelFacilityPackageORM.description,
        ApprovalRequestORM.notes,
        ScheduledActionORM.last_error,
        OtaBookingLogORM.raw_email_subject,
        OtaBookingLogORM.raw_email_snippet,
        GuestServiceRequestORM.requested_items,
        FlightArrivalTrackingORM.notes,
        RoomHousekeepingStatusORM.notes,
        FolioChargeRecordORM.description,
        HotelStkPushTransactionORM.prompt_message,
        HotelStkPushTransactionORM.error_reason,
    ]
    for col_attr in model_cols:
        col_type = col_attr.property.columns[0].type
        assert isinstance(col_type, Text), f"{col_attr} expected Text, got {col_type!r}"


def test_widen_postgres_text_columns_alters_varchar_and_skips_sqlite(monkeypatch):
    """Verify _widen_postgres_text_columns alters bounded Postgres columns and skips sqlite/TEXT."""
    executed_sql: list[str] = []

    class FakeConn:
        def __init__(self, dialect_name: str):
            self.dialect = MagicMock()
            self.dialect.name = dialect_name

        def execute(self, stmt):
            executed_sql.append(str(stmt))

    fake_inspector = MagicMock()
    fake_inspector.get_table_names.return_value = [t for t, _ in _POSTGRES_TEXT_WIDENINGS]

    def _fake_get_columns(table_name: str):
        cols = []
        for t, c in _POSTGRES_TEXT_WIDENINGS:
            if t == table_name:
                # Simulate one already-TEXT column and bounded VARCHAR for the rest
                if (t, c) == ("hotel_approval_requests", "notes"):
                    cols.append({"name": c, "type": Text()})
                else:
                    cols.append({"name": c, "type": String(500)})
        return cols

    fake_inspector.get_columns.side_effect = _fake_get_columns
    monkeypatch.setattr("app.db.sa_inspect", lambda _conn: fake_inspector)

    # SQLite must be a complete no-op
    _widen_postgres_text_columns(FakeConn("sqlite"))
    assert executed_sql == []

    # PostgreSQL alters all bounded columns and skips already-TEXT
    _widen_postgres_text_columns(FakeConn("postgresql"))
    assert len(executed_sql) == len(_POSTGRES_TEXT_WIDENINGS) - 1
    assert "ALTER TABLE hotel_ota_booking_logs ALTER COLUMN raw_email_snippet TYPE TEXT" in executed_sql
    assert "ALTER TABLE hotel_approval_requests ALTER COLUMN notes TYPE TEXT" not in executed_sql


@pytest.mark.asyncio
async def test_guest_checkin_succeeds_with_long_raw_email_snippet():
    """Ensure digital check-in succeeds even when raw_email_snippet exceeds 1,500 chars."""
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_default_company(session)
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        stay = (
            await session.execute(
                select(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no == "DIRECT-SELF-PAY-901")
            )
        ).scalars().first()
        assert stay is not None
        stay.processing_status = "confirmed"
        stay.raw_email_snippet = ("Long accumulated payment & room assignment audit trail | " * 30) + "[Room: 305]"
        assert len(stay.raw_email_snippet) > 1500
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/stays/DIRECT-SELF-PAY-901/checkin",
            json={
                "property_id": "prop_khotels_entebbe",
                "flight_number": "QR 1387",
                "flight_eta": "14:15 EAT",
                "id_type": "passport",
                "passport_number": "A09283120",
                "nationality": "Ugandan",
                "signer_name": "Claire Nakamya",
                "signature_data": _sample_png_data_url(),
                "accepted_terms_and_damages": True,
                "accepted_incidentals_policy": True,
                "accepted_house_rules": True,
                "registration_channel": "guest_mobile",
                "require_registration_card": True,
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["status"] == "confirmed"
        assert data["confirmation_no"] == "DIRECT-SELF-PAY-901"


@pytest.mark.asyncio
async def test_ensure_curated_catalogue_media_idempotent_and_respects_soft_deletes():
    """Verify package, lodge, and POI hero media seed cleanly without resurrecting soft deletes."""
    await create_all_tables()
    async with session_scope() as session:
        company = await ensure_default_company(session)
        await seed_catalogue_from_json(session)
        await seed_structured_map_examples(session, company.id)

        await ensure_curated_catalogue_media(session, company.id)

        pkg_count = len((await session.execute(select(TourPackageORM).where(TourPackageORM.company_id == company.id))).scalars().all())
        lodge_count = len((await session.execute(select(LodgeORM).where(LodgeORM.company_id == company.id))).scalars().all())
        poi_count = len((await session.execute(select(PointOfInterestORM).where(PointOfInterestORM.company_id == company.id))).scalars().all())

        pkg_media = (await session.execute(select(MediaAssetORM).where(MediaAssetORM.entity_type == "package"))).scalars().all()
        lodge_media = (await session.execute(select(MediaAssetORM).where(MediaAssetORM.entity_type == "lodge"))).scalars().all()
        poi_media = (await session.execute(select(MediaAssetORM).where(MediaAssetORM.entity_type == "point_of_interest"))).scalars().all()

        assert len(pkg_media) >= pkg_count > 0
        assert len(lodge_media) >= lodge_count > 0
        assert len(poi_media) >= poi_count > 0
        assert all(m.storage_url.startswith("/client/landing/") or m.storage_url.startswith("/api/") for m in pkg_media)

        # Second call inserts nothing
        second_inserted = await ensure_curated_catalogue_media(session, company.id)
        assert second_inserted == 0

        # Soft-deleting one package hero must NOT be resurrected on re-run
        victim = pkg_media[0]
        victim.is_active = False
        await session.commit()

        after_delete_inserted = await ensure_curated_catalogue_media(session, company.id)
        assert after_delete_inserted == 0
        await session.refresh(victim)
        assert victim.is_active is False


@pytest.mark.asyncio
async def test_seed_hotel_facilities_and_rooms_heal_dead_rooftop_urls():
    """Verify legacy 404 khotels.ug rooftop image URLs are healed in pre-existing DB rows."""
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        fac = (
            await session.execute(
                select(HotelFacilityPackageORM).where(
                    HotelFacilityPackageORM.property_id == "prop_khotels_entebbe",
                    HotelFacilityPackageORM.code == "PASS-POOL",
                )
            )
        ).scalars().first()
        assert fac is not None
        fac.images_json = json.dumps([
            {"url": "https://khotels.ug/images/all-images/rooftop-k-hotels-entebbe-uganda-12.webp", "caption": "Stale"}
        ])
        rt = await session.get(RoomTypeORM, "room_khotels_ste")
        assert rt is not None
        rt.seasonal_rates_json = json.dumps({"_admin_customized": True, "standard": {"single": 200, "double": 210}})
        rt.images_json = json.dumps([
            {"url": "https://khotels.ug/images/all-images/rooftop-k-hotels-entebbe-uganda-12.webp", "caption": "Stale"}
        ])
        await session.commit()

        await ensure_facility_seed(session, "prop_khotels_entebbe")
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        await session.commit()

        await session.refresh(fac)
        await session.refresh(rt)
        assert "rooftop-k-hotels-entebbe-uganda-12.webp" not in (fac.images_json or "")
        assert "rooftop-k-hotels-entebbe-uganda-12.webp" not in (rt.images_json or "")
