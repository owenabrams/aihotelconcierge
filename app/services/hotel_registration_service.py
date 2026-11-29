# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Hotel Guest Registration Card, Signature Capture & Non-Digital Fallback Service.

Provides:
- Canonical, property-scoped Terms & Conditions for Personal Incidentals (Folio B)
  and Room/Property Damage Liability with deterministic SHA-256 versioning.
- Digital eRegistration persistence (Guest Mobile PWA & Front Desk Tablet Kiosk)
  using verified PNG canvas signatures and masked statutory ID storage.
- East Africa non-digital fallback: printable pre-filled/blank A4 Registration Cards
  (HTML & WeasyPrint PDF) plus Front Desk Paper-Signed Register logging with
  optional uploaded scan/photo archival under ``local_artifacts/hotel/{property_id}/registrations``.
"""

from __future__ import annotations

import base64
import hashlib
import html as _html
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.hotel_models import (
    HotelAuditLogORM,
    HotelRegistrationCardORM,
    OtaBookingLogORM,
    PropertyORM,
)

REGISTRATION_POLICY_VERSION = "2026-v1"
VALID_ID_TYPES = frozenset({"passport", "national_id", "driving_permit"})
VALID_DIGITAL_CHANNELS = frozenset({"guest_mobile", "front_desk_tablet"})
ALLOWED_SCAN_CONTENT_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}
MAX_SIGNATURE_BYTES = 1_500_000
MIN_SIGNATURE_BYTES = 160
MAX_SCAN_BYTES = 10_000_000
ARTIFACTS_ROOT = Path(os.getenv("LOCAL_ARTIFACTS_DIR", "local_artifacts")).resolve()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def mask_id_number(raw: str | None) -> str | None:
    """Mask passport or national ID string for Uganda Data Protection Act compliance."""
    if not raw:
        return None
    clean = re.sub(r"\s+", "", raw.strip())
    if not clean:
        return None
    if clean.startswith("****"):
        return clean[:64]
    if len(clean) <= 4:
        return f"****{clean[-2:]}" if len(clean) >= 2 else "****"
    return f"****{clean[-4:]}"


def normalize_id_type(id_type: str | None) -> str:
    clean = (id_type or "passport").strip().lower().replace(" ", "_")
    if clean in VALID_ID_TYPES:
        return clean
    if "national" in clean or "nin" in clean:
        return "national_id"
    if "driv" in clean or "permit" in clean or "licen" in clean:
        return "driving_permit"
    return "passport"


def validate_signature_data_url(sig: str | None) -> str:
    """Validate an image data URL captured from the HTML5 signature pad."""
    raw = (sig or "").strip()
    if not raw:
        raise ValueError("Guest signature is required.")
    match = re.match(r"^data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=\r\n]+)$", raw, re.IGNORECASE)
    if not match:
        raise ValueError("Signature must be a valid PNG, JPEG, or WebP base64 image data URL.")
    img_fmt = match.group(1).lower()
    b64_payload = re.sub(r"\s+", "", match.group(2))
    try:
        decoded = base64.b64decode(b64_payload, validate=True)
    except Exception as exc:
        raise ValueError("Signature image payload is malformed base64.") from exc
    if len(decoded) < MIN_SIGNATURE_BYTES:
        raise ValueError("Signature stroke is empty or too short. Please sign clearly on the pad.")
    if len(decoded) > MAX_SIGNATURE_BYTES:
        raise ValueError("Signature image exceeds 1.5 MB maximum size.")
    if img_fmt == "png" and not decoded.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("PNG signature header is invalid.")
    return f"data:image/{img_fmt};base64,{b64_payload}"


def build_registration_policy(
    property_name: str,
    check_in_time: str = "14:00",
    check_out_time: str = "10:00",
    currency: str = "USD",
) -> dict[str, Any]:
    """Build canonical Guest Registration Card Terms & Conditions scoped to the property."""
    prop_label = (property_name or "the Property").strip()
    ci = (check_in_time or "14:00").strip()
    co = (check_out_time or "10:00").strip()
    curr = (currency or "USD").strip().upper()

    clauses = [
        {
            "code": "INCIDENTALS_FOLIO_B",
            "title": "1. Personal Incidentals & Folio B Settlement",
            "text": (
                f"I acknowledge and authorize {prop_label} to post all personal incidental charges "
                f"(including dining, bar, room service, minibar, laundry, spa, telephone, and private transfers) "
                f"not expressly covered by an approved Corporate/Sponsor Master Folio (Folio A) to my personal "
                f"Guest Folio B. I undertake to settle the full Folio B balance in {curr} or equivalent local UGX "
                f"prior to departure via Cash, Mobile Money (MTN MoMo / Airtel Money), Bank Transfer, or Card."
            ),
        },
        {
            "code": "DAMAGES_LIABILITY",
            "title": "2. Room & Property Damage, Missing Items & Remediation Liability",
            "text": (
                f"I accept financial responsibility for any verified physical damage caused to the assigned suite, "
                f"furnishings, fixtures, electronics, linens, or common property of {prop_label} beyond normal wear "
                f"and tear by myself or my registered visitors, as well as unreturned/lost room keycards, missing "
                f"in-room inventory, or unauthorized indoor smoking deep-cleaning remediation. I expressly agree "
                f"that itemized, management-verified damage or remediation charges documented upon room inspection "
                f"may be posted to Guest Folio B for settlement upon checkout or post-departure billing."
            ),
        },
        {
            "code": "HOUSE_RULES_PRIVACY",
            "title": "3. Check-In/Out Schedule, House Rules & ID Privacy (Uganda DPPA 2019)",
            "text": (
                f"Standard check-in is from {ci} and check-out is at {co}; late departures are subject to availability "
                f"and applicable charges. Quiet hours apply from 22:00 to 07:00, indoor smoking is prohibited, and all "
                f"non-resident visitors must register at Reception. Statutory identification details are collected strictly "
                f"for guest registration compliance under the Uganda Data Protection and Privacy Act (2019); full document "
                f"numbers are masked and verification images are not retained beyond check-in verification."
            ),
        },
    ]

    canonical_text = f"{REGISTRATION_POLICY_VERSION}|{prop_label}|" + "|".join(
        f"{c['code']}:{c['text']}" for c in clauses
    )
    policy_hash = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
    return {
        "policy_version": REGISTRATION_POLICY_VERSION,
        "policy_text_hash": policy_hash,
        "property_name": prop_label,
        "check_in_time": ci,
        "check_out_time": co,
        "currency": curr,
        "clauses": clauses,
        "summary_line": (
            f"Guest accepts liability for Folio B personal incidentals and verified room/property damages "
            f"(lost keys, furnishings, smoking remediation) at {prop_label}."
        ),
    }


async def _get_property(session: AsyncSession, property_id: str) -> PropertyORM | None:
    return await session.get(PropertyORM, property_id)


async def resolve_stay_for_property(
    session: AsyncSession,
    property_id: str,
    stay_ref_or_id: str,
) -> OtaBookingLogORM:
    """Resolve an active stay strictly within ``property_id`` (enforces tenant isolation)."""
    clean_ref = (stay_ref_or_id or "").strip()
    if not clean_ref:
        raise KeyError("Stay reference is required.")
    stmt = (
        select(OtaBookingLogORM)
        .where(
            OtaBookingLogORM.property_id == property_id,
            or_(
                OtaBookingLogORM.ota_confirmation_no == clean_ref,
                OtaBookingLogORM.id == clean_ref,
                OtaBookingLogORM.case_id == clean_ref,
            ),
        )
        .limit(1)
    )
    stay = (await session.execute(stmt)).scalars().first()
    if not stay:
        raise KeyError(f"Stay '{clean_ref}' not found for property '{property_id}'.")
    return stay


async def get_registration_card_orm(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
) -> HotelRegistrationCardORM | None:
    stmt = (
        select(HotelRegistrationCardORM)
        .where(
            HotelRegistrationCardORM.property_id == property_id,
            or_(
                HotelRegistrationCardORM.stay_ref == stay.ota_confirmation_no,
                HotelRegistrationCardORM.ota_booking_id == stay.id,
            ),
        )
        .order_by(HotelRegistrationCardORM.updated_at.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalars().first()


def registration_urls(property_id: str, stay_ref: str) -> dict[str, str]:
    encoded_prop = quote(property_id, safe="")
    encoded_ref = quote(stay_ref, safe="")
    base = f"/api/properties/{encoded_prop}/stays/{encoded_ref}/registration-card"
    return {
        "api_url": base,
        "digital_submit_url": f"{base}/digital",
        "paper_submit_url": f"{base}/paper",
        "print_url": f"{base}/print",
        "pdf_url": f"{base}/pdf",
        "blank_print_url": f"{base}/print?blank=1",
        "blank_pdf_url": f"{base}/pdf?blank=1",
        "scan_url": f"{base}/scan",
    }


def serialize_registration_card(
    card: HotelRegistrationCardORM | None,
    *,
    property_id: str,
    stay: OtaBookingLogORM,
    prop: PropertyORM | None = None,
    include_signature: bool = True,
) -> dict[str, Any]:
    """Return UI/API-friendly dictionary for a stay's Guest Registration Card."""
    policy = build_registration_policy(
        property_name=prop.name if prop else property_id,
        check_in_time=prop.check_in_time if prop else "14:00",
        check_out_time=prop.check_out_time if prop else "10:00",
        currency=prop.currency if prop else "USD",
    )
    urls = registration_urls(property_id, stay.ota_confirmation_no)

    if not card:
        return {
            "id": None,
            "property_id": property_id,
            "stay_ref": stay.ota_confirmation_no,
            "ota_booking_id": stay.id,
            "guest_name": stay.guest_name,
            "guest_email": stay.guest_email,
            "guest_phone": stay.guest_phone,
            "nationality": None,
            "id_type": stay.guest_id_type,
            "id_number_masked": stay.guest_id_masked,
            "id_verified": bool(stay.guest_id_masked),
            "emergency_contact_name": None,
            "emergency_contact_phone": None,
            "vehicle_plate": None,
            "check_in_date": stay.check_in_date,
            "check_out_date": stay.check_out_date,
            "room_type_name": stay.room_type_name,
            "room_number": stay.assigned_room_number,
            "registration_channel": None,
            "status": "pending",
            "is_signed": False,
            "policy_version": policy["policy_version"],
            "policy_text_hash": policy["policy_text_hash"],
            "accepted_terms_and_damages": False,
            "accepted_incidentals_policy": False,
            "accepted_house_rules": False,
            "has_signature": False,
            "signature_data_url": None,
            "paper_form_serial": None,
            "has_paper_scan": False,
            "signer_name": None,
            "verified_by_staff_name": None,
            "signed_at": None,
            "notes": None,
            "policy": policy,
            **urls,
        }

    is_signed = card.status in ("signed_digital", "signed_paper")
    return {
        "id": card.id,
        "property_id": card.property_id,
        "stay_ref": card.stay_ref,
        "ota_booking_id": card.ota_booking_id,
        "guest_name": card.guest_name,
        "guest_email": card.guest_email,
        "guest_phone": card.guest_phone,
        "nationality": card.nationality,
        "id_type": card.id_type or stay.guest_id_type,
        "id_number_masked": card.id_number_masked or stay.guest_id_masked,
        "id_verified": bool(card.id_verified),
        "emergency_contact_name": card.emergency_contact_name,
        "emergency_contact_phone": card.emergency_contact_phone,
        "vehicle_plate": card.vehicle_plate,
        "check_in_date": card.check_in_date or stay.check_in_date,
        "check_out_date": card.check_out_date or stay.check_out_date,
        "room_type_name": card.room_type_name or stay.room_type_name,
        "room_number": card.room_number or stay.assigned_room_number,
        "registration_channel": card.registration_channel,
        "status": card.status,
        "is_signed": is_signed,
        "policy_version": card.policy_version,
        "policy_text_hash": card.policy_text_hash or policy["policy_text_hash"],
        "accepted_terms_and_damages": bool(card.accepted_terms_and_damages),
        "accepted_incidentals_policy": bool(card.accepted_incidentals_policy),
        "accepted_house_rules": bool(card.accepted_house_rules),
        "has_signature": bool(card.signature_data_url),
        "signature_data_url": card.signature_data_url if include_signature else None,
        "paper_form_serial": card.paper_form_serial,
        "has_paper_scan": bool(card.paper_scan_artifact_path),
        "signer_name": card.signer_name,
        "verified_by_staff_name": card.verified_by_staff_name,
        "signed_at": card.signed_at.isoformat() if card.signed_at else None,
        "notes": card.notes,
        "policy": policy,
        **urls,
        "scan_url": urls["scan_url"] if card.paper_scan_artifact_path else None,
    }


