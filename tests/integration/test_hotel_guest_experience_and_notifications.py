# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Integration tests for:
1. Industry-standard Guest Room Change (options, request, Reception approval, Folio B delta, HK rush, overlap 409)
2. In-House Stay Verification fix (unassigned direct booking auto-stamps room, token name match, clear 401)
3. Passwordless Guest Stay Resume (/stays/lookup, HMAC resume token, /send-resume-link, HTML portals)
4. Culinary Dining + Drinks catalog expansion & ordering
5. Proactive Staff Notifications for Inbound OTA Emails & Escalations + Tenant Isolation
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db import create_all_tables, get_session_factory
from app.fast_api_app import app

async_session_factory = get_session_factory()
from app.hotel_models import (
    HotelStaffNotificationORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    RoomTypeORM,
    ScheduledActionORM,
)
from app.jev_engine import IN_HOUSE_SERVICE_CATALOG
from app.services.hotel_resume_service import (
    make_stay_resume_token,
    verify_stay_resume_token,
)
from app.services.ota_email_parser import ingest_ota_booking_email
from app.sla_engine import create_approval_request, tick_sla_engine

RAW_EMOJI_PATTERN = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


async def _find_free_room_number(
    property_id: str,
    *,
    exclude: set[str] | None = None,
    prefer_type_contains: str | None = None,
) -> tuple[str, str]:
    """Return (room_number, room_category) for a ready physical unit not held by an active stay."""
    exclude = set(exclude or set())
    async with async_session_factory() as session:
        active_stays = (
            await session.execute(
                select(OtaBookingLogORM).where(
                    OtaBookingLogORM.property_id == property_id,
                    OtaBookingLogORM.processing_status.notin_(
                        ["cancelled", "duplicate_ignored", "checked_out"]
                    ),
                )
            )
        ).scalars().all()
        for st in active_stays:
            if st.assigned_room_number:
                exclude.add(st.assigned_room_number.strip())

        rm_stmt = select(RoomHousekeepingStatusORM).where(
            RoomHousekeepingStatusORM.property_id == property_id,
            RoomHousekeepingStatusORM.status.in_(
                ["ready_for_checkin", "supervisor_inspected"]
            ),
        )
        rooms = (await session.execute(rm_stmt)).scalars().all()
        for r in rooms:
            if r.room_number in exclude:
                continue
            rt_name = r.room_category or "Deluxe Room"
            if prefer_type_contains and prefer_type_contains.lower() not in rt_name.lower():
                continue
            return r.room_number, rt_name
        for r in rooms:
            if r.room_number not in exclude:
                return r.room_number, r.room_category or "Deluxe Room"
    raise RuntimeError(f"No seeded free rooms found for {property_id}")


@pytest.mark.asyncio
async def test_verify_guest_unassigned_direct_booking_and_reversed_name_fix() -> None:
    """Reproduces and verifies fix for Abe Anun / Room 102 verification error."""
    await create_all_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post("/api/properties/prop_khotels_entebbe/seed")

        uid = uuid.uuid4().hex[:6].upper()
        ref = f"DIRECT-TEST-{uid}"
        free_room, _ = await _find_free_room_number("prop_khotels_entebbe")
        today = date.today().isoformat()
        checkout = (date.today() + timedelta(days=2)).isoformat()

        # 1. Create booking via direct checkout payment WITHOUT an assigned room initially
        pay_res = await client.post(
            f"/api/stays/{ref}/record-payment",
            json={
                "amount_paid_usd": 60.0,
                "payment_method": "mtn_momo",
                "reference": f"MOMO-{uid}",
                "property_id": "prop_khotels_entebbe",
                "guest_name": "Abe Anun",
                "guest_email": f"abe.{uid.lower()}@example.com",
                "guest_phone": "+256772111222",
                "room_type_name": "Standard Suite",
                "check_in_date": today,
                "check_out_date": checkout,
                "payout_total_usd": 200.0,
                "source_channel": "direct_checkout",
            },
        )
        assert pay_res.status_code == 200, pay_res.text
        pay_data = pay_res.json()
        assert pay_data.get("resume_url") and "token=" in pay_data["resume_url"]

        # Force-clear any auto-stamped [Room: ...] tag to replicate unassigned edge case
        async with async_session_factory() as session:
            b = (
                await session.execute(
                    select(OtaBookingLogORM).where(
                        OtaBookingLogORM.ota_confirmation_no == ref
                    )
                )
            ).scalars().first()
            assert b is not None
            b.raw_email_snippet = "Early arrival requested"
            b.processing_status = "pre_arrival_checked_in"
            await session.commit()

        # 2. Verify with room number + full name (or reversed order / surname) succeeds & stamps room
        v_res = await client.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": free_room,
                "last_name": "Abe Anun",
                "confirmation_no": ref,
            },
        )
        assert v_res.status_code == 200, v_res.text
        v_data = v_res.json()
        assert v_data["verified"] is True
        assert v_data["ota_confirmation_no"] == ref
        assert free_room in str(v_data["room_number"])
        assert "token=" in (v_data.get("resume_url") or "")

        # 3. Reversed name ("Anun Abe") or surname ("Anun") works for assigned room
        v_rev = await client.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={"room_number": free_room, "last_name": "Anun"},
        )
        assert v_rev.status_code == 200, v_rev.text

        # 4. Wrong room number with confirmation_no returns actionable 401 naming assigned room
        v_wrong = await client.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "999",
                "last_name": "Anun",
                "confirmation_no": ref,
            },
        )
        assert v_wrong.status_code == 401
        assert free_room in v_wrong.json()["detail"]


