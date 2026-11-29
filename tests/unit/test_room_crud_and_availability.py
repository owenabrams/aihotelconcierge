# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Unit tests for Room CRUD, Amenities CRUD, Image Management, Seasonal Rates, and Room Availability."""

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_all_tables, get_session_factory, ensure_default_company
from app.hotel_seed import ensure_hotel_seed_data
from app.hotel_models import PropertyORM, RoomTypeORM, HotelAmenityORM, RoomImageORM, OtaBookingLogORM
from app.fast_api_app import (
    list_property_rooms_endpoint,
    create_property_room_endpoint,
    get_property_room_endpoint,
    update_property_room_endpoint,
    delete_property_room_endpoint,
    list_property_amenities_endpoint,
    create_property_amenity_endpoint,
    update_property_amenity_endpoint,
    delete_property_amenity_endpoint,
    list_room_images_endpoint,
    create_room_image_endpoint,
    set_primary_room_image_endpoint,
    delete_room_image_endpoint,
    calculate_room_rate_endpoint,
    get_property_availability_endpoint,
    CreateRoomTypeBody,
    UpdateRoomTypeBody,
    CreateAmenityBody,
    UpdateAmenityBody,
    CreateRoomImageBody,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_rooms_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.mark.asyncio
async def test_khotels_exact_rooms_and_universal_wellness_seed(session: AsyncSession):
    """Verify that KHotels Entebbe seeds with exact 4 requested rooms, exact occupancy pricing, and universal wellness perks."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Fetch all rooms
        rooms = await list_property_rooms_endpoint(prop.id)
        assert len(rooms) >= 4

        # Room 1: Classic Room / Standard Room ($180 1p, $180 2p twin)
        classic_room = next((r for r in rooms if r["id"] == "room_khotels_dlx"), None)
        assert classic_room is not None
        assert classic_room["name"] == "Classic Room / Standard Room"
        assert classic_room["price_single_usd"] == 180.0
        assert classic_room["price_double_usd"] == 180.0
        assert "Twin Bed Setup Option" in classic_room["amenities"]
        assert "Mini Bar" in classic_room["amenities"]
        assert "2 Bottles of Water Daily" in classic_room["amenities"]
        assert "Coffee Maker & Tea Set" in classic_room["amenities"]
        assert "En-suite Washrooms" in classic_room["amenities"]
        assert "Wardrobe with Electronic Safe" in classic_room["amenities"]

        # Room 2: Classic Suite ($180 1p, $190 2p)
        classic_ste = next((r for r in rooms if r["id"] == "room_khotels_ste"), None)
        assert classic_ste is not None
        assert classic_ste["name"] == "Classic Suite"
        assert classic_ste["price_single_usd"] == 180.0
        assert classic_ste["price_double_usd"] == 190.0
        assert "City View" in classic_ste["amenities"]
        assert "Mini Lounge Room Entry" in classic_ste["amenities"]

        # Room 3: Classic Lake Suite ($190 1p, $200 2p)
        classic_lake_ste = next((r for r in rooms if r["id"] == "room_khotels_lake_ste"), None)
        assert classic_lake_ste is not None
        assert classic_lake_ste["name"] == "Classic Lake Suite"
        assert classic_lake_ste["price_single_usd"] == 190.0
        assert classic_lake_ste["price_double_usd"] == 200.0
        assert "Lake View" in classic_lake_ste["amenities"]
        assert "Plush Bath Robes & Slippers" in classic_lake_ste["amenities"]
        assert "Iron & Ironing Board" in classic_lake_ste["amenities"]

        # Room 4: Junior Lake Suite ($200 1p, $205 2p)
        jr_lake = next((r for r in rooms if r["id"] == "room_khotels_jr_lake"), None)
        assert jr_lake is not None
        assert jr_lake["name"] == "Junior Lake Suite"
        assert jr_lake["price_single_usd"] == 200.0
        assert jr_lake["price_double_usd"] == 205.0
        assert "Lake View" in jr_lake["amenities"]

        # 2. Verify Amenities & 4 Universal Wellness Perks
        amenities = await list_property_amenities_endpoint(prop.id)
        wellness = [a for a in amenities if a["is_property_wide"] and a["is_complimentary"]]
        wellness_names = [a["name"] for a in wellness]
        assert any("Gym" in w for w in wellness_names)
        assert any("Steam" in w for w in wellness_names)
        assert any("Foot Massage" in w for w in wellness_names)
        assert any("Swimming Pool" in w for w in wellness_names)


@pytest.mark.asyncio
async def test_room_crud_operations(session: AsyncSession):
    """Test Create, Read, Update, Delete for room categories."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Create a custom room
        created = await create_property_room_endpoint(
            prop.id,
            CreateRoomTypeBody(
                name="Garden Cottage Villa",
                code="VIL",
                max_adults=3,
                beds="1 King Bed + 1 Daybed",
                view_type="Garden View",
                price_single_usd=220.0,
                price_double_usd=240.0,
                total_rooms=4,
                allotment_rooms=2,
                amenities=["Private Balcony", "Espresso Machine"],
            ),
        )
        assert created["status"] == "created"
        vil_id = created["room_id"]

        # 2. Read single room
        room_detail = await get_property_room_endpoint(prop.id, vil_id)
        assert room_detail["name"] == "Garden Cottage Villa"
        assert room_detail["price_single_usd"] == 220.0
        assert room_detail["price_double_usd"] == 240.0
        assert "Private Balcony" in room_detail["amenities"]

        # 3. Update room
        updated = await update_property_room_endpoint(
            prop.id,
            vil_id,
            UpdateRoomTypeBody(
                price_double_usd=250.0,
                allotment_rooms=3,
            ),
        )
        assert updated["status"] == "updated"
        assert updated["price_double_usd"] == 250.0
        assert updated["allotment_rooms"] == 3

        # 4. Soft Delete / Deactivate
        deleted = await delete_property_room_endpoint(prop.id, vil_id)
        assert deleted["status"] == "deactivated"

        # List must exclude deactivated room
        active_rooms = await list_property_rooms_endpoint(prop.id)
        assert not any(r["id"] == vil_id for r in active_rooms)


@pytest.mark.asyncio
async def test_amenity_crud_operations(session: AsyncSession):
    """Test Create, Read, Update, Delete for amenities."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Create amenity
        new_am = await create_property_amenity_endpoint(
            prop.id,
            CreateAmenityBody(
                name="Helipad Transfers",
                category="charged_service",
                icon="fa-solid fa-helicopter",
                is_complimentary=False,
                is_property_wide=True,
                description="Direct private helicopter charter transfer to Entebbe Airport.",
            ),
        )
        assert new_am["status"] == "created"
        am_id = new_am["id"]

        # 2. Update amenity
        up_am = await update_property_amenity_endpoint(
            prop.id,
            am_id,
            UpdateAmenityBody(name="VIP Helipad Transfers", is_complimentary=True),
        )
        assert up_am["status"] == "updated"
        assert up_am["name"] == "VIP Helipad Transfers"

        # 3. Delete amenity
        del_am = await delete_property_amenity_endpoint(prop.id, am_id)
        assert del_am["status"] == "deactivated"


@pytest.mark.asyncio
async def test_room_image_crud_and_primary_promotion(session: AsyncSession):
    """Test image gallery additions, primary hero promotion, and deletion."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        room_id = "room_khotels_dlx"

        # 1. Add image
        img_res = await create_room_image_endpoint(
            prop.id,
            room_id,
            CreateRoomImageBody(
                url="https://images.unsplash.com/photo-test-sunset.jpg",
                caption="Sunset Lake Balcony",
                is_primary=False,
                sort_order=10,
            ),
        )
        assert img_res["status"] == "created"
        img_id = img_res["image_id"]

        # 2. List room images
        images = await list_room_images_endpoint(prop.id, room_id)
        assert any(i["id"] == img_id for i in images)

        # 3. Promote to primary hero
        promo_res = await set_primary_room_image_endpoint(prop.id, room_id, img_id)
        assert promo_res["status"] == "promoted"
        assert promo_res["is_primary"] is True

        # Check single room detail cache reflects the promoted hero
        detail = await get_property_room_endpoint(prop.id, room_id)
        first_img = detail["images"][0]
        assert first_img["id"] == img_id
        assert first_img["is_primary"] is True

        # 4. Delete image
        del_res = await delete_room_image_endpoint(prop.id, room_id, img_id)
        assert del_res["status"] == "deleted"


@pytest.mark.asyncio
async def test_dynamic_seasonal_pricing_and_occupancy_rates(session: AsyncSession):
    """Test dynamic rate calculation: 1 vs 2 pax, seasonal tiers (Standard, Peak, Low), and wellness perks."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # Room: Classic Suite (Standard rate: 1p $180, 2p $190)
        # Test 1: Standard season, 1 adult
        rate_std_1p = await calculate_room_rate_endpoint(
            prop.id,
            "room_khotels_ste",
            check_in="2026-07-10",
            check_out="2026-07-12",
            adults=1,
        )
        assert rate_std_1p["occupancy_tier"] == "single"
        assert rate_std_1p["nights"] == 2
        assert rate_std_1p["nightly_rate_usd"] == 180.0
        assert rate_std_1p["total_stay_usd"] == 360.0
        assert len(rate_std_1p["universal_wellness_perks"]) == 4

        # Test 2: Standard season, 2 adults (Classic Suite double rate = $190)
        rate_std_2p = await calculate_room_rate_endpoint(
            prop.id,
            "room_khotels_ste",
            check_in="2026-07-10",
            check_out="2026-07-11",
            adults=2,
        )
        assert rate_std_2p["occupancy_tier"] == "double"
        assert rate_std_2p["nightly_rate_usd"] == 190.0

        # Test 3: Peak Holiday season (December: peak single $210, peak double $220)
        rate_peak_2p = await calculate_room_rate_endpoint(
            prop.id,
            "room_khotels_ste",
            check_in="2026-12-24",
            check_out="2026-12-26",
            adults=2,
        )
        assert "Peak" in rate_peak_2p["season_applied"]
        assert rate_peak_2p["nightly_rate_usd"] == 220.0
        assert rate_peak_2p["total_stay_usd"] == 440.0

        # Test 4: Green / Low season (April: low single $165, low double $175)
        rate_low_1p = await calculate_room_rate_endpoint(
            prop.id,
            "room_khotels_ste",
            check_in="2026-04-15",
            check_out="2026-04-16",
            adults=1,
        )
        assert "Low" in rate_low_1p["season_applied"] or "Green" in rate_low_1p["season_applied"]
        assert rate_low_1p["nightly_rate_usd"] == 165.0

        # Test 5: Extra adult surcharge (3 adults = double rate + $50 extra bed)
        rate_extra = await calculate_room_rate_endpoint(
            prop.id,
            "room_khotels_ste",
            check_in="2026-07-10",
            check_out="2026-07-11",
            adults=3,
        )
        assert rate_extra["nightly_rate_usd"] == 190.0 + 50.0  # 240.0


@pytest.mark.asyncio
async def test_realtime_room_availability_and_safety_buffer(session: AsyncSession):
    """Test room availability computation accounting for total inventory, OTA overlapping bookings, and safety buffer."""
    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    # Insert an overlapping booking for Classic Room / Standard Room
    overlap_booking = OtaBookingLogORM(
        id="ota_test_overlap_1",
        property_id=prop.id,
        case_id="stay_test_overlap",
        source_channel="booking_com",
        ota_confirmation_no="BK-OVERLAP-01",
        guest_name="Test Traveler",
        check_in_date="2026-10-10",
        check_out_date="2026-10-15",
        room_type_name="Classic Room / Standard Room",
        payout_total_usd=720.0,
        raw_email_subject="Booking Confirmation - Classic Room",
        processing_status="confirmed",
    )
    session.add(overlap_booking)
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        avail = await get_property_availability_endpoint(
            prop.id,
            check_in="2026-10-11",
            check_out="2026-10-14",
        )
        assert avail["property_id"] == prop.id
        assert avail["summary"]["total_property_rooms"] > 0
        assert avail["summary"]["total_available_rooms"] > 0

        # Find Classic Room in results
        cls_room = next((r for r in avail["rooms"] if r["name"] == "Classic Room / Standard Room"), None)
        assert cls_room is not None
        assert cls_room["booked_overlapping"] >= 1
        # Available rooms = total (14) - booked (1) - safety buffer (1) = 12
        assert cls_room["available_rooms"] == cls_room["total_inventory"] - 1 - cls_room["safety_buffer"]
        assert cls_room["ai_available_rooms"] <= cls_room["ai_allotment_guaranteed"]


@pytest.mark.asyncio
async def test_emergency_airport_dispatch_and_guest_dossier(session: AsyncSession):
    """Test Human Touch Departure Recovery endpoint and guest dossier dietary enrichment."""
    from app.fast_api_app import (
        emergency_airport_dispatch_endpoint,
        get_guest_dossier_endpoint,
        hotel_stay_chat_endpoint,
        EmergencyDispatchBody,
        HotelChatRequest,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Emergency Airport Runner Dispatch
        dispatch_res = await emergency_airport_dispatch_endpoint(
            "EXP-9381023",
            EmergencyDispatchBody(
                item_description="MacBook charger and glasses left in room safe",
                room_number="204",
                flight_number="SN468",
                terminal="EBB International Departures",
                driver_name="Godfrey (Chauffeur UBJ 241)",
            ),
        )
        assert dispatch_res["status"] == "dispatched"
        assert dispatch_res["eta_minutes"] == 8
        assert "Godfrey" in dispatch_res["driver_name"]
        assert "MacBook charger" in dispatch_res["item_description"]

        # 2. Guest Dossier Enrichment (Dietary + Emergency Runner)
        dossier = await get_guest_dossier_endpoint("EXP-9381023")
        assert "dietary_preferences" in dossier
        assert "kitchen_briefing" in dossier
        assert dossier["emergency_runner"]["available"] is True
        assert dossier["emergency_runner"]["eta_to_airport_minutes"] == 8

        # 3. Chat: Dietary Inquiry
        chat_diet = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                message="Do you cater for vegetarian and vegan diets? Are items halal?",
                guest_name="Dr. Mukasa",
                stay_ref="EXP-9381023",
            )
        )
        assert "Executive Chef Emmanuel" in chat_diet["reply"]
        assert "vegetarian" in chat_diet["reply"].lower()

        # 4. Chat: Forgotten Item / Departure Panic
        chat_panic = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                message="Help! I forgot my passport and charger in my room and I am at the airport!",
                guest_name="Sarah Jenkins",
                stay_ref="EXP-9381023",
            )
        )
        assert "Emergency Airport Runner" in chat_panic["reply"]
        assert "8 to 10 minutes" in chat_panic["reply"]
        assert "Godfrey" in chat_panic["reply"]

