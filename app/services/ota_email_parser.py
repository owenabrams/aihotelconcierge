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
"""OTA Confirmation Email Parser & Ingestion Engine (Layer 3 Bridge).

Parses structured confirmation emails forwarded from Booking.com, Expedia,
Agoda, and direct inquiries. Automatically creates stay records and triggers
the AI pre-arrival workflow (passport upload, diet, shuttle request) with zero
manual data entry required by reservations staff.
"""

from __future__ import annotations

import email.utils
import html as html_lib
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import get_email_provider, get_email_provider_for_hotel
from app.hotel_models import OtaBookingLogORM, PropertyORM
from app.settings import get_settings

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ParsedOtaBooking(BaseModel):
    """Normalized structured data extracted from an OTA email (confirmed, modified, cancelled, payment_failed, or inquiry)."""

    source_channel: str = Field(
        ...,
        description="booking_com, expedia, agoda, resavenue, trip_com, airbnb, safaribookings, or direct_forward",
    )
    event_type: str = Field(
        default="confirmed",
        description="confirmed, modified, cancelled, payment_failed, or inquiry",
    )
    failure_or_cancel_reason: str | None = Field(
        default=None,
        description="Extracted reason when event_type is payment_failed or cancelled",
    )
    ota_confirmation_no: str = Field(
        ..., description="OTA reference or booking number"
    )
    guest_name: str = Field(..., description="Lead guest full name")
    guest_email: str | None = Field(default=None)
    guest_phone: str | None = Field(default=None)
    check_in_date: str = Field(..., description="Check-in date (YYYY-MM-DD)")
    check_out_date: str = Field(..., description="Check-out date (YYYY-MM-DD)")
    room_type_name: str = Field(
        default="Deluxe Room", description="Reserved room category"
    )
    num_adults: int = Field(default=1, ge=1)
    num_children: int = Field(default=0, ge=0)
    payout_total_usd: float = Field(default=0.0, ge=0.0)
    special_requests: str | None = None
    meal_plan: str | None = None
    payment_method_note: str | None = None
    flight_number: str | None = None
    flight_eta: str | None = None
    dietary_notes: str | None = None
    extracted_slots: dict[str, str] = Field(default_factory=dict)


_SYSTEM_EMAIL_MARKERS = (
    "@codetales.co",
    "@khotels.ug",
    "@josireresidence.ug",
    "@josire.ug",
    "reservations@codetales.co",
    "zuri@codetales.co",
    "kash@codetales.co",
    "@bigtensafaris.com",
    "noreply@",
    "no-reply@",
    "donotreply@",
    "do-not-reply@",
    "customer-service@booking.com",
    "mailer-daemon@",
)


def _clean_email_body(raw_body: str) -> str:
    """Convert HTML-formatted forwarded OTA emails into clean line-preserved plain text."""
    raw = raw_body or ""
    if not raw.strip():
        return ""
    if "<" in raw and ">" in raw:
        cleaned = re.sub(r"<style[^>]*>.*?</style>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<script[^>]*>.*?</script>", " ", cleaned, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<(?:br|hr)\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"</(?:p|div|tr|li|h[1-6]|table|section)>", "\n", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"</(?:td|th)>", " ", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"<[^>]+>", "", cleaned)
        cleaned = html_lib.unescape(cleaned)
    else:
        cleaned = raw
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _normalize_ota_date(raw_date: str | None) -> str | None:
    """Normalize common OTA email date strings (ISO, slash, DD Mon YYYY, Month DD, YYYY) to YYYY-MM-DD."""
    if not raw_date:
        return None
    val = re.sub(r"\s+", " ", raw_date.strip().rstrip(",.;"))
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%b %d %Y",
        "%B %d %Y",
    ):
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return val


def _extract_labeled_guest_email(clean_body: str) -> str | None:
    """Prefer explicit Guest/Client/Booker email labels before scanning fallback addresses."""
    labeled = re.search(
        r"(?:guest\s+e?-?mail|customer\s+e?-?mail|traveler\s+e?-?mail|client\s+e?-?mail|booker\s+e?-?mail|e?-?mail(?:\s+address)?)\s*[:\-]\s*([\w\.\-\+]+@[\w\.\-]+\.\w+)",
        clean_body,
        re.IGNORECASE,
    )
    if labeled:
        cand = labeled.group(1).strip()
        if not any(cand.lower().endswith(m) or m in cand.lower() for m in _SYSTEM_EMAIL_MARKERS):
            return cand

    all_emails = re.findall(r"[\w\.\-\+]+@[\w\.\-]+\.\w+", clean_body)
    for addr in all_emails:
        low = addr.lower()
        if any(m in low for m in _SYSTEM_EMAIL_MARKERS):
            continue
        return addr.strip()
    return all_emails[0].strip() if all_emails else None


