# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Proactive Hotel Staff Notification Service (OTA Inbound & SLA Escalations).

Ensures staff immediately receive email + persistent in-app Ops Cockpit alerts when:
- An OTA email arrives (Booking.com, Expedia, Agoda, Airbnb, Direct confirmation/modification/payment_failed/cancellation/inquiry)
- A guest request or SLA escalation is created or breached
- A guest submits a Room Change / Upgrade request
"""

from __future__ import annotations

from html import escape
import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from sqlalchemy import case, desc, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailSenderResolver, get_email_provider_for_hotel
from app.hotel_models import (
    ApprovalRequestORM,
    GuestServiceRequestORM,
    HotelRegistrationCardORM,
    HotelRoomChangeRequestORM,
    HotelStaffNotificationORM,
    HotelStaffORM,
    OtaBookingLogORM,
    PropertyORM,
)
from app.settings import effective_public_base_url, get_settings

logger = logging.getLogger(__name__)

_SYNTHETIC_EMAIL_DOMAINS = ("example.com", ".local", ".test")
_SEVERITY_RANK: dict[str, int] = {
    "critical": 0,
    "urgent": 0,
    "high": 1,
    "warning": 1,
    "normal": 2,
    "info": 2,
}
_CLOSED_STAY_STATUSES = ("cancelled", "checked_out")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_valid_staff_email(email: str | None) -> bool:
    if not email or "@" not in email:
        return False
    low = email.strip().lower()
    return not any(low.endswith(sfx) for sfx in _SYNTHETIC_EMAIL_DOMAINS)


def _normalize_ref_candidates(val: str | None) -> list[str]:
    clean = (val or "").strip().lower()
    if not clean:
        return []
    stripped = clean.lstrip("#").strip()
    if stripped and stripped != clean:
        return [clean, stripped]
    return [clean]


def _preferred_dossier_ref(
    stay_ref: str | None,
    approval_id: str | None,
    notif_id: str | None = None,
) -> str | None:
    """Resolve the most reliable dossier identifier for a staff notification."""
    clean_stay = (stay_ref or "").strip() or None
    clean_appr = (approval_id or "").strip() or None
    clean_notif = (notif_id or "").strip() or None
    if clean_appr and (not clean_stay or clean_stay.startswith("hcase_")):
        return clean_appr
    return clean_stay or clean_appr or clean_notif


def _build_dedup_key(
    property_id: str,
    category: str,
    stay_ref: str | None,
    approval_id: str | None,
    title: str,
) -> str:
    anchor = (approval_id or stay_ref or title[:80] or "alert").strip().lstrip("#").lower()
    cat = (category or "general").strip().lower()
    return f"{property_id}:{cat}:{anchor}"[:250]


def _build_snapshot_payload(
    *,
    title: str,
    message: str,
    category: str,
    severity: str,
    source_channel: str | None,
    stay_ref: str | None,
    approval_id: str | None,
    target_role: str | None,
    whatsapp_alert_url: str | None,
    captured_at: datetime,
) -> dict[str, Any]:
    return {
        "title": title[:250],
        "message": message,
        "category": category,
        "severity": severity,
        "source_channel": source_channel,
        "stay_ref": stay_ref,
        "approval_id": approval_id,
        "target_role": target_role,
        "whatsapp_alert_url": whatsapp_alert_url,
        "captured_at": captured_at.isoformat(),
    }


def _parse_snapshot(n: HotelStaffNotificationORM) -> dict[str, Any]:
    raw = getattr(n, "snapshot_json", None)
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed:
                return parsed
        except Exception:
            pass
    return {
        "title": n.title,
        "message": n.message,
        "category": n.category,
        "severity": n.severity,
        "source_channel": n.source_channel,
        "stay_ref": n.stay_ref,
        "approval_id": n.approval_id,
        "target_role": n.target_role,
        "whatsapp_alert_url": n.whatsapp_alert_url,
        "captured_at": n.created_at.isoformat() if n.created_at else None,
    }


def serialize_notification(
    n: HotelStaffNotificationORM,
    *,
    target_status: str | None = None,
    stay_closed: bool = False,
) -> dict[str, Any]:
    inferred_target = target_status or (
        "alert_only" if (not (n.stay_ref or "").strip() and not (n.approval_id or "").strip()) else "live"
    )
    last_seen = getattr(n, "last_seen_at", None) or n.created_at
    occ_raw = getattr(n, "occurrence_count", None)
    occurrence_count = max(1, int(occ_raw or 1))
    return {
        "id": n.id,
        "property_id": n.property_id,
        "category": n.category,
        "severity": n.severity,
        "title": n.title,
        "message": n.message,
        "source_channel": n.source_channel,
        "stay_ref": n.stay_ref,
        "approval_id": n.approval_id,
        "dossier_ref": _preferred_dossier_ref(n.stay_ref, n.approval_id, n.id),
        "target_status": inferred_target,
        "stay_closed": bool(stay_closed),
        "dedup_key": getattr(n, "dedup_key", None),
        "occurrence_count": occurrence_count,
        "last_seen_at": last_seen.isoformat() if last_seen else None,
        "snapshot": _parse_snapshot(n),
        "target_role": n.target_role,
        "target_staff_email": n.target_staff_email,
        "email_alert_sent": bool(n.email_alert_sent),
        "whatsapp_alert_url": n.whatsapp_alert_url,
        "is_read": bool(n.is_read),
        "is_acknowledged": bool(n.is_read),
        "acknowledged_by": n.acknowledged_by,
        "acknowledged_at": n.acknowledged_at.isoformat() if n.acknowledged_at else None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


async def _resolve_property_Recipients(
    session: AsyncSession,
    property_id: str,
    target_role: str | None = None,
) -> tuple[list[str], str | None]:
    """Resolve property-scoped staff email recipients + WhatsApp hotline."""
    from app.services.hotel_domain_service import HotelDomainService

    eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, property_id)
    gm_email = (eff_cfg.get("gm_escalation_email") or "").strip() if isinstance(eff_cfg, dict) else ""
    from_email = (eff_cfg.get("from_email") or "").strip() if isinstance(eff_cfg, dict) else ""
    wa_number = (eff_cfg.get("whatsapp_number") or "").strip() if isinstance(eff_cfg, dict) else ""

    staff_stmt = select(HotelStaffORM).where(
        HotelStaffORM.property_id == property_id,
        HotelStaffORM.is_active.is_(True),
    )
    staff_rows = (await session.execute(staff_stmt)).scalars().all()

    role_hint = (target_role or "").strip().lower()
    recipients: list[str] = []

    def _add(addr: str | None) -> None:
        if _is_valid_staff_email(addr):
            assert addr is not None
            clean = addr.strip()
            if clean not in recipients:
                recipients.append(clean)

    # 1. Explicit role matches on this property
    for st in staff_rows:
        st_role = (st.role or "").lower()
        if role_hint and (role_hint in st_role or any(w in st_role for w in role_hint.split() if len(w) > 3)):
            _add(st.email)

    # 2. Front Office / Reservations duty heads for this property
    for st in staff_rows:
        st_role = (st.role or "").lower()
        if any(k in st_role for k in ("front office", "reservations", "general manager", "supervisor")):
            _add(st.email)

    # 3. Property GM escalation email + settings fallback
    _add(gm_email)
    if not recipients:
        _add(from_email)
    if not recipients:
        _add(get_settings().SALESPERSON_EMAIL)

    wa_digits = re.sub(r"[^0-9]", "", wa_number)
    return recipients, (wa_digits or None)


async def _resolve_target_statuses(
    session: AsyncSession,
    property_id: str,
    rows: list[HotelStaffNotificationORM],
) -> dict[str, tuple[str, bool]]:
    """Batch-resolve target_status ('live' | 'archived' | 'alert_only') and stay_closed flags without N+1 queries."""
    if not rows:
        return {}

    row_candidates: dict[str, list[str]] = {}
    all_keys: set[str] = set()
    for r in rows:
        cands: list[str] = []
        for k in _normalize_ref_candidates(r.stay_ref) + _normalize_ref_candidates(r.approval_id):
            if k not in cands:
                cands.append(k)
                all_keys.add(k)
        row_candidates[r.id] = cands

    if not all_keys:
        return {r.id: ("alert_only", False) for r in rows}

    key_list = list(all_keys)
    live_keys: set[str] = set()
    closed_keys: set[str] = set()

    ota_rows = (
        await session.execute(
            select(
                OtaBookingLogORM.id,
                OtaBookingLogORM.ota_confirmation_no,
                OtaBookingLogORM.case_id,
                OtaBookingLogORM.processing_status,
            ).where(
                OtaBookingLogORM.property_id == property_id,
                or_(
                    func.lower(OtaBookingLogORM.id).in_(key_list),
                    func.lower(OtaBookingLogORM.ota_confirmation_no).in_(key_list),
                    func.lower(func.coalesce(OtaBookingLogORM.case_id, "")).in_(key_list),
                ),
            )
        )
    ).all()
    for oid, ota_no, case_id, proc_status in ota_rows:
        is_closed = (proc_status or "").strip().lower() in _CLOSED_STAY_STATUSES
        for raw_val in (oid, ota_no, case_id):
            for k in _normalize_ref_candidates(raw_val):
                live_keys.add(k)
                if is_closed:
                    closed_keys.add(k)

    appr_rows = (
        await session.execute(
            select(ApprovalRequestORM.id, ApprovalRequestORM.case_id).where(
                ApprovalRequestORM.property_id == property_id,
                or_(
                    func.lower(ApprovalRequestORM.id).in_(key_list),
                    func.lower(func.coalesce(ApprovalRequestORM.case_id, "")).in_(key_list),
                ),
            )
        )
    ).all()
    for aid, cid in appr_rows:
        for raw_val in (aid, cid):
            for k in _normalize_ref_candidates(raw_val):
                live_keys.add(k)

    srv_rows = (
        await session.execute(
            select(GuestServiceRequestORM.id, GuestServiceRequestORM.stay_ref).where(
                GuestServiceRequestORM.property_id == property_id,
                or_(
                    func.lower(GuestServiceRequestORM.id).in_(key_list),
                    func.lower(func.coalesce(GuestServiceRequestORM.stay_ref, "")).in_(key_list),
                ),
            )
        )
    ).all()
    for sid, sref in srv_rows:
        for raw_val in (sid, sref):
            for k in _normalize_ref_candidates(raw_val):
                live_keys.add(k)

    rc_rows = (
        await session.execute(
            select(HotelRoomChangeRequestORM.id, HotelRoomChangeRequestORM.stay_ref).where(
                HotelRoomChangeRequestORM.property_id == property_id,
                or_(
                    func.lower(HotelRoomChangeRequestORM.id).in_(key_list),
                    func.lower(func.coalesce(HotelRoomChangeRequestORM.stay_ref, "")).in_(key_list),
                ),
            )
        )
    ).all()
    for rid, rstay in rc_rows:
        for raw_val in (rid, rstay):
            for k in _normalize_ref_candidates(raw_val):
                live_keys.add(k)

    reg_rows = (
        await session.execute(
            select(HotelRegistrationCardORM.id, HotelRegistrationCardORM.stay_ref).where(
                HotelRegistrationCardORM.property_id == property_id,
                or_(
                    func.lower(HotelRegistrationCardORM.id).in_(key_list),
                    func.lower(func.coalesce(HotelRegistrationCardORM.stay_ref, "")).in_(key_list),
                ),
            )
        )
    ).all()
    for reg_id, reg_stay in reg_rows:
        for raw_val in (reg_id, reg_stay):
            for k in _normalize_ref_candidates(raw_val):
                live_keys.add(k)

    result: dict[str, tuple[str, bool]] = {}
    for r in rows:
        cands = row_candidates.get(r.id, [])
        if not cands:
            result[r.id] = ("alert_only", False)
        elif any(k in live_keys for k in cands):
            result[r.id] = ("live", any(k in closed_keys for k in cands))
        else:
            result[r.id] = ("archived", True)
    return result


async def dispatch_staff_notification(
    session: AsyncSession,
    property_id: str,
    *,
    category: str,
    severity: str,
    title: str,
    message: str,
    stay_ref: str | None = None,
    approval_id: str | None = None,
    source_channel: str | None = None,
    target_role: str | None = "Front Desk & Reservations",
    notify_email: bool = True,
    commit: bool = True,
    deduplicate: bool = True,
) -> dict[str, Any]:
    """Persist (or deduplicate into active alert) a staff notification for Ops Cockpit and dispatch email/WhatsApp links."""
    prop = await session.get(PropertyORM, property_id)
    prop_name = prop.name if prop else property_id
    prop_slug = (
        prop.slug.strip()
        if prop and getattr(prop, "slug", None)
        else ("josire-residence" if property_id == "prop_josire_residence" else "khotels-entebbe")
    )
    base_url = (await effective_public_base_url(get_settings(), session)).rstrip("/")
    ops_link = f"{base_url}/hotel/{quote(prop_slug, safe='')}/ops"
    dossier_target = _preferred_dossier_ref(stay_ref, approval_id)
    if dossier_target:
        ops_link += f"?open_dossier={quote(dossier_target, safe='')}"
    elif category in ("escalation", "sla_breach"):
        ops_link += "#sec-approvals"

    recipients, wa_digits = await _resolve_property_Recipients(session, property_id, target_role=target_role)
    primary_email = recipients[0] if recipients else None
    wa_text = f"[{prop_name}] {title}: {message} -> {ops_link}"
    wa_url = f"https://wa.me/{wa_digits}?text={quote(wa_text, safe='')}" if wa_digits else None

    email_sent = False
    if notify_email and recipients:
        try:
            sender = await EmailSenderResolver.resolve_for_hotel(session, property_id)
            provider = await get_email_provider_for_hotel(session, property_id)
            sev_badge = severity.upper()
            accent = "#DC2626" if severity == "critical" else ("#D97706" if severity == "high" else "#059669")
            html_body = f"""
            <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e5e7eb;border-radius:16px;overflow:hidden;background:#ffffff;">
              <div style="background:{accent};color:#ffffff;padding:18px 22px;">
                <div style="font-size:11px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;">{escape(prop_name)} &bull; {escape(sev_badge)} STAFF ALERT</div>
                <h2 style="margin:6px 0 0;font-size:18px;font-weight:800;">{escape(title)}</h2>
              </div>
              <div style="padding:22px;color:#111827;font-size:14px;line-height:1.5;">
                <p style="margin-top:0;">{escape(message)}</p>
                <table style="width:100%;border-collapse:collapse;font-size:13px;background:#f9fafb;border-radius:10px;margin:14px 0;">
                  <tr><td style="padding:6px 12px;color:#6b7280;">Property:</td><td style="padding:6px 12px;font-weight:700;">{escape(prop_name)}</td></tr>
                  {f'<tr><td style="padding:6px 12px;color:#6b7280;">Source Channel:</td><td style="padding:6px 12px;font-weight:700;">{escape(source_channel)}</td></tr>' if source_channel else ''}
                  {f'<tr><td style="padding:6px 12px;color:#6b7280;">Reservation Ref:</td><td style="padding:6px 12px;font-family:monospace;font-weight:700;">{escape(stay_ref)}</td></tr>' if stay_ref else ''}
                  {f'<tr><td style="padding:6px 12px;color:#6b7280;">Assigned Role:</td><td style="padding:6px 12px;font-weight:700;">{escape(target_role)}</td></tr>' if target_role else ''}
                </table>
                <div style="margin-top:20px;text-align:center;">
                  <a href="{escape(ops_link)}" style="display:inline-block;background:#111827;color:#ffffff;padding:12px 22px;border-radius:10px;text-decoration:none;font-weight:700;font-size:13px;">Open Operations Cockpit</a>
                </div>
              </div>
            </div>
            """
            for addr in recipients[:3]:
                await provider.send(
                    to=addr,
                    subject=f"[{sev_badge} ALERT] {prop_name}: {title}",
                    html=html_body,
                    category=f"staff_alert_{category}",
                    from_email=sender.from_header,
                    reply_to=sender.reply_to,
                )
            email_sent = True
        except Exception as exc:
            logger.warning("Staff email notification failed for %s (%s): %s", property_id, title, exc)

    now = _utcnow()
    dedup_key = _build_dedup_key(property_id, category, stay_ref, approval_id, title)
    snapshot_payload = _build_snapshot_payload(
        title=title,
        message=message,
        category=category,
        severity=severity,
        source_channel=source_channel,
        stay_ref=stay_ref,
        approval_id=approval_id,
        target_role=target_role,
        whatsapp_alert_url=wa_url,
        captured_at=now,
    )

    if deduplicate:
        existing = (
            await session.execute(
                select(HotelStaffNotificationORM)
                .where(
                    HotelStaffNotificationORM.property_id == property_id,
                    HotelStaffNotificationORM.dedup_key == dedup_key,
                    HotelStaffNotificationORM.is_read.is_(False),
                )
                .order_by(desc(HotelStaffNotificationORM.created_at))
                .limit(1)
            )
        ).scalars().first()
        if existing is not None:
            existing.occurrence_count = max(1, int(existing.occurrence_count or 1)) + 1
            existing.last_seen_at = now
            new_rank = _SEVERITY_RANK.get((severity or "").lower(), 2)
            cur_rank = _SEVERITY_RANK.get((existing.severity or "").lower(), 2)
            if new_rank < cur_rank:
                existing.severity = severity
            existing.title = title[:250]
            existing.message = message
            if stay_ref:
                existing.stay_ref = stay_ref
            if approval_id:
                existing.approval_id = approval_id
            if source_channel:
                existing.source_channel = source_channel
            if target_role:
                existing.target_role = target_role
            if primary_email:
                existing.target_staff_email = primary_email
            if wa_url:
                existing.whatsapp_alert_url = wa_url
            existing.email_alert_sent = bool(existing.email_alert_sent or email_sent)
            existing.snapshot_json = json.dumps(snapshot_payload)
            await session.flush()
            if commit:
                await session.commit()
            return serialize_notification(existing)

    notif = HotelStaffNotificationORM(
        id=f"notif_{uuid.uuid4().hex[:12]}",
        property_id=property_id,
        category=category,
        severity=severity,
        title=title[:250],
        message=message,
        source_channel=source_channel,
        stay_ref=stay_ref,
        approval_id=approval_id,
        target_role=target_role,
        target_staff_email=primary_email,
        email_alert_sent=email_sent,
        whatsapp_alert_url=wa_url,
        is_read=False,
        dedup_key=dedup_key,
        occurrence_count=1,
        last_seen_at=now,
        snapshot_json=json.dumps(snapshot_payload),
        created_at=now,
    )
    session.add(notif)
    await session.flush()
    if commit:
        await session.commit()
    return serialize_notification(notif)


async def list_staff_notifications(
    session: AsyncSession,
    property_id: str,
    *,
    unread_only: bool = False,
    status: str | None = None,
    category: str | None = None,
    q: str | None = None,
    offset: int = 0,
    limit: int = 30,
) -> dict[str, Any]:
    """Return unread/stale badge counts and filtered, severity-sorted, target-resolved notifications."""
    unread_stmt = select(func.count(HotelStaffNotificationORM.id)).where(
        HotelStaffNotificationORM.property_id == property_id,
        HotelStaffNotificationORM.is_read.is_(False),
    )
    unread_count = int((await session.execute(unread_stmt)).scalar() or 0)

    eff_status = "open" if unread_only else (status or "all").strip().lower()
    if eff_status not in ("open", "resolved", "all"):
        eff_status = "all"

    filters: list[Any] = [HotelStaffNotificationORM.property_id == property_id]
    if eff_status == "open":
        filters.append(HotelStaffNotificationORM.is_read.is_(False))
    elif eff_status == "resolved":
        filters.append(HotelStaffNotificationORM.is_read.is_(True))

    clean_cat = (category or "").strip().lower()
    if clean_cat and clean_cat != "all":
        if clean_cat in ("ota_booking", "ota_inbound"):
            filters.append(
                HotelStaffNotificationORM.category.in_(
                    ["ota_inbound", "ota_booking", "ota_payment_failed", "ota_cancellation"]
                )
            )
        elif clean_cat == "escalation":
            filters.append(HotelStaffNotificationORM.category.in_(["escalation", "sla_breach"]))
        else:
            filters.append(func.lower(HotelStaffNotificationORM.category) == clean_cat)

    clean_q = (q or "").strip().lower()
    if clean_q:
        like_pat = f"%{clean_q}%"
        filters.append(
            or_(
                func.lower(HotelStaffNotificationORM.title).like(like_pat),
                func.lower(HotelStaffNotificationORM.message).like(like_pat),
                func.lower(func.coalesce(HotelStaffNotificationORM.stay_ref, "")).like(like_pat),
                func.lower(func.coalesce(HotelStaffNotificationORM.approval_id, "")).like(like_pat),
                func.lower(HotelStaffNotificationORM.category).like(like_pat),
            )
        )

    total_count = int(
        (await session.execute(select(func.count(HotelStaffNotificationORM.id)).where(*filters))).scalar() or 0
    )

    sev_order = case(
        (func.lower(HotelStaffNotificationORM.severity).in_(("critical", "urgent")), 0),
        (func.lower(HotelStaffNotificationORM.severity).in_(("high", "warning")), 1),
        else_=2,
    )
    recency = func.coalesce(HotelStaffNotificationORM.last_seen_at, HotelStaffNotificationORM.created_at)

    safe_offset = max(0, int(offset or 0))
    safe_limit = max(1, min(int(limit or 30), 100))

    list_stmt = (
        select(HotelStaffNotificationORM)
        .where(*filters)
        .order_by(sev_order.asc(), desc(recency), desc(HotelStaffNotificationORM.created_at))
        .offset(safe_offset)
        .limit(safe_limit)
    )
    rows = (await session.execute(list_stmt)).scalars().all()
    target_map = await _resolve_target_statuses(session, property_id, list(rows))

    # Count open notifications that are stale (archived target or closed stay) for cleanup badge
    open_rows = (
        await session.execute(
            select(HotelStaffNotificationORM)
            .where(
                HotelStaffNotificationORM.property_id == property_id,
                HotelStaffNotificationORM.is_read.is_(False),
            )
            .order_by(desc(HotelStaffNotificationORM.created_at))
            .limit(500)
        )
    ).scalars().all()
    open_target_map = await _resolve_target_statuses(session, property_id, list(open_rows))
    stale_count = sum(
        1
        for r in open_rows
        if open_target_map.get(r.id, ("alert_only", False))[0] == "archived"
        or open_target_map.get(r.id, ("alert_only", False))[1]
    )

    return {
        "property_id": property_id,
        "unread_count": unread_count,
        "total_count": total_count,
        "stale_count": stale_count,
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": (safe_offset + len(rows)) < total_count,
        "status": eff_status,
        "notifications": [
            serialize_notification(
                r,
                target_status=target_map.get(r.id, ("alert_only", False))[0],
                stay_closed=target_map.get(r.id, ("alert_only", False))[1],
            )
            for r in rows
        ],
    }


async def acknowledge_notification(
    session: AsyncSession,
    property_id: str,
    notif_id: str,
    staff_name: str = "Front Desk Staff",
) -> dict[str, Any]:
    row = (
        await session.execute(
            select(HotelStaffNotificationORM).where(
                HotelStaffNotificationORM.property_id == property_id,
                HotelStaffNotificationORM.id == notif_id,
            ).limit(1)
        )
    ).scalars().first()
    if not row:
        raise KeyError(f"Notification '{notif_id}' not found on property '{property_id}'.")
    row.is_read = True
    row.acknowledged_by = (staff_name or "Front Desk Staff").strip()
    row.acknowledged_at = _utcnow()
    await session.flush()
    target_map = await _resolve_target_statuses(session, property_id, [row])
    t_status, s_closed = target_map.get(row.id, ("alert_only", False))
    return serialize_notification(row, target_status=t_status, stay_closed=s_closed)


async def acknowledge_all_notifications(
    session: AsyncSession,
    property_id: str,
    staff_name: str = "Front Desk Staff",
) -> int:
    now = _utcnow()
    res = await session.execute(
        update(HotelStaffNotificationORM)
        .where(
            HotelStaffNotificationORM.property_id == property_id,
            HotelStaffNotificationORM.is_read.is_(False),
        )
        .values(is_read=True, acknowledged_by=staff_name, acknowledged_at=now)
    )
    await session.flush()
    return int(res.rowcount or 0)


async def auto_resolve_notifications(
    session: AsyncSession,
    property_id: str,
    *,
    stay_ref: str | None = None,
    stay_refs: list[str | None] | None = None,
    approval_id: str | None = None,
    resolved_by: str = "System Auto-Resolve",
) -> int:
    """Resolve open alerts linked to an approval or stay when its lifecycle completes."""
    keys: set[str] = set()
    for raw in [stay_ref, approval_id, *(stay_refs or [])]:
        for k in _normalize_ref_candidates(raw):
            keys.add(k)
    if not keys:
        return 0
    key_list = list(keys)
    now = _utcnow()
    res = await session.execute(
        update(HotelStaffNotificationORM)
        .where(
            HotelStaffNotificationORM.property_id == property_id,
            HotelStaffNotificationORM.is_read.is_(False),
            or_(
                func.lower(func.coalesce(HotelStaffNotificationORM.stay_ref, "")).in_(key_list),
                func.lower(func.coalesce(HotelStaffNotificationORM.approval_id, "")).in_(key_list),
            ),
        )
        .values(
            is_read=True,
            acknowledged_by=(resolved_by or "System Auto-Resolve").strip()[:250],
            acknowledged_at=now,
        )
    )
    await session.flush()
    return int(res.rowcount or 0)


async def archive_stale_notifications(
    session: AsyncSession,
    property_id: str,
    *,
    staff_name: str = "Front Desk Staff",
    older_than_days: int | None = None,
) -> dict[str, Any]:
    """Archive open notifications whose linked booking/approval is missing, closed, or past age threshold."""
    open_rows = (
        await session.execute(
            select(HotelStaffNotificationORM).where(
                HotelStaffNotificationORM.property_id == property_id,
                HotelStaffNotificationORM.is_read.is_(False),
            )
        )
    ).scalars().all()

    target_map = await _resolve_target_statuses(session, property_id, list(open_rows))
    now = _utcnow()
    cutoff = (
        now - timedelta(days=int(older_than_days))
        if older_than_days is not None and int(older_than_days) >= 0
        else None
    )

    stale_ids: list[str] = []
    for r in open_rows:
        t_status, stay_closed = target_map.get(r.id, ("alert_only", False))
        is_old = False
        if cutoff is not None:
            ref_dt = r.last_seen_at or r.created_at
            if ref_dt is not None:
                if ref_dt.tzinfo is None:
                    ref_dt = ref_dt.replace(tzinfo=timezone.utc)
                if ref_dt < cutoff:
                    is_old = True
        if t_status == "archived" or stay_closed or is_old:
            stale_ids.append(r.id)

    archived_count = 0
    if stale_ids:
        ack_label = f"{(staff_name or 'Front Desk Staff').strip()} (Archive Stale)"[:250]
        res = await session.execute(
            update(HotelStaffNotificationORM)
            .where(
                HotelStaffNotificationORM.property_id == property_id,
                HotelStaffNotificationORM.id.in_(stale_ids),
            )
            .values(is_read=True, acknowledged_by=ack_label, acknowledged_at=now)
        )
        archived_count = int(res.rowcount or len(stale_ids))
        await session.flush()

    remaining_unread = int(
        (
            await session.execute(
                select(func.count(HotelStaffNotificationORM.id)).where(
                    HotelStaffNotificationORM.property_id == property_id,
                    HotelStaffNotificationORM.is_read.is_(False),
                )
            )
        ).scalar()
        or 0
    )
    return {
        "property_id": property_id,
        "archived_count": archived_count,
        "remaining_unread": remaining_unread,
    }
