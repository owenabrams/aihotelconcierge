# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""Dynamic SLA Escalation Engine, Authority Matrix, and Closure Receipts.

Implements the Decision-Velocity selling point for KHotels Entebbe:
- Evaluates negotiation requests against dynamic property authority rules.
- Drives one-tap approvals with SLA timers and escalations (Joram -> Mr Kash -> Owner).
- Dispatches automated Closure Receipts via Resend with exact resolution turnaround times.
- Eliminates persistent Python background threads by executing durable scheduled actions
  via minutely ticks (POST /internal/sla/tick).
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import get_email_provider, get_email_provider_for_hotel
from app.hotel_models import (
    ApprovalRequestORM,
    AuthorityRuleORM,
    PropertyORM,
    ScheduledActionORM,
    SlaPolicyORM,
)
from app.settings import get_settings

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime:
    """Ensure datetime has UTC timezone to prevent naive/aware subtraction errors."""
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Authority Evaluation
# ---------------------------------------------------------------------------


async def evaluate_authority(
    session: AsyncSession,
    property_id: str,
    discount_pct: float = 0.0,
    value_usd: float = 0.0,
    action_type: str = "discount_pct",
) -> AuthorityRuleORM | None:
    """Find the lowest tier rule capable of approving the given request.

    Enforces seasonal authority rules: when the property is in `peak` season (~100% occupancy),
    Tier 0 autonomous AI rate discounts (`discount_pct > 0`) are disabled (value-adds only),
    routing any rate discount request to Tier 1+ human management.
    """
    from app.hotel_models import HotelOperationalPolicyORM

    seasonal_mode = "average"
    try:
        pol_stmt = select(HotelOperationalPolicyORM).where(
            HotelOperationalPolicyORM.property_id == property_id
        )
        pol_res = await session.execute(pol_stmt)
        pol = pol_res.scalars().first()
        if pol and pol.seasonal_mode:
            seasonal_mode = pol.seasonal_mode
    except Exception:
        seasonal_mode = "average"

    stmt = (
        select(AuthorityRuleORM)
        .where(
            AuthorityRuleORM.property_id == property_id,
            AuthorityRuleORM.action_type == action_type,
            AuthorityRuleORM.is_active.is_(True),
        )
    )
    if seasonal_mode == "peak" and action_type == "discount_pct" and discount_pct > 0.0:
        stmt = stmt.where(AuthorityRuleORM.tier >= 1)
    if action_type == "discount_pct":
        stmt = stmt.where(AuthorityRuleORM.max_percentage >= discount_pct)
    if value_usd > 0.0:
        stmt = stmt.where(AuthorityRuleORM.max_usd_value >= value_usd)

    stmt = stmt.order_by(AuthorityRuleORM.tier.asc())
    result = await session.execute(stmt)
    rule = result.scalars().first()
    if rule:
        return rule

    # If exceeding all rules, fetch highest tier rule
    fallback_stmt = (
        select(AuthorityRuleORM)
        .where(
            AuthorityRuleORM.property_id == property_id,
            AuthorityRuleORM.action_type == action_type,
            AuthorityRuleORM.is_active.is_(True),
        )
        .order_by(AuthorityRuleORM.tier.desc())
    )
    res_fallback = await session.execute(fallback_stmt)
    return res_fallback.scalars().first()


# ---------------------------------------------------------------------------
# 2. SLA Policy Resolution
# ---------------------------------------------------------------------------


async def get_sla_policy(
    session: AsyncSession,
    property_id: str,
    intent: str,
) -> SlaPolicyORM | None:
    """Retrieve the SLA policy for a specific property and inquiry intent."""
    stmt = select(SlaPolicyORM).where(
        SlaPolicyORM.property_id == property_id,
        SlaPolicyORM.intent == intent,
        SlaPolicyORM.is_active.is_(True),
    )
    res = await session.execute(stmt)
    policy = res.scalars().first()
    if policy:
        return policy

    # Check property config for a custom default SLA
    default_mins = 15
    try:
        from app.hotel_models import HotelPropertyConfigORM
        cfg_stmt = select(HotelPropertyConfigORM).where(HotelPropertyConfigORM.property_id == property_id)
        cfg_res = await session.execute(cfg_stmt)
        cfg = cfg_res.scalars().first()
        if cfg and cfg.default_sla_minutes is not None:
            default_mins = cfg.default_sla_minutes
    except Exception:
        default_mins = 15

    # Default fallback policy if none configured
    return SlaPolicyORM(
        id=f"default_sla_{intent}",
        property_id=property_id,
        intent=intent,
        target_response_minutes=default_mins,
        remind_at_pct=50.0,
        escalate_after_minutes=default_mins,
        timezone="Africa/Kampala",
        business_hours_start="08:00",
        business_hours_end="20:00",
        is_active=True,
    )


# ---------------------------------------------------------------------------
# 3. Create Approval Request & Schedule Timers
# ---------------------------------------------------------------------------


