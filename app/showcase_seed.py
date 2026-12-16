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
"""Idempotent production showcase Safari cases, artifacts, memoir, & media seeding.

Ensures the 3 flagship client-portal showcase journeys (`SHOWCASE_SAFARI_CASE_IDS`:
IN_TRIP, PRE_DEPARTURE, POST_TRIP) plus the full 8-stage pipeline journeys
(`PIPELINE_FULL_SHOWCASE_IDS`: INQUIRY_RECEIVED -> POST_TRIP) exist cleanly in
the configured database with coherent chronological dates, matched folios,
verified travel document artifacts, live map trail/sightings photos, and
ready Memoir PDF + Zaabu Campfire messages.
"""

from __future__ import annotations

import logging
from datetime import date as _date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.artifacts import ArtifactStorage, get_artifact_storage
from app.adapters.media import MediaStorage, get_media_storage
from app.db import CaseRepository
from app.live_safari import LiveSafariManager, make_proposal_token
from app.settings import get_settings, resolve_public_asset_url
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CampfirePromptORM,
    CaseEvent,
    CaseEventORM,
    ChecklistItem,
    ClientProfile,
    EscalationRecord,
    ExtraChargeRecord,
    ItineraryDaySnapshot,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    SightingPhoto,
    SightingRecord,
    TravelDocumentRecord,
    TripBriefRecord,
    TripPreferences,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Core 3 flagship links preserved for `tests/unit/test_showcase_seed.py` & `/api/public/showcase-links`
SHOWCASE_IN_TRIP_ID = "a69ca2b5583943ad8591446b23c439bf"
SHOWCASE_PRE_DEPARTURE_ID = "pipe_06_predep_noah"
SHOWCASE_POST_TRIP_ID = "case_sofia_bwindi_memoir_2026"

# Extended 5 earlier stages completing all 8 SafariJourneyStep pipeline columns
PIPELINE_INQUIRY_ID = "pipe_01_inquiry_amara"
PIPELINE_QUALIFYING_ID = "pipe_02_qualifying_liam"
PIPELINE_PROPOSAL_ID = "pipe_03_proposal_mei"
PIPELINE_NEGOTIATING_ID = "pipe_04_negotiating_david"
PIPELINE_DEPOSIT_ID = "pipe_05_deposit_hannah"

SHOWCASE_SAFARI_CASE_IDS: tuple[str, ...] = (
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_PRE_DEPARTURE_ID,
    SHOWCASE_POST_TRIP_ID,
)

PIPELINE_FULL_SHOWCASE_IDS: tuple[str, ...] = (
    PIPELINE_INQUIRY_ID,
    PIPELINE_QUALIFYING_ID,
    PIPELINE_PROPOSAL_ID,
    PIPELINE_NEGOTIATING_ID,
    PIPELINE_DEPOSIT_ID,
    SHOWCASE_PRE_DEPARTURE_ID,
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_POST_TRIP_ID,
)

_SHOWCASE_LABELS: dict[str, tuple[str, str]] = {
    PIPELINE_INQUIRY_ID: ("INQUIRY_RECEIVED", "Inquiry Received (Amara Okafor — Serengeti Family Luxury)"),
    PIPELINE_QUALIFYING_ID: ("QUALIFYING", "Qualifying & Matching (Liam & Chloe Henderson — Mara & Bwindi)"),
    PIPELINE_PROPOSAL_ID: ("PROPOSAL_SENT", "Proposal Sent (Mei-Ling Chen — Masai Mara Migration Classic)"),
    PIPELINE_NEGOTIATING_ID: ("NEGOTIATING", "Negotiating Concierge (David & Priya Patel — Serengeti Explorer)"),
    PIPELINE_DEPOSIT_ID: ("DEPOSIT_PAID", "Deposit Paid + Hotel Staging (Hannah Whitcombe — Bwindi Classic)"),
    SHOWCASE_IN_TRIP_ID: ("IN_TRIP", "In-Trip Hub (Elena & Daniel — Uganda Primate Circuit)"),
    SHOWCASE_PRE_DEPARTURE_ID: ("PRE_DEPARTURE", "Pre-Departure Hub (Noah Bergstrom — Bwindi Classic)"),
    SHOWCASE_POST_TRIP_ID: ("POST_TRIP", "Post-Trip Memoir & Favorites (Sofia Rossi — Bwindi Memoir)"),
}

# Search both the container runtime copy (`app/static/client-portal/landing`) and
# the Vite source public directory (`frontend/client-portal/public/landing`).
_REPO_ROOT = Path(__file__).resolve().parent.parent
_LANDING_DIRS: tuple[Path, ...] = (
    _REPO_ROOT / "app" / "static" / "client-portal" / "landing",
    _REPO_ROOT / "frontend" / "client-portal" / "public" / "landing",
)

# Maps sighting `artifact_id` -> curated landing asset filename.
_SIGHTING_ASSET_MAP: dict[str, str] = {
    # Elena & Daniel (IN_TRIP)
    "sighting-f5369d0d-fb47-4414-a519-7d84cc082684": "lodge-mihingo-kopje.webp",
    "sighting-a8b15b02-46b9-477e-b117-6b16befce6e8": "kazinga-hippos.webp",
    "sighting-cac4f010-8ffd-4974-b67e-aef8452f237b": "crater-lake.webp",
    "sighting-9feef5ee-8fd9-4572-b2ab-bd55f3e8c012": "lion-pride.webp",
    "sighting-9af47bfb-0f13-4b06-99e7-ae9f26be467d": "lodge-bwindi-forest-villa.webp",
    "sighting-32cddd84-f0b8-4484-a5e9-4601c45107a8": "gorilla-silverback.webp",
    "sighting-20dab7bc-b5d0-4223-8594-e34126748e21": "lake-bunyonyi.webp",
    # Sofia Rossi (POST_TRIP)
    "sighting-dd7a22bd-b1bb-4ea6-9f60-4f44760c8755": "lodge-mihingo-kopje.webp",
    "sighting-58090fe0-7b65-44ec-978e-ac82f501d56b": "lodge-bwindi-forest-villa.webp",
    "sighting-737754d8-1f82-45da-9f69-9c55481e5992": "gorilla-silverback.webp",
    "sighting-8094729e-70ba-4d4f-b50e-7d38acb0d166": "lake-bunyonyi.webp",
}


def _find_landing_asset(filename: str) -> bytes | None:
    """Return raw bytes for a bundled landing asset if available on disk."""
    for directory in _LANDING_DIRS:
        candidate = directory / filename
        if candidate.is_file():
            return candidate.read_bytes()
    return None


def _asset(path: str) -> str:
    return resolve_public_asset_url(path) or path


def _lodge_mihingo() -> BookingLodgeSnapshot:
    return BookingLodgeSnapshot(
        id="mburo-eagle-nest",
        name="Mihingo Lodge",
        park="Lake Mburo",
        country="Uganda",
        nights=1,
        lat=-0.62,
        lng=30.945,
        hero_image_url=_asset("/client/landing/lodge-mihingo-kopje-800.webp"),
    )


def _lodge_mweya() -> BookingLodgeSnapshot:
    return BookingLodgeSnapshot(
        id="mweya-safari-lodge",
        name="Mweya Safari Lodge",
        park="Queen Elizabeth National Park",
        country="Uganda",
        nights=2,
        lat=-0.25,
        lng=29.92,
        hero_image_url=_asset("/client/landing/kazinga-hippos-800.webp"),
    )


def _lodge_bwindi(nights: int = 2) -> BookingLodgeSnapshot:
    return BookingLodgeSnapshot(
        id="bwindi-gorilla-safari-lodge",
        name="Bwindi Gorilla Safari Lodge",
        park="Bwindi Impenetrable Forest",
        country="Uganda",
        nights=nights,
        lat=-1.033,
        lng=29.68,
        hero_image_url=_asset("/client/landing/lodge-bwindi-forest-villa-800.webp"),
    )