async def get_registration_card_summary(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
    *,
    include_signature: bool = True,
) -> dict[str, Any]:
    prop = await _get_property(session, property_id)
    card = await get_registration_card_orm(session, property_id, stay)
    return serialize_registration_card(
        card,
        property_id=property_id,
        stay=stay,
        prop=prop,
        include_signature=include_signature,
    )


async def batch_registration_status_by_stay(
    session: AsyncSession,
    property_id: str,
) -> dict[str, dict[str, Any]]:
    """Fetch all registration cards for a property in one query keyed by stay_ref and booking id."""
    stmt = (
        select(HotelRegistrationCardORM)
        .where(HotelRegistrationCardORM.property_id == property_id)
        .order_by(HotelRegistrationCardORM.updated_at.asc())
    )
    cards = (await session.execute(stmt)).scalars().all()
    lookup: dict[str, dict[str, Any]] = {}
    for c in cards:
        summary = {
            "status": c.status,
            "channel": c.registration_channel,
            "signed_at": c.signed_at.isoformat() if c.signed_at else None,
            "paper_form_serial": c.paper_form_serial,
            "has_paper_scan": bool(c.paper_scan_artifact_path),
        }
        if c.stay_ref:
            lookup[c.stay_ref] = summary
        if c.ota_booking_id:
            lookup[c.ota_booking_id] = summary
    return lookup