async def create_approval_request(
    session: AsyncSession,
    property_id: str,
    case_id: str,
    request_type: str,
    guest_name: str,
    requested_terms: str,
    value_at_risk_usd: float,
    ai_recommendation: str | None = None,
    requested_by: str = "AI Concierge",
    case_kind: str = "hotel_stay",
    target_tier: int | None = None,
) -> ApprovalRequestORM:
    """Create an escalated approval request and schedule its SLA reminder and breach timers."""
    now = _utcnow()
    policy = await get_sla_policy(session, property_id, request_type)
    target_minutes = policy.target_response_minutes if policy else 15
    remind_pct = policy.remind_at_pct if policy else 50.0

    due_at = now + timedelta(minutes=target_minutes)
    remind_delay_sec = max(60, int(target_minutes * 60 * (remind_pct / 100.0)))
    remind_at = now + timedelta(seconds=remind_delay_sec)

    # Resolve tier: defaults to target_tier or 1 (initial escalation tier is Tier 1 Reservations Manager)
    resolved_tier = target_tier if target_tier is not None else 1

    from app.hotel_models import HotelStaffORM
    from app.services.hotel_domain_service import HotelDomainService

    eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, property_id)
    eff_gm_email = (eff_cfg.get("gm_escalation_email") or "").strip() if isinstance(eff_cfg, dict) else ""

    staff_rows = (
        await session.execute(
            select(HotelStaffORM).where(
                HotelStaffORM.property_id == property_id,
                HotelStaffORM.is_active.is_(True),
            )
        )
    ).scalars().all()

    def _pick_staff_for_tier(tier_num: int) -> HotelStaffORM | None:
        role_hints = {
            2: ("general manager", "gm", "director"),
            0: ("front office", "front desk", "reception"),
            1: ("reservations", "revenue"),
        }.get(tier_num, ("reservations",))
        for st in staff_rows:
            role_low = (st.role or "").lower()
            if any(h in role_low for h in role_hints):
                return st
        return None

    matched_staff = _pick_staff_for_tier(resolved_tier)

    assignee_stmt = select(AuthorityRuleORM).where(
        AuthorityRuleORM.property_id == property_id,
        AuthorityRuleORM.tier == resolved_tier,
        AuthorityRuleORM.is_active.is_(True),
    )
    res_assignee = await session.execute(assignee_stmt)
    assignee_rule = res_assignee.scalars().first()

    app_settings = get_settings()
    if resolved_tier == 2:
        default_role = (matched_staff.role if matched_staff and matched_staff.role else "General Manager")
        default_name = (matched_staff.name if matched_staff and matched_staff.name else "Mr Kash")
        gm_fallback = eff_gm_email or (matched_staff.email if matched_staff and matched_staff.email else "") or app_settings.SALESPERSON_EMAIL
        default_email = (
            gm_fallback
            if gm_fallback and not gm_fallback.endswith("example.com")
            else "kash@codetales.co"
        )
    elif resolved_tier == 0:
        default_role = (matched_staff.role if matched_staff and matched_staff.role else "Front Office Reception")
        default_name = (matched_staff.name if matched_staff and matched_staff.name else "Alice Namubiru")
        default_email = (
            matched_staff.email if matched_staff and matched_staff.email else "alice@codetales.co"
        )
    else:
        default_role = (matched_staff.role if matched_staff and matched_staff.role else "Reservations Manager")
        default_name = (matched_staff.name if matched_staff and matched_staff.name else "Joram Alvin Senyonga")
        default_email = (
            matched_staff.email if matched_staff and matched_staff.email else "joram@codetales.co"
        )

    assignee_role = assignee_rule.approver_role if assignee_rule and assignee_rule.approver_role else default_role
    assignee_name = assignee_rule.approver_name if assignee_rule and assignee_rule.approver_name else default_name
    if resolved_tier == 2 and eff_gm_email and not eff_gm_email.endswith("example.com"):
        assignee_email = eff_gm_email
    else:
        assignee_email = assignee_rule.approver_email if assignee_rule and assignee_rule.approver_email else default_email

    # Generate context-aware commercial recommendation if not provided
    if not ai_recommendation or "Review and confirm terms" in ai_recommendation:
        terms_lower = requested_terms.lower()
        if resolved_tier >= 2 or "group" in terms_lower or "delegation" in terms_lower or "25%" in terms_lower:
            ai_recommendation = (
                "Counter at 15% discount + complimentary VIP airport shuttle; mandate 40% non-refundable deposit "
                "to lock dates. Protects net margin while securing high-value group business."
            )
        elif "upgrade" in terms_lower or "suite" in terms_lower or "leader" in terms_lower:
            ai_recommendation = (
                "Grant tour leader Executive Suite upgrade from allotment buffer (zero marginal cost); hold group rate firm at standard contract rate. Preserves agency relationship."
            )
        elif "meal" in terms_lower or "dinner" in terms_lower or "buffet" in terms_lower or "breakfast" in terms_lower:
            ai_recommendation = (
                "Approve arrival dinner buffet voucher ($35 value, actual food cost $9.80). Preserves full room rate margin while delighting high-value guest."
            )
        elif "shuttle" in terms_lower or "transport" in terms_lower or "pickup" in terms_lower:
            ai_recommendation = (
                "Approve complimentary Entebbe Airport VIP shuttle pickup. Marginal vehicle cost is under $10; locks 4-night stay commitment."
            )
        elif "late checkout" in terms_lower or "flight" in terms_lower or "checkout" in terms_lower:
            ai_recommendation = (
                "Auto-approve complimentary late checkout until 15:00. Room DLX-104 is not assigned for incoming check-in until 17:30. Zero cost, high loyalty impact."
            )
        elif "equipment" in terms_lower or "projector" in terms_lower or "conference" in terms_lower or "waiver" in terms_lower:
            ai_recommendation = (
                "Approve Victoria Hall AV tech equipment waiver conditional on meeting minimum catering spend of $1,500. Equipment is owned in-house with zero external rental fee."
            )
        else:
            ai_recommendation = (
                f"Review terms against Tier {resolved_tier} limits. Counter with standard concession envelope to preserve margin."
            )

    approval_id = f"appr_{uuid.uuid4().hex[:12]}"

    approval = ApprovalRequestORM(
        id=approval_id,
        property_id=property_id,
        case_id=case_id,
        case_kind=case_kind,
        request_type=request_type,
        current_tier=resolved_tier,
        requested_by=requested_by,
        current_assignee_role=assignee_role,
        current_assignee_name=assignee_name,
        current_assignee_email=assignee_email,
        guest_name=guest_name,
        requested_terms=requested_terms,
        ai_recommendation=ai_recommendation,
        value_at_risk_usd=value_at_risk_usd,
        status="pending",
        created_at=now,
        due_at=due_at,
    )
    session.add(approval)

    # 1. Schedule SLA Reminder Action
    reminder_action = ScheduledActionORM(
        id=f"sched_rem_{uuid.uuid4().hex[:12]}",
        kind="sla_reminder",
        due_at=remind_at,
        payload={
            "approval_id": approval_id,
            "property_id": property_id,
            "case_id": case_id,
            "assignee_role": assignee_role,
            "assignee_email": assignee_email,
        },
        status="pending",
        idempotency_key=f"rem_{approval_id}",
    )
    session.add(reminder_action)

    # 2. Schedule SLA Breach Escalation Action
    escalation_action = ScheduledActionORM(
        id=f"sched_esc_{uuid.uuid4().hex[:12]}",
        kind="sla_escalation",
        due_at=due_at,
        payload={
            "approval_id": approval_id,
            "property_id": property_id,
            "case_id": case_id,
            "from_tier": 1,
            "to_tier": 2,  # Escalate to GM (Mr Kash)
        },
        status="pending",
        idempotency_key=f"esc_{approval_id}",
    )
    session.add(escalation_action)

    await session.commit()
    try:
        from app.services.hotel_notification_service import dispatch_staff_notification

        await dispatch_staff_notification(
            session,
            property_id,
            category="escalation",
            severity="critical" if resolved_tier >= 2 else "high",
            title=f"Tier {resolved_tier} Escalation: {guest_name}",
            message=f"{request_type.replace('_', ' ').title()} (${value_at_risk_usd:,.2f}) assigned to {assignee_name} ({assignee_role}). Terms: {requested_terms}",
            stay_ref=case_id,
            approval_id=approval_id,
            source_channel=requested_by,
            target_role=assignee_role,
        )
    except Exception as n_exc:
        logger.warning("Failed to dispatch escalation staff notification for %s: %s", approval_id, n_exc)

    logger.info(
        "Created ApprovalRequest %s (due in %d min at %s)",
        approval_id,
        target_minutes,
        due_at.isoformat(),
    )
    return approval