def _lodge_bunyonyi() -> BookingLodgeSnapshot:
    return BookingLodgeSnapshot(
        id="birdnest-resort-bunyonyi",
        name="Birdnest Resort Lake Bunyonyi",
        park="Lake Bunyonyi",
        country="Uganda",
        nights=2,
        lat=-1.285,
        lng=29.985,
        hero_image_url=_asset("/client/landing/lake-bunyonyi-800.webp"),
    )


def _stamp_day_dates(
    itinerary: list[ItineraryDaySnapshot], start_date: _date
) -> list[ItineraryDaySnapshot]:
    return [
        day.model_copy(update={"date": start_date + timedelta(days=max(0, day.day_number - 1))})
        for day in itinerary
    ]


def _primate_luxury_booking(
    proposal_token: str,
    *,
    start_date: _date | None = None,
    created_at: datetime | None = None,
) -> tuple[ProposalRecord, BookingSnapshot]:
    pkg_id = "ug-gorilla-primate-luxury-7d"
    itinerary = [
        ItineraryDaySnapshot(
            day_number=1,
            headline="Entebbe Arrival & Lake Mburo Rock Sanctuary",
            location="Lake Mburo",
            description="Meet your specialist guide at Entebbe, cross the Equator, and settle into Mihingo Lodge above Lake Mburo for a sunset bush walk.",
            meals=["Lunch", "Dinner"],
            lodge=_lodge_mihingo(),
        ),
        ItineraryDaySnapshot(
            day_number=2,
            headline="Kazinga Channel Boat Cruise & Crater Rim",
            location="Queen Elizabeth National Park",
            description="Drive west across Ankole grasslands to Queen Elizabeth NP for a private boat glide past hippos and Nile crocodiles.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_mweya(),
        ),
        ItineraryDaySnapshot(
            day_number=3,
            headline="Bunyaruguru Volcanic Craters & Savannah Track",
            location="Queen Elizabeth National Park",
            description="Dawn explosion-crater drive beneath the distant Rwenzori peaks followed by afternoon lion tracking.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_mweya(),
        ),
        ItineraryDaySnapshot(
            day_number=4,
            headline="Ishasha Tree-Climbing Lions to Bwindi Canopy",
            location="Bwindi Impenetrable Forest",
            description="Search fig-tree limbs in southern Ishasha for resting lions before climbing into the cool mist of Bwindi.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_bwindi(2),
        ),
        ItineraryDaySnapshot(
            day_number=5,
            headline="Mountain Gorilla Trekking in Bwindi",
            location="Bwindi Impenetrable Forest",
            description="Full guided forest trek with UWA rangers to spend one unforgettable hour with a habituated mountain gorilla family.",
            meals=["Breakfast", "Packed Lunch", "Dinner"],
            lodge=_lodge_bwindi(2),
        ),
        ItineraryDaySnapshot(
            day_number=6,
            headline="Bwindi Ridge Trail to Lake Bunyonyi",
            location="Lake Bunyonyi",
            description="Morning Batwa cultural trail above Buhoma followed by scenic highlands descent to terraced Lake Bunyonyi.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_bunyonyi(),
        ),
        ItineraryDaySnapshot(
            day_number=7,
            headline="Dugout Canoe Dawn & Return Flight",
            location="Lake Bunyonyi",
            description="Sunrise canoe paddle across island channels before flight transfer back to Entebbe International Airport.",
            meals=["Breakfast", "Lunch"],
            lodge=_lodge_bunyonyi(),
        ),
    ]
    if start_date is not None:
        itinerary = _stamp_day_dates(itinerary, start_date)
    lodges = [_lodge_mihingo(), _lodge_mweya(), _lodge_bwindi(2), _lodge_bunyonyi()]
    hero = _asset("/client/landing/pkg-uganda-primate-luxury-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id=pkg_id,
        package_name="Uganda Gorilla & Primate Luxury Circuit",
        price_usd=17480.0,
        duration_days=7,
        itinerary=itinerary,
        lodges=lodges,
        hero_image_url=hero,
        pre_departure_checklist_extras=[
            {"key": "gorilla_permit", "label": "UWA Bwindi Gorilla Trekking Permit"},
            {"key": "ea_tourist_visa", "label": "Uganda / East Africa Tourist Visa & Yellow Fever proof"},
        ],
    )
    proposal = ProposalRecord(
        version=1,
        package_id=pkg_id,
        price_usd=17480.0,
        html_artifact_id="proposal-v1-713408af5087563a",
        token=proposal_token,
        created_at=created_at or datetime.now(timezone.utc),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    return proposal, booking


def _bwindi_classic_booking(
    case_id: str,
    proposal_token: str,
    artifact_suffix: str,
    *,
    start_date: _date | None = None,
    created_at: datetime | None = None,
) -> tuple[ProposalRecord, BookingSnapshot]:
    pkg_id = "ug-bwindi-gorilla-classic-5d"
    itinerary = [
        ItineraryDaySnapshot(
            day_number=1,
            headline="Scenic Journey to Lake Mburo National Park",
            location="Lake Mburo National Park",
            description="Depart Entebbe across the Equator with afternoon game viewing near Mihingo kopjes.",
            meals=["Lunch", "Dinner"],
            lodge=_lodge_mihingo(),
        ),
        ItineraryDaySnapshot(
            day_number=2,
            headline="Highland Transfer to Bwindi Impenetrable Forest",
            location="Bwindi Impenetrable Forest",
            description="Travel through Kigezi terraced hillsides to the mist-draped edge of Bwindi.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_bwindi(3),
        ),
        ItineraryDaySnapshot(
            day_number=3,
            headline="Mountain Gorilla Trekking in Bwindi Rainforest",
            location="Bwindi Impenetrable National Park",
            description="Guided morning ranger briefing and forest hike to meet a habituated mountain gorilla family.",
            meals=["Breakfast", "Packed Lunch", "Dinner"],
            lodge=_lodge_bwindi(3),
        ),
        ItineraryDaySnapshot(
            day_number=4,
            headline="Batwa Forest Stewards Cultural Experience",
            location="Bwindi Impenetrable National Park",
            description="Afternoon forest heritage walk led by Batwa elders above Buhoma ridge.",
            meals=["Breakfast", "Lunch", "Dinner"],
            lodge=_lodge_bwindi(3),
        ),
        ItineraryDaySnapshot(
            day_number=5,
            headline="Return Scenic Drive to Entebbe & Departure",
            location="Entebbe, Uganda",
            description="Morning highland transfer and regional flight connection to Entebbe.",
            meals=["Breakfast", "Lunch"],
            lodge=None,
        ),
    ]
    if start_date is not None:
        itinerary = _stamp_day_dates(itinerary, start_date)
    lodges = [_lodge_mihingo(), _lodge_bwindi(3)]
    hero = _asset("/client/landing/pkg-bwindi-gorilla-classic-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id=pkg_id,
        package_name="Bwindi Gorilla Trek Classic",
        price_usd=13440.0,
        duration_days=5,
        itinerary=itinerary,
        lodges=lodges,
        hero_image_url=hero,
        pre_departure_checklist_extras=[
            {"key": "gorilla_permit", "label": "UWA Bwindi Gorilla Permit"},
            {"key": "trekking_boots", "label": "Broken-in waterproof trekking boots & garden gloves"},
        ],
    )
    proposal = ProposalRecord(
        version=1,
        package_id=pkg_id,
        price_usd=13440.0,
        html_artifact_id=f"proposal-v1-{artifact_suffix}",
        token=proposal_token,
        created_at=created_at or datetime.now(timezone.utc),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    del case_id
    return proposal, booking


def _make_doc(
    doc_id: str,
    *,
    doc_type: str,
    title: str,
    checklist_key: str,
    filename: str,
    uploaded_at: datetime,
    summary: str,
) -> TravelDocumentRecord:
    return TravelDocumentRecord(
        id=doc_id,
        doc_type=doc_type,  # type: ignore[arg-type]
        title=title,
        checklist_key=checklist_key,
        filename=filename,
        content_type="application/pdf",
        size_bytes=42000,
        artifact_id=f"doc-{doc_id}",
        uploaded_at=uploaded_at,
        page_count=1,
        extracted_summary=summary,
        extraction_engine="showcase_seed",
    )


def _build_amara_inquiry_case(company_id: str, now: datetime) -> SafariCase:
    return SafariCase(
        id=PIPELINE_INQUIRY_ID,
        user_id="amara.okafor@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.INQUIRY_RECEIVED,
        client=ClientProfile(
            name="Amara Okafor",
            email="amara.okafor@example.com",
            phone="+234 803 555 0192",
            country="Nigeria",
        ),
        preferences=TripPreferences(
            party_size=4,
            budget_usd=18000,
            travel_month="aug",
            interests=["great migration", "family luxury tents", "balloon safari"],
            duration_days=7,
            travel_date=(now + timedelta(days=110)).date(),
        ),
        step_entered_at=now - timedelta(hours=3),
        created_at=now - timedelta(hours=3),
        updated_at=now - timedelta(hours=3),
    )


def _build_liam_qualifying_case(company_id: str, now: datetime) -> SafariCase:
    return SafariCase(
        id=PIPELINE_QUALIFYING_ID,
        user_id="liam.henderson@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.QUALIFYING,
        client=ClientProfile(
            name="Liam & Chloe Henderson",
            email="liam.henderson@example.com",
            phone="+61 412 555 087",
            country="Australia",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=14500,
            travel_month="jul",
            interests=["mountain gorillas", "masai mara", "photography"],
            duration_days=7,
            travel_date=(now + timedelta(days=92)).date(),
        ),
        latest_matches=[
            {
                "package_id": "ug-bwindi-gorilla-classic-5d",
                "name": "Bwindi Gorilla Trek Classic",
                "country": "Uganda",
                "tier": "classic",
                "duration_days": 5,
                "price_usd": 13440.0,
                "score": 94,
                "hero_image_url": _asset("/client/landing/pkg-bwindi-gorilla-classic-800.webp"),
            },
            {
                "package_id": "ke-mara-migration-classic-5d",
                "name": "Masai Mara Migration Classic",
                "country": "Kenya",
                "tier": "classic",
                "duration_days": 5,
                "price_usd": 9800.0,
                "score": 89,
                "hero_image_url": _asset("/client/landing/pkg-masai-mara-classic-800.webp"),
            },
        ],
        wishlist=["ug-bwindi-gorilla-classic-5d"],
        step_entered_at=now - timedelta(days=1),
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(hours=14),
    )


def _build_mei_proposal_sent_case(company_id: str, now: datetime) -> SafariCase:
    case_id = PIPELINE_PROPOSAL_ID
    token = make_proposal_token(case_id, 1)
    travel_date = (now + timedelta(days=75)).date()
    prop_created = now - timedelta(days=2)
    proposal, _ = _bwindi_classic_booking(
        case_id,
        token,
        "mei_bwindi_v1",
        start_date=travel_date,
        created_at=prop_created,
    )
    return SafariCase(
        id=case_id,
        user_id="meiling.chen@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.PROPOSAL_SENT,
        client=ClientProfile(
            name="Mei-Ling Chen",
            email="meiling.chen@example.com",
            phone="+65 9123 4567",
            country="Singapore",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=13800,
            travel_month="feb",
            interests=["gorillas", "boutique eco-lodges", "nature walks"],
            duration_days=5,
            travel_date=travel_date,
        ),
        proposals=[proposal],
        step_entered_at=prop_created,
        created_at=now - timedelta(days=4),
        updated_at=prop_created,
    )


def _build_david_negotiating_case(company_id: str, now: datetime) -> SafariCase:
    case_id = PIPELINE_NEGOTIATING_ID
    travel_date = (now + timedelta(days=68)).date()
    t_v1 = make_proposal_token(case_id, 1)
    t_v2 = make_proposal_token(case_id, 2)
    prop_v1, snap = _primate_luxury_booking(
        t_v1, start_date=travel_date, created_at=now - timedelta(days=5)
    )
    discounted_price = 16080.0  # 8% returning guest concession approved
    prop_v2 = prop_v1.model_copy(
        update={
            "version": 2,
            "price_usd": discounted_price,
            "html_artifact_id": "proposal-v2-david-patel",
            "token": t_v2,
            "created_at": now - timedelta(days=1),
            "booking_snapshot": snap.model_copy(
                update={"proposal_version": 2, "price_usd": discounted_price}
            ),
        }
    )
    esc = EscalationRecord(
        id="esc_david_discount_8pct",
        reason="Returning couple requested 8% loyalty rate adjustment + private airport fast-track.",
        thread_blocked=False,
        status="resolved",
        created_by="planning_agent",
        approved_discount_pct=8.0,
        resolved_by="Sarah Namukasa",
        resolved_at=now - timedelta(days=1, hours=2),
        notes="Approved 8% loyalty adjustment on Uganda Gorilla & Primate Luxury Circuit.",
        created_at=now - timedelta(days=2),
    )
    return SafariCase(
        id=case_id,
        user_id="david.patel@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.NEGOTIATING,
        client=ClientProfile(
            name="David & Priya Patel",
            email="david.patel@example.com",
            phone="+44 7911 555 240",
            country="United Kingdom",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=16500,
            travel_month="feb",
            interests=["gorillas", "tree-climbing lions", "luxury lodges"],
            duration_days=7,
            travel_date=travel_date,
        ),
        proposals=[prop_v1, prop_v2],
        escalations=[esc],
        step_entered_at=now - timedelta(days=2),
        created_at=now - timedelta(days=7),
        updated_at=now - timedelta(days=1),
    )


def _build_hannah_deposit_paid_case(company_id: str, now: datetime) -> SafariCase:
    case_id = PIPELINE_DEPOSIT_ID
    token = make_proposal_token(case_id, 1)
    travel_date = (now + timedelta(days=56)).date()
    prop_created = now - timedelta(days=9)
    paid_at = now - timedelta(days=2)
    proposal, booking = _bwindi_classic_booking(
        case_id,
        token,
        "hannah_deposit_v1",
        start_date=travel_date,
        created_at=prop_created,
    )
    deposit = PaymentRecord(
        id="pay_hannah_deposit_01",
        checkout_session_id=f"cs_{case_id}",
        amount=int(round(proposal.price_usd * 0.30 * 100)),
        currency="USD",
        paid_at=paid_at,
        event_id=f"pay_{case_id}",
        provider="stripe",
        kind="deposit",
        payment_method="card",
        reference="STRIPE-SAF-STG-3301",
        status="confirmed",
    )
    return SafariCase(
        id=case_id,
        user_id="hannah.w@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.DEPOSIT_PAID,
        client=ClientProfile(
            name="Hannah Whitcombe",
            email="hannah.w@example.com",
            phone="+44 7700 900321",
            country="United Kingdom",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=13500,
            travel_month="feb",
            interests=["gorillas", "entebbe lakeside staging", "fly-in safari"],
            duration_days=5,
            travel_date=travel_date,
            notes="[HotelProperty:prop_khotels_entebbe] [StayRef:SAF-STG-3301] Pre-safari staging night at KHotels Entebbe prior to Bwindi Gorilla Classic departure.",
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit,
        payments=[deposit],
        step_entered_at=paid_at,
        created_at=now - timedelta(days=11),
        updated_at=paid_at,
    )


def _build_elena_in_trip_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_IN_TRIP_ID
    token = make_proposal_token(case_id, 1)
    trip_start = now - timedelta(days=4)
    travel_date = trip_start.date()
    prop_created = now - timedelta(days=42)
    proposal, booking = _primate_luxury_booking(
        token, start_date=travel_date, created_at=prop_created
    )
    deposit_pay = PaymentRecord(
        id="pay_elena_dep_01",
        checkout_session_id=f"cs_dep_{case_id}",
        amount=524400,
        currency="USD",
        paid_at=now - timedelta(days=35),
        event_id=f"pay_dep_{case_id}",
        provider="stripe",
        kind="deposit",
        payment_method="card",
        reference="STRIPE-ELENA-DEP-30",
        status="confirmed",
    )
    balance_pay = PaymentRecord(
        id="pay_elena_bal_02",
        checkout_session_id=f"cs_bal_{case_id}",
        amount=1223600,
        currency="USD",
        paid_at=now - timedelta(days=18),
        event_id=f"pay_bal_{case_id}",
        provider="stripe",
        kind="balance",
        payment_method="card",
        reference="STRIPE-ELENA-BAL-70",
        status="confirmed",
    )
    travel_docs = [
        _make_doc(
            "doc_elena_passport",
            doc_type="passport",
            title="Biometric Passports (Elena & Daniel)",
            checklist_key="visa",
            filename="elena_daniel_passports.pdf",
            uploaded_at=now - timedelta(days=28),
            summary="Verified US passports valid >12 months beyond return date.",
        ),
        _make_doc(
            "doc_elena_yf",
            doc_type="vaccination",
            title="Yellow Fever International Certificates",
            checklist_key="vaccinations",
            filename="yellow_fever_certs_elena_daniel.pdf",
            uploaded_at=now - timedelta(days=26),
            summary="WHO ICVP Yellow Fever certificates verified for Uganda entry.",
        ),
        _make_doc(
            "doc_elena_gorilla",
            doc_type="permit",
            title="UWA Bwindi Rushaga Gorilla Permits",
            checklist_key="gorilla_permit",
            filename="uwa_bwindi_permits_elena_daniel.pdf",
            uploaded_at=now - timedelta(days=20),
            summary="2 confirmed UWA mountain gorilla tracking permits for Day 5.",
        ),
    ]
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Confirmed prior to departure", updated_at=now - timedelta(days=26), updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever International Certificate", updated_at=now - timedelta(days=26), updated_by="client"),
        ChecklistItem(key="travel_insurance", label="Purchase travel insurance covering your trip dates", status="done", note="Confirmed prior to departure", updated_at=now - timedelta(days=24), updated_by="client"),
        ChecklistItem(key="flight_details", label="Share your international flight details with us", status="done", note="KL535 arriving Entebbe Day 1", updated_at=now - timedelta(days=22), updated_by="client"),
        ChecklistItem(key="packing", label="Review the packing list for your safari", status="done", note="Confirmed prior to departure", updated_at=now - timedelta(days=15), updated_by="client"),
        ChecklistItem(key="emergency_contact", label="Provide an emergency contact for your trip", status="done", note="Confirmed prior to departure", updated_at=now - timedelta(days=15), updated_by="client"),
        ChecklistItem(key="gorilla_permit", label="UWA Bwindi Gorilla Trekking Permit", status="done", note="Uploaded: UWA Rushaga Mountain Gorilla Permit", updated_at=now - timedelta(days=20), updated_by="client"),
        ChecklistItem(key="ea_tourist_visa", label="Uganda / East Africa Tourist Visa & Yellow Fever proof", status="done", note="Uploaded: East Africa Tourist Visa (Uganda)", updated_at=now - timedelta(days=20), updated_by="client"),
    ]
    sightings_specs = [
        ("f5369d0d-fb47-4414-a519-7d84cc082684", -0.62, 30.945, 0, "fauna", ["zebra", "eland"], "Lake Mburo National Park", "Day 1: Afternoon bush walk in Mihingo foothills beside a dazzling herd of Burchell's zebra and majestic eland."),
        ("a8b15b02-46b9-477e-b117-6b16befce6e8", -0.198, 29.988, 1, "fauna", ["hippo", "buffalo"], "Queen Elizabeth National Park", "Day 2: Twin-engine UWA boat glide within 15 meters of a huge Kazinga hippo pod and lone buffalo bulls."),
        ("cac4f010-8ffd-4974-b67e-aef8452f237b", -0.25, 29.92, 2, "flora", ["crater_flora"], "Queen Elizabeth National Park", "Day 3: Sunrise drive along emerald Bunyaruguru explosion craters with olive baboons along the rim."),
        ("9feef5ee-8fd9-4572-b2ab-bd55f3e8c012", -0.584, 29.742, 3, "fauna", ["lion"], "Queen Elizabeth National Park", "Day 4: Lionesses and dark-maned male resting effortlessly on horizontal sycamore fig branches in Ishasha."),
        ("9af47bfb-0f13-4b06-99e7-ae9f26be467d", -0.985, 29.615, 3, "flora", ["tree_fern"], "Bwindi Impenetrable Forest", "Day 4 PM: High ridge walk above Buhoma learning mountain fern botany beside giant lobelia and forest hornbills."),
        ("32cddd84-f0b8-4484-a5e9-4601c45107a8", -1.054, 29.702, 4, "fauna", ["mountain_gorilla"], "Bwindi Impenetrable Forest", "Day 5: Sixty unforgettable minutes watching the habituated silverback family foraging peacefully in misty bamboo."),
        ("20dab7bc-b5d0-4223-8594-e34126748e21", -1.285, 29.985, 4, "culture_audio", ["crested_crane"], "Lake Bunyonyi", "Day 5 Dusk: Evening viewpoint above Lake Bunyonyi highlands overlooking terraced islands."),
    ]
    sightings = []
    for sid, lat, lng, offset_days, kind, species, provenance, note in sightings_specs:
        artifact_id = f"sighting-{sid}"
        cap_at = trip_start + timedelta(days=offset_days)
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=cap_at,
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.6,
                photo=SightingPhoto(
                    artifact_id=artifact_id,
                    content_type="image/webp",
                    size_bytes=120000,
                ),
                location_source="client_gps",
                recorded_by="client",
                synced_at=cap_at + timedelta(minutes=5),
                moment_kind=kind,
                visibility_scope="private",
                species_slugs=species,
                provenance=provenance,
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
                location_precision="exact",
            )
        )
    trail = [
        {"lat": 0.0442, "lng": 32.4435, "accuracy_m": 4.2, "ts": trip_start.isoformat()},
        {"lat": -0.62, "lng": 30.945, "accuracy_m": 3.6, "ts": (trip_start + timedelta(hours=6)).isoformat()},
        {"lat": -0.198, "lng": 29.988, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=1, hours=4)).isoformat()},
        {"lat": -0.584, "lng": 29.742, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=2, hours=5)).isoformat()},
        {"lat": -1.033, "lng": 29.68, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=3, hours=6)).isoformat()},
        {"lat": -1.285, "lng": 29.985, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=4, hours=4)).isoformat()},
    ]
    return SafariCase(
        id=case_id,
        user_id="safari-traveler@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.IN_TRIP,
        client=ClientProfile(
            name="Elena & Daniel",
            email="safari-traveler@example.com",
            phone="+256 701 234 567",
            country="United States",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=17480,
            travel_month="dec",
            interests=["gorillas", "tree-climbing lions", "luxury eco-lodges"],
            duration_days=7,
            travel_date=travel_date,
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit_pay,
        payments=[deposit_pay, balance_pay],
        travel_documents=travel_docs,
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1",
            summary="Active 7-day Uganda Gorilla & Primate Luxury Circuit spanning Lake Mburo, Kazinga Channel, Ishasha, Bwindi forest, and Lake Bunyonyi.",
            as_of=now,
            generated_at=now - timedelta(days=6),
        ),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=trip_start,
        created_at=now - timedelta(days=45),
        updated_at=now,
    )


