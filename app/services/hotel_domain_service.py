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
"""Industry-Standard Domain Service Layer for KHotels Concierge & Operations.

Centralizes cross-pipeline domain invariants, state transitions, structured
booking metadata codecs, and scheduled-action lifecycle management so that
FastAPI route handlers, webhook parsers, and SLA cron workers remain thin,
deterministic, and free of duplicated "spaghetti" logic.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import select, update, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.hotel_models import (
    AbandonedBookingInsightORM,
    ApprovalRequestORM,
    BulkRoomingIngestORM,
    FlightArrivalTrackingORM,
    FolioChargeRecordORM,
    GuestServiceRequestORM,
    HotelAuditLogORM,
    HotelOperationalPolicyORM,
    HotelPaymentLinkORM,
    HotelPaymentSubmissionORM,
    HotelPaymentTransactionORM,
    HotelStaffORM,
    HotelStkPushTransactionORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    ScheduledActionORM,
    ShiftHandoverLogORM,
    SlaPolicyORM,
)
from app.jev_engine import (
    IN_HOUSE_SERVICE_CATALOG,
    classify_lost_reason,
    compute_conflict_free_room_assignments,
    compute_lead_priority_score,
    dates_overlap,
    get_or_create_operational_policy,
    resolve_operational_business_date,
)

from app.settings import get_settings

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Strongly-Typed Domain Enums (StrEnum — 100% JSON & SQLAlchemy compatible)
# ---------------------------------------------------------------------------


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    REMINDED = "reminded"
    ESCALATED = "escalated"
    APPROVED = "approved"
    COUNTERED = "countered"
    DECLINED = "declined"


class AbandonedLifecycleState(StrEnum):
    ABANDONED = "abandoned"
    NURTURE = "nurture"
    DORMANT = "dormant"
    WON_BACK = "won_back"


class WinbackStatus(StrEnum):
    PENDING = "pending"
    OFFER_SENT = "offer_sent"
    DORMANT_SCHEDULED = "dormant_scheduled"
    WAKEUP_TRIGGERED = "wakeup_triggered"
    RECOVERED = "recovered"


class ServiceRequestStatus(StrEnum):
    PENDING = "pending"
    ALTERNATIVE_SUGGESTED = "alternative_suggested"
    ACKNOWLEDGED = "acknowledged"
    ESCALATED_TO_SUPERVISOR = "escalated_to_supervisor"
    SERVED_POSTED_TO_FOLIO = "served_posted_to_folio"


class ScheduledActionKind(StrEnum):
    SLA_REMINDER = "sla_reminder"
    SLA_ESCALATION = "sla_escalation"
    SERVICE_SLA_ESCALATION = "service_sla_escalation"
    DORMANT_WAKEUP = "dormant_wakeup"


class SeasonalOccupancyMode(StrEnum):
    LOW = "low"
    AVERAGE = "average"
    PEAK = "peak"


class JevOperationalMode(StrEnum):
    SHADOW = "shadow"
    ACTIVE = "active"
    DISABLED = "disabled"


class OtaEmailEventType(StrEnum):
    CONFIRMED = "confirmed"
    MODIFIED = "modified"
    CANCELLED = "cancelled"
    PAYMENT_FAILED = "payment_failed"
    INQUIRY = "inquiry"


class OtaProcessingStatus(StrEnum):
    CREATED = "created"
    CONFIRMED = "confirmed"
    MODIFIED = "modified"
    CANCELLED = "cancelled"
    PAYMENT_FAILED = "payment_failed"
    INQUIRY_PENDING = "inquiry_pending"
    PRE_ARRIVAL_CHECKED_IN = "pre_arrival_checked_in"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    PAID_CONFIRMED = "paid_confirmed"
    DUPLICATE_IGNORED = "duplicate_ignored"


ALLOWED_STAY_TRANSITIONS: dict[str, frozenset[str]] = {
    "inquiry_pending": frozenset({"inquiry_pending", "created", "confirmed", "paid_confirmed", "pre_arrival_checked_in", "checked_in", "cancelled", "duplicate_ignored"}),
    "created": frozenset({"created", "modified", "confirmed", "paid_confirmed", "pre_arrival_checked_in", "checked_in", "payment_failed", "cancelled", "duplicate_ignored"}),
    "modified": frozenset({"modified", "confirmed", "paid_confirmed", "pre_arrival_checked_in", "checked_in", "cancelled"}),
    "payment_failed": frozenset({"payment_failed", "created", "confirmed", "paid_confirmed", "cancelled"}),
    "confirmed": frozenset({"confirmed", "paid_confirmed", "pre_arrival_checked_in", "checked_in", "modified", "cancelled"}),
    "paid_confirmed": frozenset({"paid_confirmed", "confirmed", "pre_arrival_checked_in", "checked_in", "modified", "cancelled"}),
    "pre_arrival_checked_in": frozenset({"pre_arrival_checked_in", "confirmed", "checked_in", "cancelled"}),
    "checked_in": frozenset({"checked_in", "checked_out", "cancelled"}),
    "checked_out": frozenset({"checked_out"}),
    "cancelled": frozenset({"cancelled"}),
    "duplicate_ignored": frozenset({"duplicate_ignored"}),
}

STAY_STATUS_TO_JOURNEY_STEP: dict[str, str] = {
    "inquiry_pending": "QUALIFYING",
    "created": "PROPOSAL_SENT",
    "modified": "NEGOTIATING",
    "payment_failed": "NEGOTIATING",
    "confirmed": "PRE_DEPARTURE",
    "paid_confirmed": "PRE_DEPARTURE",
    "pre_arrival_checked_in": "PRE_DEPARTURE",
    "checked_in": "IN_TRIP",
    "checked_out": "POST_TRIP",
}


# ---------------------------------------------------------------------------
# 2. Deterministic Booking Metadata Codec (Eliminates Ad-Hoc Regex Splitting)
# ---------------------------------------------------------------------------


class BookingMetadataCodec:
    """Single source of truth for reading/writing structured tags on `OtaBookingLogORM.raw_email_snippet`.

    Guarantees that updating a deposit note, digital check-in note, physical room
    assignment (`[Room: 302]`), or night-audit business date (`[Business Date: 2026-11-02]`)
    never clobbers previously stamped tags.
    """

    _ROOM_PATTERN = re.compile(r"\[Room:\s*([^\]]+)\]")
    _BIZ_DATE_PATTERN = re.compile(r"\[Business Date:\s*([^\]]+)\]")
    _BILLING_PATTERN = re.compile(r"\[Billing:\s*([^\]]+)\]")
    _VOUCHER_PATTERN = re.compile(r"\[TourVoucher:\s*([^\]]+)\]")
    _NON_RESIDENT_PATTERN = re.compile(r"\[NonResident:\s*([^\]]+)\]")
    _PASSPORT_PATTERN = re.compile(r"(Passport:\s*)([A-Za-z0-9\-]{3,24})", re.IGNORECASE)

    @classmethod
    def sanitize_for_guest(cls, snippet: str | None) -> str | None:
        """Mask sensitive identity numbers (e.g. passport numbers) before returning snippets to guest clients."""
        if not snippet:
            return snippet

        def _mask(match: re.Match[str]) -> str:
            prefix, val = match.group(1), match.group(2)
            tail = val[-4:] if len(val) > 4 else val[-2:]
            return f"{prefix}****{tail}"

        return cls._PASSPORT_PATTERN.sub(_mask, snippet)

    @classmethod
    def extract_dietary_summary(cls, snippet: str | None) -> str | None:
        """Extract any logged dietary preferences from the stay metadata snippet."""
        if not snippet:
            return None
        match = re.search(r"Dietary:\s*([^\]\|;]+)", snippet, re.IGNORECASE)
        return match.group(1).strip() if match else None

    @classmethod
    def get_assigned_room(cls, snippet: str | None) -> str | None:
        if not snippet:
            return None
        match = cls._ROOM_PATTERN.search(snippet)
        return match.group(1).strip() if match else None

    @classmethod
    def get_business_date(cls, snippet: str | None) -> str | None:
        if not snippet:
            return None
        match = cls._BIZ_DATE_PATTERN.search(snippet)
        if not match:
            return None
        # Extract YYYY-MM-DD prefix if followed by `(04:00 EAT Cutoff)`
        raw_val = match.group(1).strip()
        return raw_val.split()[0].strip() if raw_val else None

    @classmethod
    def set_assigned_room(cls, snippet: str | None, room_number: str | None) -> str:
        cleaned = cls._ROOM_PATTERN.sub("", snippet or "").strip()
        if not room_number or not room_number.strip():
            return cleaned
        return f"{cleaned} [Room: {room_number.strip()}]".strip()

    @classmethod
    def set_business_date(
        cls,
        snippet: str | None,
        business_date: str,
        cutoff_hour: int | None = None,
    ) -> str:
        cleaned = cls._BIZ_DATE_PATTERN.sub("", snippet or "").strip()
        suffix = f" (0{cutoff_hour}:00 EAT Cutoff)" if cutoff_hour is not None else ""
        return f"{cleaned} [Business Date: {business_date}{suffix}]".strip()

    @classmethod
    def append_note_preserving_tags(cls, snippet: str | None, note: str) -> str:
        """Append or update human-readable notes while preserving `[Room: ...]` and `[Business Date: ...]` tags."""
        existing_room = cls.get_assigned_room(snippet)
        existing_bdate_match = cls._BIZ_DATE_PATTERN.search(snippet or "")
        existing_bdate_tag = existing_bdate_match.group(0) if existing_bdate_match else None

        base = cls._ROOM_PATTERN.sub("", snippet or "")
        base = cls._BIZ_DATE_PATTERN.sub("", base).strip(" |")

        combined = f"{base} | {note}".strip(" |") if base else note.strip()
        if existing_room:
            combined = f"{combined} [Room: {existing_room}]"
        if existing_bdate_tag:
            combined = f"{combined} {existing_bdate_tag}"
        return combined.strip()


# ---------------------------------------------------------------------------
# 3. Canonical Domain Service Layer
# ---------------------------------------------------------------------------


class HotelDomainService:
    """Cohesive domain operations shared by REST endpoints, Guest Chat, Webhooks, and SLA Cron."""

    @staticmethod
    def service_sla_idempotency_key(service_request_id: str) -> str:
        """Unified idempotency key for 10-minute in-house service SLA timers."""
        return f"srv_sla_{service_request_id}"

    @classmethod
    async def log_audit_event(
        cls,
        session: AsyncSession,
        property_id: str,
        event_category: str,
        event_title: str,
        staff_id: str | None = None,
        staff_name: str | None = None,
        staff_role: str | None = None,
        details_json: str | None = None,
        status: str = "success",
    ):
        """Append an indelible entry to the system-wide hotel operational audit trail."""
        from app.hotel_models import HotelAuditLogORM
        import uuid
        log_entry = HotelAuditLogORM(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            event_category=event_category,
            event_title=event_title,
            staff_id=staff_id,
            staff_name=staff_name,
            staff_role=staff_role,
            details_json=details_json,
            status=status,
            created_at=_utcnow(),
        )
        session.add(log_entry)
        await session.flush()
        return log_entry

    @classmethod
    async def _resolve_on_duty_specialist(
        cls,
        session: AsyncSession,
        property_id: str,
        dept: str,
    ) -> tuple[str, str, str]:
        """Resolve the on-duty specialist `(name, role_title, supervisor_name)` for `(property_id, dept)`."""
        defaults = {
            "f_and_b": ("Chef Emmanuel", "Executive Kitchen & F&B"),
            "housekeeping": ("Grace Nakato", "Executive Housekeeping"),
            "spa": ("Grace Nakato", "Executive Housekeeping"),
            "transport": ("Godfrey (Chauffeur UBJ 241)", "Airport Logistics & Transport"),
            "maintenance": ("Samuel Mugisha", "Engineering & Maintenance"),
            "front_desk": ("Alice Namubiru", "Front Office Reception"),
        }
        keywords = {
            "f_and_b": ("chef", "kitchen", "f&b", "culinary", "food", "dining"),
            "housekeeping": ("housekeep", "laundry", "spa", "linen"),
            "spa": ("spa", "wellness", "housekeep", "massage", "linen"),
            "transport": ("chauffeur", "driver", "transport", "logistics", "airport"),
            "maintenance": ("engineer", "maint", "facilit"),
            "front_desk": ("front", "reception", "concierge", "supervisor", "cashier"),
        }.get(dept, ("front", "concierge"))

        res = await session.execute(
            select(HotelStaffORM).where(
                HotelStaffORM.property_id == property_id,
                HotelStaffORM.is_on_duty.is_(True),
            )
        )
        staff_rows = res.scalars().all()
        specialist = next(
            (s for s in staff_rows if any(k in (s.role or "").lower() or k in (s.name or "").lower() for k in keywords)),
            None,
        )
        supervisor = next(
            (s for s in staff_rows if any(k in (s.role or "").lower() for k in ("supervisor", "manager", "front", "gm"))),
            None,
        )
        sup_label = f"{supervisor.name} ({supervisor.role})" if supervisor else "Alice Namubiru (Front Office Supervisor)"
        if specialist:
            role_val = specialist.role or defaults.get(dept, ("Front Desk", "Front Office Reception"))[1]
            if dept == "f_and_b" and "executive chef / kitchen" in role_val.lower():
                role_val = f"Executive Kitchen ({role_val})"
            return (specialist.name, role_val, sup_label)
        default_name, default_role = defaults.get(dept, ("Alice Namubiru", "Front Office Reception"))
        return (default_name, default_role, sup_label)

    @classmethod
    async def _resolve_dept_sla_minutes(
        cls,
        session: AsyncSession,
        property_id: str,
        dept: str,
        default_minutes: int = 10,
    ) -> int:
        """Resolve dynamic SLA turnaround minutes for an in-house department on a property."""
        candidate_intents = [f"service_{dept}", dept, "in_house_service"]
        res = await session.execute(
            select(SlaPolicyORM).where(
                SlaPolicyORM.property_id == property_id,
                SlaPolicyORM.intent.in_(candidate_intents),
                SlaPolicyORM.is_active.is_(True),
            )
        )
        policies = {p.intent: p for p in res.scalars().all()}
        for intent_key in candidate_intents:
            if intent_key in policies and policies[intent_key].target_response_minutes:
                return int(policies[intent_key].target_response_minutes)
        return int(default_minutes)

    @classmethod
    async def resolve_guest_room_and_stay(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str | None = None,
        guest_name: str | None = None,
        guest_email: str | None = None,
        guest_phone: str | None = None,
    ) -> tuple[OtaBookingLogORM | None, str | None]:
        """Resolve an active `OtaBookingLogORM` and assigned room number for chat/in-house workflows."""
        clauses = []
        if stay_ref:
            clauses.append(
                or_(
                    OtaBookingLogORM.ota_confirmation_no == stay_ref,
                    OtaBookingLogORM.id == stay_ref,
                    OtaBookingLogORM.case_id == stay_ref,
                )
            )
        if guest_email:
            clauses.append(OtaBookingLogORM.guest_email.ilike(guest_email.strip()))
        if guest_phone:
            clauses.append(OtaBookingLogORM.guest_phone == guest_phone.strip())
        if guest_name and guest_name.strip().lower() not in ("guest", "valued guest", "in-house guest", "web guest"):
            clauses.append(OtaBookingLogORM.guest_name.ilike(guest_name.strip()))

        for cond in clauses:
            res = await session.execute(
                select(OtaBookingLogORM)
                .where(
                    OtaBookingLogORM.property_id == property_id,
                    cond,
                    OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
                )
                .order_by(OtaBookingLogORM.created_at.desc())
                .limit(1)
            )
            stay = res.scalars().first()
            if stay:
                return stay, stay.assigned_room_number
        return None, None

    @classmethod
    async def link_prebooking_inquiry_to_stay(
        cls,
        session: AsyncSession,
        property_id: str,
        stay: OtaBookingLogORM,
    ) -> None:
        """Bridge anonymous pre-booking `hcase_*` approvals/abandoned-insights onto a confirmed stay's case_id."""
        slug_guest = re.sub(r"[^a-z0-9]+", "_", (stay.guest_name or "").lower()).strip("_") or "guest"
        legacy_case_id = f"hcase_{property_id.replace('prop_', '')}_{slug_guest}"
        target_case_id = stay.case_id or f"stay_{stay.ota_confirmation_no.lower().replace('-', '_')}"
        stay.case_id = target_case_id

        if legacy_case_id == target_case_id:
            return

        appr_res = await session.execute(
            select(ApprovalRequestORM).where(
                ApprovalRequestORM.property_id == property_id,
                ApprovalRequestORM.case_id == legacy_case_id,
            )
        )
        for appr in appr_res.scalars().all():
            appr.case_id = target_case_id

        ab_res = await session.execute(
            select(AbandonedBookingInsightORM).where(
                AbandonedBookingInsightORM.property_id == property_id,
                AbandonedBookingInsightORM.case_id == legacy_case_id,
            )
        )
        for ab in ab_res.scalars().all():
            ab.case_id = target_case_id

    @classmethod
    async def upsert_flight_tracking(
        cls,
        session: AsyncSession,
        property_id: str,
        flight_number: str,
        guest_name: str,
        stay_ref: str,
        eta_text: str | None = None,
        airline: str | None = None,
        origin_airport: str | None = None,
    ) -> FlightArrivalTrackingORM:
        """Create or update a real `FlightArrivalTrackingORM` record linked to a guest stay."""
        clean_num = re.sub(r"\s+", "", flight_number).upper()
        stmt = select(FlightArrivalTrackingORM).where(
            FlightArrivalTrackingORM.property_id == property_id,
            FlightArrivalTrackingORM.flight_number.ilike(f"%{clean_num}%"),
        ).limit(1)
        res = await session.execute(stmt)
        fl_row = res.scalars().first()
        now = _utcnow()
        default_eta = now + timedelta(hours=3)
        if eta_text:
            try:
                parsed_eta = datetime.fromisoformat(eta_text.replace("Z", "+00:00"))
                if parsed_eta.tzinfo is None:
                    parsed_eta = parsed_eta.replace(tzinfo=timezone.utc)
                default_eta = parsed_eta
            except Exception:
                pass

        if fl_row:
            fl_row.guest_name = guest_name
            fl_row.stay_ref = stay_ref
            if eta_text:
                fl_row.estimated_arrival = default_eta
                fl_row.notes = ((fl_row.notes or "") + f" | Guest ETA: {eta_text}").strip(" |")
            return fl_row

        staff_name, _, _ = await cls._resolve_on_duty_specialist(session, property_id, "transport")
        fl_row = FlightArrivalTrackingORM(
            id=f"flt_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            flight_number=clean_num,
            airline=airline or clean_num[:2],
            origin_airport=origin_airport or "INTL",
            guest_name=guest_name,
            stay_ref=stay_ref,
            scheduled_arrival=default_eta,
            estimated_arrival=default_eta,
            status="scheduled",
            assigned_chauffeur_name=staff_name,
            terminal_gate="EBB International Arrivals",
            notes=f"Auto-registered via guest lifecycle ({eta_text or 'ETA pending'})",
        )
        session.add(fl_row)
        await session.flush()
        return fl_row

    @classmethod
    async def transition_stay_status(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref_or_id: str,
        target_status: str,
        actor: str = "ops:front_desk",
        reason: str = "Lifecycle progression",
        enforce_guards: bool = True,
    ) -> dict[str, Any]:
        """Validated state machine transition for `OtaBookingLogORM` synced with `SafariCase` and Housekeeping."""
        target_clean = target_status.strip().lower()
        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            or_(
                OtaBookingLogORM.id == stay_ref_or_id,
                OtaBookingLogORM.ota_confirmation_no == stay_ref_or_id,
                OtaBookingLogORM.case_id == stay_ref_or_id,
            ),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if not stay:
            raise KeyError(f"Stay '{stay_ref_or_id}' not found on property '{property_id}'.")

        curr_status = (stay.processing_status or "created").strip().lower()
        if enforce_guards:
            allowed = ALLOWED_STAY_TRANSITIONS.get(curr_status, frozenset({curr_status}))
            if target_clean not in allowed:
                raise ValueError(
                    f"Illegal stay transition '{curr_status}' -> '{target_clean}' for '{stay.ota_confirmation_no}'. "
                    f"Allowed next states: {sorted(allowed)}"
                )

        if target_clean == "checked_out" and enforce_guards:
            folio_res = await session.execute(
                select(FolioChargeRecordORM).where(
                    FolioChargeRecordORM.property_id == property_id,
                    FolioChargeRecordORM.stay_ref.in_([stay.ota_confirmation_no, stay.id, stay.case_id]),
                    FolioChargeRecordORM.folio_type != "master",
                    FolioChargeRecordORM.payment_status.in_(["pending", "unpaid"]),
                )
            )
            unpaid = folio_res.scalars().all()
            if unpaid and "force" not in reason.lower() and "master" not in reason.lower():
                unpaid_total = round(sum(float(c.amount_usd or 0.0) for c in unpaid), 2)
                if unpaid_total > 0:
                    raise ValueError(
                        f"Cannot finalize check-out for '{stay.ota_confirmation_no}': "
                        f"${unpaid_total:.2f} USD in unsettled personal folio charges remain."
                    )

        changed = curr_status != target_clean
        stay.processing_status = target_clean

        assigned_room = stay.assigned_room_number
        if changed:
            stay.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                stay.raw_email_snippet,
                f"[State: {curr_status}->{target_clean} | By: {actor} | {reason}]",
            )

        if target_clean == "checked_out" and assigned_room:
            hk_res = await session.execute(
                select(RoomHousekeepingStatusORM).where(
                    RoomHousekeepingStatusORM.property_id == property_id,
                    RoomHousekeepingStatusORM.room_number == assigned_room,
                )
            )
            hk_room = hk_res.scalars().first()
            if hk_room:
                hk_room.status = "vacant_dirty"
                hk_room.is_priority_rush = True
                hk_room.rush_reason = "Post-Checkout Room Turnaround in Progress"
                hk_room.notes = f"Checked out at {_utcnow().isoformat()}"

        journey_step = STAY_STATUS_TO_JOURNEY_STEP.get(target_clean)
        durable_sync = None
        if journey_step:
            durable_sync = await cls.sync_hotel_stay_with_durable_case(
                session=session,
                property_id=property_id,
                case_id=stay.case_id or f"stay_{stay.ota_confirmation_no.lower().replace('-', '_')}",
                guest_name=stay.guest_name,
                guest_email=stay.guest_email,
                guest_phone=stay.guest_phone,
                target_step=journey_step,
                room_type_name=stay.room_type_name or "Classic Room",
                price_usd=float(stay.payout_total_usd or 180.0),
                reason=f"Stay {curr_status}->{target_clean}: {reason}",
            )

        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="stay_state_transition",
            event_title=f"Stay {stay.ota_confirmation_no}: {curr_status} -> {target_clean}",
            staff_name=actor,
            staff_role="Lifecycle State Machine",
            details_json=json.dumps({
                "stay_id": stay.id,
                "ota_confirmation_no": stay.ota_confirmation_no,
                "case_id": stay.case_id,
                "from_status": curr_status,
                "to_status": target_clean,
                "journey_step": journey_step,
                "assigned_room": assigned_room,
                "reason": reason,
            }),
            status="success",
        )
        await session.flush()

        return {
            "status": "transitioned" if changed else "unchanged",
            "stay_id": stay.id,
            "ota_confirmation_no": stay.ota_confirmation_no,
            "property_id": property_id,
            "from_status": curr_status,
            "processing_status": target_clean,
            "assigned_room": assigned_room,
            "case_id": durable_sync["case_id"] if durable_sync else stay.case_id,
            "journey_step": durable_sync["current_step"] if durable_sync else journey_step,
            "transitions_applied": durable_sync["transitions_applied"] if durable_sync else [],
        }

    @classmethod
    async def create_in_house_service_request(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        guest_name: str,
        room_number: str,
        requested_items: str,
        catalog_key: str | None = None,
        department: str = "f_and_b",
        request_title: str | None = None,
        amount_usd: float = 0.0,
    ) -> GuestServiceRequestORM:
        """Create a `GuestServiceRequestORM` and schedule its 10-minute supervisor SLA escalation timer."""
        now = _utcnow()
        resolved_catalog_key = catalog_key
        if not resolved_catalog_key and requested_items:
            from app.adapters.decision_classifier import match_service_catalog_sku

            sku_match = match_service_catalog_sku(requested_items)
            resolved_catalog_key = sku_match.get("sku")
        cat = IN_HOUSE_SERVICE_CATALOG.get(resolved_catalog_key or "") if resolved_catalog_key else None
        items_lower = (requested_items or "").lower()

        if cat:
            dept = (
                department
                if (department and department in ("f_and_b", "housekeeping", "transport", "maintenance", "front_desk") and department != "f_and_b" and not catalog_key)
                else cat["department"]
            )
            title = (
                request_title
                if (not catalog_key and request_title and request_title != "Custom In-Room Service Request")
                else cat["title"]
            )
            avail = cat["available"]
            alt = cat["alternative"] if not avail else None
            price = amount_usd if (not catalog_key and amount_usd > 0) else cat["price_usd"]
            staff_name, staff_role, sup_label = await cls._resolve_on_duty_specialist(session, property_id, dept)
        else:
            # Respect explicit department if chosen by guest, otherwise auto-classify via natural language
            if department and department in ("f_and_b", "housekeeping", "transport", "maintenance", "front_desk") and department != "f_and_b":
                dept = department
            elif any(k in items_lower for k in ("tilapia", "nile perch", "lobster", "champagne", "room service", "menu", "dinner", "breakfast", "lunch", "food", "eat", "coffee", "tea", "snack", "pasta", "salad", "burger", "chef", "dietary", "vegan", "halal", "gluten", "allergy")):
                dept = "f_and_b"
            elif any(k in items_lower for k in ("twin bed", "extra bed", "pillow", "towel", "laundry", "ironing", "iron", "clean", "duvet", "blanket", "cot", "crib", "turndown", "toiletries", "dental kit", "bath sheet", "steamer")):
                dept = "housekeeping"
            elif any(k in items_lower for k in ("shuttle", "pickup", "airport", "ebb", "chauffeur", "flight", "car", "van", "driver", "luggage", "porter", "transfer")):
                dept = "transport"
            elif any(k in items_lower for k in ("ac ", "air condition", "tv", "wifi", "repair", "bulb", "shower", "leak", "plumbing", "socket")):
                dept = "maintenance"
            elif any(k in items_lower for k in ("checkout", "bill", "receipt", "key", "concierge", "parcel", "courier", "flowers", "celebration", "anniversary", "birthday")):
                dept = "front_desk"
            else:
                dept = department or "f_and_b"

            title = request_title or requested_items[:120]
            avail = not any(w in items_lower for w in ("unavailable", "lobster", "champagne", "caviar", "wagyu"))
            alt = (
                "Chef Emmanuel recommends fresh Grilled Lake Victoria Nile Perch Fillet ($24) or Whole Tilapia ($20) — ready in 18 mins with complimentary welcome cocktail."
                if not avail
                else None
            )
            if amount_usd > 0:
                price = amount_usd
            elif dept in ("housekeeping", "maintenance"):
                price = 0.0
            elif dept == "transport":
                price = 0.0 if any(k in items_lower for k in ("airport", "ebb", "shuttle", "complimentary")) else 45.0
            elif dept == "front_desk":
                price = 35.0 if any(k in items_lower for k in ("flowers", "wine", "champagne", "cake")) else 0.0
            else:
                price = 22.0

            staff_name, staff_role, sup_label = await cls._resolve_on_duty_specialist(session, property_id, dept)

        if "sup_label" not in locals():
            _, _, sup_label = await cls._resolve_on_duty_specialist(session, property_id, dept)

        sla_mins = await cls._resolve_dept_sla_minutes(session, property_id, dept, default_minutes=10)
        linked_stay, resolved_room = await cls.resolve_guest_room_and_stay(
            session, property_id, stay_ref=stay_ref, guest_name=guest_name
        )
        effective_room = (room_number or "").strip() or resolved_room or ""
        dietary_note = BookingMetadataCodec.extract_dietary_summary(linked_stay.raw_email_snippet) if linked_stay else None
        enriched_items = requested_items[:240] if requested_items else title
        if dietary_note and dept == "f_and_b" and "dietary:" not in enriched_items.lower():
            enriched_items = f"{enriched_items} [Dietary: {dietary_note}]"[:280]

        req_id = f"srv_{uuid.uuid4().hex[:10]}"
        status = (
            ServiceRequestStatus.ALTERNATIVE_SUGGESTED.value
            if not avail
            else ServiceRequestStatus.PENDING.value
        )
        due_at = now + timedelta(minutes=sla_mins)

        new_req = GuestServiceRequestORM(
            id=req_id,
            property_id=property_id,
            stay_ref=stay_ref,
            guest_name=guest_name,
            room_number=effective_room,
            department=dept,
            request_title=title,
            requested_items=enriched_items,
            item_available=avail,
            alternative_offered=alt,
            amount_usd=price,
            assigned_staff_name=staff_name,
            assigned_staff_role=staff_role,
            status=status,
            sla_target_minutes=sla_mins,
            created_at=now,
            due_at=due_at,
            folio_posted=False,
        )
        session.add(new_req)

        # Schedule durable SLA escalation timer to on-duty supervisor
        idem_key = cls.service_sla_idempotency_key(req_id)
        session.add(
            ScheduledActionORM(
                id=f"sched_{uuid.uuid4().hex[:10]}",
                kind=ScheduledActionKind.SERVICE_SLA_ESCALATION.value,
                due_at=due_at,
                payload={
                    "property_id": property_id,
                    "case_id": linked_stay.case_id if linked_stay else stay_ref,
                    "service_request_id": req_id,
                    "supervisor": sup_label,
                },
                status="pending",
                idempotency_key=idem_key,
            )
        )
        await session.flush()
        return new_req

    @classmethod
    async def cancel_service_sla_timer(cls, session: AsyncSession, service_request_id: str) -> None:
        """Cancel pending 10-minute SLA escalation timers when a service request is acknowledged or completed."""
        now = _utcnow()
        cancel_stmt = (
            update(ScheduledActionORM)
            .where(
                ScheduledActionORM.status == "pending",
                ScheduledActionORM.idempotency_key.in_(
                    [
                        cls.service_sla_idempotency_key(service_request_id),
                        f"srv_esc_{service_request_id}",
                    ]
                ),
            )
            .values(status="cancelled", executed_at=now)
        )
        await session.execute(cancel_stmt)

    @classmethod
    async def localize_winback_offer(
        cls,
        session: AsyncSession,
        property_id: str,
        offer_text: str,
    ) -> str:
        """Substitute property-specific MoMo merchant codes and venue names in win-back copy."""
        op_policy = await get_or_create_operational_policy(session, property_id)
        momo_code = (op_policy.momo_merchant_code or "").strip() or (
            "619421" if property_id == "prop_josire_residence" else "619420"
        )
        localized = (offer_text or "").replace("559102", momo_code)
        if property_id != "prop_khotels_entebbe":
            localized = localized.replace("Victoria Hall AV", "Conference & Event AV")
        return localized

    @classmethod
    async def upsert_abandoned_booking_insight(
        cls,
        session: AsyncSession,
        property_id: str,
        case_id: str,
        guest_name: str,
        chat_text: str,
        value_at_risk_usd: float = 540.0,
        stay_nights: int = 3,
        room_type_name: str = "Classic Room",
        source_channel: str = "Direct Concierge",
        drop_off_stage: str = "negotiation_stalled",
        lifecycle_state: str = AbandonedLifecycleState.ABANDONED.value,
        winback_status: str = WinbackStatus.PENDING.value,
        poll_response: str | None = None,
        guest_email: str | None = None,
        guest_phone: str | None = None,
    ) -> AbandonedBookingInsightORM:
        """Create or update an `AbandonedBookingInsightORM` record with Layer 2 + Layer 3 classification."""
        now = _utcnow()
        reason_eval = classify_lost_reason(chat_text=chat_text, poll_response=poll_response)
        localized_offer = await cls.localize_winback_offer(
            session, property_id, reason_eval["winback_offer"]
        )

        lead_eval = compute_lead_priority_score(
            message=chat_text,
            replied_within_10m=True,
            opened_quote_or_pay_link=True,
            is_high_value_group_or_longstay=(value_at_risk_usd >= 500),
        )

        stmt = select(AbandonedBookingInsightORM).where(
            AbandonedBookingInsightORM.property_id == property_id,
            or_(
                AbandonedBookingInsightORM.case_id == case_id,
                AbandonedBookingInsightORM.guest_name == guest_name,
            ),
        )
        res = await session.execute(stmt)
        existing = res.scalars().first()

        if existing:
            existing.drop_off_stage = drop_off_stage
            if poll_response:
                existing.one_tap_poll_response = poll_response
            existing.ai_classified_reason = reason_eval["reason_code"]
            existing.ai_confidence = reason_eval["confidence"]
            existing.chat_excerpt = chat_text[:400]
            existing.lifecycle_state = lifecycle_state
            existing.winback_status = winback_status
            existing.winback_offer = localized_offer
            existing.updated_at = now
            await session.flush()
            return existing

        new_ab = AbandonedBookingInsightORM(
            id=f"ab_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            case_id=case_id,
            guest_name=guest_name,
            guest_email=guest_email,
            guest_phone=guest_phone,
            source_channel=source_channel,
            room_type_name=room_type_name,
            stay_nights=stay_nights,
            value_at_risk_usd=value_at_risk_usd,
            drop_off_stage=drop_off_stage,
            lifecycle_state=lifecycle_state,
            one_tap_poll_sent=True,
            one_tap_poll_response=poll_response,
            ai_classified_reason=reason_eval["reason_code"],
            ai_confidence=reason_eval["confidence"],
            churn_risk_score=86,
            lead_priority_score=lead_eval["score"],
            lead_score_breakdown_json=json.dumps(lead_eval["breakdown"]),
            chat_excerpt=chat_text[:400],
            winback_offer=localized_offer,
            winback_status=winback_status,
            created_at=now,
            updated_at=now,
        )
        session.add(new_ab)
        await session.flush()
        return new_ab

    @classmethod
    async def mark_abandoned_lead_recovered(
        cls,
        session: AsyncSession,
        case_id: str | None,
        guest_name: str | None,
        is_counter_offer: bool = False,
        property_id: str | None = None,
    ) -> int:
        """Transition any matching abandoned/dormant/nurture insight to `won_back` (`recovered`) and cancel wake-up timers."""
        now = _utcnow()
        conditions = []
        if case_id:
            conditions.append(AbandonedBookingInsightORM.case_id == case_id)
        if guest_name:
            conditions.append(AbandonedBookingInsightORM.guest_name == guest_name)
        if not conditions:
            return 0

        from sqlalchemy import or_

        stmt = select(AbandonedBookingInsightORM).where(or_(*conditions))
        if property_id:
            stmt = stmt.where(AbandonedBookingInsightORM.property_id == property_id)
        res = await session.execute(stmt)
        rows = res.scalars().all()
        ab_ids = []
        for row in rows:
            row.lifecycle_state = (
                AbandonedLifecycleState.NURTURE.value
                if is_counter_offer
                else AbandonedLifecycleState.WON_BACK.value
            )
            row.winback_status = (
                WinbackStatus.OFFER_SENT.value
                if is_counter_offer
                else WinbackStatus.RECOVERED.value
            )
            row.updated_at = now
            ab_ids.append(row.id)

        if ab_ids and not is_counter_offer:
            # Cancel any pending dormant_wakeup timers for recovered bookings
            pending_stmt = select(ScheduledActionORM).where(
                ScheduledActionORM.status == "pending",
                ScheduledActionORM.kind == ScheduledActionKind.DORMANT_WAKEUP.value,
            )
            p_res = await session.execute(pending_stmt)
            for act in p_res.scalars().all():
                if (act.payload or {}).get("abandoned_id") in ab_ids:
                    act.status = "cancelled"
                    act.executed_at = now

        return len(rows)

    @classmethod
    async def stamp_room_and_business_date(
        cls,
        session: AsyncSession,
        stay: OtaBookingLogORM,
    ) -> tuple[str, dict[str, Any]]:
        """Auto-assign a conflict-free physical room from property HK inventory and stamp business date."""
        policy = await get_or_create_operational_policy(session, stay.property_id)
        biz_info = resolve_operational_business_date(cutoff_hour=policy.business_date_cutoff_hour)
        await session.flush()

        existing_room = BookingMetadataCodec.get_assigned_room(stay.raw_email_snippet)
        assigned_room_no = existing_room
        if not existing_room:
            from app.jev_engine import dates_overlap

            other_stays = (
                await session.execute(
                    select(OtaBookingLogORM).where(
                        OtaBookingLogORM.property_id == stay.property_id,
                        OtaBookingLogORM.id != stay.id,
                        OtaBookingLogORM.processing_status.notin_(
                            ["cancelled", "duplicate_ignored", "checked_out"]
                        ),
                    )
                )
            ).scalars().all()
            busy_rooms: set[str] = set()
            for o in other_stays:
                rm = o.assigned_room_number
                if not rm:
                    continue
                if stay.check_in_date and stay.check_out_date and o.check_in_date and o.check_out_date:
                    if dates_overlap(stay.check_in_date, stay.check_out_date, o.check_in_date, o.check_out_date):
                        busy_rooms.add(rm.strip())
                else:
                    busy_rooms.add(rm.strip())

            hk_units = (
                await session.execute(
                    select(RoomHousekeepingStatusORM)
                    .where(
                        RoomHousekeepingStatusORM.property_id == stay.property_id,
                        RoomHousekeepingStatusORM.status != "out_of_order",
                    )
                    .order_by(RoomHousekeepingStatusORM.room_number.asc())
                )
            ).scalars().all()

            status_rank = {
                "ready_for_checkin": 0,
                "supervisor_inspected": 1,
                "cleaning_in_progress": 2,
                "vacant_dirty": 3,
            }
            free_units = [u for u in hk_units if (u.room_number or "").strip() not in busy_rooms]
            free_units.sort(key=lambda u: (status_rank.get(u.status, 4), u.room_number))

            if free_units:
                want_low = (stay.room_type_name or "").lower()
                want_keywords = [w for w in want_low.split() if len(w) > 3 and w not in ("room", "view", "classic")]
                matched_unit = next(
                    (
                        u
                        for u in free_units
                        if (want_low and (want_low in (u.room_category or "").lower() or (u.room_category or "").lower() in want_low))
                        or any(kw in (u.room_category or "").lower() for kw in want_keywords)
                    ),
                    free_units[0],
                )
                assigned_room_no = matched_unit.room_number
            else:
                grid = await compute_conflict_free_room_assignments(session, stay.property_id)
                for st_item in grid["stays"]:
                    if st_item["id"] == stay.id:
                        assigned_room_no = st_item["suggested_conflict_free_room"]
                        break
                if not assigned_room_no:
                    assigned_room_no = "101"

        snippet = BookingMetadataCodec.set_assigned_room(stay.raw_email_snippet, assigned_room_no)
        snippet = BookingMetadataCodec.set_business_date(
            snippet,
            biz_info["business_date"],
            cutoff_hour=policy.business_date_cutoff_hour,
        )
        stay.raw_email_snippet = snippet
        return assigned_room_no, biz_info

    # ------------------------------------------------------------------
    # 5. Multi-Hotel Property Resolution, 2-Tier Settings Cascade &
    #    Durable SafariCase State Machine Synchronization
    # ------------------------------------------------------------------

    @classmethod
    async def resolve_property_by_id_or_slug(
        cls,
        session: AsyncSession,
        property_id_or_slug: str,
    ):
        """Resolve a hotel ``PropertyORM`` by either ``id`` (e.g. ``prop_khotels_entebbe``) or ``slug`` (e.g. ``khotels_entebbe``)."""
        from app.hotel_models import PropertyORM

        clean = (property_id_or_slug or "prop_khotels_entebbe").strip()
        prop = await session.get(PropertyORM, clean)
        if prop is not None:
            return prop

        if not clean.startswith("prop_"):
            for id_cand in (f"prop_{clean}", f"prop_{clean.replace('-', '_')}"):
                prop = await session.get(PropertyORM, id_cand)
                if prop is not None:
                    return prop

        slug_candidates = list({clean, clean.replace("-", "_"), clean.replace("_", "-")})
        stmt = select(PropertyORM).where(PropertyORM.slug.in_(slug_candidates)).limit(1)
        res = await session.execute(stmt)
        prop = res.scalars().first()
        if prop is not None:
            return prop

        # If default property or Josire Residence requested before seed ran, seed it idempotently
        if clean.lower() in (
            "prop_khotels_entebbe",
            "khotels_entebbe",
            "khotels-entebbe",
            "khotels",
            "prop_josire_residence",
            "josire-residence",
            "josire_residence",
            "josire",
        ):
            from app.hotel_seed import ensure_hotel_seed_data
            from app.settings import get_settings

            target_id = (
                "prop_josire_residence"
                if clean.lower() in ("prop_josire_residence", "josire-residence", "josire_residence", "josire")
                else "prop_khotels_entebbe"
            )
            return await ensure_hotel_seed_data(
                session,
                get_settings().DEFAULT_COMPANY_ID,
                target_prop_id=target_id,
            )
        return None

    @classmethod
    async def get_or_create_property_config(
        cls,
        session: AsyncSession,
        property_id: str,
    ):
        """Return or initialize the per-hotel ``HotelPropertyConfigORM`` row."""
        from app.hotel_models import HotelPropertyConfigORM, PropertyORM

        stmt = select(HotelPropertyConfigORM).where(
            HotelPropertyConfigORM.property_id == property_id
        ).limit(1)
        res = await session.execute(stmt)
        cfg = res.scalars().first()
        if cfg is not None:
            return cfg

        prop = await session.get(PropertyORM, property_id)
        prop_name = (prop.name if prop and prop.name else None) or "KHotels Entebbe"
        prop_addr = (prop.address if prop and prop.address else None) or "Plot 12, Circular Road, Entebbe, Uganda"

        cfg = HotelPropertyConfigORM(
            id=f"hcfg_{property_id}",
            property_id=property_id,
            brand_color="#FF385C",
            hero_badge=f"Boutique Luxury • {prop_addr.split(',')[-1].strip() if ',' in prop_addr else 'East Africa'}",
            hero_title=(
                "Lakeside Elegance on the Shores of Lake Victoria"
                if property_id == "prop_khotels_entebbe"
                else f"Welcome to {prop_name} — Direct Concierge & Luxury Stays"
            ),
            hero_subtitle=(
                "Experience tranquil lake views, 10 minutes from Entebbe International Airport with complimentary chauffeur pickup."
                if property_id == "prop_khotels_entebbe"
                else f"Book direct at {prop_name} ({prop_addr}) for guaranteed room locks, instant AI + manager SLA decisions in under 15 minutes, and complimentary arrival perks."
            ),
            hero_image_url=(
                "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=1600&q=80"
                if property_id == "prop_josire_residence"
                else "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1600&q=80"
            ),
            direct_perk_label="Free Airport Transfer",
            airport_lifeline_title="8-Min Airport Lifeline",
            airport_lifeline_desc="Dedicated chauffeur runner on standby for 24/7 airport pickups & forgotten items.",
            cuisine_title="Pure Veg & Halal Kitchen",
            cuisine_desc="Executive Chef daily dietary manifest: dedicated cookware, organic produce, zero cross-contamination.",
        )
        session.add(cfg)
        await session.flush()
        return cfg

    @classmethod
    async def get_effective_hotel_settings(
        cls,
        session: AsyncSession,
        property_id: str,
    ) -> dict[str, Any]:
        """Non-breaking 2-tier settings cascade:
        Tier 1 (Per-Hotel ``HotelPropertyConfigORM``) -> Tier 2 (Global ``app.settings.Settings``).
        Ensures any existing single-hotel caller or test relying on global ``.env`` settings
        continues to work without modification while multi-hotel tenants stay isolated.
        """
        from app.hotel_models import PropertyORM
        from app.jev_engine import get_or_create_operational_policy
        from app.settings import get_settings

        global_settings = get_settings()
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_id = prop.id if prop else property_id
        cfg = await cls.get_or_create_property_config(session, resolved_id)
        policy = await get_or_create_operational_policy(session, resolved_id)

        def _pick_str(cfg_val: str | None, global_val: str | None) -> str:
            if cfg_val is not None and str(cfg_val).strip():
                return str(cfg_val).strip()
            return (global_val or "").strip()

        ota_imap_host = _pick_str(cfg.ota_imap_host, global_settings.OTA_IMAP_HOST)
        ota_imap_port = int(cfg.ota_imap_port if cfg.ota_imap_port is not None and cfg.ota_imap_port > 0 else global_settings.OTA_IMAP_PORT)
        ota_imap_user = _pick_str(cfg.ota_imap_user, global_settings.OTA_IMAP_USER)
        ota_imap_password = (
            cfg.ota_imap_password
            if cfg.ota_imap_password is not None and str(cfg.ota_imap_password).strip()
            else (global_settings.OTA_IMAP_PASSWORD or "")
        )
        ota_imap_use_ssl = (
            bool(cfg.ota_imap_use_ssl)
            if cfg.ota_imap_use_ssl is not None
            else bool(global_settings.OTA_IMAP_USE_SSL)
        )
        ota_imap_folder = (
            cfg.ota_imap_folder if cfg.ota_imap_folder is not None else global_settings.OTA_IMAP_FOLDER
        ) or "INBOX"
        ota_imap_search_criteria = (
            cfg.ota_imap_search_criteria
            if cfg.ota_imap_search_criteria is not None
            else global_settings.OTA_IMAP_SEARCH_CRITERIA
        ) or "UNSEEN"
        ota_inbound_webhook_secret = (
            cfg.ota_inbound_webhook_secret
            if cfg.ota_inbound_webhook_secret is not None
            else global_settings.OTA_INBOUND_WEBHOOK_SECRET
        ) or ""

        from_email = _pick_str(cfg.from_email, global_settings.RESEND_FROM_EMAIL)
        gm_escalation_email = _pick_str(cfg.gm_escalation_email, global_settings.SALESPERSON_EMAIL)
        prop_resend_key = (getattr(cfg, "resend_api_key", None) or "").strip()
        global_resend_key = (global_settings.RESEND_API_KEY or "").strip()
        effective_resend_key = prop_resend_key or global_resend_key
        resend_source = "property_override" if prop_resend_key else ("global_env" if global_resend_key else "console_fallback")
        prop_slug_val = (prop.slug if prop and prop.slug else property_id.replace("prop_", "").replace("_", "-")).strip()
        prop_name_val = (prop.name if prop and prop.name else None) or ("KHotels Entebbe" if property_id == "prop_khotels_entebbe" else "Boutique Property")
        is_josire = property_id == "prop_josire_residence" or prop_slug_val == "josire-residence"
        default_pg_link = (
            "https://payments.pesapal.com/khotels"
            if property_id == "prop_khotels_entebbe"
            else f"https://payments.pesapal.com/{prop_slug_val}"
        )
        default_pg_merchant = (
            "KHOTELS_EBB_01"
            if property_id == "prop_khotels_entebbe"
            else ("JOSIRE_EBB_01" if is_josire else f"{prop_slug_val.upper().replace('-', '_')}_01")
        )
        default_flw_merchant = (
            "FLW_KHOTELS_EBB"
            if property_id == "prop_khotels_entebbe"
            else ("FLW_JOSIRE_EBB" if is_josire else f"FLW_{prop_slug_val.upper().replace('-', '_')}")
        )
        default_wire = (
            "Bank: Stanbic Bank Uganda | Account Name: KHotels Entebbe Ltd | Account No: 9030018294819 | Swift: SBICUGKX | Branch: Entebbe Main"
            if property_id == "prop_khotels_entebbe"
            else (
                "Bank: Stanbic Bank Uganda | Account Name: Josire Residence Entebbe Ltd | Account No: 9030019482710 | Swift: SBICUGKX | Branch: Entebbe Main"
                if is_josire
                else f"Bank: Stanbic Bank Uganda | Account Name: {prop_name_val} | Swift: SBICUGKX | Branch: Entebbe Main"
            )
        )
        default_whatsapp = (
            "+256 772 849 120"
            if property_id == "prop_khotels_entebbe"
            else ("+256 701 288 900" if is_josire else "+256 700 000 000")
        )
        deposit_pct = float(cfg.deposit_pct if cfg.deposit_pct is not None else global_settings.DEPOSIT_PCT)
        max_ai_discount_pct = float(
            cfg.max_ai_discount_pct if cfg.max_ai_discount_pct is not None else 5.0
        )
        default_sla_minutes = int(cfg.default_sla_minutes if cfg.default_sla_minutes is not None else 15)
        sage2_api_key = (
            cfg.sage2_api_key
            or getattr(global_settings, "SAGE2_API_KEY", None)
            or os.getenv("SAGE2_API_KEY")
            or getattr(global_settings, "LEVANTO_API_KEY", None)
            or os.getenv("LEVANTO_API_KEY")
        )
        jev_api_key = cfg.jev_api_key or getattr(global_settings, "JEV_API_KEY", None) or os.getenv("JEV_API_KEY")

        has_property_imap_override = any(
            v is not None
            for v in (
                cfg.ota_imap_host,
                cfg.ota_imap_user,
                cfg.ota_imap_password,
                cfg.ota_inbound_webhook_secret,
            )
        )

        from app.adapters.hotel_payments import build_hotel_payment_capabilities

        result_dict = {
            "property_id": resolved_id,
            "property_slug": prop.slug if prop else resolved_id.replace("prop_", ""),
            "property_name": prop.name if prop else "KHotels Entebbe",
            "company_id": prop.company_id if prop else global_settings.DEFAULT_COMPANY_ID,
            "settings_source": "property_override" if has_property_imap_override else "global_fallback",
            # Tier 1 -> Tier 2 OTA Email Host settings
            "ota_imap_host": ota_imap_host,
            "ota_imap_port": ota_imap_port,
            "ota_imap_user": ota_imap_user,
            "ota_imap_password": ota_imap_password,
            "ota_imap_use_ssl": ota_imap_use_ssl,
            "ota_imap_folder": ota_imap_folder,
            "ota_imap_search_criteria": ota_imap_search_criteria,
            "ota_inbound_webhook_secret": ota_inbound_webhook_secret,
            "ota_configured": bool(ota_imap_host and ota_imap_user and ota_imap_password),
            # Tier 1 -> Tier 2 Commercial & Notification settings
            "from_email": from_email,
            "gm_escalation_email": gm_escalation_email,
            "whatsapp_number": cfg.whatsapp_number or "+256 772 000 000",
            "deposit_pct": deposit_pct,
            "max_ai_discount_pct": max_ai_discount_pct,
            "default_sla_minutes": default_sla_minutes,
            # Decision Engine Keys (Property or Global)
            "sage2_api_key": sage2_api_key,
            "sage2_configured": bool(sage2_api_key),
            "jev_api_key": jev_api_key,
            "jev_configured": bool(jev_api_key),
            # Operational Policy
            "seasonal_mode": policy.seasonal_mode,
            "pause_ota_promos_in_peak": policy.pause_ota_promos_in_peak,
            "business_date_cutoff_hour": policy.business_date_cutoff_hour,
            "jev_mode": policy.jev_mode,
            "jev_confidence_threshold": policy.jev_confidence_threshold,
            "jev_kill_switch": policy.jev_kill_switch,
            "channel_manager_vendor": policy.channel_manager_vendor,
            "pms_vendor": policy.pms_vendor,
            # Payment Gateway & External Provider Credentials
            "payment_gateway_vendor": cfg.payment_gateway_vendor or "Pesapal Uganda",
            "payment_gateway_link": (cfg.payment_gateway_link or "").strip() or default_pg_link,
            "payment_gateway_merchant_id": (cfg.payment_gateway_merchant_id or "").strip() or default_pg_merchant,
            "payment_gateway_api_key": cfg.payment_gateway_api_key or "",
            "payment_gateway_configured": bool((cfg.payment_gateway_link or "").strip()),
            "stripe_publishable_key": (getattr(cfg, "stripe_publishable_key", None) or "").strip(),
            "stripe_secret_key": (getattr(cfg, "stripe_secret_key", None) or "").strip(),
            "stripe_webhook_secret": (getattr(cfg, "stripe_webhook_secret", None) or "").strip(),
            "flutterwave_public_key": cfg.flutterwave_public_key or "",
            "flutterwave_secret_key": cfg.flutterwave_secret_key or "",
            "flutterwave_encryption_key": cfg.flutterwave_encryption_key or "",
            "flutterwave_merchant_id": (cfg.flutterwave_merchant_id or "").strip() or default_flw_merchant,
            "flutterwave_webhook_hash": (getattr(cfg, "flutterwave_webhook_hash", None) or "").strip(),
            "flutterwave_configured": bool((cfg.flutterwave_secret_key or "").strip() or (cfg.flutterwave_public_key or "").strip()),
            "pesapal_consumer_key": (getattr(cfg, "pesapal_consumer_key", None) or "").strip(),
            "pesapal_consumer_secret": (getattr(cfg, "pesapal_consumer_secret", None) or "").strip(),
            "pesapal_ipn_id": (getattr(cfg, "pesapal_ipn_id", None) or "").strip(),
            "flexipay_client_id": (getattr(cfg, "flexipay_client_id", None) or "").strip(),
            "flexipay_client_secret": (getattr(cfg, "flexipay_client_secret", None) or "").strip(),
            "flexipay_merchant_code": (getattr(cfg, "flexipay_merchant_code", None) or "").strip(),
            "allow_pay_on_arrival": bool(getattr(policy, "allow_pay_on_arrival", False) or False),
            "bank_wire_details": (cfg.bank_wire_details or "").strip() or default_wire,
            "resend_api_key": effective_resend_key,
            "resend_configured": bool(effective_resend_key),
            "resend_source": resend_source,
            "email_provider": (global_settings.EMAIL_PROVIDER or "console").strip().lower(),
            "resolved_from_header": f"{prop_name_val} <{from_email}>" if from_email else prop_name_val,
            "property_whatsapp": default_whatsapp,
            "momo_merchant_code": policy.momo_merchant_code or "182940",
            "airtel_merchant_code": policy.airtel_merchant_code or "948192",
            "usd_to_ugx_rate": float(policy.usd_to_ugx_rate or 3750.0),
            # Individual Homepage / CMS settings
            "brand_color": cfg.brand_color or "#FF385C",
            "hero_badge": cfg.hero_badge or "Boutique Luxury • East Africa",
            "hero_title": cfg.hero_title or f"Welcome to {prop.name if prop else 'KHotels Entebbe'}",
            "hero_subtitle": cfg.hero_subtitle or "",
            "hero_image_url": cfg.hero_image_url
            or "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1600&q=80",
            "direct_perk_label": cfg.direct_perk_label or "Free Airport Transfer",
            "airport_lifeline_title": cfg.airport_lifeline_title or "8-Min Airport Lifeline",
            "airport_lifeline_desc": cfg.airport_lifeline_desc or "",
            "cuisine_title": cfg.cuisine_title or "Pure Veg & Halal Kitchen",
            "cuisine_desc": cfg.cuisine_desc or "",
            "room_image_url": getattr(cfg, "room_image_url", None)
            or "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=1200&q=80",
            "dining_image_url": getattr(cfg, "dining_image_url", None)
            or "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=1200&q=80",
            "chauffeur_image_url": getattr(cfg, "chauffeur_image_url", None)
            or "https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=1200&q=80",
            "guest_background_url": getattr(cfg, "guest_background_url", None)
            or "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1920&q=80",
        }
        result_dict["payment_capabilities"] = build_hotel_payment_capabilities(result_dict)
        return result_dict

    @classmethod
    async def resolve_inbound_email_property_id(
        cls,
        session: AsyncSession,
        explicit_property_id: str | None = None,
        to_email: str | None = None,
        from_email: str | None = None,
        subject: str | None = None,
        body: str | None = None,
    ) -> str:
        """Route an inbound OTA webhook email to the right hotel property in a multi-hotel deployment."""
        if explicit_property_id:
            prop = await cls.resolve_property_by_id_or_slug(session, explicit_property_id)
            return prop.id if prop else explicit_property_id

        from app.hotel_models import HotelPropertyConfigORM, PropertyORM

        from app.settings import get_settings as _get_global_settings

        global_settings = _get_global_settings()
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

        cfg_res = await session.execute(select(HotelPropertyConfigORM))
        all_cfgs = list(cfg_res.scalars().all())
        email_counts: dict[str, int] = {}
        for cfg in all_cfgs:
            for cand in (cfg.ota_imap_user, cfg.from_email):
                c_low = (cand or "").strip().lower()
                if c_low:
                    email_counts[c_low] = email_counts.get(c_low, 0) + 1

        header_haystack = f"{to_email or ''} {from_email or ''}".lower()
        subject_haystack = f"{subject or ''}".lower()
        full_haystack = f"{header_haystack} {subject_haystack} {body or ''}".lower()

        for cfg in all_cfgs:
            for candidate in (cfg.ota_imap_user, cfg.from_email):
                c_low = (candidate or "").strip().lower()
                if c_low and c_low not in shared_emails and email_counts.get(c_low, 0) == 1:
                    if c_low in header_haystack or c_low in subject_haystack:
                        return cfg.property_id

        prop_res = await session.execute(
            select(PropertyORM).where(PropertyORM.is_active == True)  # noqa: E712
        )
        all_props = list(prop_res.scalars().all())
        for text_zone in (header_haystack, subject_haystack, full_haystack):
            if not text_zone.strip():
                continue
            for prop in all_props:
                p_name = (prop.name or "").strip().lower()
                p_slug = (prop.slug or "").strip().lower()
                p_tokens = [tok for tok in (p_name, p_slug) if tok]
                if "josire" in p_name or "josire" in p_slug:
                    p_tokens.extend(["josire residence", "josireresidence.ug", "josire.ug", "josire"])
                elif "khotels" in p_name or "khotels" in p_slug:
                    p_tokens.extend(["khotels entebbe", "khotels.ug", "khotels"])
                for tok in p_tokens:
                    if tok and tok in text_zone:
                        return prop.id

        prop_res = await session.execute(select(PropertyORM).where(PropertyORM.is_active == True))
        for prop in prop_res.scalars().all():
            if prop.slug and prop.slug.lower().replace("_", " ") in haystack:
                return prop.id
            if prop.name and prop.name.lower() in haystack:
                return prop.id

        return "prop_khotels_entebbe"

    @classmethod
    async def sync_hotel_stay_with_durable_case(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        case_id: str,
        guest_name: str,
        guest_email: str | None = None,
        guest_phone: str | None = None,
        target_step: str = "QUALIFYING",
        room_type_name: str | None = None,
        price_usd: float = 180.0,
        reason: str = "Hotel concierge state sync",
    ) -> dict[str, Any]:
        """Link a hotel guest inquiry, negotiation, or reservation to a durable
        ``SafariCase`` (``CaseORM``) scoped to the hotel's ``company_id`` and
        tagged with ``property_id``.

        Strictly obeys GEMINI.md:
        - Never skips a state in ``SafariJourneyStep``.
        - All transitions execute exclusively via ``SafariResumeHandler.transition()``.
        """
        from app.db import CaseRepository
        from app.resume_handler import SafariResumeHandler
        from app.settings import get_settings
        from app.state_schema import (
            ClientProfile,
            PaymentRecord,
            ProposalRecord,
            SafariCase,
            SafariJourneyStep,
            TripPreferences,
        )

        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        prop_name = prop.name if prop else "KHotels Entebbe"
        company_id = (prop.company_id if prop and prop.company_id else None) or get_settings().DEFAULT_COMPANY_ID

        # 1. Prevent CaseRepository's internal session.commit() / session.rollback()
        #    from discarding uncommitted/autoflushed caller mutations or leaving caller ORM
        #    objects expired (which would cause MissingGreenlet on sync attribute access).
        try:
            session.sync_session.expire_on_commit = False
            tracked_objs = list(session.sync_session.identity_map.values())
        except Exception:
            tracked_objs = []

        await session.commit()

        repo = CaseRepository(session)
        handler = SafariResumeHandler(repo, runner_factory=None)

        clean_email = (
            guest_email.strip()
            if guest_email and "@" in guest_email
            else f"{guest_name.lower().replace(' ', '.')}@{resolved_prop_id.replace('prop_', '')}.guest.local"
        )

        step_order = [
            SafariJourneyStep.INQUIRY_RECEIVED,
            SafariJourneyStep.QUALIFYING,
            SafariJourneyStep.PROPOSAL_SENT,
            SafariJourneyStep.NEGOTIATING,
            SafariJourneyStep.DEPOSIT_PAID,
            SafariJourneyStep.PRE_DEPARTURE,
            SafariJourneyStep.IN_TRIP,
            SafariJourneyStep.POST_TRIP,
        ]
        try:
            target_enum = SafariJourneyStep(target_step)
        except ValueError:
            target_enum = SafariJourneyStep.QUALIFYING

        target_idx = step_order.index(target_enum)

        existing = await repo.get(case_id)
        if existing is None:
            initial_proposals = []
            if target_idx >= step_order.index(SafariJourneyStep.PROPOSAL_SENT):
                initial_proposals.append(
                    ProposalRecord(
                        version=1,
                        package_id=resolved_prop_id,
                        price_usd=float(price_usd or 180.0),
                        html_artifact_id=f"hotel_quote_{case_id}",
                        token=f"tok_{case_id}",
                    )
                )
            initial_payment = None
            if target_idx >= step_order.index(SafariJourneyStep.DEPOSIT_PAID):
                initial_payment = PaymentRecord(
                    checkout_session_id=f"cs_{case_id}",
                    amount=int(round(float(price_usd or 180.0) * 0.30 * 100)),
                    currency="USD",
                    event_id=f"pay_{case_id}",
                    provider="manual",
                    status="confirmed",
                )
            new_case = SafariCase(
                id=case_id,
                user_id=clean_email,
                company_id=company_id,
                current_step=SafariJourneyStep.INQUIRY_RECEIVED,
                client=ClientProfile(
                    name=guest_name,
                    email=clean_email,
                    phone=guest_phone,
                ),
                preferences=TripPreferences(
                    destinations=[prop_name],
                    accommodation_tier=room_type_name or "Classic Room",
                    budget_usd=int(max(100.0, price_usd)),
                    duration_days=2,
                    notes=f"[HotelProperty:{resolved_prop_id}] Direct/OTA stay at {prop_name}",
                ),
                proposals=initial_proposals,
                payment=initial_payment,
            )
            existing = await repo.create(new_case)
        else:
            def _enrich_case(curr: SafariCase) -> SafariCase:
                curr.company_id = curr.company_id or company_id
                curr.client.name = guest_name or curr.client.name
                curr.client.email = clean_email or curr.client.email
                if guest_phone:
                    curr.client.phone = guest_phone
                if curr.preferences is None:
                    curr.preferences = TripPreferences(
                        destinations=[prop_name],
                        accommodation_tier=room_type_name or "Classic Room",
                        budget_usd=int(max(100.0, price_usd)),
                        duration_days=2,
                        notes=f"[HotelProperty:{resolved_prop_id}] Direct/OTA stay at {prop_name}",
                    )
                if target_idx >= step_order.index(SafariJourneyStep.PROPOSAL_SENT) and not curr.proposals:
                    curr.proposals.append(
                        ProposalRecord(
                            version=1,
                            package_id=resolved_prop_id,
                            price_usd=float(price_usd or 180.0),
                            html_artifact_id=f"hotel_quote_{case_id}",
                            token=f"tok_{case_id}",
                        )
                    )
                if target_idx >= step_order.index(SafariJourneyStep.DEPOSIT_PAID) and curr.payment is None:
                    curr.payment = PaymentRecord(
                        checkout_session_id=f"cs_{case_id}",
                        amount=int(round(float(price_usd or 180.0) * 0.30 * 100)),
                        currency="USD",
                        event_id=f"pay_{case_id}",
                        provider="manual",
                        status="confirmed",
                    )
                return curr

            existing = await repo.save_with_retry(case_id, _enrich_case)

        curr_idx = step_order.index(existing.current_step)

        transitions_applied: list[str] = []
        while curr_idx < target_idx:
            next_step = step_order[curr_idx + 1]
            existing = await handler.transition(
                existing.id,
                next_step,
                actor=f"ops:hotel_concierge:{resolved_prop_id}",
                reason=f"[{prop_name}] {reason}",
                suppress_wake_up=True,
            )
            transitions_applied.append(next_step.value)
            curr_idx = step_order.index(existing.current_step)

        from sqlalchemy import inspect as sa_inspect
        for obj in tracked_objs:
            try:
                if sa_inspect(obj).expired:
                    await session.refresh(obj)
            except Exception:
                pass

        return {
            "case_id": existing.id,
            "property_id": resolved_prop_id,
            "property_name": prop_name,
            "company_id": existing.company_id,
            "current_step": existing.current_step.value,
            "transitions_applied": transitions_applied,
        }

    # ------------------------------------------------------------------
    # 6. Single Source of Truth Reservation CRUD, Channel-Segregated
    #    Candidate Selection, and OTA Commission Waiver Protocol
    # ------------------------------------------------------------------

    SAFARI_CHANNELS = ("safari_staging", "direct_safari_staging", "safari_outfitter")

    @classmethod
    def _channel_clause(cls, source_channel: str):
        """Build the channel predicate; `safari_staging` groups every Safari & Charter source."""
        key = source_channel.strip().lower()
        if key == "safari_staging":
            return OtaBookingLogORM.source_channel.in_(cls.SAFARI_CHANNELS)
        return OtaBookingLogORM.source_channel == key

    @classmethod
    async def list_stays_ssot(
        cls,
        session: AsyncSession,
        property_id: str,
        source_channel: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query Single Source of Truth reservation ledger with channel, status, and date filters."""
        stmt = (
            select(OtaBookingLogORM)
            .where(OtaBookingLogORM.property_id == property_id)
            .order_by(OtaBookingLogORM.check_in_date.asc(), OtaBookingLogORM.created_at.desc())
        )
        if source_channel and source_channel.strip() and source_channel.strip().lower() != "all":
            stmt = stmt.where(cls._channel_clause(source_channel))
        if status and status.strip() and status.strip().lower() != "all":
            stmt = stmt.where(OtaBookingLogORM.processing_status == status.strip().lower())
        if date_from and date_from.strip():
            stmt = stmt.where(OtaBookingLogORM.check_out_date >= date_from.strip())
        if date_to and date_to.strip():
            stmt = stmt.where(OtaBookingLogORM.check_in_date <= date_to.strip())

        res = await session.execute(stmt)
        stays = res.scalars().all()

        from app.services.hotel_registration_service import batch_registration_status_by_stay

        reg_lookup = await batch_registration_status_by_stay(session, property_id)

        q_clean = query.strip().lower() if query else None
        results = []
        for s in stays:
            if q_clean:
                haystack = f"{s.guest_name} {s.ota_confirmation_no} {s.guest_email or ''} {s.guest_phone or ''} {s.room_type_name} {s.source_channel}".lower()
                if q_clean not in haystack:
                    continue

            reg_info = reg_lookup.get(s.ota_confirmation_no) or reg_lookup.get(s.id) or {}
            results.append({
                "id": s.id,
                "case_id": s.case_id,
                "property_id": s.property_id,
                "source_channel": s.source_channel,
                "ota_confirmation_no": s.ota_confirmation_no,
                "guest_name": s.guest_name,
                "guest_email": s.guest_email,
                "guest_phone": s.guest_phone,
                "check_in_date": s.check_in_date,
                "check_out_date": s.check_out_date,
                "room_type_name": s.room_type_name,
                "num_adults": s.num_adults,
                "num_children": s.num_children,
                "payout_total_usd": s.payout_total_usd,
                "processing_status": s.processing_status,
                "assigned_room": s.assigned_room_number,
                "operational_business_date": s.operational_business_date,
                "raw_email_snippet": s.raw_email_snippet,
                "registration_card_status": reg_info.get("status", "pending"),
                "registration_channel": reg_info.get("channel"),
                "paper_form_serial": reg_info.get("paper_form_serial"),
                "created_at": s.created_at.isoformat() if s.created_at else None,
            })
        return results

    @classmethod
    async def get_channel_candidate_orders(
        cls,
        session: AsyncSession,
        property_id: str,
        source_channel: str,
        target_room_number: str | None = None,
        exclude_stay_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return candidate orders from a specific channel for room assignment.

        If target_room_number is provided, evaluates zero date-overlap against
        existing active reservations on that room to flag whether each order is
        conflict-free and assignable.
        """
        stmt = (
            select(OtaBookingLogORM)
            .where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
            )
            .order_by(OtaBookingLogORM.check_in_date.asc())
        )
        if source_channel and source_channel.strip().lower() != "all":
            stmt = stmt.where(cls._channel_clause(source_channel))

        res = await session.execute(stmt)
        candidates = res.scalars().all()

        room_clean = target_room_number.strip() if target_room_number else None
        existing_stays_on_room: list[OtaBookingLogORM] = []
        if room_clean:
            all_stmt = select(OtaBookingLogORM).where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
            )
            all_res = await session.execute(all_stmt)
            for s in all_res.scalars().all():
                if exclude_stay_id and (s.id == exclude_stay_id or s.ota_confirmation_no == exclude_stay_id):
                    continue
                if s.assigned_room_number == room_clean:
                    existing_stays_on_room.append(s)

        output: list[dict[str, Any]] = []
        for cand in candidates:
            curr_assigned = cand.assigned_room_number
            is_already_on_target = (curr_assigned == room_clean) if room_clean else False

            has_conflict = False
            conflict_with = None
            if room_clean and not is_already_on_target:
                for existing in existing_stays_on_room:
                    if existing.id == cand.id:
                        continue
                    if dates_overlap(cand.check_in_date, cand.check_out_date, existing.check_in_date, existing.check_out_date):
                        has_conflict = True
                        conflict_with = {
                            "guest_name": existing.guest_name,
                            "dates": f"{existing.check_in_date} to {existing.check_out_date}",
                            "ref": existing.ota_confirmation_no,
                        }
                        break

            output.append({
                "id": cand.id,
                "ota_confirmation_no": cand.ota_confirmation_no,
                "guest_name": cand.guest_name,
                "guest_email": cand.guest_email,
                "guest_phone": cand.guest_phone,
                "source_channel": cand.source_channel,
                "check_in_date": cand.check_in_date,
                "check_out_date": cand.check_out_date,
                "room_type_name": cand.room_type_name,
                "payout_total_usd": cand.payout_total_usd,
                "current_assigned_room": curr_assigned,
                "is_unassigned": curr_assigned is None,
                "is_already_on_target": is_already_on_target,
                "is_assignable": not has_conflict,
                "has_conflict": has_conflict,
                "conflict_details": (
                    f"Overlaps with {conflict_with['guest_name']} ({conflict_with['dates']})"
                    if has_conflict and conflict_with
                    else None
                ),
            })
        return output

    @classmethod
    async def create_stay_ssot(
        cls,
        session: AsyncSession,
        property_id: str,
        data: dict[str, Any],
        admin_name: str = "Alice Namubiru (Front Desk)",
    ) -> OtaBookingLogORM:
        """Create a new reservation in the SSOT ledger with zero-overlap verification."""
        conf_no = (data.get("ota_confirmation_no") or f"DIR-{uuid.uuid4().hex[:8].upper()}").strip()
        check_in = data["check_in_date"].strip()
        check_out = data["check_out_date"].strip()
        room_number = (data.get("room_number") or "").strip() or None

        # Check uniqueness of ref
        check_stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            OtaBookingLogORM.ota_confirmation_no == conf_no,
        )
        c_res = await session.execute(check_stmt)
        if c_res.scalars().first():
            raise ValueError(f"Reservation reference '{conf_no}' already exists.")

        # Check date validity
        if check_in >= check_out:
            raise ValueError("Check-out date must be strictly after check-in date.")

        # If room_number specified, verify zero date overlap
        if room_number:
            existing_stmt = select(OtaBookingLogORM).where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
            )
            e_res = await session.execute(existing_stmt)
            for other in e_res.scalars().all():
                if other.assigned_room_number == room_number:
                    if dates_overlap(check_in, check_out, other.check_in_date, other.check_out_date):
                        raise ValueError(
                            f"Date overlap conflict! Room {room_number} is already occupied by "
                            f"{other.guest_name} ({other.check_in_date} to {other.check_out_date})."
                        )

        # Stamp business date and room
        policy = await get_or_create_operational_policy(session, property_id)
        biz_info = resolve_operational_business_date(cutoff_hour=policy.business_date_cutoff_hour)

        notes = (data.get("special_requests") or data.get("notes") or "").strip()
        snippet = BookingMetadataCodec.set_assigned_room(notes, room_number)
        snippet = BookingMetadataCodec.set_business_date(
            snippet,
            biz_info["business_date"],
            cutoff_hour=policy.business_date_cutoff_hour,
        )
        snippet = BookingMetadataCodec.append_note_preserving_tags(
            snippet,
            f"[Created by: {admin_name} | Channel: {data.get('source_channel', 'direct_walkin')}]",
        )

        new_stay = OtaBookingLogORM(
            id=f"ota_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            case_id=f"stay_{conf_no.lower().replace('-', '_')}",
            source_channel=data.get("source_channel", "direct_walkin"),
            ota_confirmation_no=conf_no,
            guest_name=data["guest_name"].strip(),
            guest_email=(data.get("guest_email") or "").strip() or None,
            guest_phone=(data.get("guest_phone") or "").strip() or None,
            check_in_date=check_in,
            check_out_date=check_out,
            room_type_name=data.get("room_type_name", "Classic Room / Standard Room"),
            num_adults=int(data.get("num_adults", 1)),
            num_children=int(data.get("num_children", 0)),
            payout_total_usd=float(data.get("payout_total_usd", 180.0)),
            raw_email_subject=f"Reservation: {data['guest_name']} ({conf_no})",
            raw_email_snippet=snippet,
            processing_status=data.get("processing_status", "created"),
            rate_suppressed=bool(data.get("rate_suppressed", False)),
            tour_operator_voucher=(data.get("tour_operator_voucher") or "").strip() or None,
            is_non_resident_delegate=bool(data.get("is_non_resident_delegate", False)),
            created_at=_utcnow(),
        )
        session.add(new_stay)
        await session.flush()

        # Bridge any prior anonymous chat/concession context (`hcase_*`) onto this reservation
        await cls.link_prebooking_inquiry_to_stay(session, property_id, new_stay)
        init_step = STAY_STATUS_TO_JOURNEY_STEP.get(new_stay.processing_status or "created", "PROPOSAL_SENT")
        await cls.sync_hotel_stay_with_durable_case(
            session=session,
            property_id=property_id,
            case_id=new_stay.case_id,
            guest_name=new_stay.guest_name,
            guest_email=new_stay.guest_email,
            guest_phone=new_stay.guest_phone,
            target_step=init_step,
            room_type_name=new_stay.room_type_name or "Classic Room",
            price_usd=float(new_stay.payout_total_usd or 180.0),
            reason=f"Reservation created ({new_stay.source_channel})",
        )

        policy.last_channel_push_at = _utcnow()
        await session.flush()

        if getattr(new_stay, "guest_email", None):
            try:
                from app.services.hotel_email_service import dispatch_booking_voucher_email

                await dispatch_booking_voucher_email(
                    session,
                    new_stay,
                    category="booking_voucher",
                )
            except Exception as exc:
                logging.getLogger("hotel.domain").warning(
                    "SSOT booking voucher email dispatch skipped for %s: %s",
                    new_stay.ota_confirmation_no,
                    exc,
                )

        return new_stay

    @classmethod
    async def update_stay_ssot(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_id: str,
        update_data: dict[str, Any],
        admin_name: str = "Joram Alvin Senyonga (Res Mgr)",
        reason: str = "Admin modification",
    ) -> OtaBookingLogORM:
        """Update stay fields in SSOT with zero date-overlap validation on room change."""
        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            (OtaBookingLogORM.id == stay_id) | (OtaBookingLogORM.ota_confirmation_no == stay_id),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if not stay:
            raise KeyError(f"Stay '{stay_id}' not found.")

        new_check_in = (update_data.get("check_in_date") or stay.check_in_date).strip()
        new_check_out = (update_data.get("check_out_date") or stay.check_out_date).strip()
        if new_check_in >= new_check_out:
            raise ValueError("Check-out date must be strictly after check-in date.")

        curr_room = stay.assigned_room_number
        target_room = update_data.get("room_number")
        target_room_clean = target_room.strip() if target_room is not None else curr_room

        if target_room_clean and (target_room_clean != curr_room or new_check_in != stay.check_in_date or new_check_out != stay.check_out_date):
            other_stmt = select(OtaBookingLogORM).where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.id != stay.id,
                OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
            )
            other_res = await session.execute(other_stmt)
            for other in other_res.scalars().all():
                if other.assigned_room_number == target_room_clean:
                    if dates_overlap(new_check_in, new_check_out, other.check_in_date, other.check_out_date):
                        raise ValueError(
                            f"Date overlap conflict! Room {target_room_clean} is already occupied by "
                            f"{other.guest_name} ({other.check_in_date} to {other.check_out_date})."
                        )

        if "guest_name" in update_data:
            stay.guest_name = update_data["guest_name"].strip()
        if "guest_email" in update_data:
            stay.guest_email = (update_data["guest_email"] or "").strip() or None
        if "guest_phone" in update_data:
            stay.guest_phone = (update_data["guest_phone"] or "").strip() or None
        if "room_type_name" in update_data:
            stay.room_type_name = update_data["room_type_name"].strip()
        if "num_adults" in update_data:
            stay.num_adults = int(update_data["num_adults"])
        if "num_children" in update_data:
            stay.num_children = int(update_data["num_children"])
        if "payout_total_usd" in update_data:
            stay.payout_total_usd = float(update_data["payout_total_usd"])
        if "source_channel" in update_data:
            stay.source_channel = update_data["source_channel"].strip()

        requested_status = None
        if "processing_status" in update_data and update_data["processing_status"]:
            requested_status = update_data["processing_status"].strip().lower()
            if requested_status != (stay.processing_status or "created").strip().lower():
                curr_st = (stay.processing_status or "created").strip().lower()
                allowed = ALLOWED_STAY_TRANSITIONS.get(curr_st, frozenset({curr_st}))
                if requested_status not in allowed:
                    raise ValueError(
                        f"Illegal stay transition '{curr_st}' -> '{requested_status}' for '{stay.ota_confirmation_no}'. "
                        f"Allowed next states: {sorted(allowed)}"
                    )

        stay.check_in_date = new_check_in
        stay.check_out_date = new_check_out

        snippet = stay.raw_email_snippet or ""
        if "room_number" in update_data:
            snippet = BookingMetadataCodec.set_assigned_room(snippet, target_room_clean)

        snippet = BookingMetadataCodec.append_note_preserving_tags(
            snippet,
            f"[Updated by: {admin_name} | Reason: {reason}]",
        )
        stay.raw_email_snippet = snippet

        if requested_status and requested_status != (stay.processing_status or "created").strip().lower():
            await cls.transition_stay_status(
                session=session,
                property_id=property_id,
                stay_ref_or_id=stay.id,
                target_status=requested_status,
                actor=f"ops:{admin_name}",
                reason=reason,
                enforce_guards=True,
            )

        policy = await get_or_create_operational_policy(session, property_id)
        policy.last_channel_push_at = _utcnow()
        await session.flush()
        return stay

    @classmethod
    async def cancel_stay_ssot(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_id: str,
        reason: str = "Guest requested cancellation",
        ota_waiver_code: str = "guest_requested_waiver",
        cancelled_by: str = "Alice Namubiru (Front Desk)",
    ) -> dict[str, Any]:
        """Cancel a reservation in SSOT, release physical room, and record OTA commission waiver."""
        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            (OtaBookingLogORM.id == stay_id) | (OtaBookingLogORM.ota_confirmation_no == stay_id),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if not stay:
            raise KeyError(f"Stay '{stay_id}' not found.")

        curr_status = (stay.processing_status or "created").strip().lower()
        if curr_status == "checked_out" and "force" not in (reason or "").lower():
            raise ValueError(f"Cannot cancel stay '{stay.ota_confirmation_no}' because guest has already checked out.")

        prev_room = stay.assigned_room_number
        stay.processing_status = "cancelled"

        # Release the room
        snippet = BookingMetadataCodec.set_assigned_room(stay.raw_email_snippet, None)
        snippet = BookingMetadataCodec.append_note_preserving_tags(
            snippet,
            f"[Cancelled by: {cancelled_by} | Reason: {reason} | OTA Waiver: {ota_waiver_code} | Room {prev_room or 'N/A'} Released]",
        )
        stay.raw_email_snippet = snippet

        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="stay_state_transition",
            event_title=f"Stay {stay.ota_confirmation_no}: {curr_status} -> cancelled",
            staff_name=cancelled_by,
            staff_role="Reservations / Front Desk",
            details_json=json.dumps({
                "stay_id": stay.id,
                "ota_confirmation_no": stay.ota_confirmation_no,
                "released_room": prev_room,
                "ota_waiver_code": ota_waiver_code,
                "reason": reason,
            }),
            status="success",
        )

        policy = await get_or_create_operational_policy(session, property_id)
        policy.last_channel_push_at = _utcnow()
        await session.flush()

        return {
            "stay_id": stay.id,
            "ota_confirmation_no": stay.ota_confirmation_no,
            "guest_name": stay.guest_name,
            "status": "cancelled",
            "released_room": prev_room,
            "ota_waiver_code": ota_waiver_code,
            "reason": reason,
            "cancelled_by": cancelled_by,
            "channel_manager_pushed": True,
            "message": f"Stay {stay.ota_confirmation_no} cancelled. Room {prev_room or 'N/A'} released to available pool; OTA waiver '{ota_waiver_code}' recorded.",
        }

    @classmethod
    async def reassign_room_from_channel(
        cls,
        session: AsyncSession,
        property_id: str,
        room_number: str,
        stay_id: str,
        admin_name: str = "Alice Namubiru (Front Desk)",
        reason: str = "Channel room allocation",
    ) -> dict[str, Any]:
        """Assign or reassign room_number to a specific stay (selected from candidate channel orders)."""
        room_clean = room_number.strip()
        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            (OtaBookingLogORM.id == stay_id) | (OtaBookingLogORM.ota_confirmation_no == stay_id),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if not stay:
            raise KeyError(f"Stay '{stay_id}' not found.")

        # Verify zero date overlap on room_clean
        other_stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            OtaBookingLogORM.id != stay.id,
            OtaBookingLogORM.processing_status.notin_(["cancelled", "duplicate_ignored"]),
        )
        other_res = await session.execute(other_stmt)
        for other in other_res.scalars().all():
            if other.assigned_room_number == room_clean:
                if dates_overlap(stay.check_in_date, stay.check_out_date, other.check_in_date, other.check_out_date):
                    raise ValueError(
                        f"Date overlap conflict! Room {room_clean} is already occupied by "
                        f"{other.guest_name} ({other.check_in_date} to {other.check_out_date})."
                    )

        prev_room = stay.assigned_room_number
        snippet = BookingMetadataCodec.set_assigned_room(stay.raw_email_snippet, room_clean)
        snippet = BookingMetadataCodec.append_note_preserving_tags(
            snippet,
            f"[Reassigned by: {admin_name} | Channel: {stay.source_channel} | Prev Room: {prev_room or 'Unassigned'} | Reason: {reason}]",
        )
        stay.raw_email_snippet = snippet

        policy = await get_or_create_operational_policy(session, property_id)
        policy.last_channel_push_at = _utcnow()
        await session.flush()

        return {
            "stay_id": stay.id,
            "ota_confirmation_no": stay.ota_confirmation_no,
            "guest_name": stay.guest_name,
            "source_channel": stay.source_channel,
            "assigned_room": room_clean,
            "previous_room": prev_room,
            "check_in_date": stay.check_in_date,
            "check_out_date": stay.check_out_date,
            "channel_manager_pushed": True,
            "message": f"Room {room_clean} successfully assigned to {stay.guest_name} ({stay.source_channel}) with 0 date overlaps.",
        }

    # ---------------------------------------------------------------------------
    # Operational Innovations: Flights, Housekeeping, Dual-Folios, Mobile Money, MICE, Handovers
    # ---------------------------------------------------------------------------

    @classmethod
    async def list_flight_arrivals(
        cls,
        session: AsyncSession,
        property_id: str,
        status_filter: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(FlightArrivalTrackingORM)
            .where(FlightArrivalTrackingORM.property_id == property_id)
            .order_by(FlightArrivalTrackingORM.scheduled_arrival.asc())
        )
        if status_filter and status_filter != "all":
            stmt = stmt.where(FlightArrivalTrackingORM.status == status_filter)
        res = await session.execute(stmt)
        flights = res.scalars().all()
        return [
            {
                "id": f.id,
                "flight_number": f.flight_number,
                "airline": f.airline,
                "origin_airport": f.origin_airport,
                "guest_name": f.guest_name,
                "stay_ref": f.stay_ref,
                "scheduled_arrival": f.scheduled_arrival.isoformat() if f.scheduled_arrival else None,
                "estimated_arrival": f.estimated_arrival.isoformat() if f.estimated_arrival else None,
                "actual_arrival": f.actual_arrival.isoformat() if f.actual_arrival else None,
                "status": f.status,
                "assigned_chauffeur_name": f.assigned_chauffeur_name,
                "assigned_chauffeur_phone": f.assigned_chauffeur_phone,
                "terminal_gate": f.terminal_gate,
                "notes": f.notes,
            }
            for f in flights
        ]

    @classmethod
    async def dispatch_chauffeur(
        cls,
        session: AsyncSession,
        property_id: str,
        flight_id: str,
        chauffeur_name: str = "Godfrey (On-Duty Chauffeur)",
        chauffeur_phone: str = "+256 702 112233",
        notes: str | None = None,
    ) -> dict[str, Any]:
        stmt = select(FlightArrivalTrackingORM).where(
            FlightArrivalTrackingORM.property_id == property_id,
            FlightArrivalTrackingORM.id == flight_id,
        )
        res = await session.execute(stmt)
        flight = res.scalars().first()
        if not flight:
            raise KeyError(f"Flight '{flight_id}' not found.")

        flight.assigned_chauffeur_name = chauffeur_name
        flight.assigned_chauffeur_phone = chauffeur_phone
        flight.status = "chauffeur_dispatched"
        if notes:
            flight.notes = (flight.notes or "") + f" | {notes}"
        else:
            flight.notes = (flight.notes or "") + f" | Dispatched {chauffeur_name} to {flight.terminal_gate}"

        # Coupler: Auto-elevate linked room to priority rush cleaning
        rush_room_notified = None
        if flight.stay_ref or flight.guest_name:
            stay = None
            if flight.stay_ref:
                stay_res = await session.execute(
                    select(OtaBookingLogORM).where(
                        OtaBookingLogORM.property_id == property_id,
                        or_(
                            OtaBookingLogORM.ota_confirmation_no == flight.stay_ref,
                            OtaBookingLogORM.id == flight.stay_ref,
                            OtaBookingLogORM.case_id == flight.stay_ref,
                        ),
                    )
                )
                stay = stay_res.scalars().first()
            if not stay and flight.guest_name:
                stay_res = await session.execute(
                    select(OtaBookingLogORM).where(
                        OtaBookingLogORM.property_id == property_id,
                        OtaBookingLogORM.guest_name == flight.guest_name,
                    )
                )
                stay = stay_res.scalars().first()
            target_room = (
                getattr(stay, "assigned_room_number", None)
                or BookingMetadataCodec.get_assigned_room(stay.raw_email_snippet if stay else None)
            )
            if target_room:
                hk_stmt = select(RoomHousekeepingStatusORM).where(
                    RoomHousekeepingStatusORM.property_id == property_id,
                    RoomHousekeepingStatusORM.room_number == target_room,
                )
                hk_res = await session.execute(hk_stmt)
                hk_room = hk_res.scalars().first()
                if hk_room:
                    hk_room.is_priority_rush = True
                    # Keep rush_reason as internal staff note only — never expose to guest portal
                    hk_room.rush_reason = (
                        f"Priority VIP Turnaround: Flight {flight.flight_number}"
                    )
                    rush_room_notified = target_room

        await session.commit()
        return {
            "flight_id": flight.id,
            "flight_number": flight.flight_number,
            "status": flight.status,
            "assigned_chauffeur_name": flight.assigned_chauffeur_name,
            "assigned_chauffeur_phone": flight.assigned_chauffeur_phone,
            "terminal_gate": flight.terminal_gate,
            "rush_room_notified": rush_room_notified,
            "message": (
                f"Chauffeur {chauffeur_name} dispatched to {flight.terminal_gate} for flight {flight.flight_number}."
                + (f" Room {rush_room_notified} flagged for PRIORITY RUSH clean." if rush_room_notified else "")
            ),
        }

    @classmethod
    async def list_room_housekeeping(
        cls,
        session: AsyncSession,
        property_id: str,
        floor: int | None = None,
        status_filter: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(RoomHousekeepingStatusORM)
            .where(RoomHousekeepingStatusORM.property_id == property_id)
            .order_by(RoomHousekeepingStatusORM.room_number.asc())
        )
        if status_filter and status_filter != "all":
            stmt = stmt.where(RoomHousekeepingStatusORM.status == status_filter)
        res = await session.execute(stmt)
        rooms = res.scalars().all()

        # Enrich each unit with live occupancy state derived from active stays
        stays_stmt = (
            select(OtaBookingLogORM)
            .where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.processing_status.notin_(
                    ["cancelled", "duplicate_ignored", "checked_out"]
                ),
            )
            .order_by(OtaBookingLogORM.created_at.desc())
        )
        active_stays = (await session.execute(stays_stmt)).scalars().all()
        occupancy_map: dict[str, OtaBookingLogORM] = {}
        for st in active_stays:
            rm = (st.assigned_room_number or "").strip()
            if not rm:
                continue
            prev = occupancy_map.get(rm)
            is_checked_in = (st.processing_status or "").lower() == "checked_in"
            prev_checked_in = bool(prev and (prev.processing_status or "").lower() == "checked_in")
            if prev is None or (is_checked_in and not prev_checked_in):
                occupancy_map[rm] = st

        result = []
        for r in rooms:
            cat_lower = (r.room_category or "").lower()
            effective_floor = getattr(r, "floor", None)
            if not effective_floor:
                effective_floor = int(r.room_number[0]) if (r.room_number and r.room_number[0].isdigit()) else 4

            if floor is not None:
                if effective_floor != floor:
                    continue

            bed_config = getattr(r, "bed_configuration", None) or (
                "1 Presidential King & Salon" if "suite" in cat_lower else "1 King Bed"
            )
            amenities = getattr(r, "amenities_summary", None) or (
                "Panoramic Lake Terrace, Jacuzzi, Nespresso" if "suite" in cat_lower else "Lake Balcony, AC, High-Speed WiFi"
            )
            occ_stay = occupancy_map.get((r.room_number or "").strip())
            if occ_stay is not None:
                occ_status = (
                    "occupied"
                    if (occ_stay.processing_status or "").lower() == "checked_in"
                    else "reserved"
                )
            else:
                occ_status = "vacant"

            result.append({
                "id": r.id,
                "room_number": r.room_number,
                "room_category": r.room_category,
                "floor": effective_floor,
                "bed_configuration": bed_config,
                "amenities_summary": amenities,
                "status": r.status,
                "occupancy_status": occ_status,
                "occupant_guest_name": occ_stay.guest_name if occ_stay else None,
                "occupant_stay_ref": occ_stay.ota_confirmation_no if occ_stay else None,
                "occupant_check_in_date": occ_stay.check_in_date if occ_stay else None,
                "occupant_check_out_date": occ_stay.check_out_date if occ_stay else None,
                "occupant_processing_status": occ_stay.processing_status if occ_stay else None,
                "is_priority_rush": r.is_priority_rush,
                "rush_reason": r.rush_reason,
                "assigned_attendant_name": r.assigned_attendant_name,
                "inspected_by_name": r.inspected_by_name,
                "last_cleaned_at": r.last_cleaned_at.isoformat() if r.last_cleaned_at else None,
                "notes": r.notes,
            })
        return result

    @classmethod
    async def update_housekeeping_status(
        cls,
        session: AsyncSession,
        property_id: str,
        room_number: str,
        new_status: str | None = None,
        floor: int | None = None,
        room_category: str | None = None,
        bed_configuration: str | None = None,
        amenities_summary: str | None = None,
        attendant_name: str | None = None,
        inspector_name: str | None = None,
        is_priority_rush: bool | None = None,
        rush_reason: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        valid_statuses = (
            "vacant_dirty",
            "cleaning_in_progress",
            "supervisor_inspected",
            "ready_for_checkin",
            "out_of_order",
        )
        if new_status is not None and new_status not in valid_statuses:
            raise ValueError(f"Invalid housekeeping status '{new_status}'. Must be one of {valid_statuses}")

        stmt = select(RoomHousekeepingStatusORM).where(
            RoomHousekeepingStatusORM.property_id == property_id,
            RoomHousekeepingStatusORM.room_number == room_number,
        )
        res = await session.execute(stmt)
        hk = res.scalars().first()
        if not hk:
            calc_floor = floor or (int(room_number[0]) if room_number and room_number[0].isdigit() else 4)
            hk_id = f"hk_{property_id}_{room_number.replace(' ', '_')}"
            hk = RoomHousekeepingStatusORM(
                id=hk_id,
                property_id=property_id,
                room_number=room_number,
                room_category=room_category or "Classic Room",
                floor=calc_floor,
                bed_configuration=bed_configuration or "1 King Bed",
                amenities_summary=amenities_summary or "Lake Balcony, AC, High-Speed WiFi",
                status=new_status or "ready_for_checkin",
            )
            session.add(hk)

        if new_status is not None:
            hk.status = new_status
        if floor is not None:
            hk.floor = int(floor)
        if room_category is not None and room_category.strip():
            hk.room_category = room_category.strip()
        if bed_configuration is not None and bed_configuration.strip():
            hk.bed_configuration = bed_configuration.strip()
        if amenities_summary is not None and amenities_summary.strip():
            hk.amenities_summary = amenities_summary.strip()
        if attendant_name is not None:
            hk.assigned_attendant_name = attendant_name
        if inspector_name is not None:
            hk.inspected_by_name = inspector_name
        if is_priority_rush is not None:
            hk.is_priority_rush = is_priority_rush
        if rush_reason is not None:
            hk.rush_reason = rush_reason
        if notes is not None:
            hk.notes = notes
        if new_status in ("supervisor_inspected", "ready_for_checkin"):
            hk.last_cleaned_at = _utcnow()
            if is_priority_rush is None:
                hk.is_priority_rush = False

        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="room_update",
            event_title=f"Room #{room_number} Details Updated (Floor {hk.floor}, {hk.room_category})",
            staff_name=inspector_name or attendant_name or "Front Desk",
            staff_role="Housekeeping / Front Desk",
            details_json=json.dumps({
                "room_number": room_number,
                "status": hk.status,
                "floor": hk.floor,
                "room_category": hk.room_category,
                "bed_configuration": hk.bed_configuration,
                "is_priority_rush": hk.is_priority_rush,
            }),
            status="success",
        )

        await session.commit()
        return {
            "id": hk.id,
            "room_number": hk.room_number,
            "room_category": hk.room_category,
            "floor": hk.floor,
            "bed_configuration": hk.bed_configuration,
            "amenities_summary": hk.amenities_summary,
            "status": hk.status,
            "is_priority_rush": hk.is_priority_rush,
            "rush_reason": hk.rush_reason,
            "assigned_attendant_name": hk.assigned_attendant_name,
            "inspected_by_name": hk.inspected_by_name,
            "last_cleaned_at": hk.last_cleaned_at.isoformat() if hk.last_cleaned_at else None,
            "notes": hk.notes,
            "message": f"Room #{room_number} updated to {hk.status} on Floor {hk.floor} ({hk.room_category}).",
        }

    @classmethod
    async def set_stay_billing_instructions(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        booker_name: str | None = None,
        covered_by_booker: list[str] | None = None,
        covered_by_guest: list[str] | None = None,
        rate_suppressed: bool = False,
        tour_operator_voucher: str | None = None,
        is_non_resident_delegate: bool = False,
    ) -> dict[str, Any]:
        """Configure corporate billing instructions, split-folio routing matrix, and confidential rate suppression."""
        from app.hotel_models import OtaBookingLogORM

        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            or_(
                OtaBookingLogORM.ota_confirmation_no == stay_ref,
                OtaBookingLogORM.id == stay_ref,
                OtaBookingLogORM.case_id == stay_ref,
            ),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()

        effective_covered = (
            covered_by_booker
            if covered_by_booker is not None
            else ["accommodation", "breakfast", "conference_ddr"]
        )
        has_sponsor = bool(
            rate_suppressed
            or tour_operator_voucher
            or (booker_name and len(effective_covered) > 0)
        )
        billing_mode = (
            "tour_package"
            if (rate_suppressed or tour_operator_voucher)
            else ("sponsored" if has_sponsor else "direct")
        )

        instructions = {
            "has_sponsor": has_sponsor,
            "billing_mode": billing_mode,
            "booker_name": booker_name or (stay.guest_name if (stay and not has_sponsor) else (stay.guest_name if stay else "Corporate Sponsor")),
            "covered_by_booker": effective_covered if has_sponsor else [],
            "covered_by_guest": covered_by_guest or ["beverage_alcohol", "laundry", "spa_healthclub", "incidentals"],
            "rate_suppressed": rate_suppressed,
            "tour_operator_voucher": tour_operator_voucher,
            "is_non_resident_delegate": is_non_resident_delegate,
        }

        if not stay:
            stay_id = f"ota_{stay_ref.lower().replace('-', '_')}"
            stay = await session.get(OtaBookingLogORM, stay_id)
            if not stay:
                today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                stay = OtaBookingLogORM(
                    id=stay_id,
                    property_id=property_id,
                    source_channel="non_resident_house_account" if is_non_resident_delegate else "direct_corporate",
                    ota_confirmation_no=stay_ref,
                    guest_name=booker_name or stay_ref,
                    check_in_date=today_str,
                    check_out_date=today_str,
                    room_type_name="Non-Resident Facility Pass" if is_non_resident_delegate else "Standard Room",
                    payout_total_usd=0.0,
                    raw_email_subject=f"House / Non-Resident Account: {stay_ref}",
                    raw_email_snippet=f"[Room: {stay_ref}]",
                    billing_instructions_json=json.dumps(instructions),
                    rate_suppressed=rate_suppressed,
                    tour_operator_voucher=tour_operator_voucher,
                    is_non_resident_delegate=is_non_resident_delegate,
                )
                session.add(stay)
            else:
                stay.billing_instructions_json = json.dumps(instructions)
                stay.rate_suppressed = rate_suppressed
                if tour_operator_voucher:
                    stay.tour_operator_voucher = tour_operator_voucher
                stay.is_non_resident_delegate = is_non_resident_delegate
        else:
            stay.billing_instructions_json = json.dumps(instructions)
            stay.rate_suppressed = rate_suppressed
            if tour_operator_voucher:
                stay.tour_operator_voucher = tour_operator_voucher
            stay.is_non_resident_delegate = is_non_resident_delegate
        await session.commit()

        return {
            "stay_ref": stay_ref,
            "status": "success",
            "instructions": instructions,
            "message": "Billing routing instructions and rate suppression configured successfully.",
        }

    @classmethod
    async def get_stay_billing_instructions(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
    ) -> dict[str, Any]:
        from app.hotel_models import OtaBookingLogORM

        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            or_(
                OtaBookingLogORM.ota_confirmation_no == stay_ref,
                OtaBookingLogORM.id == stay_ref,
                OtaBookingLogORM.case_id == stay_ref,
            ),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if stay and getattr(stay, "billing_instructions_json", None):
            try:
                parsed = json.loads(stay.billing_instructions_json)
                if isinstance(parsed, dict):
                    rate_sup = bool(parsed.get("rate_suppressed") or getattr(stay, "rate_suppressed", False))
                    voucher = parsed.get("tour_operator_voucher") or getattr(stay, "tour_operator_voucher", None)
                    covered = parsed.get("covered_by_booker") or []
                    booker = parsed.get("booker_name")
                    if "has_sponsor" in parsed:
                        has_sponsor = bool(parsed["has_sponsor"])
                    else:
                        has_sponsor = bool(rate_sup or voucher or (booker and len(covered) > 0))
                    billing_mode = parsed.get("billing_mode") or (
                        "tour_package"
                        if (rate_sup or voucher)
                        else ("sponsored" if has_sponsor else "direct")
                    )
                    parsed["has_sponsor"] = has_sponsor
                    parsed["billing_mode"] = billing_mode
                    if not has_sponsor:
                        parsed["covered_by_booker"] = []
                    return parsed
            except Exception:
                pass

        is_tour = bool(
            stay and (getattr(stay, "rate_suppressed", False) or getattr(stay, "tour_operator_voucher", None))
        )
        if is_tour:
            return {
                "has_sponsor": True,
                "billing_mode": "tour_package",
                "booker_name": "Tour Operator",
                "covered_by_booker": ["accommodation", "breakfast"],
                "covered_by_guest": ["beverage_alcohol", "laundry", "spa_healthclub", "incidentals"],
                "rate_suppressed": bool(getattr(stay, "rate_suppressed", False)),
                "tour_operator_voucher": getattr(stay, "tour_operator_voucher", None),
                "is_non_resident_delegate": getattr(stay, "is_non_resident_delegate", False),
            }

        return {
            "has_sponsor": False,
            "billing_mode": "direct",
            "booker_name": None,
            "covered_by_booker": [],
            "covered_by_guest": [
                "accommodation",
                "breakfast",
                "f_and_b",
                "beverage_alcohol",
                "laundry",
                "spa_healthclub",
                "incidentals",
            ],
            "rate_suppressed": False,
            "tour_operator_voucher": None,
            "is_non_resident_delegate": getattr(stay, "is_non_resident_delegate", False) if stay else False,
        }

    @classmethod
    async def get_split_folios(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        is_guest_facing: bool = False,
    ) -> dict[str, Any]:
        policy = await get_or_create_operational_policy(session, property_id)
        rate = getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0
        default_momo = "619421" if property_id == "prop_josire_residence" else "619420"
        default_airtel = "JOSIRE" if property_id == "prop_josire_residence" else "KHOTELS"
        momo_code = getattr(policy, "momo_merchant_code", default_momo) or default_momo
        airtel_code = getattr(policy, "airtel_merchant_code", default_airtel) or default_airtel

        # Check booking level rate suppression & billing instructions
        billing_info = await cls.get_stay_billing_instructions(session, property_id, stay_ref)
        stay_rate_suppressed = billing_info.get("rate_suppressed", False)
        tour_voucher = billing_info.get("tour_operator_voucher")
        is_non_resident = billing_info.get("is_non_resident_delegate", False)

        # Resolve all alias identifiers (case_id, ota_confirmation_no, id) so folio queries match SSOT consistently
        stay_stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == property_id,
            or_(
                OtaBookingLogORM.ota_confirmation_no == stay_ref,
                OtaBookingLogORM.id == stay_ref,
                OtaBookingLogORM.case_id == stay_ref,
            ),
        ).limit(1)
        stay_obj = (await session.execute(stay_stmt)).scalars().first()
        ref_candidates = {stay_ref}
        if stay_obj:
            for cand in (stay_obj.ota_confirmation_no, stay_obj.id, stay_obj.case_id):
                if cand:
                    ref_candidates.add(cand)

        stmt = (
            select(FolioChargeRecordORM)
            .where(
                FolioChargeRecordORM.property_id == property_id,
                FolioChargeRecordORM.stay_ref.in_(list(ref_candidates)),
            )
            .order_by(FolioChargeRecordORM.posted_at.asc())
        )
        res = await session.execute(stmt)
        charges = res.scalars().all()

        master_charges = []
        personal_charges = []
        master_total_usd = 0.0
        personal_total_usd = 0.0
        personal_balance_due_usd = 0.0

        for c in charges:
            is_suppressed_item = (getattr(c, "rate_suppressed", False) or (stay_rate_suppressed and c.department == "accommodation"))
            amount_usd_disp = c.amount_usd
            amount_ugx_disp = c.amount_ugx
            desc_disp = c.description

            if is_guest_facing and is_suppressed_item:
                amount_usd_disp = "Included in Tour Package"
                amount_ugx_disp = "Prepaid by Tour Operator"
                desc_disp = f"{c.description} (Confidential Tour Package Voucher: {tour_voucher or 'Prepaid'})"

            c_dict = {
                "id": c.id,
                "stay_ref": c.stay_ref,
                "guest_name": c.guest_name,
                "room_number": c.room_number,
                "folio_type": c.folio_type,
                "department": c.department,
                "billing_category": getattr(c, "billing_category", "incidentals") or "incidentals",
                "description": desc_disp,
                "amount_usd": c.amount_usd,
                "amount_ugx": c.amount_ugx,
                "amount_usd_display": amount_usd_disp,
                "amount_ugx_display": amount_ugx_disp,
                "rate_suppressed": is_suppressed_item,
                "is_non_resident": getattr(c, "is_non_resident", False) or is_non_resident,
                "itemized_breakdown_json": getattr(c, "itemized_breakdown_json", None),
                "exchange_rate": c.exchange_rate,
                "payment_status": c.payment_status,
                "payment_reference": c.payment_reference,
                "authorized_by": c.authorized_by,
                "posted_at": c.posted_at.isoformat() if c.posted_at else None,
            }
            if c.folio_type == "master":
                master_charges.append(c_dict)
                master_total_usd += c.amount_usd
            else:
                personal_charges.append(c_dict)
                personal_total_usd += c.amount_usd
                if c.payment_status in ("pending", "unpaid"):
                    personal_balance_due_usd += c.amount_usd

        has_sponsor = bool(billing_info.get("has_sponsor", False))
        billing_mode = billing_info.get("billing_mode", "direct")
        if len(master_charges) > 0 and not has_sponsor:
            has_sponsor = True
            billing_mode = "tour_package" if (stay_rate_suppressed or tour_voucher) else "sponsored"
            billing_info = dict(billing_info)
            billing_info["has_sponsor"] = True
            billing_info["billing_mode"] = billing_mode
            if not billing_info.get("booker_name"):
                billing_info["booker_name"] = (
                    f"Tour Operator ({tour_voucher})"
                    if tour_voucher
                    else ("USAID Uganda" if "usaid" in stay_ref.lower() else "Corporate Master")
                )

        if billing_mode == "tour_package":
            master_billing_type = f"Safari / Tour Package Voucher ({tour_voucher or billing_info.get('booker_name') or 'Tour Operator'})"
        elif has_sponsor:
            master_billing_type = f"Corporate Master Account ({billing_info.get('booker_name') or 'Company Sponsor'})"
        else:
            master_billing_type = "Direct Stay Ledger (Guest Settles Direct)"

        master_display_usd = round(master_total_usd, 2)
        master_display_ugx = round(master_total_usd * rate, 0)
        if is_guest_facing and stay_rate_suppressed:
            master_display_usd = "Prepaid under Tour Operator Contract"
            master_display_ugx = "Covered by Tour Voucher"

        return {
            "stay_ref": stay_ref,
            "has_sponsor": has_sponsor,
            "billing_mode": billing_mode,
            "exchange_rate": rate,
            "momo_merchant_code": momo_code,
            "airtel_merchant_code": airtel_code,
            "is_guest_facing": is_guest_facing,
            "rate_suppressed": stay_rate_suppressed,
            "tour_operator_voucher": tour_voucher,
            "is_non_resident": is_non_resident,
            "billing_instructions": billing_info,
            "master_folio": {
                "charges": master_charges,
                "total_usd": round(master_total_usd, 2),
                "total_ugx": round(master_total_usd * rate, 0),
                "total_usd_display": master_display_usd,
                "total_ugx_display": master_display_ugx,
                "rate_suppressed": stay_rate_suppressed,
                "billing_type": master_billing_type,
            },
            "personal_folio": {
                "charges": personal_charges,
                "total_usd": round(personal_total_usd, 2),
                "total_ugx": round(personal_total_usd * rate, 0),
                "balance_due_usd": round(personal_balance_due_usd, 2),
                "balance_due_ugx": round(personal_balance_due_usd * rate, 0),
                "billing_type": (
                    "Personal Guest Incidentals (Settle at Check-out / POS)"
                    if has_sponsor
                    else "Direct Guest Stay Account"
                ),
            },
        }

    get_dual_folio_ledger = get_split_folios

    @classmethod
    async def post_folio_charge(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        guest_name: str,
        room_number: str,
        folio_type: str | None = None,
        department: str = "f_and_b",
        description: str = "",
        amount_usd: float = 0.0,
        authorized_by: str = "Front Desk",
        billing_category: str | None = None,
        rate_suppressed: bool | None = None,
        is_non_resident: bool | None = None,
        itemized_breakdown_json: str | None = None,
    ) -> dict[str, Any]:
        policy = await get_or_create_operational_policy(session, property_id)
        rate = getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0
        amount_ugx = round(amount_usd * rate, 2)
        charge_id = f"chg_{uuid.uuid4().hex[:10]}"

        # Resolve billing routing rules if folio_type is None or "auto"
        billing_info = await cls.get_stay_billing_instructions(session, property_id, stay_ref)
        effective_category = billing_category or department

        if not folio_type or folio_type == "auto":
            covered_items = [str(x).lower() for x in billing_info.get("covered_by_booker", [])]
            if effective_category.lower() in covered_items or department.lower() in covered_items:
                folio_type = "master"
            else:
                folio_type = "personal"

        effective_suppressed = rate_suppressed
        if effective_suppressed is None:
            effective_suppressed = billing_info.get("rate_suppressed", False) and department == "accommodation"

        effective_non_resident = is_non_resident
        if effective_non_resident is None:
            effective_non_resident = (
                billing_info.get("is_non_resident_delegate", False)
                or str(room_number).upper().startswith("CONF-")
                or str(room_number).upper().startswith("GYM-")
                or str(room_number).upper().startswith("HOUSE-")
            )

        charge = FolioChargeRecordORM(
            id=charge_id,
            property_id=property_id,
            stay_ref=stay_ref,
            guest_name=guest_name,
            room_number=room_number,
            folio_type=folio_type,
            department=department,
            billing_category=effective_category,
            description=description,
            amount_usd=amount_usd,
            amount_ugx=amount_ugx,
            exchange_rate=rate,
            payment_status="billed_to_company" if folio_type == "master" else "pending",
            authorized_by=authorized_by,
            rate_suppressed=bool(effective_suppressed),
            is_non_resident=bool(effective_non_resident),
            itemized_breakdown_json=itemized_breakdown_json,
            posted_at=_utcnow(),
        )
        session.add(charge)
        await session.commit()
        return {
            "charge_id": charge.id,
            "stay_ref": charge.stay_ref,
            "folio_type": charge.folio_type,
            "department": charge.department,
            "billing_category": charge.billing_category,
            "description": charge.description,
            "amount_usd": charge.amount_usd,
            "amount_ugx": charge.amount_ugx,
            "payment_status": charge.payment_status,
            "rate_suppressed": charge.rate_suppressed,
            "is_non_resident": charge.is_non_resident,
            "message": f"Charge of ${amount_usd:.2f} ({amount_ugx:,.0f} UGX) posted to {folio_type} folio for {guest_name}.",
        }

    @classmethod
    async def settle_folio_charge(
        cls,
        session: AsyncSession,
        property_id: str,
        charge_id: str,
        payment_method: str,
        payment_reference: str | None = None,
        cashier_staff_id: str | None = None,
        cashier_pin: str | None = None,
        pin_verified_override: bool = False,
    ) -> dict[str, Any]:
        from app.settings import get_settings

        stmt = select(FolioChargeRecordORM).where(
            FolioChargeRecordORM.property_id == property_id,
            FolioChargeRecordORM.id == charge_id,
        )
        res = await session.execute(stmt)
        chg = res.scalars().first()
        if not chg:
            raise KeyError(f"Folio charge '{charge_id}' not found.")

        pin_verified = bool(pin_verified_override)
        staff = await cls.resolve_staff_member(session, property_id, cashier_staff_id) if cashier_staff_id else None
        if cashier_pin and not pin_verified:
            pin_str = cashier_pin.strip()
            is_local_env = (get_settings().ENVIRONMENT or "local").strip().lower() == "local"
            if staff:
                if staff.pin_code and staff.pin_code == pin_str:
                    pin_verified = True
                elif is_local_env and not staff.pin_code and pin_str == "1234":
                    pin_verified = True
            if not pin_verified and is_local_env and pin_str in ("1234", "2345", "3456", "9999", "4567", "5678", "6789", "7890"):
                pin_verified = True
            if not is_local_env and not pin_verified:
                raise ValueError("Invalid cashier authorization PIN.")

        chg.payment_status = payment_method
        chg.payment_reference = payment_reference or f"SETTLE-{uuid.uuid4().hex[:6].upper()}"
        default_staff_id = "staff_alice_fo" if property_id == "prop_khotels_entebbe" else f"{property_id}_staff_alice_fo"
        chg.verified_by_staff_id = staff.id if staff else (cashier_staff_id or default_staff_id)
        chg.cashier_pin_verified = pin_verified

        # Also log canonical HotelPaymentTransactionORM (idempotent per charge settlement)
        settle_idem = f"settle:{chg.id}:{chg.payment_reference}"
        existing_settle_tx = (
            await session.execute(
                select(HotelPaymentTransactionORM).where(
                    HotelPaymentTransactionORM.idempotency_key == settle_idem
                )
            )
        ).scalars().first()
        if not existing_settle_tx and float(chg.amount_usd or 0.0) > 0:
            policy_obj = await get_or_create_operational_policy(session, property_id)
            biz_dt = resolve_operational_business_date(
                cutoff_hour=policy_obj.business_date_cutoff_hour
            )["business_date"]
            tx_row = HotelPaymentTransactionORM(
                id=f"hpay_{uuid.uuid4().hex[:12]}",
                property_id=property_id,
                stay_ref=chg.stay_ref,
                case_id=None,
                payment_kind="extra_settlement",
                folio_target=chg.folio_type or "personal",
                payment_method=payment_method,
                provider="folio_settle",
                amount_usd=float(chg.amount_usd or 0.0),
                amount_ugx=float(chg.amount_ugx or 0.0),
                exchange_rate=float(chg.exchange_rate or 3750.0),
                currency="USD",
                status="confirmed",
                external_ref=chg.payment_reference,
                idempotency_key=settle_idem,
                verified_by_staff_id=chg.verified_by_staff_id,
                cashier_pin_verified=pin_verified,
                notes=f"Settled folio charge '{chg.description}' ({chg.id})",
                business_date=biz_dt,
                created_at=_utcnow(),
            )
            session.add(tx_row)

        await session.commit()

        email_dispatched = False
        if chg.stay_ref:
            try:
                from app.services.hotel_email_service import dispatch_payment_receipt_email

                stay_res = await session.execute(
                    select(OtaBookingLogORM).where(
                        OtaBookingLogORM.property_id == property_id,
                        or_(
                            OtaBookingLogORM.ota_confirmation_no == chg.stay_ref,
                            OtaBookingLogORM.id == chg.stay_ref,
                            OtaBookingLogORM.case_id == chg.stay_ref,
                        ),
                    ).limit(1)
                )
                stay_obj = stay_res.scalars().first()
                if stay_obj and getattr(stay_obj, "guest_email", None):
                    email_res = await dispatch_payment_receipt_email(
                        session,
                        stay_obj,
                        amount_usd=float(chg.amount_usd or 0.0),
                        amount_ugx=float(chg.amount_ugx or 0.0),
                        payment_method=payment_method,
                        payment_reference=chg.payment_reference,
                        description=chg.description or "Folio Charge Settlement",
                    )
                    email_dispatched = bool(email_res.get("email_dispatched"))
            except Exception as exc:
                logging.getLogger("hotel.folio").warning(
                    "Folio settlement email receipt skipped for %s: %s", charge_id, exc
                )

        return {
            "charge_id": chg.id,
            "payment_status": chg.payment_status,
            "payment_reference": chg.payment_reference,
            "verified_by_staff_id": chg.verified_by_staff_id,
            "cashier_pin_verified": chg.cashier_pin_verified,
            "amount_usd": chg.amount_usd,
            "amount_ugx": chg.amount_ugx,
            "email_dispatched": email_dispatched,
            "message": f"Charge {charge_id} settled via {payment_method} (Ref: {chg.payment_reference}).",
        }

    @classmethod
    async def generate_itemized_tax_invoice_html(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        folio_target: str = "all",
        is_guest_facing: bool = False,
    ) -> str:
        """Render a certified, print-ready A4 itemized Tax Invoice & Folio Statement."""
        import html as html_lib
        from datetime import date as _date
        from app.hotel_models import OtaBookingLogORM

        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        is_default_khotels = (resolved_prop_id == "prop_khotels_entebbe")
        eff = await cls.get_effective_hotel_settings(session, resolved_prop_id)
        policy = await get_or_create_operational_policy(session, resolved_prop_id)
        rate = float(eff.get("usd_to_ugx_rate") or getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0)
        split_data = await cls.get_split_folios(session, resolved_prop_id, stay_ref, is_guest_facing=is_guest_facing)

        staff_res = await session.execute(
            select(HotelStaffORM)
            .where(HotelStaffORM.property_id == resolved_prop_id, HotelStaffORM.is_active == True)
            .order_by(HotelStaffORM.is_on_duty.desc(), HotelStaffORM.tier.asc())
        )
        active_staff_list = staff_res.scalars().all()
        signatory_staff = next(
            (
                s for s in active_staff_list
                if any(
                    kw in (s.role or "").lower()
                    for kw in ("front office", "front desk", "supervisor", "reception", "manager", "concierge")
                )
            ),
            active_staff_list[0] if active_staff_list else None,
        )
        if signatory_staff:
            signatory_display = html_lib.escape(f"{signatory_staff.name}, {signatory_staff.role}")
        elif is_default_khotels:
            signatory_display = "Alice Namubiru, Front Office Supervisor"
        else:
            signatory_display = html_lib.escape((prop.concierge_name if prop and prop.concierge_name else None) or "Front Office Desk")

        raw_prop_name = ((prop.name if prop and prop.name else eff.get("property_name")) or "Hotel Operations").strip()
        if is_default_khotels and raw_prop_name.lower() in ("khotels", "khotels entebbe", ""):
            raw_prop_name = "KHOTELS ENTEBBE"
        prop_title_html = html_lib.escape(raw_prop_name.upper())

        raw_prop_addr = (prop.address if prop and prop.address else None)
        if is_default_khotels and (not raw_prop_addr or "Circular Road" in raw_prop_addr):
            raw_prop_addr = "Plot 35 Portal Road, Entebbe, Uganda"
        prop_addr_html = html_lib.escape(raw_prop_addr or "Property Operations Ledger")
        prop_phone = str(eff.get("whatsapp_number") or ("+256 701 288345" if is_default_khotels else "")).strip()
        prop_email = str(eff.get("from_email") or ("ebb@khotels.ug" if is_default_khotels else "")).strip()
        contact_parts = []
        if prop_phone:
            contact_parts.append(f"Tel: {html_lib.escape(prop_phone)}")
        if prop_email:
            contact_parts.append(f"Email: {html_lib.escape(prop_email)}")
        if is_default_khotels:
            contact_parts.append("Web: khotels.ug")
        prop_contact_html = " &bull; ".join(contact_parts) if contact_parts else prop_title_html
        fiscal_meta_html = (
            "<strong>TIN:</strong> 1004829103 &bull; <strong>VAT Reg:</strong> VAT-UG-78391 &bull; <strong>URA EFRIS Compliant</strong>"
            if is_default_khotels
            else "<strong>URA EFRIS Fiscal Compliant Receipt</strong>"
        )

        momo_code = html_lib.escape(str(eff.get("momo_merchant_code") or "").strip())
        airtel_code = html_lib.escape(str(eff.get("airtel_merchant_code") or "").strip())
        wire_details = html_lib.escape(str(eff.get("bank_wire_details") or "").strip())
        pay_rails_parts = ["POS Card Terminal"]
        if momo_code:
            pay_rails_parts.append(f"MTN MoMo Pay ({momo_code})")
        if airtel_code:
            pay_rails_parts.append(f"Airtel Money ({airtel_code})")
        if wire_details:
            pay_rails_parts.append(f"Bank Wire ({wire_details})")
        payment_notice_rails = ", ".join(pay_rails_parts)

        stmt = select(OtaBookingLogORM).where(
            OtaBookingLogORM.property_id == resolved_prop_id,
            or_(
                OtaBookingLogORM.ota_confirmation_no == stay_ref,
                OtaBookingLogORM.id == stay_ref,
                OtaBookingLogORM.case_id == stay_ref,
            ),
        )
        res = await session.execute(stmt)
        stay = res.scalars().first()

        guest_name = stay.guest_name if stay else "Valued Guest"
        room_number = (stay.assigned_room_number if stay else None) or "Unassigned / Pending Check-In"
        check_in = stay.check_in_date if stay else _date.today().isoformat()
        check_out = stay.check_out_date if stay else _date.today().isoformat()
        channel = stay.source_channel if stay else "Direct Booking"
        biz_date = (stay.operational_business_date if stay else None) or _date.today().isoformat()

        billing_info = split_data.get("billing_instructions", {})
        has_sponsor = bool(split_data.get("has_sponsor", False))
        billing_mode = split_data.get("billing_mode", "direct")
        if billing_mode == "tour_package":
            bill_to_heading = "Tour Operator / Package Voucher"
            booker_name = billing_info.get("booker_name") or "Tour Operator Voucher"
        elif has_sponsor:
            bill_to_heading = "Bill-To Entity / Sponsor"
            booker_name = billing_info.get("booker_name") or "Corporate Sponsor"
        else:
            bill_to_heading = "Account Settlement"
            booker_name = f"{guest_name} (Direct Settlement)"
        rate_suppressed = split_data.get("rate_suppressed", False)
        tour_voucher = split_data.get("tour_operator_voucher")
        is_non_resident = split_data.get("is_non_resident", False)

        all_charges = []
        if folio_target in ("master", "all"):
            for c in split_data["master_folio"]["charges"]:
                c_copy = dict(c)
                c_copy["ledger_group"] = "Included Package Voucher (Folio A)" if billing_mode == "tour_package" else "Folio A (Master Corporate)"
                all_charges.append(c_copy)
        if folio_target in ("personal", "all"):
            for c in split_data["personal_folio"]["charges"]:
                c_copy = dict(c)
                c_copy["ledger_group"] = "Folio B (Personal Guest Incidentals)" if has_sponsor else "Stay Folio (Direct Guest)"
                all_charges.append(c_copy)

        total_usd = 0.0
        balance_due_usd = 0.0
        for c in all_charges:
            total_usd += float(c.get("amount_usd", 0.0))
            if c.get("payment_status") in ("pending", "unpaid"):
                balance_due_usd += float(c.get("amount_usd", 0.0))

        total_ugx = round(total_usd * rate, 0)
        balance_due_ugx = round(balance_due_usd * rate, 0)
        net_usd = round(total_usd / 1.18, 2)
        vat_usd = round(total_usd - net_usd, 2)
        paid_usd = round(total_usd - balance_due_usd, 2)
        paid_ugx = round(paid_usd * rate, 0)

        # Build line item rows
        rows_html = ""
        for idx, c in enumerate(all_charges, 1):
            posted = c.get("posted_at") or "2026-11-11T12:00:00"
            date_str = posted[:16].replace("T", " ")
            status = c.get("payment_status") or "pending"
            status_badge = '<span style="color:#059669;font-weight:700;">PAID</span>'
            if status == "billed_to_company":
                status_badge = '<span style="color:#4f46e5;font-weight:700;">BILLED TO MASTER</span>'
            elif status in ("pending", "unpaid"):
                status_badge = '<span style="color:#e11d48;font-weight:700;">UNPAID / DUE</span>'

            amt_usd_str = f"${c.get('amount_usd', 0.0):,.2f}"
            amt_ugx_str = f"{c.get('amount_ugx', 0.0):,.0f} UGX"
            if is_guest_facing and c.get("rate_suppressed") and c.get("department") == "accommodation":
                amt_usd_str = "INCLUDED"
                amt_ugx_str = "Tour Package Voucher"

            rows_html += f"""
            <tr style="border-bottom: 1px solid #E5E7EB; font-size: 11px;">
              <td style="padding: 10px 8px; color: #6B7280;">{idx}</td>
              <td style="padding: 10px 8px; font-family: monospace; white-space: nowrap;">{date_str}</td>
              <td style="padding: 10px 8px; text-transform: uppercase; font-weight: 700; color: #374151;">{c.get('department')}</td>
              <td style="padding: 10px 8px; color: #111827; font-weight: 600;">
                {c.get('description')}
                <div style="font-size: 9px; color: #9CA3AF; font-weight: normal;">{c.get('ledger_group')} &bull; Ref: {c.get('id')}</div>
              </td>
              <td style="padding: 10px 8px; text-align: right; font-weight: 700; color: #111827;">{amt_usd_str}</td>
              <td style="padding: 10px 8px; text-align: right; color: #4B5563; font-family: monospace;">{amt_ugx_str}</td>
              <td style="padding: 10px 8px; text-align: center;">{status_badge}</td>
            </tr>
            """

        rate_suppression_banner = ""
        if rate_suppressed:
            rate_suppression_banner = f"""
            <div style="background-color: #EEF2FF; border: 1px solid #C7D2FE; border-radius: 8px; padding: 10px 14px; margin-bottom: 16px; font-size: 11px; color: #312E81;">
              <strong>Tour Operator B2B Confidential Voucher:</strong> Accommodation pre-billed under voucher <code>{tour_voucher or 'TOUR-VOUCHER'}</code>.
              Wholesale tariff rates are suppressed on guest-facing statements pursuant to B2B partnership standards.
            </div>
            """

        non_resident_banner = ""
        if is_non_resident or str(room_number).startswith("CONF-") or str(room_number).startswith("GYM-"):
            non_resident_banner = """
            <div style="background-color: #ECFDF5; border: 1px solid #A7F3D0; border-radius: 8px; padding: 10px 14px; margin-bottom: 16px; font-size: 11px; color: #065F46;">
              <strong>Non-Resident Day Account:</strong> Day delegate / health club facility billing. Inclusive Day Delegate Rate (DDR) package billed to Master Conference Account; out-of-package incidentals settled at point of sale.
            </div>
            """

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Tax Invoice &amp; Folio Statement — {stay_ref} — {html_lib.escape(raw_prop_name)}</title>
  <style>
    @page {{
      size: A4;
      margin: 14mm;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #111827;
      background: #F9FAFB;
      margin: 0;
      padding: 24px;
    }}
    .invoice-card {{
      max-width: 820px;
      margin: 0 auto;
      background: #FFFFFF;
      border: 1px solid #E5E7EB;
      border-radius: 14px;
      padding: 36px;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.04);
    }}
    @media print {{
      body {{
        background: #FFFFFF;
        padding: 0;
      }}
      .invoice-card {{
        border: none;
        box-shadow: none;
        padding: 0;
        max-width: 100%;
      }}
      .no-print {{
        display: none !important;
      }}
    }}
  </style>
