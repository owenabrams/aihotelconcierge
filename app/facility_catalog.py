# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Bookable facility and package catalogue (MICE venues, wellness passes, safari/curated packages).

Provides admin CRUD (`/api/properties/{id}/facility-packages`), idempotent seed data, and the
carousel merchandising builder shared by the public `/hotel` landing payload. Room carousel
flags live in `RoomTypeORM.seasonal_rates_json["_carousel"]` so no room-table migration is needed.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.hotel_models import HotelFacilityPackageORM, PropertyORM

router = APIRouter()


def _scope() -> Any:
    """Resolve the app-wide session scope lazily so test patches on `fast_api_app.session_scope` apply."""
    from app import fast_api_app

    return fast_api_app.session_scope()

CATEGORIES = ("mice_conference", "wellness_facility", "safari_package", "curated_package")
CAROUSEL_CATEGORY = {
    "mice_conference": "mice",
    "wellness_facility": "wellness",
    "safari_package": "safari",
    "curated_package": "curated",
}
PRICING_UNIT_LABEL = {
    "per_night": "/nt",
    "per_delegate_day": "/delegate",
    "flat_venue_day": "/day",
    "day_pass_non_resident": "/day pass",
    "per_session": "/session",
}

_U = "https://images.unsplash.com/"
_Q = "?auto=format&fit=crop&w=1200&q=80"


def _img(photo: str, caption: str) -> dict[str, str]:
    return {"url": f"{_U}{photo}{_Q}", "caption": caption}


def _kh(path: str, caption: str) -> dict[str, str]:
    return {"url": f"https://khotels.ug/images/{path}", "caption": caption}