def _build_noah_pre_departure_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_PRE_DEPARTURE_ID
    token = make_proposal_token(case_id, 1)
    # 45 days ahead keeps balance_due_date (+15 days) strictly in the future and AFTER deposit paid_at (-7 days)
    travel_date = (now + timedelta(days=45)).date()
    prop_created = now - timedelta(days=12)
    deposit_paid_at = now - timedelta(days=7)
    proposal, booking = _bwindi_classic_booking(
        case_id,
        token,
        "7ff71adff1b68c1d",
        start_date=travel_date,
        created_at=prop_created,
    )
    deposit = PaymentRecord(
        id="pay_noah_dep_01",
        checkout_session_id=f"cs_{case_id}",
        amount=int(round(proposal.price_usd * 0.30 * 100)),
        currency="USD",
        paid_at=deposit_paid_at,
        event_id=f"pay_{case_id}",
        provider="manual",
        kind="deposit",
        payment_method="bank_transfer",
        reference="BANK-SE-9941",
        status="confirmed",
    )
    upgrade = ExtraChargeRecord(
        id="chg_noah_habituation_upgrade",
        category="permit",
        title="Additional Gorilla Habituation Permit Upgrade",
        description="Full-day Bwindi Rushaga habituation upgrade for 2 guests (UWA supplement)",
        amount_cents=45000,
        currency="USD",
        incurred_at=now - timedelta(days=2),
        stage="PRE_DEPARTURE",
        added_by="ops@bigtensafaris.com",
        status="open",
    )
    travel_docs = [
        _make_doc(
            "doc_noah_visa",
            doc_type="visa",
            title="Uganda E-Visa Approval Letter",
            checklist_key="visa",
            filename="noah_bergstrom_uganda_evisa.pdf",
            uploaded_at=now - timedelta(days=4),
            summary="Approved single-entry Uganda e-Visa for Noah Bergstrom.",
        ),
        _make_doc(
            "doc_noah_yf",
            doc_type="vaccination",
            title="Yellow Fever International Certificate",
            checklist_key="vaccinations",
            filename="noah_bergstrom_yellow_fever.pdf",
            uploaded_at=now - timedelta(days=4),
            summary="WHO Yellow Fever vaccination certificate valid for life.",
        ),
    ]
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Uploaded: Uganda E-Visa Approval", updated_at=now - timedelta(days=4), updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever International Certificate", updated_at=now - timedelta(days=4), updated_by="client"),
        ChecklistItem(key="travel_insurance", label="Purchase travel insurance covering your trip dates", status="pending"),
        ChecklistItem(key="flight_details", label="Share your international flight details with us", status="pending"),
        ChecklistItem(key="packing", label="Review the packing list for your safari", status="pending"),
        ChecklistItem(key="emergency_contact", label="Provide an emergency contact for your trip", status="pending"),
        ChecklistItem(key="gorilla_permit", label="UWA Bwindi Gorilla Permit", status="pending"),
        ChecklistItem(key="trekking_boots", label="Broken-in waterproof trekking boots & garden gloves", status="pending"),
    ]
    return SafariCase(
        id=case_id,
        user_id="noah.bergstrom@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        client=ClientProfile(
            name="Noah Bergstrom",
            email="noah.bergstrom@example.com",
            phone="+46 70 555 0164",
            country="Sweden",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=13440,
            travel_month="jan",
            interests=["gorillas", "hiking"],
            duration_days=5,
            travel_date=travel_date,
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit,
        payments=[deposit],
        extra_charges=[upgrade],
        travel_documents=travel_docs,
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1",
            summary="Pre-departure readiness hub for your 5-day Bwindi Gorilla Trek Classic departing in 45 days.",
            as_of=now - timedelta(days=1),
            generated_at=now - timedelta(days=1),
        ),
        step_entered_at=deposit_paid_at,
        created_at=now - timedelta(days=14),
        updated_at=now - timedelta(hours=6),
    )


