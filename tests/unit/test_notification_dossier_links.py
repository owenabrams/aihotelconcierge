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
        assert "encodeURIComponent(refOrId)" in html
        assert "openNotificationDossier(decodeURIComponent(" in html
