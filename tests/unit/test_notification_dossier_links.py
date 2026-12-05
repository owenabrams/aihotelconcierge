"""Unit & integration tests ensuring every Hotel Ops notification link opens its respective Guest Dossier."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_models import (
    ApprovalRequestORM,
    GuestServiceRequestORM,
    HotelStaffNotificationORM,
    OtaBookingLogORM,
)
from app.hotel_seed import ensure_hotel_seed_data
from app.services.hotel_notification_service import dispatch_staff_notification, serialize_notification
from app.settings import get_settings


@pytest.mark.asyncio
async def test_notification_stale_hcase_and_approval_id_resolve_dossier():
    """Verify notifications with synthetic/stale stay_ref resolve to the linked dossier and set dossier_ref."""
    await create_all_tables()
    settings = get_settings()
    suffix = uuid.uuid4().hex[:8]
    appr_id = f"appr_notif_{suffix}"
    stale_hcase_ref = f"hcase_khotels_entebbe_guest_{suffix}"

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        session.add(
            ApprovalRequestORM(
                id=appr_id,
                property_id="prop_khotels_entebbe",
                case_id=f"stay_direct_clk_{suffix}",
                request_type="discount_negotiation",
                requested_by="AI Concierge",
                current_tier=2,
                current_assignee_role="General Manager",
                current_assignee_name="Mr Kash",
                guest_name="Oling Test Guest",
                requested_terms="10% corporate concession +256772112233",
                value_at_risk_usd=360.0,
                status="pending",
                due_at=datetime.now(timezone.utc),
            )
        )
        await session.flush()

        dispatched = await dispatch_staff_notification(
            session,
            "prop_khotels_entebbe",
            category="escalation",
            severity="critical",
            title=f"Tier 2 Escalation: Oling {suffix}",
            message="Discount Negotiation ($360.00)",
            stay_ref=stale_hcase_ref,
            approval_id=appr_id,
            source_channel="AI Concierge",
            notify_email=False,
            commit=True,
        )
        assert dispatched["dossier_ref"] == appr_id
        assert quote(f"open_dossier={appr_id}", safe="") in (dispatched["whatsapp_alert_url"] or "")

        notif_row = await session.get(HotelStaffNotificationORM, dispatched["id"])
        assert notif_row is not None
        assert serialize_notification(notif_row)["dossier_ref"] == appr_id

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for lookup_key in (stale_hcase_ref, appr_id, dispatched["id"]):
            res = await client.get(f"/api/guests/dossier/{lookup_key}")
            assert res.status_code == 200, (lookup_key, res.text)
            payload = res.json()
            assert payload["guest_name"] == "Oling Test Guest"
            assert payload["property_id"] == "prop_khotels_entebbe"
            assert payload["negotiation"]["approval_id"] == appr_id


@pytest.mark.asyncio
async def test_service_request_only_notification_resolves_dossier_without_ota_booking():
    """Verify an in-house service request escalation (no OTA booking or approval row) opens a 200 dossier."""
    await create_all_tables()
    settings = get_settings()
    suffix = uuid.uuid4().hex[:8]
    srv_id = f"srv_{suffix}"
    hcase_ref = f"hcase_khotels_entebbe_room998_{suffix}"

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        session.add(
            GuestServiceRequestORM(
                id=srv_id,
                property_id="prop_khotels_entebbe",
                stay_ref=hcase_ref,
                guest_name="Room 998 Visitor",
                room_number="998",
                department="f_and_b",
                request_title="Pan-Seared Nile Perch Fillet with Lemon Herb Butter",
                requested_items="1x Nile Perch Fillet, 1x Fresh Passion Juice",
                amount_usd=28.0,
                status="escalated_to_supervisor",
            )
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get(f"/api/guests/dossier/{hcase_ref}")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["guest_name"] == "Room 998 Visitor"
        assert data["stay_dates"]["assigned_room_number"] == "998"
        assert any("Pan-Seared Nile Perch Fillet" in (seg.get("title") or "") for seg in data["segments"])
        assert data["total_value_usd"] == 28.0


@pytest.mark.asyncio
async def test_unknown_dossier_ref_still_returns_404_and_ops_html_uses_openNotificationDossier():
    """Verify truly unknown dossier IDs still return 404 and Ops HTML wires openNotificationDossier."""
    await create_all_tables()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res_404 = await client.get("/api/guests/dossier/nonexistent-dossier-xyz-999")
        assert res_404.status_code == 404

        ops_res = await client.get("/hotel/khotels-entebbe/ops")
        assert ops_res.status_code == 200
        html = ops_res.text
        assert "function openNotificationDossier(" in html
        assert "encodeURIComponent(String(candidate))" in html
        assert "openNotificationDossier(decodeURIComponent(" in html

        import re
        import subprocess
        import tempfile

        scripts = re.findall(
            r"<script\b(?![^>]*\bsrc=)[^>]*>(.*?)</script>",
            html,
            re.DOTALL | re.IGNORECASE,
        )
        assert len(scripts) >= 1
        for js in scripts:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=True) as tf:
                tf.write(js)
                tf.flush()
                proc = subprocess.run(["node", "--check", tf.name], capture_output=True, text=True)
                assert proc.returncode == 0, proc.stderr


@pytest.mark.asyncio
async def test_slash_stay_ref_alert_only_and_null_numeric_fields_resolve_dossier():
    """Verify slash-containing stay_refs, alert-only notifications, and nullable numeric fields never fail dossier loading."""
    await create_all_tables()
    settings = get_settings()
    suffix = uuid.uuid4().hex[:8]
    slash_ref = f"KHE/2026/{suffix}"
    null_ref = f"NULL-STAY-{suffix}"

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)

        # 1. Alert-only notification with stay_ref=None and approval_id=None
        alert_only = await dispatch_staff_notification(
            session,
            "prop_khotels_entebbe",
            category="escalation",
            severity="high",
            title=f"VIP Arrival Notice {suffix}",
            message="Guest landing early at EBB.",
            stay_ref=None,
            approval_id=None,
            source_channel="Front Desk",
            notify_email=False,
            commit=False,
        )

        # 2. Stay with slash in confirmation ref and Notification referencing it (without approval_id)
        session.add(
            OtaBookingLogORM(
                id=f"ota_slash_{suffix}",
                property_id="prop_khotels_entebbe",
                source_channel="direct_concierge",
                ota_confirmation_no=slash_ref,
                guest_name="Slash Ref Guest",
                check_in_date="2026-12-10",
                check_out_date="2026-12-12",
                room_type_name="Classic Lake Suite",
                num_adults=None,
                num_children=None,
                payout_total_usd=None,
                raw_email_subject="Direct Concierge Booking",
                raw_email_snippet="Slash ref test",
                processing_status=None,
            )
        )
        slash_notif = await dispatch_staff_notification(
            session,
            "prop_khotels_entebbe",
            category="ota_inbound",
            severity="normal",
            title=f"Direct Ref {slash_ref}",
            message="Slash confirmation check",
            stay_ref=slash_ref,
            approval_id=None,
            source_channel="direct_concierge",
            notify_email=False,
            commit=False,
        )

        # 3. Approval with value_at_risk_usd=None (must not TypeError against 0)
        appr_null_id = f"appr_null_{suffix}"
        session.add(
            ApprovalRequestORM(
                id=appr_null_id,
                property_id="prop_khotels_entebbe",
                case_id=null_ref,
                request_type="custom",
                requested_by="AI Concierge",
                current_tier=None,
                current_assignee_role="Front Desk",
                current_assignee_name="Alice Namubiru",
                guest_name="Null Numeric Guest",
                requested_terms="Early check-in request",
                value_at_risk_usd=None,
                status="pending",
                due_at=datetime.now(timezone.utc),
            )
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res_alert = await client.get(f"/api/guests/dossier/{alert_only['id']}")
        assert res_alert.status_code == 200, res_alert.text
        assert res_alert.json()["guest_name"] == f"VIP Arrival Notice {suffix}"

        res_slash = await client.get(
            f"/api/guests/dossier/{slash_ref}?notif_id={slash_notif['id']}&property_id=prop_khotels_entebbe"
        )
        assert res_slash.status_code == 200, res_slash.text
        assert res_slash.json()["guest_name"] == "Slash Ref Guest"

        res_null = await client.get(f"/api/guests/dossier/{appr_null_id}")
        assert res_null.status_code == 200, res_null.text
        assert res_null.json()["guest_name"] == "Null Numeric Guest"


@pytest.mark.asyncio
async def test_query_param_dossier_and_folios_handle_slashes_hashes_case_and_room_numbers():
    """Query-param /api/guests/dossier & /folios resolve slash refs, hashes, case differences, and Room NNN alerts."""
    await create_all_tables()
    suffix = uuid.uuid4().hex[:8]
    slash_ref = f"KHE/2026/{suffix}"
    room_num = f"9{int(suffix[:3], 16) % 89 + 10}"
    room_stay_ref = f"STAY-RM-{suffix}"

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, get_settings().DEFAULT_COMPANY_ID)
        session.add(
            OtaBookingLogORM(
                id=f"ota_q_{suffix}",
                property_id="prop_khotels_entebbe",
                source_channel="direct_concierge",
                ota_confirmation_no=slash_ref,
                guest_name="Query Param Guest",
                check_in_date="2026-12-10",
                check_out_date="2026-12-12",
                room_type_name="Lakeview Deluxe",
                num_adults=2,
                num_children=0,
                payout_total_usd=420.0,
                raw_email_subject="Booking Confirmation",
                raw_email_snippet="Query param dossier check",
                processing_status="confirmed",
            )
        )
        session.add(
            OtaBookingLogORM(
                id=f"ota_rm_{suffix}",
                property_id="prop_khotels_entebbe",
                source_channel="booking_com",
                ota_confirmation_no=room_stay_ref,
                guest_name="Room Alert Guest",
                check_in_date="2026-12-10",
                check_out_date="2026-12-12",
                room_type_name="Presidential Suite",
                num_adults=2,
                num_children=0,
                payout_total_usd=650.0,
                raw_email_subject="Checked In Room Alert",
                raw_email_snippet=f"[Room: {room_num}] Assigned room {room_num}",
                processing_status="checked_in",
            )
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Query-param dossier with hash prefix + lowercase slash ref
        res_q = await client.get(
            "/api/guests/dossier",
            params={"ref": f"#{slash_ref.lower()}", "property_id": "khotels-entebbe"},
        )
        assert res_q.status_code == 200, res_q.text
        assert res_q.json()["guest_name"] == "Query Param Guest"

        # 2. Query-param dossier by Room # string
        res_rm = await client.get(
            "/api/guests/dossier",
            params={"ref": f"Room {room_num}", "property_id": "khotels-entebbe"},
        )
        assert res_rm.status_code == 200, res_rm.text
        assert res_rm.json()["guest_name"] == "Room Alert Guest"

        # 3. Query-param split folios with slash ref
        res_folio = await client.get(
            "/api/properties/khotels-entebbe/folios",
            params={"stay_ref": slash_ref},
        )
        assert res_folio.status_code == 200, res_folio.text

        # 4. Ops HTML uses query-param dossier + folios URLs
        ops_html = (await client.get("/hotel/khotels-entebbe/ops")).text
        assert "/api/guests/dossier?" in ops_html
        assert "/folios?stay_ref=" in ops_html