async def upsert_digital_registration_card(
    session: AsyncSession,
    *,
    property_id: str,
    stay: OtaBookingLogORM,
    signature_data: str | None,
    accepted_terms_and_damages: bool,
    accepted_incidentals_policy: bool,
    accepted_house_rules: bool = True,
    id_type: str | None = None,
    id_number: str | None = None,
    nationality: str | None = None,
    emergency_contact_name: str | None = None,
    emergency_contact_phone: str | None = None,
    vehicle_plate: str | None = None,
    signer_name: str | None = None,
    registration_channel: str = "guest_mobile",
    verified_by_staff_name: str | None = None,
    verified_by_staff_id: str | None = None,
    signed_ip: str | None = None,
    signed_user_agent: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Validate and persist a digital Guest Registration Card with PNG canvas signature."""
    if not accepted_terms_and_damages:
        raise ValueError("Guest must accept the Room & Property Damage Liability Terms & Conditions.")
    if not accepted_incidentals_policy:
        raise ValueError("Guest must accept the Personal Incidentals (Folio B) settlement policy.")

    clean_sig = validate_signature_data_url(signature_data)
    channel = (registration_channel or "guest_mobile").strip().lower()
    if channel not in VALID_DIGITAL_CHANNELS:
        channel = "front_desk_tablet" if "tablet" in channel or "desk" in channel else "guest_mobile"

    prop = await _get_property(session, property_id)
    policy = build_registration_policy(
        property_name=prop.name if prop else property_id,
        check_in_time=prop.check_in_time if prop else "14:00",
        check_out_time=prop.check_out_time if prop else "10:00",
        currency=prop.currency if prop else "USD",
    )

    norm_id_type = normalize_id_type(id_type or stay.guest_id_type)
    masked_id = mask_id_number(id_number) or stay.guest_id_masked
    if masked_id:
        stay.guest_id_type = norm_id_type
        stay.guest_id_masked = masked_id
        stay.id_document_disposed = True

    now = _utcnow()
    card = await get_registration_card_orm(session, property_id, stay)
    if not card:
        card = HotelRegistrationCardORM(
            id=f"reg_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            stay_ref=stay.ota_confirmation_no,
            ota_booking_id=stay.id,
            guest_name=stay.guest_name,
        )
        session.add(card)

    card.guest_name = stay.guest_name
    card.guest_email = stay.guest_email
    card.guest_phone = stay.guest_phone
    card.nationality = (nationality or card.nationality or "").strip() or None
    card.id_type = norm_id_type
    card.id_number_masked = masked_id
    card.id_verified = bool(masked_id)
    card.emergency_contact_name = (emergency_contact_name or card.emergency_contact_name or "").strip() or None
    card.emergency_contact_phone = (emergency_contact_phone or card.emergency_contact_phone or "").strip() or None
    card.vehicle_plate = (vehicle_plate or card.vehicle_plate or "").strip() or None
    card.num_adults = int(stay.num_adults or 1)
    card.num_children = int(stay.num_children or 0)
    card.check_in_date = stay.check_in_date
    card.check_out_date = stay.check_out_date
    card.room_type_name = stay.room_type_name
    card.room_number = stay.assigned_room_number or card.room_number
    card.registration_channel = channel
    card.status = "signed_digital"
    card.policy_version = policy["policy_version"]
    card.policy_text_hash = policy["policy_text_hash"]
    card.accepted_terms_and_damages = True
    card.accepted_incidentals_policy = True
    card.accepted_house_rules = bool(accepted_house_rules)
    card.signature_data_url = clean_sig
    card.signer_name = (signer_name or stay.guest_name).strip()
    card.verified_by_staff_name = (verified_by_staff_name or "").strip() or None
    card.verified_by_staff_id = (verified_by_staff_id or "").strip() or None
    card.signed_ip = (signed_ip or "")[:64] or None
    card.signed_user_agent = (signed_user_agent or "")[:490] or None
    card.signed_at = now
    card.notes = (notes or "").strip() or None

    session.add(
        HotelAuditLogORM(
            id=f"aud_reg_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            event_category="registration_card",
            event_title=f"Digital Registration Card Signed ({stay.ota_confirmation_no})",
            staff_name=card.verified_by_staff_name or card.signer_name or stay.guest_name,
            staff_role="Front Desk Tablet Kiosk" if channel == "front_desk_tablet" else "Guest Digital eSign",
            details_json=json.dumps({
                "stay_ref": stay.ota_confirmation_no,
                "status": "signed_digital",
                "channel": channel,
                "policy_version": card.policy_version,
                "policy_text_hash": card.policy_text_hash,
                "id_type": card.id_type,
                "id_number_masked": card.id_number_masked,
                "signed_at": now.isoformat(),
            }),
            status="success",
        )
    )
    await session.flush()
    return serialize_registration_card(card, property_id=property_id, stay=stay, prop=prop, include_signature=True)


def _store_paper_scan_file(
    *,
    property_id: str,
    stay_ref: str,
    scan_bytes: bytes,
    scan_content_type: str | None,
    scan_filename: str | None,
) -> tuple[str, str]:
    """Validate and persist an uploaded wet-ink paper registration card scan."""
    ctype = (scan_content_type or "").split(";")[0].strip().lower()
    if not ctype and scan_filename:
        ext_guess = Path(scan_filename).suffix.lower()
        for k, v in ALLOWED_SCAN_CONTENT_TYPES.items():
            if v == ext_guess or (ext_guess == ".jpeg" and v == ".jpg"):
                ctype = k
                break
    if ctype not in ALLOWED_SCAN_CONTENT_TYPES:
        raise ValueError(
            "Uploaded registration scan must be JPG, PNG, WebP, or PDF."
        )
    if len(scan_bytes) == 0:
        raise ValueError("Uploaded registration scan file is empty.")
    if len(scan_bytes) > MAX_SCAN_BYTES:
        raise ValueError("Uploaded registration scan exceeds 10 MB limit.")

    safe_prop = re.sub(r"[^A-Za-z0-9_-]", "_", property_id)
    safe_ref = re.sub(r"[^A-Za-z0-9_-]", "_", stay_ref)
    ext = ALLOWED_SCAN_CONTENT_TYPES[ctype]
    rel_path = Path("hotel") / safe_prop / "registrations" / f"{safe_ref}_{uuid.uuid4().hex[:8]}{ext}"
    abs_path = (ARTIFACTS_ROOT / rel_path).resolve()
    if not abs_path.is_relative_to(ARTIFACTS_ROOT):
        raise ValueError("Invalid artifact destination path.")
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(scan_bytes)
    canonical_ctype = "image/jpeg" if ctype == "image/jpg" else ctype
    return rel_path.as_posix(), canonical_ctype


def resolve_paper_scan_path(card: HotelRegistrationCardORM) -> Path | None:
    """Resolve and verify an uploaded paper scan stays within ARTIFACTS_ROOT."""
    if not card.paper_scan_artifact_path or card.paper_scan_artifact_path.startswith("gcs:"):
        return None
    candidate = (ARTIFACTS_ROOT / card.paper_scan_artifact_path).resolve()
    if not candidate.is_relative_to(ARTIFACTS_ROOT) or not candidate.is_file():
        return None
    return candidate


async def save_paper_scan_durable(
    *,
    property_id: str,
    stay_ref: str,
    scan_bytes: bytes,
    scan_content_type: str | None,
    scan_filename: str | None,
) -> tuple[str, str]:
    """Store paper registration scan in GCS when configured, else local disk."""
    from app.adapters.media import get_media_storage
    from app.settings import get_settings

    settings = get_settings()
    if settings.MEDIA_PROVIDER == "gcs" and settings.MEDIA_BUCKET:
        ctype = (scan_content_type or "").split(";")[0].strip().lower()
        if not ctype and scan_filename:
            ext_guess = Path(scan_filename).suffix.lower()
            for k, v in ALLOWED_SCAN_CONTENT_TYPES.items():
                if v == ext_guess or (ext_guess == ".jpeg" and v == ".jpg"):
                    ctype = k
                    break
        if ctype not in ALLOWED_SCAN_CONTENT_TYPES:
            raise ValueError("Uploaded registration scan must be JPG, PNG, WebP, or PDF.")
        if len(scan_bytes) == 0:
            raise ValueError("Uploaded registration scan file is empty.")
        if len(scan_bytes) > MAX_SCAN_BYTES:
            raise ValueError("Uploaded registration scan exceeds 10 MB limit.")
        canonical_ctype = "image/jpeg" if ctype == "image/jpg" else ctype
        safe_prop = re.sub(r"[^A-Za-z0-9_-]", "_", property_id)
        safe_ref = re.sub(r"[^A-Za-z0-9_-]", "_", stay_ref)
        case_key = f"hotel_reg_{safe_prop}"
        artifact_id = f"{safe_ref}_{uuid.uuid4().hex[:8]}"
        await get_media_storage(settings).put(case_key, artifact_id, scan_bytes, canonical_ctype)
        return f"gcs:{case_key}:{artifact_id}", canonical_ctype

    return _store_paper_scan_file(
        property_id=property_id,
        stay_ref=stay_ref,
        scan_bytes=scan_bytes,
        scan_content_type=scan_content_type,
        scan_filename=scan_filename,
    )


async def read_paper_scan_bytes(card: HotelRegistrationCardORM) -> tuple[bytes, str, str] | None:
    """Return `(bytes, content_type, filename)` from GCS or local disk."""
    raw_ref = card.paper_scan_artifact_path
    if not raw_ref:
        return None
    if raw_ref.startswith("gcs:"):
        from app.adapters.media import get_media_storage
        from app.settings import get_settings

        parts = raw_ref.split(":", 2)
        if len(parts) != 3:
            return None
        _, case_key, artifact_id = parts
        try:
            data, ctype = await get_media_storage(get_settings()).get(case_key, artifact_id)
        except FileNotFoundError:
            return None
        ext = ALLOWED_SCAN_CONTENT_TYPES.get((ctype or "").lower(), ".bin")
        return data, ctype, f"{artifact_id}{ext}"

    path = resolve_paper_scan_path(card)
    if not path:
        return None
    return path.read_bytes(), (card.paper_scan_content_type or "application/octet-stream"), path.name


async def record_paper_registration_card(
    session: AsyncSession,
    *,
    property_id: str,
    stay: OtaBookingLogORM,
    verified_by_staff_name: str,
    verified_by_staff_id: str | None = None,
    accepted_terms_and_damages: bool = False,
    accepted_incidentals_policy: bool = False,
    accepted_house_rules: bool = True,
    paper_form_serial: str | None = None,
    id_type: str | None = None,
    id_number: str | None = None,
    nationality: str | None = None,
    emergency_contact_name: str | None = None,
    emergency_contact_phone: str | None = None,
    vehicle_plate: str | None = None,
    signer_name: str | None = None,
    notes: str | None = None,
    scan_bytes: bytes | None = None,
    scan_content_type: str | None = None,
    scan_filename: str | None = None,
) -> dict[str, Any]:
    """Record a wet-ink physical Paper Registration Card for East Africa offline fallback."""
    staff_name = (verified_by_staff_name or "").strip()
    if not staff_name:
        raise ValueError("Verifying Front Desk staff name is required to log a paper registration card.")
    if not accepted_terms_and_damages:
        raise ValueError("Confirm guest signed the physical Room & Property Damage Liability T&Cs in wet ink.")
    if not accepted_incidentals_policy:
        raise ValueError("Confirm guest signed the physical Folio B Personal Incidentals policy in wet ink.")

    prop = await _get_property(session, property_id)
    policy = build_registration_policy(
        property_name=prop.name if prop else property_id,
        check_in_time=prop.check_in_time if prop else "14:00",
        check_out_time=prop.check_out_time if prop else "10:00",
        currency=prop.currency if prop else "USD",
    )

    now = _utcnow()
    prop_code = re.sub(r"[^A-Z0-9]", "", (prop.slug if prop and prop.slug else property_id).upper())[:4] or "HTL"
    serial = (paper_form_serial or "").strip() or f"REG-{prop_code}-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"

    scan_rel_path: str | None = None
    scan_ctype: str | None = None
    if scan_bytes is not None and len(scan_bytes) > 0:
        scan_rel_path, scan_ctype = await save_paper_scan_durable(
            property_id=property_id,
            stay_ref=stay.ota_confirmation_no,
            scan_bytes=scan_bytes,
            scan_content_type=scan_content_type,
            scan_filename=scan_filename,
        )

    norm_id_type = normalize_id_type(id_type or stay.guest_id_type)
    masked_id = mask_id_number(id_number) or stay.guest_id_masked
    if masked_id:
        stay.guest_id_type = norm_id_type
        stay.guest_id_masked = masked_id
        stay.id_document_disposed = True

    card = await get_registration_card_orm(session, property_id, stay)
    if not card:
        card = HotelRegistrationCardORM(
            id=f"reg_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            stay_ref=stay.ota_confirmation_no,
            ota_booking_id=stay.id,
            guest_name=stay.guest_name,
        )
        session.add(card)

    card.guest_name = stay.guest_name
    card.guest_email = stay.guest_email
    card.guest_phone = stay.guest_phone
    card.nationality = (nationality or card.nationality or "").strip() or None
    card.id_type = norm_id_type
    card.id_number_masked = masked_id
    card.id_verified = bool(masked_id)
    card.emergency_contact_name = (emergency_contact_name or card.emergency_contact_name or "").strip() or None
    card.emergency_contact_phone = (emergency_contact_phone or card.emergency_contact_phone or "").strip() or None
    card.vehicle_plate = (vehicle_plate or card.vehicle_plate or "").strip() or None
    card.num_adults = int(stay.num_adults or 1)
    card.num_children = int(stay.num_children or 0)
    card.check_in_date = stay.check_in_date
    card.check_out_date = stay.check_out_date
    card.room_type_name = stay.room_type_name
    card.room_number = stay.assigned_room_number or card.room_number
    card.registration_channel = "paper_signed"
    card.status = "signed_paper"
    card.policy_version = policy["policy_version"]
    card.policy_text_hash = policy["policy_text_hash"]
    card.accepted_terms_and_damages = True
    card.accepted_incidentals_policy = True
    card.accepted_house_rules = bool(accepted_house_rules)
    card.paper_form_serial = serial
    if scan_rel_path:
        card.paper_scan_artifact_path = scan_rel_path
        card.paper_scan_content_type = scan_ctype
    card.signer_name = (signer_name or stay.guest_name).strip()
    card.verified_by_staff_name = staff_name
    card.verified_by_staff_id = (verified_by_staff_id or "").strip() or None
    card.signed_at = now
    card.notes = (notes or "").strip() or "Physical wet-ink registration card logged at Reception."

    session.add(
        HotelAuditLogORM(
            id=f"aud_regp_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            event_category="registration_card",
            event_title=f"Paper Registration Card Logged ({stay.ota_confirmation_no} | {serial})",
            staff_name=staff_name,
            staff_role="Front Desk Offline Paper Register",
            details_json=json.dumps({
                "stay_ref": stay.ota_confirmation_no,
                "status": "signed_paper",
                "channel": "paper_signed",
                "paper_form_serial": serial,
                "has_paper_scan": bool(card.paper_scan_artifact_path),
                "policy_version": card.policy_version,
                "policy_text_hash": card.policy_text_hash,
                "id_type": card.id_type,
                "id_number_masked": card.id_number_masked,
                "signed_at": now.isoformat(),
            }),
            status="success",
        )
    )
    await session.flush()
    return serialize_registration_card(card, property_id=property_id, stay=stay, prop=prop, include_signature=True)


def render_registration_card_html(
    prop: PropertyORM | None,
    stay: OtaBookingLogORM,
    card: HotelRegistrationCardORM | None,
    *,
    blank: bool = False,
) -> str:
    """Render an A4 Printable Guest Registration Card (blank wet-ink OR signed archive)."""
    prop_id = prop.id if prop else stay.property_id
    prop_name = prop.name if prop else "Property"
    prop_addr = prop.address if prop and prop.address else "Entebbe, Uganda"
    check_in_t = prop.check_in_time if prop and prop.check_in_time else "14:00"
    check_out_t = prop.check_out_time if prop and prop.check_out_time else "10:00"
    currency = prop.currency if prop and prop.currency else "USD"
    policy = build_registration_policy(prop_name, check_in_t, check_out_t, currency)
    urls = registration_urls(prop_id, stay.ota_confirmation_no)

    esc = _html.escape
    is_signed = (not blank) and card is not None and card.status in ("signed_digital", "signed_paper")

    id_type_val = "" if blank else ((card.id_type if card else None) or stay.guest_id_type or "")
    id_masked_val = "" if blank else ((card.id_number_masked if card else None) or stay.guest_id_masked or "")
    nationality_val = "" if blank else ((card.nationality if card else None) or "")
    emerg_name_val = "" if blank else ((card.emergency_contact_name if card else None) or "")
    emerg_phone_val = "" if blank else ((card.emergency_contact_phone if card else None) or "")
    plate_val = "" if blank else ((card.vehicle_plate if card else None) or "")
    room_val = (card.room_number if card and card.room_number else None) or stay.assigned_room_number or "Assign at Desk"

    clauses_html = "".join(
        f"""
        <div class="clause">
          <div class="clause-title">{esc(c['title'])}</div>
          <p class="clause-text">{esc(c['text'])}</p>
        </div>
        """
        for c in policy["clauses"]
    )

    if blank or not is_signed:
        status_pill = '<span class="pill pill-pending">PHYSICAL WET-INK / BLANK CARD</span>'
        check_mark = "[ &nbsp; ]"
        signature_block = f"""
        <div class="sig-grid" style="grid-template-columns: 1fr;">
          <div class="sig-box">
            <div class="sig-label">GUEST WET-INK SIGNATURE (Accepting Damages &amp; Incidentals T&amp;Cs)</div>
            <div class="sig-pad-blank">Sign inside this box in ink</div>
            <div class="sig-meta">
              <span>Date / Time: ________________________</span>
              <span>Serial No: {esc(card.paper_form_serial) if (card and card.paper_form_serial) else '________________________'}</span>
            </div>
          </div>
        </div>
        """
    elif card and card.status == "signed_digital":
        ch_label = "Front Desk Tablet Kiosk" if card.registration_channel == "front_desk_tablet" else "Guest Digital eSign"
        status_pill = f'<span class="pill pill-signed">DIGITAL e-SIGNED ({esc(ch_label.upper())})</span>'
        check_mark = "[ X ]"
        sig_img = (
            f'<img src="{card.signature_data_url}" alt="Guest digital signature" class="sig-img" />'
            if card.signature_data_url
            else '<div class="sig-pad-blank">Digital signature on file</div>'
        )
        signed_ts = card.signed_at.strftime("%Y-%m-%d %H:%M UTC") if card.signed_at else "Recorded"
        signature_block = f"""
        <div class="sig-grid">
          <div class="sig-box">
            <div class="sig-label">CAPTURED DIGITAL SIGNATURE</div>
            <div class="sig-preview">{sig_img}</div>
            <div class="sig-meta">
              <span>Signer: <strong>{esc(card.signer_name or stay.guest_name)}</strong></span>
              <span>Signed: {esc(signed_ts)}</span>
            </div>
          </div>
          <div class="sig-box">
            <div class="sig-label">AUDIT &amp; POLICY VERIFICATION</div>
            <div class="audit-row"><span>Channel:</span><strong>{esc(ch_label)}</strong></div>
            <div class="audit-row"><span>Policy Version:</span><strong>{esc(card.policy_version)}</strong></div>
            <div class="audit-row"><span>Policy Hash:</span><code>{esc((card.policy_text_hash or '')[:16])}...</code></div>
            <div class="audit-row"><span>Verified By:</span><strong>{esc(card.verified_by_staff_name or 'Automated eRegistration')}</strong></div>
          </div>
        </div>
        """
    else:
        assert card is not None
        status_pill = '<span class="pill pill-paper">PAPER SIGNED (WET-INK ARCHIVE)</span>'
        check_mark = "[ X ]"
        signed_ts = card.signed_at.strftime("%Y-%m-%d %H:%M UTC") if card.signed_at else "Recorded"
        scan_note = (
            "Uploaded physical scan attached in property archive."
            if card.paper_scan_artifact_path
            else "Original signed physical card filed in Reception Binder."
        )
        signature_block = f"""
        <div class="sig-grid">
          <div class="sig-box">
            <div class="sig-label">WET-INK PAPER REGISTRATION ON FILE</div>
            <div class="paper-attest">
              <strong>Physical Register Serial:</strong> {esc(card.paper_form_serial or 'Recorded')}<br/>
              <strong>Signer Name:</strong> {esc(card.signer_name or stay.guest_name)}<br/>
              <strong>Date Recorded:</strong> {esc(signed_ts)}<br/>
              <span>{esc(scan_note)}</span>
            </div>
          </div>
          <div class="sig-box">
            <div class="sig-label">FRONT DESK ATTESTATION</div>
            <div class="audit-row"><span>Channel:</span><strong>Non-Digital Paper Register</strong></div>
            <div class="audit-row"><span>Verified By:</span><strong>{esc(card.verified_by_staff_name or 'Front Desk Reception')}</strong></div>
            <div class="audit-row"><span>Policy Version:</span><strong>{esc(card.policy_version)}</strong></div>
            <div class="audit-row"><span>Policy Hash:</span><code>{esc((card.policy_text_hash or '')[:16])}...</code></div>
          </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Registration Card {esc(stay.ota_confirmation_no)} | {esc(prop_name)}</title>
  <style>
    @page {{
      size: A4 portrait;
      margin: 12mm 14mm;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #222222;
      background: #F7F7F7;
      margin: 0;
      padding: 20px 14px;
      line-height: 1.42;
      font-size: 12px;
    }}
    .print-toolbar {{
      max-width: 780px;
      margin: 0 auto 14px auto;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      background: #FFFFFF;
      border: 1px solid #E5E7EB;
      border-radius: 14px;
      padding: 10px 14px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 10px;
      font-size: 12px;
      font-weight: 700;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid #D1D5DB;
      background: #FFFFFF;
      color: #222222;
    }}
    .btn-primary {{
      background: #FF385C;
      border-color: #E00B41;
      color: #FFFFFF;
    }}
    .sheet {{
      max-width: 780px;
      margin: 0 auto;
      background: #FFFFFF;
      border: 1px solid #E5E7EB;
      border-radius: 16px;
      padding: 22px 24px;
    }}
    .header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #222222;
      padding-bottom: 12px;
      margin-bottom: 14px;
      gap: 16px;
    }}
    .brand-tag {{
      font-size: 10px;
      font-weight: 800;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #FF385C;
    }}
    h1 {{
      margin: 2px 0 4px 0;
      font-size: 20px;
      color: #111827;
    }}
    .addr {{
      color: #4B5563;
      font-size: 11px;
    }}
    .header-right {{
      text-align: right;
    }}
    .ref-code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 13px;
      font-weight: 800;
      color: #111827;
      margin-top: 6px;
    }}
    .pill {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 10px;
      font-weight: 800;
      letter-spacing: 0.04em;
    }}
    .pill-signed {{ background: #D1FAE5; color: #065F46; border: 1px solid #6EE7B7; }}
    .pill-paper {{ background: #E0F2FE; color: #075985; border: 1px solid #7DD3FC; }}
    .pill-pending {{ background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D; }}
    .section-title {{
      font-size: 10px;
      font-weight: 800;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #4B5563;
      margin: 14px 0 6px 0;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 8px;
    }}
    .field-box {{
      border: 1px solid #E5E7EB;
      border-radius: 8px;
      padding: 7px 9px;
      background: #FAFAFA;
      min-height: 42px;
    }}
    .field-label {{
      font-size: 9px;
      font-weight: 700;
      text-transform: uppercase;
      color: #6B7280;
      letter-spacing: 0.04em;
      margin-bottom: 2px;
    }}
    .field-val {{
      font-size: 12px;
      font-weight: 700;
      color: #111827;
      word-break: break-word;
    }}
    .write-blank {{
      border-bottom: 1px dotted #9CA3AF;
      display: inline-block;
      min-width: 110px;
      height: 14px;
    }}
    .terms-box {{
      border: 1px solid #D1D5DB;
      border-radius: 10px;
      padding: 10px 12px;
      background: #FFFFFF;
    }}
    .clause {{ margin-bottom: 8px; }}
    .clause:last-child {{ margin-bottom: 0; }}
    .clause-title {{ font-size: 11px; font-weight: 800; color: #111827; }}
    .clause-text {{ margin: 2px 0 0 0; font-size: 10.5px; color: #374151; }}
    .consent-row {{
      margin-top: 8px;
      border-top: 1px dashed #E5E7EB;
      padding-top: 8px;
      font-size: 11px;
      font-weight: 600;
      color: #111827;
    }}
    .consent-item {{ margin-bottom: 4px; }}
    .sig-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
      margin-top: 10px;
    }}
    .sig-box {{
      border: 1px solid #D1D5DB;
      border-radius: 10px;
      padding: 10px 12px;
      background: #FFFFFF;
    }}
    .sig-label {{
      font-size: 9px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #4B5563;
      margin-bottom: 6px;
    }}
    .sig-pad-blank {{
      height: 68px;
      border: 1.5px dashed #9CA3AF;
      border-radius: 8px;
      display: flex;
      align-items: flex-end;
      justify-content: center;
      padding-bottom: 6px;
      color: #9CA3AF;
      font-size: 10px;
    }}
    .sig-preview {{
      height: 68px;
      border: 1px solid #E5E7EB;
      border-radius: 8px;
      background: #FFFFFF;
      display: flex;
      align-items: center;
      justify-content: center;
      overflow: hidden;
    }}
    .sig-img {{
      max-height: 62px;
      max-width: 100%;
      object-fit: contain;
    }}
    .sig-meta {{
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 10px;
      color: #4B5563;
      margin-top: 6px;
    }}
    .write-line {{
      font-size: 10.5px;
      color: #374151;
      margin-top: 8px;
    }}
    .audit-row {{
      display: flex;
      justify-content: space-between;
      font-size: 10.5px;
      padding: 3px 0;
      border-bottom: 1px solid #F3F4F6;
    }}
    .paper-attest {{
      font-size: 11px;
      color: #1F2937;
      line-height: 1.55;
    }}
    .footer-note {{
      margin-top: 10px;
      font-size: 9.5px;
      color: #6B7280;
      text-align: center;
    }}
    @media print {{
      body {{ background: #FFFFFF; padding: 0; }}
      .print-toolbar {{ display: none !important; }}
      .sheet {{ border: none; border-radius: 0; padding: 0; max-width: 100%; }}
    }}
  </style>
</head>
<body>
  <div class="print-toolbar">
    <div>
      <strong>{esc(prop_name)}</strong> &mdash; Guest Registration Card
    </div>
    <div style="display:flex; gap:8px;">
      <a class="btn" href="{esc(urls['pdf_url'] if not blank else urls['blank_pdf_url'])}">Download PDF</a>
      <button type="button" class="btn btn-primary" onclick="window.print()">Print Registration Card</button>
    </div>
  </div>

  <main class="sheet">
    <header class="header">
      <div>
        <div class="brand-tag">{esc(prop_name)} &bull; Guest Registration Card</div>
        <h1>Arrival Registration &amp; Folio Agreement</h1>
        <div class="addr">{esc(prop_addr)} &bull; Check-in {esc(check_in_t)} / Check-out {esc(check_out_t)}</div>
      </div>
      <div class="header-right">
        {status_pill}
        <div class="ref-code">Ref: {esc(stay.ota_confirmation_no)}</div>
      </div>
    </header>

    <div class="section-title">Guest &amp; Stay Details</div>
    <div class="grid">
      <div class="field-box">
        <div class="field-label">Guest Full Name</div>
        <div class="field-val">{esc(stay.guest_name)}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Arrival &rarr; Departure</div>
        <div class="field-val">{esc(stay.check_in_date)} &rarr; {esc(stay.check_out_date)}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Room Category / Unit</div>
        <div class="field-val">{esc(stay.room_type_name)} ({esc(str(room_val))})</div>
      </div>
      <div class="field-box">
        <div class="field-label">Email Address</div>
        <div class="field-val">{esc(stay.guest_email or '________________')}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Mobile / WhatsApp</div>
        <div class="field-val">{esc(stay.guest_phone or '________________')}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Party Size</div>
        <div class="field-val">{int(stay.num_adults or 1)} Adult(s), {int(stay.num_children or 0)} Child(ren)</div>
      </div>
      <div class="field-box">
        <div class="field-label">ID Type &amp; Masked Number</div>
        <div class="field-val">{(esc(id_type_val.replace('_', ' ').title()) + ': ' + esc(id_masked_val)) if id_masked_val else '<span class="write-blank"></span>'}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Nationality</div>
        <div class="field-val">{esc(nationality_val) if nationality_val else '<span class="write-blank"></span>'}</div>
      </div>
      <div class="field-box">
        <div class="field-label">Emergency Contact / Vehicle</div>
        <div class="field-val">{esc(' / '.join(p for p in [emerg_name_val, emerg_phone_val, plate_val] if p)) if (emerg_name_val or emerg_phone_val or plate_val) else '<span class="write-blank"></span>'}</div>
      </div>
    </div>

    <div class="section-title">Terms &amp; Conditions: Personal Incidentals &amp; Damage Liability (Version {esc(policy['policy_version'])})</div>
    <div class="terms-box">
      {clauses_html}
      <div class="consent-row">
        <div class="consent-item">{check_mark} I accept the Room &amp; Property Damage Liability Policy and authorize verified itemized damage/remediation charges to Folio B.</div>
        <div class="consent-item">{check_mark} I accept responsibility for Personal Incidentals (Folio B) and agree to settle my balance prior to departure.</div>
        <div class="consent-item">{check_mark} I agree to {esc(prop_name)} House Rules and statutory ID verification under the Uganda Data Protection Act (2019).</div>
      </div>
    </div>

    {signature_block}

    <div class="footer-note">
      {esc(prop_name)} &bull; Policy {esc(policy['policy_version'])} ({esc(policy['policy_text_hash'][:12])}) &bull; Confidential Hospitality Guest Record
    </div>
  </main>
</body>
</html>
"""


def render_registration_card_pdf_bytes(html_str: str) -> bytes:
    """Render a registration card HTML document to PDF bytes via WeasyPrint."""
    if os.name == "posix":
        _cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        _needed = [p for p in ("/opt/homebrew/lib", "/usr/local/lib") if p not in _cur.split(":")]
        if _needed:
            os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(_needed + ([_cur] if _cur else []))
    import weasyprint  # noqa: PLC0415

    return weasyprint.HTML(string=html_str).write_pdf()