# ---------------------------------------------------------------------------
# 4. Resolve Approval & Send Closure Receipt
# ---------------------------------------------------------------------------


async def resolve_approval_request(
    session: AsyncSession,
    approval_id: str,
    outcome: str,  # "approved", "countered", "declined"
    resolved_by: str,
    notes: str | None = None,
    is_gm_override: bool = False,
) -> ApprovalRequestORM:
    """Resolve an approval request, cancel timers, and dispatch Closure Receipts via Resend."""
    stmt = select(ApprovalRequestORM).where(ApprovalRequestORM.id == approval_id)
    res = await session.execute(stmt)
    approval = res.scalars().first()
    if not approval:
        raise ValueError(f"ApprovalRequest {approval_id} not found")

    now = _utcnow()
    created_at = _ensure_utc(approval.created_at)
    delta_seconds = max(1.0, (now - created_at).total_seconds())
    resolution_minutes = round(max(0.1, delta_seconds / 60.0), 1)

    effective_resolved_by = resolved_by
    if is_gm_override and "Override" not in effective_resolved_by:
        effective_resolved_by = f"{resolved_by} (GM Executive Override)"

    effective_notes = notes or f"Resolved via Cockpit 1-Tap as {outcome.upper()}."
    if is_gm_override and "[GM EXECUTIVE OVERRIDE]" not in effective_notes:
        effective_notes = f"[GM EXECUTIVE OVERRIDE] {effective_notes}"

    # Handle stacked concession context
    terms_text = approval.requested_terms or ""
    is_stacked = "[Stacked with prior approval:" in terms_text or (approval.request_type or "").startswith("stacked_")
    prior_terms = None
    new_perk = None
    if is_stacked and "[Stacked with prior approval:" in terms_text:
        parts = terms_text.split("[Stacked with prior approval:")
        new_perk = parts[0].strip()
        prior_terms = parts[1].replace("]", "").strip()
        prior_terms = re.sub(r"\[Contact:[^\]]+\]", "", prior_terms).strip()

    if is_stacked and outcome == "declined":
        effective_notes = f"[STACKED PERK DECLINED • BASELINE PRESERVED] Additional perk '{new_perk or 'perk'}' declined by {effective_resolved_by}. Initial approved rate remains GUARANTEED & HELD ({prior_terms or 'baseline offer'}). {notes or ''}".strip()

    approval.status = outcome
    approval.outcome = outcome
    approval.resolved_at = now
    approval.resolution_minutes = resolution_minutes
    approval.resolved_by = effective_resolved_by
    approval.notes = effective_notes

    # Cancel any pending scheduled timers for this approval
    cancel_stmt = (
        update(ScheduledActionORM)
        .where(
            ScheduledActionORM.status == "pending",
            ScheduledActionORM.idempotency_key.in_(
                [f"rem_{approval_id}", f"esc_{approval_id}"]
            ),
        )
        .values(status="cancelled", executed_at=now)
    )
    await session.execute(cancel_stmt)

    # Sync with Abandoned-Booking Intelligence via canonical HotelDomainService
    try:
        from app.services.hotel_domain_service import (
            AbandonedLifecycleState,
            HotelDomainService,
            WinbackStatus,
        )

        if outcome == "declined" and not is_stacked:
            await HotelDomainService.upsert_abandoned_booking_insight(
                session=session,
                property_id=approval.property_id,
                case_id=approval.case_id,
                guest_name=approval.guest_name,
                chat_text=f"Negotiation #{approval.id} declined by {effective_resolved_by}: {effective_notes} ({approval.requested_terms})",
                value_at_risk_usd=approval.value_at_risk_usd,
                room_type_name="Suite" if "suite" in (approval.requested_terms or "").lower() else "Classic Room",
                source_channel="Negotiation Declined",
                drop_off_stage="negotiation_stalled",
                lifecycle_state=AbandonedLifecycleState.ABANDONED.value,
                winback_status=WinbackStatus.PENDING.value,
                poll_response="price_too_high" if approval.value_at_risk_usd >= 180 else None,
                guest_email=approval.current_assignee_email,
            )
        elif outcome == "declined" and is_stacked:
            # Guest still holds active approved baseline offer! Mark as held and schedule win-back check
            await HotelDomainService.upsert_abandoned_booking_insight(
                session=session,
                property_id=approval.property_id,
                case_id=approval.case_id,
                guest_name=approval.guest_name,
                chat_text=f"Stacked concession #{approval.id} refused by {effective_resolved_by}. Baseline offer kept active: {prior_terms or 'approved discount'}",
                value_at_risk_usd=approval.value_at_risk_usd,
                room_type_name="Suite" if "suite" in (approval.requested_terms or "").lower() else "Classic Room",
                source_channel="Stacked Perk Refused (Baseline Held)",
                drop_off_stage="negotiation_counter_held",
                lifecycle_state="baseline_offer_held",
                winback_status="offer_held",
                poll_response=None,
                guest_email=approval.current_assignee_email,
            )
        elif outcome in ("approved", "countered"):
            await HotelDomainService.mark_abandoned_lead_recovered(
                session=session,
                case_id=approval.case_id,
                guest_name=approval.guest_name,
                is_counter_offer=(outcome == "countered"),
            )
    except Exception as sync_err:
        logger.warning("Abandoned booking sync on resolve_approval_request failed: %s", sync_err)

    await session.commit()

    # Dispatch Closure Receipt via Email (Resend)
    await _send_closure_receipt(session, approval)

    # Dispatch Guest Notification & Deposit Link if approved, countered, or stacked decline
    if outcome in ("approved", "countered") or (outcome == "declined" and is_stacked):
        await _notify_guest_of_resolution(session, approval)

    return approval