def parse_ota_confirmation_email(subject: str, body: str) -> ParsedOtaBooking:
    """Deterministic pointer & Sage2 slot parser across Booking.com, Expedia, Agoda, ResAvenue, Trip.com, Airbnb, and Direct."""
    from app.adapters.decision_classifier import extract_decision_slots

    clean_body = _clean_email_body(body)
    text = f"{subject}\n{clean_body}"
    text_lower = text.lower()
    subject_lower = (subject or "").lower()

    # 1. Identify Channel
    if "booking.com" in text_lower or "booking-" in text_lower or "bk-" in text_lower:
        channel = "booking_com"
    elif "expedia" in text_lower or "hotels.com" in text_lower or "vrbo" in text_lower or "exp-" in text_lower:
        channel = "expedia"
    elif "agoda" in text_lower or "agd-" in text_lower:
        channel = "agoda"
    elif "resavenue" in text_lower or "res avenue" in text_lower or "rav-" in text_lower:
        channel = "resavenue"
    elif "trip.com" in text_lower or "ctrip" in text_lower or "trp-" in text_lower:
        channel = "trip_com"
    elif "safaribookings" in text_lower:
        channel = "safaribookings"
    elif "airbnb" in text_lower:
        channel = "airbnb"
    else:
        channel = "direct_forward"

    # 2. Classify OTA Email Event Outcome (confirmed | modified | cancelled | payment_failed | inquiry)
    failure_reason: str | None = None
    if any(
        kw in text_lower
        for kw in (
            "invalid credit card",
            "credit card declined",
            "card declined",
            "payment failed",
            "payment unsuccessful",
            "card authorization failed",
            "unable to process payment",
            "deposit failed",
            "update payment details",
            "card is invalid",
        )
    ):
        event_type = "payment_failed"
        failure_reason = "OTA credit card declined / invalid — 24h direct payment rescue window active"
    elif any(
        kw in subject_lower or kw in text_lower
        for kw in (
            "booking cancelled",
            "booking canceled",
            "cancellation confirmation",
            "cancelled reservation",
            "canceled reservation",
            "cancel notification",
            "has been cancelled",
            "has been canceled",
        )
    ):
        event_type = "cancelled"
        failure_reason = "Guest cancelled via OTA extranet — physical room released & win-back triggered"
    elif any(
        kw in subject_lower or kw in text_lower
        for kw in (
            "booking modified",
            "modification for",
            "reservation modified",
            "reservation amended",
            "updated booking",
            "date change for booking",
            "has modified their booking",
        )
    ):
        event_type = "modified"
    elif any(
        kw in subject_lower
        for kw in (
            "new inquiry",
            "pre-booking inquiry",
            "question from guest",
            "message from guest",
            "special request inquiry",
        )
    ) and "confirmation" not in subject_lower:
        event_type = "inquiry"
    else:
        event_type = "confirmed"

    # 3. Extract Confirmation Number
    ref_match = re.search(
        r"(?:booking(?:\s+number|\s+no\.?|\s+id|\s*#)|confirmation(?:\s+number|\s+no\.?|\s+id|\s*#)|reservation(?:\s+id|\s+number|\s*#)|itinerary(?:\s+#|\s+number)?|voucher(?:\s+no\.?|\s+number|\s*#)|resavenue\s+ref|reference|ref)\s*[:#]\s*([A-Za-z0-9\-]*\d[A-Za-z0-9\-]*)",
        text,
        re.IGNORECASE,
    )
    if not ref_match:
        ref_match = re.search(
            r"\b((?:BK|EXP|AGD|RAV|TRP|HM)-[0-9A-Za-z\-]+)\b",
            text,
            re.IGNORECASE,
        )
    ota_ref = ref_match.group(1).strip() if ref_match else f"OTA-{uuid.uuid4().hex[:8].upper()}"

    # 4. Extract Guest Name
    name_match = re.search(
        r"(?:lead\s+guest|guest\s+name|customer\s+name|traveler\s+name|client\s+name|guest|booker|name)\s*[:\-]\s*([A-Za-z][A-Za-z\s\.\-']+?)(?:\n|\r|,|;|$)",
        text,
        re.IGNORECASE,
    )
    if name_match and len(name_match.group(1).strip()) > 2:
        guest_name = name_match.group(1).strip()
    else:
        subj_name = re.search(r"(?:for|from)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", subject or "")
        guest_name = subj_name.group(1).strip() if subj_name else "Guest Valued"

    # 5. Extract Guest Email and Phone (prioritize explicit pointer labels)
    guest_email = _extract_labeled_guest_email(clean_body)

    labeled_phone = re.search(
        r"(?:guest\s+phone|phone(?:\s+number)?|mobile|tel|whatsapp|contact(?:\s+number)?)\s*[:\-]\s*(\+?[\d][\d\s\-\(\)]{6,18}\d)",
        clean_body,
        re.IGNORECASE,
    )
    if labeled_phone:
        guest_phone = labeled_phone.group(1).strip()
    else:
        intl_phone = re.search(r"(\+\d{1,3}[\s\-]?\d{3,4}[\s\-]?\d{3,4}[\s\-]?\d{2,4})", clean_body)
        guest_phone = intl_phone.group(1).strip() if intl_phone else None

    # 6. Extract Dates and normalize to YYYY-MM-DD
    date_pattern = (
        r"([0-9]{4}[\-/][0-9]{2}[\-/][0-9]{2}|[0-9]{1,2}[/\-][0-9]{1,2}[/\-][0-9]{4}"
        r"|[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4}|[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{4})"
    )
    ci_match = re.search(
        rf"(?:check\-?in(?:\s+date)?|arrival(?:\s+date)?|arriving)\s*[:\-]?\s*{date_pattern}",
        text,
        re.IGNORECASE,
    )
    co_match = re.search(
        rf"(?:check\-?out(?:\s+date)?|departure(?:\s+date)?|departing)\s*[:\-]?\s*{date_pattern}",
        text,
        re.IGNORECASE,
    )
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    check_in = _normalize_ota_date(ci_match.group(1)) if ci_match else today_str
    check_out = _normalize_ota_date(co_match.group(1)) if co_match else (check_in or today_str)

    # 7. Extract Room Type
    room_match = re.search(
        r"(?:room(?:\s+type|\s+category)?|accommodation|unit|package|category|booked)\s*[:\-]\s*([^\n\r]+)",
        clean_body,
        re.IGNORECASE,
    )
    if not room_match:
        room_match = re.search(
            r"(?:room(?:\s+type)?|category|booked:?)\s*[:\-]?\s*([A-Za-z0-9\s]+(?:deluxe|suite|standard|classic|executive|twin|double|king|lake)[A-Za-z0-9\s]*)",
            clean_body,
            re.IGNORECASE,
        )
    room_name = room_match.group(1).strip().rstrip(".") if room_match else "Classic Room / Standard Room"

    # 8. Extract Adults / Children Counts (check labeled keys first, never match preceding date digits across lines)
    adults = 1
    children = 0
    ad_match = re.search(r"\badults?\s*[:\-]\s*(\d+)", text_lower) or re.search(
        r"(?<![\-/])\b(\d+)[ \t]+adults?\b", text_lower
    )
    if ad_match:
        adults = max(1, int(ad_match.group(1)))
    else:
        pax_match = re.search(r"\b(?:guests?|party\s*size|occupancy|pax)\s*[:\-]\s*(\d+)", text_lower)
        if pax_match:
            adults = max(1, int(pax_match.group(1)))
    ch_match = re.search(r"\bchildren\s*[:\-]\s*(\d+)", text_lower) or re.search(
        r"(?<![\-/])\b(\d+)[ \t]+(?:child|children|kids?)\b", text_lower
    )
    if ch_match:
        children = max(0, int(ch_match.group(1)))

    # 9. Extract Total Amount (supporting commas like $1,250.00)
    price_match = re.search(
        r"(?:total(?:\s+payout|\s+amount|\s+price|\s+rate)?|net\s+payout|payout|amount|paid|price)\s*[:\-]?\s*(?:usd|\$)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
        clean_body,
        re.IGNORECASE,
    )
    total_usd = float(price_match.group(1).replace(",", "")) if price_match else 180.0

    # 10. Extract Special Requests, Meal Plan & Payment Mode
    req_match = re.search(
        r"(?:special\s+requests?|guest\s+requests?|remarks|notes|preferences|arrival\s+details)\s*[:\-]\s*([^\n\r]+)",
        clean_body,
        re.IGNORECASE,
    )
    special_requests = req_match.group(1).strip() if req_match else None

    meal_match = re.search(
        r"(?:meal\s+plan|board(?:\s+basis)?|breakfast)\s*[:\-]\s*([^\n\r]+)",
        clean_body,
        re.IGNORECASE,
    )
    meal_plan = meal_match.group(1).strip() if meal_match else None

    pay_match = re.search(
        r"(?:payment(?:\s+method|\s+status|\s+type)?|collected\s+by)\s*[:\-]\s*([^\n\r]+)",
        clean_body,
        re.IGNORECASE,
    )
    payment_method_note = pay_match.group(1).strip() if pay_match else None

    # 11. Run Sage2 Slot Extraction across cleaned text for Flights, ETA, & Dietary signals
    slots = extract_decision_slots(clean_body, "room_booking")
    flight_num = slots.get("Flight")
    if flight_num and "(" in flight_num:
        # Store concise flight code e.g. "QR1383" for radar registration while keeping slots descriptive
        m_code = re.match(r"^([A-Z]{2})\s*(\d{3,4})\b", flight_num)
        if m_code:
            flight_num = f"{m_code.group(1)}{m_code.group(2)}"
    flight_eta = slots.get("Landing ETA")
    dietary_notes = slots.get("Dietary")

    return ParsedOtaBooking(
        source_channel=channel,
        event_type=event_type,
        failure_or_cancel_reason=failure_reason,
        ota_confirmation_no=ota_ref,
        guest_name=guest_name,
        guest_email=guest_email,
        guest_phone=guest_phone,
        check_in_date=check_in or today_str,
        check_out_date=check_out or today_str,
        room_type_name=room_name,
        num_adults=adults,
        num_children=children,
        payout_total_usd=total_usd,
        special_requests=special_requests,
        meal_plan=meal_plan,
        payment_method_note=payment_method_note,
        flight_number=flight_num,
        flight_eta=flight_eta,
        dietary_notes=dietary_notes,
        extracted_slots=slots,
    )