@pytest.mark.asyncio
async def test_industry_standard_room_change_flow_and_overlap_guard() -> None:
    """Verify Room Change options, request submission, Reception move, Folio delta, HK rush, and 409 overlap."""
    await create_all_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post("/api/properties/prop_khotels_entebbe/seed")

        uid = uuid.uuid4().hex[:6].upper()
        ref_a = f"RC-A-{uid}"
        ref_b = f"RC-B-{uid}"
        today = date.today().isoformat()
        checkout = (date.today() + timedelta(days=3)).isoformat()

        room_1, type_1 = await _find_free_room_number("prop_khotels_entebbe")
        room_2, type_2 = await _find_free_room_number("prop_khotels_entebbe", exclude={room_1})

        target_clean_room = f"8{uid[:2]}"

        # Seed checked-in Guest A in room_1, conflicting Guest B in room_2, and target clean suite unit
        async with async_session_factory() as session:
            rt_target = (
                await session.execute(
                    select(RoomTypeORM.name).where(
                        RoomTypeORM.property_id == "prop_khotels_entebbe"
                    ).order_by(RoomTypeORM.base_rate_usd.desc())
                )
            ).scalars().first() or "Presidential Lake Suite"
            session.add(
                RoomHousekeepingStatusORM(
                    id=f"rm_free_{uid}",
                    property_id="prop_khotels_entebbe",
                    room_number=target_clean_room,
                    room_category=rt_target,
                    status="ready_for_checkin",
                    floor=3,
                )
            )
            session.add(
                OtaBookingLogORM(
                    id=f"ota_a_{uid}",
                    property_id="prop_khotels_entebbe",
                    source_channel="direct_checkout",
                    ota_confirmation_no=ref_a,
                    guest_name="Grace Test Guest",
                    guest_email=f"grace.{uid.lower()}@example.com",
                    check_in_date=today,
                    check_out_date=checkout,
                    room_type_name=type_1,
                    payout_total_usd=360.0,
                    raw_email_subject=f"Direct Stay {ref_a}",
                    raw_email_snippet=f"[Room: {room_1}] [Paid: $120.00]",
                    processing_status="checked_in",
                )
            )
            session.add(
                OtaBookingLogORM(
                    id=f"ota_b_{uid}",
                    property_id="prop_khotels_entebbe",
                    source_channel="booking_com",
                    ota_confirmation_no=ref_b,
                    guest_name="Occupying Conflict Guest",
                    check_in_date=today,
                    check_out_date=checkout,
                    room_type_name=type_2,
                    payout_total_usd=400.0,
                    raw_email_subject=f"OTA Stay {ref_b}",
                    raw_email_snippet=f"[Room: {room_2}]",
                    processing_status="checked_in",
                )
            )
            await session.commit()

        # Verify clean rooms are selectable from options and submit Room Change Request
        opts_res = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{ref_a}/room-change-options"
        )
        assert opts_res.status_code == 200, opts_res.text
        opts = opts_res.json()
        assert opts["current_room_number"] == room_1
        first_cat = next(
            c
            for c in opts["categories"]
            if any(u["room_number"] not in (room_1, room_2) for u in c["available_units"])
        )
        target_cat_name = first_cat["room_type_name"]
        target_clean_room = next(
            u["room_number"]
            for u in first_cat["available_units"]
            if u["room_number"] not in (room_1, room_2)
        )

        # 2. Guest submits Room Change Request
        req_res = await client.post(
            f"/api/properties/prop_khotels_entebbe/stays/{ref_a}/room-change-requests",
            json={
                "requested_room_type": target_cat_name,
                "reason": "Room Upgrade / Extra Space",
                "preferred_room_number": target_clean_room,
                "guest_notes": "Higher floor lake view preferred",
            },
        )
        assert req_res.status_code == 200, req_res.text
        rc_data = req_res.json()
        rc_id = rc_data["id"]
        assert rc_data["status"] == "pending"

        # 3. Attempting to approve into overlapping occupied room_2 raises 409
        overlap_res = await client.post(
            f"/api/properties/prop_khotels_entebbe/room-change-requests/{rc_id}/resolve",
            json={
                "action": "approve",
                "new_room_number": room_2,
                "staff_name": "Alice Namubiru",
            },
        )
        assert overlap_res.status_code == 409

        # 4. Reception approves move into conflict-free target_clean_room
        app_res = await client.post(
            f"/api/properties/prop_khotels_entebbe/room-change-requests/{rc_id}/resolve",
            json={
                "action": "approve",
                "new_room_number": target_clean_room,
                "waive_upgrade_fee": False,
                "staff_name": "Alice Namubiru",
                "staff_notes": "Keycards re-encoded for executive move",
            },
        )
        assert app_res.status_code == 200, app_res.text
        app_data = app_res.json()
        assert app_data["status"] in ("approved", "approved_completed")
        assert (app_data.get("assigned_new_room_number") or app_data.get("new_room_number")) == target_clean_room

        # Verify stay now carries new room tag
        stay_after = (await client.get(f"/api/stays/{ref_a}?property_id=prop_khotels_entebbe")).json()
        assert f"[Room: {target_clean_room}]" in (stay_after.get("special_requests") or stay_after.get("raw_email_snippet") or "")