def _seed_items(use_unsplash: bool = False) -> list[dict[str, Any]]:
    def _media(kh_path: str, unsplash_id: str, caption: str) -> dict[str, str]:
        return _img(unsplash_id, caption) if use_unsplash else _kh(kh_path, caption)

    return [
        {
            "code": "MICE-08", "name": "Victoria Corporate Conference Package", "short_title": "CONFERENCE & MICE",
            "category": "mice_conference", "category_label": "MICE & GROUP BLOCK", "pricing_basis": "per_delegate_day",
            "price_single_usd": 210, "price_double_usd": 225, "size_m2": 140, "view_type": "Victoria Hall + Executive Rooms",
            "layout": "8+ Classic Rooms + Boardroom", "max_capacity_pax": 60, "allotment_label": "GM Fast-Track Group Block",
            "linked_room_type_id": "room_khotels_dlx", "carousel": (True, 5, False),
            "description": "Turnkey corporate retreat: Classic Room block, Victoria Conference Hall AV setup, executive catering and group airport shuttles.",
            "images": [_media("all-images/conference-hall-841.webp", "photo-1517502884422-41eaead166d4", "Victoria Conference Hall & AV Setup"), _media("all-images/dinning.webp", "photo-1414235077428-338989a2e8c0", "Executive Delegate Catering"), _media("all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp", "photo-1590490360182-c33d57733427", "Delegate Classic Room Block")],
            "components": [("DELEGATE SUITE + VICTORIA HALL AV", "$210 / DEL", "High-Speed Fiber & Projector"), ("EXECUTIVE BANQUET CATERING", "INCLUDED", "AM/PM Tea + Halal/Veg Buffet"), ("GROUP EBB SHUTTLE COORDINATION", "COMP $0", "Dedicated Fleet Dispatch")],
            "hotspots": [(52, 46, "VICTORIA CONFERENCE HALL + FIBER AV"), (32, 66, "EXECUTIVE DELEGATE DINING"), (72, 62, "15-MINUTE GM GROUP CONCESSION TURNAROUND")],
        },
        {
            "code": "ROM-LK", "name": "Lakefront Anniversary & Romance Package", "short_title": "ANNIVERSARY PACKAGE",
            "category": "curated_package", "category_label": "CELEBRATION CURATION", "pricing_basis": "per_night",
            "price_single_usd": 235, "price_double_usd": 245, "size_m2": 42, "view_type": "Lake Sunset Terrace & Suite",
            "layout": "1 King Lake View Bed", "max_capacity_pax": 2, "allotment_label": "Curated by Grace & Chef Emmanuel",
            "linked_room_type_id": "room_khotels_lake_ste", "carousel": (True, 6, False),
            "description": "Celebration stay with floral turndown, private candlelit lakeside dinner, couples wellness ritual and late checkout.",
            "images": [_img("photo-1540541338287-41700207dee6", "Lakeside Sunset Deck"), _img("photo-1578683010236-d716f9a3f461", "Lake Suite Turndown"), _img("photo-1414235077428-338989a2e8c0", "Candlelit Tasting Table")],
            "components": [("LAKE SUITE + FLORAL SETUP", "$200", "Signature Turndown"), ("CANDLELIT LAKESIDE TASTING MENU", "$45", "3-Course Dinner"), ("COUPLES STEAM & 2PM LATE CHECKOUT", "COMP $0", "Direct Celebration Privilege")],
            "hotspots": [(48, 50, "PRIVATE LAKESIDE SUNDECK & CANDLELIT TABLE"), (28, 68, "BOTANICAL ROSE TURNDOWN & SPARKLING TOAST"), (72, 42, "GUARANTEED 2:00 PM LATE CHECKOUT")],
        },
        {
            "code": "HEL-SAF", "name": "VIP Fly-In Safari Staging Package", "short_title": "SAFARI & CHARTER",
            "category": "safari_package", "category_label": "AVIATION & SAFARI GATEWAY", "pricing_basis": "per_night",
            "price_single_usd": 260, "price_double_usd": 280, "size_m2": 48, "view_type": "Junior Lake Suite + EBB Apron Transfer",
            "layout": "1 King Bed + Gear Lockup", "max_capacity_pax": 2, "allotment_label": "Linked to Durable Safari State Machine",
            "linked_room_type_id": "room_khotels_jr_lake", "carousel": (True, 7, False),
            "description": "Pre- and post-safari staging at Entebbe: Junior Lake Suite, secure luggage vault, 05:00 breakfast box and direct transfer to Kajjansi/EBB domestic charters.",
            "images": [_img("photo-1516426122078-c23e76319801", "Fly-In Safari Staging"), _img("photo-1591088398332-8a7791972843", "Junior Lake Suite Sanctuary"), _img("photo-1549399542-7e3f8b79c341", "EBB / Kajjansi Apron Transfer")],
            "components": [("JUNIOR LAKE SUITE + GEAR VAULT", "$205", "Store City Luggage During Safari"), ("05:00 AM SAFARI BREAKFAST & COFFEE", "$35", "Prepared by Chef Emmanuel"), ("EBB / KAJJANSI CHARTER APRON TRANSFER", "$40", "4x4 Dispatch")],
            "hotspots": [(42, 54, "DIRECT KAJJANSI & EBB DOMESTIC CHARTER LINK"), (68, 38, "COMPLIMENTARY LUGGAGE VAULT STORAGE"), (54, 76, "05:00 AM BUSH BREAKFAST BOX")],
        },
        {
            "code": "WEL-CUL", "name": "Culinary & Eucalyptus Wellness Package", "short_title": "WELLNESS & DINING",
            "category": "wellness_facility", "category_label": "HOLISTIC SANCTUARY", "pricing_basis": "per_night",
            "price_single_usd": 220, "price_double_usd": 235, "size_m2": 38, "view_type": "Classic Suite + Spa & Kitchen Table",
            "layout": "1 King Bed", "max_capacity_pax": 2, "allotment_label": "Pure Veg / Halal / Fresh Lake Catch",
            "linked_room_type_id": "room_khotels_ste", "carousel": (True, 8, False),
            "description": "Jet-lag recovery stay: Classic Suite, extended eucalyptus steam, 30-minute reflexology foot ritual and a bespoke tasting table.",
            "images": [_img("photo-1414235077428-338989a2e8c0", "Signature Culinary Table"), _img("photo-1544161515-4ab6ce6db874", "Eucalyptus Steam & Reflexology"), _img("photo-1618773928121-c32242e63f39", "Restorative Suite Sanctuary")],
            "components": [("CLASSIC SUITE JET-LAG SANCTUARY", "$190", "Blackout Drapes & Quiet Wing"), ("CHEF TASTING DINNER", "$45", "Pure Veg / Halal / Perch"), ("EUCALYPTUS STEAM & FOOT RITUAL", "COMP $0", "Full Wellness Pavilion Access")],
            "hotspots": [(50, 56, "PURE VEG / HALAL / NILE PERCH TABLE"), (30, 40, "EUCALYPTUS HERBAL STEAM PAVILION"), (70, 72, "FOOT REFLEXOLOGY RITUAL")],
        },
        {
            "code": "CONF-BALL", "name": "Victoria Grand Ballroom (150 Pax)", "short_title": "GRAND BALLROOM",
            "category": "mice_conference", "category_label": "CONFERENCE VENUE", "pricing_basis": "flat_venue_day",
            "price_single_usd": 650, "price_double_usd": 45, "size_m2": 220, "view_type": "Lakeside Pillarless Hall",
            "layout": "Theater 150 | Banquet 100 | Classroom 80", "max_capacity_pax": 150, "allotment_label": "Flat hall hire $650/day or $45 per delegate full-day",
            "carousel": (False, 20, False),
            "description": "Pillarless 220 m2 ballroom with built-in AV, stage and lake-facing foyer. Flat hall hire or per-delegate day rate.",
            "images": [_media("all-images/equitor-hall-1-k-hotels-entebbe-uganda.webp", "photo-1517502884422-41eaead166d4", "Ballroom Theater Layout"), _media("all-images/conference-hall-841.webp", "photo-1414235077428-338989a2e8c0", "Conference Setup"), _media("all-images/dinning.webp", "photo-1590490360182-c33d57733427", "Banquet & Registration")],
            "components": [("FLAT HALL HIRE", "$650 / DAY", "Stage, AV, Fiber Wi-Fi"), ("PER-DELEGATE FULL-DAY RATE", "$45 / DEL", "Hall + 2 Teas + Lunch"), ("BREAKOUT FOYER", "INCLUDED", "Registration & Exhibition Space")],
            "hotspots": [(50, 40, "BUILT-IN STAGE & AV WALL"), (28, 66, "BANQUET FLOOR"), (74, 60, "LAKE-FACING FOYER")],
        },
        {
            "code": "CONF-EXEC", "name": "Crane Executive Boardroom (20 Pax)", "short_title": "EXECUTIVE BOARDROOM",
            "category": "mice_conference", "category_label": "CONFERENCE VENUE", "pricing_basis": "flat_venue_day",
            "price_single_usd": 250, "price_double_usd": 35, "size_m2": 55, "view_type": "Garden Terrace",
            "layout": "Boardroom 20 | U-Shape 16", "max_capacity_pax": 20, "allotment_label": "Boardroom hire $250/day or $35 per delegate half-day",
            "carousel": (False, 21, False),
            "description": "Private 55 m2 boardroom with video-conferencing, whiteboard wall and terrace break-out.",
            "images": [_media("all-images/meeting-1200.webp", "photo-1517502884422-41eaead166d4", "Executive Boardroom Table"), _media("all-images/dinning.webp", "photo-1414235077428-338989a2e8c0", "Working Lunch"), _img("photo-1540541338287-41700207dee6", "Terrace Break-out")],
            "components": [("BOARDROOM HIRE", "$250 / DAY", "VC Screen & Whiteboard Wall"), ("HALF-DAY DELEGATE RATE", "$35 / DEL", "Room + Tea Service"), ("TERRACE BREAK-OUT", "INCLUDED", "Garden Coffee Station")],
            "hotspots": [(50, 48, "20-SEAT BOARDROOM TABLE"), (30, 36, "VIDEO-CONFERENCING WALL"), (72, 66, "TERRACE BREAK-OUT")],
        },
        {
            "code": "PASS-POOL", "name": "Lakeside Infinity Pool & Sundeck Day Pass", "short_title": "POOL DAY PASS",
            "category": "wellness_facility", "category_label": "DAY PASS", "pricing_basis": "day_pass_non_resident",
            "price_single_usd": 20, "price_double_usd": 20, "resident_rate_usd": 0, "non_resident_rate_usd": 20, "size_m2": 180,
            "view_type": "Lake Victoria Horizon", "layout": "Infinity pool + 24 loungers", "max_capacity_pax": 25, "daily_quota": 25,
            "allotment_label": "Resident guests: included. Non-resident: $20/day, 25 passes daily",
            "carousel": (False, 30, False),
            "description": "Resident guests swim free. Non-resident walk-ins buy a day pass including a sundeck lounger and towel.",
            "images": [_img("photo-1540541338287-41700207dee6", "Lakeside Sundeck"), _media("all-images/lakeview-image.webp", "photo-1544161515-4ab6ce6db874", "Lake Victoria Horizon"), _media("all-images/dinning.webp", "photo-1414235077428-338989a2e8c0", "Poolside Dining")],
            "components": [("RESIDENT ACCESS", "INCLUDED $0", "Every in-house guest"), ("NON-RESIDENT DAY PASS", "$20 / DAY", "Lounger & Towel"), ("DAILY QUOTA", "25 PASSES", "Capacity protected for residents")],
            "hotspots": [(50, 54, "INFINITY POOL"), (28, 70, "SUNDECK LOUNGERS"), (74, 40, "LAKE HORIZON")],
        },
        {
            "code": "PASS-GYM-SPA", "name": "Technogym Fitness, Steam & Foot Ritual Pass", "short_title": "GYM & SPA PASS",
            "category": "wellness_facility", "category_label": "DAY PASS", "pricing_basis": "day_pass_non_resident",
            "price_single_usd": 35, "price_double_usd": 35, "resident_rate_usd": 0, "non_resident_rate_usd": 35, "size_m2": 120,
            "view_type": "Wellness Pavilion", "layout": "Gym + Eucalyptus steam + reflexology", "max_capacity_pax": 15, "daily_quota": 15,
            "allotment_label": "Resident guests: included. Non-resident: $35/day, 15 passes daily",
            "carousel": (False, 31, False),
            "description": "Technogym floor, herbal steam room and 15-minute foot reflexology. Free for residents; day pass for non-residents.",
            "images": [_media("all-images/gym.webp", "photo-1544161515-4ab6ce6db874", "24/7 Modern Fitness Gym"), _media("all-images/steam.webp", "photo-1618773928121-c32242e63f39", "Herbal Eucalyptus Steam"), _media("all-images/massage.webp", "photo-1540541338287-41700207dee6", "15-Min Foot Reflexology")],
            "components": [("RESIDENT ACCESS", "INCLUDED $0", "24/7 gym for in-house guests"), ("NON-RESIDENT DAY PASS", "$35 / DAY", "Gym + Steam + Foot Ritual"), ("DAILY QUOTA", "15 PASSES", "Booked per session slot")],
            "hotspots": [(36, 52, "TECHNOGYM FLOOR"), (68, 40, "EUCALYPTUS STEAM"), (54, 74, "FOOT REFLEXOLOGY")],
        },
    ]