async def _reconcile_ota_thread_if_enabled(
    session: AsyncSession,
    property_id: str,
    existing: OtaBookingLogORM,
    subject: str,
    body: str,
    parsed: ParsedOtaBooking,
) -> None:
    """Use SubQ Savant (when enabled) to reconcile multi-email OTA amendments cleanly."""
    try:
        from app.adapters.subq_client import get_subq_client

        client = await get_subq_client(session=session)
        if client is None:
            return
        thread_ctx = {
            "property_id": property_id,
            "existing_stay": {
                "ota_confirmation_no": existing.ota_confirmation_no,
                "status": existing.processing_status,
                "check_in_date": existing.check_in_date,
                "check_out_date": existing.check_out_date,
                "room_type_name": existing.room_type_name,
                "payout_total_usd": existing.payout_total_usd,
                "raw_email_snippet": existing.raw_email_snippet,
            },
            "incoming_email": {
                "event_type": str(parsed.event_type),
                "subject": subject,
                "body": _clean_email_body(body)[:4000],
                "parsed_check_in": parsed.check_in_date,
                "parsed_check_out": parsed.check_out_date,
                "parsed_room_type": parsed.room_type_name,
                "parsed_payout_usd": parsed.payout_total_usd,
            },
        }
        rec = await client.reconcile_ota_thread(thread_ctx)
        if rec is None or rec.confidence < 0.7:
            return
        if rec.net_check_in:
            existing.check_in_date = rec.net_check_in
        if rec.net_check_out:
            existing.check_out_date = rec.net_check_out
        if rec.room_type_name:
            existing.room_type_name = rec.room_type_name
        if rec.net_payout_usd is not None and rec.net_payout_usd >= 0:
            existing.payout_total_usd = float(rec.net_payout_usd)
        if rec.summary:
            from app.services.hotel_domain_service import BookingMetadataCodec

            existing.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                existing.raw_email_snippet,
                f"[SubQ Reconciled: {rec.summary}]",
            )
    except Exception:
        logger.warning("SubQ OTA thread reconciliation skipped for %s", existing.ota_confirmation_no, exc_info=True)