def _build_sofia_post_trip_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_POST_TRIP_ID
    token = make_proposal_token(case_id, 1)
    trip_start = now - timedelta(days=12)
    trip_end = now - timedelta(days=7)
    travel_date = trip_start.date()
    prop_created = now - timedelta(days=48)
    proposal, booking = _bwindi_classic_booking(
        case_id,
        token,
        "9459583432b0eb62",
        start_date=travel_date,
        created_at=prop_created,
    )
    deposit = PaymentRecord(
        id="pay_sofia_dep_01",
        checkout_session_id=f"cs_dep_{case_id}",
        amount=403200,
        currency="USD",
        paid_at=now - timedelta(days=44),
        event_id=f"pay_dep_{case_id}",
        provider="stripe",
        kind="deposit",
        payment_method="card",
        reference="STRIPE-SOFIA-DEP",
        status="confirmed",
    )
    balance = PaymentRecord(
        id="pay_sofia_bal_02",
        checkout_session_id=f"cs_bal_{case_id}",
        amount=940800,
        currency="USD",
        paid_at=now - timedelta(days=25),
        event_id=f"pay_bal_{case_id}",
        provider="stripe",
        kind="balance",
        payment_method="card",
        reference="STRIPE-SOFIA-BAL",
        status="confirmed",
    )
    extra_settlement = PaymentRecord(
        id="pay_rec_sf_extra",
        checkout_session_id=f"cs_ext_{case_id}",
        amount=32000,
        currency="USD",
        paid_at=trip_end - timedelta(hours=12),
        event_id=f"pay_ext_{case_id}",
        provider="manual",
        kind="extra_settlement",
        payment_method="card",
        reference="LODGE-BWINDI-SPA",
        status="confirmed",
    )
    spa_charge = ExtraChargeRecord(
        id="chg_sf_spa_bush_dinner",
        category="lodge_incidentals",
        title="Bwindi Forest Spa & Private Bush Dinner",
        description="Post-trek wellness treatment and private candlelit forest dinner",
        amount_cents=32000,
        currency="USD",
        incurred_at=trip_end - timedelta(days=1),
        stage="IN_TRIP",
        added_by="ops@bigtensafaris.com",
        status="settled",
        settled_by_payment_id="pay_rec_sf_extra",
    )
    travel_docs = [
        _make_doc(
            "doc_sofia_visa",
            doc_type="visa",
            title="Uganda E-Visa Approval (Sofia Rossi)",
            checklist_key="visa",
            filename="sofia_rossi_uganda_visa.pdf",
            uploaded_at=now - timedelta(days=20),
            summary="Approved Uganda tourist visa for Sofia Rossi.",
        ),
        _make_doc(
            "doc_sofia_yf",
            doc_type="vaccination",
            title="Yellow Fever International Certificate",
            checklist_key="vaccinations",
            filename="sofia_rossi_yellow_fever.pdf",
            uploaded_at=now - timedelta(days=20),
            summary="Verified Yellow Fever immunization record.",
        ),
        _make_doc(
            "doc_sofia_permit",
            doc_type="permit",
            title="UWA Bwindi Buhoma Gorilla Permit",
            checklist_key="gorilla_permit",
            filename="sofia_rossi_gorilla_permit.pdf",
            uploaded_at=now - timedelta(days=18),
            summary="Confirmed UWA Gorilla tracking permit for Buhoma sector.",
        ),
    ]
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Uploaded: Uganda Tourist E-Visa", updated_at=trip_start - timedelta(days=6), updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever Certificate", updated_at=trip_start - timedelta(days=6), updated_by="client"),
        ChecklistItem(key="travel_insurance", label="Purchase travel insurance covering your trip dates", status="done", note="Confirmed prior to departure", updated_at=trip_start - timedelta(days=5), updated_by="client"),
        ChecklistItem(key="flight_details", label="Share your international flight details with us", status="done", note="Confirmed prior to departure", updated_at=trip_start - timedelta(days=5), updated_by="client"),
        ChecklistItem(key="packing", label="Review the packing list for your safari", status="done", note="Confirmed prior to departure", updated_at=trip_start - timedelta(days=3), updated_by="client"),
        ChecklistItem(key="emergency_contact", label="Provide an emergency contact for your trip", status="done", note="Confirmed prior to departure", updated_at=trip_start - timedelta(days=3), updated_by="client"),
        ChecklistItem(key="gorilla_permit", label="UWA Bwindi Gorilla Permit", status="done", note="Uploaded: UWA Bwindi Gorilla Permit", updated_at=trip_start - timedelta(days=6), updated_by="client"),
        ChecklistItem(key="trekking_boots", label="Broken-in waterproof trekking boots & garden gloves", status="done", note="Confirmed prior to departure", updated_at=trip_start - timedelta(days=3), updated_by="client"),
    ]
    sighting_specs = [
        ("dd7a22bd-b1bb-4ea6-9f60-4f44760c8755", -0.62, 30.945, 0, ["zebra", "eland"], "Lake Mburo National Park", "Day 1: Late-afternoon bush drive overlooking golden acacia plains at Mihingo Lodge."),
        ("58090fe0-7b65-44ec-978e-ac82f501d56b", -0.985, 29.615, 1, ["mountain_forest"], "Bwindi Impenetrable Forest", "Day 2: Misty emerald canopy rolling into the Impenetrable Forest boundary."),
        ("737754d8-1f82-45da-9f69-9c55481e5992", -1.054, 29.702, 2, ["mountain_gorilla"], "Bwindi Impenetrable Forest", "Day 3: Gentle dominant silverback watching quietly as two infants wrestled in bamboo vines."),
        ("8094729e-70ba-4d4f-b50e-7d38acb0d166", -0.92, 29.65, 3, ["highland_terraces"], "Kigezi Highlands", "Day 4: Sunset reflections over the terraced emerald valleys on our return route."),
    ]
    sightings = [
        SightingRecord(
            id=sid,
            captured_at=trip_start + timedelta(days=offset),
            note=note,
            lat=lat,
            lng=lng,
            accuracy_m=3.8,
            photo=SightingPhoto(
                artifact_id=f"sighting-{sid}",
                content_type="image/webp",
                size_bytes=120000,
            ),
            location_source="client_gps",
            recorded_by="client",
            synced_at=trip_start + timedelta(days=offset, hours=2),
            moment_kind="fauna",
            visibility_scope="private",
            species_slugs=species,
            provenance=provenance,
            location_consent=True,
            media_consent=True,
            moderation_status="approved",
            location_precision="exact",
        )
        for sid, lat, lng, offset, species, provenance, note in sighting_specs
    ]
    return SafariCase(
        id=case_id,
        user_id="sofia.rossi@example.com",
        company_id=company_id,
        current_step=SafariJourneyStep.POST_TRIP,
        client=ClientProfile(
            name="Sofia Rossi",
            email="sofia.rossi@example.com",
            phone="+39 340 555 0198",
            country="Italy",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=13440,
            travel_month="dec",
            interests=["gorillas", "photography", "cultural walk"],
            duration_days=5,
            travel_date=travel_date,
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit,
        payments=[deposit, balance, extra_settlement],
        extra_charges=[spa_charge],
        travel_documents=travel_docs,
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1",
            summary="Completed 5-day Bwindi Gorilla Trek & Lake Mburo sanctuary journey.",
            as_of=trip_start - timedelta(days=1),
            generated_at=trip_start - timedelta(days=1),
        ),
        sightings=sightings,
        location_trail=[
            {"lat": 0.0442, "lng": 32.4435, "accuracy_m": 4.0, "ts": trip_start.isoformat()},
            {"lat": -0.62, "lng": 30.945, "accuracy_m": 3.8, "ts": (trip_start + timedelta(days=1)).isoformat()},
            {"lat": -1.033, "lng": 29.68, "accuracy_m": 3.8, "ts": (trip_start + timedelta(days=3)).isoformat()},
        ],
        memoir_artifact_id="memoir-v1-f1af978611c6e254",
        memoir_generated_at=trip_end,
        memoir_version=1,
        trip_ended_at=trip_end,
        step_entered_at=trip_end,
        created_at=now - timedelta(days=50),
        updated_at=trip_end,
    )


