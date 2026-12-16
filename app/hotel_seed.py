# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Idempotent seed data for KHotels Entebbe.

Ensures that KHotels Entebbe, its room types, staff members, authority rules,
and active reservations are persisted in the database with real records.
"""

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.facility_catalog import ensure_facility_seed
from app.hotel_models import (
    PropertyORM,
    RoomTypeORM,
    HotelAmenityORM,
    RoomImageORM,
    HotelStaffORM,
    AuthorityRuleORM,
    SlaPolicyORM,
    ApprovalRequestORM,
    OtaBookingLogORM,
    HotelRegistrationCardORM,
    IcalFeedORM,
    JevDecisionLogORM,
    AbandonedBookingInsightORM,
    GuestServiceRequestORM,
    HotelOperationalPolicyORM,
    HotelFacilityPackageORM,
    FlightArrivalTrackingORM,
    RoomHousekeepingStatusORM,
    FolioChargeRecordORM,
    ShiftHandoverLogORM,
    BulkRoomingIngestORM,
    HotelServiceChatMessageORM,
)
from app.state_schema import (
    CaseORM,
    ClientProfile,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    TripPreferences,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _build_billing_instructions(
    *,
    billing_mode: str = "direct",
    booker_name: str | None = None,
    covered_by_booker: list[str] | None = None,
    covered_by_guest: list[str] | None = None,
    rate_suppressed: bool = False,
    tour_operator_voucher: str | None = None,
    is_non_resident_delegate: bool = False,
) -> dict[str, Any]:
    """Construct canonical stay billing routing metadata matching HotelDomainService."""
    has_sponsor = billing_mode != "direct"
    return {
        "has_sponsor": has_sponsor,
        "billing_mode": billing_mode,
        "booker_name": booker_name if has_sponsor else None,
        "covered_by_booker": (covered_by_booker or []) if has_sponsor else [],
        "covered_by_guest": covered_by_guest
        or (
            ["beverage_alcohol", "laundry", "spa_healthclub", "f_and_b_extra", "incidentals"]
            if has_sponsor
            else [
                "accommodation",
                "breakfast",
                "f_and_b",
                "beverage_alcohol",
                "laundry",
                "spa_healthclub",
                "incidentals",
            ]
        ),
        "rate_suppressed": rate_suppressed,
        "tour_operator_voucher": tour_operator_voucher,
        "is_non_resident_delegate": is_non_resident_delegate,
    }


async def _upsert_seeded_case(
    session: AsyncSession,
    *,
    case_id: str,
    company_id: str,
    property_id: str,
    property_name: str,
    guest_name: str,
    guest_email: str | None,
    guest_phone: str | None,
    room_type_name: str,
    price_usd: float,
    target_step: SafariJourneyStep,
    notes: str,
    now: datetime,
    reset: bool,
) -> None:
    """Create or (when reset=True) restore the linked durable CaseORM record atomically."""
    clean_email = (
        guest_email.strip()
        if guest_email and "@" in guest_email
        else f"{case_id}@{property_id.replace('prop_', '')}.guest.local"
    )
    existing_case = await session.get(CaseORM, case_id)
    if existing_case and not reset:
        return

    step_rank = {
        SafariJourneyStep.INQUIRY_RECEIVED: 0,
        SafariJourneyStep.QUALIFYING: 1,
        SafariJourneyStep.PROPOSAL_SENT: 2,
        SafariJourneyStep.NEGOTIATING: 3,
        SafariJourneyStep.DEPOSIT_PAID: 4,
        SafariJourneyStep.PRE_DEPARTURE: 5,
        SafariJourneyStep.IN_TRIP: 6,
        SafariJourneyStep.POST_TRIP: 7,
    }
    rank = step_rank.get(target_step, 1)
    proposals = (
        [
            ProposalRecord(
                version=1,
                package_id=property_id,
                price_usd=float(price_usd or 180.0),
                html_artifact_id=f"hotel_quote_{case_id}",
                token=f"tok_{case_id}",
            )
        ]
        if rank >= step_rank[SafariJourneyStep.PROPOSAL_SENT]
        else []
    )
    payment = (
        PaymentRecord(
            checkout_session_id=f"cs_{case_id}",
            amount=int(round(float(price_usd or 180.0) * 0.30 * 100)),
            currency="USD",
            event_id=f"pay_{case_id}",
            provider="manual",
            status="confirmed",
        )
        if rank >= step_rank[SafariJourneyStep.DEPOSIT_PAID]
        else None
    )
    case_model = SafariCase(
        id=case_id,
        user_id=clean_email,
        company_id=company_id,
        current_step=target_step,
        created_at=now,
        updated_at=now,
        client=ClientProfile(
            name=guest_name,
            email=clean_email,
            phone=guest_phone,
        ),
        preferences=TripPreferences(
            destinations=[property_name],
            accommodation_tier=room_type_name or "Classic Room / Standard Room",
            budget_usd=int(max(100.0, float(price_usd or 180.0))),
            duration_days=3,
            notes=f"[HotelProperty:{property_id}] {notes}",
        ),
        proposals=proposals,
        payment=payment,
    )
    payload = case_model.model_dump(mode="json")
    if not existing_case:
        session.add(
            CaseORM(
                id=case_id,
                current_step=target_step.value,
                client_email=clean_email,
                company_id=company_id,
                updated_at=now,
                payload=payload,
            )
        )
    else:
        existing_case.current_step = target_step.value
        existing_case.client_email = clean_email
        existing_case.company_id = company_id
        existing_case.updated_at = now
        existing_case.payload = payload


def _demo_signature_png_data_url(seed_tag: str = "sig") -> str:
    """Build a compact deterministic valid PNG signature image data URL for seeded demo cards."""
    import base64
    import struct
    import zlib

    width, height = 180, 48
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0
        for x in range(width):
            # Draw a smooth calligraphic curve across the signature pad
            curve_y = 24 + int(10 * ((x % 37) - 18) / 18)
            is_ink = abs(y - curve_y) <= 1 and 14 <= x <= 166
            val = 17 if is_ink else 255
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


def _ensure_utc(dt: datetime | None) -> datetime:
    """Ensure datetime has UTC timezone to prevent naive/aware subtraction errors."""
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def ensure_hotel_seed_data(
    session: AsyncSession,
    company_id: str,
    reset: bool = False,
    target_prop_id: str | None = None,
) -> PropertyORM:
    """Ensure KHotels Entebbe (or specified property) and all associated tables have real data.
    
    If reset=True, idempotently resets demo approval requests back to pending
    so the decision flow can be tested repeatedly without creating duplicate rows.
    """
    raw_prop_ref = (target_prop_id or "prop_khotels_entebbe").strip()
    raw_prop_low = raw_prop_ref.lower()
    if raw_prop_low in ("khotels", "khotels-entebbe", "khotels_entebbe", "prop_khotels_entebbe"):
        prop_id = "prop_khotels_entebbe"
    elif raw_prop_low in ("josire", "josire-residence", "josire_residence", "prop_josire_residence"):
        prop_id = "prop_josire_residence"
    elif not raw_prop_ref.startswith("prop_") and "-" in raw_prop_ref:
        prop_id = f"prop_{raw_prop_low.replace('-', '_')}"
    else:
        prop_id = raw_prop_ref

    # Validate company_id foreign key exists before seeding properties
    from app.db import CompanyORM

    valid_company = await session.get(CompanyORM, company_id)
    if not valid_company:
        from app.settings import get_settings as _get_seed_settings

        fallback_company_id = (_get_seed_settings().DEFAULT_COMPANY_ID or "default").strip() or "default"
        valid_company = await session.get(CompanyORM, fallback_company_id)
        if not valid_company:
            comp_res = await session.execute(select(CompanyORM).limit(1))
            valid_company = comp_res.scalars().first()
        if valid_company:
            company_id = valid_company.id
        else:
            session.add(
                CompanyORM(
                    id=fallback_company_id,
                    name="Default Hospitality Group",
                    slug=fallback_company_id,
                )
            )
            await session.flush()
            company_id = fallback_company_id
    property_profiles = {
        "prop_khotels_entebbe": {
            "kind": "hotel",
            "name": "KHotels Entebbe",
            "slug": "khotels-entebbe",
            "address": "Plot 12, Circular Road, Entebbe, Uganda",
            "lat": 0.0512,
            "lng": 32.4637,
            "concierge_name": "KHotels Concierge",
        },
        "prop_josire_residence": {
            "kind": "guest_house",
            "name": "Josire Residence",
            "slug": "josire-residence",
            "address": "Plot 8, Bugonga Hill, Entebbe, Uganda",
            "lat": 0.0468,
            "lng": 32.4692,
            "concierge_name": "Josire Concierge",
        },
    }
    profile = property_profiles.get(prop_id, property_profiles["prop_khotels_entebbe"])
    prop = await session.get(PropertyORM, prop_id)
    if not prop:
        prop = PropertyORM(
            id=prop_id,
            company_id=company_id,
            kind=profile["kind"],
            name=profile["name"],
            slug=profile["slug"],
            timezone="Africa/Kampala",
            currency="USD",
            address=profile["address"],
            lat=profile["lat"],
            lng=profile["lng"],
            check_in_time="14:00",
            check_out_time="10:00",
            concierge_name=profile["concierge_name"],
            is_active=True,
        )
        session.add(prop)
        await session.flush()
    else:
        if not (prop.kind or "").strip():
            prop.kind = profile["kind"]
        if not (prop.slug or "").strip():
            prop.slug = profile["slug"]
        if not (prop.company_id or "").strip() or prop.company_id == "comp_default_khotels":
            prop.company_id = company_id
        if not (prop.concierge_name or "").strip():
            prop.concierge_name = profile["concierge_name"]
        prop.is_active = True

    # 1. Hotel Amenities Catalog (Universal Wellness Perks + In-Room Amenities)
    amenities_def = [
        # 4 Universal Wellness Perks (Accessible to ALL rooms)
        {
            "id": "amenity_wellness_gym",
            "name": "24/7 Modern Fitness Gym",
            "category": "complimentary_wellness",
            "icon": "fa-solid fa-dumbbell",
            "is_complimentary": True,
            "is_property_wide": True,
            "description": "Full cardio and strength training gym accessible 24/7 for all hotel guests.",
            "sort_order": 1,
        },
        {
            "id": "amenity_wellness_steam",
            "name": "Herbal Steam Room",
            "category": "complimentary_wellness",
            "icon": "fa-solid fa-spa",
            "is_complimentary": True,
            "is_property_wide": True,
            "description": "Detoxifying eucalyptus steam room for guest relaxation.",
            "sort_order": 2,
        },
        {
            "id": "amenity_wellness_massage",
            "name": "15-Minute Foot Massage",
            "category": "complimentary_wellness",
            "icon": "fa-solid fa-hand-sparkles",
            "is_complimentary": True,
            "is_property_wide": True,
            "description": "Complimentary 15-minute welcoming foot reflexology massage for every guest.",
            "sort_order": 3,
        },
        {
            "id": "amenity_wellness_pool",
            "name": "Lakeside Swimming Pool",
            "category": "complimentary_wellness",
            "icon": "fa-solid fa-person-swimming",
            "is_complimentary": True,
            "is_property_wide": True,
            "description": "Scenic outdoor swimming pool with sundeck loungers overlooking Lake Victoria.",
            "sort_order": 4,
        },
        # In-Room Amenities & Services
        {
            "id": "amenity_bed",
            "name": "Plush Bedding & Linens",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-bed",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Orthopedic mattress with premium Egyptian cotton bedding.",
            "sort_order": 5,
        },
        {
            "id": "amenity_twin_bed",
            "name": "Twin Bed Setup Option",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-bed",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Option for separate twin beds in Classic rooms.",
            "sort_order": 6,
        },
        {
            "id": "amenity_minibar",
            "name": "Mini Bar",
            "category": "in_room_beverage",
            "icon": "fa-solid fa-wine-bottle",
            "is_complimentary": False,
            "is_property_wide": False,
            "description": "Stocked mini bar with fine beverages and refreshments.",
            "sort_order": 7,
        },
        {
            "id": "amenity_water",
            "name": "2 Bottles of Water Daily",
            "category": "in_room_beverage",
            "icon": "fa-solid fa-bottle-water",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Two complimentary bottles of purified spring water refreshed daily.",
            "sort_order": 8,
        },
        {
            "id": "amenity_coffee_maker",
            "name": "Coffee Maker & Tea Set",
            "category": "in_room_beverage",
            "icon": "fa-solid fa-mug-hot",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Electric kettle, premium Ugandan coffee, and herbal teas.",
            "sort_order": 9,
        },
        {
            "id": "amenity_laundry",
            "name": "Laundry Service (Charged separately)",
            "category": "charged_service",
            "icon": "fa-solid fa-shirt",
            "is_complimentary": False,
            "is_property_wide": False,
            "description": "Express dry cleaning and laundry service charged per garment.",
            "sort_order": 10,
        },
        {
            "id": "amenity_washrooms",
            "name": "En-suite Washrooms",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-bath",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Private washrooms with rainfall hot shower and toiletries.",
            "sort_order": 11,
        },
        {
            "id": "amenity_safe",
            "name": "Wardrobe with Electronic Safe",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-vault",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Full-size closet wardrobe with digital laptop safe.",
            "sort_order": 12,
        },
        {
            "id": "amenity_city_view",
            "name": "City View",
            "category": "view",
            "icon": "fa-solid fa-city",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Urban panoramic city vistas.",
            "sort_order": 13,
        },
        {
            "id": "amenity_lake_view",
            "name": "Lake View",
            "category": "view",
            "icon": "fa-solid fa-water",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Direct picturesque views of Lake Victoria.",
            "sort_order": 14,
        },
        {
            "id": "amenity_mini_lounge",
            "name": "Mini Lounge Room Entry",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-couch",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Dedicated sitting area and foyer entrance.",
            "sort_order": 15,
        },
        {
            "id": "amenity_bathrobes",
            "name": "Plush Bath Robes & Slippers",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-vest",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "Luxurious soft bath robes and slippers.",
            "sort_order": 16,
        },
        {
            "id": "amenity_iron_board",
            "name": "Iron & Ironing Board",
            "category": "in_room_comfort",
            "icon": "fa-solid fa-wand-magic-sparkles",
            "is_complimentary": True,
            "is_property_wide": False,
            "description": "In-suite steam iron with full-size ironing board.",
            "sort_order": 17,
        },
    ]

    for am in amenities_def:
        am_id = am["id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{am['id']}"
        existing_am = await session.get(HotelAmenityORM, am_id)
        if not existing_am:
            existing_am = HotelAmenityORM(id=am_id, property_id=prop_id)
            session.add(existing_am)
        existing_am.name = am["name"]
        existing_am.category = am["category"]
        existing_am.icon = am["icon"]
        existing_am.is_complimentary = am["is_complimentary"]
        existing_am.is_property_wide = am["is_property_wide"]
        existing_am.description = am["description"]
        existing_am.sort_order = am["sort_order"]
        existing_am.is_active = True

    # 2. Room Types & Exact Occupancy Rates (1p vs 2p), Seasons & Allotments
    use_unsplash_media = prop_id == "prop_josire_residence"

    def _rimg(kh_url: str, unsplash_id: str) -> str:
        # khotels.ug blocks hotlinking with Cloudflare 1010 / HTTP 403; always serve reliable HTTPS imagery.
        del kh_url
        return f"https://images.unsplash.com/{unsplash_id}?auto=format&fit=crop&w=1200&q=80"

    room_types_def = [
        # Room 1: Classic Room / Standard Room
        {
            "id": "room_khotels_dlx",
            "name": "Classic Room / Standard Room",
            "code": "STD",
            "max_adults": 2,
            "max_children": 1,
            "beds": "1 Queen Bed or 2 Twin Beds",
            "size_m2": 28.0,
            "view_type": "Garden / Courtyard View",
            "description": "Comfortable and quiet room with plush bedding, mini bar, daily mineral water, coffee maker set, private washrooms, and wardrobe with safe. Additional separate twin bed setup available.",
            "base_rate_usd": 180.0,
            "price_single_usd": 180.0,
            "price_double_usd": 180.0,
            "seasonal_rates_json": json.dumps({
                "standard": {"single": 180.0, "double": 180.0, "name": "Standard Season", "months": [1, 2, 6, 7, 8, 9]},
                "peak": {"single": 200.0, "double": 200.0, "name": "Peak Holiday Season", "months": [12]},
                "low": {"single": 160.0, "double": 160.0, "name": "Green / Low Season", "months": [3, 4, 5, 10, 11]},
            }),
            "amenities_json": json.dumps([
                "Plush Bedding & Linens", "Twin Bed Setup Option", "Mini Bar",
                "2 Bottles of Water Daily", "Coffee Maker & Tea Set", "Laundry Service (Charged separately)",
                "En-suite Washrooms", "Wardrobe with Electronic Safe"
            ]),
            "images_json": json.dumps([
                {"url": _rimg("https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp", "photo-1590490360182-c33d57733427"), "caption": "Classic Standard Room with plush bedding", "is_primary": True},
                {"url": _rimg("https://khotels.ug/images/all-images/room-image.webp", "photo-1566665797739-1674de7a421a"), "caption": "Optional twin bed arrangement", "is_primary": False},
                {"url": _rimg("https://khotels.ug/images/all-images/room4.webp", "photo-1584622650111-993a426fbf0a"), "caption": "En-suite washroom & amenities", "is_primary": False},
            ]),
            "total_rooms": 48,
            "allotment_rooms": 16,
            "release_hours_prior": 48,
            "sort_order": 1,
        },
        # Room 2: Classic Suite
        {
            "id": "room_khotels_ste",
            "name": "Classic Suite",
            "code": "STE",
            "max_adults": 2,
            "max_children": 1,
            "beds": "1 King Bed",
            "size_m2": 38.0,
            "view_type": "City View",
            "description": "Spacious suite featuring mini lounge room entry, urban city view, mini bar, coffee maker set, 2 bottles of water daily, private washrooms, and wardrobe with safe.",
            "base_rate_usd": 180.0,
            "price_single_usd": 180.0,
            "price_double_usd": 190.0,
            "seasonal_rates_json": json.dumps({
                "standard": {"single": 180.0, "double": 190.0, "name": "Standard Season", "months": [1, 2, 6, 7, 8, 9]},
                "peak": {"single": 210.0, "double": 220.0, "name": "Peak Holiday Season", "months": [12]},
                "low": {"single": 165.0, "double": 175.0, "name": "Green / Low Season", "months": [3, 4, 5, 10, 11]},
            }),
            "amenities_json": json.dumps([
                "Plush Bedding & Linens", "Mini Bar", "2 Bottles of Water Daily",
                "Coffee Maker & Tea Set", "Laundry Service (Charged separately)", "En-suite Washrooms",
                "Wardrobe with Electronic Safe", "City View", "Mini Lounge Room Entry"
            ]),
            "images_json": json.dumps([
                {"url": _rimg("https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp", "photo-1618773928121-c32242e63f39"), "caption": "Classic Suite with mini lounge entry and City View", "is_primary": True},
                {"url": _rimg("https://khotels.ug/images/all-images/room4.webp", "photo-1582719478250-c89cae4dc85b"), "caption": "Mini lounge entry sitting area", "is_primary": False},
                {"url": _rimg("https://khotels.ug/images/all-images/room-image.webp", "photo-1544161515-4ab6ce6db874"), "caption": "Plush King Suite interior", "is_primary": False},
            ]),
            "total_rooms": 2,
            "allotment_rooms": 1,
            "release_hours_prior": 48,
            "sort_order": 2,
        },
        # Room 3: Classic Lake Suite
        {
            "id": "room_khotels_lake_ste",
            "name": "Classic Lake Suite",
            "code": "CLS-LK",
            "max_adults": 2,
            "max_children": 1,
            "beds": "1 King Bed",
            "size_m2": 42.0,
            "view_type": "Lake View",
            "description": "Lake Victoria view suite featuring mini lounge room entry, plush bath robes, in-room iron & board, daily mineral water, coffee maker set, and wardrobe with safe.",
            "base_rate_usd": 190.0,
            "price_single_usd": 190.0,
            "price_double_usd": 200.0,
            "seasonal_rates_json": json.dumps({
                "standard": {"single": 190.0, "double": 200.0, "name": "Standard Season", "months": [1, 2, 6, 7, 8, 9]},
                "peak": {"single": 220.0, "double": 230.0, "name": "Peak Holiday Season", "months": [12]},
                "low": {"single": 175.0, "double": 185.0, "name": "Green / Low Season", "months": [3, 4, 5, 10, 11]},
            }),
            "amenities_json": json.dumps([
                "Plush Bedding & Linens", "Mini Bar", "2 Bottles of Water Daily",
                "Coffee Maker & Tea Set", "Laundry Service (Charged separately)", "En-suite Washrooms",
                "Wardrobe with Electronic Safe", "Lake View", "Mini Lounge Room Entry",
                "Plush Bath Robes & Slippers", "Iron & Ironing Board"
            ]),
            "images_json": json.dumps([
                {"url": _rimg("https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp", "photo-1578683010236-d716f9a3f461"), "caption": "Classic Lake Suite overlooking Lake Victoria", "is_primary": True},
                {"url": _rimg("https://khotels.ug/images/all-images/lakeview-image.webp", "photo-1520250497591-112f2f40a3f4"), "caption": "Lake Victoria view and terrace", "is_primary": False},
                {"url": _rimg("https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80", "photo-1549399542-7e3f8b79c341"), "caption": "Lakeside terrace panorama", "is_primary": False},
            ]),
            "total_rooms": 1,
            "allotment_rooms": 1,
            "release_hours_prior": 48,
            "sort_order": 3,
        },
        # Room 4: Junior Lake Suite
        {
            "id": "room_khotels_jr_lake",
            "name": "Junior Lake Suite",
            "code": "JNR-LK",
            "max_adults": 2,
            "max_children": 1,
            "beds": "1 King Bed + Chaise Longue",
            "size_m2": 48.0,
            "view_type": "Lake View",
            "description": "Elevated luxury suite featuring panoramic Lake Victoria views, mini lounge room entry, bath robes, iron board, mini bar, daily water bottles, coffee set, and personal safe.",
            "base_rate_usd": 200.0,
            "price_single_usd": 200.0,
            "price_double_usd": 205.0,
            "seasonal_rates_json": json.dumps({
                "standard": {"single": 200.0, "double": 205.0, "name": "Standard Season", "months": [1, 2, 6, 7, 8, 9]},
                "peak": {"single": 230.0, "double": 235.0, "name": "Peak Holiday Season", "months": [12]},
                "low": {"single": 185.0, "double": 190.0, "name": "Green / Low Season", "months": [3, 4, 5, 10, 11]},
            }),
            "amenities_json": json.dumps([
                "Plush Bedding & Linens", "Mini Bar", "2 Bottles of Water Daily",
                "Coffee Maker & Tea Set", "Laundry Service (Charged separately)", "En-suite Washrooms",
                "Wardrobe with Electronic Safe", "Lake View", "Mini Lounge Room Entry",
                "Plush Bath Robes & Slippers", "Iron & Ironing Board"
            ]),
            "images_json": json.dumps([
                {"url": _rimg("https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp", "photo-1591088398332-8a7791972843"), "caption": "Junior Lake Suite with panoramic views", "is_primary": True},
                {"url": _rimg("https://khotels.ug/images/all-images/lakeview-image.webp", "photo-1631049307264-da0ec9d70304"), "caption": "Spacious mini lounge entry with Lake Victoria view", "is_primary": False},
                {"url": _rimg("https://khotels.ug/images/all-images/lakeview-image.webp", "photo-1540541338287-41700207dee6"), "caption": "Signature lakeside sunset vista", "is_primary": False},
            ]),
            "total_rooms": 1,
            "allotment_rooms": 1,
            "release_hours_prior": 48,
            "sort_order": 4,
        },
    ]

    for rt in room_types_def:
        rt_id = rt["id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{rt['id']}"
        existing_rt = await session.get(RoomTypeORM, rt_id)
        if existing_rt and existing_rt.seasonal_rates_json:
            try:
                parsed_seas = json.loads(existing_rt.seasonal_rates_json)
                if isinstance(parsed_seas, dict) and parsed_seas.get("_admin_customized"):
                    if existing_rt.images_json and (
                        "rooftop-k-hotels-entebbe-uganda-12.webp" in existing_rt.images_json
                        or "rooftop-k-hotels-entebbe-uganda-7.webp" in existing_rt.images_json
                    ):
                        existing_rt.images_json = (
                            existing_rt.images_json
                            .replace(
                                "https://khotels.ug/images/all-images/rooftop-k-hotels-entebbe-uganda-12.webp",
                                "https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80",
                            )
                            .replace(
                                "https://khotels.ug/images/all-images/rooftop-k-hotels-entebbe-uganda-7.webp",
                                "https://images.unsplash.com/photo-1520250497591-112f2f40a3f4?auto=format&fit=crop&w=1200&q=80",
                            )
                        )
                    continue
            except Exception:
                pass
        if not existing_rt:
            existing_rt = RoomTypeORM(id=rt_id, property_id=prop_id)
            session.add(existing_rt)
        existing_rt.name = rt["name"]
        existing_rt.code = rt["code"]
        existing_rt.max_adults = rt["max_adults"]
        existing_rt.max_children = rt["max_children"]
        existing_rt.beds = rt["beds"]
        existing_rt.size_m2 = rt.get("size_m2")
        existing_rt.view_type = rt.get("view_type")
        existing_rt.description = rt.get("description")
        existing_rt.base_rate_usd = rt["base_rate_usd"]
        existing_rt.price_single_usd = rt["price_single_usd"]
        existing_rt.price_double_usd = rt["price_double_usd"]
        prev_carousel = None
        if existing_rt.seasonal_rates_json and not reset:
            try:
                prev_carousel = json.loads(existing_rt.seasonal_rates_json).get("_carousel")
            except Exception:
                prev_carousel = None
        raw_seasonal = rt.get("seasonal_rates_json")
        if prev_carousel is not None and raw_seasonal:
            try:
                merged_seasonal = json.loads(raw_seasonal)
                merged_seasonal["_carousel"] = prev_carousel
                raw_seasonal = json.dumps(merged_seasonal)
            except Exception:
                pass
        existing_rt.seasonal_rates_json = raw_seasonal
        existing_rt.amenities_json = rt.get("amenities_json")
        existing_rt.images_json = rt.get("images_json")
        existing_rt.total_rooms = rt["total_rooms"]
        existing_rt.allotment_rooms = rt["allotment_rooms"]
        existing_rt.release_hours_prior = rt["release_hours_prior"]
        existing_rt.sort_order = rt.get("sort_order", 0)
        existing_rt.is_active = True

    # 3. Room Images Catalog
    images_def = [
        # Classic Standard Room
        {
            "id": "img_cls_hero",
            "room_type_id": "room_khotels_dlx",
            "url": _rimg("https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp", "photo-1590490360182-c33d57733427"),
            "caption": "Classic Standard Room with plush bedding",
            "alt_text": "Classic room bedroom view",
            "is_primary": True,
            "sort_order": 1,
        },
        {
            "id": "img_cls_twin",
            "room_type_id": "room_khotels_dlx",
            "url": _rimg("https://khotels.ug/images/all-images/room-image.webp", "photo-1566665797739-1674de7a421a"),
            "caption": "Optional twin bed arrangement",
            "alt_text": "Twin bed setup",
            "is_primary": False,
            "sort_order": 2,
        },
        {
            "id": "img_cls_bath",
            "room_type_id": "room_khotels_dlx",
            "url": _rimg("https://khotels.ug/images/all-images/room4.webp", "photo-1584622650111-993a426fbf0a"),
            "caption": "En-suite washroom with walk-in shower",
            "alt_text": "Modern clean washroom",
            "is_primary": False,
            "sort_order": 3,
        },
        # Classic Suite
        {
            "id": "img_ste_hero",
            "room_type_id": "room_khotels_ste",
            "url": _rimg("https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp", "photo-1618773928121-c32242e63f39"),
            "caption": "Classic Suite with mini lounge entry and City View",
            "alt_text": "Classic Suite bedroom and lounge",
            "is_primary": True,
            "sort_order": 1,
        },
        {
            "id": "img_ste_lounge",
            "room_type_id": "room_khotels_ste",
            "url": _rimg("https://khotels.ug/images/all-images/room4.webp", "photo-1582719478250-c89cae4dc85b"),
            "caption": "Mini lounge entry sitting area",
            "alt_text": "Suite lounge and desk",
            "is_primary": False,
            "sort_order": 2,
        },
        # Classic Lake Suite
        {
            "id": "img_lk_ste_hero",
            "room_type_id": "room_khotels_lake_ste",
            "url": _rimg("https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp", "photo-1578683010236-d716f9a3f461"),
            "caption": "Classic Lake Suite overlooking Lake Victoria",
            "alt_text": "Scenic lake suite view",
            "is_primary": True,
            "sort_order": 1,
        },
        {
            "id": "img_lk_ste_balcony",
            "room_type_id": "room_khotels_lake_ste",
            "url": _rimg("https://khotels.ug/images/all-images/lakeview-image.webp", "photo-1520250497591-112f2f40a3f4"),
            "caption": "Lake Victoria view and terrace",
            "alt_text": "Lake view from suite",
            "is_primary": False,
            "sort_order": 2,
        },
        # Junior Lake Suite
        {
            "id": "img_jr_lake_hero",
            "room_type_id": "room_khotels_jr_lake",
            "url": _rimg("https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp", "photo-1591088398332-8a7791972843"),
            "caption": "Junior Lake Suite with panoramic views",
            "alt_text": "Junior Lake Suite bedroom",
            "is_primary": True,
            "sort_order": 1,
        },
        {
            "id": "img_jr_lake_lounge",
            "room_type_id": "room_khotels_jr_lake",
            "url": _rimg("https://khotels.ug/images/all-images/lakeview-image.webp", "photo-1540541338287-41700207dee6"),
            "caption": "Spacious mini lounge entry with bath robes & amenities",
            "alt_text": "Junior lake suite living area",
            "is_primary": False,
            "sort_order": 2,
        },
    ]

    for img in images_def:
        img_id = img["id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{img['id']}"
        rt_id_ref = img["room_type_id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{img['room_type_id']}"
        existing_img = await session.get(RoomImageORM, img_id)
        if not existing_img:
            existing_img = RoomImageORM(id=img_id, property_id=prop_id, room_type_id=rt_id_ref)
            session.add(existing_img)
        existing_img.url = img["url"]
        existing_img.caption = img["caption"]
        existing_img.alt_text = img["alt_text"]
        existing_img.is_primary = img["is_primary"]
        existing_img.sort_order = img["sort_order"]

    # 2. Staff Profiles & Escalation Workers
    staff_defs = [
        {
            "id": "staff_alice_fo",
            "name": "Alice Namubiru",
            "role": "Front Office Receptionist",
            "tier": 0,
            "email": "alice@khotels.ug",
            "phone": "+256 701 112233",
            "pin_code": "1234",
            "is_on_duty": True,
        },
        {
            "id": "staff_timothy_cashier",
            "name": "Timothy Kato",
            "role": "Front Desk Cashier",
            "tier": 0,
            "email": "timothy@khotels.ug",
            "phone": "+256 701 998877",
            "pin_code": "2345",
            "is_on_duty": False,
        },
        {
            "id": "staff_joram_rm",
            "name": "Joram Alvin Senyonga",
            "role": "Reservations Manager",
            "tier": 1,
            "email": "joram@khotels.ug",
            "phone": "+256 702 223344",
            "pin_code": "3456",
            "is_on_duty": False,
        },
        {
            "id": "staff_kash_gm",
            "name": "Mr Kash",
            "role": "General Manager",
            "tier": 2,
            "email": "kash@khotels.ug",
            "phone": "+256 703 334455",
            "pin_code": "9999",
            "is_on_duty": False,
        },
        {
            "id": "staff_grace_hk",
            "name": "Grace Nakato",
            "role": "Executive Housekeeping",
            "tier": 0,
            "email": "housekeeping@khotels.ug",
            "phone": "+256 704 445566",
            "pin_code": "4567",
            "is_on_duty": True,
        },
        {
            "id": "staff_emmanuel_chef",
            "name": "Chef Emmanuel",
            "role": "Executive Chef / Kitchen",
            "tier": 0,
            "email": "kitchen@khotels.ug",
            "phone": "+256 705 556677",
            "pin_code": "5678",
            "is_on_duty": True,
        },
        {
            "id": "staff_godfrey_driver",
            "name": "Godfrey Mukasa",
            "role": "Airport Logistics & Chauffeur",
            "tier": 0,
            "email": "transport@khotels.ug",
            "phone": "+256 772 100241",
            "pin_code": "6789",
            "is_on_duty": True,
        },
        {
            "id": "staff_night_auditor",
            "name": "Night Auditor",
            "role": "Finance & Night Audit",
            "tier": 1,
            "email": "audit@khotels.ug",
            "phone": "+256 707 778899",
            "pin_code": "7890",
            "is_on_duty": False,
        },
    ]

    for s in staff_defs:
        s_id = s["id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{s['id']}"
        existing_s = await session.get(HotelStaffORM, s_id)
        if not existing_s:
            session.add(
                HotelStaffORM(
                    id=s_id,
                    property_id=prop_id,
                    name=s["name"],
                    role=s["role"],
                    tier=s["tier"],
                    email=s["email"],
                    phone=s["phone"],
                    pin_code=s.get("pin_code", "1234"),
                    is_on_duty=s["is_on_duty"],
                    is_active=True,
                )
            )
        else:
            existing_s.pin_code = s.get("pin_code", "1234")
            if reset:
                existing_s.is_on_duty = s["is_on_duty"]
                existing_s.is_active = True

    # 3. Dynamic Authority Rules
    rule_defs = [
        # Tier 0 (Front Desk - Alice)
        {
            "id": "rule_t0_discount",
            "tier": 0,
            "tier_name": "Front Office Reception",
            "action_type": "discount_pct",
            "max_percentage": 5.0,
            "max_usd_value": 30.0,
            "requires_approval": False,
        },
        {
            "id": "rule_t0_late_checkout",
            "tier": 0,
            "tier_name": "Front Office Reception",
            "action_type": "late_checkout",
            "max_percentage": 0.0,
            "max_usd_value": 25.0,
            "requires_approval": False,
        },
        {
            "id": "rule_t0_shuttle",
            "tier": 0,
            "tier_name": "Front Office Reception",
            "action_type": "complimentary_transport",
            "max_percentage": 0.0,
            "max_usd_value": 30.0,
            "requires_approval": False,
        },
        {
            "id": "rule_t0_welcome",
            "tier": 0,
            "tier_name": "Front Office Reception",
            "action_type": "complimentary_amenity",
            "max_percentage": 0.0,
            "max_usd_value": 15.0,
            "requires_approval": False,
        },
        # Tier 1 (Reservations Mgr - Joram)
        {
            "id": "rule_t1_discount",
            "tier": 1,
            "tier_name": "Reservations Manager",
            "action_type": "discount_pct",
            "max_percentage": 12.0,
            "max_usd_value": 150.0,
            "requires_approval": True,
            "approver_role": "Reservations Manager",
            "approver_name": "Joram Alvin Senyonga",
        },
        {
            "id": "rule_t1_upgrade",
            "tier": 1,
            "tier_name": "Reservations Manager",
            "action_type": "room_upgrade",
            "max_percentage": 0.0,
            "max_usd_value": 100.0,
            "requires_approval": True,
            "approver_role": "Reservations Manager",
            "approver_name": "Joram Alvin Senyonga",
        },
        {
            "id": "rule_t1_meals",
            "tier": 1,
            "tier_name": "Reservations Manager",
            "action_type": "complimentary_meal",
            "max_percentage": 0.0,
            "max_usd_value": 80.0,
            "requires_approval": True,
            "approver_role": "Reservations Manager",
            "approver_name": "Joram Alvin Senyonga",
        },
        {
            "id": "rule_t1_transport",
            "tier": 1,
            "tier_name": "Reservations Manager",
            "action_type": "complimentary_transport",
            "max_percentage": 0.0,
            "max_usd_value": 80.0,
            "requires_approval": True,
            "approver_role": "Reservations Manager",
            "approver_name": "Joram Alvin Senyonga",
        },
        {
            "id": "rule_t1_equipment",
            "tier": 1,
            "tier_name": "Reservations Manager",
            "action_type": "equipment_waiver",
            "max_percentage": 0.0,
            "max_usd_value": 150.0,
            "requires_approval": True,
            "approver_role": "Reservations Manager",
            "approver_name": "Joram Alvin Senyonga",
        },
        # Tier 2 (General Manager - Mr Kash)
        {
            "id": "rule_t2_discount",
            "tier": 2,
            "tier_name": "General Manager",
            "action_type": "discount_pct",
            "max_percentage": 25.0,
            "max_usd_value": 1000.0,
            "requires_approval": True,
            "approver_role": "General Manager",
            "approver_name": "Mr Kash",
        },
        {
            "id": "rule_t2_upgrade",
            "tier": 2,
            "tier_name": "General Manager",
            "action_type": "room_upgrade",
            "max_percentage": 0.0,
            "max_usd_value": 500.0,
            "requires_approval": True,
            "approver_role": "General Manager",
            "approver_name": "Mr Kash",
        },
        {
            "id": "rule_t2_banquet",
            "tier": 2,
            "tier_name": "General Manager",
            "action_type": "complimentary_meal",
            "max_percentage": 0.0,
            "max_usd_value": 600.0,
            "requires_approval": True,
            "approver_role": "General Manager",
            "approver_name": "Mr Kash",
        },
        {
            "id": "rule_t2_transport",
            "tier": 2,
            "tier_name": "General Manager",
            "action_type": "complimentary_transport",
            "max_percentage": 0.0,
            "max_usd_value": 350.0,
            "requires_approval": True,
            "approver_role": "General Manager",
            "approver_name": "Mr Kash",
        },
        {
            "id": "rule_t2_credit",
            "tier": 2,
            "tier_name": "General Manager",
            "action_type": "credit_facility",
            "max_percentage": 0.0,
            "max_usd_value": 2500.0,
            "requires_approval": True,
            "approver_role": "General Manager",
            "approver_name": "Mr Kash",
        },
    ]

    for r in rule_defs:
        r_id = r["id"] if prop_id == "prop_khotels_entebbe" else f"{prop_id}_{r['id']}"
        existing_r = await session.get(AuthorityRuleORM, r_id)
        if not existing_r:
            session.add(
                AuthorityRuleORM(
                    id=r_id,
                    property_id=prop_id,
                    tier=r["tier"],
                    tier_name=r["tier_name"],
                    action_type=r["action_type"],
                    max_percentage=r["max_percentage"],
                    max_usd_value=r["max_usd_value"],
                    requires_approval=r["requires_approval"],
                    approver_role=r.get("approver_role"),
                    approver_name=r.get("approver_name"),
                    is_active=True,
                )
            )

    # 4. Outbound iCal Feed token
    feed_id = "ical_feed_khotels_outbound" if prop_id == "prop_khotels_entebbe" else f"ical_feed_{prop_id}_outbound"
    feed_token = (
        "khotels-entebbe"
        if prop_id == "prop_khotels_entebbe"
        else ("josire-residence" if prop_id == "prop_josire_residence" else f"{prop_id}_token")
    )
    existing_feed = await session.get(IcalFeedORM, feed_id)
    if existing_feed:
        existing_feed.property_id = prop_id
        existing_feed.token = feed_token
        existing_feed.is_active = True
    else:
        ical_stmt = select(IcalFeedORM).where(
            IcalFeedORM.property_id == prop_id, IcalFeedORM.token == feed_token
        )
        res_ical = await session.execute(ical_stmt)
        if not res_ical.scalars().first():
            session.add(
                IcalFeedORM(
                    id=feed_id,
                    property_id=prop_id,
                    direction="outbound",
                    token=feed_token,
                    is_active=True,
                )
            )

    # 4B. Ensure Per-Property Config, Operational Policy & Facility Packages exist
    from app.jev_engine import get_or_create_operational_policy, compute_lead_priority_score
    from app.services.hotel_domain_service import HotelDomainService

    cfg = await HotelDomainService.get_or_create_property_config(session, prop_id)
    if prop_id != "prop_khotels_entebbe":
        if cfg.payment_gateway_link == "https://payments.pesapal.com/khotels":
            cfg.payment_gateway_link = None
        if cfg.payment_gateway_merchant_id == "KHOTELS_EBB_01":
            cfg.payment_gateway_merchant_id = None
        if cfg.flutterwave_merchant_id == "FLW_KHOTELS_EBB":
            cfg.flutterwave_merchant_id = None
        if cfg.bank_wire_details and "KHotels Entebbe Ltd" in cfg.bank_wire_details:
            cfg.bank_wire_details = None
    policy = await get_or_create_operational_policy(session, prop_id)
    if prop_id == "prop_khotels_entebbe" and (reset or not getattr(policy, "momo_merchant_code", None)):
        policy.momo_merchant_code = "619420"
        policy.airtel_merchant_code = "829103"
        policy.usd_to_ugx_rate = 3750.0
    elif prop_id == "prop_josire_residence" and (
        reset
        or not getattr(policy, "momo_merchant_code", None)
        or policy.momo_merchant_code == "619420"
        or "khotels" in (getattr(policy, "pms_vendor", "") or "").lower()
    ):
        policy.momo_merchant_code = "619421"
        policy.airtel_merchant_code = "JOSIRE"
        policy.usd_to_ugx_rate = 3750.0
        policy.pms_vendor = "Josire Residence HMS & Night-Audit Folio Ledger"
    await ensure_facility_seed(session, prop_id)
    if reset:
        fac_rows = (
            await session.execute(
                select(HotelFacilityPackageORM).where(HotelFacilityPackageORM.property_id == prop_id)
            )
        ).scalars().all()
        for fac in fac_rows:
            if fac.id.startswith(f"fac_{prop_id}_"):
                fac.is_active = True

    # 5. Live Inbound OTA Bookings & Approvals (Seeded for default showcase property)
    if prop_id == "prop_khotels_entebbe":
        now = _utcnow()

        def _d(offset_days: int) -> str:
            return (now + timedelta(days=offset_days)).strftime("%Y-%m-%d")

        if reset:
            # Clean legacy duplicate auto-created from older case_id-blind billing lookups
            dup_usaid = await session.get(OtaBookingLogORM, "ota_stay_usaid_conf_2026")
            if dup_usaid:
                await session.delete(dup_usaid)
                await session.flush()

        bookings_def = [
            {
                "id": "ota_bk_84920193",
                "source_channel": "booking_com",
                "ota_confirmation_no": "BK-84920193",
                "guest_name": "Dr. Aris Thorne",
                "guest_email": "dr.thorne@un-health.org",
                "guest_phone": "+256 700 889900",
                "check_in_date": _d(1),
                "check_out_date": _d(5),
                "room_type_name": "Executive Lake Suite",
                "payout_total_usd": 720.0,
                "raw_email_subject": "Booking.com confirmation - BK-84920193 for Dr. Aris Thorne",
                "raw_email_snippet": "Arriving on Qatar Airways flight QR 1387 around 14:15. Needs airport shuttle. [Room: 207]",
                "processing_status": "created",
                "complimentary_airport_pickup": False,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.PROPOSAL_SENT,
            },
            {
                "id": "ota_bk_9948102",
                "source_channel": "booking_com",
                "ota_confirmation_no": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "guest_email": "jeanluc.moreau@diplomatie.gouv.fr",
                "guest_phone": "+33 6 12 34 56 78",
                "check_in_date": _d(-2),
                "check_out_date": _d(4),
                "room_type_name": "Classic Lake Suite",
                "payout_total_usd": 1080.0,
                "raw_email_subject": "Booking.com VIP Booking — BK-9948102 Amb. Jean-Luc Moreau",
                "raw_email_snippet": "VIP French Embassy Delegation. Lake view suite requested. [Room: 301]",
                "processing_status": "created",
                "complimentary_airport_pickup": False,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.IN_TRIP,
            },
            {
                "id": "ota_exp_9381023",
                "source_channel": "expedia",
                "ota_confirmation_no": "EXP-9381023",
                "guest_name": "Sarah Jenkins",
                "guest_email": "sarah.j@safari-adventures.com",
                "guest_phone": "+44 7700 900123",
                "check_in_date": _d(-1),
                "check_out_date": _d(2),
                "room_type_name": "Deluxe Double Lake View",
                "payout_total_usd": 360.0,
                "raw_email_subject": "Expedia New Reservation - EXP-9381023 (Sarah Jenkins)",
                "raw_email_snippet": "Guest requested vegetarian breakfast options and quiet room. [Room: 204]",
                "processing_status": "created",
                "complimentary_airport_pickup": False,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.IN_TRIP,
            },
            {
                "id": "ota_usaid_conf_2026",
                "source_channel": "direct_concierge",
                "ota_confirmation_no": "USAID-CONF-2026",
                "guest_name": "Dr. Evelyn Mugabe (USAID Health Delegation)",
                "guest_email": "e.mugabe@usaid-health.org",
                "guest_phone": "+256 701 889977",
                "check_in_date": _d(0),
                "check_out_date": _d(4),
                "room_type_name": "Executive Lake Suite + Deluxe",
                "payout_total_usd": 11540.0,
                "raw_email_subject": "Direct Inquiry — 14 Rooms + Victoria Hall + Catering",
                "raw_email_snippet": "High-value delegation: 14 Rooms × 4 Nights, Victoria Conference Hall, full board catering for 18 pax, 6 EBB airport shuttles. [Room: 104]",
                "processing_status": "confirmed",
                "complimentary_airport_pickup": True,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(
                    billing_mode="sponsored",
                    booker_name="USAID Uganda Mission",
                    covered_by_booker=["accommodation", "breakfast", "conference_ddr", "airport_transfer"],
                ),
                "case_step": SafariJourneyStep.NEGOTIATING,
            },
            {
                "id": "ota_wild_safari_uk",
                "source_channel": "tour_operator",
                "ota_confirmation_no": "WLD-UK-8821",
                "guest_name": "Marcus Sterling (Wilderness Safaris UK)",
                "guest_email": "marcus@wilderness-safaris.co.uk",
                "guest_phone": "+44 20 7946 0912",
                "check_in_date": _d(3),
                "check_out_date": _d(6),
                "room_type_name": "Deluxe Double Lake View",
                "payout_total_usd": 2160.0,
                "raw_email_subject": "Tour Operator Series Contract — 6 Rooms + Leader Upgrade",
                "raw_email_snippet": "UK tour operator bringing 12 clients; confidential B2B voucher rate. [Room: 206]",
                "processing_status": "confirmed",
                "complimentary_airport_pickup": True,
                "rate_suppressed": True,
                "tour_operator_voucher": "WLD-VOUCH-8821",
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(
                    billing_mode="tour_package",
                    booker_name="Wilderness Safaris UK",
                    covered_by_booker=["accommodation", "breakfast", "airport_transfer"],
                    rate_suppressed=True,
                    tour_operator_voucher="WLD-VOUCH-8821",
                ),
                "case_step": SafariJourneyStep.NEGOTIATING,
            },
            {
                "id": "ota_bk_90218734",
                "source_channel": "booking_com",
                "ota_confirmation_no": "BK-90218734",
                "guest_name": "Elena Rostova",
                "guest_email": "e.rostova@geneva-logistics.ch",
                "guest_phone": "+41 22 799 4433",
                "check_in_date": _d(0),
                "check_out_date": _d(4),
                "room_type_name": "Classic Room / Standard Room",
                "payout_total_usd": 720.0,
                "raw_email_subject": "Booking.com confirmation - BK-90218734 for Elena Rostova",
                "raw_email_snippet": "Non-smoking room near elevator. Arriving 16:00 via Entebbe Expressway. [Room: 202]",
                "processing_status": "created",
                "complimentary_airport_pickup": False,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.DEPOSIT_PAID,
            },
            {
                "id": "ota_exp_4412098",
                "source_channel": "expedia",
                "ota_confirmation_no": "EXP-4412098",
                "guest_name": "Carlos Mendoza",
                "guest_email": "carlos.m@avian-advisors.com",
                "guest_phone": "+34 91 555 1234",
                "check_in_date": _d(2),
                "check_out_date": _d(5),
                "room_type_name": "Classic Room / Standard Room",
                "payout_total_usd": 540.0,
                "raw_email_subject": "Expedia Itinerary 729103 - Carlos Mendoza",
                "raw_email_snippet": "Late flight arrival at 23:45. Ingested via Expedia Partner Central. [Room: 208]",
                "processing_status": "created",
                "complimentary_airport_pickup": False,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.PRE_DEPARTURE,
            },
            {
                "id": "ota_walkin_7701",
                "source_channel": "direct_walkin",
                "ota_confirmation_no": "WLK-7701",
                "guest_name": "Col. Patrick Obbo",
                "guest_email": "patrick.obbo@mod-ug.org",
                "guest_phone": "+256 772 112233",
                "check_in_date": _d(-1),
                "check_out_date": _d(2),
                "room_type_name": "Junior Lake Suite",
                "payout_total_usd": 615.0,
                "raw_email_subject": "Walk-in Front Desk Check-in — Col. Patrick Obbo",
                "raw_email_snippet": "Walk-in guest at Front Desk. Requested quiet top-floor suite with lake view. [Room: 112]",
                "processing_status": "confirmed",
                "complimentary_airport_pickup": True,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.IN_TRIP,
            },
            {
                "id": "ota_wa_5521",
                "source_channel": "direct_concierge",
                "ota_confirmation_no": "WA-5521",
                "guest_name": "Amina Nalule",
                "guest_email": "amina.nalule@stanbic-ug.com",
                "guest_phone": "+256 701 998877",
                "check_in_date": _d(5),
                "check_out_date": _d(8),
                "room_type_name": "Classic Room / Standard Room",
                "payout_total_usd": 540.0,
                "raw_email_subject": "WhatsApp Concierge Direct Quote — Amina Nalule",
                "raw_email_snippet": "Weekend getaway package. Requested twin bed configuration and airport shuttle. [Room: 205]",
                "processing_status": "created",
                "complimentary_airport_pickup": True,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.PRE_DEPARTURE,
            },
            {
                "id": "ota_safari_staging_demo",
                "source_channel": "direct_safari_staging",
                "ota_confirmation_no": "SAF-STG-3301",
                "guest_name": "Hannah Whitcombe",
                "guest_email": "hannah.w@example.com",
                "guest_phone": "+44 7700 900321",
                "check_in_date": _d(7),
                "check_out_date": _d(8),
                "room_type_name": "Junior Lake Suite (Safari Staging)",
                "payout_total_usd": 280.0,
                "raw_email_subject": "VIP Fly-In Safari Staging - Bwindi Gorilla Classic",
                "raw_email_snippet": "Pre-safari staging night; safari circuit invoiced separately by the outfitter. [Room: Suite 1]",
                "processing_status": "confirmed",
                "complimentary_airport_pickup": True,
                "rate_suppressed": True,
                "tour_operator_voucher": "BWT-SAF-3301",
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(
                    billing_mode="tour_package",
                    booker_name="Big Ten Safaris Outfitter",
                    covered_by_booker=["accommodation", "breakfast", "airport_transfer"],
                    rate_suppressed=True,
                    tour_operator_voucher="BWT-SAF-3301",
                ),
                "case_step": SafariJourneyStep.PRE_DEPARTURE,
            },
            {
                "id": "ota_direct-self-pay-901",
                "source_channel": "direct_booking",
                "ota_confirmation_no": "DIRECT-SELF-PAY-901",
                "guest_name": "Claire Nakamya",
                "guest_email": "claire.nakamya@kampala-ventures.ug",
                "guest_phone": "+256 772 884411",
                "check_in_date": _d(4),
                "check_out_date": _d(6),
                "room_type_name": "Classic Lake Suite",
                "payout_total_usd": 440.0,
                "raw_email_subject": "Direct Website Reservation — Claire Nakamya (Self-Pay)",
                "raw_email_snippet": "Direct self-paying leisure suite booking. [Room: 305]",
                "processing_status": "created",
                "complimentary_airport_pickup": True,
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
                "billing": _build_billing_instructions(billing_mode="direct"),
                "case_step": SafariJourneyStep.PRE_DEPARTURE,
            },
        ]

        for b in bookings_def:
            case_id_val = f"stay_{b['ota_confirmation_no'].lower().replace('-', '_')}"
            billing_json = json.dumps(b["billing"])
            existing_b = await session.get(OtaBookingLogORM, b["id"])
            if not existing_b:
                session.add(
                    OtaBookingLogORM(
                        id=b["id"],
                        property_id=prop_id,
                        case_id=case_id_val,
                        source_channel=b["source_channel"],
                        ota_confirmation_no=b["ota_confirmation_no"],
                        guest_name=b["guest_name"],
                        guest_email=b["guest_email"],
                        guest_phone=b["guest_phone"],
                        check_in_date=b["check_in_date"],
                        check_out_date=b["check_out_date"],
                        room_type_name=b["room_type_name"],
                        payout_total_usd=b["payout_total_usd"],
                        raw_email_subject=b["raw_email_subject"],
                        raw_email_snippet=b["raw_email_snippet"],
                        processing_status=b["processing_status"],
                        complimentary_airport_pickup=b["complimentary_airport_pickup"],
                        billing_instructions_json=billing_json,
                        rate_suppressed=b["rate_suppressed"],
                        tour_operator_voucher=b["tour_operator_voucher"],
                        is_non_resident_delegate=b["is_non_resident_delegate"],
                    )
                )
            else:
                if "[Room:" in b.get("raw_email_snippet", "") and "[Room:" not in (existing_b.raw_email_snippet or ""):
                    existing_b.raw_email_snippet = f"{existing_b.raw_email_snippet or ''} {b['raw_email_snippet']}".strip()
                if reset or not existing_b.billing_instructions_json:
                    existing_b.billing_instructions_json = billing_json
                    existing_b.rate_suppressed = b["rate_suppressed"]
                    existing_b.tour_operator_voucher = b["tour_operator_voucher"]
                    existing_b.is_non_resident_delegate = b["is_non_resident_delegate"]
                    existing_b.complimentary_airport_pickup = b["complimentary_airport_pickup"]
                if reset:
                    existing_b.case_id = case_id_val
                    existing_b.source_channel = b["source_channel"]
                    existing_b.guest_name = b["guest_name"]
                    existing_b.guest_email = b["guest_email"]
                    existing_b.guest_phone = b["guest_phone"]
                    existing_b.check_in_date = b["check_in_date"]
                    existing_b.check_out_date = b["check_out_date"]
                    existing_b.room_type_name = b["room_type_name"]
                    existing_b.payout_total_usd = b["payout_total_usd"]
                    existing_b.raw_email_subject = b["raw_email_subject"]
                    existing_b.raw_email_snippet = b["raw_email_snippet"]
                    existing_b.processing_status = b["processing_status"]
                    existing_b.guest_id_type = None
                    existing_b.guest_id_masked = None

            await _upsert_seeded_case(
                session,
                case_id=case_id_val,
                company_id=company_id,
                property_id=prop_id,
                property_name=prop.name,
                guest_name=b["guest_name"],
                guest_email=b["guest_email"],
                guest_phone=b["guest_phone"],
                room_type_name=b["room_type_name"],
                price_usd=b["payout_total_usd"],
                target_step=b["case_step"],
                notes=b["raw_email_snippet"],
                now=now,
                reset=reset,
            )

        # 6. Live Multi-Tier Approval Requests (Diverse concessions: discounts, upgrades, meals, shuttles, late checkout, equipment)
        approvals_to_seed = [
            # Tier 2: CRITICAL GM Sign-Off (Mr Kash) — High-Value Group Block & Discount
            {
                "id": "appr_khotels_live_kash_01",
                "case_id": "stay_usaid_conf_2026",
                "case_kind": "hotel_stay",
                "request_type": "group_block",
                "current_tier": 2,
                "requested_by": "AI Concierge",
                "current_assignee_role": "General Manager",
                "current_assignee_name": "Mr Kash",
                "current_assignee_email": "kash@khotels.ug",
                "guest_name": "Dr. Evelyn Mugabe (USAID Delegation)",
                "requested_terms": "14 Rooms × 4 Nights + Victoria Conference Hall + 25% discount & 30-day post-stay invoice",
                "ai_recommendation": "Counter at 15% discount + complimentary VIP airport shuttle; reject 30-day credit (mandate 40% non-refundable deposit to lock dates). Secures $4,120 net margin while protecting cash flow.",
                "value_at_risk_usd": 3450.0,
                "status": "pending",
                "offset_created_min": 9,
                "offset_due_min": 6,
            },
            # Tier 1: HIGH Reservations Mgr Sign-Off (Joram) — Room Upgrade Concession
            {
                "id": "appr_khotels_live_upgrade_01",
                "case_id": "stay_wld_uk_8821",
                "case_kind": "hotel_stay",
                "request_type": "room_upgrade",
                "current_tier": 1,
                "requested_by": "AI Concierge",
                "current_assignee_role": "Reservations Manager",
                "current_assignee_name": "Joram Alvin Senyonga",
                "current_assignee_email": "joram@khotels.ug",
                "guest_name": "Marcus Sterling (Wilderness Safaris UK)",
                "requested_terms": "Room Upgrade: Tour leader upgrade from Deluxe Double to Executive Lake Suite for 3 nights (saving $180 total).",
                "ai_recommendation": "Grant tour leader Executive Suite upgrade from allotment buffer (zero marginal cost); hold group rate firm at standard contract rate. Preserves agency relationship.",
                "value_at_risk_usd": 180.0,
                "status": "pending",
                "offset_created_min": 4,
                "offset_due_min": 11,
            },
            # Tier 1: HIGH Reservations Mgr Sign-Off (Joram) — Complimentary Meals / F&B Concession
            {
                "id": "appr_khotels_live_meals_01",
                "case_id": "stay_exp_9381023",
                "case_kind": "hotel_stay",
                "request_type": "complimentary_meal",
                "current_tier": 1,
                "requested_by": "AI Concierge",
                "current_assignee_role": "Reservations Manager",
                "current_assignee_name": "Joram Alvin Senyonga",
                "current_assignee_email": "joram@khotels.ug",
                "guest_name": "Sarah Jenkins (Safari Adventures UK)",
                "requested_terms": "Complimentary F&B: Lakeside BBQ Dinner Buffet for family of 4 on arrival night + daily breakfast waiver.",
                "ai_recommendation": "Approve arrival dinner buffet voucher ($140 value, actual food cost $39.20). Preserves full room rate margin while securing high-intent UK family stay.",
                "value_at_risk_usd": 140.0,
                "status": "pending",
                "offset_created_min": 5,
                "offset_due_min": 10,
            },
            # Tier 1: HIGH Reservations Mgr Sign-Off (Joram) — Logistics / Airport Shuttle Concession
            {
                "id": "appr_khotels_live_transport_01",
                "case_id": "stay_bk_84920193",
                "case_kind": "hotel_stay",
                "request_type": "complimentary_transport",
                "current_tier": 1,
                "requested_by": "AI Concierge",
                "current_assignee_role": "Reservations Manager",
                "current_assignee_name": "Joram Alvin Senyonga",
                "current_assignee_email": "joram@khotels.ug",
                "guest_name": "Dr. Aris Thorne (UN Health Mission)",
                "requested_terms": "Airport Logistics: Complimentary VIP Entebbe International Airport roundtrip chauffeur transfer for 2 senior delegates.",
                "ai_recommendation": "Approve dedicated hotel shuttle van. Marginal vehicle fuel cost is under $15; locks 4-night stay ($720 total) and corporate account preference.",
                "value_at_risk_usd": 80.0,
                "status": "pending",
                "offset_created_min": 3,
                "offset_due_min": 12,
            },
            # Tier 0: ROUTINE Front Desk / Exception (Alice) — Late Checkout Concession
            {
                "id": "appr_khotels_live_alice_01",
                "case_id": "stay_wlk_7701",
                "case_kind": "hotel_stay",
                "request_type": "late_checkout",
                "current_tier": 0,
                "requested_by": "AI Concierge",
                "current_assignee_role": "Front Office Reception",
                "current_assignee_name": "Alice Namubiru",
                "current_assignee_email": "alice@khotels.ug",
                "guest_name": "Col. Patrick Obbo (WLK-7701)",
                "requested_terms": "Late Checkout: 4-hour late checkout extension until 15:00 due to afternoon flight departure.",
                "ai_recommendation": "Auto-approve complimentary late checkout until 15:00. Room 112 is not assigned for incoming check-in until 17:30. Zero displacement cost, high loyalty impact.",
                "value_at_risk_usd": 45.0,
                "status": "pending",
                "offset_created_min": 2,
                "offset_due_min": 13,
            },
            # Tier 2: CRITICAL GM Sign-Off (Mr Kash) — Conference AV Equipment Waiver
            {
                "id": "appr_khotels_live_equipment_01",
                "case_id": "stay_usaid_conf_2026",
                "case_kind": "hotel_stay",
                "request_type": "equipment_waiver",
                "current_tier": 2,
                "requested_by": "AI Concierge",
                "current_assignee_role": "General Manager",
                "current_assignee_name": "Mr Kash",
                "current_assignee_email": "kash@khotels.ug",
                "guest_name": "Hon. Beatrice Kigozi (Ministry of Health)",
                "requested_terms": "Conference Tech Waiver: Full fee waiver for Victoria Conference Hall 4K laser projector, wireless microphones, and sound technician package.",
                "ai_recommendation": "GM Approval Required: Approve equipment fee waiver conditional on meeting minimum catering spend of $1,500. Equipment is owned in-house with zero external rental fee.",
                "value_at_risk_usd": 350.0,
                "status": "pending",
                "offset_created_min": 7,
                "offset_due_min": 8,
            },
        ]

        now = _utcnow()
        for appr_data in approvals_to_seed:
            existing_appr = await session.get(ApprovalRequestORM, appr_data["id"])
            if not existing_appr:
                session.add(
                    ApprovalRequestORM(
                        id=appr_data["id"],
                        property_id=prop_id,
                        case_id=appr_data["case_id"],
                        case_kind=appr_data["case_kind"],
                        request_type=appr_data["request_type"],
                        current_tier=appr_data["current_tier"],
                        requested_by=appr_data["requested_by"],
                        current_assignee_role=appr_data["current_assignee_role"],
                        current_assignee_name=appr_data["current_assignee_name"],
                        current_assignee_email=appr_data["current_assignee_email"],
                        guest_name=appr_data["guest_name"],
                        requested_terms=appr_data["requested_terms"],
                        ai_recommendation=appr_data["ai_recommendation"],
                        value_at_risk_usd=appr_data["value_at_risk_usd"],
                        status=appr_data["status"],
                        created_at=now - timedelta(minutes=appr_data["offset_created_min"]),
                        due_at=now + timedelta(minutes=appr_data["offset_due_min"]),
                    )
                )
            elif reset:
                # Idempotently reset demo approval back to pending state for continuous testing without creating duplicates
                existing_appr.case_id = appr_data["case_id"]
                existing_appr.guest_name = appr_data["guest_name"]
                existing_appr.requested_terms = appr_data["requested_terms"]
                existing_appr.ai_recommendation = appr_data["ai_recommendation"]
                existing_appr.status = "pending"
                existing_appr.outcome = None
                existing_appr.resolved_at = None
                existing_appr.resolution_minutes = None
                existing_appr.resolved_by = None
                existing_appr.notes = None
                existing_appr.closure_receipt_sent = False
                existing_appr.created_at = now - timedelta(minutes=appr_data["offset_created_min"])
                existing_appr.due_at = now + timedelta(minutes=appr_data["offset_due_min"])

        # 8. Operational Policies already ensured in section 4B above

        # 9. Seed 3-Layer Abandoned-Booking Intelligence & Nurture/Dormant Win-Back Dossiers
        abandoned_defs = [
            {
                "id": "aband_khotels_01",
                "case_id": "case_who_24night_ota",
                "guest_name": "Dr. Marcus Vance (WHO Regional Consultant)",
                "guest_email": "m.vance@who-afro.org",
                "guest_phone": "+41 79 441 9200",
                "source_channel": "WhatsApp Concierge",
                "room_type_name": "Classic Room / Standard Room (24 Nights)",
                "stay_nights": 24,
                "value_at_risk_usd": 4320.0,
                "drop_off_stage": "deposit_link_unpaid",
                "lifecycle_state": "abandoned",
                "wake_up_date": None,
                "one_tap_poll_sent": True,
                "one_tap_poll_response": "found_cheaper_ota",
                "ai_classified_reason": "found_cheaper_ota",
                "ai_confidence": 0.96,
                "churn_risk_score": 91,
                "lead_priority_score": 90,
                "chat_excerpt": "I have a 24-night assignment in Entebbe (1-25 May). Your direct Classic Room rack rate is $180/night ($4,320), but Booking.com shows £2,118 (~$118/night) with a 10% discount.",
                "winback_offer": "Match OTA rate or offer Tier-2 Corporate Long-Stay Rate ($144/night, 0% OTA commission) + free VIP EBB Airport transfers & daily laundry — nets KHotels +$900 more than Booking.com!",
                "winback_status": "pending",
            },
            {
                "id": "aband_khotels_02",
                "case_id": "case_eadb_summit",
                "guest_name": "East African Development Bank (12 Rooms + Victoria Hall)",
                "guest_email": "events@eadb.org",
                "guest_phone": "+256 772 510900",
                "source_channel": "Corporate Email",
                "room_type_name": "8x Classic Room + 4x Suites + Victoria Hall",
                "stay_nights": 3,
                "value_at_risk_usd": 8160.0,
                "drop_off_stage": "negotiation_stalled",
                "lifecycle_state": "abandoned",
                "wake_up_date": None,
                "one_tap_poll_sent": True,
                "one_tap_poll_response": None,
                "ai_classified_reason": "slow_reply",
                "ai_confidence": 0.93,
                "churn_risk_score": 79,
                "lead_priority_score": 88,
                "chat_excerpt": "We need a combined quote for 12 rooms (including all 4 suites) plus Victoria Conference Hall AV and halal/vegan buffet before our 4pm procurement meeting.",
                "winback_offer": "Dispatch decomposed 4-segment Dossier + waive Victoria Hall $350 AV fee on $1,500 catering spend + 1-Tap 30% Stanbic EFT deposit invoice.",
                "winback_status": "pending",
            },
            {
                "id": "aband_khotels_03",
                "case_id": "case_nadia_lake_suite",
                "guest_name": "Nadia Kaggwa (Diaspora Lake Victoria Retreat)",
                "guest_email": "nadia.kaggwa@ukmail.co.uk",
                "guest_phone": "+44 7700 900412",
                "source_channel": "Website Chat",
                "room_type_name": "Junior Lake Suite (2 People @ $205/night)",
                "stay_nights": 4,
                "value_at_risk_usd": 820.0,
                "drop_off_stage": "deposit_link_unpaid",
                "lifecycle_state": "nurture",
                "wake_up_date": None,
                "one_tap_poll_sent": True,
                "one_tap_poll_response": "payment_friction",
                "ai_classified_reason": "payment_friction",
                "ai_confidence": 0.94,
                "churn_risk_score": 64,
                "lead_priority_score": 76,
                "chat_excerpt": "We love the Junior Lake Suite ($205/night for 2 people), but my UK card triggered a 3DS block on the web link. Can my brother pay via MTN Mobile Money in Kampala?",
                "winback_offer": "Send 1-Tap MTN MoMo Merchant Code (619420) for 30% deposit ($246) + complimentary 15-min welcome foot massage & herbal steam access.",
                "winback_status": "pending",
            },
            {
                "id": "aband_khotels_04",
                "case_id": "case_nordic_birding",
                "guest_name": "Nordic Shoebill & Mabamba Swamp Tour Group",
                "guest_email": "bookings@nordicsafaris.se",
                "guest_phone": "+46 70 123 4567",
                "source_channel": "Tour Operator Portal",
                "room_type_name": "6x Classic Room (Twin Setup @ $180/night)",
                "stay_nights": 3,
                "value_at_risk_usd": 3240.0,
                "drop_off_stage": "quote_opened",
                "lifecycle_state": "dormant",
                "wake_up_date": (now + timedelta(days=21)).strftime("%Y-%m-%d"),
                "one_tap_poll_sent": True,
                "one_tap_poll_response": "trip_postponed",
                "ai_classified_reason": "trip_postponed",
                "ai_confidence": 0.91,
                "churn_risk_score": 38,
                "lead_priority_score": 68,
                "chat_excerpt": "Our charter group postponed the Uganda birding departure by 3 weeks. Please hold our twin room quote and check back with us next month.",
                "winback_offer": "DORMANT timer registered (`dormant_wakeup`): auto-wakes in 21 days with locked $180 Classic Twin rate + early 05:30 packed breakfast for Mabamba Swamp.",
                "winback_status": "dormant_scheduled",
            },
        ]

        for ab in abandoned_defs:
            existing_ab = await session.get(AbandonedBookingInsightORM, ab["id"])
            score_info = compute_lead_priority_score(
                message=ab["chat_excerpt"],
                has_exact_dates=True,
                has_party_size=True,
                named_room_or_package=True,
                asked_price_or_availability=True,
                opened_quote_or_pay_link=(ab["drop_off_stage"] == "deposit_link_unpaid"),
                is_high_value_group_or_longstay=(ab["value_at_risk_usd"] >= 1000),
            )
            if not existing_ab:
                session.add(
                    AbandonedBookingInsightORM(
                        id=ab["id"],
                        property_id=prop_id,
                        case_id=ab["case_id"],
                        guest_name=ab["guest_name"],
                        guest_email=ab["guest_email"],
                        guest_phone=ab["guest_phone"],
                        source_channel=ab["source_channel"],
                        room_type_name=ab["room_type_name"],
                        stay_nights=ab["stay_nights"],
                        value_at_risk_usd=ab["value_at_risk_usd"],
                        drop_off_stage=ab["drop_off_stage"],
                        lifecycle_state=ab["lifecycle_state"],
                        wake_up_date=ab["wake_up_date"],
                        one_tap_poll_sent=ab["one_tap_poll_sent"],
                        one_tap_poll_response=ab["one_tap_poll_response"],
                        ai_classified_reason=ab["ai_classified_reason"],
                        ai_confidence=ab["ai_confidence"],
                        churn_risk_score=ab["churn_risk_score"],
                        lead_priority_score=ab["lead_priority_score"],
                        lead_score_breakdown_json=json.dumps(score_info["breakdown"]),
                        chat_excerpt=ab["chat_excerpt"],
                        winback_offer=ab["winback_offer"],
                        winback_status=ab["winback_status"],
                    )
                )
            elif reset:
                existing_ab.lifecycle_state = ab["lifecycle_state"]
                existing_ab.winback_status = ab["winback_status"]
                existing_ab.one_tap_poll_response = ab["one_tap_poll_response"]
                existing_ab.wake_up_date = ab["wake_up_date"]
                existing_ab.winback_offer = ab["winback_offer"]
                existing_ab.lead_score_breakdown_json = json.dumps(score_info["breakdown"])
            elif "559102" in (existing_ab.winback_offer or ""):
                existing_ab.winback_offer = ab["winback_offer"]

        # 10. Seed In-House Guest Service Requests & F&B Menu Order SLA Queue (Workshop Flip-Chart Flow)
        service_defs = [
            {
                "id": "srv_khotels_01",
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301 (Classic Lake Suite)",
                "department": "f_and_b",
                "request_title": "Out-of-Season Lobster Thermidor (Special Menu Request)",
                "requested_items": "1x Lobster Thermidor + Chilled White Wine to Room 301 Terrace",
                "item_available": False,
                "alternative_offered": "Jumbo Lake Victoria Prawns & Grilled Nile Perch Platter ($32.00 — Freshly landed today, ready in 15 mins)",
                "amount_usd": 32.0,
                "assigned_staff_name": "Chef Emmanuel",
                "assigned_staff_role": "Executive Kitchen & F&B",
                "status": "alternative_suggested",
                "sla_target_minutes": 10,
                "offset_created_min": 4,
                "offset_due_min": 6,
                "folio_posted": False,
            },
            {
                "id": "srv_khotels_02",
                "stay_ref": "EXP-9381023",
                "guest_name": "Sarah Jenkins",
                "room_number": "104 (Deluxe Double Lake View)",
                "department": "f_and_b",
                "request_title": "Grilled Lake Victoria Tilapia Fillet & Organic Greens",
                "requested_items": "2x Grilled Tilapia Fillet, Organic Vegan Side Salad, Fresh Passion Juice",
                "item_available": True,
                "alternative_offered": None,
                "amount_usd": 44.0,
                "assigned_staff_name": "Chef Emmanuel",
                "assigned_staff_role": "Executive Kitchen & F&B",
                "status": "pending",
                "sla_target_minutes": 10,
                "offset_created_min": 3,
                "offset_due_min": 7,
                "folio_posted": False,
            },
            {
                "id": "srv_khotels_03",
                "stay_ref": "USAID-CONF-2026",
                "guest_name": "Dr. Evelyn Mugabe (USAID Health Delegation)",
                "room_number": "104 (Delegation Lead)",
                "department": "housekeeping",
                "request_title": "Twin Bed Separation & Extra Feather Pillows Setup",
                "requested_items": "Convert Classic Room 108 & 109 to Twin Bed setup + extra bathrobes",
                "item_available": True,
                "alternative_offered": None,
                "amount_usd": 0.0,
                "assigned_staff_name": "Grace Nakato",
                "assigned_staff_role": "Executive Housekeeping",
                "status": "acknowledged",
                "sla_target_minutes": 10,
                "offset_created_min": 6,
                "offset_due_min": 4,
                "folio_posted": False,
            },
            {
                "id": "srv_khotels_04",
                "stay_ref": "WLK-7701",
                "guest_name": "Col. Patrick Obbo",
                "room_number": "112 (Junior Lake Suite)",
                "department": "transport",
                "request_title": "VIP Entebbe International Airport (EBB) Chauffeur Transfer",
                "requested_items": "Toyota Prado UBJ 241 pickup at Lobby for EBB departure",
                "item_available": True,
                "alternative_offered": None,
                "amount_usd": 0.0,
                "assigned_staff_name": "Godfrey Mukasa",
                "assigned_staff_role": "Airport Logistics & Transport",
                "status": "served_posted_to_folio",
                "sla_target_minutes": 10,
                "offset_created_min": 18,
                "offset_due_min": -8,
                "folio_posted": True,
            },
        ]

        for sv in service_defs:
            existing_sv = await session.get(GuestServiceRequestORM, sv["id"])
            if not existing_sv:
                session.add(
                    GuestServiceRequestORM(
                        id=sv["id"],
                        property_id=prop_id,
                        stay_ref=sv["stay_ref"],
                        guest_name=sv["guest_name"],
                        room_number=sv["room_number"],
                        department=sv["department"],
                        request_title=sv["request_title"],
                        requested_items=sv["requested_items"],
                        item_available=sv["item_available"],
                        alternative_offered=sv["alternative_offered"],
                        amount_usd=sv["amount_usd"],
                        assigned_staff_name=sv["assigned_staff_name"],
                        assigned_staff_role=sv["assigned_staff_role"],
                        status=sv["status"],
                        sla_target_minutes=sv["sla_target_minutes"],
                        created_at=now - timedelta(minutes=sv["offset_created_min"]),
                        due_at=now + timedelta(minutes=sv["offset_due_min"]),
                        resolution_minutes=4.2 if sv["status"] == "served_posted_to_folio" else None,
                        folio_posted=sv["folio_posted"],
                    )
                )
            elif reset:
                existing_sv.stay_ref = sv["stay_ref"]
                existing_sv.guest_name = sv["guest_name"]
                existing_sv.room_number = sv["room_number"]
                existing_sv.department = sv["department"]
                existing_sv.request_title = sv["request_title"]
                existing_sv.requested_items = sv["requested_items"]
                existing_sv.item_available = sv["item_available"]
                existing_sv.alternative_offered = sv["alternative_offered"]
                existing_sv.amount_usd = sv["amount_usd"]
                existing_sv.assigned_staff_name = sv["assigned_staff_name"]
                existing_sv.assigned_staff_role = sv["assigned_staff_role"]
                existing_sv.status = sv["status"]
                existing_sv.folio_posted = sv["folio_posted"]
                existing_sv.created_at = now - timedelta(minutes=sv["offset_created_min"])
                existing_sv.due_at = now + timedelta(minutes=sv["offset_due_min"])
                existing_sv.resolution_minutes = 4.2 if sv["status"] == "served_posted_to_folio" else None

        # 10B. Seed Initial Two-Way Direct Service Chat Messages (Resident Companion & Staff Specialists)
        chat_seeds = [
            {
                "id": "schat_moreau_01",
                "stay_ref": "BK-9948102",
                "service_request_id": "srv_khotels_01",
                "room_number": "301",
                "guest_name": "Amb. Jean-Luc Moreau",
                "sender_role": "guest",
                "sender_name": "Amb. Jean-Luc Moreau",
                "message_text": "Bonjour Chef, is fresh Lobster Thermidor available tonight on the terrace?",
                "offset_min": 5,
            },
            {
                "id": "schat_moreau_02",
                "stay_ref": "BK-9948102",
                "service_request_id": "srv_khotels_01",
                "room_number": "301",
                "guest_name": "Amb. Jean-Luc Moreau",
                "sender_role": "chef",
                "sender_name": "Chef Emmanuel",
                "message_text": "Bonsoir Ambassador Moreau — lobster is out of season today, but I just received wild Lake Victoria prawns & grilled Nile perch fillet. Ready in 10 minutes with chilled Sauvignon Blanc.",
                "offset_min": 4,
            },
            {
                "id": "schat_usaid_01",
                "stay_ref": "stay_usaid_conf_2026",
                "service_request_id": None,
                "room_number": "104",
                "guest_name": "Dr. Evelyn Mugabe",
                "sender_role": "front_desk",
                "sender_name": "Alice Namubiru",
                "message_text": "Welcome to KHotels Entebbe, Dr. Mugabe. Your USAID Master Folio A covers all accommodation, breakfast & Victoria Hall AV; personal bar/laundry extras stay cleanly isolated on Folio B.",
                "offset_min": 12,
            },
        ]
        for cm in chat_seeds:
            existing_cm = await session.get(HotelServiceChatMessageORM, cm["id"])
            if not existing_cm:
                session.add(
                    HotelServiceChatMessageORM(
                        id=cm["id"],
                        property_id=prop_id,
                        stay_ref=cm["stay_ref"],
                        service_request_id=cm["service_request_id"],
                        room_number=cm["room_number"],
                        guest_name=cm["guest_name"],
                        sender_role=cm["sender_role"],
                        sender_name=cm["sender_name"],
                        message_text=cm["message_text"],
                        created_at=now - timedelta(minutes=cm["offset_min"]),
                    )
                )
            elif reset:
                existing_cm.stay_ref = cm["stay_ref"]
                existing_cm.service_request_id = cm["service_request_id"]
                existing_cm.room_number = cm["room_number"]
                existing_cm.guest_name = cm["guest_name"]
                existing_cm.sender_role = cm["sender_role"]
                existing_cm.sender_name = cm["sender_name"]
                existing_cm.message_text = cm["message_text"]
                existing_cm.guest_rating = None
                existing_cm.created_at = now - timedelta(minutes=cm["offset_min"])

        # 11. Seed Initial Jev Decision Coprocessor Audit Logs
        jev_seed_logs = [
            {
                "id": "jev_seed_01",
                "case_id": "stay_redcross_2026",
                "primitive": "Choice",
                "task_area": "coordinator_routing",
                "input_snippet": "Red Cross East Africa requesting 25% discount on 12 Classic Rooms + Victoria Conference Hall for 4 nights",
                "decision_label": "authority_negotiation",
                "score_value": 94.0,
                "confidence": 0.97,
                "latency_ms": 112.4,
                "mode": "active",
                "fallback_triggered": False,
                "fallback_reason": None,
                "jev_input_tokens": 410,
                "gemini_tokens_saved": 1620,
                "estimated_savings_usd": 0.000469,
            },
            {
                "id": "jev_seed_02",
                "case_id": "case_who_24night_ota",
                "primitive": "Score",
                "task_area": "lead_priority_score",
                "input_snippet": "24-night stay in Classic Room (1-25 May) comparing $180 direct rack vs Booking.com £2,118 rate",
                "decision_label": "HOT_LEAD_90",
                "score_value": 90.0,
                "confidence": 0.95,
                "latency_ms": 104.8,
                "mode": "active",
                "fallback_triggered": False,
                "fallback_reason": None,
                "jev_input_tokens": 380,
                "gemini_tokens_saved": 1490,
                "estimated_savings_usd": 0.000431,
            },
            {
                "id": "jev_seed_03",
                "case_id": "stay_walkin_902",
                "primitive": "Noul",
                "task_area": "faq_vs_research",
                "input_snippet": "What time is breakfast served and does Classic Suite ($180) include gym and steam room?",
                "decision_label": "NOUL_FALSE_DIRECT_POLICY_FAQ",
                "score_value": None,
                "confidence": 0.96,
                "latency_ms": 89.2,
                "mode": "active",
                "fallback_triggered": False,
                "fallback_reason": None,
                "jev_input_tokens": 290,
                "gemini_tokens_saved": 1850,
                "estimated_savings_usd": 0.000543,
            },
            {
                "id": "jev_seed_04",
                "case_id": "case_ambiguous_09",
                "primitive": "Choice",
                "task_area": "coordinator_routing",
                "input_snippet": "hello?",
                "decision_label": "inspiration_qualifier",
                "score_value": 25.0,
                "confidence": 0.68,
                "latency_ms": 124.0,
                "mode": "active",
                "fallback_triggered": True,
                "fallback_reason": "Confidence 0.68 below threshold 0.82 -> Gemini root_agent fallback",
                "jev_input_tokens": 195,
                "gemini_tokens_saved": 0,
                "estimated_savings_usd": 0.0,
            },
        ]
        for jlog in jev_seed_logs:
            existing_jlog = await session.get(JevDecisionLogORM, jlog["id"])
            if not existing_jlog:
                session.add(
                    JevDecisionLogORM(
                        id=jlog["id"],
                        property_id=prop_id,
                        case_id=jlog["case_id"],
                        primitive=jlog["primitive"],
                        task_area=jlog["task_area"],
                        input_snippet=jlog["input_snippet"],
                        decision_label=jlog["decision_label"],
                        score_value=jlog["score_value"],
                        confidence=jlog["confidence"],
                        latency_ms=jlog["latency_ms"],
                        mode=jlog["mode"],
                        fallback_triggered=jlog["fallback_triggered"],
                        fallback_reason=jlog["fallback_reason"],
                        jev_input_tokens=jlog["jev_input_tokens"],
                        gemini_tokens_saved=jlog["gemini_tokens_saved"],
                        estimated_savings_usd=jlog["estimated_savings_usd"],
                        explanation_json=json.dumps({"seeded": True}),
                    )
                )

        # 12. Seed Real-World Operational Innovations: Flights, Housekeeping, Dual-Folios, Shift Handovers, Bulk MICE
        # 12A. Flight Arrivals (EBB Runway 17/35) & Automated Chauffeur Dispatch
        flight_seeds = [
            {
                "id": "flight_ebb_qr1383",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "flight_number": "QR1383",
                "airline": "Qatar Airways",
                "origin_airport": "DOH",
                "scheduled_offset_min": -35,
                "estimated_offset_min": -20,
                "actual_offset_min": -15,
                "status": "landed",
                "chauffeur": "Godfrey Mukasa",
                "phone": "+256 772 100 241",
                "gate": "EBB Terminal 1 Arrivals",
                "notes": "Touchdown on Runway 17. Chauffeur Godfrey standing by outside Gate 2 with KHotels placard.",
            },
            {
                "id": "flight_ebb_ek729",
                "stay_ref": "EXP-9381023",
                "guest_name": "Sarah Jenkins",
                "flight_number": "EK729",
                "airline": "Emirates",
                "origin_airport": "DXB",
                "scheduled_offset_min": 45,
                "estimated_offset_min": 40,
                "actual_offset_min": None,
                "status": "airborne",
                "chauffeur": "Godfrey Mukasa",
                "phone": "+256 772 100 241",
                "gate": "EBB Terminal 1 Arrivals",
                "notes": "Descending through FL150 over Lake Victoria. Godfrey alerted for terminal staging.",
            },
            {
                "id": "flight_ebb_kl535",
                "stay_ref": "BK-90218734",
                "guest_name": "Elena Rostova",
                "flight_number": "KL535",
                "airline": "KLM Royal Dutch Airlines",
                "origin_airport": "AMS",
                "scheduled_offset_min": 180,
                "estimated_offset_min": 175,
                "actual_offset_min": None,
                "status": "scheduled",
                "chauffeur": "Godfrey Mukasa",
                "phone": "+256 772 100 241",
                "gate": "EBB Terminal 1 Arrivals",
                "notes": "On-time departure from Schiphol. Inbound via Kigali tag.",
            },
            {
                "id": "flight_ebb_sn465",
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "flight_number": "SN465",
                "airline": "Brussels Airlines",
                "origin_airport": "BRU",
                "scheduled_offset_min": 240,
                "estimated_offset_min": 240,
                "actual_offset_min": None,
                "status": "scheduled",
                "chauffeur": "Godfrey Mukasa",
                "phone": "+256 772 100 241",
                "gate": "EBB Terminal 1 Arrivals",
                "notes": "Direct Brussels to Entebbe. Diplomatic VIP welcome staged.",
            },
        ]
        for fs in flight_seeds:
            existing_fl = await session.get(FlightArrivalTrackingORM, fs["id"])
            if not existing_fl:
                session.add(
                    FlightArrivalTrackingORM(
                        id=fs["id"],
                        property_id=prop_id,
                        stay_ref=fs["stay_ref"],
                        guest_name=fs["guest_name"],
                        flight_number=fs["flight_number"],
                        airline=fs["airline"],
                        origin_airport=fs["origin_airport"],
                        scheduled_arrival=now + timedelta(minutes=fs["scheduled_offset_min"]),
                        estimated_arrival=now + timedelta(minutes=fs["estimated_offset_min"]),
                        actual_arrival=(
                            now + timedelta(minutes=fs["actual_offset_min"])
                            if fs["actual_offset_min"] is not None
                            else None
                        ),
                        status=fs["status"],
                        assigned_chauffeur_name=fs["chauffeur"],
                        assigned_chauffeur_phone=fs["phone"],
                        terminal_gate=fs["gate"],
                        notes=fs["notes"],
                    )
                )
            elif reset or existing_fl.stay_ref in ("stay_expedia_001", "stay_booking_002", "stay_walkin_902", "hcase_khotels_sarah_almansoor"):
                existing_fl.stay_ref = fs["stay_ref"]
                existing_fl.guest_name = fs["guest_name"]
                existing_fl.flight_number = fs["flight_number"]
                existing_fl.airline = fs["airline"]
                existing_fl.origin_airport = fs["origin_airport"]
                existing_fl.scheduled_arrival = now + timedelta(minutes=fs["scheduled_offset_min"])
                existing_fl.estimated_arrival = now + timedelta(minutes=fs["estimated_offset_min"])
                existing_fl.actual_arrival = (
                    now + timedelta(minutes=fs["actual_offset_min"])
                    if fs["actual_offset_min"] is not None
                    else None
                )
                existing_fl.status = fs["status"]
                existing_fl.assigned_chauffeur_name = fs["chauffeur"]
                existing_fl.assigned_chauffeur_phone = fs["phone"]
                existing_fl.terminal_gate = fs["gate"]
                existing_fl.notes = fs["notes"]

        # 12C. Dual-Folio Routing: Master Bill vs Personal Incidentals vs Direct Self-Pay vs Tour Rate-Suppressed
        folio_seeds = [
            {
                "id": "folio_chg_01",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "master",
                "department": "accommodation",
                "billing_category": "accommodation",
                "rate_suppressed": False,
                "description": "USAID Delegation Accommodation (14 Rooms x 4 Nights)",
                "amount_usd": 5040.0,
                "amount_ugx": 18900000.0,
                "exchange_rate": 3750.0,
                "payment_status": "billed_to_company",
                "reference": "USAID-PO-2026-904",
                "authorized_by": "Alice Namubiru (Front Desk)",
            },
            {
                "id": "folio_chg_02",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "master",
                "department": "conference",
                "billing_category": "conference_ddr",
                "rate_suppressed": False,
                "description": "Victoria Conference Hall Hire & AV Projector Setup (4 Days)",
                "amount_usd": 1400.0,
                "amount_ugx": 5250000.0,
                "exchange_rate": 3750.0,
                "payment_status": "billed_to_company",
                "reference": "USAID-PO-2026-904",
                "authorized_by": "Alice Namubiru (Front Desk)",
            },
            {
                "id": "folio_chg_03",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "personal",
                "department": "f_and_b",
                "billing_category": "f_and_b_extra",
                "rate_suppressed": False,
                "description": "Terrace Sunset Dinner & South African Pinotage",
                "amount_usd": 45.0,
                "amount_ugx": 168750.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Chef Emmanuel",
            },
            {
                "id": "folio_chg_04",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "personal",
                "department": "mini_bar",
                "billing_category": "incidentals",
                "rate_suppressed": False,
                "description": "Mini-Bar Premium Cashews & Sparkling Water",
                "amount_usd": 28.0,
                "amount_ugx": 105000.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Grace Nakato (Housekeeping)",
            },
            {
                "id": "folio_chg_05",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "personal",
                "department": "laundry",
                "billing_category": "laundry",
                "rate_suppressed": False,
                "description": "Express Laundry Pressing (2 Suits)",
                "amount_usd": 18.0,
                "amount_ugx": 67500.0,
                "exchange_rate": 3750.0,
                "payment_status": "paid_momo",
                "reference": "MTN-MOMO-882194",
                "authorized_by": "Alice Namubiru",
            },
            {
                "id": "folio_chg_direct_01",
                "stay_ref": "DIRECT-SELF-PAY-901",
                "guest_name": "Claire Nakamya",
                "room_number": "305",
                "folio_type": "personal",
                "department": "accommodation",
                "billing_category": "accommodation",
                "rate_suppressed": False,
                "description": "Classic Lake Suite (2 Nights Direct Leisure Booking)",
                "amount_usd": 440.0,
                "amount_ugx": 1650000.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Alice Namubiru (Front Desk)",
            },
            {
                "id": "folio_chg_direct_02",
                "stay_ref": "DIRECT-SELF-PAY-901",
                "guest_name": "Claire Nakamya",
                "room_number": "305",
                "folio_type": "personal",
                "department": "f_and_b",
                "billing_category": "f_and_b_extra",
                "rate_suppressed": False,
                "description": "Lakeview Breakfast & Fresh Passion Fruit Pressing",
                "amount_usd": 35.0,
                "amount_ugx": 131250.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Chef Emmanuel",
            },
            {
                "id": "folio_chg_tour_01",
                "stay_ref": "WLD-UK-8821",
                "guest_name": "Marcus Sterling (Wilderness Safaris UK)",
                "room_number": "206",
                "folio_type": "master",
                "department": "accommodation",
                "billing_category": "accommodation",
                "rate_suppressed": True,
                "description": "Wilderness Safaris UK Series Group Block (6 Deluxe Rooms x 3 Nights)",
                "amount_usd": 2160.0,
                "amount_ugx": 8100000.0,
                "exchange_rate": 3750.0,
                "payment_status": "billed_to_company",
                "reference": "WLD-VOUCH-8821",
                "authorized_by": "Joram Alvin Senyonga",
            },
            {
                "id": "folio_chg_tour_02",
                "stay_ref": "WLD-UK-8821",
                "guest_name": "Marcus Sterling (Wilderness Safaris UK)",
                "room_number": "206",
                "folio_type": "personal",
                "department": "f_and_b",
                "billing_category": "beverage_alcohol",
                "rate_suppressed": False,
                "description": "Sunset Poolside Cocktails & Tilapia Brochettes",
                "amount_usd": 34.0,
                "amount_ugx": 127500.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Chef Emmanuel",
            },
            {
                "id": "folio_chg_moreau_01",
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301",
                "folio_type": "personal",
                "department": "f_and_b",
                "billing_category": "f_and_b_extra",
                "rate_suppressed": False,
                "description": "Private Balcony Nile Perch Dinner & Espresso Service",
                "amount_usd": 38.0,
                "amount_ugx": 142500.0,
                "exchange_rate": 3750.0,
                "payment_status": "pending",
                "reference": None,
                "authorized_by": "Chef Emmanuel",
            },
        ]
        for fc in folio_seeds:
            existing_fc = await session.get(FolioChargeRecordORM, fc["id"])
            if not existing_fc:
                session.add(
                    FolioChargeRecordORM(
                        id=fc["id"],
                        property_id=prop_id,
                        stay_ref=fc["stay_ref"],
                        guest_name=fc["guest_name"],
                        room_number=fc["room_number"],
                        folio_type=fc["folio_type"],
                        department=fc["department"],
                        billing_category=fc["billing_category"],
                        rate_suppressed=fc["rate_suppressed"],
                        description=fc["description"],
                        amount_usd=fc["amount_usd"],
                        amount_ugx=fc["amount_ugx"],
                        exchange_rate=fc["exchange_rate"],
                        payment_status=fc["payment_status"],
                        payment_reference=fc["reference"],
                        authorized_by=fc["authorized_by"],
                        posted_at=now - timedelta(hours=1),
                    )
                )
            elif reset:
                existing_fc.stay_ref = fc["stay_ref"]
                existing_fc.guest_name = fc["guest_name"]
                existing_fc.room_number = fc["room_number"]
                existing_fc.folio_type = fc["folio_type"]
                existing_fc.department = fc["department"]
                existing_fc.billing_category = fc["billing_category"]
                existing_fc.rate_suppressed = fc["rate_suppressed"]
                existing_fc.description = fc["description"]
                existing_fc.amount_usd = fc["amount_usd"]
                existing_fc.amount_ugx = fc["amount_ugx"]
                existing_fc.exchange_rate = fc["exchange_rate"]
                existing_fc.payment_status = fc["payment_status"]
                existing_fc.payment_reference = fc["reference"]
                existing_fc.authorized_by = fc["authorized_by"]
                existing_fc.posted_at = now - timedelta(hours=1)
            elif not existing_fc.billing_category:
                existing_fc.billing_category = fc["billing_category"]
                existing_fc.rate_suppressed = fc["rate_suppressed"]

        # 12D. Shift Handover Briefing & Float Reconciliation Log
        shift_seeds = [
            {
                "id": "shift_handover_01",
                "shift_period": "morning",
                "shift_date": now.strftime("%Y-%m-%d"),
                "outgoing_staff": "Alice Namubiru",
                "outgoing_role": "Front Office Supervisor",
                "incoming_staff": "Timothy Kato",
                "incoming_role": "Senior Receptionist",
                "opening_float_usd": 500.0,
                "opening_float_ugx": 1875000.0,
                "cash_collected_usd": 360.0,
                "cash_collected_ugx": 750000.0,
                "momo_collected_ugx": 1125000.0,
                "closing_float_usd": 860.0,
                "closing_float_ugx": 2625000.0,
                "float_variance_usd": 0.0,
                "open_slas": 0,
                "pending_arrivals": 3,
                "audit_status": "closed_verified",
                "notes": "Morning shift balanced perfectly. USAID conference delegate rooms pre-keyed. Godfrey Mukasa completed 2 morning airport runs.",
                "is_signed": True,
                "signed_at": now - timedelta(hours=4),
            },
            {
                "id": "shift_handover_02",
                "shift_period": "afternoon",
                "shift_date": now.strftime("%Y-%m-%d"),
                "outgoing_staff": "Timothy Kato",
                "outgoing_role": "Senior Receptionist",
                "incoming_staff": "Night Auditor",
                "incoming_role": "Night Auditor",
                "opening_float_usd": 860.0,
                "opening_float_ugx": 2625000.0,
                "cash_collected_usd": 120.0,
                "cash_collected_ugx": 340000.0,
                "momo_collected_ugx": 680000.0,
                "closing_float_usd": 980.0,
                "closing_float_ugx": 2965000.0,
                "float_variance_usd": 0.0,
                "open_slas": 2,
                "pending_arrivals": 4,
                "audit_status": "open_late_close",
                "notes": "QR1383 landed early. Chauffeur en route with Dr. Evelyn Mugabe. Priority room turnaround in progress. Night Audit to remain open until 04:00 EAT cutoff.",
                "is_signed": False,
                "signed_at": None,
            },
        ]
        for sh in shift_seeds:
            existing_sh = await session.get(ShiftHandoverLogORM, sh["id"])
            if not existing_sh:
                session.add(
                    ShiftHandoverLogORM(
                        id=sh["id"],
                        property_id=prop_id,
                        shift_period=sh["shift_period"],
                        shift_date=sh["shift_date"],
                        outgoing_staff_name=sh["outgoing_staff"],
                        outgoing_staff_role=sh["outgoing_role"],
                        incoming_staff_name=sh["incoming_staff"],
                        incoming_staff_role=sh["incoming_role"],
                        opening_float_usd=sh["opening_float_usd"],
                        opening_float_ugx=sh["opening_float_ugx"],
                        cash_collected_usd=sh["cash_collected_usd"],
                        cash_collected_ugx=sh["cash_collected_ugx"],
                        momo_collected_ugx=sh["momo_collected_ugx"],
                        closing_float_usd=sh["closing_float_usd"],
                        closing_float_ugx=sh["closing_float_ugx"],
                        float_variance_usd=sh["float_variance_usd"],
                        open_slas_count=sh["open_slas"],
                        pending_arrivals_count=sh["pending_arrivals"],
                        night_audit_status=sh["audit_status"],
                        handover_notes=sh["notes"],
                        is_signed=sh["is_signed"],
                        signed_at=sh["signed_at"],
                    )
                )
            elif reset:
                existing_sh.shift_date = sh["shift_date"]
                existing_sh.opening_float_usd = sh["opening_float_usd"]
                existing_sh.opening_float_ugx = sh["opening_float_ugx"]
                existing_sh.cash_collected_usd = sh["cash_collected_usd"]
                existing_sh.cash_collected_ugx = sh["cash_collected_ugx"]
                existing_sh.momo_collected_ugx = sh["momo_collected_ugx"]
                existing_sh.closing_float_usd = sh["closing_float_usd"]
                existing_sh.closing_float_ugx = sh["closing_float_ugx"]
                existing_sh.float_variance_usd = sh["float_variance_usd"]
                existing_sh.open_slas_count = sh["open_slas"]
                existing_sh.pending_arrivals_count = sh["pending_arrivals"]
                existing_sh.night_audit_status = sh["audit_status"]
                existing_sh.handover_notes = sh["notes"]
                existing_sh.is_signed = sh["is_signed"]
                existing_sh.signed_at = sh["signed_at"]

        # 12E. Bulk Rooming List Ingest Log
        bulk_seed = {
            "id": "bulk_ingest_01",
            "group_name": "USAID Health Leadership Summit 2026",
            "organization": "USAID East Africa",
            "total_delegates": 14,
            "total_rooms_allocated": 14,
            "master_folio_ref": "FOLIO-USAID-2026",
            "delegates_json": json.dumps([
                {"name": "Dr. Evelyn Mugabe", "room": "104", "role": "Chief of Party", "vip": True},
                {"name": "David Ochieng", "room": "105", "role": "Finance Director", "vip": False},
                {"name": "Grace Akello", "room": "106", "role": "Logistics Lead", "vip": False},
                {"name": "Robert Kintu", "room": "107", "role": "Regional Officer", "vip": False},
            ]),
            "ingested_by": "Alice Namubiru (Front Desk)",
        }
        existing_bi = await session.get(BulkRoomingIngestORM, bulk_seed["id"])
        if not existing_bi:
            session.add(
                BulkRoomingIngestORM(
                    id=bulk_seed["id"],
                    property_id=prop_id,
                    group_name=bulk_seed["group_name"],
                    organization=bulk_seed["organization"],
                    total_delegates=bulk_seed["total_delegates"],
                    total_rooms_allocated=bulk_seed["total_rooms_allocated"],
                    master_folio_ref=bulk_seed["master_folio_ref"],
                    delegates_json=bulk_seed["delegates_json"],
                    ingested_by=bulk_seed["ingested_by"],
                )
            )

    # 12B. Housekeeping State Machine (KHotels: 52 units; Josire Residence: 8 boutique residence units)
    hk_now = _utcnow()
    all_units: list[dict[str, Any]] = []
    is_khotels_hk = prop_id == "prop_khotels_entebbe"
    if prop_id == "prop_josire_residence":
        all_units = [
            {"room_number": "101", "floor": 1, "room_category": "Bugonga Hill Garden Suite", "bed_configuration": "1 King Bed + Garden Terrace", "amenities_summary": "Bugonga Hill Garden View, Kitchenette, High-Speed WiFi", "status": "ready_for_checkin", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "102", "floor": 1, "room_category": "Bugonga Hill Garden Suite", "bed_configuration": "1 King Bed + Garden Terrace", "amenities_summary": "Bugonga Hill Garden View, Kitchenette, High-Speed WiFi", "status": "supervisor_inspected", "is_priority_rush": False, "rush_reason": "Pre-Arrival Staging: David Ssemogerere (JSR-DIRECT-101)", "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "103", "floor": 1, "room_category": "Lakefront Canopy Villa", "bed_configuration": "1 Emperor King + Plunge Deck", "amenities_summary": "Lake Victoria Panorama, Espresso Bar, Private Veranda", "status": "ready_for_checkin", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "104", "floor": 1, "room_category": "Lakefront Canopy Villa", "bed_configuration": "1 Emperor King + Plunge Deck", "amenities_summary": "Lake Victoria Panorama, Espresso Bar, Private Veranda", "status": "ready_for_checkin", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "105", "floor": 2, "room_category": "Classic Residence Room", "bed_configuration": "1 Queen Bed", "amenities_summary": "Quiet Courtyard View, Desk, Rainfall Shower", "status": "occupied_clean", "is_priority_rush": False, "rush_reason": "In-House Guest: Beatrice Namono (JSR-PAPER-102)", "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "106", "floor": 2, "room_category": "Classic Residence Room", "bed_configuration": "1 Queen Bed", "amenities_summary": "Quiet Courtyard View, Desk, Rainfall Shower", "status": "ready_for_checkin", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "107", "floor": 2, "room_category": "Executive Sanctuary Studio", "bed_configuration": "1 King Bed + Lounge", "amenities_summary": "Dedicated Work Nook, Coffee Bar, Soundproofing", "status": "ready_for_checkin", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": "Josire Front Desk"},
            {"room_number": "108", "floor": 2, "room_category": "Executive Sanctuary Studio", "bed_configuration": "1 King Bed + Lounge", "amenities_summary": "Dedicated Work Nook, Coffee Bar, Soundproofing", "status": "cleaning_in_progress", "is_priority_rush": False, "rush_reason": None, "attendant": "Grace Nakato", "inspector": None},
        ]
    else:
        for fl in range(1, 5):
            cat_info = {
                1: ("Classic Standard Room", "1 Queen Bed", "Garden View, High-Speed WiFi, Mini-Bar, Tea/Coffee"),
                2: ("Deluxe Double Lake View", "1 Queen / 2 Twin Beds", "Lake Balcony, High-Speed WiFi, Mini-Bar, Rain Shower"),
                3: ("Executive Lake Suite", "1 King Bed + Lounge", "Lake Victoria Terrace, Espresso Machine, Plush Bathrobes"),
                4: ("Executive Panorama Suite", "1 King Bed + Salon", "Panoramic Lake View, Private Sundeck, Express Laundry"),
            }[fl]
            cat_name, bed_cfg, amen_sum = cat_info
            for num in range(1, 13):
                room_no = f"{fl}{num:02d}"
                if room_no == "104":
                    all_units.append({
                        "room_number": room_no,
                        "floor": fl,
                        "room_category": cat_name,
                        "bed_configuration": bed_cfg,
                        "amenities_summary": amen_sum,
                        "status": "vacant_dirty",
                        "is_priority_rush": True,
                        "rush_reason": "Priority VIP Turnaround: Flight QR1383",
                        "attendant": "Grace Nakato",
                        "inspector": None,
                    })
                elif room_no == "204":
                    all_units.append({
                        "room_number": room_no,
                        "floor": fl,
                        "room_category": cat_name,
                        "bed_configuration": bed_cfg,
                        "amenities_summary": amen_sum,
                        "status": "cleaning_in_progress",
                        "is_priority_rush": False,
                        "rush_reason": None,
                        "attendant": "Grace Nakato",
                        "inspector": None,
                    })
                elif room_no == "301":
                    all_units.append({
                        "room_number": room_no,
                        "floor": fl,
                        "room_category": cat_name,
                        "bed_configuration": bed_cfg,
                        "amenities_summary": amen_sum,
                        "status": "supervisor_inspected",
                        "is_priority_rush": True,
                        "rush_reason": "Priority Diplomatic Suite Setup: Ready for Inspection",
                        "attendant": "Grace Nakato",
                        "inspector": "Alice Namubiru",
                    })
                elif room_no == "305":
                    all_units.append({
                        "room_number": room_no,
                        "floor": fl,
                        "room_category": cat_name,
                        "bed_configuration": bed_cfg,
                        "amenities_summary": amen_sum,
                        "status": "ready_for_checkin",
                        "is_priority_rush": False,
                        "rush_reason": "Pre-Arrival Staging: Claire Nakamya (DIRECT-SELF-PAY-901)",
                        "attendant": "Grace Nakato",
                        "inspector": "Alice Namubiru",
                    })
                else:
                    all_units.append({
                        "room_number": room_no,
                        "floor": fl,
                        "room_category": cat_name,
                        "bed_configuration": bed_cfg,
                        "amenities_summary": amen_sum,
                        "status": "ready_for_checkin",
                        "is_priority_rush": False,
                        "rush_reason": None,
                        "attendant": "Grace Nakato",
                        "inspector": "Alice Namubiru",
                    })
        for s_idx in range(1, 5):
            suite_no = f"Suite {s_idx}"
            all_units.append({
                "room_number": suite_no,
                "floor": 5,
                "room_category": "Presidential Lake Victoria Suite",
                "bed_configuration": "1 Presidential King & Salon",
                "amenities_summary": "Panoramic Lake Terrace, Eucalyptus Steam Access, Butler Pantry",
                "status": "ready_for_checkin",
                "is_priority_rush": False,
                "rush_reason": None,
                "attendant": "Grace Nakato",
                "inspector": "Alice Namubiru",
            })

    for u in all_units:
        hk_id = f"hk_{prop_id}_{u['room_number'].replace(' ', '_')}"
        existing_hk = await session.get(RoomHousekeepingStatusORM, hk_id)
        if not existing_hk:
            session.add(
                RoomHousekeepingStatusORM(
                    id=hk_id,
                    property_id=prop_id,
                    room_number=u["room_number"],
                    floor=u["floor"],
                    room_category=u["room_category"],
                    bed_configuration=u["bed_configuration"],
                    amenities_summary=u["amenities_summary"],
                    status=u["status"],
                    is_priority_rush=u["is_priority_rush"],
                    rush_reason=u["rush_reason"],
                    assigned_attendant_name=u["attendant"],
                    inspected_by_name=u["inspector"],
                    last_cleaned_at=hk_now - timedelta(hours=2),
                    notes=f"Refreshed for {u['room_category']}",
                )
            )
        elif reset:
            existing_hk.floor = u["floor"]
            existing_hk.room_category = u["room_category"]
            existing_hk.bed_configuration = u["bed_configuration"]
            existing_hk.amenities_summary = u["amenities_summary"]
            existing_hk.status = u["status"]
            existing_hk.is_priority_rush = u["is_priority_rush"]
            existing_hk.rush_reason = u["rush_reason"]
            existing_hk.assigned_attendant_name = u["attendant"]
            existing_hk.inspected_by_name = u["inspector"]
            existing_hk.last_cleaned_at = hk_now - timedelta(hours=2)
            existing_hk.notes = f"Refreshed for {u['room_category']}"
        elif not existing_hk.bed_configuration or not existing_hk.amenities_summary:
            existing_hk.floor = u["floor"]
            existing_hk.bed_configuration = u["bed_configuration"]
            existing_hk.amenities_summary = u["amenities_summary"]

    # 13. Guest Registration Cards (Digital e-Sign + East Africa Paper-Signed Demo Records)
    from app.services.hotel_registration_service import build_registration_policy

    reg_now = _utcnow()
    reg_policy = build_registration_policy(
        property_name=prop.name,
        check_in_time=prop.check_in_time or "14:00",
        check_out_time=prop.check_out_time or "10:00",
        currency=prop.currency or "USD",
    )
    demo_sig_url = _demo_signature_png_data_url(prop_id)

    if prop_id == "prop_josire_residence":
        josire_bookings = [
            {
                "id": "ota_jsr_direct_101",
                "source_channel": "direct_concierge",
                "ota_confirmation_no": "JSR-DIRECT-101",
                "guest_name": "David Ssemogerere",
                "guest_email": "david.ssem@kampala-advisors.ug",
                "guest_phone": "+256 772 345101",
                "check_in_date": reg_now.strftime("%Y-%m-%d"),
                "check_out_date": (reg_now + timedelta(days=3)).strftime("%Y-%m-%d"),
                "room_type_name": "Bugonga Hill Garden Suite",
                "payout_total_usd": 450.0,
                "raw_email_snippet": "Extended business residence stay on Bugonga Hill. [Room: 102]",
                "processing_status": "confirmed",
            },
            {
                "id": "ota_jsr_paper_102",
                "source_channel": "direct_walkin",
                "ota_confirmation_no": "JSR-PAPER-102",
                "guest_name": "Beatrice Namono",
                "guest_email": "b.namono@ea-research.org",
                "guest_phone": "+256 701 445566",
                "check_in_date": reg_now.strftime("%Y-%m-%d"),
                "check_out_date": (reg_now + timedelta(days=2)).strftime("%Y-%m-%d"),
                "room_type_name": "Classic Residence Room",
                "payout_total_usd": 240.0,
                "raw_email_snippet": "Walk-in residence guest; signed printed card at desk. [Room: 105]",
                "processing_status": "checked_in",
            },
        ]
        for jb in josire_bookings:
            ex_jb = await session.get(OtaBookingLogORM, jb["id"])
            if not ex_jb:
                session.add(
                    OtaBookingLogORM(
                        id=jb["id"],
                        property_id=prop_id,
                        case_id=f"stay_{jb['ota_confirmation_no'].lower().replace('-', '_')}",
                        source_channel=jb["source_channel"],
                        ota_confirmation_no=jb["ota_confirmation_no"],
                        guest_name=jb["guest_name"],
                        guest_email=jb["guest_email"],
                        guest_phone=jb["guest_phone"],
                        check_in_date=jb["check_in_date"],
                        check_out_date=jb["check_out_date"],
                        room_type_name=jb["room_type_name"],
                        payout_total_usd=jb["payout_total_usd"],
                        raw_email_subject=f"Josire Residence Stay - {jb['ota_confirmation_no']}",
                        raw_email_snippet=jb["raw_email_snippet"],
                        processing_status=jb["processing_status"],
                        complimentary_airport_pickup=True,
                    )
                )

    reg_cards_seed: list[dict[str, Any]] = []
    if prop_id == "prop_khotels_entebbe":
        reg_cards_seed = [
            {
                "id": "reg_seed_khe_moreau_digital",
                "stay_ref": "BK-9948102",
                "ota_booking_id": "ota_bk_9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "guest_email": "jeanluc.moreau@diplomatie.gouv.fr",
                "guest_phone": "+33 6 12 34 56 78",
                "nationality": "French",
                "id_type": "passport",
                "id_number_masked": "****4821",
                "emergency_contact_name": "Embassy Duty Officer Kampala",
                "emergency_contact_phone": "+256 414 342 120",
                "room_type_name": "Classic Lake Suite",
                "room_number": "301",
                "registration_channel": "front_desk_tablet",
                "status": "signed_digital",
                "signature_data_url": demo_sig_url,
                "paper_form_serial": None,
                "signer_name": "Amb. Jean-Luc Moreau",
                "verified_by_staff_name": "Alice Namubiru",
            },
            {
                "id": "reg_seed_khe_obbo_paper",
                "stay_ref": "WLK-7701",
                "ota_booking_id": "ota_walkin_7701",
                "guest_name": "Col. Patrick Obbo",
                "guest_email": "patrick.obbo@mod-ug.org",
                "guest_phone": "+256 772 112233",
                "nationality": "Ugandan",
                "id_type": "national_id",
                "id_number_masked": "****9012",
                "emergency_contact_name": "Grace Obbo",
                "emergency_contact_phone": "+256 772 991100",
                "room_type_name": "Junior Lake Suite",
                "room_number": "112",
                "registration_channel": "paper_signed",
                "status": "signed_paper",
                "signature_data_url": None,
                "paper_form_serial": "REG-KHE-2026-001",
                "signer_name": "Col. Patrick Obbo",
                "verified_by_staff_name": "Alice Namubiru",
            },
        ]
    elif prop_id == "prop_josire_residence":
        reg_cards_seed = [
            {
                "id": "reg_seed_jsr_paper_102",
                "stay_ref": "JSR-PAPER-102",
                "ota_booking_id": "ota_jsr_paper_102",
                "guest_name": "Beatrice Namono",
                "guest_email": "b.namono@ea-research.org",
                "guest_phone": "+256 701 445566",
                "nationality": "Ugandan",
                "id_type": "national_id",
                "id_number_masked": "****3318",
                "emergency_contact_name": "Samuel Mukasa",
                "emergency_contact_phone": "+256 701 552211",
                "room_type_name": "Classic Residence Room",
                "room_number": "105",
                "registration_channel": "paper_signed",
                "status": "signed_paper",
                "signature_data_url": None,
                "paper_form_serial": "REG-JSR-2026-001",
                "signer_name": "Beatrice Namono",
                "verified_by_staff_name": "Josire Front Desk",
            }
        ]

    for rc_data in reg_cards_seed:
        ex_rc = await session.get(HotelRegistrationCardORM, rc_data["id"])
        if not ex_rc:
            session.add(
                HotelRegistrationCardORM(
                    id=rc_data["id"],
                    property_id=prop_id,
                    stay_ref=rc_data["stay_ref"],
                    ota_booking_id=rc_data["ota_booking_id"],
                    guest_name=rc_data["guest_name"],
                    guest_email=rc_data["guest_email"],
                    guest_phone=rc_data["guest_phone"],
                    nationality=rc_data["nationality"],
                    id_type=rc_data["id_type"],
                    id_number_masked=rc_data["id_number_masked"],
                    id_verified=True,
                    emergency_contact_name=rc_data["emergency_contact_name"],
                    emergency_contact_phone=rc_data["emergency_contact_phone"],
                    room_type_name=rc_data["room_type_name"],
                    room_number=rc_data["room_number"],
                    registration_channel=rc_data["registration_channel"],
                    status=rc_data["status"],
                    policy_version=reg_policy["policy_version"],
                    policy_text_hash=reg_policy["policy_text_hash"],
                    accepted_terms_and_damages=True,
                    accepted_incidentals_policy=True,
                    accepted_house_rules=True,
                    signature_data_url=rc_data["signature_data_url"],
                    paper_form_serial=rc_data["paper_form_serial"],
                    signer_name=rc_data["signer_name"],
                    verified_by_staff_name=rc_data["verified_by_staff_name"],
                    signed_at=reg_now,
                )
            )

    await session.commit()
    if target_prop_id is None:
        await ensure_hotel_seed_data(
            session,
            company_id,
            reset=False,
            target_prop_id="prop_josire_residence",
        )
    return prop