async def ingest_ota_booking_email(
    session: AsyncSession,
    property_id: str,
    subject: str,
    body: str,
    from_email: str | None = None,
) -> OtaBookingLogORM:
    """Process an inbound OTA email across all 5 lifecycle outcomes (confirmed, modified, cancelled, payment_failed, inquiry)."""
    from app.services.hotel_domain_service import (
        BookingMetadataCodec,
        HotelDomainService,
        OtaEmailEventType,
        OtaProcessingStatus,
    )

    parsed = parse_ota_confirmation_email(subject, body)
    _, fallback_from_addr = email.utils.parseaddr(from_email or "")
    clean_fallback_from = (
        fallback_from_addr.strip()
        if fallback_from_addr
        and not any(m in fallback_from_addr.lower() for m in _SYSTEM_EMAIL_MARKERS)
        else (fallback_from_addr.strip() or (from_email.strip() if from_email else None))
    )
    target_email = parsed.guest_email or clean_fallback_from
    contact_str = target_email or parsed.guest_phone or f"{parsed.guest_name} ({parsed.ota_confirmation_no})"

    # Check if a booking log with this OTA confirmation number already exists
    dup_stmt = select(OtaBookingLogORM).where(
        OtaBookingLogORM.property_id == property_id,
        OtaBookingLogORM.ota_confirmation_no == parsed.ota_confirmation_no,
    )
    res_dup = await session.execute(dup_stmt)
    existing = res_dup.scalars().first()

    # -----------------------------------------------------------------------
    # OUTCOME A: MODIFICATION OF AN EXISTING OTA BOOKING
    # -----------------------------------------------------------------------
    if parsed.event_type == OtaEmailEventType.MODIFIED and existing:
        existing.check_in_date = parsed.check_in_date
        existing.check_out_date = parsed.check_out_date
        existing.room_type_name = parsed.room_type_name
        existing.payout_total_usd = parsed.payout_total_usd
        existing.raw_email_subject = subject[:500]
        existing.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
            existing.raw_email_snippet,
            f"OTA Amendment applied ({parsed.check_in_date} -> {parsed.check_out_date}, {parsed.room_type_name}, ${parsed.payout_total_usd:.0f})",
        )
        await _reconcile_ota_thread_if_enabled(session, property_id, existing, subject, body, parsed)
        existing.processing_status = OtaProcessingStatus.MODIFIED
        try:
            # Clear previous room so conflict-free engine re-verifies for the new dates/category
            existing.raw_email_snippet = BookingMetadataCodec.set_assigned_room(existing.raw_email_snippet, None)
            await HotelDomainService.stamp_room_and_business_date(session, existing)
        except Exception as err:
            logger.warning("Failed to re-stamp room on OTA modification: %s", err)
        await session.commit()
        try:
            from app.services.hotel_notification_service import dispatch_staff_notification

            await dispatch_staff_notification(
                session,
                property_id,
                category="ota_inbound",
                severity="info",
                title=f"OTA Modification ({parsed.source_channel}): {parsed.guest_name}",
                message=f"Reservation #{parsed.ota_confirmation_no} updated ({parsed.check_in_date} to {parsed.check_out_date}, {parsed.room_type_name}).",
                stay_ref=parsed.ota_confirmation_no,
                source_channel=parsed.source_channel,
                target_role="Reservations Manager",
            )
        except Exception as n_exc:
            logger.warning("Staff OTA modification alert failed: %s", n_exc)
        return existing

    # -----------------------------------------------------------------------
    # OUTCOME B: CANCELLATION OF AN OTA BOOKING
    # -----------------------------------------------------------------------
    if parsed.event_type == OtaEmailEventType.CANCELLED:
        if existing:
            released_room = existing.assigned_room_number
            existing.processing_status = OtaProcessingStatus.CANCELLED
            existing.raw_email_subject = subject[:500]
            # Strip `[Room: XXX]` tag so physical room is immediately freed in the 52-unit inventory
            cleared = BookingMetadataCodec.set_assigned_room(existing.raw_email_snippet, None)
            existing.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                cleared,
                f"[OTA Cancelled — Room {released_room or 'unassigned'} Released to Inventory]",
            )
            log_entry = existing
        else:
            log_entry = OtaBookingLogORM(
                id=f"ota_{uuid.uuid4().hex[:12]}",
                property_id=property_id,
                case_id=f"stay_{uuid.uuid4().hex[:12]}",
                source_channel=parsed.source_channel,
                ota_confirmation_no=parsed.ota_confirmation_no,
                guest_name=parsed.guest_name,
                guest_email=target_email,
                guest_phone=parsed.guest_phone,
                check_in_date=parsed.check_in_date,
                check_out_date=parsed.check_out_date,
                room_type_name=parsed.room_type_name,
                num_adults=parsed.num_adults,
                num_children=parsed.num_children,
                payout_total_usd=parsed.payout_total_usd,
                raw_email_subject=subject[:500],
                raw_email_snippet=f"[OTA Cancelled] {body[:750]}",
                processing_status=OtaProcessingStatus.CANCELLED,
                created_at=_utcnow(),
            )
            session.add(log_entry)
            await session.flush()

        # Route cancelled OTA guest into Abandoned & Cancelled Recovery Pipeline so GM can win them back direct!
        await HotelDomainService.upsert_abandoned_booking_insight(
            session=session,
            property_id=property_id,
            case_id=log_entry.case_id or parsed.ota_confirmation_no,
            guest_name=parsed.guest_name,
            chat_text=f"Cancelled OTA Booking #{parsed.ota_confirmation_no} ({parsed.source_channel}): {body[:350]}",
            value_at_risk_usd=parsed.payout_total_usd,
            room_type_name=parsed.room_type_name,
            source_channel=f"OTA Cancellation ({parsed.source_channel})",
            drop_off_stage="ota_cancelled",
            guest_email=target_email,
            guest_phone=parsed.guest_phone,
        )
        await session.commit()
        try:
            from app.services.hotel_notification_service import dispatch_staff_notification

            await dispatch_staff_notification(
                session,
                property_id,
                category="ota_cancellation",
                severity="high",
                title=f"OTA Cancellation ({parsed.source_channel}): {parsed.guest_name}",
                message=f"Booking #{parsed.ota_confirmation_no} cancelled via {parsed.source_channel}; room released & win-back staged.",
                stay_ref=parsed.ota_confirmation_no,
                source_channel=parsed.source_channel,
                target_role="Reservations Manager",
            )
        except Exception as n_exc:
            logger.warning("Staff OTA cancellation alert failed: %s", n_exc)
        return log_entry

    # -----------------------------------------------------------------------
    # OUTCOME C: UNSUCCESSFUL OTA PAYMENT / CREDIT CARD DECLINED
    # -----------------------------------------------------------------------
    if parsed.event_type == OtaEmailEventType.PAYMENT_FAILED:
        if existing:
            existing.processing_status = OtaProcessingStatus.PAYMENT_FAILED
            existing.raw_email_subject = subject[:500]
            existing.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                existing.raw_email_snippet,
                "[OTA Payment Failed: Card Declined — Direct Rescue Link Dispatched]",
            )
            log_entry = existing
        else:
            log_entry = OtaBookingLogORM(
                id=f"ota_{uuid.uuid4().hex[:12]}",
                property_id=property_id,
                case_id=f"stay_{uuid.uuid4().hex[:12]}",
                source_channel=parsed.source_channel,
                ota_confirmation_no=parsed.ota_confirmation_no,
                guest_name=parsed.guest_name,
                guest_email=target_email,
                guest_phone=parsed.guest_phone,
                check_in_date=parsed.check_in_date,
                check_out_date=parsed.check_out_date,
                room_type_name=parsed.room_type_name,
                num_adults=parsed.num_adults,
                num_children=parsed.num_children,
                payout_total_usd=parsed.payout_total_usd,
                raw_email_subject=subject[:500],
                raw_email_snippet=f"[OTA Payment Failed: Card Declined] {body[:700]}",
                processing_status=OtaProcessingStatus.PAYMENT_FAILED,
                created_at=_utcnow(),
            )
            session.add(log_entry)
            await session.flush()

        # Route into Abandoned Recovery Pipeline with mandatory `payment_friction` classification
        await HotelDomainService.upsert_abandoned_booking_insight(
            session=session,
            property_id=property_id,
            case_id=log_entry.case_id or parsed.ota_confirmation_no,
            guest_name=parsed.guest_name,
            chat_text=(
                f"OTA Payment Failed on #{parsed.ota_confirmation_no} ({parsed.source_channel}): "
                f"Guest card declined. Sent 1-Tap MTN MoMo / Airtel Money / Direct Card Rescue Link."
            ),
            value_at_risk_usd=parsed.payout_total_usd,
            room_type_name=parsed.room_type_name,
            poll_response="payment_friction",
            source_channel=f"OTA Payment Rescue ({parsed.source_channel})",
            drop_off_stage="ota_payment_failed",
            guest_email=target_email,
            guest_phone=parsed.guest_phone,
        )
        await session.commit()
        try:
            from app.services.hotel_notification_service import dispatch_staff_notification

            await dispatch_staff_notification(
                session,
                property_id,
                category="ota_payment_failed",
                severity="critical",
                title=f"OTA Card Declined ({parsed.source_channel}): {parsed.guest_name}",
                message=f"Payment failed for #{parsed.ota_confirmation_no} (${parsed.payout_total_usd:,.2f}). Direct rescue link sent.",
                stay_ref=parsed.ota_confirmation_no,
                source_channel=parsed.source_channel,
                target_role="Reservations Manager",
            )
        except Exception as n_exc:
            logger.warning("Staff OTA payment failed alert failed: %s", n_exc)

        if target_email:
            await _send_ota_payment_rescue_email(target_email, parsed, property_id, session=session)
        return log_entry

    # -----------------------------------------------------------------------
    # OUTCOME D: PRE-BOOKING OTA GUEST INQUIRY / MESSAGE
    # -----------------------------------------------------------------------
    if parsed.event_type == OtaEmailEventType.INQUIRY:
        if existing:
            return existing
        log_entry = OtaBookingLogORM(
            id=f"ota_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            case_id=f"stay_{uuid.uuid4().hex[:12]}",
            source_channel=parsed.source_channel,
            ota_confirmation_no=parsed.ota_confirmation_no,
            guest_name=parsed.guest_name,
            guest_email=target_email,
            guest_phone=parsed.guest_phone,
            check_in_date=parsed.check_in_date,
            check_out_date=parsed.check_out_date,
            room_type_name=parsed.room_type_name,
            num_adults=parsed.num_adults,
            num_children=parsed.num_children,
            payout_total_usd=parsed.payout_total_usd,
            raw_email_subject=subject[:500],
            raw_email_snippet=f"[OTA Pre-Booking Inquiry] {body[:750]}",
            processing_status=OtaProcessingStatus.INQUIRY_PENDING,
            created_at=_utcnow(),
        )
        session.add(log_entry)
        await session.flush()

        await HotelDomainService.upsert_abandoned_booking_insight(
            session=session,
            property_id=property_id,
            case_id=log_entry.case_id or parsed.ota_confirmation_no,
            guest_name=parsed.guest_name,
            chat_text=f"OTA Pre-Booking Inquiry #{parsed.ota_confirmation_no}: {body[:350]}",
            value_at_risk_usd=parsed.payout_total_usd,
            room_type_name=parsed.room_type_name,
            source_channel=f"OTA Inquiry ({parsed.source_channel})",
            drop_off_stage="ota_inquiry",
            guest_email=target_email,
            guest_phone=parsed.guest_phone,
        )
        await session.commit()
        try:
            from app.services.hotel_notification_service import dispatch_staff_notification

            await dispatch_staff_notification(
                session,
                property_id,
                category="ota_inbound",
                severity="high",
                title=f"New OTA Inquiry ({parsed.source_channel}): {parsed.guest_name}",
                message=f"Pre-booking inquiry #{parsed.ota_confirmation_no} received via {parsed.source_channel} for {parsed.room_type_name}.",
                stay_ref=parsed.ota_confirmation_no,
                source_channel=parsed.source_channel,
                target_role="Reservations Manager",
            )
        except Exception as n_exc:
            logger.warning("Staff OTA inquiry alert failed: %s", n_exc)
        return log_entry

    # -----------------------------------------------------------------------
    # OUTCOME E: CONFIRMED BOOKING (New or Re-confirmed after Payment Failed)
    # -----------------------------------------------------------------------
    if existing:
        if existing.processing_status in (
            OtaProcessingStatus.PAYMENT_FAILED,
            OtaProcessingStatus.CANCELLED,
            OtaProcessingStatus.INQUIRY_PENDING,
        ):
            # Upgraded from failed/inquiry/cancelled to confirmed!
            existing.processing_status = OtaProcessingStatus.CREATED
            existing.raw_email_subject = subject[:500]
            existing.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                existing.raw_email_snippet,
                "[OTA Re-Confirmed — Payment Cleared]",
            )
            await HotelDomainService.stamp_room_and_business_date(session, existing)
            await HotelDomainService.mark_abandoned_lead_recovered(
                session,
                case_id=existing.case_id or parsed.ota_confirmation_no,
                guest_name=parsed.guest_name,
            )
            await session.commit()
            return existing

        logger.info("Ignoring duplicate confirmed OTA booking %s", parsed.ota_confirmation_no)
        return existing

    log_id = f"ota_{uuid.uuid4().hex[:12]}"
    case_id = f"stay_{uuid.uuid4().hex[:12]}"
    clean_snippet_base = _clean_email_body(body) if body else "OTA reservation ingested."
    meta_parts: list[str] = []
    if parsed.special_requests:
        meta_parts.append(f"Special Requests: {parsed.special_requests}")
    if parsed.meal_plan:
        meta_parts.append(f"Meal Plan: {parsed.meal_plan}")
    if parsed.dietary_notes:
        meta_parts.append(f"Dietary: {parsed.dietary_notes}")
    if parsed.payment_method_note:
        meta_parts.append(f"Payment Note: {parsed.payment_method_note}")
    raw_snippet = clean_snippet_base[:750]
    if meta_parts:
        raw_snippet = BookingMetadataCodec.append_note_preserving_tags(raw_snippet, " | ".join(meta_parts))

    log_entry = OtaBookingLogORM(
        id=log_id,
        property_id=property_id,
        case_id=case_id,
        source_channel=parsed.source_channel,
        ota_confirmation_no=parsed.ota_confirmation_no,
        guest_name=parsed.guest_name,
        guest_email=target_email,
        guest_phone=parsed.guest_phone,
        check_in_date=parsed.check_in_date,
        check_out_date=parsed.check_out_date,
        room_type_name=parsed.room_type_name,
        num_adults=parsed.num_adults,
        num_children=parsed.num_children,
        payout_total_usd=parsed.payout_total_usd,
        raw_email_subject=subject[:500],
        raw_email_snippet=raw_snippet[:950],
        processing_status=OtaProcessingStatus.CREATED if parsed.event_type == "confirmed" else OtaProcessingStatus.MODIFIED,
        created_at=_utcnow(),
    )
    session.add(log_entry)
    await session.flush()

    # Auto-assign conflict-free physical room from the 52-unit inventory & stamp Night-Audit Business Date
    try:
        await HotelDomainService.stamp_room_and_business_date(session, log_entry)
        await HotelDomainService.mark_abandoned_lead_recovered(
            session,
            case_id=log_entry.case_id or parsed.ota_confirmation_no,
            guest_name=parsed.guest_name,
        )
        await HotelDomainService.sync_hotel_stay_with_durable_case(
            session,
            property_id=property_id,
            case_id=log_entry.case_id or f"stay_{parsed.ota_confirmation_no.lower()}",
            guest_name=parsed.guest_name,
            guest_email=target_email,
            guest_phone=parsed.guest_phone,
            target_step="PRE_DEPARTURE",
            room_type_name=parsed.room_type_name,
            price_usd=parsed.payout_total_usd,
            reason=f"OTA Confirmed Booking #{parsed.ota_confirmation_no} ({parsed.source_channel})",
        )
        if parsed.flight_number:
            await HotelDomainService.upsert_flight_tracking(
                session=session,
                property_id=property_id,
                flight_number=parsed.flight_number,
                guest_name=parsed.guest_name,
                stay_ref=log_entry.case_id or parsed.ota_confirmation_no,
                eta_text=parsed.flight_eta,
            )
    except Exception as grid_err:
        logger.warning("Failed to compute room assignment during OTA email ingestion: %s", grid_err)

    await session.commit()

    try:
        from app.services.hotel_notification_service import dispatch_staff_notification

        await dispatch_staff_notification(
            session,
            property_id,
            category="ota_inbound",
            severity="high",
            title=f"New OTA Booking ({parsed.source_channel}): {parsed.guest_name}",
            message=(
                f"Booking #{parsed.ota_confirmation_no} ingested ({parsed.room_type_name}, "
                f"{parsed.check_in_date} to {parsed.check_out_date}, ${parsed.payout_total_usd:,.2f}). "
                f"Assigned Room: {log_entry.assigned_room_number or 'Pending'}."
            ),
            stay_ref=parsed.ota_confirmation_no,
            source_channel=parsed.source_channel,
            target_role="Front Office & Reservations",
        )
    except Exception as n_exc:
        logger.warning("Staff OTA booking alert failed: %s", n_exc)

    # Trigger Automated Pre-Arrival Outreach
    if target_email:
        await _send_ota_guest_welcome(target_email, parsed, property_id, session=session)

    return log_entry


