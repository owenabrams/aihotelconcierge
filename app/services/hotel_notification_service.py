# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Proactive Hotel Staff Notification Service (OTA Inbound & SLA Escalations).

Ensures staff immediately receive email + persistent in-app Ops Cockpit alerts when:
- An OTA email arrives (Booking.com, Expedia, Agoda, Airbnb, Direct confirmation/modification/payment_failed/cancellation/inquiry)
- A guest request or SLA escalation is created or breached
- A guest submits a Room Change / Upgrade request
"""

from __future__ import annotations

from html import escape
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailSenderResolver, get_email_provider_for_hotel
from app.hotel_models import HotelStaffNotificationORM, HotelStaffORM, PropertyORM
from app.settings import effective_public_base_url, get_settings

logger = logging.getLogger(__name__)

_SYNTHETIC_EMAIL_DOMAINS = ("example.com", ".local", ".test")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_valid_staff_email(email: str | None) -> bool:
    if not email or "@" not in email:
        return False
    low = email.strip().lower()
    return not any(low.endswith(sfx) for sfx in _SYNTHETIC_EMAIL_DOMAINS)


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


def serialize_notification(n: HotelStaffNotificationORM) -> dict[str, Any]:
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
) -> dict[str, Any]:
    """Persist a staff notification for Ops Cockpit and dispatch email/WhatsApp alert links."""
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
        created_at=_utcnow(),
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
    limit: int = 30,
) -> dict[str, Any]:
    """Return unread badge count and recent staff notifications scoped to a single property."""
    unread_stmt = select(func.count(HotelStaffNotificationORM.id)).where(
        HotelStaffNotificationORM.property_id == property_id,
        HotelStaffNotificationORM.is_read.is_(False),
    )
    unread_count = int((await session.execute(unread_stmt)).scalar() or 0)

    list_stmt = select(HotelStaffNotificationORM).where(
        HotelStaffNotificationORM.property_id == property_id
    )
    if unread_only:
        list_stmt = list_stmt.where(HotelStaffNotificationORM.is_read.is_(False))
    list_stmt = list_stmt.order_by(desc(HotelStaffNotificationORM.created_at)).limit(max(1, min(limit, 100)))
    rows = (await session.execute(list_stmt)).scalars().all()
    return {
        "property_id": property_id,
        "unread_count": unread_count,
        "notifications": [serialize_notification(r) for r in rows],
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
    return serialize_notification(row)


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