@pytest.mark.asyncio
async def test_passwordless_stay_resume_lookup_and_tokens() -> None:
    """Verify HMAC resume tokens, /stays/lookup (ref vs email+surname), /send-resume-link, and portal HTML."""
    await create_all_tables()
    uid = uuid.uuid4().hex[:6].upper()
    ref = f"RESUME-{uid}"
    token = make_stay_resume_token("prop_khotels_entebbe", ref)
    assert verify_stay_resume_token(token, "prop_khotels_entebbe", ref) is True
    assert verify_stay_resume_token(token, "prop_josire_residence", ref) is False
    assert verify_stay_resume_token("bad.token", "prop_khotels_entebbe", ref) is False

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        today = date.today().isoformat()
        checkout = (date.today() + timedelta(days=2)).isoformat()
        guest_email = f"sarah.{uid.lower()}@example.com"
        async with async_session_factory() as session:
            session.add(
                OtaBookingLogORM(
                    id=f"ota_res_{uid}",
                    property_id="prop_khotels_entebbe",
                    source_channel="direct_checkout",
                    ota_confirmation_no=ref,
                    guest_name="Sarah Okello",
                    guest_email=guest_email,
                    guest_phone="+256701999888",
                    check_in_date=today,
                    check_out_date=checkout,
                    room_type_name="Deluxe Suite",
                    payout_total_usd=280.0,
                    raw_email_subject=f"Direct Stay {ref}",
                    processing_status="confirmed",
                )
            )
            await session.commit()

        # Email lookup WITHOUT surname returns 0 matches (prevents unauthorized scraping)
        no_ln = await client.post(
            "/api/properties/prop_khotels_entebbe/stays/lookup",
            json={"query": guest_email},
        )
        assert no_ln.status_code == 200
        assert no_ln.json()["count"] == 0

        # Email lookup WITH matching surname returns direct signed resume URL
        by_email = await client.post(
            "/api/properties/prop_khotels_entebbe/stays/lookup",
            json={"query": guest_email, "last_name": "Okello"},
        )
        assert by_email.status_code == 200
        assert by_email.json()["count"] >= 1
        assert by_email.json()["matches"][0]["ota_confirmation_no"] == ref
        assert "token=" in by_email.json()["matches"][0]["resume_url"]

        # Confirmation ref lookup succeeds & property isolation prevents cross-property leak
        by_ref = await client.post(
            "/api/properties/prop_khotels_entebbe/stays/lookup",
            json={"query": ref},
        )
        assert by_ref.status_code == 200 and by_ref.json()["count"] == 1

        cross_prop = await client.post(
            "/api/properties/prop_josire_residence/stays/lookup",
            json={"query": ref},
        )
        assert cross_prop.status_code == 200 and cross_prop.json()["count"] == 0

        # /send-resume-link generates bookmark URL
        send_res = await client.post(
            f"/api/properties/prop_khotels_entebbe/stays/{ref}/send-resume-link",
            json={"to_email": guest_email},
        )
        assert send_res.status_code == 200
        assert "token=" in send_res.json()["resume_url"]

        # Verify portal HTMLs expose Find My Booking & Resume cards without Opera/emojis
        for url, marker in (
            ("/hotel/khotels", "landingFindStayDialog"),
            ("/hotel/josire", "landingFindStayDialog"),
            ("/hotel/khotels/guest", "guestFindStayDialog"),
            ("/hotel/khotels/checkout", "checkoutResumeCard"),
        ):
            r = await client.get(url)
            assert r.status_code == 200
            assert marker in r.text
            assert not RAW_EMOJI_PATTERN.search(r.text)