async def _ensure_case_sighting_media(
    case: SafariCase,
    media_storage: MediaStorage,
) -> None:
    """Populate missing sighting image bytes in `media_storage` from landing assets."""
    for sighting in case.sightings:
        photo = sighting.photo
        if photo is None or not photo.artifact_id:
            continue
        asset_name = _SIGHTING_ASSET_MAP.get(photo.artifact_id)
        if not asset_name:
            continue
        try:
            exists = await media_storage.exists(case.id, photo.artifact_id)
        except Exception:
            exists = False
        if exists:
            continue
        raw = _find_landing_asset(asset_name)
        if raw:
            await media_storage.put(case.id, photo.artifact_id, raw, "image/webp")


async def _artifact_exists(
    storage: ArtifactStorage,
    case_id: str,
    artifact_id: str,
    content_type: str = "text/html",
) -> bool:
    try:
        await storage.get(case_id, artifact_id, content_type=content_type)
        return True
    except FileNotFoundError:
        return False
    except Exception:
        return False


async def _ensure_case_supporting_artifacts(
    case: SafariCase,
    session: AsyncSession,
    *,
    artifact_storage: ArtifactStorage,
    media_storage: MediaStorage | None = None,
    company_id: str,
) -> None:
    """Ensure proposal HTML, trip brief HTML, travel docs, and Sofia's memoir + campfire exist."""
    from app.tools.proposal_generator import render_proposal_html, templates_env
    from app.tools.package_matcher import get_package
    from app.tools.catalogue_tools import calculate_package_price

    # 1. Travel documents artifact + media bytes (GET /documents/{doc_id} reads media_storage)
    for doc in case.travel_documents:
        in_artifact = await _artifact_exists(
            artifact_storage, case.id, doc.artifact_id, content_type="application/pdf"
        )
        in_media = False
        if media_storage is not None:
            try:
                in_media = await media_storage.exists(case.id, doc.artifact_id)
            except Exception:
                in_media = False
        if in_artifact and (media_storage is None or in_media):
            continue

        from app.memoir import _fallback_html_to_pdf

        doc_html = (
            f"<h1>{doc.title}</h1>"
            f"<p>Traveller: {case.client.name or 'Guest'} ({case.client.email or ''})</p>"
            f"<p>Document Type: {doc.doc_type} | Reference: {doc.filename}</p>"
            f"<p>Verification Summary: {doc.extracted_summary or 'Verified pre-departure document.'}</p>"
        )
        doc_bytes = _fallback_html_to_pdf(doc_html)
        if not in_artifact:
            await artifact_storage.put(
                case.id,
                doc.artifact_id,
                doc_bytes,
                content_type="application/pdf",
                title=doc.title,
                kind="travel_document",
            )
        if media_storage is not None and not in_media:
            await media_storage.put(
                case.id,
                doc.artifact_id,
                doc_bytes,
                "application/pdf",
            )

    # 2. Proposal HTML artifacts
    for prop in case.proposals:
        if not await _artifact_exists(artifact_storage, case.id, prop.html_artifact_id):
            pkg = get_package(prop.package_id) or {
                "id": prop.package_id,
                "name": (prop.booking_snapshot.package_name if prop.booking_snapshot else prop.package_id),
                "duration_days": (prop.booking_snapshot.duration_days if prop.booking_snapshot else 5),
                "price_usd": prop.price_usd,
                "parks": [],
                "lodges": [],
                "includes": ["Full-board safari lodge accommodation", "4x4 Safari Land Cruiser & specialist guide"],
                "best_months": ["jul", "aug", "dec", "feb"],
                "hero_image_url": prop.hero_image_url,
            }
            party_size = (case.preferences.party_size if case.preferences else None) or 2
            month = (case.preferences.travel_month if case.preferences else None) or "jul"
            try:
                pricing = calculate_package_price(pkg, party_size=party_size, month=month)
            except Exception:
                from app.tools.catalogue_tools import PriceCalculatorOutput

                pricing = PriceCalculatorOutput(
                    package_id=prop.package_id,
                    package_name=pkg.get("name", prop.package_id),
                    party_size=party_size,
                    month=month,
                    base_usd=prop.price_usd,
                    seasonal_multiplier=1.0,
                    subtotal_usd=prop.price_usd,
                    extras=[],
                    total_usd=prop.price_usd,
                    deposit_pct=30.0,
                    deposit_usd=round(prop.price_usd * 0.30, 2),
                )
            html = render_proposal_html(
                case,
                pkg,
                pricing,
                prop.version,
                f"/client/?case_id={case.id}&t={prop.token}",
                assigned_specialist=prop.assigned_specialist,
            )
            await artifact_storage.put(
                case.id,
                prop.html_artifact_id,
                html.encode("utf-8"),
                content_type="text/html",
                title=f"Proposal v{prop.version} — {case.client.name or case.id}",
                kind="proposal",
            )

    # 3. Trip Brief HTML artifact
    if case.trip_brief is not None:
        tb_id = case.trip_brief.html_artifact_id or f"trip-brief-v{case.trip_brief.version}"
        if not await _artifact_exists(artifact_storage, case.id, tb_id):
            travel_date = case.preferences.travel_date if case.preferences else None
            hero = case.proposals[-1].hero_image_url if case.proposals else None
            tb_html = (
                templates_env()
                .get_template("trip_brief.html.j2")
                .render(
                    client_name=case.client.name,
                    travel_date=travel_date.isoformat() if travel_date else None,
                    summary=case.trip_brief.summary,
                    sections=[
                        {
                            "heading": "Itinerary & Lodge Staging",
                            "body": f"Your {case.booking.duration_days if case.booking else 5}-day {case.booking.package_name if case.booking else 'Uganda'} circuit is confirmed with private 4x4 guide transfer.",
                        },
                        {
                            "heading": "Permits & Health Readiness",
                            "body": "Ensure Yellow Fever ICVP card, passport (>6 months validity), and UWA Gorilla Trekking permits are accessible upon arrival at Entebbe.",
                        },
                    ],
                    version=case.trip_brief.version,
                    hero_image_url=hero,
                    as_of=case.trip_brief.as_of.isoformat(),
                    expires_at=None,
                    sources=[],
                )
            )
            await artifact_storage.put(
                case.id,
                tb_id,
                tb_html.encode("utf-8"),
                content_type="text/html",
                title="Trip Brief",
                kind="trip_brief",
            )

    # 4. Sofia POST_TRIP Memoir HTML + PDF + MemoirEditionORM + MemoirJobORM + Zaabu Campfire
    if case.id == SHOWCASE_POST_TRIP_ID and case.memoir_artifact_id:
        html_id = case.memoir_artifact_id
        pdf_id = f"{html_id}-pdf"
        memoir_html_bytes: bytes | None = None
        if await _artifact_exists(artifact_storage, case.id, html_id):
            try:
                memoir_html_bytes, _ = await artifact_storage.get(case.id, html_id, content_type="text/html")
            except Exception:
                memoir_html_bytes = None
        if memoir_html_bytes is None:
            try:
                from app.db import CaseEventORM
                from app.memoir import _build_gallery_media_data_uris, _build_trip_stats, _format_trip_dates

                ev_rows = (
                    await session.execute(
                        select(CaseEventORM)
                        .where(CaseEventORM.case_id == case.id)
                        .order_by(CaseEventORM.ts.asc())
                    )
                ).scalars().all()
                case_events = [CaseEvent.model_validate(r.payload) for r in ev_rows]
                stats = _build_trip_stats(case, case.sightings or [])
                gallery_media = await _build_gallery_media_data_uris(case, case.sightings or [], session)
                rendered_html = (
                    templates_env()
                    .get_template("memoir.html.j2")
                    .render(
                        client_name=case.client.name or "Guest",
                        package_name=case.booking.package_name if case.booking else "Bwindi Gorilla Trek Classic",
                        trip_dates=_format_trip_dates(case),
                        stats=stats,
                        sightings=case.sightings or [],
                        route_points=[],
                        memories=[],
                        reflections=[],
                        ratings=[],
                        cover_image_data_uri=gallery_media[0]["data_uri"] if gallery_media else None,
                        gallery_media=gallery_media,
                        campfire_media=[],
                        generated_at=(case.memoir_generated_at or datetime.now(timezone.utc)).strftime("%d %B %Y"),
                        version=case.memoir_version or 1,
                    )
                )
            except Exception:
                rendered_html = (
                    "<html><body>"
                    f"<h1>Safari Memoir — {case.client.name or 'Sofia Rossi'}</h1>"
                    "<p><strong>Circuit:</strong> Bwindi Gorilla Trek Classic (Lake Mburo &amp; Bwindi Impenetrable Forest)</p>"
                    "<ul>"
                    + "".join(
                        f"<li><strong>{s.provenance or 'Uganda'}:</strong> {s.note}</li>"
                        for s in (case.sightings or [])
                    )
                    + "</ul>"
                    "<p>Prepared by Big Ten Safaris &amp; Zaabu Campfire Concierge.</p>"
                    "</body></html>"
                )
            memoir_html_bytes = rendered_html.encode("utf-8")
            await artifact_storage.put(
                case.id,
                html_id,
                memoir_html_bytes,
                content_type="text/html",
                title=f"Safari Memoir — {case.client.name or 'Guest'}",
                kind="memoir",
            )
        if not await _artifact_exists(artifact_storage, case.id, pdf_id, content_type="application/pdf"):
            from app.memoir import memoir_html_to_pdf

            pdf_bytes = memoir_html_to_pdf(memoir_html_bytes.decode("utf-8"))
            await artifact_storage.put(
                case.id,
                pdf_id,
                pdf_bytes,
                content_type="application/pdf",
                title=f"Safari Memoir — {case.client.name or 'Guest'}",
                kind="memoir_pdf",
            )

        from app.memoir_jobs import current_source_revision, memoir_source_snapshot
        from app.memoir_preview import build_memoir_preview
        from app.story_models import CampfireMessageORM, CampfireTurnORM, MemoirEditionORM, MemoirJobORM
        import hashlib

        src_rev = await current_source_revision(session, case)
        ed_res = await session.execute(
            select(MemoirEditionORM).where(MemoirEditionORM.case_id == case.id)
        )
        edition = ed_res.scalars().first()
        src_digest = hashlib.sha256(f"{case.id}:{src_rev}".encode()).hexdigest()
        gen_ts = case.memoir_generated_at or datetime.now(timezone.utc)
        snapshot = await memoir_source_snapshot(session, case, src_rev)
        preview_doc = build_memoir_preview(
            snapshot,
            version=case.memoir_version or 1,
            generated_at=gen_ts.isoformat(),
        )
        if edition is None:
            edition = MemoirEditionORM(
                id="med_sofia_bwindi_v1",
                case_id=case.id,
                tenant_id=company_id,
                version=case.memoir_version or 1,
                source_revision=src_rev,
                source_digest=src_digest,
                source_purpose="memoir",
                schema_version=1,
                html_artifact_id=html_id,
                pdf_artifact_id=pdf_id,
                preview_artifact_id=html_id,
                generated_at=gen_ts,
                completeness="complete",
                completeness_reasons=[],
                provenance_summary={
                    "sightings": len(case.sightings),
                    "trail_points": len(case.location_trail),
                    "preview": preview_doc,
                },
                is_current=True,
            )
            session.add(edition)
        else:
            existing_prov = (
                dict(edition.provenance_summary)
                if isinstance(edition.provenance_summary, dict)
                else {}
            )
            edition.source_revision = src_rev
            edition.html_artifact_id = html_id
            edition.pdf_artifact_id = pdf_id
            edition.generated_at = gen_ts
            edition.completeness = "complete"
            edition.is_current = True
            edition.provenance_summary = {
                **existing_prov,
                "sightings": len(case.sightings),
                "trail_points": len(case.location_trail),
                "preview": preview_doc,
            }

        await session.flush()

        job_res = await session.execute(
            select(MemoirJobORM).where(MemoirJobORM.case_id == case.id)
        )
        if job_res.scalars().first() is None:
            session.add(
                MemoirJobORM(
                    id="mjob_sofia_bwindi_v1",
                    case_id=case.id,
                    source_revision=src_rev,
                    source_snapshot={"case_id": case.id, "sightings": len(case.sightings)},
                    request_key=f"showcase-memoir-{case.id}-v1",
                    status="completed",
                    attempt_count=1,
                    enqueue_attempt_count=1,
                    started_at=gen_ts - timedelta(seconds=12),
                    finished_at=gen_ts,
                    edition_id=edition.id,
                )
            )

        # Ensure Campfire prompt & initial reflection conversation with Zaabu
        cp_res = await session.execute(
            select(CampfirePromptORM).where(CampfirePromptORM.case_id == case.id)
        )
        prompt_row = cp_res.scalars().first()
        if prompt_row is None:
            prompt_row = CampfirePromptORM(
                id="cp_sofia_2h",
                case_id=case.id,
                prompt_text=(
                    "The dust is still on your boots from Bwindi and Mihingo. "
                    "When you picture that quiet hour with the mountain gorillas, what sight or sound still lingers most vividly?"
                ),
                schedule_kind="2h",
                delivery_channel="in_app",
                delivered_at=gen_ts + timedelta(hours=2),
                opened_at=gen_ts + timedelta(hours=3),
                responded_at=gen_ts + timedelta(hours=3, minutes=5),
            )
            session.add(prompt_row)

        cm_res = await session.execute(
            select(CampfireMessageORM).where(CampfireMessageORM.case_id == case.id)
        )
        if cm_res.scalars().first() is None:
            turn_id = "cturn_sofia_01"
            session.add(
                CampfireTurnORM(
                    id=turn_id,
                    case_id=case.id,
                    tenant_id=company_id,
                    client_turn_id="showcase-sofia-reflection-1",
                    request_digest=hashlib.sha256(b"showcase-sofia-reflection-1").hexdigest(),
                    status="completed",
                    version=1,
                )
            )
            await session.flush()
            session.add(
                CampfireMessageORM(
                    id="cmsg_sofia_user_01",
                    case_id=case.id,
                    turn_id=turn_id,
                    ordinal=0,
                    role="client",
                    text="Listening to the silverback softly grumbling in the bamboo while mist rolled over Buhoma ridge — it felt completely timeless.",
                    status="final",
                    include_in_memoir=True,
                    inclusion_revision=1,
                    created_at=gen_ts + timedelta(hours=3, minutes=5),
                )
            )
            session.add(
                CampfireMessageORM(
                    id="cmsg_sofia_zaabu_02",
                    case_id=case.id,
                    turn_id=turn_id,
                    ordinal=1,
                    role="assistant",
                    text=(
                        "What a memory, Sofia — I have woven that bamboo-ridge silverback encounter alongside your four GPS-tagged sightings into your Bwindi Safari Memoir v1. "
                        "Whenever you'd like to add more reflections from Lake Mburo or the forest dinner, just tell me here around the campfire."
                    ),
                    status="final",
                    include_in_memoir=False,
                    inclusion_revision=1,
                    created_at=gen_ts + timedelta(hours=3, minutes=6),
                )
            )
        await session.commit()


