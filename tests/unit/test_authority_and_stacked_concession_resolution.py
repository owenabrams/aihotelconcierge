"""Unit tests for Decision Velocity Authority Visibility, Resolution Receipts, and Stacked Concession Decline Lifecycle."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.fast_api_app import app
from app.hotel_views import render_hotel_ops_page
from app.db import session_scope
from app.sla_engine import create_approval_request, resolve_approval_request
from app.hotel_models import ApprovalRequestORM


@pytest.mark.asyncio
async def test_resolve_stacked_concession_decline_preserves_baseline_offer():
    """Verify that declining a stacked concession refuses only the add-on, while locking the guest's baseline discount."""
    async with session_scope() as session:
        appr = await create_approval_request(
            session=session,
            property_id="prop_khotels_entebbe",
            case_id="stay_test_stacked_decline_001",
            case_kind="hotel_stay",
            request_type="stacked_rate_negotiation",
            guest_name="Ambassador Jean-Luc Moreau",
            requested_terms="Free VIP Shuttle & Dinner Buffet [Stacked with prior approval: 15% discount on Suite ($153/night)] [Contact: moreau@embassy.org +256701234567]",
            value_at_risk_usd=918.0,
            target_tier=2,
            ai_recommendation="Escalated to Tier 2 (GM Mr Kash) for bundled sign-off.",
        )
        appr_id = appr.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "declined",
                "resolved_by": "Mr Kash (General Manager)",
                "notes": "Margin floor breached for stacked transfer and buffet.",
                "is_gm_override": False,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert data["approval_id"] == appr_id
        assert data["outcome"] == "declined"
        assert data["is_stacked"] is True
        assert data["baseline_preserved"] is True
        assert "15% discount on Suite ($153/night)" in data["prior_terms"]
        assert "Free VIP Shuttle & Dinner Buffet" in data["new_perk"]
        assert data["whatsapp_url"] is not None
        # Verify WhatsApp message reassures guest their baseline offer is locked
        assert "LOCKED" in data["whatsapp_url"] or "locked" in data["whatsapp_url"]
        assert "deposit" in data["whatsapp_url"].lower()

    # Verify ORM state
    async with session_scope() as session:
        updated = await session.get(ApprovalRequestORM, appr_id)
        assert updated is not None
        assert updated.status == "declined"
        assert "[STACKED PERK DECLINED • BASELINE PRESERVED]" in updated.notes
        assert "15% discount on Suite" in updated.notes


@pytest.mark.asyncio
async def test_resolve_standard_approval_dispatches_receipt_and_deposit_link():
    """Verify standard approved request generates 30% deposit link and closure receipt."""
    async with session_scope() as session:
        appr = await create_approval_request(
            session=session,
            property_id="prop_khotels_entebbe",
            case_id="stay_test_approved_002",
            case_kind="hotel_stay",
            request_type="discount_negotiation",
            guest_name="Sarah Jenkins",
            requested_terms="10% discount for 4 nights [Contact: sarah@unicef.org +256702345678]",
            value_at_risk_usd=600.0,
            target_tier=1,
            ai_recommendation="Counter or Approve within Joram RM limits.",
        )
        appr_id = appr.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "approved",
                "resolved_by": "Joram Alvin Senyonga (Reservations Mgr)",
                "notes": "10% discount approved per corporate volume.",
                "is_gm_override": False,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["outcome"] == "approved"
        assert data["baseline_preserved"] is False
        assert data["deposit_amount_usd"] == 180.0  # 30% of $600
        assert "pay_deposit=true" in data["deposit_payment_link"]
        assert "APPROVED" in data["whatsapp_url"]


def test_hotel_ops_ui_renders_authority_governance_and_resolution_modal():
    """Verify that the Ops UI includes the prominent Active Operator Bar, My Actionable Queue, and Resolution Modal."""
    html = render_hotel_ops_page("prop_khotels_entebbe", is_system_admin=True)

    # Active Operator & Authority Governance Bar
    assert "Operating Station As:" in html
    assert 'id="activeOperatorTitle"' in html
    assert 'id="activeOperatorBadge"' in html
    assert 'id="activeOperatorEnvelope"' in html
    assert 'id="opBtn_alice"' in html
    assert 'id="opBtn_joram"' in html
    assert 'id="opBtn_kash"' in html

    # Filter tab for actionable queue
    assert 'id="filterBtn_actionable"' in html
    assert "My Actionable Queue" in html

    # Resolution Receipt Modal
    assert '<dialog id="resolutionReceiptModal"' in html
    assert 'id="rrOutcomeBadge"' in html
    assert 'id="rrResolvedBy"' in html
    assert 'id="rrResolutionSpeed"' in html
    assert 'id="rrStackedNotice"' in html
    assert 'id="rrDepositLinkInput"' in html
    assert 'id="rrWhatsAppBtn"' in html

    # Client-side functions in JavaScript
    assert "function updateActiveOperatorHeader()" in html
    assert "function warnAuthorityExceeded(" in html
    assert "function openResolutionReceiptModal(" in html
    assert "function copyDepositLinkFromModal()" in html


@pytest.mark.asyncio
async def test_approvals_stats_scoped_to_operator_staff_id():
    """Verify that approvals stats can be scoped to the active workstation operator."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/approvals/stats?property_id=prop_khotels_entebbe&staff_id=staff_kash_gm")
        assert res.status_code == 200
        data = res.json()
        assert data["operator_scoped"] is True
        assert data["staff_name"] == "Mr Kash"
        assert data["staff_tier"] == 2
        assert "median_turnaround_minutes" in data
        assert "total_resolved" in data
        assert "total_value_usd" in data


@pytest.mark.asyncio
async def test_active_concierge_persona_updates_with_staff_id():
    """Verify that switching staff_id updates the active concierge paired persona and displays them on duty."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/properties/prop_khotels_entebbe/active-concierge?staff_id=staff_kash_gm")
        assert res.status_code == 200
        data = res.json()
        assert "Mr Kash" in data["concierge_display_name"]
        assert data["is_on_duty"] is True
        assert "General Manager" in data["display_title"]