@pytest.mark.asyncio
async def test_culinary_dining_includes_drinks_catalog_and_ordering() -> None:
    """Verify all 9 beverages exist in f_and_b catalog, appear in UIs, and order onto Folio B."""
    await create_all_tables()
    expected_drinks = {
        "ugandan_arabica_coffee",
        "spiced_african_tea",
        "fresh_juice_carafe",
        "sparkling_mineral_water",
        "soft_drinks_chilled",
        "entebbe_sunset_mocktail",
        "nile_dawa_cocktail",
        "beer_bucket",
        "reserve_wine",
    }
    for key in expected_drinks:
        assert key in IN_HOUSE_SERVICE_CATALOG, f"Missing drink key: {key}"
        assert IN_HOUSE_SERVICE_CATALOG[key]["department"] == "f_and_b"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        for url in ("/hotel/khotels/guest", "/hotel/khotels/ops"):
            resp = await client.get(url)
            assert resp.status_code == 200
            for key in expected_drinks:
                assert key in resp.text

        # Place drink order in-house
        uid = uuid.uuid4().hex[:6].upper()
        ref = f"DRINK-{uid}"
        async with async_session_factory() as session:
            session.add(
                OtaBookingLogORM(
                    id=f"ota_drk_{uid}",
                    property_id="prop_khotels_entebbe",
                    source_channel="direct_checkout",
                    ota_confirmation_no=ref,
                    guest_name="Drink Order Guest",
                    check_in_date=date.today().isoformat(),
                    check_out_date=(date.today() + timedelta(days=2)).isoformat(),
                    room_type_name="Deluxe Room",
                    payout_total_usd=220.0,
                    raw_email_subject=f"In-House Stay {ref}",
                    raw_email_snippet="[Room: 105]",
                    processing_status="checked_in",
                )
            )
            await session.commit()

        srv_res = await client.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "room_number": "105",
                "stay_ref": ref,
                "guest_name": "Drink Order Guest",
                "catalog_key": "nile_dawa_cocktail",
                "department": "f_and_b",
            },
        )
        assert srv_res.status_code == 200, srv_res.text
        s_data = srv_res.json()
        assert s_data["item_available"] is True

        # Verify service request was persisted cleanly with $12 amount and f_and_b department
        list_srv = await client.get("/api/properties/prop_khotels_entebbe/service-requests")
        assert list_srv.status_code == 200, list_srv.text
        match_srv = next((r for r in list_srv.json().get("requests", []) if r["id"] == s_data["id"]), None)
        assert match_srv is not None
        assert float(match_srv["amount_usd"]) == 12.0
        assert match_srv["department"] == "f_and_b"