async def _send_closure_receipt(
    session: AsyncSession,
    approval: ApprovalRequestORM,
) -> None:
    """Send formatted Closure Receipt to both the approver and escalating manager."""
    try:
        from html import escape as _html_escape
        from app.adapters.email import EmailSenderResolver
        from app.services.hotel_domain_service import HotelDomainService

        sender_identity = await EmailSenderResolver.resolve_for_hotel(session, approval.property_id)
        email_provider = await get_email_provider_for_hotel(session, approval.property_id)
        eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, approval.property_id)
        settings = get_settings()

        recipients: list[str] = []
        if approval.current_assignee_email:
            recipients.append(approval.current_assignee_email)
        gm_email = (eff_cfg.get("gm_escalation_email") or settings.SALESPERSON_EMAIL or "").strip()
        if gm_email and gm_email not in recipients:
            recipients.append(gm_email)

        if not recipients:
            return

        brand_label = _html_escape(sender_identity.brand_name)
        brand_color = _html_escape(sender_identity.brand_color or "#FF385C")
        subject = (
            f"[CLOSURE RECEIPT] {sender_identity.brand_name} — Request #{approval.id} resolved in "
            f"{approval.resolution_minutes:.1f} min ({approval.outcome.upper()})"
        )

        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 0 auto; padding: 24px; border: 1px solid #e2e8f0; border-radius: 8px;">
          <div style="border-bottom: 2px solid {brand_color}; padding-bottom: 12px; margin-bottom: 16px;">
            <h2 style="color: {brand_color}; margin: 0;">Decision-Velocity Closure Receipt</h2>
            <p style="color: #718096; margin: 4px 0 0 0; font-size: 14px;">{brand_label} Concierge Decision Ledger</p>
          </div>

          <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold; width: 150px;">Request ID:</td>
              <td style="padding: 8px 0; color: #2d3748;"><code>{approval.id}</code></td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Guest:</td>
              <td style="padding: 8px 0; color: #2d3748;">{approval.guest_name}</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Requested Terms:</td>
              <td style="padding: 8px 0; color: #2d3748;">{approval.requested_terms}</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Value at Risk:</td>
              <td style="padding: 8px 0; color: #2d3748;">${approval.value_at_risk_usd:,.2f}</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Raised At:</td>
              <td style="padding: 8px 0; color: #2d3748;">{_ensure_utc(approval.created_at).strftime('%Y-%m-%d %H:%M:%S UTC')}</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Resolved At:</td>
              <td style="padding: 8px 0; color: #2d3748;">{_ensure_utc(approval.resolved_at).strftime('%Y-%m-%d %H:%M:%S UTC') if approval.resolved_at else 'Pending'}</td>
            </tr>
            <tr style="background-color: #fff5f5;">
              <td style="padding: 12px 8px; color: {brand_color}; font-weight: bold; font-size: 16px;">Turnaround Time:</td>
              <td style="padding: 12px 8px; color: {brand_color}; font-weight: bold; font-size: 16px;">{approval.resolution_minutes:.1f} minutes</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Outcome:</td>
              <td style="padding: 8px 0; color: #2d3748; font-weight: bold;">{approval.outcome.upper()}</td>
            </tr>
            <tr>
              <td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Resolved By:</td>
              <td style="padding: 8px 0; color: #2d3748;">{approval.resolved_by}</td>
            </tr>
            {f'<tr><td style="padding: 8px 0; color: #4a5568; font-weight: bold;">Notes:</td><td style="padding: 8px 0; color: #2d3748;">{approval.notes}</td></tr>' if approval.notes else ''}
          </table>

          <div style="background-color: #f7fafc; padding: 12px; border-radius: 6px; font-size: 13px; color: #718096;">
            This closure receipt was automatically recorded in the {brand_label} Decision Velocity Ledger.
            No further action is required.
          </div>
        </div>
        """

        for recipient in recipients:
            try:
                await email_provider.send(
                    to=recipient,
                    subject=subject,
                    html=html_body,
                    category="approval_closure_receipt",
                    from_email=sender_identity.from_header,
                    reply_to=sender_identity.reply_to,
                )
            except Exception as ex:
                logger.warning("Failed to deliver closure receipt to %s: %s", recipient, ex)

        approval.closure_receipt_sent = True
        await session.commit()
    except Exception as e:
        logger.warning("Closure receipt processing encountered error: %s", e)


async def _notify_guest_of_resolution(
    session: AsyncSession,
    approval: ApprovalRequestORM,
) -> None:
    """When an approval is approved or countered, dispatch confirmation & deposit link to the guest."""
    import re
    try:
        from app.adapters.email import get_email_provider, get_email_provider_for_hotel
        from app.db import CaseRepository
        from app.hotel_models import OtaBookingLogORM, PropertyORM
        from app.services.hotel_domain_service import HotelDomainService
        from app.settings import effective_public_base_url, get_settings

        # 1. Resolve property name, slug & effective operational settings
        prop = await session.get(PropertyORM, approval.property_id)
        prop_name = prop.name if prop else "Our Hotel"
        prop_slug = prop.slug if prop and prop.slug else approval.property_id.replace("prop_", "")
        eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, approval.property_id)

        # 2. Extract guest email and stay ref from CaseORM, OtaBookingLogORM, or requested_terms
        guest_email = None
        checkout_ref = approval.case_id
        from app.db import CaseORM
        from app.state_schema import SafariCase
        if approval.case_id:
            case_row = await session.get(CaseORM, approval.case_id)
            if case_row and case_row.payload:
                try:
                    case = SafariCase.model_validate(case_row.payload)
                    if case and case.client and case.client.email:
                        em = case.client.email.strip()
                        if "@" in em and not em.endswith(".local"):
                            guest_email = em
                except Exception:
                    pass

        stay_row = None
        if approval.case_id:
            from sqlalchemy import or_ as _or

            stay_res = await session.execute(
                select(OtaBookingLogORM)
                .where(
                    OtaBookingLogORM.property_id == approval.property_id,
                    _or(
                        OtaBookingLogORM.case_id == approval.case_id,
                        OtaBookingLogORM.ota_confirmation_no == approval.case_id,
                        OtaBookingLogORM.id == approval.case_id,
                    ),
                )
                .limit(1)
            )
            stay_row = stay_res.scalars().first()
            if stay_row:
                if stay_row.ota_confirmation_no:
                    checkout_ref = stay_row.ota_confirmation_no
                if not guest_email and stay_row.guest_email and "@" in stay_row.guest_email and not stay_row.guest_email.endswith(".local"):
                    guest_email = stay_row.guest_email.strip()

        terms = approval.requested_terms or ""
        if not guest_email:
            em_match = re.search(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", terms)
            if em_match:
                guest_email = em_match.group(1)

        if not guest_email:
            return  # No guest email to dispatch to

        base_url = await effective_public_base_url(get_settings(), session)
        raw_deposit_pct = eff_cfg.get("deposit_pct") if isinstance(eff_cfg, dict) else None
        deposit_pct = float(raw_deposit_pct) if raw_deposit_pct else 0.30
        deposit_amount = max(50.0, round(approval.value_at_risk_usd * deposit_pct, 2))
        payment_url = f"{base_url}/hotel/{prop_slug}/checkout?property_id={approval.property_id}&ref={checkout_ref}&deposit={deposit_amount}"

        is_stacked = "[Stacked with prior approval:" in terms or (approval.request_type or "").startswith("stacked_")
        prior_part = "preferential rate"
        new_perk = "additional amenities"
        if is_stacked and "[Stacked with prior approval:" in terms:
            parts = terms.split("[Stacked with prior approval:")
            new_perk = parts[0].strip()
            prior_part = parts[1].replace("]", "").strip()
            prior_part = re.sub(r"\[Contact:[^\]]+\]", "", prior_part).strip()

        if approval.outcome == "declined" and is_stacked:
            subject = f"Your Reservation at {prop_name} — Initial Preferential Terms Guaranteed"
            header_title = "Reservation Terms Guaranteed"
            header_color = "#2b6cb0"
            lead_p = (
                f"Our {approval.current_assignee_role} ({approval.resolved_by or 'Management'}) has reviewed your additional request "
                f"for {new_perk}. While we are unable to add complimentary extras on top of your preferred rate, "
                f"we are pleased to confirm that your preferential reservation ({prior_part}) remains GUARANTEED and held exclusively for you!"
            )
            summary_title = "Guaranteed Package Summary:"
            summary_desc = prior_part
        else:
            subject = f"Your Reservation Terms at {prop_name} — {approval.outcome.upper()} by Management"
            header_title = "Reservation Terms Authorized"
            header_color = "#FF385C"
            action_desc = (
                f"approved your requested terms ({approval.notes or approval.requested_terms})"
                if approval.outcome == "approved"
                else f"proposed the following counter-terms: {approval.notes or approval.requested_terms}"
            )
            lead_p = f"Great news! Our {approval.current_assignee_role} ({approval.resolved_by or 'Management'}) has reviewed your request and {action_desc}."
            summary_title = "Authorized Package Summary:"
            summary_desc = approval.notes or approval.requested_terms

        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 0 auto; padding: 24px; border: 1px solid #e2e8f0; border-radius: 12px; background: #ffffff;">
          <div style="border-bottom: 2px solid {header_color}; padding-bottom: 12px; margin-bottom: 16px;">
            <h2 style="color: #222222; margin: 0;">{header_title}</h2>
            <p style="color: #717171; margin: 4px 0 0 0; font-size: 14px;">{prop_name} Concierge Management</p>
          </div>
          <p>Dear {approval.guest_name},</p>
          <p>{lead_p}</p>
          <div style="background-color: #F7F7F7; border: 1px solid #EBEBEB; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <p style="margin: 0; font-weight: bold; color: #222222;">{summary_title}</p>
            <p style="margin: 8px 0 0 0; color: #4A5568; font-size: 14px;">{summary_desc}</p>
            <p style="margin: 8px 0 0 0; color: #4A5568; font-size: 14px;"><strong>Estimated Value:</strong> ${approval.value_at_risk_usd:,.2f} USD</p>
          </div>
          <p>To lock your guaranteed room allotment and confirm your stay, please secure your reservation with the {int(deposit_pct*100)}% deposit of <strong>${deposit_amount:.2f} USD</strong>:</p>
          <p style="margin: 24px 0;">
            <a href="{payment_url}" style="background: linear-gradient(to right, {header_color}, #222222); color: #ffffff; padding: 14px 28px; border-radius: 10px; font-weight: bold; text-decoration: none; display: inline-block;">
              Confirm &amp; Pay ${deposit_amount:.2f} Deposit Now
            </a>
          </p>
          <p style="color: #717171; font-size: 13px;">If you have any questions or need an airport transfer scheduled, reply directly to this email or contact our on-duty front desk.</p>
          <p style="color: #222222; font-weight: bold; margin-top: 20px;">Warm regards,<br>{approval.resolved_by or 'Management'}<br>{prop_name}</p>
        </div>
        """
        from app.adapters.email import EmailSenderResolver
        sender_identity = await EmailSenderResolver.resolve_for_hotel(session, approval.property_id)
        provider = await get_email_provider_for_hotel(session, approval.property_id)
        await provider.send(
            to=guest_email,
            subject=subject,
            html=html_body,
            category="guest_approval_offer",
            from_email=sender_identity.from_header,
            reply_to=sender_identity.reply_to,
        )
        logger.info("Guest resolution email sent to %s for approval %s", guest_email, approval.id)
    except Exception as exc:
        logger.warning("Failed to notify guest of resolution for approval %s: %s", approval.id, exc)