async def _resolve_ota_portal_context(
    session: AsyncSession | None,
    property_id: str,
) -> tuple[str, str]:
    """Return ``(prop_slug, public_base_url)`` for guest-facing OTA email CTAs."""
    from app.settings import effective_public_base_url, get_settings

    settings = get_settings()
    prop_slug = "josire-residence" if property_id == "prop_josire_residence" else "khotels-entebbe"
    if session is not None and property_id:
        from app.hotel_models import PropertyORM

        prop_obj = await session.get(PropertyORM, property_id)
        if prop_obj and getattr(prop_obj, "slug", None):
            prop_slug = prop_obj.slug.strip()
        base_url = (await effective_public_base_url(settings, session)).rstrip("/")
    else:
        base_url = (getattr(settings, "PUBLIC_BASE_URL", None) or "").rstrip("/")
    return prop_slug, base_url


async def _send_ota_payment_rescue_email(
    to_email: str,
    booking: ParsedOtaBooking,
    property_id: str,
    session: AsyncSession | None = None,
) -> None:
    """Dispatch an instant direct payment rescue link when an OTA credit card fails authorization."""
    try:
        from app.adapters.email import EmailSenderResolver, get_email_provider_for_hotel

        provider = await get_email_provider_for_hotel(session, property_id)
        sender_identity = await EmailSenderResolver.resolve_for_hotel(session, property_id)
        hotel_brand = sender_identity.brand_name
        prop_slug, base_url = await _resolve_ota_portal_context(session, property_id)
        rescue_url = (
            f"{base_url}/hotel/{prop_slug}/checkout?property_id={property_id}"
            f"&amp;ref={booking.ota_confirmation_no}&amp;rescue=1"
        )
        channel_name = booking.source_channel.replace("_", " ").title()
        subject = f"Action Required: Hold Your {hotel_brand} Room (#{booking.ota_confirmation_no}) — Instant Payment Link"

        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 0 auto; padding: 24px;">
          <h2 style="color: #e11d48;">Don't Lose Your Reservation at {hotel_brand}, {booking.guest_name}!</h2>
          <p>We noticed that <strong>{channel_name}</strong> could not process the card on file for your booking (Ref: <code>{booking.ota_confirmation_no}</code> — <strong>{booking.room_type_name}</strong>, {booking.check_in_date} to {booking.check_out_date}).</p>
          <p>We have placed a complimentary <strong>24-hour priority hold</strong> on your room directly with our front desk so your dates are protected.</p>
          <div style="background-color: #fff1f2; border: 1px solid #fecdd3; padding: 16px; border-radius: 8px; margin: 16px 0;">
            <p style="margin: 4px 0; font-weight: bold; color: #9f1239;">Direct Rescue Benefit:</p>
            <p style="margin: 4px 0; color: #881337;">Complete your deposit directly via MTN MoMo, Airtel Money, or Visa/Mastercard and receive <strong>Best Direct Rate Match + Complimentary Airport Pickup</strong>.</p>
          </div>
          <div style="text-align: center; margin: 24px 0;">
            <a href="{rescue_url}" style="background-color: {sender_identity.brand_color or '#FF385C'}; color: white; padding: 12px 24px; text-decoration: none; border-radius: 8px; font-weight: bold; display: inline-block;">
              Secure Room Now (MTN MoMo / Airtel / Card)
            </a>
          </div>
        </div>
        """
        await provider.send(
            to=to_email,
            subject=subject,
            html=html_body,
            category="ota_payment_rescue",
            from_email=sender_identity.from_header,
            reply_to=sender_identity.reply_to,
        )
    except Exception as ex:
        logger.warning("Failed to dispatch OTA payment rescue email: %s", ex)


async def _send_ota_guest_welcome(
    to_email: str,
    booking: ParsedOtaBooking,
    property_id: str,
    session: AsyncSession | None = None,
) -> None:
    """Dispatch automated pre-arrival link so OTA guest uploads passport and dietary needs."""
    try:
        from app.adapters.email import EmailSenderResolver, get_email_provider_for_hotel

        provider = await get_email_provider_for_hotel(session, property_id)
        sender_identity = await EmailSenderResolver.resolve_for_hotel(session, property_id)
        hotel_brand = sender_identity.brand_name
        prop_slug, base_url = await _resolve_ota_portal_context(session, property_id)
        from app.services.hotel_resume_service import make_stay_resume_token

        tok = make_stay_resume_token(property_id, booking.ota_confirmation_no)
        channel_name = booking.source_channel.replace("_", " ").title()
        subject = f"Welcome to {hotel_brand} — Your {channel_name} Booking #{booking.ota_confirmation_no}"

        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 0 auto; padding: 24px;">
          <h2 style="color: #2b6cb0;">Welcome to {hotel_brand}, {booking.guest_name}!</h2>
          <p>We are delighted to confirm your reservation via <strong>{channel_name}</strong> (Ref: <code>{booking.ota_confirmation_no}</code>).</p>
          <div style="background-color: #f7fafc; padding: 16px; border-radius: 8px; margin: 16px 0;">
            <p style="margin: 4px 0;"><strong>Room:</strong> {booking.room_type_name}</p>
            <p style="margin: 4px 0;"><strong>Check-in:</strong> {booking.check_in_date}</p>
            <p style="margin: 4px 0;"><strong>Check-out:</strong> {booking.check_out_date}</p>
          </div>
          <p>To ensure a seamless arrival, please take 2 minutes on your smartphone to complete your digital check-in:</p>
          <ul style="color: #4a5568;">
            <li>Select dietary preferences (Vegan, Halal, Allergies)</li>
            <li>Provide flight number for complimentary airport shuttle pickup</li>
            <li>Scan passport / ID for instant front-desk key pickup</li>
          </ul>
          <div style="text-align: center; margin: 24px 0;">
            <a href="{base_url}/hotel/{prop_slug}/guest?property_id={property_id}&amp;ref={booking.ota_confirmation_no}&amp;token={tok}&amp;status=confirmed" style="background-color: {sender_identity.brand_color or '#FF385C'}; color: white; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: bold; display: inline-block;">
              Customize Your Stay &amp; Express Check-in
            </a>
          </div>
          <p style="color: #718096; font-size: 13px;">If you have any questions, our AI Concierge is available 24/7 on WhatsApp or email.</p>
        </div>
        """
        await provider.send(
            to=to_email,
            subject=subject,
            html=html_body,
            category="ota_pre_arrival_welcome",
            from_email=sender_identity.from_header,
            reply_to=sender_identity.reply_to,
        )
    except Exception as ex:
        logger.warning("Failed to dispatch OTA guest welcome email: %s", ex)