async def ensure_facility_seed(session: Any, prop_id: str) -> None:
    """Idempotently seed the default catalogue for a property (and upgrade legacy placeholder images)."""
    use_unsplash = prop_id == "prop_josire_residence"
    items = _seed_items(use_unsplash=use_unsplash)
    existing_rows = (await session.execute(
        select(HotelFacilityPackageORM).where(HotelFacilityPackageORM.property_id == prop_id)
    )).scalars().all()
    if existing_rows:
        by_code = {it["code"]: it["images"] for it in items}
        dirty = False
        for row in existing_rows:
            if row.code not in by_code or not row.images_json:
                continue
            if (
                "rooftop-k-hotels-entebbe-uganda-12.webp" in row.images_json
                or "rooftop-k-hotels-entebbe-uganda-7.webp" in row.images_json
            ):
                row.images_json = json.dumps(by_code[row.code])
                dirty = True
            elif use_unsplash and "khotels.ug" in row.images_json:
                row.images_json = json.dumps(by_code[row.code])
                dirty = True
            elif not use_unsplash and "images.unsplash.com" in row.images_json:
                if any("khotels.ug" in im["url"] for im in by_code[row.code]):
                    row.images_json = json.dumps(by_code[row.code])
                    dirty = True
        if dirty:
            await session.flush()
        return
    for idx, it in enumerate(items):
        feat, order, spot = it["carousel"]
        linked_rt = it.get("linked_room_type_id")
        if linked_rt and prop_id != "prop_khotels_entebbe":
            linked_rt = f"{prop_id}_{linked_rt}"
        session.add(HotelFacilityPackageORM(
            id=f"fac_{prop_id}_{it['code'].lower()}"[:80], property_id=prop_id, code=it["code"], name=it["name"],
            short_title=it["short_title"], category=it["category"], category_label=it["category_label"],
            pricing_basis=it["pricing_basis"], price_single_usd=float(it["price_single_usd"]),
            price_double_usd=float(it["price_double_usd"]), resident_rate_usd=it.get("resident_rate_usd"),
            non_resident_rate_usd=it.get("non_resident_rate_usd"), size_m2=float(it["size_m2"]),
            view_type=it["view_type"], layout=it["layout"], max_capacity_pax=it.get("max_capacity_pax"),
            daily_quota=it.get("daily_quota"), allotment_label=it["allotment_label"],
            linked_room_type_id=linked_rt,
            description=it["description"], images_json=json.dumps(it["images"]),
            hotspots_json=json.dumps([{"x": x, "y": y, "label": l} for x, y, l in it["hotspots"]]),
            components_json=json.dumps([
                {"num": f"{i + 1:02d}", "title": t, "priceLabel": p, "detail": d} for i, (t, p, d) in enumerate(it["components"])
            ]),
            is_featured_on_carousel=feat, carousel_sort_order=order, is_default_spotlight=spot,
            sort_order=idx, is_active=True,
        ))
    await session.flush()


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def serialize_facility(f: HotelFacilityPackageORM) -> dict[str, Any]:
    return {
        "id": f.id, "property_id": f.property_id, "code": f.code, "name": f.name, "short_title": f.short_title,
        "category": f.category, "category_label": f.category_label, "pricing_basis": f.pricing_basis,
        "price_single_usd": f.price_single_usd, "price_double_usd": f.price_double_usd,
        "resident_rate_usd": f.resident_rate_usd, "non_resident_rate_usd": f.non_resident_rate_usd,
        "size_m2": f.size_m2, "view_type": f.view_type, "layout": f.layout, "max_capacity_pax": f.max_capacity_pax,
        "daily_quota": f.daily_quota, "allotment_label": f.allotment_label,
        "linked_room_type_id": f.linked_room_type_id, "description": f.description,
        "images": _loads(f.images_json, []), "hotspots": _loads(f.hotspots_json, []),
        "components": _loads(f.components_json, []),
        "is_featured_on_carousel": f.is_featured_on_carousel, "carousel_sort_order": f.carousel_sort_order,
        "is_default_spotlight": f.is_default_spotlight, "sort_order": f.sort_order, "is_active": f.is_active,
    }