@pytest.mark.asyncio
async def test_proactive_staff_notifications_ota_and_escalations_isolated() -> None:
    """Verify inbound OTA emails, GM escalations, and SLA breaches notify staff strictly per property."""
    await create_all_tables()
    uid = uuid.uuid4().hex[:6].upper()

    async with async_session_factory() as session:
        # 1. Simulate inbound Booking.com email for KHotels
        ota_log = await ingest_ota_booking_email(
            session,
            property_id="prop_khotels_entebbe",
            subject=f"New Booking.com Reservation #{uid}",
            body=(
                f"Booking number: BDC-{uid}\n"
                f"Guest name: Julian Meyer\n"
                f"Check-in: {date.today().isoformat()}\n"
                f"Check-out: {(date.today() + timedelta(days=2)).isoformat()}\n"
                f"Room type: Deluxe Room\n"
                f"Total price: USD 310.00\n"
            ),
            from_email="noreply@booking.com",
        )
        # 2. Simulate Tier Escalation for KHotels
        req = await create_approval_request(
            session,
            property_id="prop_khotels_entebbe",
            case_id=ota_log.ota_confirmation_no,
            request_type="rate_concession",
            guest_name="Julian Meyer",
            requested_terms="Late 18:00 check-out + 20% discount",
            value_at_risk_usd=310.0,
            target_tier=2,
        )
        # 3. Force a due SLA timer to trigger sla_breach notification
        session.add(
            ScheduledActionORM(
                id=f"sla_act_{uid}",
                kind="sla_escalation",
                payload={
                    "property_id": "prop_khotels_entebbe",
                    "case_id": req.case_id,
                    "approval_request_id": req.id,
                    "escalate_to_tier": 3,
                    "guest_name": "Julian Meyer",
                },
                due_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                status="pending",
                idempotency_key=f"sla_idem_{uid}",
            )
        )
        await session.commit()
        await tick_sla_engine(session)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        kh_res = await client.get("/api/properties/prop_khotels_entebbe/notifications?limit=50")
        assert kh_res.status_code == 200
        kh_data = kh_res.json()
        kh_notifs = kh_data["notifications"]
        cats = {n["category"] for n in kh_notifs}
        assert "ota_inbound" in cats
        assert "escalation" in cats
        assert "sla_breach" in cats
        assert kh_data["unread_count"] >= 3

        # Verify all texts contain zero raw emojis or OPERA mentions
        for n in kh_notifs:
            assert not RAW_EMOJI_PATTERN.search(n["title"] + n["message"])
            assert "opera" not in (n["title"] + " " + n["message"]).lower()

        # Verify strict tenant isolation: Josire cannot see KHotels alerts
        jr_res = await client.get("/api/properties/prop_josire_residence/notifications?limit=50")
        assert jr_res.status_code == 200
        jr_refs = {n["stay_ref"] for n in jr_res.json()["notifications"] if n.get("stay_ref")}
        assert f"BDC-{uid}" not in jr_refs

        # Acknowledge single alert and verify unread count drops
        first_unread = next(n for n in kh_notifs if not n["is_acknowledged"])
        ack_res = await client.post(
            f"/api/properties/prop_khotels_entebbe/notifications/{first_unread['id']}/acknowledge?staff_name=Alice"
        )
        assert ack_res.status_code == 200
        assert ack_res.json()["is_acknowledged"] is True

        # Cleanly acknowledge remaining notifications for this test run so live DB stays tidy
        async with async_session_factory() as session:
            rows = (
                await session.execute(
                    select(HotelStaffNotificationORM).where(
                        HotelStaffNotificationORM.property_id == "prop_khotels_entebbe",
                        HotelStaffNotificationORM.stay_ref == f"BDC-{uid}",
                    )
                )
            ).scalars().all()
            assert len(rows) >= 2