async def _prepare_imap_connection_params(
    session: AsyncSession,
    property_id: str,
    host: str | None = None,
    user: str | None = None,
    password: str | None = None,
    port: int | None = None,
    use_ssl: bool | None = None,
    folder: str | None = None,
    search_criteria: str | None = None,
) -> dict[str, Any]:
    """Resolve effective cPanel IMAP parameters and whether the mailbox is shared across properties."""
    from sqlalchemy import select
    from app.hotel_models import HotelPropertyConfigORM, PropertyORM
    from app.services.hotel_domain_service import HotelDomainService
    from app.settings import get_settings

    _prop_resolved = await HotelDomainService.resolve_property_by_id_or_slug(session, property_id)
    resolved_prop_id = _prop_resolved.id if _prop_resolved else property_id
    eff_cfg = await HotelDomainService.get_effective_hotel_settings(session, resolved_prop_id)
    eff_host = (host or eff_cfg["ota_imap_host"] or "").strip()
    eff_user = (user or eff_cfg["ota_imap_user"] or "").strip()
    eff_pass = (password or eff_cfg["ota_imap_password"] or "").strip()
    eff_port = int(port if port is not None else eff_cfg["ota_imap_port"])
    eff_ssl = bool(use_ssl if use_ssl is not None else eff_cfg["ota_imap_use_ssl"])
    eff_folder = (folder or eff_cfg["ota_imap_folder"] or "INBOX").strip()
    eff_criteria = (search_criteria or eff_cfg["ota_imap_search_criteria"] or "UNSEEN").strip()

    global_settings = get_settings()
    global_user = (global_settings.OTA_IMAP_USER or "").strip().lower()
    all_cfgs = (await session.execute(select(HotelPropertyConfigORM))).scalars().all()
    all_props = (
        await session.execute(select(PropertyORM).where(PropertyORM.is_active == True))  # noqa: E712
    ).scalars().all()

    shared_users_count = 0
    for prop in all_props:
        cfg_for_prop = next((c for c in all_cfgs if c.property_id == prop.id), None)
        p_user = (
            (cfg_for_prop.ota_imap_user if cfg_for_prop and cfg_for_prop.ota_imap_user else global_user) or ""
        ).strip().lower()
        if p_user and p_user == eff_user.lower():
            shared_users_count += 1
    is_shared_mailbox = shared_users_count > 1 and eff_user.lower() == global_user and not (user and user.strip())

    shared_emails = {
        e.strip().lower()
        for e in (
            global_settings.RESEND_FROM_EMAIL,
            global_settings.OTA_IMAP_USER,
            global_settings.SALESPERSON_EMAIL,
            "zuri@codetales.co",
            "reservations@codetales.co",
            "kash@codetales.co",
        )
        if e and str(e).strip()
    }
    email_counts: dict[str, int] = {}
    for cfg in all_cfgs:
        for cand in (cfg.ota_imap_user, cfg.from_email):
            c_low = (cand or "").strip().lower()
            if c_low:
                email_counts[c_low] = email_counts.get(c_low, 0) + 1

    match_rules: list[dict[str, Any]] = []
    for prop in all_props:
        cfg_for_prop = next((c for c in all_cfgs if c.property_id == prop.id), None)
        unique_addrs: list[str] = []
        if cfg_for_prop:
            for cand in (cfg_for_prop.ota_imap_user, cfg_for_prop.from_email):
                c_low = (cand or "").strip().lower()
                if c_low and c_low not in shared_emails and email_counts.get(c_low, 0) == 1:
                    unique_addrs.append(c_low)
        p_name = (prop.name or "").strip().lower()
        p_slug = (prop.slug or "").strip().lower()
        tokens = [t for t in (p_name, p_slug) if t]
        if "josire" in p_name or "josire" in p_slug:
            tokens.extend(["josire residence", "josireresidence.ug", "josire.ug", "josire"])
        elif "khotels" in p_name or "khotels" in p_slug:
            tokens.extend(["khotels entebbe", "khotels.ug", "khotels"])
        match_rules.append({
            "property_id": prop.id,
            "unique_addrs": unique_addrs,
            "tokens": tokens,
        })

    return {
        "property_id": resolved_prop_id,
        "host": eff_host,
        "user": eff_user,
        "password": eff_pass,
        "port": eff_port,
        "use_ssl": eff_ssl,
        "folder": eff_folder,
        "search_criteria": eff_criteria,
        "is_shared_mailbox": is_shared_mailbox,
        "match_rules": match_rules,
    }


