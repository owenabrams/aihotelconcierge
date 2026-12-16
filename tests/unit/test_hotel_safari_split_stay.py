from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db import session_scope
from app.fast_api_app import app
from app.hotel_models import FolioChargeRecordORM, OtaBookingLogORM
from app.state_schema import CaseEventORM, CaseORM


def _cleanup_test_booking(stay_ref: str, return_ref: str | None, case_id: str | None) -> None:
    import asyncio

    async def _run() -> None:
        refs = [r for r in (stay_ref, return_ref) if r]
        async with session_scope() as session:
            if refs:
                await session.execute(
                    delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref.in_(refs))
                )
                await session.execute(
                    delete(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no.in_(refs))
                )
            if case_id:
                await session.execute(delete(CaseEventORM).where(CaseEventORM.case_id == case_id))
                await session.execute(delete(CaseORM).where(CaseORM.id == case_id))
            await session.commit()

    asyncio.run(_run())


def test_split_stay_khotels_and_josire_end_to_end_journey():
    arrival_date = (datetime.now(timezone.utc).date() + timedelta(days=20)).isoformat()
    created_cleanup: list[tuple[str, str | None, str | None]] = []

    try:
        with TestClient(app) as client:
            for prop_id, stay_prefix, guest_name, guest_email, guest_phone in (
                (
                    "prop_khotels_entebbe",
                    f"KHE-SPLIT-{uuid.uuid4().hex[:6].upper()}",
                    "Amara Osei",
                    "amara.osei@example.com",
                    "+44 7700 900441",
                ),
                (
                    "prop_josire_residence",
                    f"JSR-SPLIT-{uuid.uuid4().hex[:6].upper()}",
                    "Daniel Lindqvist",
                    "daniel.lindqvist@example.com",
                    "+46 70 555 0199",
                ),
            ):
                # Look up a genuine room on that property so Josire uses Josire pricing, not KHotels
                landing = client.get(f"/api/properties/{prop_id}/landing")
                assert landing.status_code == 200
                landing_data = landing.json()
                first_room = landing_data["rooms"][0]

                res = client.post(
                    "/api/hotel/composite-safari-staging",
                    json={
                        "property_id": prop_id,
                        "stay_ref": stay_prefix,
                        "guest_name": guest_name,
                        "guest_email": guest_email,
                        "guest_phone": guest_phone,
                        "room_code": first_room["code"],
                        "room_name": first_room["name"],
                        "staging_mode": "1_pre_1_post",
                        "staging_nights": 2,
                        "adults": 2,
                        "check_in_date": arrival_date,
                        "safari_package_id": "ug-bwindi-gorilla-classic-5d",
                        "payment_method": "card_stripe",
                    },
                )
                assert res.status_code == 200, res.text
                body = res.json()
                safari_case_id = body["safari_case_id"]
                return_ref = body["return_stay_ref"]
                created_cleanup.append((stay_prefix, return_ref, safari_case_id))

                # 1. Verify split-stay Leg 1 & Leg 2 do NOT block nights during the safari
                assert return_ref == f"{stay_prefix}-RET"
                legs = body["schedule_1_hotel_staging_invoice"]["legs"]
                assert len(legs) == 2
                leg1, leg2 = legs[0], legs[1]
                assert leg1["check_in_date"] == arrival_date
                leg1_out = date.fromisoformat(leg1["check_out_date"])
                assert leg1_out == date.fromisoformat(arrival_date) + timedelta(days=1)
                upcountry_nights = body["schedule_2_safari_outfitter_invoice"]["upcountry_lodge_nights"]
                leg2_in = date.fromisoformat(leg2["check_in_date"])
                leg2_out = date.fromisoformat(leg2["check_out_date"])
                assert leg2_in == leg1_out + timedelta(days=upcountry_nights)
                assert leg2_out == leg2_in + timedelta(days=1)

                # Property-specific room rate & room name were respected
                assert body["schedule_1_hotel_staging_invoice"]["room_name"] == first_room["name"]

                # 2. Verify GET /api/stays/{ref} surfaces safari_portal_url and split_stay_legs
                stay_resp = client.get(f"/api/stays/{stay_prefix}?property_id={prop_id}")
                assert stay_resp.status_code == 200
                stay_json = stay_resp.json()
                assert stay_json["safari_case_id"] == safari_case_id
                assert stay_json["safari_portal_url"]
                assert len(stay_json["split_stay_legs"]) == 2
                assert stay_json["guest_email"] == guest_email

                # 3. Parse tokenized portal URL & exercise full Safari PRE_DEPARTURE -> IN_TRIP -> sighting flow
                portal_url = body["safari_portal_url"]
                assert portal_url.startswith("/client/?case_id=")
                qs = parse_qs(urlparse(portal_url).query)
                assert qs["case_id"][0] == safari_case_id
                token = qs["t"][0]

                case_resp = client.get(f"/api/cases/{safari_case_id}?t={token}")
                assert case_resp.status_code == 200
                case_data = case_resp.json()["case"]
                assert case_data["current_step"] == "PRE_DEPARTURE"
                assert case_data["client"]["email"] == guest_email
                assert case_data["client"]["phone"] == guest_phone
                assert case_data["booking"]["itinerary"], "Itinerary days must be populated"
                assert all(day.get("date") for day in case_data["booking"]["itinerary"])
                assert any(
                    lodge.get("lat") is not None and lodge.get("lng") is not None
                    for lodge in (case_data["booking"].get("lodges") or [])
                )
                assert len(case_data.get("payments") or []) >= 1

                # Map config ready for live trail map
                mc_resp = client.get(f"/api/cases/{safari_case_id}/map-config?t={token}")
                assert mc_resp.status_code == 200
                assert mc_resp.json()["immersiveEnabled"] is True

                # Advance travel date to today to simulate departure morning, start trip & log a sighting
                td_resp = client.put(
                    f"/api/cases/{safari_case_id}/travel-date?t={token}",
                    json={"travel_date": datetime.now(timezone.utc).date().isoformat()},
                )
                assert td_resp.status_code == 200, td_resp.text
                start_resp = client.post(f"/api/cases/{safari_case_id}/start-trip?t={token}")
                assert start_resp.status_code == 200, start_resp.text
                assert start_resp.json()["case"]["current_step"] == "IN_TRIP"

                sighting_payload = json.dumps(
                    {
                        "sighting_id": str(uuid.uuid4()),
                        "captured_at": datetime.now(timezone.utc).isoformat(),
                        "note": "Silverback gorilla family crossing misty Buhoma ridge",
                        "lat": -1.0285,
                        "lng": 29.6152,
                    }
                )
                sight_resp = client.post(
                    f"/api/cases/{safari_case_id}/sightings?t={token}",
                    data={"payload": sighting_payload},
                )
                assert sight_resp.status_code == 200, sight_resp.text
                assert len(sight_resp.json()["case"]["sightings"]) == 1

                # Return hotel leg exists in DB with post_safari_return dates
                ret_resp = client.get(f"/api/stays/{return_ref}?property_id={prop_id}")
                assert ret_resp.status_code == 200
                assert ret_resp.json()["check_in_date"] == leg2["check_in_date"]
                assert ret_resp.json()["check_out_date"] == leg2["check_out_date"]
    finally:
        for stay_ref, ret_ref, cid in created_cleanup:
            _cleanup_test_booking(stay_ref, ret_ref, cid)