def room_carousel_meta(seasonal: dict[str, Any] | None, sort_order: int) -> dict[str, Any]:
    """Read room carousel flags (default: featured, ordered by room sort order)."""
    c = (seasonal or {}).get("_carousel") if isinstance(seasonal, dict) else None
    c = c if isinstance(c, dict) else {}
    return {
        "is_featured_on_carousel": bool(c.get("featured", True)),
        "carousel_sort_order": int(c.get("sort", (sort_order or 0) + 1)),
        "is_default_spotlight": bool(c.get("spotlight", False)),
    }


def build_carousel_editions(rooms: list[dict[str, Any]], facilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge admin-featured rooms and facilities into the ordered 3D carousel edition list."""
    entries: list[tuple[int, dict[str, Any]]] = []
    for r in rooms:
        m = r.get("carousel") or {}
        if not m.get("is_featured_on_carousel", True):
            continue
        entries.append((int(m.get("carousel_sort_order", 0)), {
            "kind": "suite", "carouselCategory": "suite", "roomId": r["id"], "code": r["code"], "name": r["name"],
            "shortTitle": (r["name"] or "").upper(), "categoryLabel": "SIGNATURE SUITE", "viewType": r.get("view_type") or "",
            "sizeM2": r.get("size_m2") or 0, "beds": r.get("beds") or "", "priceSingle": r.get("price_single_usd"),
            "priceDouble": r.get("price_double_usd"), "priceUnit": "/nt",
            "allotmentText": f"{r.get('allotment_rooms', 0)} Direct Concierge Room(s) Available",
            "description": r.get("description") or "", "images": r.get("images") or [],
            "components": r.get("components") or [], "hotspots": r.get("hotspots") or [],
            "amenities": r.get("amenities") or [], "spotlight": bool(m.get("is_default_spotlight")),
        }))
    for f in facilities:
        if not f.get("is_featured_on_carousel") or not f.get("is_active", True):
            continue
        entries.append((int(f.get("carousel_sort_order", 100)), {
            "kind": "package", "carouselCategory": CAROUSEL_CATEGORY.get(f["category"], "curated"),
            "facilityId": f["id"], "pricingBasis": f["pricing_basis"],
            "roomId": f.get("linked_room_type_id") or "", "code": f["code"], "name": f["name"],
            "shortTitle": f.get("short_title") or f["name"].upper(), "categoryLabel": f.get("category_label") or "",
            "viewType": f.get("view_type") or "", "sizeM2": f.get("size_m2") or 0, "beds": f.get("layout") or "",
            "priceSingle": f["price_single_usd"], "priceDouble": f["price_double_usd"],
            "priceUnit": PRICING_UNIT_LABEL.get(f["pricing_basis"], "/nt"),
            "residentRate": f.get("resident_rate_usd"), "nonResidentRate": f.get("non_resident_rate_usd"),
            "allotmentText": f.get("allotment_label") or "", "description": f.get("description") or "",
            "images": f.get("images") or [], "components": f.get("components") or [], "hotspots": f.get("hotspots") or [],
            "amenities": [], "spotlight": bool(f.get("is_default_spotlight")),
        }))
    entries.sort(key=lambda e: e[0])
    out = []
    for i, (_, ed) in enumerate(entries):
        ed["idx"] = i
        ed["number"] = f"{i + 1:02d}"
        ed["editorialTitle"] = f"*{i + 1:02d}. {ed['name']}"
        out.append(ed)
    return out


class FacilityPackageBody(BaseModel):
    code: str | None = None
    name: str | None = None
    short_title: str | None = None
    category: str | None = None
    category_label: str | None = None
    pricing_basis: str | None = None
    price_single_usd: float | None = None
    price_double_usd: float | None = None
    resident_rate_usd: float | None = None
    non_resident_rate_usd: float | None = None
    size_m2: float | None = None
    view_type: str | None = None
    layout: str | None = None
    max_capacity_pax: int | None = None
    daily_quota: int | None = None
    allotment_label: str | None = None
    linked_room_type_id: str | None = None
    description: str | None = None
    images: list[dict[str, Any]] | None = None
    hotspots: list[dict[str, Any]] | None = None
    components: list[dict[str, Any]] | None = None
    is_featured_on_carousel: bool | None = None
    carousel_sort_order: int | None = None
    is_default_spotlight: bool | None = None
    sort_order: int | None = None
    is_active: bool | None = None


_SCALARS = (
    "code", "name", "short_title", "category", "category_label", "pricing_basis", "price_single_usd",
    "price_double_usd", "resident_rate_usd", "non_resident_rate_usd", "size_m2", "view_type", "layout",
    "max_capacity_pax", "daily_quota", "allotment_label", "linked_room_type_id", "description",
    "is_featured_on_carousel", "carousel_sort_order", "is_default_spotlight", "sort_order", "is_active",
)


async def _clear_other_spotlights(session: Any, prop_id: str, keep_id: str) -> None:
    rows = (await session.execute(select(HotelFacilityPackageORM).where(
        HotelFacilityPackageORM.property_id == prop_id, HotelFacilityPackageORM.id != keep_id,
        HotelFacilityPackageORM.is_default_spotlight == True))).scalars().all()  # noqa: E712
    for r in rows:
        r.is_default_spotlight = False


def _apply(f: HotelFacilityPackageORM, body: FacilityPackageBody) -> None:
    data = body.model_dump(exclude_unset=True)
    if data.get("category") is not None and data["category"] not in CATEGORIES:
        raise HTTPException(status_code=422, detail=f"category must be one of {CATEGORIES}")
    for k in _SCALARS:
        if k in data and data[k] is not None:
            setattr(f, k, data[k])
    if data.get("images") is not None:
        f.images_json = json.dumps(data["images"])
    if data.get("hotspots") is not None:
        f.hotspots_json = json.dumps(data["hotspots"])
    if data.get("components") is not None:
        f.components_json = json.dumps(data["components"])


@router.get("/api/properties/{property_id}/facility-packages")
async def list_facility_packages(property_id: str, category: str | None = None, include_inactive: bool = False) -> list[dict[str, Any]]:
    """List bookable venues, passes and packages for a property (optionally by category)."""
    async with _scope() as session:
        if not await session.get(PropertyORM, property_id):
            raise HTTPException(status_code=404, detail="Property not found")
        await ensure_facility_seed(session, property_id)
        stmt = select(HotelFacilityPackageORM).where(HotelFacilityPackageORM.property_id == property_id)
        if category and category != "all":
            stmt = stmt.where(HotelFacilityPackageORM.category == category)
        if not include_inactive:
            stmt = stmt.where(HotelFacilityPackageORM.is_active == True)  # noqa: E712
        rows = (await session.execute(stmt.order_by(HotelFacilityPackageORM.sort_order.asc()))).scalars().all()
        await session.commit()
        return [serialize_facility(r) for r in rows]


@router.post("/api/properties/{property_id}/facility-packages")
async def create_facility_package(property_id: str, body: FacilityPackageBody) -> dict[str, Any]:
    """Create a venue, pass or package."""
    if not body.name or not body.code:
        raise HTTPException(status_code=422, detail="name and code are required")
    async with _scope() as session:
        if not await session.get(PropertyORM, property_id):
            raise HTTPException(status_code=404, detail="Property not found")
        await ensure_facility_seed(session, property_id)
        f = HotelFacilityPackageORM(
            id=f"fac_{uuid.uuid4().hex[:12]}", property_id=property_id, code=body.code, name=body.name,
            category="curated_package", pricing_basis="per_night", sort_order=99,
            is_featured_on_carousel=False, carousel_sort_order=100,
        )
        _apply(f, body)
        session.add(f)
        await session.flush()
        if f.is_default_spotlight:
            await _clear_other_spotlights(session, property_id, f.id)
        await session.commit()
        return serialize_facility(f)


@router.put("/api/properties/{property_id}/facility-packages/{item_id}")
async def update_facility_package(property_id: str, item_id: str, body: FacilityPackageBody) -> dict[str, Any]:
    """Update rates, capacity, media and carousel merchandising for an item."""
    async with _scope() as session:
        f = await session.get(HotelFacilityPackageORM, item_id)
        if not f or f.property_id != property_id:
            raise HTTPException(status_code=404, detail="Item not found")
        _apply(f, body)
        if f.is_default_spotlight:
            await _clear_other_spotlights(session, property_id, f.id)
        await session.commit()
        return serialize_facility(f)


@router.delete("/api/properties/{property_id}/facility-packages/{item_id}")
async def delete_facility_package(property_id: str, item_id: str) -> dict[str, Any]:
    """Soft delete (deactivate) an item and remove it from the carousel."""
    async with _scope() as session:
        f = await session.get(HotelFacilityPackageORM, item_id)
        if not f or f.property_id != property_id:
            raise HTTPException(status_code=404, detail="Item not found")
        f.is_active = False
        f.is_featured_on_carousel = False
        await session.commit()
        return {"status": "deleted", "id": item_id}