# ---------------------------------------------------------------------------
# 5. Cloud Scheduler Tick Processor (POST /internal/sla/tick)
# ---------------------------------------------------------------------------


async def tick_sla_engine(session: AsyncSession) -> dict[str, Any]:
    """Process due scheduled timers for SLA reminders, breaches, and allotments."""
    now = _utcnow()
    stmt = (
        select(ScheduledActionORM)
        .where(
            ScheduledActionORM.status == "pending",
            ScheduledActionORM.due_at <= now,
        )
        .order_by(ScheduledActionORM.attempts.asc(), ScheduledActionORM.due_at.asc())
        .limit(50)
    )
    result = await session.execute(stmt)
    due_actions = result.scalars().all()

    processed = 0
    reminders = 0
    escalations = 0

    for action in due_actions:
        action.attempts += 1
        try:
            if action.kind == "sla_reminder":
                appr_id = action.payload.get("approval_id")
                appr_stmt = select(ApprovalRequestORM).where(ApprovalRequestORM.id == appr_id)
                res_appr = await session.execute(appr_stmt)
                appr = res_appr.scalars().first()
                if appr and appr.status == "pending":
                    appr.reminded_at = now
                    appr.status = "reminded"
                    reminders += 1
                    # Dispatch reminder email
                    from app.adapters.email import EmailSenderResolver
                    sender_identity = await EmailSenderResolver.resolve_for_hotel(session, appr.property_id)
                    email_provider = await get_email_provider_for_hotel(session, appr.property_id)
                    if appr.current_assignee_email:
                        await email_provider.send(
                            to=appr.current_assignee_email,
                            subject=f"[REMINDER] {sender_identity.brand_name} — SLA at 50%: Action required on Request #{appr.id}",
                            html=f"<p>Reminder ({sender_identity.brand_name}): Approval for guest <strong>{appr.guest_name}</strong> ({appr.requested_terms}) is halfway through its SLA window. Please review.</p>",
                            category="sla_reminder",
                            from_email=sender_identity.from_header,
                            reply_to=sender_identity.reply_to,
                        )
                    try:
                        from app.services.hotel_notification_service import dispatch_staff_notification

                        await dispatch_staff_notification(
                            session,
                            appr.property_id,
                            category="sla_breach",
                            severity="critical",
                            title=f"SLA Breach Escalated to GM: {appr.guest_name}",
                            message=f"Request #{appr.id} (${appr.value_at_risk_usd:,.2f}) breached SLA and escalated to {appr.current_assignee_name}.",
                            stay_ref=appr.case_id,
                            approval_id=appr.id,
                            target_role="General Manager",
                            notify_email=False,
                            commit=False,
                        )
                    except Exception as n_exc:
                        logger.warning("Failed to persist SLA breach notification for %s: %s", appr.id, n_exc)
                action.status = "completed"
                action.executed_at = now

            elif action.kind == "sla_escalation":
                appr_id = action.payload.get("approval_id")
                appr_stmt = select(ApprovalRequestORM).where(ApprovalRequestORM.id == appr_id)
                res_appr = await session.execute(appr_stmt)
                appr = res_appr.scalars().first()
                if appr and appr.status in ("pending", "reminded"):
                    appr.escalated_at = now
                    appr.status = "escalated"
                    appr.current_tier = 2  # Escalate to GM
                    appr.current_assignee_role = "General Manager"
                    appr.current_assignee_name = "Mr Kash"
                    escalations += 1

                    # Sync SLA breach into Abandoned-Booking Intelligence for GM visibility
                    try:
                        from app.services.hotel_domain_service import (
                            AbandonedLifecycleState,
                            HotelDomainService,
                            WinbackStatus,
                        )

                        await HotelDomainService.upsert_abandoned_booking_insight(
                            session=session,
                            property_id=appr.property_id,
                            case_id=appr.case_id,
                            guest_name=appr.guest_name,
                            chat_text=f"SLA clock breached on Request #{appr.id}; auto-escalated to GM Mr. Kash. ({appr.requested_terms})",
                            value_at_risk_usd=appr.value_at_risk_usd,
                            room_type_name="Suite" if "suite" in (appr.requested_terms or "").lower() else "Classic Room",
                            source_channel="SLA Breach Escalation",
                            drop_off_stage="negotiation_stalled",
                            lifecycle_state=AbandonedLifecycleState.NURTURE.value,
                            winback_status=WinbackStatus.PENDING.value,
                            poll_response="slow_reply",
                            guest_email=appr.current_assignee_email,
                        )
                    except Exception as ab_exc:
                        logger.warning("Failed to record SLA breach insight: %s", ab_exc)

                    # Alert GM (property escalation recipient)
                    from app.adapters.email import EmailSenderResolver
                    from app.services.hotel_domain_service import HotelDomainService

                    sender_identity = await EmailSenderResolver.resolve_for_hotel(session, appr.property_id)
                    email_provider = await get_email_provider_for_hotel(session, appr.property_id)
                    eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, appr.property_id)
                    target_email = (eff_cfg.get("gm_escalation_email") or get_settings().SALESPERSON_EMAIL or "").strip()
                    if target_email:
                        await email_provider.send(
                            to=target_email,
                            subject=f"[ESCALATION - SLA BREACH] {sender_identity.brand_name} — Request #{appr.id} escalated to GM",
                            html=(
                                f"<p><strong>SLA BREACH ALERT ({sender_identity.brand_name}):</strong> Request #{appr.id} for {appr.guest_name} "
                                f"was not resolved within target window and has been automatically escalated to General Manager {appr.current_assignee_name}.</p>"
                                f"<p><strong>Terms:</strong> {appr.requested_terms}<br/><strong>Value:</strong> ${appr.value_at_risk_usd:,.2f}</p>"
                            ),
                            category="sla_escalation",
                            from_email=sender_identity.from_header,
                            reply_to=sender_identity.reply_to,
                        )
                    try:
                        from app.services.hotel_notification_service import dispatch_staff_notification

                        await dispatch_staff_notification(
                            session,
                            appr.property_id,
                            category="sla_breach",
                            severity="critical",
                            title=f"SLA Breach Escalated to GM: {appr.guest_name}",
                            message=f"Request #{appr.id} (${appr.value_at_risk_usd:,.2f}) breached SLA and escalated to {appr.current_assignee_name}.",
                            stay_ref=appr.case_id,
                            approval_id=appr.id,
                            target_role="General Manager",
                            notify_email=False,
                            commit=False,
                        )
                    except Exception as n_exc:
                        logger.warning("Failed to persist SLA breach notification for %s: %s", appr.id, n_exc)
                action.status = "completed"
                action.executed_at = now

            elif action.kind == "service_sla_escalation":
                from app.hotel_models import GuestServiceRequestORM

                srv_id = action.payload.get("service_request_id")
                srv_stmt = select(GuestServiceRequestORM).where(GuestServiceRequestORM.id == srv_id)
                res_srv = await session.execute(srv_stmt)
                srv_req = res_srv.scalars().first()
                if srv_req and srv_req.status in ("pending", "alternative_suggested"):
                    sup_label = action.payload.get("supervisor") or "Alice Namubiru (Supervisor Escalation)"
                    srv_req.status = "escalated_to_supervisor"
                    srv_req.escalated_at = now
                    srv_req.assigned_staff_name = sup_label
                    srv_req.assigned_staff_role = "Front Office Supervisor"
                    escalations += 1
                    try:
                        from app.services.hotel_notification_service import dispatch_staff_notification

                        await dispatch_staff_notification(
                            session,
                            srv_req.property_id,
                            category="sla_breach",
                            severity="critical",
                            title=f"Service SLA Escalated: Room {srv_req.room_number} ({srv_req.guest_name})",
                            message=f"{srv_req.request_title} breached response SLA and escalated to {sup_label}.",
                            stay_ref=srv_req.stay_ref,
                            target_role="Front Office Supervisor",
                            commit=False,
                        )
                    except Exception as n_exc:
                        logger.warning("Failed to record service SLA breach notification: %s", n_exc)
                action.status = "completed"
                action.executed_at = now

            elif action.kind == "dormant_wakeup":
                from app.hotel_models import AbandonedBookingInsightORM

                ab_id = action.payload.get("abandoned_id")
                ab_stmt = select(AbandonedBookingInsightORM).where(AbandonedBookingInsightORM.id == ab_id)
                res_ab = await session.execute(ab_stmt)
                ab_row = res_ab.scalars().first()
                if ab_row and ab_row.lifecycle_state == "dormant":
                    ab_row.lifecycle_state = "nurture"
                    ab_row.winback_status = "wakeup_triggered"
                    ab_row.updated_at = now
                    reminders += 1
                action.status = "completed"
                action.executed_at = now

            else:
                action.status = "completed"
                action.executed_at = now

            processed += 1
        except Exception as exc:
            action.last_error = str(exc)
            if action.attempts >= 3:
                action.status = "failed"
            logger.error("Error executing scheduled action %s: %s", action.id, exc)

    await session.commit()
    return {
        "processed": processed,
        "reminders": reminders,
        "escalations": escalations,
        "timestamp": now.isoformat(),
    }