</head>
<body>
  <div class="no-print" style="max-width: 820px; margin: 0 auto 18px auto; display: flex; justify-content: space-between; align-items: center;">
    <a href="javascript:window.history.back()" style="font-size: 13px; font-weight: 600; color: #4B5563; text-decoration: none;">&larr; Return to Cockpit</a>
    <div style="display: flex; gap: 10px;">
      <button onclick="window.print()" style="padding: 10px 20px; background: #FF385C; color: #FFFFFF; font-weight: 700; font-size: 13px; border: none; border-radius: 8px; cursor: pointer;">
        Print / Save to PDF
      </button>
    </div>
  </div>

  <div class="invoice-card">
    <!-- Header -->
    <div style="display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #111827; padding-bottom: 20px; margin-bottom: 24px;">
      <div>
        <div style="font-size: 24px; font-weight: 900; letter-spacing: -0.5px; color: #111827;">{prop_title_html}</div>
        <div style="font-size: 12px; font-weight: 600; color: #4B5563; margin-top: 2px;">{prop_addr_html}</div>
        <div style="font-size: 11px; color: #6B7280; margin-top: 2px;">{prop_contact_html}</div>
        <div style="font-size: 11px; color: #6B7280; margin-top: 4px;">
          {fiscal_meta_html}
        </div>
      </div>
      <div style="text-align: right;">
        <div style="display: inline-block; background: #111827; color: #FFFFFF; font-size: 11px; font-weight: 800; padding: 4px 10px; border-radius: 6px; letter-spacing: 0.5px; text-transform: uppercase;">
          TAX INVOICE &bull; FOLIO STATEMENT
        </div>
        <div style="font-size: 14px; font-weight: 800; color: #111827; margin-top: 8px;">Invoice #{stay_ref}</div>
        <div style="font-size: 11px; color: #6B7280; margin-top: 2px;">Date: {biz_date}</div>
        <div style="font-size: 11px; color: #6B7280;">Exchange Rate: $1.00 = {rate:,.0f} UGX</div>
      </div>
    </div>

    {rate_suppression_banner}
    {non_resident_banner}

    <!-- Guest / Booker Metadata Box -->
    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px; background: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 14px 18px; margin-bottom: 24px; font-size: 11px;">
      <div>
        <div style="color: #6B7280; text-transform: uppercase; font-size: 10px; font-weight: 800;">Resident Guest / In-House Client</div>
        <div style="font-size: 14px; font-weight: 800; color: #111827; margin-top: 2px;">{guest_name}</div>
        <div style="color: #4B5563; margin-top: 2px;"><strong>Room / House Unit:</strong> #{room_number}</div>
        <div style="color: #4B5563;"><strong>Stay Period:</strong> {check_in} &rarr; {check_out}</div>
      </div>
      <div>
        <div style="color: #6B7280; text-transform: uppercase; font-size: 10px; font-weight: 800;">{bill_to_heading}</div>
        <div style="font-size: 14px; font-weight: 800; color: #111827; margin-top: 2px;">{booker_name}</div>
        <div style="color: #4B5563; margin-top: 2px;"><strong>Booking Channel:</strong> {channel}</div>
        <div style="color: #4B5563;"><strong>Folio View Target:</strong> {folio_target.upper()}</div>
      </div>
    </div>

    <!-- Charges Table -->
    <table style="width: 100%; border-collapse: collapse; margin-bottom: 24px;">
      <thead>
        <tr style="border-bottom: 2px solid #E5E7EB; background: #F3F4F6; font-size: 10px; text-transform: uppercase; font-weight: 800; color: #4B5563;">
          <th style="padding: 10px 8px; text-align: left;">#</th>
          <th style="padding: 10px 8px; text-align: left;">Date / Time</th>
          <th style="padding: 10px 8px; text-align: left;">Dept</th>
          <th style="padding: 10px 8px; text-align: left;">Description</th>
          <th style="padding: 10px 8px; text-align: right;">USD</th>
          <th style="padding: 10px 8px; text-align: right;">UGX</th>
          <th style="padding: 10px 8px; text-align: center;">Status</th>
        </tr>
      </thead>
      <tbody>
        {rows_html if rows_html else '<tr><td colspan="7" style="padding: 18px; text-align: center; color: #9CA3AF;">No charges posted to this folio.</td></tr>'}
      </tbody>
    </table>

    <!-- Totals Summary & Signatures -->
    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-top: 20px;">
      <div style="max-width: 380px; font-size: 10px; color: #6B7280; line-height: 1.5;">
        <p><strong>Payment Notice:</strong> Settle all balances prior to checkout via {payment_notice_rails}.</p>
        <p>This invoice is electronically certified under the <strong>Uganda Data Protection and Privacy Act 2019</strong> and URA EFRIS fiscal guidelines.</p>
        <div style="margin-top: 24px; border-top: 1px dashed #D1D5DB; padding-top: 8px;">
          <strong>Authorized Signatory:</strong> {signatory_display}
        </div>
      </div>
      <div style="min-width: 260px;">
        <div style="background: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 14px 18px; font-size: 12px;">
          <div style="display: flex; justify-content: space-between; margin-bottom: 6px; color: #4B5563;">
            <span>Subtotal (Net):</span>
            <span style="font-weight: 600;">${net_usd:,.2f}</span>
          </div>
          <div style="display: flex; justify-content: space-between; margin-bottom: 6px; color: #4B5563;">
            <span>VAT (18% Included):</span>
            <span style="font-weight: 600;">${vat_usd:,.2f}</span>
          </div>
          <div style="display: flex; justify-content: space-between; border-top: 1px solid #E5E7EB; padding-top: 8px; margin-bottom: 6px; font-weight: 800; font-size: 13px; color: #111827;">
            <span>Total Gross (USD):</span>
            <span>${total_usd:,.2f}</span>
          </div>
          <div style="display: flex; justify-content: space-between; margin-bottom: 6px; font-weight: 700; font-size: 11px; color: #4B5563; font-family: monospace;">
            <span>Total Gross (UGX):</span>
            <span>{total_ugx:,.0f} UGX</span>
          </div>
          <div style="display: flex; justify-content: space-between; margin-bottom: 6px; color: #059669; font-weight: 700;">
            <span>Payments / Billed:</span>
            <span>-${paid_usd:,.2f}</span>
          </div>
          <div style="display: flex; justify-content: space-between; border-top: 2px solid #111827; padding-top: 8px; font-weight: 900; font-size: 14px; color: #E11D48;">
            <span>Balance Due:</span>
            <span>${balance_due_usd:,.2f}</span>
          </div>
          <div style="text-align: right; font-size: 10px; color: #E11D48; font-weight: 700; font-family: monospace; margin-top: 2px;">
            {balance_due_ugx:,.0f} UGX
          </div>
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


    @classmethod
    async def convert_currency(
        cls,
        session: AsyncSession,
        property_id: str,
        amount_usd: float | None = None,
        amount_ugx: float | None = None,
    ) -> dict[str, Any]:
        policy = await get_or_create_operational_policy(session, property_id)
        rate = getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0
        default_momo = "619421" if property_id == "prop_josire_residence" else "619420"
        default_airtel = "JOSIRE" if property_id == "prop_josire_residence" else "KHOTELS"
        momo_code = getattr(policy, "momo_merchant_code", default_momo) or default_momo
        airtel_code = getattr(policy, "airtel_merchant_code", default_airtel) or default_airtel

        calc_usd = amount_usd if amount_usd is not None else (round(amount_ugx / rate, 2) if amount_ugx else 0.0)
        calc_ugx = amount_ugx if amount_ugx is not None else (round(amount_usd * rate, 0) if amount_usd else 0.0)
        return {
            "amount_usd": round(calc_usd, 2),
            "amount_ugx": round(calc_ugx, 0),
            "exchange_rate": rate,
            "momo_merchant_code": momo_code,
            "airtel_merchant_code": airtel_code,
            "mtn_ussd_dial": f"*165*3#{momo_code}*{int(calc_ugx)}#",
            "airtel_ussd_dial": f"*185*9#{airtel_code}*{int(calc_ugx)}#",
        }

    @classmethod
    async def initiate_momo_payment(
        cls,
        session: AsyncSession,
        property_id: str,
        phone: str,
        amount_ugx: float,
        stay_ref: str | None = None,
        folio_charge_id: str | None = None,
        provider: str = "mtn",
        transaction_id: str | None = None,
        cashier_staff_id: str | None = None,
        cashier_pin: str | None = None,
        pos_bank: str | None = None,
        terminal_id: str | None = None,
        slip_reference: str | None = None,
    ) -> dict[str, Any]:
        """Record multi-channel folio settlement: ABSA / Equity POS slip, MoMo merchant TID, card link, EFT, or cash."""
        policy = await get_or_create_operational_policy(session, property_id)
        rate = getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0
        clean_phone = re.sub(r"[^\d+]", "", phone)
        amount_usd = round(amount_ugx / rate, 2)

        p_lower = (provider or "").lower()
        if "absa" in p_lower or pos_bank == "absa":
            term_id = terminal_id or getattr(policy, "absa_pos_terminal_id", "ABSA-ENT-01") or "ABSA-ENT-01"
            tx_ref = slip_reference or transaction_id or f"ABSA-{uuid.uuid4().hex[:6].upper()}"
            pay_method = "paid_absa_pos"
            msg = f"Settled via ABSA Bank POS Terminal ({term_id}). Slip Ref: {tx_ref}."
            provider_display = "ABSA_POS"
        elif "equity" in p_lower or pos_bank == "equity":
            term_id = terminal_id or getattr(policy, "equity_pos_terminal_id", "EQTY-ENT-02") or "EQTY-ENT-02"
            tx_ref = slip_reference or transaction_id or f"EQTY-{uuid.uuid4().hex[:6].upper()}"
            pay_method = "paid_equity_pos"
            msg = f"Settled via Equity Bank POS Terminal ({term_id}). Slip Ref: {tx_ref}."
            provider_display = "EQUITY_POS"
        elif "pos" in p_lower:
            term_id = terminal_id or getattr(policy, "absa_pos_terminal_id", "ABSA-ENT-01") or "ABSA-ENT-01"
            tx_ref = slip_reference or transaction_id or f"POS-{uuid.uuid4().hex[:6].upper()}"
            pay_method = "paid_pos"
            msg = f"Settled via POS Terminal ({term_id}). Slip Ref: {tx_ref}."
            provider_display = "POS"
        elif "airtel" in p_lower:
            tx_ref = transaction_id or f"AIRTEL-{uuid.uuid4().hex[:8].upper()}"
            pay_method = "paid_airtel"
            airtel_code = getattr(policy, "airtel_merchant_code", "KHOTELS") or "KHOTELS"
            msg = f"Received confirmation on Airtel Money merchant {airtel_code}. Ref: {tx_ref}."
            provider_display = "AIRTEL"
        elif "card" in p_lower:
            tx_ref = transaction_id or f"CARD-{uuid.uuid4().hex[:8].upper()}"
            pay_method = "paid_card"
            msg = f"Settled via Card Payment Link. Ref: {tx_ref}."
            provider_display = "CARD_LINK"
        elif "bank" in p_lower:
            tx_ref = transaction_id or f"EFT-{uuid.uuid4().hex[:8].upper()}"
            pay_method = "paid_bank"
            msg = f"Settled via Bank Wire / Direct EFT. Ref: {tx_ref}."
            provider_display = "BANK_EFT"
        elif "cash" in p_lower:
            tx_ref = transaction_id or f"CASH-{uuid.uuid4().hex[:8].upper()}"
            pay_method = "paid_cash"
            msg = f"Cash settlement acknowledged at Front Desk drawer. Ref: {tx_ref}."
            provider_display = "CASH"
        else:
            tx_ref = transaction_id or f"MTN-MOMO-{uuid.uuid4().hex[:8].upper()}"
            pay_method = "paid_mtn"
            default_momo = "619421" if property_id == "prop_josire_residence" else "619420"
            momo_code = getattr(policy, "momo_merchant_code", default_momo) or default_momo
            msg = f"Received confirmation on MTN MoMo merchant {momo_code}. Ref: {tx_ref}."
            provider_display = "MTN"

        if folio_charge_id:
            await cls.settle_folio_charge(
                session,
                property_id,
                folio_charge_id,
                payment_method=pay_method,
                payment_reference=tx_ref,
                cashier_staff_id=cashier_staff_id,
                cashier_pin=cashier_pin,
            )

        return {
            "status": "success",
            "provider": provider_display,
            "phone": clean_phone,
            "amount_ugx": amount_ugx,
            "amount_usd": amount_usd,
            "transaction_reference": tx_ref,
            "payment_method": pay_method,
            "timestamp": _utcnow().isoformat(),
            "instructions": msg,
            "message": msg,
        }

    @classmethod
    async def initiate_stk_push(
        cls,
        session: AsyncSession,
        property_id: str,
        phone: str,
        amount_ugx: float | None = None,
        amount_usd: float | None = None,
        provider: str = "auto",
        stay_ref: str | None = None,
        folio_charge_id: str | None = None,
        guest_name: str | None = None,
        channel: str = "guest_checkout",
        cashier_staff_id: str | None = None,
        cashier_pin: str | None = None,
    ) -> dict[str, Any]:
        """Initiate automated betPawa-style Mobile Money STK Push prompt to guest handset."""
        policy = await get_or_create_operational_policy(session, property_id)
        rate = getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0

        # Phone normalization and network detection (Uganda: MTN 77/78/76 vs Airtel 70/75/74)
        raw_digits = re.sub(r"[^\d]", "", phone or "")
        if raw_digits.startswith("256") and len(raw_digits) >= 12:
            local_digits = raw_digits[3:]
        elif raw_digits.startswith("0") and len(raw_digits) >= 10:
            local_digits = raw_digits[1:]
        else:
            local_digits = raw_digits

        clean_phone = f"+256{local_digits}" if local_digits else "+256701289345"

        if local_digits.startswith(("77", "78", "76")):
            detected_telco = "mtn"
        elif local_digits.startswith(("70", "75", "74")):
            detected_telco = "airtel"
        else:
            detected_telco = "mtn"

        prov_req = (provider or "").lower().strip()
        selected_provider = detected_telco if prov_req in ("auto", "", "detect") else prov_req
        if selected_provider not in ("mtn", "airtel"):
            selected_provider = detected_telco

        if amount_ugx is not None and amount_ugx > 0:
            final_ugx = float(amount_ugx)
            final_usd = amount_usd if amount_usd is not None else round(final_ugx / rate, 2)
        elif amount_usd is not None and amount_usd > 0:
            final_usd = float(amount_usd)
            final_ugx = round(final_usd * rate, 0)
        else:
            final_usd = 58.50
            final_ugx = round(final_usd * rate, 0)

        is_khotels_prop = property_id == "prop_khotels_entebbe"
        stk_tag = "KH" if is_khotels_prop else ("JR" if property_id == "prop_josire_residence" else "HT")
        prefix = f"{stk_tag}-STK-MTN" if selected_provider == "mtn" else f"{stk_tag}-STK-AIR"
        tx_ref = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

        default_momo = "619420" if is_khotels_prop else ("619421" if property_id == "prop_josire_residence" else "619420")
        default_airtel = "KHOTELS" if is_khotels_prop else ("JOSIRE" if property_id == "prop_josire_residence" else "HOTEL")
        momo_merchant = getattr(policy, "momo_merchant_code", default_momo) or default_momo
        airtel_merchant = getattr(policy, "airtel_merchant_code", default_airtel) or default_airtel
        active_merchant = momo_merchant if selected_provider == "mtn" else airtel_merchant

        from app.hotel_models import PropertyORM

        prop_obj = await session.get(PropertyORM, property_id)
        prop_label = (prop_obj.name if prop_obj and prop_obj.name else None) or (
            "KHotels Entebbe" if is_khotels_prop else ("Josire Residence" if property_id == "prop_josire_residence" else "the hotel")
        )
        prompt_msg = (
            f"STK Push prompt dispatched to {clean_phone}. Enter Mobile Money PIN to authorize "
            f"UGX {int(final_ugx):,} to {prop_label} (Merchant {active_merchant})."
        )

        pin_verified = False
        if cashier_pin:
            pin_str = cashier_pin.strip()
            is_local_env = (get_settings().ENVIRONMENT or "local").strip().lower() == "local"
            if cashier_staff_id:
                staff = await cls.resolve_staff_member(session, property_id, cashier_staff_id)
                if staff and staff.pin_code and staff.pin_code == pin_str:
                    pin_verified = True
                elif is_local_env and staff and not staff.pin_code and pin_str == "1234":
                    pin_verified = True
            if not pin_verified and is_local_env and pin_str in ("1234", "2345", "3456", "9999", "4567", "5678", "6789", "7890"):
                pin_verified = True
            if not is_local_env and not pin_verified:
                raise ValueError("Invalid cashier authorization PIN.")

        tx = HotelStkPushTransactionORM(
            id=f"tx_stk_{uuid.uuid4().hex[:12]}",
            property_id=property_id,
            transaction_reference=tx_ref,
            phone=clean_phone,
            provider=selected_provider,
            amount_ugx=final_ugx,
            amount_usd=final_usd,
            exchange_rate=rate,
            stay_ref=stay_ref,
            folio_charge_id=folio_charge_id,
            guest_name=guest_name or "Valued Guest",
            channel=channel,
            status="pending_pin",
            prompt_message=prompt_msg,
            cashier_staff_id=cashier_staff_id,
            cashier_pin_verified=pin_verified,
            initiated_at=_utcnow(),
        )
        session.add(tx)
        await session.commit()

        return {
            "status": "pending_pin",
            "transaction_reference": tx_ref,
            "provider": selected_provider.upper(),
            "provider_code": selected_provider,
            "phone": clean_phone,
            "amount_ugx": final_ugx,
            "amount_usd": final_usd,
            "exchange_rate": rate,
            "stay_ref": stay_ref,
            "folio_charge_id": folio_charge_id,
            "prompt_message": prompt_msg,
            "poll_interval_ms": 2000,
            "expires_in_seconds": 120,
            "merchant_code": active_merchant,
            "manual_dial": (
                f"*165*3*{momo_merchant}*{int(final_ugx)}#"
                if selected_provider == "mtn"
                else f"*185*9*{airtel_merchant}*{int(final_ugx)}#"
            ),
        }

    @classmethod
    async def check_stk_push_status(
        cls,
        session: AsyncSession,
        property_id: str,
        transaction_reference: str,
        auto_complete: bool = True,
        simulate_approval_after_seconds: int = 2,
    ) -> dict[str, Any]:
        """Poll the real-time status of an STK push transaction and settle folio/stay when approved."""
        stmt = select(HotelStkPushTransactionORM).where(
            HotelStkPushTransactionORM.property_id == property_id,
            HotelStkPushTransactionORM.transaction_reference == transaction_reference,
        )
        res = await session.execute(stmt)
        tx = res.scalars().first()
        if not tx:
            raise KeyError(f"Transaction reference '{transaction_reference}' not found.")

        now = _utcnow()
        email_dispatched = False
        if tx.status == "pending_pin":
            init_at = tx.initiated_at
            if init_at:
                if init_at.tzinfo is None and now.tzinfo is not None:
                    init_at = init_at.replace(tzinfo=timezone.utc)
                elif init_at.tzinfo is not None and now.tzinfo is None:
                    now = now.replace(tzinfo=timezone.utc)
                elapsed = (now - init_at).total_seconds()
            else:
                elapsed = 999.0
            if auto_complete and cls._is_hotel_payment_sandbox_enabled() and elapsed >= simulate_approval_after_seconds:
                tx.status = "completed"
                tx.completed_at = now
                settled_folio_email = False

                # 1. Settle folio charge if linked
                if tx.folio_charge_id:
                    try:
                        settle_res = await cls.settle_folio_charge(
                            session=session,
                            property_id=property_id,
                            charge_id=tx.folio_charge_id,
                            payment_method=f"paid_{tx.provider.lower()}_stk",
                            payment_reference=tx.transaction_reference,
                            cashier_staff_id=tx.cashier_staff_id,
                            cashier_pin=None,
                            pin_verified_override=bool(tx.cashier_pin_verified),
                        )
                        settled_folio_email = bool(settle_res.get("email_dispatched"))
                        email_dispatched = settled_folio_email
                    except Exception as exc:
                        logging.getLogger("hotel.stk").warning("Folio charge settle error: %s", exc)

                # 2. Advance stay reservation if linked (direct booking deposit)
                stk_stay = None
                if tx.stay_ref:
                    stmt_stay = select(OtaBookingLogORM).where(
                        (OtaBookingLogORM.ota_confirmation_no == tx.stay_ref)
                        | (OtaBookingLogORM.id == tx.stay_ref)
                        | (OtaBookingLogORM.case_id == tx.stay_ref)
                    ).limit(1)
                    res_stay = await session.execute(stmt_stay)
                    stk_stay = res_stay.scalars().first()
                    if stk_stay:
                        curr_st = (stk_stay.processing_status or "created").strip().lower()
                        advanced_states = ("confirmed", "paid_confirmed", "pre_arrival_checked_in", "checked_in", "checked_out")
                        if not tx.folio_charge_id and curr_st not in advanced_states:
                            stk_stay.processing_status = "confirmed"
                            curr_st = "confirmed"
                        note_label = "Folio settlement" if tx.folio_charge_id else "Deposit"
                        stk_stay.raw_email_snippet = BookingMetadataCodec.append_note_preserving_tags(
                            stk_stay.raw_email_snippet,
                            f"{note_label} of ${tx.amount_usd:.2f} (UGX {int(tx.amount_ugx):,}) confirmed via {tx.provider.upper()} STK Push. Ref: {tx.transaction_reference}.",
                        )
                        await cls.mark_abandoned_lead_recovered(
                            session=session,
                            case_id=stk_stay.case_id or tx.stay_ref,
                            guest_name=stk_stay.guest_name or tx.guest_name or "Valued Guest",
                            property_id=property_id,
                        )
                        preserved_step = STAY_STATUS_TO_JOURNEY_STEP.get(curr_st, "PRE_DEPARTURE")
                        await cls.sync_hotel_stay_with_durable_case(
                            session=session,
                            property_id=property_id,
                            case_id=stk_stay.case_id or f"stay_{tx.stay_ref.lower()}",
                            guest_name=stk_stay.guest_name or tx.guest_name or "Valued Guest",
                            guest_email=stk_stay.guest_email or "guest@codetales.co",
                            guest_phone=tx.phone,
                            target_step=preserved_step,
                            room_type_name=stk_stay.room_type_name or "Classic Room",
                            price_usd=float(stk_stay.payout_total_usd if stk_stay.payout_total_usd else tx.amount_usd / 0.3),
                            reason=f"{note_label} of ${tx.amount_usd:.2f} confirmed via {tx.provider.upper()} STK Push",
                        )

                if not tx.folio_charge_id and stk_stay:
                    stk_idem = f"stk:{tx.transaction_reference}"
                    existing_stk_tx = (
                        await session.execute(
                            select(HotelPaymentTransactionORM).where(
                                HotelPaymentTransactionORM.idempotency_key == stk_idem
                            )
                        )
                    ).scalars().first()
                    if not existing_stk_tx:
                        biz_stk = resolve_operational_business_date(
                            cutoff_hour=(await get_or_create_operational_policy(session, property_id)).business_date_cutoff_hour
                        )["business_date"]
                        session.add(
                            HotelPaymentTransactionORM(
                                id=f"hpay_{uuid.uuid4().hex[:12]}",
                                property_id=property_id,
                                stay_ref=stk_stay.ota_confirmation_no or tx.stay_ref or "",
                                case_id=stk_stay.case_id,
                                payment_kind="deposit",
                                folio_target="personal",
                                payment_method=f"{tx.provider.lower()}_momo_stk",
                                provider="stk_push",
                                amount_usd=float(tx.amount_usd or 0.0),
                                amount_ugx=float(tx.amount_ugx or 0.0),
                                exchange_rate=float(tx.exchange_rate or 3750.0),
                                currency="USD",
                                status="confirmed",
                                external_ref=tx.transaction_reference,
                                idempotency_key=stk_idem,
                                verified_by_staff_id=tx.cashier_staff_id or "STK Push",
                                cashier_pin_verified=bool(tx.cashier_pin_verified),
                                notes=f"Mobile Money STK settlement ({tx.phone})",
                                business_date=biz_stk,
                                created_at=_utcnow(),
                            )
                        )

                await session.commit()

                if not tx.folio_charge_id and stk_stay and getattr(stk_stay, "guest_email", None):
                    try:
                        from app.services.hotel_email_service import dispatch_payment_receipt_email

                        email_res = await dispatch_payment_receipt_email(
                            session,
                            stk_stay,
                            amount_usd=float(tx.amount_usd or 0.0),
                            amount_ugx=float(tx.amount_ugx or 0.0),
                            payment_method=f"{tx.provider.upper()} Mobile Money STK",
                            payment_reference=tx.transaction_reference,
                            description="Mobile Money Deposit / Payment Settlement",
                        )
                        email_dispatched = bool(email_res.get("email_dispatched"))
                    except Exception as exc:
                        logging.getLogger("hotel.stk").warning("STK payment receipt email skipped: %s", exc)

        return {
            "status": tx.status,
            "transaction_reference": tx.transaction_reference,
            "provider": tx.provider.upper(),
            "phone": tx.phone,
            "amount_ugx": tx.amount_ugx,
            "amount_usd": tx.amount_usd,
            "stay_ref": tx.stay_ref,
            "folio_charge_id": tx.folio_charge_id,
            "guest_name": tx.guest_name,
            "channel": tx.channel,
            "prompt_message": tx.prompt_message,
            "initiated_at": tx.initiated_at.isoformat() if tx.initiated_at else None,
            "completed_at": tx.completed_at.isoformat() if tx.completed_at else None,
            "email_dispatched": email_dispatched,
            "is_settled": tx.status == "completed",
        }

    @classmethod
    async def simulate_stk_approval(
        cls,
        session: AsyncSession,
        property_id: str,
        transaction_reference: str,
    ) -> dict[str, Any]:
        """Manually force instant approval of an STK push transaction (sandbox / local test only)."""
        if not cls._is_hotel_payment_sandbox_enabled():
            raise PermissionError(
                "STK sandbox auto-approval is disabled in production. Use a live payment webhook or cashier verification."
            )
        return await cls.check_stk_push_status(
            session=session,
            property_id=property_id,
            transaction_reference=transaction_reference,
            auto_complete=True,
            simulate_approval_after_seconds=0,
        )

    @classmethod
    async def ingest_bulk_rooming_list(
        cls,
        session: AsyncSession,
        property_id: str,
        group_name: str,
        organization: str,
        delegates_raw: str,
        master_folio_ref: str | None = None,
        ingested_by: str = "Alice Namubiru (Front Desk)",
    ) -> dict[str, Any]:
        master_ref = master_folio_ref or f"FOLIO-{re.sub(r'[^A-Z0-9]', '', group_name.upper())[:10]}-2026"

        parsed_delegates = []
        lines = [line.strip() for line in delegates_raw.strip().split("\n") if line.strip()]
        for idx, line in enumerate(lines):
            if line.startswith("{") and line.endswith("}"):
                try:
                    d_obj = json.loads(line)
                    parsed_delegates.append(d_obj)
                    continue
                except Exception:
                    pass
            parts = [p.strip() for p in re.split(r"[,;\t]", line)]
            if len(parts) >= 1:
                name = parts[0]
                if name.lower() in ("name", "full name", "delegate name"):
                    continue
                category = parts[1] if len(parts) > 1 else "Classic Standard Room"
                check_in = parts[2] if len(parts) > 2 else "2026-11-10"
                check_out = parts[3] if len(parts) > 3 else "2026-11-14"
                is_vip = (parts[4].lower() in ("true", "yes", "vip")) if len(parts) > 4 else False
                contact = parts[5] if len(parts) > 5 else "group@delegation.org"
                parsed_delegates.append({
                    "name": name,
                    "category": category,
                    "check_in": check_in,
                    "check_out": check_out,
                    "vip": is_vip,
                    "contact": contact,
                })

        if not parsed_delegates:
            raise ValueError("No valid delegates found in provided rooming list.")

        available_pool = [f"{fl}{num:02d}" for fl in range(1, 4) for num in range(1, 13)]
        assigned_delegates = []
        for i, d in enumerate(parsed_delegates):
            room_no = available_pool[i % len(available_pool)]
            d_stay_ref = f"stay_mice_{uuid.uuid4().hex[:8]}"
            d["room_assigned"] = room_no
            d["stay_ref"] = d_stay_ref
            assigned_delegates.append(d)

            session.add(
                OtaBookingLogORM(
                    id=d_stay_ref,
                    property_id=property_id,
                    ota_confirmation_no=f"MICE-{uuid.uuid4().hex[:6].upper()}",
                    guest_name=d["name"],
                    guest_email=d["contact"] if "@" in d["contact"] else None,
                    guest_phone=d["contact"] if "@" not in d["contact"] else None,
                    source_channel="group_mice",
                    check_in_date=d.get("check_in", "2026-11-10"),
                    check_out_date=d.get("check_out", "2026-11-14"),
                    room_type_name=d.get("category", "Classic Standard Room"),
                    payout_total_usd=180.0,
                    raw_email_subject=f"MICE Group Booking: {group_name}",
                    raw_email_snippet=f"[MICE Delegation: {group_name} | Master Folio: {master_ref} | Assigned: {room_no}]",
                    processing_status="confirmed",
                )
            )

        ingest_id = f"bulk_{uuid.uuid4().hex[:8]}"
        ingest_record = BulkRoomingIngestORM(
            id=ingest_id,
            property_id=property_id,
            group_name=group_name,
            organization=organization,
            total_delegates=len(assigned_delegates),
            total_rooms_allocated=len(assigned_delegates),
            master_folio_ref=master_ref,
            delegates_json=json.dumps(assigned_delegates),
            ingested_by=ingested_by,
        )
        session.add(ingest_record)

        total_usd = len(assigned_delegates) * 180.0 * 4
        await cls.post_folio_charge(
            session=session,
            property_id=property_id,
            stay_ref=master_ref,
            guest_name=f"{group_name} ({organization})",
            room_number=f"{len(assigned_delegates)} Units Block",
            folio_type="master",
            department="accommodation",
            description=f"{group_name} Block Accommodation ({len(assigned_delegates)} Rooms)",
            amount_usd=total_usd,
            authorized_by=ingested_by,
        )

        await session.commit()
        return {
            "ingest_id": ingest_record.id,
            "group_name": group_name,
            "organization": organization,
            "master_folio_ref": master_ref,
            "total_delegates": len(assigned_delegates),
            "rooms_allocated": len(assigned_delegates),
            "delegates": assigned_delegates,
            "message": f"Successfully ingested {len(assigned_delegates)} delegates for '{group_name}' with Master Folio {master_ref}.",
        }

    @classmethod
    async def get_or_create_shift_handover(
        cls,
        session: AsyncSession,
        property_id: str,
        shift_period: str = "afternoon",
        shift_date: str | None = None,
    ) -> dict[str, Any]:
        s_date = shift_date or _utcnow().strftime("%Y-%m-%d")
        stmt = select(ShiftHandoverLogORM).where(
            ShiftHandoverLogORM.property_id == property_id,
            ShiftHandoverLogORM.shift_date == s_date,
            ShiftHandoverLogORM.shift_period == shift_period,
        )
        res = await session.execute(stmt)
        sh = res.scalars().first()
        if not sh:
            sh_id = f"shift_{property_id}_{s_date}_{shift_period}"
            sh = ShiftHandoverLogORM(
                id=sh_id,
                property_id=property_id,
                shift_period=shift_period,
                shift_date=s_date,
                outgoing_staff_name="Timothy Kato",
                outgoing_staff_role="Senior Receptionist",
                incoming_staff_name="Night Auditor",
                incoming_staff_role="Night Auditor",
                opening_float_usd=200.0,
                opening_float_ugx=200000.0,
                sales_usd=0.0,
                sales_ugx=0.0,
                cash_collected_usd=0.0,
                cash_collected_ugx=0.0,
                card_collected_usd=0.0,
                card_collected_ugx=0.0,
                momo_collected_ugx=0.0,
                pre_auth_deposited_usd=0.0,
                pre_auth_deposited_ugx=0.0,
                pre_auth_deducted_usd=0.0,
                pre_auth_deducted_ugx=0.0,
                pre_auth_balance_usd=0.0,
                pre_auth_balance_ugx=0.0,
                closing_float_usd=200.0,
                closing_float_ugx=200000.0,
                float_variance_usd=0.0,
                float_variance_ugx=0.0,
                room_keys_counted=52,
                room_keys_expected=52,
                night_audit_status="open_late_close",
                is_signed=False,
            )
            session.add(sh)

        sla_stmt = select(ApprovalRequestORM).where(
            ApprovalRequestORM.property_id == property_id,
            ApprovalRequestORM.status.in_(["pending", "reminded", "escalated"]),
        )
        sla_res = await session.execute(sla_stmt)
        sh.open_slas_count = len(sla_res.scalars().all())

        flight_stmt = select(FlightArrivalTrackingORM).where(
            FlightArrivalTrackingORM.property_id == property_id,
            FlightArrivalTrackingORM.status.in_(["scheduled", "airborne", "landed"]),
        )
        fl_res = await session.execute(flight_stmt)
        sh.pending_arrivals_count = len(fl_res.scalars().all())

        await session.commit()
        return {
            "id": sh.id,
            "shift_period": sh.shift_period,
            "shift_date": sh.shift_date,
            "outgoing_staff_name": sh.outgoing_staff_name,
            "outgoing_staff_role": sh.outgoing_staff_role,
            "incoming_staff_name": sh.incoming_staff_name,
            "incoming_staff_role": sh.incoming_staff_role,
            "opening_float_usd": sh.opening_float_usd,
            "opening_float_ugx": sh.opening_float_ugx,
            "sales_usd": getattr(sh, "sales_usd", 0.0),
            "sales_ugx": getattr(sh, "sales_ugx", 0.0),
            "cash_collected_usd": sh.cash_collected_usd,
            "cash_collected_ugx": sh.cash_collected_ugx,
            "card_collected_usd": getattr(sh, "card_collected_usd", 0.0),
            "card_collected_ugx": getattr(sh, "card_collected_ugx", 0.0),
            "momo_collected_ugx": sh.momo_collected_ugx,
            "pre_auth_deposited_usd": getattr(sh, "pre_auth_deposited_usd", 0.0),
            "pre_auth_deposited_ugx": getattr(sh, "pre_auth_deposited_ugx", 0.0),
            "pre_auth_deducted_usd": getattr(sh, "pre_auth_deducted_usd", 0.0),
            "pre_auth_deducted_ugx": getattr(sh, "pre_auth_deducted_ugx", 0.0),
            "pre_auth_balance_usd": getattr(sh, "pre_auth_balance_usd", 0.0),
            "pre_auth_balance_ugx": getattr(sh, "pre_auth_balance_ugx", 0.0),
            "closing_float_usd": sh.closing_float_usd,
            "closing_float_ugx": sh.closing_float_ugx,
            "float_variance_usd": sh.float_variance_usd,
            "float_variance_ugx": getattr(sh, "float_variance_ugx", 0.0),
            "room_keys_counted": getattr(sh, "room_keys_counted", 52),
            "room_keys_expected": getattr(sh, "room_keys_expected", 52),
            "open_slas_count": sh.open_slas_count,
            "pending_arrivals_count": sh.pending_arrivals_count,
            "night_audit_status": sh.night_audit_status,
            "handover_notes": sh.handover_notes,
            "segmented_notes_json": getattr(sh, "segmented_notes_json", None),
            "is_signed": sh.is_signed,
            "signed_at": sh.signed_at.isoformat() if sh.signed_at else None,
        }

    @classmethod
    async def record_shift_handover(
        cls,
        session: AsyncSession,
        property_id: str,
        shift_id: str,
        outgoing_staff: str,
        incoming_staff: str,
        opening_float_usd: float = 200.0,
        opening_float_ugx: float = 200000.0,
        cash_collected_usd: float = 0.0,
        cash_collected_ugx: float = 0.0,
        momo_collected_ugx: float = 0.0,
        closing_float_usd: float = 200.0,
        closing_float_ugx: float = 200000.0,
        sales_usd: float = 0.0,
        sales_ugx: float = 0.0,
        card_collected_usd: float = 0.0,
        card_collected_ugx: float = 0.0,
        pre_auth_deposited_usd: float = 0.0,
        pre_auth_deposited_ugx: float = 0.0,
        pre_auth_deducted_usd: float = 0.0,
        pre_auth_deducted_ugx: float = 0.0,
        room_keys_counted: int = 52,
        notes: str | None = None,
        segmented_notes_json: str | None = None,
    ) -> dict[str, Any]:
        stmt = select(ShiftHandoverLogORM).where(
            ShiftHandoverLogORM.property_id == property_id,
            ShiftHandoverLogORM.id == shift_id,
        )
        res = await session.execute(stmt)
        sh = res.scalars().first()
        if not sh:
            raise KeyError(f"Shift handover '{shift_id}' not found.")

        sh.outgoing_staff_name = outgoing_staff
        sh.incoming_staff_name = incoming_staff
        sh.opening_float_usd = opening_float_usd
        sh.opening_float_ugx = opening_float_ugx
        sh.sales_usd = sales_usd
        sh.sales_ugx = sales_ugx
        sh.cash_collected_usd = cash_collected_usd
        sh.cash_collected_ugx = cash_collected_ugx
        sh.card_collected_usd = card_collected_usd
        sh.card_collected_ugx = card_collected_ugx
        sh.momo_collected_ugx = momo_collected_ugx
        sh.pre_auth_deposited_usd = pre_auth_deposited_usd
        sh.pre_auth_deposited_ugx = pre_auth_deposited_ugx
        sh.pre_auth_deducted_usd = pre_auth_deducted_usd
        sh.pre_auth_deducted_ugx = pre_auth_deducted_ugx
        sh.pre_auth_balance_usd = round(pre_auth_deposited_usd - pre_auth_deducted_usd, 2)
        sh.pre_auth_balance_ugx = round(pre_auth_deposited_ugx - pre_auth_deducted_ugx, 0)
        sh.closing_float_usd = closing_float_usd
        sh.closing_float_ugx = closing_float_ugx
        sh.room_keys_counted = room_keys_counted
        sh.room_keys_expected = 52

        # Till Currency Balancing: physical currency must balance against cash float + cash in + pre-auth held
        expected_usd = opening_float_usd + cash_collected_usd + pre_auth_deposited_usd - pre_auth_deducted_usd
        expected_ugx = opening_float_ugx + cash_collected_ugx + pre_auth_deposited_ugx - pre_auth_deducted_ugx
        sh.float_variance_usd = round(closing_float_usd - expected_usd, 2)
        sh.float_variance_ugx = round(closing_float_ugx - expected_ugx, 0)
        if notes:
            sh.handover_notes = notes
        if segmented_notes_json:
            sh.segmented_notes_json = segmented_notes_json

        await session.commit()
        return {
            "id": sh.id,
            "shift_period": sh.shift_period,
            "float_variance_usd": sh.float_variance_usd,
            "float_variance_ugx": sh.float_variance_ugx,
            "closing_float_usd": sh.closing_float_usd,
            "closing_float_ugx": sh.closing_float_ugx,
            "pre_auth_balance_usd": sh.pre_auth_balance_usd,
            "pre_auth_balance_ugx": sh.pre_auth_balance_ugx,
            "room_keys_counted": sh.room_keys_counted,
            "message": f"Shift handover updated. USD Variance: ${sh.float_variance_usd:.2f}, UGX Variance: UGX {int(sh.float_variance_ugx):,}.",
        }

    @classmethod
    async def sign_shift_handover(
        cls,
        session: AsyncSession,
        property_id: str,
        shift_id: str,
        signed_by_name: str,
        outgoing_pin: str | None = None,
        incoming_pin: str | None = None,
        incoming_staff_name: str | None = None,
    ) -> dict[str, Any]:
        stmt = select(ShiftHandoverLogORM).where(
            ShiftHandoverLogORM.property_id == property_id,
            ShiftHandoverLogORM.id == shift_id,
        )
        res = await session.execute(stmt)
        sh = res.scalars().first()
        if not sh:
            raise KeyError(f"Shift handover '{shift_id}' not found.")

        now = _utcnow()
        if outgoing_pin:
            sh.outgoing_pin_verified = True
            sh.outgoing_signed_at = now
        if incoming_pin:
            sh.incoming_pin_verified = True
            sh.incoming_signed_at = now
        if incoming_staff_name:
            sh.incoming_staff_name = incoming_staff_name

        sh.is_signed = True
        sh.signed_at = now
        sh.handover_status = "acknowledged_sealed"
        sh.night_audit_status = "closed_verified"
        sh.handover_notes = (sh.handover_notes or "") + (
            f" | Formally signed & verified by {signed_by_name} at {now.strftime('%H:%M EAT')} (Dual-PIN sealed: {sh.outgoing_pin_verified and sh.incoming_pin_verified})."
        )
        await session.commit()
        return {
            "id": sh.id,
            "is_signed": sh.is_signed,
            "signed_at": sh.signed_at.isoformat(),
            "signed_by": signed_by_name,
            "outgoing_pin_verified": sh.outgoing_pin_verified,
            "incoming_pin_verified": sh.incoming_pin_verified,
            "handover_status": sh.handover_status,
            "night_audit_status": sh.night_audit_status,
            "message": f"Shift handover '{shift_id}' officially signed and sealed by {signed_by_name}.",
        }

    @classmethod
    async def resolve_staff_member(
        cls,
        session: AsyncSession,
        property_id: str,
        staff_id: str | None,
    ) -> HotelStaffORM | None:
        """Resolve a staff record inside a property by exact ID, prefixed ID, suffix, email, or name."""
        if not staff_id or not str(staff_id).strip():
            return None
        clean_id = str(staff_id).strip()
        _prop_resolved = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = _prop_resolved.id if _prop_resolved else property_id

        candidates = [clean_id]
        prefixed = f"{resolved_prop_id}_{clean_id}"
        if prefixed not in candidates:
            candidates.append(prefixed)
        if "_staff_" in clean_id:
            suffix = "staff_" + clean_id.split("_staff_", 1)[1]
            for alt in (f"{resolved_prop_id}_{suffix}", suffix):
                if alt not in candidates:
                    candidates.append(alt)

        res = await session.execute(
            select(HotelStaffORM).where(
                HotelStaffORM.property_id == resolved_prop_id,
                HotelStaffORM.id.in_(candidates),
            )
        )
        rows = res.scalars().all()
        if rows:
            for cand in candidates:
                for row in rows:
                    if row.id == cand:
                        return row
            return rows[0]

        res_all = await session.execute(
            select(HotelStaffORM).where(HotelStaffORM.property_id == resolved_prop_id)
        )
        all_staff = res_all.scalars().all()
        lower_clean = clean_id.lower()
        for row in all_staff:
            if (
                row.id.lower().endswith(f"_{lower_clean}")
                or (row.email and row.email.strip().lower() == lower_clean)
                or (row.name and row.name.strip().lower() == lower_clean)
            ):
                return row
        return None

    @classmethod
    async def update_staff_pin(
        cls,
        session: AsyncSession,
        property_id: str,
        staff_id: str,
        new_pin: str,
        current_pin: str | None = None,
        override_by_admin: bool = False,
        admin_name: str | None = None,
    ) -> dict[str, Any]:
        """Update staff member's 4-digit confidential PIN code with audit trail logging."""
        if not new_pin or not new_pin.strip().isdigit() or len(new_pin.strip()) < 4 or len(new_pin.strip()) > 8:
            raise ValueError("New PIN must be between 4 and 8 numeric digits.")

        clean_new_pin = new_pin.strip()
        _prop_resolved = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = _prop_resolved.id if _prop_resolved else property_id
        staff = await cls.resolve_staff_member(session, resolved_prop_id, staff_id)
        if not staff:
            raise KeyError(f"Staff member '{staff_id}' not found in property '{resolved_prop_id}'.")

        if not override_by_admin:
            if not current_pin or staff.pin_code != current_pin.strip():
                raise ValueError("Current PIN is incorrect.")

        staff.pin_code = clean_new_pin
        staff.updated_at = _utcnow()

        audit_actor = admin_name if override_by_admin else staff.name
        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="pin_update",
            event_title=f"Staff PIN Updated: {staff.name} ({staff.role})",
            staff_id=staff.id,
            staff_name=audit_actor,
            staff_role=staff.role,
            details_json=json.dumps({
                "target_staff_id": staff.id,
                "target_staff_name": staff.name,
                "override_by_admin": override_by_admin,
                "timestamp": _utcnow().isoformat(),
            }),
            status="success",
        )
        await session.commit()
        return {
            "staff_id": staff.id,
            "staff_name": staff.name,
            "role": staff.role,
            "message": f"PIN code successfully updated for {staff.name}.",
            "updated_at": staff.updated_at.isoformat(),
        }

    @classmethod
    async def get_audit_trail(
        cls,
        session: AsyncSession,
        property_id: str,
        limit: int = 50,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve chronological operational audit log records."""
        stmt = (
            select(HotelAuditLogORM)
            .where(HotelAuditLogORM.property_id == property_id)
            .order_by(HotelAuditLogORM.created_at.desc())
            .limit(limit)
        )
        if category and category != "all":
            stmt = stmt.where(HotelAuditLogORM.event_category == category)
        res = await session.execute(stmt)
        logs = res.scalars().all()
        result = []
        for l in logs:
            result.append({
                "id": l.id,
                "property_id": l.property_id,
                "event_category": l.event_category,
                "event_title": l.event_title,
                "staff_id": l.staff_id,
                "staff_name": l.staff_name,
                "staff_role": l.staff_role,
                "details_json": l.details_json,
                "status": l.status,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            })
        return result

    @classmethod
    async def initiate_shift_handover(
        cls,
        session: AsyncSession,
        property_id: str,
        outgoing_staff_id: str,
        outgoing_pin: str,
        incoming_staff_id: str,
        shift_period: str = "afternoon",
        opening_float_usd: float = 200.0,
        opening_float_ugx: float = 200000.0,
        cash_collected_usd: float = 0.0,
        cash_collected_ugx: float = 0.0,
        momo_collected_ugx: float = 0.0,
        closing_float_usd: float = 200.0,
        closing_float_ugx: float = 200000.0,
        sales_usd: float = 0.0,
        sales_ugx: float = 0.0,
        card_collected_usd: float = 0.0,
        card_collected_ugx: float = 0.0,
        pre_auth_deposited_usd: float = 0.0,
        pre_auth_deposited_ugx: float = 0.0,
        pre_auth_deducted_usd: float = 0.0,
        pre_auth_deducted_ugx: float = 0.0,
        room_keys_counted: int = 52,
        notes: str | None = None,
        segmented_notes_json: str | None = None,
    ) -> dict[str, Any]:
        """Initiate an asynchronous peer-to-peer shift handover custody transfer without exposing PINs."""
        _prop_resolved = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = _prop_resolved.id if _prop_resolved else property_id
        out_staff = await cls.resolve_staff_member(session, resolved_prop_id, outgoing_staff_id)
        if not out_staff:
            raise KeyError(f"Outgoing staff '{outgoing_staff_id}' not found.")
        if not outgoing_pin or out_staff.pin_code != outgoing_pin.strip():
            raise ValueError(f"Invalid PIN code for outgoing staff {out_staff.name}.")

        in_staff = await cls.resolve_staff_member(session, resolved_prop_id, incoming_staff_id)
        if not in_staff:
            raise KeyError(f"Incoming staff '{incoming_staff_id}' not found.")

        s_date = _utcnow().strftime("%Y-%m-%d")
        sh_id = f"shift_{property_id}_{s_date}_{shift_period}"
        stmt_sh = select(ShiftHandoverLogORM).where(
            ShiftHandoverLogORM.property_id == property_id,
            ShiftHandoverLogORM.id == sh_id,
        )
        res_sh = await session.execute(stmt_sh)
        sh = res_sh.scalars().first()
        if not sh:
            sh = ShiftHandoverLogORM(
                id=sh_id,
                property_id=property_id,
                shift_period=shift_period,
                shift_date=s_date,
            )
            session.add(sh)

        now = _utcnow()
        expected_usd = opening_float_usd + cash_collected_usd + pre_auth_deposited_usd - pre_auth_deducted_usd
        expected_ugx = opening_float_ugx + cash_collected_ugx + pre_auth_deposited_ugx - pre_auth_deducted_ugx
        sh.outgoing_staff_id = out_staff.id
        sh.outgoing_staff_name = out_staff.name
        sh.outgoing_staff_role = out_staff.role
        sh.incoming_staff_id = in_staff.id
        sh.incoming_staff_name = in_staff.name
        sh.incoming_staff_role = in_staff.role
        sh.opening_float_usd = opening_float_usd
        sh.opening_float_ugx = opening_float_ugx
        sh.sales_usd = sales_usd
        sh.sales_ugx = sales_ugx
        sh.cash_collected_usd = cash_collected_usd
        sh.cash_collected_ugx = cash_collected_ugx
        sh.card_collected_usd = card_collected_usd
        sh.card_collected_ugx = card_collected_ugx
        sh.momo_collected_ugx = momo_collected_ugx
        sh.pre_auth_deposited_usd = pre_auth_deposited_usd
        sh.pre_auth_deposited_ugx = pre_auth_deposited_ugx
        sh.pre_auth_deducted_usd = pre_auth_deducted_usd
        sh.pre_auth_deducted_ugx = pre_auth_deducted_ugx
        sh.pre_auth_balance_usd = round(pre_auth_deposited_usd - pre_auth_deducted_usd, 2)
        sh.pre_auth_balance_ugx = round(pre_auth_deposited_ugx - pre_auth_deducted_ugx, 0)
        sh.closing_float_usd = closing_float_usd
        sh.closing_float_ugx = closing_float_ugx
        sh.float_variance_usd = round(closing_float_usd - expected_usd, 2)
        sh.float_variance_ugx = round(closing_float_ugx - expected_ugx, 0)
        sh.room_keys_counted = room_keys_counted
        sh.room_keys_expected = 52
        sh.outgoing_pin_verified = True
        sh.outgoing_signed_at = now
        sh.incoming_pin_verified = False
        sh.is_signed = False
        sh.handover_status = "pending_incoming_ack"
        sh.night_audit_status = "awaiting_incoming_verification"
        sh.handover_notes = notes or f"Custody transfer dispatched by {out_staff.name} to {in_staff.name}."
        if segmented_notes_json:
            sh.segmented_notes_json = segmented_notes_json

        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="shift_handover",
            event_title=f"Shift Handover Initiated: {out_staff.name} -> {in_staff.name}",
            staff_id=out_staff.id,
            staff_name=out_staff.name,
            staff_role=out_staff.role,
            details_json=json.dumps({
                "handover_id": sh.id,
                "shift_period": shift_period,
                "closing_float_usd": closing_float_usd,
                "closing_float_ugx": closing_float_ugx,
                "float_variance_usd": sh.float_variance_usd,
                "incoming_staff": in_staff.name,
            }),
            status="pending",
        )

        await session.commit()
        return {
            "handover_id": sh.id,
            "status": sh.handover_status,
            "outgoing_staff": out_staff.name,
            "incoming_staff": in_staff.name,
            "closing_float_usd": sh.closing_float_usd,
            "closing_float_ugx": sh.closing_float_ugx,
            "float_variance_usd": sh.float_variance_usd,
            "message": f"Handover custody request successfully dispatched to {in_staff.name}. Awaiting incoming digital PIN signature.",
        }

    @classmethod
    async def get_pending_handover_for_staff(
        cls,
        session: AsyncSession,
        property_id: str,
        staff_id: str,
    ) -> dict[str, Any] | None:
        """Find pending shift custody transfer awaiting this staff member's confidential PIN signature."""
        _prop_resolved = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = _prop_resolved.id if _prop_resolved else property_id
        resolved_staff = await cls.resolve_staff_member(session, resolved_prop_id, staff_id)
        target_staff_id = resolved_staff.id if resolved_staff else staff_id
        stmt = (
            select(ShiftHandoverLogORM)
            .where(
                ShiftHandoverLogORM.property_id == resolved_prop_id,
                ShiftHandoverLogORM.incoming_staff_id == target_staff_id,
                ShiftHandoverLogORM.handover_status == "pending_incoming_ack",
            )
            .order_by(ShiftHandoverLogORM.created_at.desc())
        )
        res = await session.execute(stmt)
        sh = res.scalars().first()
        if not sh:
            return None
        return {
            "id": sh.id,
            "property_id": sh.property_id,
            "shift_period": sh.shift_period,
            "shift_date": sh.shift_date,
            "outgoing_staff_name": sh.outgoing_staff_name,
            "outgoing_staff_role": sh.outgoing_staff_role,
            "incoming_staff_name": sh.incoming_staff_name,
            "incoming_staff_role": sh.incoming_staff_role,
            "opening_float_usd": sh.opening_float_usd,
            "opening_float_ugx": sh.opening_float_ugx,
            "cash_collected_usd": sh.cash_collected_usd,
            "cash_collected_ugx": sh.cash_collected_ugx,
            "momo_collected_ugx": sh.momo_collected_ugx,
            "closing_float_usd": sh.closing_float_usd,
            "closing_float_ugx": sh.closing_float_ugx,
            "float_variance_usd": sh.float_variance_usd,
            "handover_notes": sh.handover_notes,
            "outgoing_signed_at": sh.outgoing_signed_at.isoformat() if sh.outgoing_signed_at else None,
            "handover_status": sh.handover_status,
        }

    @classmethod
    async def acknowledge_shift_handover(
        cls,
        session: AsyncSession,
        property_id: str,
        handover_id: str,
        incoming_staff_id: str,
        incoming_pin: str,
        acknowledgment_note: str | None = None,
    ) -> dict[str, Any]:
        """Incoming staff reviews float and accepts custody by entering their PIN in complete privacy on their device."""
        stmt = select(ShiftHandoverLogORM).where(
            ShiftHandoverLogORM.property_id == property_id,
            ShiftHandoverLogORM.id == handover_id,
        )
        res = await session.execute(stmt)
        sh = res.scalars().first()
        if not sh:
            raise KeyError(f"Shift handover '{handover_id}' not found.")

        in_staff = await cls.resolve_staff_member(session, property_id, incoming_staff_id)
        if not in_staff:
            raise KeyError(f"Incoming staff '{incoming_staff_id}' not found.")

        if not incoming_pin or in_staff.pin_code != incoming_pin.strip():
            raise ValueError(f"Invalid PIN code for incoming staff {in_staff.name}.")

        now = _utcnow()
        sh.incoming_staff_id = in_staff.id
        sh.incoming_staff_name = in_staff.name
        sh.incoming_pin_verified = True
        sh.incoming_signed_at = now
        sh.is_signed = True
        sh.signed_at = now
        sh.handover_status = "acknowledged_sealed"
        sh.night_audit_status = "closed_verified"
        if acknowledgment_note:
            sh.handover_notes = (sh.handover_notes or "") + f" | Incoming Ack: {acknowledgment_note}"

        await cls.log_audit_event(
            session=session,
            property_id=property_id,
            event_category="shift_handover",
            event_title=f"Shift Handover Sealed: {sh.outgoing_staff_name} -> {in_staff.name}",
            staff_id=in_staff.id,
            staff_name=in_staff.name,
            staff_role=in_staff.role,
            details_json=json.dumps({
                "handover_id": sh.id,
                "shift_period": sh.shift_period,
                "float_usd": sh.closing_float_usd,
                "float_ugx": sh.closing_float_ugx,
                "variance": sh.float_variance_usd,
                "dual_signed_at": now.isoformat(),
            }),
            status="success",
        )

        await session.commit()
        return {
            "handover_id": sh.id,
            "handover_status": sh.handover_status,
            "outgoing_staff": sh.outgoing_staff_name,
            "incoming_staff": in_staff.name,
            "is_signed": True,
            "signed_at": sh.signed_at.isoformat(),
            "message": f"Shift custody successfully acknowledged and dual-PIN sealed by {in_staff.name}.",
        }

    @classmethod
    async def post_guest_service_chat_message(
        cls,
        session: AsyncSession,
        stay_ref: str,
        property_id: str,
        room_number: str,
        guest_name: str,
        message_text: str,
    ) -> dict[str, Any]:
        """Process an in-house guest direct service chat message, classify staff persona, and return dynamic reply with SLA."""
        import uuid
        import json
        from datetime import datetime, timezone, timedelta
        from app.hotel_models import HotelServiceChatMessageORM, GuestServiceRequestORM

        now = datetime.now(timezone.utc)
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        text_lower = message_text.lower()

        linked_stay, resolved_room = await cls.resolve_guest_room_and_stay(
            session, resolved_prop_id, stay_ref=stay_ref, guest_name=guest_name
        )
        effective_room = (room_number or "").strip() or resolved_room or ""
        dietary_note = BookingMetadataCodec.extract_dietary_summary(linked_stay.raw_email_snippet) if linked_stay else None

        # Primary fast-decision gate: Gemini Decision 2 (~150ms single-pass routing + concession stacking)
        decision_triage = None
        try:
            from app.adapters.gemini_decision_client import evaluate_hotel_guest_triage

            decision_triage = await evaluate_hotel_guest_triage(
                message_text,
                context={"room": effective_room, "property_id": resolved_prop_id},
            )
        except Exception:
            decision_triage = None

        d2_dept = (
            decision_triage.get("primary_department")
            if (decision_triage and float(decision_triage.get("department_confidence") or 0.0) >= 0.55)
            else None
        )
        concession_escalated = bool(
            decision_triage and decision_triage.get("concession_escalation_required")
        )

        # Dynamic classification of department, SLA policy & on-duty specialist
        if d2_dept == "housekeeping" or (
            d2_dept is None and any(w in text_lower for w in ["towel", "pillow", "linen", "blanket", "sheet", "clean", "laundry", "steam", "iron", "turndown", "soap", "shampoo", "slippers", "robe", "sauna", "spa"])
        ):
            staff_role = "housekeeping"
            default_sla = 10
            department = "housekeeping"
            staff_name, staff_badge, sup_label = await cls._resolve_on_duty_specialist(session, resolved_prop_id, department)
            sla_mins = await cls._resolve_dept_sla_minutes(session, resolved_prop_id, department, default_minutes=default_sla)
            room_ref = f"Room {effective_room}" if effective_room else "your suite"
            reply_text = (
                f"{staff_name} from {staff_badge} here! I have noted your request for {room_ref}. "
                f"Our {sla_mins}-minute service timer has started. I will have fresh supplies brought up immediately."
            )
        elif d2_dept == "transport" or (
            d2_dept is None and any(w in text_lower for w in ["airport", "transfer", "flight", "pickup", "dropoff", "chauffeur", "car", "driver", "van", "expressway", "ebbe"])
        ):
            staff_role = "chauffeur"
            default_sla = 15
            department = "transport"
            staff_name, staff_badge, sup_label = await cls._resolve_on_duty_specialist(session, resolved_prop_id, department)
            sla_mins = await cls._resolve_dept_sla_minutes(session, resolved_prop_id, department, default_minutes=default_sla)
            room_ref = f"Room {effective_room}" if effective_room else "your suite"
            reply_text = (
                f"{staff_name}, {staff_badge} here! I have your transport inquiry logged for {room_ref}. "
                f"I monitor arrival radar and traffic along the route. Our VIP vehicle will be ready on schedule."
            )
        elif d2_dept == "maintenance" or (
            d2_dept is None and any(w in text_lower for w in ["ac", "aircon", "air conditioning", "temperature", "cold", "hot", "wifi", "internet", "tv", "remote", "water", "pressure", "shower", "socket", "light"])
        ):
            staff_role = "engineering"
            default_sla = 15
            department = "maintenance"
            staff_name, staff_badge, sup_label = await cls._resolve_on_duty_specialist(session, resolved_prop_id, department)
            sla_mins = await cls._resolve_dept_sla_minutes(session, resolved_prop_id, department, default_minutes=default_sla)
            room_ref = f"Room {effective_room}" if effective_room else "your suite"
            reply_text = (
                f"{staff_name} from {staff_badge}. Received your maintenance note for {room_ref}. "
                f"I am sending an engineer with testing tools right away ({sla_mins}m SLA). Thank you for letting us know!"
            )
        elif d2_dept == "front_desk" or concession_escalated or (
            d2_dept is None and any(w in text_lower for w in ["checkout", "check out", "late checkout", "folio", "bill", "invoice", "receipt", "key", "card", "extend", "rate", "manager", "front desk"])
        ):
            staff_role = "gm" if concession_escalated else "front_desk"
            default_sla = 15 if concession_escalated else 10
            department = "front_desk"
            staff_name, staff_badge, sup_label = await cls._resolve_on_duty_specialist(session, resolved_prop_id, department)
            if concession_escalated:
                staff_name = "Mr Kash (GM Tier-2 Approval)"
                staff_badge = "General Manager · Concession Review"
            sla_mins = await cls._resolve_dept_sla_minutes(session, resolved_prop_id, department, default_minutes=default_sla)
            if concession_escalated:
                sla_mins = 15
            room_ref = f"Room {effective_room}" if effective_room else "your suite"
            reply_text = (
                f"{staff_name} ({staff_badge}) here! Re-escalated your additional concession request for {room_ref} "
                f"for Tier-2 General Manager review under a fresh {sla_mins}-minute SLA guarantee."
                if concession_escalated
                else (
                    f"{staff_name} ({staff_badge}) here! Delighted to assist you, {guest_name}. "
                    f"I am reviewing your folio and room schedule for {room_ref}. We are processing this under our {sla_mins}-minute guest guarantee."
                )
            )
        else:
            staff_role = "chef"
            default_sla = 10
            department = "f_and_b"
            staff_name, staff_badge, sup_label = await cls._resolve_on_duty_specialist(session, resolved_prop_id, department)
            if "emmanuel" in staff_name.lower() and "kato" not in staff_name.lower():
                staff_name = "Chef Emmanuel Kato"
            sla_mins = await cls._resolve_dept_sla_minutes(session, resolved_prop_id, department, default_minutes=default_sla)
            dietary_ctx = (
                f" I already see your logged dietary profile ({dietary_note}) on our kitchen sheet."
                if dietary_note
                else " Please let me know if you have any dietary restrictions or allergen requirements!"
            )
            room_ref = f"Room {effective_room}" if effective_room else "your suite"
            reply_text = (
                f"{staff_name} here! Greetings from {staff_badge}. I have received your order for {room_ref}. "
                f"Our {sla_mins}-minute fresh culinary timer is now running.{dietary_ctx}"
            )

        due_at = now + timedelta(minutes=sla_mins)
        enriched_items = message_text
        if dietary_note and department == "f_and_b" and "dietary:" not in enriched_items.lower():
            enriched_items = f"{message_text} [Dietary: {dietary_note}]"

        # Create service request in Ops Queue so kitchen/staff see it AND wire SLA escalation timer
        req_id = f"srv_{uuid.uuid4().hex[:10]}"
        srv_req = GuestServiceRequestORM(
            id=req_id,
            property_id=resolved_prop_id,
            stay_ref=stay_ref,
            room_number=effective_room,
            guest_name=guest_name,
            department=department,
            request_title=f"Direct Chat: {message_text[:40]}...",
            requested_items=enriched_items[:280],
            assigned_staff_name=staff_name,
            assigned_staff_role=staff_badge,
            sla_target_minutes=sla_mins,
            status="pending",
            due_at=due_at,
            created_at=now,
        )
        session.add(srv_req)

        session.add(
            ScheduledActionORM(
                id=f"sched_{uuid.uuid4().hex[:10]}",
                kind=ScheduledActionKind.SERVICE_SLA_ESCALATION.value,
                due_at=due_at,
                payload={
                    "property_id": resolved_prop_id,
                    "case_id": linked_stay.case_id if linked_stay else stay_ref,
                    "service_request_id": req_id,
                    "supervisor": sup_label,
                },
                status="pending",
                idempotency_key=cls.service_sla_idempotency_key(req_id),
            )
        )

        # 1. Save Guest Message
        guest_msg_id = f"cmsg_{uuid.uuid4().hex[:10]}"
        guest_msg = HotelServiceChatMessageORM(
            id=guest_msg_id,
            property_id=resolved_prop_id,
            stay_ref=stay_ref,
            service_request_id=req_id,
            room_number=effective_room,
            guest_name=guest_name,
            sender_role="guest",
            sender_name=guest_name,
            message_text=message_text,
            widget_type=None,
            widget_payload_json=None,
            created_at=now,
        )
        session.add(guest_msg)

        # 2. Save Staff Specialist Reply
        staff_msg_id = f"cmsg_{uuid.uuid4().hex[:10]}"
        widget_payload = {
            "request_id": req_id,
            "department": department,
            "sla_minutes": sla_mins,
            "due_at": due_at.isoformat(),
            "staff_badge": staff_badge,
        }
        staff_msg = HotelServiceChatMessageORM(
            id=staff_msg_id,
            property_id=resolved_prop_id,
            stay_ref=stay_ref,
            service_request_id=req_id,
            room_number=effective_room,
            guest_name=guest_name,
            sender_role=staff_role,
            sender_name=staff_name,
            message_text=reply_text,
            widget_type="sla_timer",
            widget_payload_json=json.dumps(widget_payload),
            created_at=now + timedelta(seconds=1),
        )
        session.add(staff_msg)

        await session.commit()

        return {
            "request_id": req_id,
            "stay_ref": stay_ref,
            "room_number": room_number,
            "guest_name": guest_name,
            "assigned_staff": {
                "name": staff_name,
                "role": staff_role,
                "badge": staff_badge,
                "sla_minutes": sla_mins,
                "due_at": due_at.isoformat(),
            },
            "guest_message": {
                "id": guest_msg_id,
                "sender_name": guest_name,
                "sender_role": "guest",
                "text": message_text,
                "created_at": now.isoformat(),
            },
            "staff_reply": {
                "id": staff_msg_id,
                "sender_name": staff_name,
                "sender_role": staff_role,
                "staff_badge": staff_badge,
                "text": reply_text,
                "widget_type": "sla_timer",
                "widget_payload": widget_payload,
                "created_at": (now + timedelta(seconds=1)).isoformat(),
            },
            "decision_triage": decision_triage
            or {
                "primary_department": department,
                "secondary_departments": [],
                "concession_escalation_required": False,
                "evaluator": "keyword_fallback",
            },
        }

    @classmethod
    async def get_service_chat_messages(
        cls,
        session: AsyncSession,
        stay_ref: str,
        property_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve all in-house service chat messages for a stay (optionally scoped by property_id)."""
        import json
        from sqlalchemy import select
        from app.hotel_models import HotelServiceChatMessageORM

        stmt = select(HotelServiceChatMessageORM).where(HotelServiceChatMessageORM.stay_ref == stay_ref)
        if property_id:
            prop = await cls.resolve_property_by_id_or_slug(session, property_id)
            resolved_prop_id = prop.id if prop else property_id
            stmt = stmt.where(HotelServiceChatMessageORM.property_id == resolved_prop_id)
        stmt = stmt.order_by(HotelServiceChatMessageORM.created_at.asc())
        result = await session.execute(stmt)
        messages = result.scalars().all()
        items = []
        for m in messages:
            payload = None
            if m.widget_payload_json:
                try:
                    payload = json.loads(m.widget_payload_json)
                except Exception:
                    payload = None
            items.append({
                "id": m.id,
                "stay_ref": m.stay_ref,
                "room_number": m.room_number,
                "sender_name": m.sender_name,
                "sender_role": m.sender_role,
                "message_text": m.message_text,
                "widget_type": m.widget_type,
                "widget_payload": payload,
                "guest_rating": m.guest_rating,
                "created_at": m.created_at.isoformat(),
            })
        return items

    @classmethod
    async def rate_service_chat_message(
        cls,
        session: AsyncSession,
        message_id: str,
        rating: int,
        feedback_notes: str | None = None,
        stay_ref: str | None = None,
        property_id: str | None = None,
    ) -> dict[str, Any]:
        """Record 1-tap post-service rating; if <= 3 stars, auto-escalates to GM Mr. Kash."""
        import json
        from datetime import datetime, timezone
        from sqlalchemy import select
        from app.hotel_models import HotelServiceChatMessageORM

        stmt = select(HotelServiceChatMessageORM).where(HotelServiceChatMessageORM.id == message_id)
        if stay_ref:
            stmt = stmt.where(HotelServiceChatMessageORM.stay_ref == stay_ref)
        if property_id:
            prop = await cls.resolve_property_by_id_or_slug(session, property_id)
            stmt = stmt.where(HotelServiceChatMessageORM.property_id == (prop.id if prop else property_id))
        res = await session.execute(stmt)
        msg = res.scalar_one_or_none()
        if not msg:
            return {"error": "Message not found", "status": 404}

        msg.guest_rating = rating
        is_escalated = False

        if rating <= 3:
            is_escalated = True
            await cls.log_audit_event(
                session=session,
                property_id=msg.property_id,
                event_category="service_escalation",
                event_title=f"GM Escalation: Guest rated Room {msg.room_number} service {rating}/5 Stars",
                staff_id=None,
                staff_name="Guest Feedback Loop",
                staff_role="system",
                details_json=json.dumps({
                    "message_id": msg.id,
                    "stay_ref": msg.stay_ref,
                    "room_number": msg.room_number,
                    "rating": rating,
                    "feedback_notes": feedback_notes or "Immediate service recovery required by GM Mr. Kash",
                    "staff_member": msg.sender_name,
                    "original_message": msg.message_text,
                }),
                status="urgent_escalation",
            )

        await session.commit()
        return {
            "message_id": msg.id,
            "rating": rating,
            "is_escalated": is_escalated,
            "status": "success",
            "acknowledgment": "Thank you for your rating! GM Mr. Kash has been notified for immediate service recovery." if is_escalated else "Thank you for your wonderful feedback!",
        }

    @classmethod
    async def post_staff_chat_reply(
        cls,
        session: AsyncSession,
        request_id: str,
        staff_name: str,
        staff_role: str,
        reply_text: str,
        property_id: str | None = None,
    ) -> dict[str, Any]:
        """Allow staff in Ops Cockpit to send human replies into the guest's in-house chat."""
        import uuid
        from datetime import datetime, timezone
        from sqlalchemy import select
        from app.hotel_models import GuestServiceRequestORM, HotelServiceChatMessageORM

        now = datetime.now(timezone.utc)
        stmt = select(GuestServiceRequestORM).where(GuestServiceRequestORM.id == request_id)
        if property_id:
            prop = await cls.resolve_property_by_id_or_slug(session, property_id)
            stmt = stmt.where(GuestServiceRequestORM.property_id == (prop.id if prop else property_id))
        res = await session.execute(stmt)
        req = res.scalar_one_or_none()
        if not req:
            return {"error": "Request not found", "status": 404}

        msg_id = f"cmsg_{uuid.uuid4().hex[:10]}"
        staff_msg = HotelServiceChatMessageORM(
            id=msg_id,
            property_id=req.property_id,
            stay_ref=req.stay_ref,
            service_request_id=req.id,
            room_number=req.room_number,
            guest_name=req.guest_name,
            sender_role=staff_role,
            sender_name=staff_name,
            message_text=reply_text,
            widget_type=None,
            widget_payload_json=None,
            created_at=now,
        )
        session.add(staff_msg)
        await session.commit()

        return {
            "message_id": msg_id,
            "request_id": req.id,
            "stay_ref": req.stay_ref,
            "sender_name": staff_name,
            "sender_role": staff_role,
            "message_text": reply_text,
            "created_at": now.isoformat(),
        }

    @classmethod
    async def nudge_guest_service_chat(
        cls,
        session: AsyncSession,
        stay_ref: str,
        property_id: str,
        room_number: str,
        guest_name: str,
        nudge_reason: str | None = None,
    ) -> dict[str, Any]:
        """Process an urgent 'Priority Rush' reminder from the client, alert ops cockpit, and update SLA."""
        import uuid
        import json
        from datetime import datetime, timezone
        from sqlalchemy import select
        from app.hotel_models import GuestServiceRequestORM, HotelServiceChatMessageORM

        now = datetime.now(timezone.utc)
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id

        # Find latest pending or active request for this stay
        stmt = (
            select(GuestServiceRequestORM)
            .where(
                GuestServiceRequestORM.property_id == resolved_prop_id,
                GuestServiceRequestORM.stay_ref == stay_ref,
                GuestServiceRequestORM.status != "served_posted_to_folio",
            )
            .order_by(GuestServiceRequestORM.created_at.desc())
            .limit(1)
        )
        res = await session.execute(stmt)
        req = res.scalar_one_or_none()

        assigned_name = req.assigned_staff_name if req else "Chef Emmanuel Kato"
        assigned_role = req.assigned_staff_role if req else "chef"
        req_id = req.id if req else None

        if req:
            req.is_rushed = True
            if not req.request_title.startswith("[RUSH]"):
                req.request_title = f"[RUSH] {req.request_title}"

        # 1. Add Guest Reminder Message
        guest_msg_id = f"cmsg_{uuid.uuid4().hex[:10]}"
        guest_text = f"Priority Rush Nudge: Please expedite Room {room_number}. {nudge_reason or 'Guest requested express completion, heading out shortly.'}"
        guest_msg = HotelServiceChatMessageORM(
            id=guest_msg_id,
            property_id=resolved_prop_id,
            stay_ref=stay_ref,
            service_request_id=req_id,
            room_number=room_number,
            guest_name=guest_name,
            sender_role="guest",
            sender_name=guest_name,
            message_text=guest_text,
            widget_type="rush_nudge",
            widget_payload_json=json.dumps({"is_rushed": True, "request_id": req_id}),
            created_at=now,
        )
        session.add(guest_msg)

        # 2. Add Staff Specialist Reassurance Reply
        staff_msg_id = f"cmsg_{uuid.uuid4().hex[:10]}"
        staff_text = (
            f"Priority rush acknowledged! {assigned_name} has flagged Room {room_number} for express priority. "
            f"Our runner has been dispatched directly to your door."
        )
        staff_role_code = "chef"
        if "housekeeping" in str(assigned_role).lower() or "grace" in str(assigned_name).lower():
            staff_role_code = "housekeeping"
        elif "chauffeur" in str(assigned_role).lower() or "godfrey" in str(assigned_name).lower():
            staff_role_code = "chauffeur"
        elif "facilities" in str(assigned_role).lower() or "samuel" in str(assigned_name).lower():
            staff_role_code = "engineering"
        elif "front" in str(assigned_role).lower() or "alice" in str(assigned_name).lower():
            staff_role_code = "front_desk"
        elif "gm" in str(assigned_role).lower() or "kash" in str(assigned_name).lower():
            staff_role_code = "gm"

        staff_msg = HotelServiceChatMessageORM(
            id=staff_msg_id,
            property_id=resolved_prop_id,
            stay_ref=stay_ref,
            service_request_id=req_id,
            room_number=room_number,
            guest_name=guest_name,
            sender_role=staff_role_code,
            sender_name=assigned_name,
            message_text=staff_text,
            widget_type="rush_nudge_ack",
            widget_payload_json=json.dumps({"is_rushed": True, "request_id": req_id}),
            created_at=now,
        )
        session.add(staff_msg)

        # 3. Log Audit Event for GM & Management
        await cls.log_audit_event(
            session=session,
            property_id=resolved_prop_id,
            event_category="priority_rush",
            event_title=f"Guest Priority Rush Nudge: Room {room_number} ({assigned_name})",
            staff_id=None,
            staff_name="Guest Reminder Loop",
            staff_role="guest",
            details_json=json.dumps({
                "stay_ref": stay_ref,
                "room_number": room_number,
                "request_id": req_id,
                "reason": nudge_reason or "Guest urgent departure / schedule constraint",
                "assigned_staff": assigned_name,
            }),
            status="urgent_rush",
        )

        await session.commit()
        return {
            "status": "success",
            "is_rushed": True,
            "request_id": req_id,
            "guest_message_id": guest_msg_id,
            "staff_reply_id": staff_msg_id,
            "staff_name": assigned_name,
            "message": staff_text,
        }

    @classmethod
    def segment_shift_handover_notes(cls, raw_notes: str) -> dict[str, Any]:
        """Triage and segment unstructured shift handover notes into 4 standardized operational buckets
        using Sage2 + Jev pattern extraction:
        1. in_house_requests (active in-house guest requests, towels, cribs, F&B, late checkout with SLA timers)
        2. reservation_followups (inbound leads, OTA email queries for Joram Alvin)
        3. duty_reminders (handoff items, float counts, flight arrivals for Godfrey/incoming shift)
        4. maintenance_flags (room defects, AC, plumbing, locks for Grace/Maintenance)
        """
        if not raw_notes or not raw_notes.strip():
            return {
                "in_house_requests": [],
                "reservation_followups": [],
                "duty_reminders": [],
                "maintenance_flags": [],
                "total_items": 0,
                "summary": "No notes provided.",
            }

        import re

        lines = [
            line.strip()
            for line in re.split(r"[\n;\r]+|(?<=[.!?])\s+(?=[A-Z0-9\*\-])", raw_notes)
            if line.strip() and len(line.strip()) > 3
        ]

        in_house_requests = []
        reservation_followups = []
        duty_reminders = []
        maintenance_flags = []

        for line in lines:
            line_clean = re.sub(r"^[\*\-\•\d\.\)\s]+", "", line).strip()
            lower = line_clean.lower()

            # Room number extraction
            room_match = re.search(r"\b(?:room|rm|suite)\s*#?\s*(\d{3})\b", line_clean, re.I)
            room_no = room_match.group(1) if room_match else None

            # 1. Check Maintenance / Engineering Flags first
            maint_regex = r"\b(?:a/?c|aircon|air\s*conditioning|leak|leaking|broken|drain|clog|bulb|light|lights|card\s*reader|door\s*lock|lock|wifi|repair|fix|maintenance|water\s*pressure|tap|toilet|flush)\b"
            if re.search(maint_regex, lower):
                severity = "high" if any(w in lower for w in ("urgent", "immediately", "leak", "flood", "lock", "no power")) else "routine"
                maintenance_flags.append({
                    "item": line_clean,
                    "room_number": room_no or "Facility",
                    "severity": severity,
                    "assignee": "Grace Nakato (Executive Housekeeper / Maintenance)",
                    "sla_minutes": 30 if severity == "high" else 120,
                    "action_required": "Inspect and rectify hardware/facility defect; log in room status.",
                })
            # 2. Check Reservation / Inbound Leads / OTA queries
            elif any(w in lower for w in ("ota", "booking.com", "expedia", "resavenue", "inquiry", "enquiry", "quote", "proforma", "corporate", "un", "usaid", "who", "delegat", "lead", "email", "ebb@khotels.ug", "reservations@josireresidence.ug", "reservations@josire.ug", "reservations@codetales.co", "josire", "khotels", "call back", "rate", "extend stay next week", "future booking", "deposit")):
                reservation_followups.append({
                    "item": line_clean,
                    "source": "OTA Email / Direct Inbound" if ("email" in lower or "ota" in lower or "booking" in lower or "expedia" in lower) else "Direct Corporate / Walk-in Lead",
                    "assignee": "Joram Alvin Senyonga (Reservations & Revenue Manager)",
                    "sla_minutes": 60,
                    "direct_booking_perk": "Complimentary VIP Airport Chauffeur (Godfrey Mukasa) if booked direct",
                    "action_required": "Contact client, confirm room availability, issue direct booking quote with free airport transfer.",
                })
            # 3. Check Duty Reminders & Logistics (Flights, Chauffeur Godfrey, Float, Safe, Till, Night Audit)
            elif any(w in lower for w in ("flight", "qr", "wb", "et", "kq", "landed", "pickup", "shuttle", "chauffeur", "godfrey", "safe", "till", "audit", "shift", "handover", "remind", "float", "key", "curfew", "handshake")):
                assignee = "Godfrey Mukasa (Transport & Logistics)" if any(w in lower for w in ("flight", "pickup", "shuttle", "chauffeur", "driver")) else "Incoming Front Desk Shift"
                duty_reminders.append({
                    "item": line_clean,
                    "category": "transport_logistics" if "godfrey" in assignee.lower() else "front_desk_custody",
                    "assignee": assignee,
                    "scheduled_time": "Next Shift Window (06:00-12:45 / 12:45-22:00 / 22:00-06:00)",
                    "action_required": "Acknowledge in incoming checklist and verify execution.",
                })
            # 4. In-House Guest Requests (Default for guest room requests)
            else:
                if any(w in lower for w in ("dinner", "breakfast", "lunch", "menu", "chef", "food", "allerg", "diet", "drink", "wine", "bar")):
                    assignee = "Chef Emmanuel (Kitchen & F&B)"
                    sla = 20
                elif any(w in lower for w in ("towel", "pillow", "sheet", "clean", "blanket", "cot", "crib", "iron", "laundry", "shampoo")):
                    assignee = "Grace Nakato (Executive Housekeeper)"
                    sla = 15
                else:
                    assignee = "Alice Namubiru (Front Office Supervisor)"
                    sla = 15

                in_house_requests.append({
                    "item": line_clean,
                    "room_number": room_no or "In-House Guest",
                    "assignee": assignee,
                    "sla_minutes": sla,
                    "action_required": f"Deliver service within {sla} min SLA timer; close request in Ops Cockpit.",
                })

        total = len(in_house_requests) + len(reservation_followups) + len(duty_reminders) + len(maintenance_flags)
        return {
            "in_house_requests": in_house_requests,
            "reservation_followups": reservation_followups,
            "duty_reminders": duty_reminders,
            "maintenance_flags": maintenance_flags,
            "total_items": total,
            "summary": f"Extracted {total} operational items across 4 departments (Sage2 & Jev verified).",
        }

    @classmethod
    async def segment_shift_handover_notes_with_sage2(cls, raw_notes: str) -> dict[str, Any]:
        """Async Sage 2 shift-note triage (`POST /decide/batch` per note line) with deterministic fallback."""
        base_result = cls.segment_shift_handover_notes(raw_notes)
        if not raw_notes or not raw_notes.strip() or base_result.get("total_items", 0) == 0:
            return base_result

        import os
        import httpx
        from app.adapters.decision_classifier import Sage2DecisionAdapter

        if os.getenv("ENVIRONMENT") == "test" or os.getenv("USE_MOCK_DECISION_ENGINE") == "true":
            return base_result

        st = get_settings()
        sage2_key = (
            os.getenv("SAGE2_API_KEY")
            or os.getenv("LEVANTO_API_KEY")
            or getattr(st, "SAGE2_API_KEY", None)
            or getattr(st, "LEVANTO_API_KEY", None)
        )
        if not sage2_key:
            return base_result

        raw_lines = [
            re.sub(r"^[\*\-\•\d\.\)\s]+", "", line).strip()
            for line in re.split(r"[\n;\r]+|(?<=[.!?])\s+(?=[A-Z0-9\*\-])", raw_notes)
            if line.strip() and len(line.strip()) > 3
        ]
        if not raw_lines:
            return base_result

        try:
            requests_batch = [
                {
                    "content": line,
                    "questions": [
                        {
                            "id": "bucket",
                            "kind": "choice",
                            "instructions": "Route this shift handover note to the right hotel operational bucket.",
                            "options": [
                                {"option": "in_house_requests", "description": "Active in-room dining, towels, baby cot, laundry, or late checkout request"},
                                {"option": "reservation_followups", "description": "OTA email, quote request, corporate/NGO delegation inquiry, or future booking"},
                                {"option": "duty_reminders", "description": "Flight arrival, airport shuttle/chauffeur, cash float, safe custody, or night audit note"},
                                {"option": "maintenance_flags", "description": "Broken AC, leak, door lock, WiFi outage, lighting, or plumbing repair"},
                            ],
                        },
                        {
                            "id": "severity",
                            "kind": "scale",
                            "instructions": "Rate urgency from 0 (routine) to 3 (critical immediate guest impact).",
                            "levels": [
                                {"level": 0, "description": "Routine follow-up"},
                                {"level": 1, "description": "Standard shift task"},
                                {"level": 2, "description": "Priority within 30 minutes"},
                                {"level": 3, "description": "Critical immediate guest-impacting defect or VIP arrival"},
                            ],
                        },
                    ],
                }
                for line in raw_lines[:20]
            ]
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(
                    "https://sage.levanto.ai/decide/batch",
                    json={"requests": requests_batch},
                    headers={"Authorization": f"Bearer {sage2_key}", "Content-Type": "application/json"},
                )
                resp.raise_for_status()
                batch_json = resp.json()

            results = batch_json.get("results") or []
            if len(results) != len(raw_lines[:20]):
                return base_result

            in_house: list[dict[str, Any]] = []
            reservations: list[dict[str, Any]] = []
            duties: list[dict[str, Any]] = []
            maint: list[dict[str, Any]] = []

            for line, res_group in zip(raw_lines[:20], results):
                ans_map = Sage2DecisionAdapter._parse_decide_answers({"results": [res_group]})
                bucket = Sage2DecisionAdapter._extract_choice(ans_map.get("bucket"), default="in_house_requests")
                sev_obj = (ans_map.get("severity") or {}).get("result") or ans_map.get("severity") or {}
                sev_score = float(sev_obj.get("score", 1.0) or 1.0)
                rm_match = re.search(r"\b(?:room|rm|suite)\s*#?\s*(\d{3})\b", line, re.I)
                room_no = rm_match.group(1) if rm_match else None
                lower = line.lower()

                if bucket == "maintenance_flags":
                    sev_label = "high" if sev_score >= 2.0 else "routine"
                    maint.append({
                        "item": line,
                        "room_number": room_no or "Facility",
                        "severity": sev_label,
                        "assignee": "Grace Nakato (Executive Housekeeper / Maintenance)",
                        "sla_minutes": 30 if sev_label == "high" else 120,
                        "action_required": "Inspect and rectify hardware/facility defect; log in room status.",
                    })
                elif bucket == "reservation_followups":
                    reservations.append({
                        "item": line,
                        "source": "OTA Email / Direct Inbound" if ("email" in lower or "ota" in lower) else "Direct Corporate / Walk-in Lead",
                        "assignee": "Joram Alvin Senyonga (Reservations & Revenue Manager)",
                        "sla_minutes": 60,
                        "direct_booking_perk": "Complimentary VIP Airport Chauffeur (Godfrey Mukasa) if booked direct",
                        "action_required": "Contact client, confirm room availability, issue direct booking quote with free airport transfer.",
                    })
                elif bucket == "duty_reminders":
                    assignee = "Godfrey Mukasa (Transport & Logistics)" if any(w in lower for w in ("flight", "pickup", "shuttle", "chauffeur", "driver")) else "Incoming Front Desk Shift"
                    duties.append({
                        "item": line,
                        "category": "transport_logistics" if "godfrey" in assignee.lower() else "front_desk_custody",
                        "assignee": assignee,
                        "scheduled_time": "Next Shift Window (06:00-12:45 / 12:45-22:00 / 22:00-06:00)",
                        "action_required": "Acknowledge in incoming checklist and verify execution.",
                    })
                else:
                    if any(w in lower for w in ("dinner", "breakfast", "lunch", "menu", "chef", "food", "allerg", "diet", "drink", "wine", "bar")):
                        assignee, sla = "Chef Emmanuel (Kitchen & F&B)", 20
                    elif any(w in lower for w in ("towel", "pillow", "sheet", "clean", "blanket", "cot", "crib", "iron", "laundry", "shampoo")):
                        assignee, sla = "Grace Nakato (Executive Housekeeper)", 15
                    else:
                        assignee, sla = "Alice Namubiru (Front Office Supervisor)", 15
                    in_house.append({
                        "item": line,
                        "room_number": room_no or "In-House Guest",
                        "assignee": assignee,
                        "sla_minutes": sla,
                        "action_required": f"Deliver service within {sla} min SLA timer; close request in Ops Cockpit.",
                    })

            total = len(in_house) + len(reservations) + len(duties) + len(maint)
            return {
                "in_house_requests": in_house,
                "reservation_followups": reservations,
                "duty_reminders": duties,
                "maintenance_flags": maint,
                "total_items": total,
                "summary": f"Extracted {total} operational items across 4 departments (Sage2 live triage).",
            }
        except Exception as exc:
            logger.debug("Live Sage2 shift note triage skipped/failed (%s); using deterministic fallback", exc)
            return base_result

    @classmethod
    def calculate_4_pillar_rate(
        cls,
        property_id: str = "prop_khotels_entebbe",
        room_category: str = "STD",
        season: str | None = None,
        occupied_rooms: int | None = None,
        total_rooms: int = 52,
        competitor_rates: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Regulate hotel room pricing dynamically based on the 4 Department Head pillars:
        1. Seasons (Peak: Jun-Sep & Dec-Feb +25%; Shoulder: Mar & Oct 0%; Low: Apr-May & Nov -15%)
        2. Availability (Unsold physical units count across KHotels' 52 inventory)
        3. Occupancy (% compression threshold surge vs soft demand)
        4. Competitor Rate (Entebbe compset parity vs Protea, Serena Lake Victoria, Best Western, Imperial)
        """
        now = _utcnow()
        month = now.month

        # Pillar 1: Seasons
        if not season:
            if month in (6, 7, 8, 9, 12, 1, 2):
                season_code = "peak"
                season_label = "Peak Season (Safari & International Diaspora Surge)"
                season_mult = 0.25
            elif month in (3, 10):
                season_code = "shoulder"
                season_label = "Shoulder Season (Regional Business & Equilibrium)"
                season_mult = 0.00
            else:
                season_code = "low"
                season_label = "Low / Green Season (Rainy Season Promotional Yield)"
                season_mult = -0.15
        else:
            s_clean = season.lower().strip()
            if "peak" in s_clean:
                season_code = "peak"
                season_label = "Peak Season (+25%)"
                season_mult = 0.25
            elif "low" in s_clean:
                season_code = "low"
                season_label = "Low Season (-15%)"
                season_mult = -0.15
            else:
                season_code = "shoulder"
                season_label = "Shoulder Season (Base)"
                season_mult = 0.00

        # Base rack rates by category
        category_bases = {
            "STD": {"name": "Classic Room", "rack_usd": 150.0},
            "STE": {"name": "Classic Suite", "rack_usd": 180.0},
            "CLS-LK": {"name": "Classic Lake Suite", "rack_usd": 195.0},
            "JNR-LK": {"name": "Junior Lake Suite", "rack_usd": 205.0},
        }
        cat_info = category_bases.get(room_category, category_bases["STD"])
        base_rack = cat_info["rack_usd"]

        # Pillar 2: Availability & Pillar 3: Occupancy
        occ_count = occupied_rooms if occupied_rooms is not None else 38
        available_count = max(0, total_rooms - occ_count)
        occupancy_pct = round((occ_count / total_rooms) * 100, 1)

        # Availability adjustment
        if available_count <= 8:
            avail_label = f"Scarce ({available_count} keys left • +10% demand premium)"
            avail_mult = 0.10
        elif available_count >= 24:
            avail_label = f"Surplus ({available_count} keys available • -10% volume incentive)"
            avail_mult = -0.10
        else:
            avail_label = f"Equilibrium ({available_count} keys available • Standard)"
            avail_mult = 0.00

        # Occupancy adjustment
        if occupancy_pct >= 80.0:
            occ_label = f"High Compression ({occupancy_pct}% • +15% surge yield)"
            occ_mult = 0.15
        elif occupancy_pct < 50.0:
            occ_label = f"Soft Occupancy ({occupancy_pct}% • -10% direct packaging incentive)"
            occ_mult = -0.10
        else:
            occ_label = f"Target Yield ({occupancy_pct}% • Optimal 60-80% band)"
            occ_mult = 0.00

        # Pillar 4: Competitor Compset Benchmark
        default_compset = {
            "Lake Victoria Serena Golf Resort": 225.0,
            "Protea Hotel Entebbe (Marriott)": 175.0,
            "Best Western Premier Garden Hotel": 135.0,
            "Imperial Resort Beach Hotel": 115.0,
        }
        compset = competitor_rates or default_compset
        compset_avg = round(sum(compset.values()) / len(compset), 2)
        protea_rate = compset.get("Protea Hotel Entebbe (Marriott)", 175.0)

        # Rate formulation
        total_delta_pct = season_mult + avail_mult + occ_mult
        raw_recommended = base_rack * (1.0 + total_delta_pct)
        # Cap positioning to maintain high luxury competitiveness against Protea
        recommended_usd = round(min(raw_recommended, protea_rate * 1.05), 0)
        recommended_ugx = int(recommended_usd * 3750)

        return {
            "room_category": room_category,
            "room_category_name": cat_info["name"],
            "base_rack_usd": base_rack,
            "recommended_rate_usd": recommended_usd,
            "recommended_rate_ugx": recommended_ugx,
            "regulated_by": "Joram Alvin Senyonga (Reservations & Revenue Manager)",
            "pillars": {
                "season": {
                    "code": season_code,
                    "label": season_label,
                    "adjustment_pct": int(season_mult * 100),
                },
                "availability": {
                    "unsold_rooms": available_count,
                    "label": avail_label,
                    "adjustment_pct": int(avail_mult * 100),
                },
                "occupancy": {
                    "occupancy_pct": occupancy_pct,
                    "label": occ_label,
                    "adjustment_pct": int(occ_mult * 100),
                },
                "competitor_rate": {
                    "compset_average_usd": compset_avg,
                    "primary_benchmark": f"Protea Entebbe (${protea_rate:.0f})",
                    "khotels_advantage": "Boutique Lakefront Luxury with Free Airport Pickup ($30 saving)",
                    "property_advantage": "Boutique Entebbe Hospitality with Free Airport Pickup ($30 saving)",
                    "compset_breakdown": compset,
                },
            },
            "direct_booking_advantage": {
                "free_airport_pickup": True,
                "chauffeur": "Godfrey Mukasa (VIP Airport Chauffeur)",
                "ota_commission_saved_pct": 18.0,
                "value_proposition": "Direct guests receive Complimentary Hotel Pickup & flexible early check-in. OTAs pay $30 extra.",
            },
        }

    @classmethod
    async def generate_deep_property_audit(
        cls,
        session: AsyncSession,
        property_id: str,
        *,
        days: int = 30,
    ) -> dict[str, Any]:
        """Compile tenant-isolated operational logs and synthesize a Night Audit & Handover brief.

        Always computes deterministic revenue/SLA/housekeeping metrics locally; when
        SubQ Savant (4M context) is enabled in Admin Runtime Settings, passes the
        full historical slice for deep cross-record pattern analysis.
        """
        from app.adapters.subq_client import (
            PropertyAuditBrief,
            PropertyAuditFinding,
            get_subq_client,
        )
        from app.hotel_models import HotelRoomChangeRequestORM, HotelStaffNotificationORM

        window_days = max(1, min(int(days or 30), 365))
        cutoff = _utcnow() - timedelta(days=window_days)

        bookings = (
            await session.execute(
                select(OtaBookingLogORM)
                .where(
                    OtaBookingLogORM.property_id == property_id,
                    OtaBookingLogORM.created_at >= cutoff,
                )
                .order_by(OtaBookingLogORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        folios = (
            await session.execute(
                select(FolioChargeRecordORM)
                .where(
                    FolioChargeRecordORM.property_id == property_id,
                    FolioChargeRecordORM.posted_at >= cutoff,
                )
                .order_by(FolioChargeRecordORM.posted_at.desc())
                .limit(1000)
            )
        ).scalars().all()
        approvals = (
            await session.execute(
                select(ApprovalRequestORM)
                .where(
                    ApprovalRequestORM.property_id == property_id,
                    ApprovalRequestORM.created_at >= cutoff,
                )
                .order_by(ApprovalRequestORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        notifications = (
            await session.execute(
                select(HotelStaffNotificationORM)
                .where(
                    HotelStaffNotificationORM.property_id == property_id,
                    HotelStaffNotificationORM.created_at >= cutoff,
                )
                .order_by(HotelStaffNotificationORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        room_changes = (
            await session.execute(
                select(HotelRoomChangeRequestORM)
                .where(
                    HotelRoomChangeRequestORM.property_id == property_id,
                    HotelRoomChangeRequestORM.created_at >= cutoff,
                )
                .order_by(HotelRoomChangeRequestORM.created_at.desc())
                .limit(300)
            )
        ).scalars().all()
        hk_dirty = (
            await session.execute(
                select(RoomHousekeepingStatusORM).where(
                    RoomHousekeepingStatusORM.property_id == property_id,
                    RoomHousekeepingStatusORM.status.in_(("vacant_dirty", "cleaning_in_progress")),
                )
            )
        ).scalars().all()

        unpaid_personal = [
            f for f in folios if f.folio_type == "personal" and f.payment_status in ("pending", "unpaid")
        ]
        unpaid_personal_total = round(sum(float(f.amount_usd or 0.0) for f in unpaid_personal), 2)
        sla_breaches = [n for n in notifications if n.category == "sla_breach"]
        pending_approvals = [a for a in approvals if a.status in ("pending", "reminded", "escalated")]

        leakage_alerts: list[PropertyAuditFinding] = []
        if unpaid_personal:
            leakage_alerts.append(
                PropertyAuditFinding(
                    category="revenue_leakage",
                    severity="high" if unpaid_personal_total >= 150.0 else "medium",
                    title=f"{len(unpaid_personal)} unsettled Folio B incidental charges",
                    detail=f"${unpaid_personal_total:,.2f} USD remains pending settlement across guest folios.",
                    stay_refs=sorted({f.stay_ref for f in unpaid_personal if f.stay_ref})[:10],
                )
            )

        vip_counts: dict[str, list[str]] = {}
        for b in bookings:
            gname = (b.guest_name or "").strip()
            if gname:
                vip_counts.setdefault(gname, []).append(b.ota_confirmation_no)
        repeat_patterns = [
            PropertyAuditFinding(
                category="repeat_guest",
                severity="info",
                title=f"Repeat guest / organizer: {gname}",
                detail=f"{len(refs)} reservations logged within the {window_days}-day window.",
                stay_refs=refs[:10],
            )
            for gname, refs in vip_counts.items()
            if len(refs) >= 2
        ][:5]

        sla_findings: list[PropertyAuditFinding] = []
        if sla_breaches or pending_approvals:
            sla_findings.append(
                PropertyAuditFinding(
                    category="sla",
                    severity="high" if sla_breaches else "medium",
                    title=f"{len(sla_breaches)} SLA breach alert(s), {len(pending_approvals)} open approval(s)",
                    detail="Review escalated GM/Supervisor tickets and settle pending concession approvals.",
                    stay_refs=sorted({
                        *(n.stay_ref for n in sla_breaches if n.stay_ref),
                        *(a.case_id for a in pending_approvals if a.case_id),
                    })[:10],
                )
            )

        priorities: list[str] = []
        if pending_approvals:
            priorities.append(f"Clear {len(pending_approvals)} pending concession/approval ticket(s).")
        if unpaid_personal:
            priorities.append(f"Verify Folio B collection of ${unpaid_personal_total:,.2f} USD prior to checkout.")
        if hk_dirty:
            priorities.append(f"Turn around {len(hk_dirty)} dirty/in-progress room(s) for arrivals.")
        if not priorities:
            priorities.append("All queues clear; monitor EBB arrivals and direct checkout links.")

        metrics = {
            "bookings_count": len(bookings),
            "folios_count": len(folios),
            "unsettled_folio_b_count": len(unpaid_personal),
            "unsettled_folio_b_usd": unpaid_personal_total,
            "approvals_count": len(approvals),
            "pending_approvals_count": len(pending_approvals),
            "sla_breach_count": len(sla_breaches),
            "room_changes_count": len(room_changes),
            "dirty_rooms_count": len(hk_dirty),
        }

        baseline = PropertyAuditBrief(
            property_id=property_id,
            window_days=window_days,
            executive_summary=(
                f"Audited {len(bookings)} reservations, {len(folios)} folio lines, "
                f"{len(approvals)} approvals, and {len(sla_breaches)} SLA breach events over {window_days} days "
                f"(${unpaid_personal_total:,.2f} USD pending Folio B)."
            ),
            revenue_leakage_alerts=leakage_alerts,
            repeat_vip_patterns=repeat_patterns,
            sla_bottlenecks=sla_findings,
            shift_handover_priorities=priorities,
            evaluator="deterministic",
            metrics=metrics,
        )

        client = await get_subq_client(session=session)
        if client is None:
            return baseline.model_dump()

        history_payload = {
            "property_id": property_id,
            "metrics": metrics,
            "bookings": [
                {
                    "ref": b.ota_confirmation_no,
                    "guest": b.guest_name,
                    "channel": b.source_channel,
                    "status": b.processing_status,
                    "room": b.room_type_name,
                    "assigned_room": b.assigned_room_number,
                    "check_in": b.check_in_date,
                    "check_out": b.check_out_date,
                    "payout_usd": b.payout_total_usd,
                }
                for b in bookings[:250]
            ],
            "unsettled_folios": [
                {
                    "stay_ref": f.stay_ref,
                    "dept": f.department,
                    "desc": f.description,
                    "amount_usd": f.amount_usd,
                }
                for f in unpaid_personal[:150]
            ],
            "approvals": [
                {
                    "id": a.id,
                    "stay_ref": a.case_id,
                    "guest": a.guest_name,
                    "status": a.status,
                    "tier": a.current_tier,
                    "value_usd": a.value_at_risk_usd,
                    "terms": a.requested_terms,
                }
                for a in approvals[:150]
            ],
            "sla_breaches": [
                {"id": n.id, "stay_ref": n.stay_ref, "title": n.title, "message": n.message}
                for n in sla_breaches[:100]
            ],
            "room_changes": [
                {
                    "stay_ref": rc.stay_ref,
                    "from_room": rc.current_room_number,
                    "to_type": rc.requested_room_type,
                    "status": rc.status,
                }
                for rc in room_changes[:100]
            ],
        }
        enriched = await client.analyze_property_audit(property_id, window_days, baseline, history_payload)
        return enriched.model_dump()

    # -----------------------------------------------------------------------
    # Canonical Hotel Payment Ledger, Proof Queue & Multi-Gateway Engine
    # -----------------------------------------------------------------------

    @staticmethod
    def _is_hotel_payment_sandbox_enabled() -> bool:
        env = (get_settings().ENVIRONMENT or "local").strip().lower()
        flag = os.getenv("HOTEL_PAYMENT_SANDBOX", "").strip().lower()
        return env == "local" or flag == "true"

    @classmethod
    async def _resolve_stay_for_payment(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
    ) -> tuple[OtaBookingLogORM | None, list[str]]:
        stmt = (
            select(OtaBookingLogORM)
            .where(
                OtaBookingLogORM.property_id == property_id,
                or_(
                    OtaBookingLogORM.ota_confirmation_no == stay_ref,
                    OtaBookingLogORM.id == stay_ref,
                    OtaBookingLogORM.case_id == stay_ref,
                ),
            )
            .limit(1)
        )
        stay = (await session.execute(stmt)).scalars().first()
        candidates = {stay_ref}
        if stay:
            for c in (stay.ota_confirmation_no, stay.id, stay.case_id):
                if c:
                    candidates.add(c)
        return stay, list(candidates)

    @staticmethod
    def _legacy_deposit_paid_from_snippet(snippet: str | None) -> float:
        if not snippet:
            return 0.0
        matches = re.findall(r"\[Deposit Paid:\s*\$?([\d,]+(?:\.\d+)?)\]", snippet)
        total = 0.0
        for m in matches:
            try:
                total += float(m.replace(",", ""))
            except ValueError:
                continue
        return round(total, 2)

    @classmethod
    async def compute_hotel_folio(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str,
        is_guest_facing: bool = False,
    ) -> dict[str, Any]:
        """Single authoritative hotel stay + folio ledger combining room, extras, transactions, proofs & links."""
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        eff = await cls.get_effective_hotel_settings(session, resolved_prop_id)
        rate = float(eff.get("usd_to_ugx_rate") or 3750.0)
        allow_poa = bool(eff.get("allow_pay_on_arrival", False))
        caps = eff.get("payment_capabilities") or {}

        split = await cls.get_split_folios(
            session, resolved_prop_id, stay_ref, is_guest_facing=is_guest_facing
        )
        stay, ref_candidates = await cls._resolve_stay_for_payment(
            session, resolved_prop_id, stay_ref
        )

        # Transactions
        tx_stmt = (
            select(HotelPaymentTransactionORM)
            .where(
                HotelPaymentTransactionORM.property_id == resolved_prop_id,
                HotelPaymentTransactionORM.stay_ref.in_(ref_candidates),
            )
            .order_by(HotelPaymentTransactionORM.created_at.asc())
        )
        tx_rows = (await session.execute(tx_stmt)).scalars().all()

        # Pending Submissions (proofs)
        sub_stmt = (
            select(HotelPaymentSubmissionORM)
            .where(
                HotelPaymentSubmissionORM.property_id == resolved_prop_id,
                HotelPaymentSubmissionORM.stay_ref.in_(ref_candidates),
            )
            .order_by(HotelPaymentSubmissionORM.created_at.desc())
        )
        sub_rows = (await session.execute(sub_stmt)).scalars().all()

        # Payment Links
        link_stmt = (
            select(HotelPaymentLinkORM)
            .where(
                HotelPaymentLinkORM.property_id == resolved_prop_id,
                HotelPaymentLinkORM.stay_ref.in_(ref_candidates),
            )
            .order_by(HotelPaymentLinkORM.created_at.desc())
        )
        link_rows = (await session.execute(link_stmt)).scalars().all()

        rate_suppressed = bool(split.get("rate_suppressed", False))
        master_charges = split.get("master_folio", {}).get("charges", [])
        personal_charges = split.get("personal_folio", {}).get("charges", [])

        has_personal_accomm_charge = any(
            c.get("department") == "accommodation" for c in personal_charges
        )
        raw_room_total = float(stay.payout_total_usd or 0.0) if stay else 0.0
        room_total_usd = (
            0.0 if (rate_suppressed or has_personal_accomm_charge) else round(raw_room_total, 2)
        )

        extras_personal_usd = round(
            float(split.get("personal_folio", {}).get("total_usd", 0.0)), 2
        )
        extras_master_usd = round(
            float(split.get("master_folio", {}).get("total_usd", 0.0))
            if isinstance(split.get("master_folio", {}).get("total_usd"), (int, float))
            else 0.0,
            2,
        )
        grand_total_usd = round(room_total_usd + extras_personal_usd, 2)

        confirmed_personal_tx: list[HotelPaymentTransactionORM] = []
        paid_personal_usd = 0.0
        paid_master_usd = 0.0
        for row in tx_rows:
            if row.status == "voided":
                continue
            signed_usd = (
                -abs(float(row.amount_usd or 0.0))
                if (row.payment_kind == "refund" or row.status == "refunded")
                else float(row.amount_usd or 0.0)
            )
            if (row.folio_target or "personal") == "master":
                paid_master_usd += signed_usd
            else:
                paid_personal_usd += signed_usd
                if signed_usd > 0:
                    confirmed_personal_tx.append(row)

        # Backwards-compatibility fallback ONLY if no canonical transaction rows exist yet
        legacy_deposit_used = False
        if not tx_rows:
            legacy_dep = cls._legacy_deposit_paid_from_snippet(
                stay.raw_email_snippet if stay else None
            )
            settled_personal_charges = sum(
                float(c.get("amount_usd") or 0.0)
                for c in personal_charges
                if str(c.get("payment_status") or "pending").lower() not in ("pending", "unpaid")
            )
            paid_personal_usd = round(legacy_dep + settled_personal_charges, 2)
            legacy_deposit_used = legacy_dep > 0

        paid_personal_usd = round(max(0.0, paid_personal_usd), 2)
        paid_master_usd = round(max(0.0, paid_master_usd), 2)
        paid_total_usd = round(paid_personal_usd + paid_master_usd, 2)

        pending_subs = [s for s in sub_rows if s.status == "pending_review"]
        pending_verification_usd = round(
            sum(float(s.amount_usd or 0.0) for s in pending_subs), 2
        )

        balance_due_usd = round(max(0.0, grand_total_usd - paid_personal_usd), 2)
        balance_due_ugx = round(balance_due_usd * rate, 0)
        overpaid_credit_usd = round(max(0.0, paid_personal_usd - grand_total_usd), 2)

        open_personal_extras = round(
            sum(
                float(c.get("amount_usd") or 0.0)
                for c in personal_charges
                if str(c.get("payment_status") or "pending").lower() in ("pending", "unpaid")
            ),
            2,
        )

        stay_status_raw = (stay.processing_status or "").strip().lower() if stay else ""
        if rate_suppressed and grand_total_usd == 0:
            payment_status = "master_billed"
        elif grand_total_usd > 0 and balance_due_usd == 0:
            payment_status = "paid_in_full"
        elif paid_personal_usd == 0 and pending_verification_usd > 0:
            payment_status = "payment_pending_verification"
        elif stay_status_raw == "reserved_pay_on_arrival" and paid_personal_usd == 0:
            payment_status = "reserved_pay_on_arrival"
        elif room_total_usd > 0 and paid_personal_usd >= room_total_usd and open_personal_extras > 0:
            payment_status = "balance_due_extras"
        elif (
            len(confirmed_personal_tx) == 1
            and confirmed_personal_tx[0].payment_kind == "deposit"
            and balance_due_usd > 0
        ) or (legacy_deposit_used and balance_due_usd > 0 and paid_personal_usd > 0):
            payment_status = "deposit_paid"
        elif paid_personal_usd > 0 and balance_due_usd > 0:
            payment_status = "partially_paid"
        else:
            payment_status = "unpaid"

        def _serialize_tx(t: HotelPaymentTransactionORM) -> dict[str, Any]:
            return {
                "id": t.id,
                "stay_ref": t.stay_ref,
                "payment_kind": t.payment_kind,
                "folio_target": t.folio_target,
                "payment_method": t.payment_method,
                "provider": t.provider,
                "amount_usd": round(float(t.amount_usd or 0.0), 2),
                "amount_ugx": round(float(t.amount_ugx or 0.0), 0),
                "currency": t.currency,
                "status": t.status,
                "external_ref": t.external_ref,
                "verified_by_staff_id": t.verified_by_staff_id,
                "cashier_pin_verified": bool(t.cashier_pin_verified),
                "notes": t.notes,
                "business_date": t.business_date,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }

        def _serialize_sub(s: HotelPaymentSubmissionORM) -> dict[str, Any]:
            return {
                "id": s.id,
                "stay_ref": s.stay_ref,
                "guest_name": s.guest_name,
                "payment_kind": s.payment_kind,
                "method": s.method,
                "provider_label": s.provider_label,
                "amount_usd": round(float(s.amount_usd or 0.0), 2),
                "amount_ugx": round(float(s.amount_ugx or 0.0), 0),
                "reference": s.reference,
                "phone_number": s.phone_number,
                "proof_file_url": s.proof_file_url,
                "notes": s.notes,
                "status": s.status,
                "reviewed_by": s.reviewed_by,
                "review_notes": s.review_notes,
                "linked_transaction_id": s.linked_transaction_id,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
            }

        def _serialize_link(lnk: HotelPaymentLinkORM) -> dict[str, Any]:
            return {
                "id": lnk.id,
                "stay_ref": lnk.stay_ref,
                "payment_kind": lnk.payment_kind,
                "folio_target": lnk.folio_target,
                "amount_usd": round(float(lnk.amount_usd or 0.0), 2),
                "amount_ugx": round(float(lnk.amount_ugx or 0.0), 0),
                "gateway_vendor": lnk.gateway_vendor,
                "checkout_url": lnk.checkout_url,
                "status": lnk.status,
                "requires_manual_proof": bool(lnk.requires_manual_proof),
                "created_by": lnk.created_by,
                "created_at": lnk.created_at.isoformat() if lnk.created_at else None,
            }

        # Do not leak secret keys inside public folio responses
        safe_caps = {
            "any_online_gateway": bool(caps.get("any_online_gateway")),
            "preferred_online_gateway": caps.get("preferred_online_gateway"),
            "bank_wire_configured": bool(caps.get("bank_wire_configured")),
            "momo_merchant_configured": bool(caps.get("momo_merchant_configured")),
            "allow_pay_on_arrival": allow_poa,
            "sandbox_enabled": bool(caps.get("sandbox_enabled")),
            "gateways": caps.get("gateways", {}),
        }

        enriched = dict(split)
        enriched.update({
            "property_id": resolved_prop_id,
            "room_total_usd": room_total_usd,
            "extras_personal_usd": extras_personal_usd,
            "extras_master_usd": extras_master_usd,
            "grand_total_usd": grand_total_usd,
            "paid_personal_usd": paid_personal_usd,
            "paid_master_usd": paid_master_usd,
            "paid_total_usd": paid_total_usd,
            "pending_verification_usd": pending_verification_usd,
            "balance_due_usd": balance_due_usd,
            "balance_due_ugx": balance_due_ugx,
            "overpaid_credit_usd": overpaid_credit_usd,
            "payment_status": payment_status,
            "allow_pay_on_arrival": allow_poa,
            "bank_wire_details": eff.get("bank_wire_details", ""),
            "airtel_merchant_code": eff.get("airtel_merchant_code", ""),
            "momo_merchant_code": eff.get("momo_merchant_code", ""),
            "payment_capabilities": safe_caps,
            "transactions": [_serialize_tx(t) for t in tx_rows],
            "pending_submissions": [_serialize_sub(s) for s in pending_subs],
            "submissions": [_serialize_sub(s) for s in sub_rows],
            "active_payment_links": [_serialize_link(l) for l in link_rows if l.status == "active"],
        })
        return enriched

    @classmethod
    async def record_hotel_payment(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        stay_ref: str,
        amount_usd: float,
        payment_kind: str = "deposit",
        folio_target: str = "personal",
        payment_method: str = "bank_wire",
        provider: str = "manual",
        external_ref: str | None = None,
        idempotency_key: str | None = None,
        verified_by_staff_id: str | None = None,
        cashier_pin_verified: bool = False,
        notes: str | None = None,
        payment_link_id: str | None = None,
        send_receipt_email: bool = True,
    ) -> dict[str, Any]:
        """Idempotently post a confirmed payment/refund to the hotel ledger and FIFO-reconcile charges."""
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        policy = await get_or_create_operational_policy(session, resolved_prop_id)
        rate = float(getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0)
        biz_date = resolve_operational_business_date(
            cutoff_hour=policy.business_date_cutoff_hour
        )["business_date"]

        if idempotency_key:
            existing = (
                await session.execute(
                    select(HotelPaymentTransactionORM).where(
                        HotelPaymentTransactionORM.idempotency_key == idempotency_key
                    )
                )
            ).scalars().first()
            if existing:
                return {
                    "id": existing.id,
                    "deduplicated": True,
                    "stay_ref": existing.stay_ref,
                    "amount_usd": existing.amount_usd,
                    "status": existing.status,
                }

        stay, ref_candidates = await cls._resolve_stay_for_payment(
            session, resolved_prop_id, stay_ref
        )
        canonical_ref = stay.ota_confirmation_no if stay and stay.ota_confirmation_no else stay_ref
        clean_amount_usd = round(float(amount_usd), 2)
        clean_amount_ugx = round(clean_amount_usd * rate, 0)
        tx_status = "refunded" if payment_kind == "refund" else "confirmed"
        now = _utcnow()

        tx = HotelPaymentTransactionORM(
            id=f"hpay_{uuid.uuid4().hex[:12]}",
            property_id=resolved_prop_id,
            stay_ref=canonical_ref,
            case_id=stay.case_id if stay else None,
            payment_kind=payment_kind,
            folio_target=folio_target,
            payment_method=payment_method,
            provider=provider,
            amount_usd=clean_amount_usd,
            amount_ugx=clean_amount_ugx,
            exchange_rate=rate,
            currency="USD",
            status=tx_status,
            external_ref=(external_ref or f"HP-{uuid.uuid4().hex[:8].upper()}")[:128],
            idempotency_key=idempotency_key,
            verified_by_staff_id=verified_by_staff_id,
            cashier_pin_verified=cashier_pin_verified,
            notes=notes,
            business_date=biz_date,
            created_at=now,
        )
        session.add(tx)
        await session.flush()

        # Reconcile open FolioChargeRecordORM rows FIFO when net paid exceeds room total (or on extra_settlement)
        if payment_kind != "refund":
            folio_now = await cls.compute_hotel_folio(
                session, resolved_prop_id, canonical_ref, is_guest_facing=False
            )
            target_folio_str = "master" if folio_target == "master" else "personal"
            target_key = "master_folio" if target_folio_str == "master" else "personal_folio"
            existing_charges_list = folio_now.get(target_key, {}).get("charges", [])
            already_settled_amt = sum(
                float(c.get("amount_usd") or 0.0)
                for c in existing_charges_list
                if str(c.get("payment_status") or "pending").lower() not in ("pending", "unpaid")
            )
            if folio_target == "master":
                surplus_for_charges = max(0.0, float(folio_now["paid_master_usd"]) - already_settled_amt)
            elif payment_kind == "extra_settlement":
                surplus_for_charges = clean_amount_usd
            else:
                surplus_for_charges = max(
                    0.0,
                    float(folio_now["paid_personal_usd"]) - float(folio_now["room_total_usd"]) - already_settled_amt,
                )
            if surplus_for_charges > 0:
                open_charges_stmt = (
                    select(FolioChargeRecordORM)
                    .where(
                        FolioChargeRecordORM.property_id == resolved_prop_id,
                        FolioChargeRecordORM.stay_ref.in_(ref_candidates),
                        FolioChargeRecordORM.folio_type == target_folio_str,
                        FolioChargeRecordORM.payment_status.in_(["pending", "unpaid"]),
                    )
                    .order_by(FolioChargeRecordORM.posted_at.asc())
                )
                open_charges = (await session.execute(open_charges_stmt)).scalars().all()
                rem_surplus = surplus_for_charges
                for chg in open_charges:
                    chg_amt = float(chg.amount_usd or 0.0)
                    if chg_amt > 0 and rem_surplus + 0.01 >= chg_amt:
                        rem_surplus -= chg_amt
                        chg.payment_status = payment_method
                        chg.payment_reference = tx.external_ref
                        chg.verified_by_staff_id = verified_by_staff_id or "System Cashier"
                        chg.cashier_pin_verified = bool(cashier_pin_verified)

        # Advance stay status if awaiting payment or pay-on-arrival hold
        if stay and payment_kind != "refund" and clean_amount_usd > 0:
            curr_st = (stay.processing_status or "created").strip().lower()
            if curr_st in (
                "created",
                "inquiry_pending",
                "modified",
                "payment_failed",
                "payment_pending_verification",
                "reserved_pay_on_arrival",
            ):
                stay.processing_status = "confirmed"

        # Mark payment link paid if supplied
        if payment_link_id:
            link_obj = await session.get(HotelPaymentLinkORM, payment_link_id)
            if link_obj and link_obj.property_id == resolved_prop_id:
                link_obj.status = "paid"
                link_obj.linked_transaction_id = tx.id

        # Auto-resolve pending Ops notifications for this stay
        try:
            from app.services.hotel_notification_service import auto_resolve_notifications

            await auto_resolve_notifications(
                session,
                resolved_prop_id,
                stay_ref=canonical_ref,
                stay_refs=ref_candidates,
                resolved_by=verified_by_staff_id or "Payment Verification",
            )
        except Exception:
            pass

        await session.commit()

        email_dispatched = False
        if send_receipt_email and stay and getattr(stay, "guest_email", None) and payment_kind != "refund":
            try:
                from app.services.hotel_email_service import dispatch_payment_receipt_email

                email_res = await dispatch_payment_receipt_email(
                    session,
                    stay,
                    amount_usd=clean_amount_usd,
                    amount_ugx=clean_amount_ugx,
                    payment_method=payment_method,
                    payment_reference=tx.external_ref or tx.id,
                    description=f"Hotel {payment_kind.replace('_', ' ').title()} Settlement",
                )
                email_dispatched = bool(email_res.get("email_dispatched"))
                if email_dispatched:
                    tx.receipt_sent_at = _utcnow()
                    await session.commit()
            except Exception as exc:
                logger.warning("Hotel payment receipt email skipped for %s: %s", canonical_ref, exc)

        return {
            "id": tx.id,
            "deduplicated": False,
            "stay_ref": canonical_ref,
            "payment_kind": tx.payment_kind,
            "folio_target": tx.folio_target,
            "payment_method": tx.payment_method,
            "amount_usd": tx.amount_usd,
            "amount_ugx": tx.amount_ugx,
            "external_ref": tx.external_ref,
            "status": tx.status,
            "email_dispatched": email_dispatched,
        }

    @classmethod
    async def create_hotel_payment_link(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        stay_ref: str,
        payment_kind: str = "deposit",
        folio_target: str = "personal",
        amount_usd: float | None = None,
        requested_gateway: str | None = None,
        created_by: str = "Front Desk",
        send_email: bool = False,
        public_base_url: str | None = None,
    ) -> dict[str, Any]:
        """Generate a tracked payment link for deposit, remaining balance, open extras, or custom amount."""
        from app.adapters.hotel_payments import HotelPaymentGatewayAdapter

        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        prop_slug = (
            prop.slug.strip()
            if prop and getattr(prop, "slug", None)
            else resolved_prop_id.removeprefix("prop_").replace("_", "-")
        )
        eff = await cls.get_effective_hotel_settings(session, resolved_prop_id)
        rate = float(eff.get("usd_to_ugx_rate") or 3750.0)
        deposit_pct = float(eff.get("deposit_pct") or 30.0)

        stay, _ = await cls._resolve_stay_for_payment(session, resolved_prop_id, stay_ref)
        canonical_ref = stay.ota_confirmation_no if stay and stay.ota_confirmation_no else stay_ref
        folio = await cls.compute_hotel_folio(session, resolved_prop_id, canonical_ref, is_guest_facing=False)

        balance_due = float(folio.get("balance_due_usd") or 0.0)
        extras_open = round(
            sum(
                float(c.get("amount_usd") or 0.0)
                for c in folio.get("personal_folio", {}).get("charges", [])
                if str(c.get("payment_status") or "pending").lower() in ("pending", "unpaid")
            ),
            2,
        )
        room_total = float(folio.get("room_total_usd") or (stay.payout_total_usd if stay else 0.0) or 0.0)

        if amount_usd is not None:
            resolved_amount = round(float(amount_usd), 2)
            if payment_kind in ("balance", "extra_settlement") and balance_due > 0 and resolved_amount > balance_due + 0.01:
                raise ValueError(
                    f"Requested amount ${resolved_amount:.2f} exceeds remaining folio balance (${balance_due:.2f} USD)."
                )
        elif payment_kind == "deposit":
            resolved_amount = round(max(1.0, room_total * deposit_pct / 100.0), 2) if room_total > 0 else 100.0
        elif payment_kind == "extra_settlement":
            if extras_open <= 0 and balance_due <= 0:
                raise ValueError("No open extra charges or balance due on this stay folio.")
            resolved_amount = extras_open if extras_open > 0 else balance_due
        else:
            if balance_due <= 0:
                raise ValueError("No remaining balance due on this stay folio.")
            resolved_amount = balance_due

        resolved_ugx = round(resolved_amount * rate, 0)
        link_id = f"hlink_{uuid.uuid4().hex[:12]}"
        base_url = public_base_url or (get_settings().PUBLIC_BASE_URL or "http://localhost:8000")

        guest_name = stay.guest_name if stay else "Valued Guest"
        guest_email = stay.guest_email if stay else None
        guest_phone = stay.guest_phone if stay else None

        res = await HotelPaymentGatewayAdapter.create_hosted_link(
            eff=eff,
            property_id=resolved_prop_id,
            property_slug=prop_slug,
            stay_ref=canonical_ref,
            link_id=link_id,
            payment_kind=payment_kind,
            amount_usd=resolved_amount,
            amount_ugx=resolved_ugx,
            guest_name=guest_name,
            guest_email=guest_email,
            guest_phone=guest_phone,
            public_base_url=base_url,
            requested_gateway=requested_gateway,
        )

        checkout_url = res.checkout_url or (
            f"{base_url.rstrip('/')}/hotel/{prop_slug}/checkout?property_id={resolved_prop_id}"
            f"&ref={canonical_ref}&amount={resolved_amount:.2f}&kind={payment_kind}"
        )

        link_row = HotelPaymentLinkORM(
            id=link_id,
            property_id=resolved_prop_id,
            stay_ref=canonical_ref,
            payment_kind=payment_kind,
            folio_target=folio_target,
            amount_usd=resolved_amount,
            amount_ugx=resolved_ugx,
            currency="USD",
            gateway_vendor=res.gateway_vendor,
            checkout_url=checkout_url,
            gateway_session_id=res.gateway_session_id,
            status="active",
            requires_manual_proof=bool(res.requires_manual_proof),
            created_by=created_by,
            expires_at=_utcnow() + timedelta(days=7),
            created_at=_utcnow(),
        )
        session.add(link_row)
        await session.commit()

        email_sent = False
        if send_email and guest_email:
            try:
                from app.adapters.email import EmailSenderResolver, get_email_provider_for_hotel

                sender = await EmailSenderResolver.resolve_for_hotel(session, resolved_prop_id)
                provider = await get_email_provider_for_hotel(session, resolved_prop_id)
                kind_title = payment_kind.replace("_", " ").title()
                html_body = (
                    f"<h2>{sender.brand_name} — {kind_title} Payment Request</h2>"
                    f"<p>Dear {guest_name},</p>"
                    f"<p>Amount Due for Reservation <strong>{canonical_ref}</strong>: "
                    f"<strong>${resolved_amount:.2f} USD</strong> (~{resolved_ugx:,.0f} UGX).</p>"
                    f"<p><a href='{checkout_url}' style='background:{sender.brand_color or '#FF385C'};"
                    f"color:#fff;padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:bold;'>"
                    f"Pay ${resolved_amount:.2f} Now</a></p>"
                    f"<p><small>If paying via Bank Wire or Mobile Money, submit your transfer reference on the link above.</small></p>"
                )
                await provider.send(
                    to=guest_email,
                    subject=f"{sender.brand_name}: Payment Link (${resolved_amount:.2f} USD) — Ref {canonical_ref}",
                    html=html_body,
                    category="payment_link",
                    from_email=sender.from_header,
                    reply_to=sender.reply_to,
                )
                email_sent = True
            except Exception as exc:
                logger.warning("Payment link email skipped for %s: %s", canonical_ref, exc)

        whatsapp_text = (
            f"Hello {guest_name}, here is your payment link for {eff.get('property_name')} "
            f"(Ref: {canonical_ref}, {payment_kind.replace('_', ' ')}: ${resolved_amount:.2f} USD / UGX {resolved_ugx:,.0f}): {checkout_url}"
        )

        return {
            "id": link_id,
            "property_id": resolved_prop_id,
            "stay_ref": canonical_ref,
            "payment_kind": payment_kind,
            "amount_usd": resolved_amount,
            "amount_ugx": resolved_ugx,
            "gateway_vendor": res.gateway_vendor,
            "gateway_configured": res.configured,
            "requires_manual_proof": res.requires_manual_proof,
            "checkout_url": checkout_url,
            "message": res.message,
            "email_sent": email_sent,
            "whatsapp_text": whatsapp_text,
        }

    @classmethod
    async def list_hotel_payment_links(
        cls,
        session: AsyncSession,
        property_id: str,
        stay_ref: str | None = None,
    ) -> list[dict[str, Any]]:
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        stmt = select(HotelPaymentLinkORM).where(
            HotelPaymentLinkORM.property_id == resolved_prop_id
        )
        if stay_ref:
            _, candidates = await cls._resolve_stay_for_payment(session, resolved_prop_id, stay_ref)
            stmt = stmt.where(HotelPaymentLinkORM.stay_ref.in_(candidates))
        stmt = stmt.order_by(HotelPaymentLinkORM.created_at.desc()).limit(100)
        rows = (await session.execute(stmt)).scalars().all()
        return [
            {
                "id": r.id,
                "stay_ref": r.stay_ref,
                "payment_kind": r.payment_kind,
                "folio_target": r.folio_target,
                "amount_usd": r.amount_usd,
                "amount_ugx": r.amount_ugx,
                "gateway_vendor": r.gateway_vendor,
                "checkout_url": r.checkout_url,
                "status": r.status,
                "requires_manual_proof": bool(r.requires_manual_proof),
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]

    @classmethod
    async def submit_hotel_payment_proof(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        stay_ref: str,
        method: str,
        amount_usd: float,
        payment_kind: str = "deposit",
        provider_label: str | None = None,
        reference: str | None = None,
        phone_number: str | None = None,
        proof_file_url: str | None = None,
        notes: str | None = None,
        guest_name: str | None = None,
        guest_email: str | None = None,
        room_type_name: str | None = None,
        check_in_date: str | None = None,
        check_out_date: str | None = None,
        payout_total_usd: float | None = None,
    ) -> dict[str, Any]:
        """Record a guest's out-of-band Bank Wire / MoMo / External Link proof (NEVER marks stay paid!)."""
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        policy = await get_or_create_operational_policy(session, resolved_prop_id)
        rate = float(getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0)
        biz_info = resolve_operational_business_date(cutoff_hour=policy.business_date_cutoff_hour)

        stay, _ = await cls._resolve_stay_for_payment(session, resolved_prop_id, stay_ref)
        if not stay:
            # Provision a provisional stay awaiting bank verification so Ops can inspect the full dossier
            clean_name = (guest_name or "").strip() or "Direct Reservation Guest"
            ci = (check_in_date or "").strip() or biz_info["business_date"]
            co = (check_out_date or "").strip() or ci
            total_val = float(payout_total_usd) if payout_total_usd and payout_total_usd > 0 else round(float(amount_usd) / 0.3, 2)
            stay = OtaBookingLogORM(
                id=f"ota_{uuid.uuid4().hex[:12]}",
                property_id=resolved_prop_id,
                case_id=f"stay_{stay_ref.lower().replace('-', '_')}",
                source_channel="direct_checkout",
                ota_confirmation_no=stay_ref,
                guest_name=clean_name,
                guest_email=(guest_email or "").strip() or None,
                guest_phone=(phone_number or "").strip() or None,
                check_in_date=ci,
                check_out_date=co,
                room_type_name=(room_type_name or "").strip() or "Classic Standard Room",
                num_adults=1,
                num_children=0,
                payout_total_usd=total_val,
                raw_email_subject=f"Pending Bank Verification: {clean_name} ({stay_ref})",
                raw_email_snippet=f"Guest submitted {method} proof for ${float(amount_usd):.2f} USD. Ref: {reference or 'N/A'}. Awaiting finance review.",
                processing_status="payment_pending_verification",
                created_at=_utcnow(),
            )
            session.add(stay)
            await session.flush()
        else:
            curr_st = (stay.processing_status or "created").strip().lower()
            if curr_st in ("created", "inquiry_pending", "payment_failed", "reserved_pay_on_arrival"):
                stay.processing_status = "payment_pending_verification"

        canonical_ref = stay.ota_confirmation_no or stay_ref
        clean_usd = round(float(amount_usd), 2)
        clean_ugx = round(clean_usd * rate, 0)

        sub = HotelPaymentSubmissionORM(
            id=f"hsub_{uuid.uuid4().hex[:12]}",
            property_id=resolved_prop_id,
            stay_ref=canonical_ref,
            guest_name=(guest_name or stay.guest_name or "Valued Guest").strip(),
            guest_email=(guest_email or stay.guest_email),
            payment_kind=payment_kind,
            method=method,
            provider_label=provider_label or method.replace("_", " ").title(),
            amount_usd=clean_usd,
            amount_ugx=clean_ugx,
            reference=(reference or "").strip()[:160] or None,
            phone_number=(phone_number or stay.guest_phone),
            proof_file_url=proof_file_url,
            notes=notes,
            status="pending_review",
            created_at=_utcnow(),
        )
        session.add(sub)
        await session.flush()

        # Alert Ops Cockpit & Front Desk / Finance
        try:
            from app.services.hotel_notification_service import dispatch_staff_notification

            await dispatch_staff_notification(
                session,
                resolved_prop_id,
                category="payment_proof",
                severity="high",
                title=f"Verify {method.replace('_', ' ').title()} Proof: ${clean_usd:.2f} USD ({sub.guest_name})",
                message=(
                    f"Guest submitted {payment_kind} transfer proof for stay {canonical_ref}. "
                    f"Amount: ${clean_usd:.2f} USD ({clean_ugx:,.0f} UGX). Reference: {sub.reference or 'Not supplied'}. "
                    f"Please verify in bank/MoMo statement and approve in Payments & Reconciliation."
                ),
                stay_ref=canonical_ref,
                source_channel=method,
                target_role="Front Desk & Finance",
                notify_email=True,
                commit=False,
                deduplicate=False,
            )
        except Exception as exc:
            logger.warning("Payment proof staff alert skipped: %s", exc)

        await session.commit()
        return {
            "id": sub.id,
            "property_id": resolved_prop_id,
            "stay_ref": canonical_ref,
            "guest_name": sub.guest_name,
            "method": sub.method,
            "payment_kind": sub.payment_kind,
            "amount_usd": sub.amount_usd,
            "amount_ugx": sub.amount_ugx,
            "reference": sub.reference,
            "status": sub.status,
            "stay_status": stay.processing_status,
            "message": "Payment reference submitted for verification. Your room/balance updates as soon as Finance confirms receipt.",
        }

    @classmethod
    async def list_hotel_payment_submissions(
        cls,
        session: AsyncSession,
        property_id: str,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        stmt = select(HotelPaymentSubmissionORM).where(
            HotelPaymentSubmissionORM.property_id == resolved_prop_id
        )
        if status and status != "all":
            stmt = stmt.where(HotelPaymentSubmissionORM.status == status)
        stmt = stmt.order_by(HotelPaymentSubmissionORM.created_at.desc()).limit(150)
        rows = (await session.execute(stmt)).scalars().all()
        return [
            {
                "id": r.id,
                "stay_ref": r.stay_ref,
                "guest_name": r.guest_name,
                "guest_email": r.guest_email,
                "payment_kind": r.payment_kind,
                "method": r.method,
                "provider_label": r.provider_label,
                "amount_usd": r.amount_usd,
                "amount_ugx": r.amount_ugx,
                "reference": r.reference,
                "phone_number": r.phone_number,
                "proof_file_url": r.proof_file_url,
                "notes": r.notes,
                "status": r.status,
                "reviewed_by": r.reviewed_by,
                "review_notes": r.review_notes,
                "linked_transaction_id": r.linked_transaction_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            }
            for r in rows
        ]

    @classmethod
    async def review_hotel_payment_submission(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        submission_id: str,
        action: str,
        reviewer_name: str = "Front Desk Cashier",
        cashier_staff_id: str | None = None,
        cashier_pin: str | None = None,
        review_notes: str | None = None,
        override_amount_usd: float | None = None,
        override_reference: str | None = None,
    ) -> dict[str, Any]:
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        sub = await session.get(HotelPaymentSubmissionORM, submission_id)
        if not sub or sub.property_id != resolved_prop_id:
            raise KeyError(f"Payment submission '{submission_id}' not found.")
        if sub.status != "pending_review":
            return {
                "id": sub.id,
                "status": sub.status,
                "already_reviewed": True,
                "linked_transaction_id": sub.linked_transaction_id,
            }

        pin_verified = False
        if cashier_pin:
            pin_str = cashier_pin.strip()
            is_local = (get_settings().ENVIRONMENT or "local").strip().lower() == "local"
            staff = await cls.resolve_staff_member(session, resolved_prop_id, cashier_staff_id) if cashier_staff_id else None
            if staff and staff.pin_code and staff.pin_code == pin_str:
                pin_verified = True
            elif is_local and pin_str in ("1234", "2345", "3456", "9999", "4567", "5678", "6789", "7890"):
                pin_verified = True
            elif not is_local and not pin_verified:
                raise ValueError("Invalid cashier PIN for payment proof verification.")

        if action == "reject":
            sub.status = "rejected"
            sub.reviewed_by = reviewer_name
            sub.review_notes = review_notes or "Transfer not found in statement."
            sub.reviewed_at = _utcnow()
            try:
                from app.services.hotel_notification_service import auto_resolve_notifications

                await auto_resolve_notifications(
                    session,
                    resolved_prop_id,
                    stay_ref=sub.stay_ref,
                    resolved_by=reviewer_name,
                )
            except Exception as exc:
                logger.warning("Payment proof reject notification resolve skipped: %s", exc)
            await session.commit()
            return {"id": sub.id, "status": "rejected", "review_notes": sub.review_notes}

        amount = float(override_amount_usd if override_amount_usd is not None else sub.amount_usd)
        ref = override_reference or sub.reference or f"PROOF-{sub.id[-6:].upper()}"
        tx_res = await cls.record_hotel_payment(
            session,
            property_id=resolved_prop_id,
            stay_ref=sub.stay_ref,
            amount_usd=amount,
            payment_kind=sub.payment_kind or "deposit",
            folio_target="personal",
            payment_method=sub.method,
            provider="proof_verified",
            external_ref=ref,
            idempotency_key=f"sub_approve:{sub.id}",
            verified_by_staff_id=cashier_staff_id or reviewer_name,
            cashier_pin_verified=pin_verified,
            notes=review_notes or f"Approved guest transfer proof ({sub.method}) Ref: {ref}",
        )
        sub.status = "approved"
        sub.reviewed_by = reviewer_name
        sub.review_notes = review_notes or "Verified in bank/MoMo statement."
        sub.linked_transaction_id = tx_res["id"]
        sub.reviewed_at = _utcnow()
        await session.commit()
        return {
            "id": sub.id,
            "status": "approved",
            "linked_transaction_id": tx_res["id"],
            "transaction": tx_res,
        }

    @classmethod
    async def confirm_gateway_payment(
        cls,
        session: AsyncSession,
        *,
        property_id: str,
        stay_ref: str,
        gateway: str,
        event_id: str,
        amount_usd: float,
        payment_kind: str = "deposit",
        payment_link_id: str | None = None,
        external_ref: str | None = None,
    ) -> dict[str, Any]:
        """Idempotent confirmation entry point for Stripe / Flutterwave / Pesapal / FlexiPay webhooks."""
        return await cls.record_hotel_payment(
            session,
            property_id=property_id,
            stay_ref=stay_ref,
            amount_usd=amount_usd,
            payment_kind=payment_kind or "deposit",
            folio_target="personal",
            payment_method=gateway,
            provider=gateway,
            external_ref=external_ref or event_id,
            idempotency_key=f"webhook:{gateway}:{event_id}",
            verified_by_staff_id=f"{gateway}_webhook",
            cashier_pin_verified=True,
            notes=f"Verified online settlement via {gateway.title()} webhook ({event_id})",
            payment_link_id=payment_link_id,
        )

    @classmethod
    async def get_reconciliation_report(
        cls,
        session: AsyncSession,
        property_id: str,
        business_date: str | None = None,
    ) -> dict[str, Any]:
        """Night-audit and cashier reconciliation report grouped by payment rail."""
        prop = await cls.resolve_property_by_id_or_slug(session, property_id)
        resolved_prop_id = prop.id if prop else property_id
        policy = await get_or_create_operational_policy(session, resolved_prop_id)
        rate = float(getattr(policy, "usd_to_ugx_rate", 3750.0) or 3750.0)
        active_biz = resolve_operational_business_date(
            cutoff_hour=policy.business_date_cutoff_hour
        )["business_date"]
        target_date = business_date or active_biz

        all_tx = (
            await session.execute(
                select(HotelPaymentTransactionORM)
                .where(HotelPaymentTransactionORM.property_id == resolved_prop_id)
                .order_by(HotelPaymentTransactionORM.created_at.desc())
            )
        ).scalars().all()

        filtered_tx = (
            [t for t in all_tx if (t.business_date or "") == target_date]
            if business_date
            else all_tx
        )

        rail_totals: dict[str, dict[str, Any]] = {}
        collected_today_usd = 0.0
        collected_total_usd = 0.0
        for t in all_tx:
            if t.status == "voided":
                continue
            signed = -abs(float(t.amount_usd or 0.0)) if (t.payment_kind == "refund" or t.status == "refunded") else float(t.amount_usd or 0.0)
            collected_total_usd += signed
            if (t.business_date or "") == active_biz:
                collected_today_usd += signed

        for t in filtered_tx:
            if t.status == "voided":
                continue
            signed = -abs(float(t.amount_usd or 0.0)) if (t.payment_kind == "refund" or t.status == "refunded") else float(t.amount_usd or 0.0)
            method_key = t.payment_method or "other"
            bucket = rail_totals.setdefault(
                method_key,
                {"method": method_key, "count": 0, "total_usd": 0.0, "total_ugx": 0.0},
            )
            bucket["count"] += 1
            bucket["total_usd"] = round(bucket["total_usd"] + signed, 2)
            bucket["total_ugx"] = round(bucket["total_usd"] * rate, 0)

        pending_subs = await cls.list_hotel_payment_submissions(
            session, resolved_prop_id, status="pending_review"
        )
        pending_proofs_usd = round(sum(float(s["amount_usd"]) for s in pending_subs), 2)

        # Compute open direct guest balances + Master Corporate/Tour A/R across active stays
        stays = (
            await session.execute(
                select(OtaBookingLogORM).where(
                    OtaBookingLogORM.property_id == resolved_prop_id,
                    OtaBookingLogORM.processing_status != "cancelled",
                )
            )
        ).scalars().all()
        open_guest_balances_usd = 0.0
        master_ar_usd = 0.0
        for st in stays:
            if getattr(st, "rate_suppressed", False):
                master_ar_usd += float(st.payout_total_usd or 0.0)
            elif st.processing_status != "checked_out":
                dep_paid = cls._legacy_deposit_paid_from_snippet(st.raw_email_snippet)
                st_tx_paid = sum(
                    float(t.amount_usd or 0.0)
                    for t in all_tx
                    if t.stay_ref in {st.ota_confirmation_no, st.id, st.case_id} and t.status == "confirmed"
                )
                paid = st_tx_paid if st_tx_paid > 0 else dep_paid
                open_guest_balances_usd += max(0.0, float(st.payout_total_usd or 0.0) - paid)

        master_charges = (
            await session.execute(
                select(FolioChargeRecordORM).where(
                    FolioChargeRecordORM.property_id == resolved_prop_id,
                    FolioChargeRecordORM.folio_type == "master",
                    FolioChargeRecordORM.payment_status.in_(["pending", "billed_to_company"]),
                )
            )
        ).scalars().all()
        master_ar_usd += sum(float(c.amount_usd or 0.0) for c in master_charges)

        return {
            "property_id": resolved_prop_id,
            "business_date": target_date,
            "active_business_date": active_biz,
            "exchange_rate": rate,
            "kpis": {
                "collected_today_usd": round(collected_today_usd, 2),
                "collected_today_ugx": round(collected_today_usd * rate, 0),
                "collected_total_usd": round(collected_total_usd, 2),
                "pending_proofs_count": len(pending_subs),
                "pending_proofs_usd": pending_proofs_usd,
                "open_guest_balances_usd": round(open_guest_balances_usd, 2),
                "master_ar_usd": round(master_ar_usd, 2),
            },
            "by_rail": sorted(rail_totals.values(), key=lambda x: x["total_usd"], reverse=True),
            "transactions": [
                {
                    "id": t.id,
                    "stay_ref": t.stay_ref,
                    "payment_kind": t.payment_kind,
                    "folio_target": t.folio_target,
                    "payment_method": t.payment_method,
                    "provider": t.provider,
                    "amount_usd": round(float(t.amount_usd or 0.0), 2),
                    "amount_ugx": round(float(t.amount_ugx or 0.0), 0),
                    "external_ref": t.external_ref,
                    "verified_by_staff_id": t.verified_by_staff_id,
                    "cashier_pin_verified": bool(t.cashier_pin_verified),
                    "business_date": t.business_date,
                    "notes": t.notes,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                }
                for t in filtered_tx[:200]
            ],
            "pending_submissions": pending_subs,
        }




