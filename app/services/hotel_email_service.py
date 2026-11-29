# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Shared lifecycle email dispatchers & branded voucher/receipt templates for hotel guests."""

from __future__ import annotations

from html import escape
import logging
import re
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import (
    EmailSenderResolver,
    get_email_provider,
    get_email_provider_for_hotel,
)
from app.settings import effective_public_base_url, get_settings

logger = logging.getLogger(__name__)

_SYNTHETIC_EMAIL_SUFFIXES = ("@guest.local", ".local", ".test")


def _extract_embedded_body(invoice_html: str) -> str:
    """Extract inner <body> markup from a standalone print invoice HTML document."""
    match = re.search(r"<body[^>]*>(.*?)</body>", invoice_html, re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else invoice_html


def _is_dispatchable_email(email: str | None) -> bool:
    if not email or "@" not in email:
        return False
    clean = email.strip().lower()
    return not any(clean.endswith(sfx) for sfx in _SYNTHETIC_EMAIL_SUFFIXES)


async def _send_property_email(
    session: AsyncSession,
    property_id: str | None,
    *,
    to: str | None,
    subject: str,
    html: str,
    category: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Resolve property sender + dispatch via configured EmailProvider with graceful failure handling."""
    if not _is_dispatchable_email(to):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    assert to is not None
    try:
        sender = await EmailSenderResolver.resolve_for_hotel(session, property_id)
        provider = await get_email_provider_for_hotel(session, property_id)
        msg_id = await provider.send(
            to=to.strip(),
            subject=subject,
            html=html,
            category=category,
            from_email=sender.from_header,
            reply_to=sender.reply_to,
            idempotency_key=idempotency_key,
        )
        dispatched = not str(msg_id).startswith("mock_")
        return {
            "email_dispatched": dispatched,
            "message_id": msg_id,
            "sender": sender.from_header,
            "reply_to": sender.reply_to,
        }
    except Exception as exc:
        logger.warning("Lifecycle email [%s] failed for %s: %s", category, to, exc)
        return {"email_dispatched": False, "reason": str(exc)}


async def _resolve_guest_portal_path(session: AsyncSession, prop_id: str) -> str:
    """Return canonical guest portal path, preserving legacy `/hotel/guest` for KHotels."""
    if prop_id == "prop_khotels_entebbe":
        return "/hotel/guest"
    from app.hotel_models import PropertyORM

    prop_row = await session.get(PropertyORM, prop_id)
    prop_slug = (
        prop_row.slug.strip()
        if prop_row and getattr(prop_row, "slug", None)
        else ("josire-residence" if prop_id == "prop_josire_residence" else prop_id.removeprefix("prop_").replace("_", "-"))
    )
    return f"/hotel/{escape(prop_slug)}/guest"


async def dispatch_booking_voucher_email(
    session: AsyncSession,
    stay: Any,
    *,
    amount_paid_usd: float | None = None,
    payment_method_label: str | None = None,
    payment_reference: str | None = None,
    authorized_by: str | None = None,
    category: str = "booking_voucher",
) -> dict[str, Any]:
    """Dispatch a branded Official Booking Voucher respecting rate_suppressed & multi-tenant branding."""
    if not _is_dispatchable_email(getattr(stay, "guest_email", None)):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    portal_path = await _resolve_guest_portal_path(session, prop_id)
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    status_val = (getattr(stay, "processing_status", None) or "created").strip()
    from app.services.hotel_resume_service import make_stay_resume_token

    tok = make_stay_resume_token(prop_id, str(ref))
    guest_portal_url = f"{base_url}{portal_path}?property_id={escape(prop_id)}&ref={escape(ref)}&token={tok}&status={escape(status_val)}"

    is_suppressed = bool(getattr(stay, "rate_suppressed", False))
    voucher_code = getattr(stay, "tour_operator_voucher", None) or ref
    total_usd = float(getattr(stay, "payout_total_usd", 0.0) or 0.0)
    paid_usd = float(amount_paid_usd or 0.0)
    balance_usd = max(0.0, round(total_usd - paid_usd, 2))
    room_no = getattr(stay, "assigned_room_number", None)

    if is_suppressed:
        pricing_rows = f"""
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Rate Schedule:</td><td style="font-weight:bold;color:#0f172a;">Confidential Tour Package (Prepaid)</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Package Voucher:</td><td style="font-weight:bold;font-family:monospace;color:#0f172a;">{escape(str(voucher_code))}</td></tr>
        """
    else:
        pricing_rows = f"""
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Agreed Total Quote:</td><td style="font-weight:bold;color:#0f172a;">${total_usd:,.2f} USD</td></tr>
        """
        if paid_usd > 0:
            pricing_rows += f"""
              <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Amount Paid Now:</td><td style="font-weight:bold;color:#047857;">${paid_usd:,.2f} USD</td></tr>
              <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Remaining Balance:</td><td style="font-weight:bold;color:#0f172a;">${balance_usd:,.2f} USD</td></tr>
            """
        if payment_method_label:
            pricing_rows += f"""
              <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Payment Method:</td><td style="font-weight:bold;color:#0f172a;">{escape(payment_method_label)}</td></tr>
            """
        if payment_reference:
            pricing_rows += f"""
              <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Transaction Ref:</td><td style="font-weight:bold;font-family:monospace;color:#0f172a;">{escape(payment_reference)}</td></tr>
            """

    room_line = (
        f'<tr><td style="padding:6px 12px 6px 0;color:#64748b;">Reserved Room:</td><td style="font-weight:bold;color:#0f172a;">Room {escape(str(room_no))} (Reserved — Complete Stay Verification on arrival to check in)</td></tr>'
        if room_no
        else ""
    )
    badge_text = "Room Reserved & Allotment Locked" if status_val in ("confirmed", "pre_arrival_checked_in", "checked_in") or paid_usd > 0 else "Reservation Voucher"
    brand_color = escape(sender.brand_color or "#FF385C")
    brand_name = escape(sender.brand_name)

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:22px 24px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;opacity:0.9;">{escape(badge_text)}</div>
        <h2 style="margin:6px 0 0;font-size:20px;font-weight:800;">{brand_name} — Official Booking Voucher</h2>
      </div>
      <div style="padding:24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>Your reservation details at <strong>{brand_name}</strong> are reserved in our hotel register. Present voucher reference <strong style="font-family:monospace;">{escape(ref)}</strong> upon arrival and complete quick <strong>Stay Verification</strong> in your Digital Pass to fully check in.</p>
        <table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:13px;background:#f8fafc;border-radius:12px;padding:12px;">
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Voucher / Ref:</td><td style="font-weight:bold;font-family:monospace;color:#0f172a;">{escape(ref)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Suite / Package:</td><td style="font-weight:bold;color:#0f172a;">{escape(stay.room_type_name or 'Standard Room')}</td></tr>
          {room_line}
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Stay Dates:</td><td style="font-weight:bold;color:#0f172a;">{escape(stay.check_in_date)} to {escape(stay.check_out_date)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Guests:</td><td style="font-weight:bold;color:#0f172a;">{int(getattr(stay, 'num_adults', 1) or 1)} Guest(s)</td></tr>
          {pricing_rows}
        </table>
        <div style="margin:22px 0;text-align:center;">
          <a href="{guest_portal_url}" style="display:inline-block;background:{brand_color};color:#ffffff;padding:12px 24px;border-radius:10px;text-decoration:none;font-weight:700;font-size:14px;">Open Digital Pre-Arrival Pass &amp; Folio</a>
        </div>
        <p style="font-size:12px;color:#64748b;margin-bottom:0;">Need airport chauffeur staging or room adjustments? Simply reply to this email to reach Reception directly.</p>
      </div>
    </div>
    """

    return await _send_property_email(
        session,
        prop_id,
        to=stay.guest_email,
        subject=f"Official Booking Voucher — {sender.brand_name} ({ref})",
        html=html,
        category=category,
    )


async def dispatch_checkin_confirmation_email(
    session: AsyncSession,
    stay: Any,
    *,
    mode: str = "pre_arrival",
    flight_number: str | None = None,
    flight_eta: str | None = None,
    dietary_preferences: list[str] | None = None,
) -> dict[str, Any]:
    """Dispatch express check-in or front-desk digital key activation email."""
    if not _is_dispatchable_email(getattr(stay, "guest_email", None)):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    portal_path = await _resolve_guest_portal_path(session, prop_id)
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    room_no = getattr(stay, "assigned_room_number", None)
    room_q = f"&room={escape(str(room_no))}" if room_no else ""
    from app.services.hotel_resume_service import make_stay_resume_token

    tok = make_stay_resume_token(prop_id, str(ref))
    portal_url = f"{base_url}{portal_path}?property_id={escape(prop_id)}&ref={escape(ref)}&token={tok}&status={escape(stay.processing_status or 'confirmed')}{room_q}"
    brand_color = escape(sender.brand_color or "#FF385C")

    if mode == "front_desk":
        heading = f"Welcome In-House — Digital Room Key Ready ({escape(sender.brand_name)})"
        lead = "You are officially checked in. Use your Digital Resident Companion to order dining, request housekeeping, or review your live folio."
    else:
        heading = f"Pre-Arrival Check-In Confirmed — {escape(sender.brand_name)}"
        lead = "Your travel preferences and express check-in profile have been saved for priority arrival."

    details = ""
    if room_no:
        details += f"<li><strong>Assigned Suite / Room:</strong> Room {escape(str(room_no))}</li>"
    if flight_number:
        details += f"<li><strong>Airport Chauffeur Pickup:</strong> Flight {escape(flight_number)} ({escape(flight_eta or 'Scheduled')})</li>"
    if dietary_preferences:
        details += f"<li><strong>Culinary Preferences:</strong> {escape(', '.join(dietary_preferences))}</li>"

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:20px 24px;">
        <h2 style="margin:0;font-size:19px;font-weight:800;">{heading}</h2>
      </div>
      <div style="padding:24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>{lead}</p>
        <ul style="padding-left:18px;color:#334155;">
          <li><strong>Reservation Ref:</strong> {escape(ref)}</li>
          <li><strong>Room Category:</strong> {escape(stay.room_type_name or 'Standard Room')}</li>
          {details}
        </ul>
        <div style="margin:22px 0;text-align:center;">
          <a href="{portal_url}" style="display:inline-block;background:{brand_color};color:#ffffff;padding:12px 24px;border-radius:10px;text-decoration:none;font-weight:700;font-size:14px;">Open Digital Guest Companion</a>
        </div>
      </div>
    </div>
    """
    return await _send_property_email(
        session,
        prop_id,
        to=stay.guest_email,
        subject=f"{heading} ({ref})",
        html=html,
        category=f"checkin_{mode}",
    )


async def dispatch_payment_receipt_email(
    session: AsyncSession,
    stay: Any,
    *,
    amount_usd: float,
    amount_ugx: float | None = None,
    payment_method: str,
    payment_reference: str,
    description: str,
    category: str = "payment_receipt",
) -> dict[str, Any]:
    """Dispatch a payment receipt after folio settlement or STK Push completion."""
    if not _is_dispatchable_email(getattr(stay, "guest_email", None)):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    portal_path = await _resolve_guest_portal_path(session, prop_id)
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    from app.services.hotel_resume_service import make_stay_resume_token

    tok = make_stay_resume_token(prop_id, str(ref))
    portal_url = f"{base_url}{portal_path}?property_id={escape(prop_id)}&ref={escape(ref)}&token={tok}&status={escape(stay.processing_status or 'confirmed')}"
    brand_color = escape(sender.brand_color or "#FF385C")

    is_suppressed = bool(getattr(stay, "rate_suppressed", False))
    amt_str = (
        "Settled (Confidential Package Folio)"
        if is_suppressed
        else f"${amount_usd:,.2f} USD" + (f" (UGX {int(amount_ugx):,})" if amount_ugx else "")
    )

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:20px 24px;">
        <h2 style="margin:0;font-size:19px;font-weight:800;">{escape(sender.brand_name)} — Payment Receipt</h2>
      </div>
      <div style="padding:24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>We have received and verified your payment in the hotel folio ledger.</p>
        <table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:13px;background:#f8fafc;border-radius:12px;">
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Reservation Ref:</td><td style="font-weight:bold;font-family:monospace;">{escape(ref)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Item / Folio:</td><td style="font-weight:bold;">{escape(description)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Amount Verified:</td><td style="font-weight:bold;color:#047857;">{escape(amt_str)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Payment Method:</td><td style="font-weight:bold;">{escape(payment_method)}</td></tr>
          <tr><td style="padding:6px 12px 6px 0;color:#64748b;">Transaction Ref:</td><td style="font-weight:bold;font-family:monospace;">{escape(payment_reference)}</td></tr>
        </table>
        <div style="margin:20px 0;text-align:center;">
          <a href="{portal_url}" style="display:inline-block;background:{brand_color};color:#ffffff;padding:11px 22px;border-radius:10px;text-decoration:none;font-weight:700;font-size:13px;">View Updated Digital Folio</a>
        </div>
      </div>
    </div>
    """
    return await _send_property_email(
        session,
        prop_id,
        to=stay.guest_email,
        subject=f"Payment Receipt Confirmed — {sender.brand_name} ({payment_reference})",
        html=html,
        category=category,
    )


async def dispatch_checkout_statement_email(
    session: AsyncSession,
    stay: Any,
    invoice_html: str,
) -> dict[str, Any]:
    """Dispatch departure thank-you email embedding the certified itemized folio statement."""
    if not _is_dispatchable_email(getattr(stay, "guest_email", None)):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    from app.hotel_models import PropertyORM

    _prop_row = await session.get(PropertyORM, prop_id)
    _prop_slug = (
        _prop_row.slug.strip()
        if _prop_row and getattr(_prop_row, "slug", None)
        else ("josire-residence" if prop_id == "prop_josire_residence" else "khotels-entebbe")
    )
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    invoice_url = f"{base_url}/api/properties/{escape(prop_id)}/folios/{escape(ref)}/invoice?folio=all&is_guest_facing=true"
    brand_color = escape(sender.brand_color or "#FF385C")
    embedded_statement = _extract_embedded_body(invoice_html)

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:740px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:20px 24px;">
        <h2 style="margin:0;font-size:19px;font-weight:800;">Thank You for Staying with {escape(sender.brand_name)}</h2>
      </div>
      <div style="padding:20px 24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>Thank you for checking out with us at <strong>{escape(sender.brand_name)}</strong>. Enclosed below is your certified itemized Tax Invoice &amp; Folio Statement for reservation <strong>{escape(ref)}</strong>.</p>
        <p style="margin:14px 0;"><a href="{invoice_url}" style="color:{brand_color};font-weight:700;text-decoration:underline;">Open Printable A4 Statement in Browser</a></p>
        <div style="border-top:2px solid #e2e8f0;padding-top:16px;margin-top:16px;">
          {embedded_statement}
        </div>
      </div>
    </div>
    """
    return await _send_property_email(
        session,
        prop_id,
        to=stay.guest_email,
        subject=f"Departure Folio Statement & Tax Invoice — {sender.brand_name} ({ref})",
        html=html,
        category="checkout_folio_statement",
    )


async def dispatch_magic_resume_link_email(
    session: AsyncSession,
    stay: Any,
    *,
    to_email: str | None = None,
) -> dict[str, Any]:
    """Send a passwordless signed Stay Resume Link to a guest so they can continue check-in or view folio."""
    recipient = (to_email or getattr(stay, "guest_email", None) or "").strip()
    if not _is_dispatchable_email(recipient):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    portal_path = await _resolve_guest_portal_path(session, prop_id)
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    from app.services.hotel_resume_service import make_stay_resume_token

    tok = make_stay_resume_token(prop_id, str(ref))
    portal_url = f"{base_url}{portal_path}?property_id={escape(prop_id)}&ref={escape(str(ref))}&token={tok}"
    brand_color = escape(sender.brand_color or "#FF385C")

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:20px 24px;">
        <h2 style="margin:0;font-size:19px;font-weight:800;">{escape(sender.brand_name)} — Continue Your Stay</h2>
      </div>
      <div style="padding:24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>No password or login is required. Open your private stay link below to resume digital check-in, check your assigned room, request room changes, or order in-room dining &amp; drinks.</p>
        <p><strong>Reservation Ref:</strong> <code>{escape(str(ref))}</code> &bull; {escape(stay.check_in_date)} to {escape(stay.check_out_date)}</p>
        <div style="margin:22px 0;text-align:center;">
          <a href="{portal_url}" style="display:inline-block;background:{brand_color};color:#ffffff;padding:12px 24px;border-radius:10px;text-decoration:none;font-weight:700;font-size:14px;">Resume My Stay Pass</a>
        </div>
      </div>
    </div>
    """
    return await _send_property_email(
        session,
        prop_id,
        to=recipient,
        subject=f"Your Stay Resume Link — {sender.brand_name} ({ref})",
        html=html,
        category="stay_resume_link",
    )


async def dispatch_room_change_status_email(
    session: AsyncSession,
    stay: Any,
    req: Any,
) -> dict[str, Any]:
    """Notify guest when Front Desk approves or declines a room change / upgrade request."""
    if not _is_dispatchable_email(getattr(stay, "guest_email", None)):
        return {"email_dispatched": False, "reason": "no_dispatchable_recipient"}

    prop_id = getattr(stay, "property_id", None) or "prop_khotels_entebbe"
    sender = await EmailSenderResolver.resolve_for_hotel(session, prop_id)
    portal_path = await _resolve_guest_portal_path(session, prop_id)
    base_url = await effective_public_base_url(get_settings(), session)
    ref = stay.ota_confirmation_no or stay.id
    from app.services.hotel_resume_service import make_stay_resume_token

    tok = make_stay_resume_token(prop_id, str(ref))
    portal_url = f"{base_url}{portal_path}?property_id={escape(prop_id)}&ref={escape(str(ref))}&token={tok}"
    brand_color = escape(sender.brand_color or "#FF385C")

    approved = getattr(req, "status", "") == "approved_completed"
    title = (
        f"Room Change Confirmed — Room {escape(str(req.assigned_new_room_number))}"
        if approved
        else "Update on Your Room Change Request"
    )
    body_line = (
        f"Reception has updated your stay <strong>{escape(str(ref))}</strong> to <strong>{escape(str(req.requested_room_type))}</strong> (Room <strong>{escape(str(req.assigned_new_room_number))}</strong>)."
        if approved
        else f"Regarding your room change request for <strong>{escape(str(ref))}</strong>: {escape(str(req.staff_notes or 'Please contact Front Desk for options.'))}"
    )

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:600px;margin:0 auto;border:1px solid #e2e8f0;border-radius:16px;overflow:hidden;background:#ffffff;">
      <div style="background:{brand_color};color:#ffffff;padding:20px 24px;">
        <h2 style="margin:0;font-size:19px;font-weight:800;">{title}</h2>
      </div>
      <div style="padding:24px;color:#1e293b;font-size:14px;line-height:1.5;">
        <p style="margin-top:0;">Dear <strong>{escape(stay.guest_name)}</strong>,</p>
        <p>{body_line}</p>
        <div style="margin:20px 0;text-align:center;">
          <a href="{portal_url}" style="display:inline-block;background:{brand_color};color:#ffffff;padding:12px 24px;border-radius:10px;text-decoration:none;font-weight:700;font-size:13px;">Open Updated Digital Stay Pass</a>
        </div>
      </div>
    </div>
    """
    return await _send_property_email(
        session,
        prop_id,
        to=stay.guest_email,
        subject=f"{title} — {sender.brand_name} ({ref})",
        html=html,
        category="room_change_status",
    )