def _match_shared_imap_property(
    match_rules: list[dict[str, Any]],
    to_hdr: str,
    from_hdr: str,
    subject: str,
    body: str,
) -> str:
    """Determine which property owns an email inside a shared cPanel inbox."""
    header_zone = f"{to_hdr or ''} {from_hdr or ''}".lower()
    subj_zone = (subject or "").lower()
    full_zone = f"{header_zone} {subj_zone} {body or ''}".lower()
    for rule in match_rules:
        for addr in rule["unique_addrs"]:
            if addr in header_zone or addr in subj_zone:
                return rule["property_id"]
    for zone in (header_zone, subj_zone, full_zone):
        if not zone.strip():
            continue
        for rule in match_rules:
            for tok in rule["tokens"]:
                if tok and tok in zone:
                    return rule["property_id"]
    return "prop_khotels_entebbe"


async def test_cpanel_imap_connection(
    session: AsyncSession,
    property_id: str,
    host: str | None = None,
    user: str | None = None,
    password: str | None = None,
    port: int | None = None,
    use_ssl: bool | None = None,
    folder: str | None = None,
    search_criteria: str | None = None,
) -> dict[str, Any]:
    """Verify cPanel IMAP connectivity and count UNSEEN messages in read-only mode without mutating flags."""
    import asyncio
    import imaplib

    params = await _prepare_imap_connection_params(
        session=session,
        property_id=property_id,
        host=host,
        user=user,
        password=password,
        port=port,
        use_ssl=use_ssl,
        folder=folder,
        search_criteria=search_criteria,
    )
    eff_host = params["host"]
    eff_user = params["user"]
    eff_pass = params["password"]
    eff_port = params["port"]
    eff_ssl = params["use_ssl"]
    eff_folder = params["folder"]
    eff_criteria = params["search_criteria"]

    if not eff_host or not eff_user or not eff_pass:
        return {
            "connected": False,
            "property_id": params["property_id"],
            "host": eff_host,
            "port": eff_port,
            "user": eff_user,
            "folder": eff_folder,
            "error": (
                "IMAP Email Host credentials are not configured yet. Please insert "
                "OTA_IMAP_HOST, OTA_IMAP_USER, and OTA_IMAP_PASSWORD."
            ),
        }

    def _sync_test() -> dict[str, Any]:
        client = imaplib.IMAP4_SSL(eff_host, eff_port) if eff_ssl else imaplib.IMAP4(eff_host, eff_port)
        try:
            client.login(eff_user, eff_pass)
            client.select(eff_folder, readonly=True)
            typ_all, data_all = client.search(None, "ALL")
            typ_unseen, data_unseen = client.search(None, eff_criteria)
            total_count = len(data_all[0].split()) if typ_all == "OK" and data_all and data_all[0] else 0
            unseen_count = len(data_unseen[0].split()) if typ_unseen == "OK" and data_unseen and data_unseen[0] else 0
            return {
                "connected": True,
                "property_id": params["property_id"],
                "host": eff_host,
                "port": eff_port,
                "user": eff_user,
                "folder": eff_folder,
                "use_ssl": eff_ssl,
                "shared_mailbox": params["is_shared_mailbox"],
                "total_messages": total_count,
                "unseen_messages": unseen_count,
            }
        finally:
            try:
                client.logout()
            except Exception:
                pass

    try:
        return await asyncio.to_thread(_sync_test)
    except Exception as exc:
        logger.warning("cPanel IMAP test failed for %s (%s): %s", eff_host, eff_user, exc)
        return {
            "connected": False,
            "property_id": params["property_id"],
            "host": eff_host,
            "port": eff_port,
            "user": eff_user,
            "folder": eff_folder,
            "use_ssl": eff_ssl,
            "error": str(exc),
        }


