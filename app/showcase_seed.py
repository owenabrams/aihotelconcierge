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
"""Idempotent production showcase Safari cases & media seeding.

Ensures the three flagship demonstration journeys across IN_TRIP, PRE_DEPARTURE,
and POST_TRIP exist in the configured database (SQLite locally or Neon Postgres
in production) and that their sighting photos are available in media storage
without overwriting any live user-modified case state.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.media import MediaStorage, get_media_storage
from app.db import CaseRepository
from app.live_safari import make_proposal_token
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    ChecklistItem,
    ClientProfile,
    ExtraChargeRecord,
    ItineraryDaySnapshot,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    SightingPhoto,
    SightingRecord,
    TripBriefRecord,
    TripPreferences,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

SHOWCASE_IN_TRIP_ID = "a69ca2b5583943ad8591446b23c439bf"
SHOWCASE_PRE_DEPARTURE_ID = "pipe_06_predep_noah"
SHOWCASE_POST_TRIP_ID = "case_sofia_bwindi_memoir_2026"

SHOWCASE_SAFARI_CASE_IDS: tuple[str, ...] = (
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_PRE_DEPARTURE_ID,
    SHOWCASE_POST_TRIP_ID,
)

_SHOWCASE_LABELS: dict[str, tuple[str, str]] = {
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


def _lodge_mihingo() -> BookingLodgeSnapshot:
    return BookingLodgeSnapshot(
        id="mburo-eagle-nest",
        name="Mihingo Lodge",
        park="Lake Mburo",
        country="Uganda",
        nights=1,
        lat=-0.62,
        lng=30.945,
        hero_image_url="/client/landing/lodge-mihingo-kopje-800.webp",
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
        hero_image_url="/client/landing/kazinga-hippos-800.webp",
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
        hero_image_url="/client/landing/lodge-bwindi-forest-villa-800.webp",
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
        hero_image_url="/client/landing/lake-bunyonyi-800.webp",
    )


def _primate_luxury_booking(proposal_token: str) -> tuple[ProposalRecord, BookingSnapshot]:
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
    lodges = [_lodge_mihingo(), _lodge_mweya(), _lodge_bwindi(2), _lodge_bunyonyi()]
    booking = BookingSnapshot(
        proposal_version=1,
        package_id=pkg_id,
        package_name="Uganda Gorilla & Primate Luxury Circuit",
        price_usd=17480.0,
        duration_days=7,
        itinerary=itinerary,
        lodges=lodges,
        hero_image_url="/client/landing/pkg-uganda-primate-luxury-800.webp",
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
        assigned_specialist="Sarah Namukasa",
        hero_image_url="/client/landing/pkg-uganda-primate-luxury-800.webp",
        booking_snapshot=booking,
        delivery_status="sent",
    )
    return proposal, booking


def _bwindi_classic_booking(
    case_id: str,
    proposal_token: str,
    artifact_suffix: str,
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
    lodges = [_lodge_mihingo(), _lodge_bwindi(3)]
    booking = BookingSnapshot(
        proposal_version=1,
        package_id=pkg_id,
        package_name="Bwindi Gorilla Trek Classic",
        price_usd=13440.0,
        duration_days=5,
        itinerary=itinerary,
        lodges=lodges,
        hero_image_url="/client/landing/pkg-bwindi-gorilla-classic-800.webp",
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
        assigned_specialist="Sarah Namukasa",
        hero_image_url="/client/landing/pkg-bwindi-gorilla-classic-800.webp",
        booking_snapshot=booking,
        delivery_status="sent",
    )
    del case_id
    return proposal, booking


def _build_elena_in_trip_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_IN_TRIP_ID
    token = make_proposal_token(case_id, 1)
    proposal, booking = _primate_luxury_booking(token)
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Confirmed prior to departure", updated_at=now, updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever International Certificate", updated_at=now, updated_by="client"),
        ChecklistItem(key="travel_insurance", label="Purchase travel insurance covering your trip dates", status="done", note="Confirmed prior to departure", updated_at=now, updated_by="client"),
        ChecklistItem(key="flight_details", label="Share your international flight details with us", status="done", note="Confirmed prior to departure", updated_at=now, updated_by="client"),
        ChecklistItem(key="packing", label="Review the packing list for your safari", status="done", note="Confirmed prior to departure", updated_at=now, updated_by="client"),
        ChecklistItem(key="emergency_contact", label="Provide an emergency contact for your trip", status="done", note="Confirmed prior to departure", updated_at=now, updated_by="client"),
        ChecklistItem(key="gorilla_permit", label="UWA Bwindi Gorilla Trekking Permit", status="done", note="Uploaded: UWA Rushaga Mountain Gorilla Permit", updated_at=now, updated_by="client"),
        ChecklistItem(key="ea_tourist_visa", label="Uganda / East Africa Tourist Visa & Yellow Fever proof", status="done", note="Uploaded: East Africa Tourist Visa (Uganda)", updated_at=now, updated_by="client"),
    ]
    sightings_specs = [
        ("f5369d0d-fb47-4414-a519-7d84cc082684", -0.62, 30.945, 0, "fauna", ["zebra", "eland"], "Lake Mburo National Park", "Day 1: Afternoon bush walk in Mihingo foothills beside a dazzling herd of Burchell's zebra and majestic eland."),
        ("a8b15b02-46b9-477e-b117-6b16befce6e8", -0.198, 29.988, 1, "fauna", ["hippo", "buffalo"], "Queen Elizabeth National Park", "Day 2: Twin-engine UWA boat glide within 15 meters of a huge Kazinga hippo pod and lone buffalo bulls."),
        ("cac4f010-8ffd-4974-b67e-aef8452f237b", -0.25, 29.92, 2, "flora", ["crater_flora"], "Queen Elizabeth National Park", "Day 3: Sunrise drive along emerald Bunyaruguru explosion craters with olive baboons along the rim."),
        ("9feef5ee-8fd9-4572-b2ab-bd55f3e8c012", -0.584, 29.742, 3, "fauna", ["lion"], "Queen Elizabeth National Park", "Day 4: Lionesses and dark-maned male resting effortlessly on horizontal sycamore fig branches in Ishasha."),
        ("9af47bfb-0f13-4b06-99e7-ae9f26be467d", -0.985, 29.615, 4, "flora", ["tree_fern"], "Bwindi Impenetrable Forest", "Day 5: High ridge walk above Buhoma learning mountain fern botany beside giant lobelia and forest hornbills."),
        ("32cddd84-f0b8-4484-a5e9-4601c45107a8", -1.054, 29.702, 5, "fauna", ["mountain_gorilla"], "Bwindi Impenetrable Forest", "Day 6: Sixty unforgettable minutes watching the habituated silverback family foraging peacefully in misty bamboo."),
        ("20dab7bc-b5d0-4223-8594-e34126748e21", -1.285, 29.985, 6, "culture_audio", ["crested_crane"], "Lake Bunyonyi", "Day 7: Dawn dugout canoe glide across Lake Bunyonyi as grey crowned cranes called over mirror-still islands."),
    ]
    trip_start = now - timedelta(days=5)
    sightings = []
    for sid, lat, lng, offset_days, kind, species, provenance, note in sightings_specs:
        artifact_id = f"sighting-{sid}"
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=trip_start + timedelta(days=offset_days),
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
                synced_at=now,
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
        {"lat": -0.62, "lng": 30.945, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=1)).isoformat()},
        {"lat": -0.198, "lng": 29.988, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=2)).isoformat()},
        {"lat": -0.584, "lng": 29.742, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=3)).isoformat()},
        {"lat": -1.033, "lng": 29.68, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=4)).isoformat()},
        {"lat": -1.285, "lng": 29.985, "accuracy_m": 3.6, "ts": (trip_start + timedelta(days=5)).isoformat()},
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
            budget_usd=15200,
            travel_month="jul",
            interests=["gorillas", "tree-climbing lions", "luxury eco-lodges"],
            duration_days=7,
            travel_date=trip_start.date(),
        ),
        proposals=[proposal],
        booking=booking,
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1-showcase-elena",
            summary="Active 7-day Uganda Gorilla & Primate Luxury Circuit spanning Lake Mburo, Kazinga Channel, Ishasha, Bwindi forest, and Lake Bunyonyi.",
            as_of=now,
            generated_at=now,
        ),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="guide",
        step_entered_at=trip_start,
        created_at=now - timedelta(days=10),
        updated_at=now,
    )


def _build_noah_pre_departure_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_PRE_DEPARTURE_ID
    token = make_proposal_token(case_id, 1)
    proposal, booking = _bwindi_classic_booking(case_id, token, "7ff71adff1b68c1d")
    travel_date = (now + timedelta(days=14)).date()
    deposit = PaymentRecord(
        checkout_session_id=f"cs_{case_id}",
        amount=int(round(proposal.price_usd * 0.30 * 100)),
        currency="USD",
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
        incurred_at=now - timedelta(hours=3),
        stage="PRE_DEPARTURE",
        added_by="ops@bigtensafaris.com",
        status="open",
    )
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Uploaded: Uganda E-Visa Approval", updated_at=now, updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever International Certificate", updated_at=now, updated_by="client"),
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
            budget_usd=13000,
            travel_month="jul",
            interests=["gorillas", "hiking"],
            duration_days=5,
            travel_date=travel_date,
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit,
        payments=[deposit],
        extra_charges=[upgrade],
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1-showcase-noah",
            summary="Pre-departure readiness hub for your 5-day Bwindi Gorilla Trek Classic departing in 14 days.",
            as_of=now,
            generated_at=now,
        ),
        step_entered_at=now - timedelta(days=3),
        created_at=now - timedelta(days=7),
        updated_at=now,
    )


def _build_sofia_post_trip_case(company_id: str, now: datetime) -> SafariCase:
    case_id = SHOWCASE_POST_TRIP_ID
    token = make_proposal_token(case_id, 1)
    proposal, booking = _bwindi_classic_booking(case_id, token, "9459583432b0eb62")
    trip_start = now - timedelta(days=12)
    trip_end = now - timedelta(days=7)
    deposit = PaymentRecord(
        checkout_session_id=f"cs_dep_{case_id}",
        amount=403200,
        currency="USD",
        event_id=f"pay_dep_{case_id}",
        provider="stripe",
        kind="deposit",
        status="confirmed",
    )
    balance = PaymentRecord(
        checkout_session_id=f"cs_bal_{case_id}",
        amount=940800,
        currency="USD",
        event_id=f"pay_bal_{case_id}",
        provider="stripe",
        kind="balance",
        status="confirmed",
    )
    extra_settlement = PaymentRecord(
        id="pay_rec_sf_extra",
        checkout_session_id=f"cs_ext_{case_id}",
        amount=32000,
        currency="USD",
        event_id=f"pay_ext_{case_id}",
        provider="manual",
        kind="extra_settlement",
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
        stage="POST_TRIP",
        added_by="ops@bigtensafaris.com",
        status="settled",
        settled_by_payment_id="pay_rec_sf_extra",
    )
    checklist = [
        ChecklistItem(key="visa", label="Confirm visa / entry requirements for your destination", status="done", note="Uploaded: Uganda Tourist E-Visa", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="vaccinations", label="Confirm required vaccinations and any health prep", status="done", note="Uploaded: Yellow Fever Certificate", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="travel_insurance", label="Purchase travel insurance covering your trip dates", status="done", note="Confirmed prior to departure", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="flight_details", label="Share your international flight details with us", status="done", note="Confirmed prior to departure", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="packing", label="Review the packing list for your safari", status="done", note="Confirmed prior to departure", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="emergency_contact", label="Provide an emergency contact for your trip", status="done", note="Confirmed prior to departure", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="gorilla_permit", label="UWA Bwindi Gorilla Permit", status="done", note="Uploaded: UWA Bwindi Gorilla Permit", updated_at=trip_start, updated_by="client"),
        ChecklistItem(key="trekking_boots", label="Broken-in waterproof trekking boots & garden gloves", status="done", note="Confirmed prior to departure", updated_at=trip_start, updated_by="client"),
    ]
    sighting_specs = [
        ("dd7a22bd-b1bb-4ea6-9f60-4f44760c8755", -0.62, 30.945, 0, ["Burchell's Zebra Crossing at Mburo"], "Day 1: Late-afternoon bush drive overlooking golden acacia plains at Mihingo Lodge."),
        ("58090fe0-7b65-44ec-978e-ac82f501d56b", -0.985, 29.615, 1, ["Kigezi Mist Ridges Above Bwindi"], "Day 2: Misty emerald canopy rolling into the Impenetrable Forest boundary."),
        ("737754d8-1f82-45da-9f69-9c55481e5992", -1.054, 29.702, 2, ["Habituated Silverback Gorilla Family"], "Day 3: Gentle dominant silverback watching quietly as two infants wrestled in bamboo vines."),
        ("8094729e-70ba-4d4f-b50e-7d38acb0d166", -0.92, 29.65, 3, ["Crater Valley Sunset Farewell"], "Day 4: Sunset reflections over the terraced emerald valleys on our return route."),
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
            synced_at=trip_end,
            moment_kind="fauna",
            visibility_scope="private",
            species_slugs=species,
            provenance="Bwindi & Lake Mburo Circuit",
            location_consent=True,
            media_consent=True,
            moderation_status="approved",
            location_precision="exact",
        )
        for sid, lat, lng, offset, species, note in sighting_specs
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
            budget_usd=12000,
            travel_month="jul",
            interests=["gorillas", "photography", "cultural walk"],
            duration_days=5,
            travel_date=trip_start.date(),
        ),
        proposals=[proposal],
        booking=booking,
        payment=deposit,
        payments=[deposit, balance, extra_settlement],
        extra_charges=[spa_charge],
        checklist=checklist,
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1-showcase-sofia",
            summary="Completed 5-day Bwindi Gorilla Trek & Lake Mburo sanctuary journey.",
            as_of=trip_end,
            generated_at=trip_end,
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
        created_at=now - timedelta(days=20),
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


async def ensure_showcase_safari_cases(
    session: AsyncSession,
    *,
    media_storage: MediaStorage | None = None,
    company_id: str = "default",
) -> list[str]:
    """Idempotently create the 3 showcase Safari cases and their sighting photos.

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