async def ensure_showcase_safari_cases(
    session: AsyncSession,
    *,
    media_storage: MediaStorage | None = None,
    company_id: str = "default",
) -> list[str]:
    """Idempotently create the 3 flagship showcase Safari cases and their sighting photos.

    Never overwrites existing case rows in the database. Missing sighting photos
    for showcase cases are restored from bundled landing WebP assets so ephemeral
    container storage continues to serve live gallery photography after restarts.
    """
    now = datetime.now(timezone.utc)
    repo = CaseRepository(session)
    resolved_storage = media_storage or get_media_storage()

    builders = (
        _build_elena_in_trip_case,
        _build_noah_pre_departure_case,
        _build_sofia_post_trip_case,
    )
    seeded_ids: list[str] = []
    for build in builders:
        candidate = build(company_id, now)
        existing = await repo.get(candidate.id)
        if existing is None:
            await repo.create(candidate)
            seeded_ids.append(candidate.id)
            target_case = candidate
        else:
            target_case = existing
        try:
            await _ensure_case_sighting_media(target_case, resolved_storage)
        except Exception as exc:
            logger.warning("Showcase media backfill skipped for %s: %s", target_case.id, exc)
    return seeded_ids


async def ensure_full_pipeline_showcase_cases(
    session: AsyncSession,
    *,
    media_storage: MediaStorage | None = None,
    artifact_storage: ArtifactStorage | None = None,
    company_id: str = "default",
    repair_existing: bool = True,
) -> dict[str, Any]:
    """Seed or repair all 8 chronological Safari pipeline stages + backing artifacts/memoir."""
    now = datetime.now(timezone.utc)
    repo = CaseRepository(session)
    resolved_media = media_storage or get_media_storage()
    resolved_artifacts = artifact_storage or get_artifact_storage(get_settings())

    builders = (
        _build_amara_inquiry_case,
        _build_liam_qualifying_case,
        _build_mei_proposal_sent_case,
        _build_david_negotiating_case,
        _build_hannah_deposit_paid_case,
        _build_noah_pre_departure_case,
        _build_elena_in_trip_case,
        _build_sofia_post_trip_case,
    )
    created: list[str] = []
    repaired: list[str] = []
    for build in builders:
        candidate = build(company_id, now)
        existing = await repo.get(candidate.id)
        if existing is None:
            await repo.create(candidate)
            created.append(candidate.id)
            target_case = candidate
        elif repair_existing:
            await repo.save(candidate.model_copy(update={"updated_at": existing.updated_at}))
            repaired.append(candidate.id)
            target_case = await repo.get(candidate.id) or candidate
        else:
            target_case = existing
        try:
            await _ensure_case_sighting_media(target_case, resolved_media)
        except Exception as exc:
            logger.warning("Pipeline sighting media backfill skipped for %s: %s", target_case.id, exc)
        try:
            await _ensure_case_supporting_artifacts(
                target_case,
                session,
                artifact_storage=resolved_artifacts,
                media_storage=resolved_media,
                company_id=company_id,
            )
        except Exception as exc:
            logger.warning("Pipeline supporting artifacts skipped for %s: %s", target_case.id, exc)
    return {"created": created, "repaired": repaired, "total_stages": len(builders)}


