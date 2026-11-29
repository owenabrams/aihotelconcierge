# Copyright 2026 Safari Client Onboarding
# SPDX-License-Identifier: Apache-2.0
"""Phase 2 integration suite: Biome-aware Multi-Kind Moments, Park Trail Pulse,
Live Trail Companions & 'We Met Here' durable encounter logging.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.db import CaseRepository, session_scope
from app.journey_story import build_journey_story
from app.memoir import _build_trip_stats
from app.presence.models import PresenceExclusionZoneORM
from app.settings import get_settings
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    ClientProfile,
    ItineraryDaySnapshot,
    SafariCase,
    SafariJourneyStep,
    SightingRecord,
    TripPreferences,
)

pytestmark = pytest.mark.asyncio


def _make_in_trip_case(
    case_id: str,
    *,
    name: str,
    email: str,
    package_id: str,
    park: str,
    sharing_enabled: bool = True,
    sharing_scope: str = "trackers",
    lat: float = 0.3802,
    lng: float = 29.8920,
) -> SafariCase:
    now = datetime.now(timezone.utc)
    lodge = BookingLodgeSnapshot(
        id=f"lodge-{case_id}",
        name="Bujuku Hut",
        park=park,
        nights=2,
        lat=lat,
        lng=lng,
    )
    return SafariCase(
        id=case_id,
        user_id=f"user-{case_id}",
        company_id=get_settings().DEFAULT_COMPANY_ID,
        current_step=SafariJourneyStep.IN_TRIP,
        trip_started_at=now - timedelta(days=2),
        client=ClientProfile(name=name, email=email, phone="+256 700 111 222", country="Sweden"),
        preferences=TripPreferences(travel_date=(now - timedelta(days=2)).date(), duration_days=8),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id=package_id,
            package_name="Rwenzori Central Circuit",
            price_usd=6500.0,
            duration_days=8,
            lodges=[lodge],
            itinerary=[ItineraryDaySnapshot(day_number=1, headline="Day 1", location=park, lodge=lodge)],
        ),
        location_sharing_enabled=sharing_enabled,
        location_sharing_scope=sharing_scope,
        location_trail=[{"lat": lat, "lng": lng, "ts": now.isoformat()}],
    )


async def test_sighting_sync_persists_multi_kind_fields_and_clamps_person_met_from_pulse(
    api_client,
) -> None:
    case_a = _make_in_trip_case(
        "phase2-case-a",
        name="Clara Lindqvist",
        email="clara@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
    )
    async with session_scope() as session:
        await CaseRepository(session).create(case_a)
        await session.commit()

    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Flora moment shared to Park Trail Pulse persists moment_kind, elevation_m, and visibility_scope
    flora_id = str(uuid.uuid4())
    flora_payload = {
        "sighting_id": flora_id,
        "captured_at": now_iso,
        "note": "Giant Lobelia grove beside Irene Lakes tarn",
        "lat": 0.3822,
        "lng": 29.9035,
        "location_consent": True,
        "moment_kind": "flora",
        "visibility_scope": "trail_pulse",
        "elevation_m": 3890.0,
        "species_slugs": ["giant_lobelia"],
        "share_with_trackers": True,
    }
    res_flora = await api_client.post(
        "/api/cases/phase2-case-a/sightings",
        data={"payload": json.dumps(flora_payload)},
    )
    assert res_flora.status_code == 200, res_flora.text
    synced_flora = res_flora.json()["case"]["sightings"][-1]
    assert synced_flora["moment_kind"] == "flora"
    assert synced_flora["visibility_scope"] == "trail_pulse"
    assert synced_flora["elevation_m"] == 3890.0

    # 2. person_met requesting trail_pulse is server-clamped to private and omitted from tracker-sightings
    person_id = str(uuid.uuid4())
    person_payload = {
        "sighting_id": person_id,
        "captured_at": now_iso,
        "note": "Met Dr. Alistair & Elena by the Bujuku stove",
        "lat": 0.3802,
        "lng": 29.8920,
        "location_consent": True,
        "moment_kind": "person_met",
        "visibility_scope": "trail_pulse",
        "person_name": "Dr. Alistair & Elena",
        "person_role": "fellow_traveler",
        "share_with_trackers": True,
    }
    res_person = await api_client.post(
        "/api/cases/phase2-case-a/sightings",
        data={"payload": json.dumps(person_payload)},
    )
    assert res_person.status_code == 200, res_person.text
    person_row = next(s for s in res_person.json()["case"]["sightings"] if s["id"] == person_id)
    assert person_row["visibility_scope"] == "private"
    assert "tracker_shared" not in person_row["tags"]

    pulse = await api_client.get("/api/cases/phase2-case-a/tracker-sightings?hours=72")
    assert pulse.status_code == 200
    pulse_ids = {item["id"] for item in pulse.json()["sightings"]}
    assert flora_id in pulse_ids
    assert person_id not in pulse_ids


async def test_trail_pulse_protects_sensitive_species_and_ranks_same_circuit(
    api_client,
) -> None:
    now = datetime.now(timezone.utc)
    caller = _make_in_trip_case(
        "pulse-caller",
        name="Clara",
        email="caller@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
    )
    same_circuit_peer = _make_in_trip_case(
        "pulse-rw-peer",
        name="Alistair",
        email="alistair@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
    )
    same_circuit_peer.sightings = [
        SightingRecord(
            id=str(uuid.uuid4()),
            captured_at=now - timedelta(hours=4),
            note="Ruwenzori Turaco perched above boardwalk",
            lat=0.35412,
            lng=29.98812,
            moment_kind="fauna",
            visibility_scope="trail_pulse",
            species_slugs=["ruwenzori_turaco"],
            tags=["tracker_shared"],
            provenance="Rwenzori Central Circuit",
            location_consent=True,
        )
    ]

    gorilla_peer = _make_in_trip_case(
        "pulse-bwindi-peer",
        name="Daniel",
        email="daniel@example.com",
        package_id="ug-bwindi-gorilla-classic-5d",
        park="Bwindi Impenetrable Forest",
        lat=-1.05432,
        lng=29.70234,
    )
    gorilla_peer.sightings = [
        SightingRecord(
            id=str(uuid.uuid4()),
            captured_at=now - timedelta(minutes=30),
            note="Mountain gorilla silverback group foraging",
            lat=-1.05432,
            lng=29.70234,
            moment_kind="fauna",
            visibility_scope="trail_pulse",
            species_slugs=["mountain_gorilla"],
            tags=["tracker_shared", "sensitive_species_sector_only"],
            provenance="Bwindi Impenetrable Forest",
            location_consent=True,
        )
    ]

    async with session_scope() as session:
        repo = CaseRepository(session)
        await repo.create(caller)
        await repo.create(same_circuit_peer)
        await repo.create(gorilla_peer)
        await session.commit()

    res = await api_client.get("/api/cases/pulse-caller/tracker-sightings?hours=72")
    assert res.status_code == 200, res.text
    rows = res.json()["sightings"]
    assert len(rows) == 2
    # Same-circuit Rwenzori sighting ranks ahead of newer Bwindi sighting
    assert rows[0]["same_circuit"] is True
    assert rows[0]["moment_kind"] == "fauna"
    assert rows[0]["photo_url"] is None  # never exposes another traveler's gated photo URL
    # Sensitive gorilla coordinates are coarsened to 1 decimal place (~11 km sector)
    gorilla_row = rows[1]
    assert gorilla_row["same_circuit"] is False
    assert gorilla_row["sensitive_protected"] is True
    assert gorilla_row["location_precision"] == "sector_only"
    assert gorilla_row["lat"] == round(-1.05432, 1)
    assert gorilla_row["lng"] == round(29.70234, 1)


async def test_trail_companions_respects_opt_in_and_exclusion_zones_without_pii(
    api_client,
) -> None:
    caller = _make_in_trip_case(
        "comp-caller",
        name="Clara Lindqvist",
        email="clara@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
    )
    opted_in_peer = _make_in_trip_case(
        "comp-visible",
        name="Alistair Smith",
        email="secret-alistair@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
        sharing_enabled=True,
        sharing_scope="trackers",
        lat=0.384129,
        lng=29.878123,
    )
    private_peer = _make_in_trip_case(
        "comp-hidden-scope",
        name="Private Guest",
        email="private@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
        sharing_enabled=True,
        sharing_scope="guide",
        lat=0.3700,
        lng=29.9200,
    )
    excluded_zone_peer = _make_in_trip_case(
        "comp-excluded",
        name="Lodge Guest",
        email="lodge@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
        sharing_enabled=True,
        sharing_scope="trackers",
        lat=0.3486,
        lng=30.0250,
    )

    async with session_scope() as session:
        repo = CaseRepository(session)
        await repo.create(caller)
        await repo.create(opted_in_peer)
        await repo.create(private_peer)
        await repo.create(excluded_zone_peer)
        session.add(
            PresenceExclusionZoneORM(
                id="zone-nyakalengija",
                tenant_id=get_settings().DEFAULT_COMPANY_ID,
                label="Nyakalengija Basecamp Sanctuary",
                category="lodge",
                lat=0.3486,
                lng=30.0250,
                radius_m=500.0,
                active=True,
            )
        )
        await session.commit()

    res = await api_client.get("/api/cases/comp-caller/trail-companions")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == 1
    comp = body["companions"][0]
    assert comp["same_circuit"] is True
    assert comp["can_meet_here"] is True
    assert comp["lat"] == round(0.384129, 3)
    assert comp["lng"] == round(29.878123, 3)
    # Zero PII leakage
    raw_dump = json.dumps(body)
    assert "secret-alistair@example.com" not in raw_dump
    assert "comp-visible" not in raw_dump
    assert "+256" not in raw_dump


async def test_we_met_here_encounter_requires_consent_and_records_durable_moment(
    api_client,
) -> None:
    caller = _make_in_trip_case(
        "enc-caller",
        name="Clara Lindqvist",
        email="clara@example.com",
        package_id="ug-rwenzori-margherita-summit-8d",
        park="Rwenzori Mountains",
    )
    async with session_scope() as session:
        await CaseRepository(session).create(caller)
        await session.commit()

    # Unconsented encounter rejected with 422
    bad = await api_client.post(
        "/api/cases/enc-caller/encounters",
        json={
            "person_name": "Guide Samuel",
            "person_role": "guide",
            "consent_confirmed": False,
        },
    )
    assert bad.status_code == 422

    # Consented encounter persisted cleanly and surfaced in story & memoir stats
    ok = await api_client.post(
        "/api/cases/enc-caller/encounters",
        json={
            "person_name": "Guide Samuel",
            "person_role": "guide",
            "note": "Identified Lobelia deckenii near Lower Bigo Bog boardwalk.",
            "lat": 0.3750,
            "lng": 29.9150,
            "elevation_m": 3505.0,
            "location_label": "Lower Bigo Bog (3,505m)",
            "consent_confirmed": True,
            "visibility_scope": "private",
        },
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()
    assert data["encounter_id"]
    enc_row = data["case"]["sightings"][-1]
    assert enc_row["moment_kind"] == "person_met"
    assert enc_row["person_name"] == "Guide Samuel"
    assert enc_row["person_role"] == "guide"
    assert enc_row["species_slugs"] == []
    assert enc_row["visibility_scope"] == "private"

    # Verify story item projection + memoir stats
    async with session_scope() as session:
        loaded = await CaseRepository(session).get("enc-caller")
        assert loaded is not None
        story = build_journey_story(loaded, [])
        sighting_items = [it for it in story.items if it.kind == "sighting"]
        assert sighting_items[-1].moment_kind == "person_met"
        assert sighting_items[-1].title == "Met Guide Samuel"
        stats = _build_trip_stats(loaded, loaded.sightings)
        assert stats["people_met_count"] == 1
        assert stats["species_count"] == 0