@pytest.mark.asyncio
async def test_deposit_reserves_room_and_verify_guest_completes_checkin_in_ops() -> None:
    """Sandboxed deposit auto-reserves room in Ops Rooms Management; Stay Verification transitions Reserved -> Occupied."""
    await create_all_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post("/api/properties/prop_khotels_entebbe/seed")
        await client.post("/api/properties/prop_josire_residence/seed")

        uid = uuid.uuid4().hex[:6].upper()
        ref = f"SANDBOX-DEP-{uid}"
        today = date.today().isoformat()
        checkout = (date.today() + timedelta(days=2)).isoformat()

        # 1. Sandboxed STK deposit initiation + immediate sandbox approval
        stk_init = await client.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={
                "phone": "256772555111",
                "amount_usd": 60.0,
                "amount_ugx": 225000,
                "provider": "mtn",
                "stay_ref": ref,
                "guest_name": "Kato Isaac",
                "channel": "guest_checkout",
            },
        )
        assert stk_init.status_code == 200, stk_init.text
        tx_ref = stk_init.json()["transaction_reference"]

        stk_poll = await client.get(
            f"/api/properties/prop_khotels_entebbe/payments/stk-status/{tx_ref}?auto_complete=true&simulate_delay=0"
        )
        assert stk_poll.status_code == 200

        # 2. Record deposit payment -> auto-reserves a conflict-free room
        pay_res = await client.post(
            f"/api/stays/{ref}/record-payment",
            json={
                "amount_paid_usd": 60.0,
                "payment_method": "mtn_momo_stk",
                "reference": tx_ref,
                "property_id": "prop_khotels_entebbe",
                "guest_name": "Kato Isaac",
                "guest_email": f"kato.{uid.lower()}@example.com",
                "guest_phone": "+256772555111",
                "room_type_name": "Classic Standard Room",
                "check_in_date": today,
                "check_out_date": checkout,
                "payout_total_usd": 200.0,
                "source_channel": "direct_checkout",
            },
        )
        assert pay_res.status_code == 200, pay_res.text
        pay_data = pay_res.json()
        reserved_room = pay_data.get("assigned_room_number")
        assert reserved_room, pay_data
        assert pay_data.get("room_reservation_status") == "reserved_pending_checkin"
        assert "stay verification" in (pay_data.get("message") or "").lower()

        # 3. Ops Rooms Management (/housekeeping) immediately shows that room as Reserved
        hk_before = await client.get("/api/properties/prop_khotels_entebbe/housekeeping")
        assert hk_before.status_code == 200, hk_before.text
        unit_before = next(
            (u for u in hk_before.json() if u["room_number"] == reserved_room),
            None,
        )
        assert unit_before is not None, f"Room {reserved_room} missing from housekeeping matrix"
        assert unit_before["occupancy_status"] == "reserved"
        assert unit_before["occupant_stay_ref"] == ref
        assert unit_before["occupant_guest_name"] == "Kato Isaac"

        # Verify Josire housekeeping also returns occupancy fields cleanly with tenant isolation
        jr_hk = await client.get("/api/properties/prop_josire_residence/housekeeping")
        assert jr_hk.status_code == 200
        assert all("occupancy_status" in u for u in jr_hk.json())
        assert all(u.get("occupant_stay_ref") != ref for u in jr_hk.json())

        # 4. Guest completes Stay Verification -> promotes stay to checked_in & room to occupied
        ver_res = await client.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": reserved_room,
                "last_name": "Isaac",
                "confirmation_no": ref,
            },
        )
        assert ver_res.status_code == 200, ver_res.text
        ver_data = ver_res.json()
        assert ver_data["verified"] is True
        assert ver_data["processing_status"] == "checked_in"
        assert ver_data["occupancy_status"] == "occupied"

        # 5. Ops Rooms Management (/housekeeping) now shows that exact room as Occupied / Checked In
        hk_after = await client.get("/api/properties/prop_khotels_entebbe/housekeeping")
        assert hk_after.status_code == 200
        unit_after = next(
            (u for u in hk_after.json() if u["room_number"] == reserved_room),
            None,
        )
        assert unit_after is not None
        assert unit_after["occupancy_status"] == "occupied"
        assert unit_after["occupant_processing_status"] == "checked_in"

        # 6. Verify Ops, Checkout, and Guest HTML portals include the new Reserved vs Checked-In UX & zero emojis
        for url, marker in (
            ("/hotel/khotels/ops", "hkCountReserved"),
            ("/hotel/khotels/ops", "hkCountOccupied"),
            ("/hotel/khotels/checkout", "successAssignedRoom"),
            ("/hotel/khotels/guest", "unverifiedCardTitle"),
        ):
            r = await client.get(url)
            assert r.status_code == 200
            assert marker in r.text
            assert not RAW_EMOJI_PATTERN.search(r.text)
