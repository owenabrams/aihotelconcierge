# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Passwordless Guest Stay Resume & Lookup Service.

Lets guests reopen or continue their reservation journey across payment,
pre-arrival check-in, digital registration, and in-house services without
creating an account or password:
- Deterministic HMAC-signed booking resume links (`?ref=...&token=...`)
- "Find My Booking" lookup by exact Booking Reference OR Email/Phone + Last Name
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.hotel_models import OtaBookingLogORM, PropertyORM
from app.settings import get_settings


def _resume_hmac_secret() -> bytes:
    settings = get_settings()
    secret = (
        getattr(settings, "INTERNAL_API_TOKEN", None)
        or os.getenv("SESSION_SECRET_KEY")
        or os.getenv("INTERNAL_API_TOKEN")
        or "hotel-stay-resume-default-secret"
    )
    return str(secret).encode("utf-8")


def make_stay_resume_token(property_id: str, stay_ref: str) -> str:
    """Create a deterministic HMAC-SHA256 resume token for a property + stay reference."""
    msg = f"{(property_id or '').strip()}|{(stay_ref or '').strip().upper()}".encode("utf-8")
    return hmac.new(_resume_hmac_secret(), msg, hashlib.sha256).hexdigest()[:24]


def verify_stay_resume_token(token: str | None, property_id: str, stay_ref: str) -> bool:
    """Verify a passwordless resume token with constant-time comparison."""
    if not token or not stay_ref:
        return False
    expected = make_stay_resume_token(property_id, stay_ref)
    return hmac.compare_digest(str(token).strip(), expected)


async def resolve_property_slug(session: AsyncSession, property_id: str) -> str:
    prop = await session.get(PropertyORM, property_id)
    if prop and getattr(prop, "slug", None):
        return prop.slug.strip()
    if property_id == "prop_josire_residence":
        return "josire-residence"
    if property_id == "prop_khotels_entebbe":
        return "khotels-entebbe"
    stripped = property_id[5:] if property_id.startswith("prop_") else property_id
    return stripped.replace("_", "-")


def build_guest_resume_url(
    base_url: str,
    prop_slug: str,
    property_id: str,
    stay_ref: str,
) -> str:
    """Construct a zero-login guest stay resume link with signed token."""
    clean_base = (base_url or "").rstrip("/")
    tok = make_stay_resume_token(property_id, stay_ref)
    return (
        f"{clean_base}/hotel/{quote(prop_slug, safe='')}/guest"
        f"?property_id={quote(property_id, safe='')}"
        f"&ref={quote(stay_ref, safe='')}"
        f"&token={tok}"
    )


def _name_tokens_match(guest_name: str | None, query_name: str | None) -> bool:
    """Check whether all alphabetic name tokens from user input appear in the stay's guest_name."""
    if not guest_name or not query_name:
        return False
    g_clean = guest_name.strip().lower()
    q_clean = query_name.strip().lower()
    if not q_clean:
        return False
    if q_clean in g_clean:
        return True
    g_tokens = set(re.findall(r"[a-z]{2,}", g_clean))
    q_tokens = re.findall(r"[a-z]{2,}", q_clean)
    if not q_tokens or not g_tokens:
        return False
    return all(tok in g_tokens for tok in q_tokens) or q_tokens[-1] in g_tokens


def _normalize_phone_digits(raw: str | None) -> str:
    return re.sub(r"[^0-9]", "", raw or "")


def _stage_metadata(processing_status: str | None, has_reg_card: bool) -> tuple[str, str]:
    st = (processing_status or "created").strip().lower()
    if st == "checked_in":
        return "Checked In — Resident Companion", "Open Room Services & Live Folio"
    if st == "pre_arrival_checked_in":
        return "Pre-Arrival Check-In Completed", "View Digital Pass & Edit Preferences"
    if st in ("confirmed", "paid_confirmed"):
        if has_reg_card:
            return "Deposit Paid & Registration Signed", "Open Digital Pre-Arrival Pass"
        return "Deposit Confirmed — Ready for Digital Check-In", "Complete Digital Check-In & Signature"
    if st == "payment_failed":
        return "Payment Attention Needed", "Complete Guarantee Payment"
    return "Reservation Pending Deposit / Check-In", "Continue Reservation & Check-In"


async def lookup_guest_stays(
    session: AsyncSession,
    property_id: str,
    *,
    query: str,
    last_name: str | None = None,
    base_url: str = "",
) -> list[dict[str, Any]]:
    """Look up active guest stays by booking reference OR email/phone + last name (tenant-scoped)."""
    clean_q = (query or "").strip()
    if not clean_q:
        return []

    clean_q_low = clean_q.lower()
    q_digits = _normalize_phone_digits(clean_q)
    prop_slug = await resolve_property_slug(session, property_id)

    stmt = (
        select(OtaBookingLogORM)
        .where(
            OtaBookingLogORM.property_id == property_id,
            OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
        )
        .order_by(OtaBookingLogORM.created_at.desc())
    )
    stays = (await session.execute(stmt)).scalars().all()

    from app.services.hotel_registration_service import batch_registration_status_by_stay

    reg_map = await batch_registration_status_by_stay(session, property_id)

    matches: list[OtaBookingLogORM] = []
    for stay in stays:
        ref_low = (stay.ota_confirmation_no or "").strip().lower()
        email_low = (stay.guest_email or "").strip().lower()
        phone_digits = _normalize_phone_digits(stay.guest_phone)

        # 1. Exact booking reference match (no last-name gate needed; optional check if supplied)
        if clean_q_low == ref_low:
            if not last_name or _name_tokens_match(stay.guest_name, last_name):
                matches.append(stay)
            continue

        # 2. Email or Phone lookup requires a last_name verification match
        if not last_name or not last_name.strip():
            continue
        email_hit = "@" in clean_q_low and email_low == clean_q_low
        phone_hit = len(q_digits) >= 7 and phone_digits and (
            phone_digits.endswith(q_digits[-9:]) or q_digits.endswith(phone_digits[-9:])
        )
        if (email_hit or phone_hit) and _name_tokens_match(stay.guest_name, last_name):
            matches.append(stay)

    results: list[dict[str, Any]] = []
    for s in matches[:8]:
        reg_info = reg_map.get(s.ota_confirmation_no) or reg_map.get(s.id) or {}
        has_reg = reg_info.get("status") in ("signed_digital", "signed_paper")
        stage_label, next_action_label = _stage_metadata(s.processing_status, has_reg)
        resume_url = build_guest_resume_url(base_url, prop_slug, property_id, s.ota_confirmation_no)
        checkout_url = (
            f"{base_url.rstrip('/')}/hotel/{quote(prop_slug, safe='')}/checkout"
            f"?property_id={quote(property_id, safe='')}&ref={quote(s.ota_confirmation_no, safe='')}"
        )
        results.append(
            {
                "id": s.id,
                "property_id": property_id,
                "ota_confirmation_no": s.ota_confirmation_no,
                "guest_name": s.guest_name,
                "room_type_name": s.room_type_name,
                "assigned_room_number": s.assigned_room_number,
                "check_in_date": s.check_in_date,
                "check_out_date": s.check_out_date,
                "processing_status": s.processing_status,
                "registration_card_status": reg_info.get("status", "pending"),
                "stage_label": stage_label,
                "next_action_label": next_action_label,
                "resume_url": resume_url,
                "checkout_url": checkout_url,
            }
        )
    return results