# ---------------------------------------------------------------------------
# 6. Decision Velocity Performance Stats
# ---------------------------------------------------------------------------


async def get_decision_velocity_stats(
    session: AsyncSession,
    property_id: str | None = None,
    staff_id: str | None = None,
) -> dict[str, Any]:
    """Calculate SLA resolution metrics: median turnaround, breach rate, value saved.
    Supports operator-scoped metrics when staff_id is provided.
    """
    from app.hotel_models import HotelStaffORM

    staff = None
    clean_staff_id = staff_id if isinstance(staff_id, str) and staff_id.strip() else None
    if clean_staff_id:
        staff = await session.get(HotelStaffORM, clean_staff_id)
        if not staff and property_id and not clean_staff_id.startswith(f"{property_id}_"):
            staff = await session.get(HotelStaffORM, f"{property_id}_{clean_staff_id}")

    query = select(ApprovalRequestORM).where(ApprovalRequestORM.resolved_at.is_not(None))
    if property_id:
        query = query.where(ApprovalRequestORM.property_id == property_id)

    res = await session.execute(query)
    all_resolved = res.scalars().all()

    operator_scoped = False
    staff_name = None
    staff_role = None
    staff_tier = None
    resolved_requests = all_resolved

    if staff:
        operator_scoped = True
        staff_name = staff.name
        staff_role = staff.role
        staff_tier = staff.tier
        matching = [
            r for r in all_resolved
            if r.resolved_by and (staff.name.lower() in r.resolved_by.lower() or staff.role.lower() in r.resolved_by.lower())
        ]
        if not matching:
            # Fallback to tier-matched queue resolutions
            matching = [r for r in all_resolved if (r.current_tier or 0) == staff.tier]
        if matching:
            resolved_requests = matching

    total_resolved = len(resolved_requests)
    if total_resolved == 0:
        return {
            "total_resolved": 0,
            "median_turnaround_minutes": 0.0,
            "sla_breach_rate_pct": 0.0,
            "total_value_usd": 0.0,
            "approved_count": 0,
            "countered_count": 0,
            "declined_count": 0,
            "operator_scoped": operator_scoped,
            "staff_name": staff_name,
            "staff_role": staff_role,
            "staff_tier": staff_tier,
        }

    durations = sorted([r.resolution_minutes or 0.0 for r in resolved_requests])
    median_duration = durations[total_resolved // 2]
    breached_count = sum(1 for r in resolved_requests if r.escalated_at is not None)
    total_value = sum(r.value_at_risk_usd for r in resolved_requests)

    approved = sum(1 for r in resolved_requests if r.outcome == "approved")
    countered = sum(1 for r in resolved_requests if r.outcome == "countered")
    declined = sum(1 for r in resolved_requests if r.outcome == "declined")

    return {
        "total_resolved": total_resolved,
        "median_turnaround_minutes": round(median_duration, 1),
        "sla_breach_rate_pct": round((breached_count / total_resolved) * 100.0, 1),
        "total_value_usd": round(total_value, 2),
        "approved_count": approved,
        "countered_count": countered,
        "declined_count": declined,
        "operator_scoped": operator_scoped,
        "staff_name": staff_name,
        "staff_role": staff_role,
        "staff_tier": staff_tier,
    }