def build_showcase_links_payload() -> list[dict[str, str]]:
    """Return signed demo links for the three showcase Safari journeys."""
    items: list[dict[str, str]] = []
    for case_id in SHOWCASE_SAFARI_CASE_IDS:
        step, label = _SHOWCASE_LABELS[case_id]
        token = make_proposal_token(case_id, 1)
        items.append(
            {
                "id": case_id,
                "step": step,
                "label": label,
                "token": token,
                "path": f"/client/?case_id={case_id}&t={token}",
            }
        )
    return items


DEMO_EXPEDITION_SHOWCASE_IDS: tuple[str, ...] = (
    "case_tz_migration_2026",
    "case_jinja_nile_rafting_extreme",
    "case_rwenzori_margherita_summit",
    "case_rwenzori_clara_botanical",
    "case_studio_ea6f090d",
)


def build_showcase_client_link(case_id: str) -> dict[str, str] | None:
    """Return a freshly signed client link for an allowlisted showcase/demo case ID."""
    allowlisted = set(PIPELINE_FULL_SHOWCASE_IDS) | set(DEMO_EXPEDITION_SHOWCASE_IDS)
    if case_id not in allowlisted:
        return None
    token = make_proposal_token(case_id, 1)
    return {
        "case_id": case_id,
        "token": token,
        "path": f"/client/?case_id={case_id}&t={token}",
    }