async def poll_cpanel_imap_inbox(
    session: AsyncSession,
    property_id: str,
    host: str | None = None,
    user: str | None = None,
    password: str | None = None,
    port: int | None = None,
    use_ssl: bool | None = None,
    folder: str | None = None,
    search_criteria: str | None = None,
) -> list[OtaBookingLogORM]:
    """Connect to a standard cPanel / Dovecot / Workspace IMAP server, fetch incoming OTA emails, and ingest bookings.

    Falls back to Admin Settings (`OTA_IMAP_HOST`, `OTA_IMAP_PORT`, `OTA_IMAP_USER`,
    `OTA_IMAP_PASSWORD`, `OTA_IMAP_USE_SSL`, `OTA_IMAP_FOLDER`, `OTA_IMAP_SEARCH_CRITERIA`)
    when arguments are omitted. Uses `(BODY.PEEK[])` so shared mailboxes leave messages
    for other tenants `\\Unseen` until matched and ingested by their owning property.
    """
    import asyncio
    import email
    import imaplib
    from email.header import decode_header

    params = await _prepare_imap_connection_params(
        session=session,
        property_id=property_id,
        host=host,
        user=user,
        password=password,
        port=port,
        use_ssl=use_ssl,
        folder=folder,
        search_criteria=search_criteria,
    )
    resolved_prop_id = params["property_id"]
    eff_host = params["host"]
    eff_user = params["user"]
    eff_pass = params["password"]
    eff_port = params["port"]
    eff_ssl = params["use_ssl"]
    eff_folder = params["folder"]
    eff_criteria = params["search_criteria"]
    is_shared_mailbox = params["is_shared_mailbox"]
    match_rules = params["match_rules"]

    if not eff_host or not eff_user or not eff_pass:
        raise ValueError(
            "IMAP Email Host credentials are not configured yet. Please insert "
            "OTA_IMAP_HOST, OTA_IMAP_USER, and OTA_IMAP_PASSWORD in Admin Settings."
        )

    def _sync_imap_fetch() -> list[tuple[str, str, str | None]]:
        results: list[tuple[str, str, str | None]] = []
        try:
            client = imaplib.IMAP4_SSL(eff_host, eff_port) if eff_ssl else imaplib.IMAP4(eff_host, eff_port)
            client.login(eff_user, eff_pass)
            client.select(eff_folder)

            typ, data = client.search(None, eff_criteria)
            if typ != "OK" or not data or not data[0]:
                client.logout()
                return results

            msg_ids = data[0].split()
            for m_id in msg_ids[-20:]:  # Process up to latest 20 unread emails
                typ, msg_data = client.fetch(m_id, "(BODY.PEEK[])")
                if typ != "OK" or not msg_data:
                    continue
                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)

                # Decode subject
                subject_raw = msg.get("Subject", "")
                decoded_chunks = decode_header(subject_raw)
                subject_parts = []
                for chunk, enc in decoded_chunks:
                    if isinstance(chunk, bytes):
                        subject_parts.append(chunk.decode(enc or "utf-8", errors="replace"))
                    else:
                        subject_parts.append(str(chunk))
                subject = " ".join(subject_parts)

                from_hdr = msg.get("From", "")
                reply_to_hdr = msg.get("Reply-To", "")
                to_hdr = " ".join(
                    str(v) for v in (msg.get("To", ""), msg.get("Delivered-To", ""), msg.get("X-Original-To", "")) if v
                )

                # Prefer text/plain when non-empty; clean HTML parts otherwise
                plain_parts: list[str] = []
                html_parts: list[str] = []
                if msg.is_multipart():
                    for part in msg.walk():
                        content_type = part.get_content_type()
                        payload = part.get_payload(decode=True)
                        if not payload:
                            continue
                        decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                        if content_type == "text/plain":
                            plain_parts.append(decoded)
                        elif content_type == "text/html":
                            html_parts.append(decoded)
                else:
                    payload = msg.get_payload(decode=True)
                    if payload:
                        decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
                        if msg.get_content_type() == "text/html":
                            html_parts.append(decoded)
                        else:
                            plain_parts.append(decoded)

                raw_text = "\n".join(plain_parts).strip()
                if not raw_text and html_parts:
                    raw_text = _clean_email_body("\n".join(html_parts))
                email_body = raw_text or "\n".join(html_parts)

                if is_shared_mailbox:
                    owner_prop_id = _match_shared_imap_property(
                        match_rules, to_hdr=to_hdr, from_hdr=from_hdr, subject=subject, body=email_body
                    )
                    if owner_prop_id != resolved_prop_id:
                        continue

                if hasattr(client, "store"):
                    try:
                        client.store(m_id, "+FLAGS", "\\Seen")
                    except Exception:
                        pass

                results.append((subject, email_body, reply_to_hdr or from_hdr))

            client.logout()
        except Exception as exc:
            logger.error("IMAP sync error connecting to %s (%s): %s", eff_host, eff_user, exc)
            raise
        return results

    extracted_emails = await asyncio.to_thread(_sync_imap_fetch)
    ingested_logs: list[OtaBookingLogORM] = []
    for subject, body, from_hdr in extracted_emails:
        log = await ingest_ota_booking_email(
            session=session,
            property_id=resolved_prop_id,
            subject=subject,
            body=body,
            from_email=from_hdr,
        )
        ingested_logs.append(log)

    return ingested_logs
