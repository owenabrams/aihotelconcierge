# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Industry-Standard Guest Room Change & Upgrade Request Service.

Handles both Pre-Arrival room preferences/upgrades and In-House occupied room moves:
- Queries conflict-free clean/inspected rooms (`ready_for_checkin` / `supervisor_inspected`)
- Calculates transparent nightly & remaining-stay rate deltas (complimentary for maintenance)
- Requires Front Desk approval + keycard/room move execution (never unilateral physical room swaps)
- Updates `OtaBookingLogORM`, marks vacated occupied rooms `vacant_dirty` rush turnaround,
  posts verified Folio B upgrade deltas, and alerts staff/guests proactively.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.hotel_models import (
    FolioChargeRecordORM,
    HotelAuditLogORM,
    HotelOperationalPolicyORM,
    HotelRoomChangeRequestORM,
    HotelServiceChatMessageORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    RoomTypeORM,
)

VALID_CHANGE_REASONS = frozenset(
    {"upgrade", "noise_or_view", "bed_configuration", "maintenance_issue", "accessibility", "other"}
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _dates_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    if not (start_a and end_a and start_b and end_b):
        return True
    return start_a < end_b and end_a > start_b


def _compute_nights_remaining(check_in_date: str | None, check_out_date: str | None) -> int:
    try:
        ci = datetime.strptime((check_in_date or "")[:10], "%Y-%m-%d").date()
        co = datetime.strptime((check_out_date or "")[:10], "%Y-%m-%d").date()
        today = _utcnow().date()
        effective_start = max(today, ci)
        return max(1, (co - effective_start).days)
    except Exception:
        return 1


def _compute_total_nights(check_in_date: str | None, check_out_date: str | None) -> int:
    try:
        ci = datetime.strptime((check_in_date or "")[:10], "%Y-%m-%d").date()
        co = datetime.strptime((check_out_date or "")[:10], "%Y-%m-%d").date()
        return max(1, (co - ci).days)
    except Exception:
        return 1


def _serialize_room_change(r: HotelRoomChangeRequestORM) -> dict[str, Any]:
    return {
        "id": r.id,
        "property_id": r.property_id,
        "stay_ref": r.stay_ref,
        "ota_booking_id": r.ota_booking_id,
        "guest_name": r.guest_name,
        "current_room_number": r.current_room_number,
        "current_room_type": r.current_room_type,
        "requested_room_type": r.requested_room_type,
        "preferred_room_number": r.preferred_room_number,
        "reason": r.reason,
        "guest_notes": r.guest_notes,
        "stay_phase": r.stay_phase,
        "nightly_delta_usd": round(float(r.nightly_delta_usd or 0.0), 2),
        "total_delta_usd": round(float(r.total_delta_usd or 0.0), 2),
        "nights_remaining": int(r.nights_remaining or 1),
        "is_complimentary": bool(r.is_complimentary),
        "status": r.status,
        "assigned_new_room_number": r.assigned_new_room_number,
        "folio_charge_id": r.folio_charge_id,
        "handled_by_staff_name": r.handled_by_staff_name,
        "staff_notes": r.staff_notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
    }


async def _find_conflict_free_units(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
) -> list[RoomHousekeepingStatusORM]:
    """Return physical rooms with zero date overlaps for this stay's dates."""
    hk_rows = (
        await session.execute(
            select(RoomHousekeepingStatusORM)
            .where(RoomHousekeepingStatusORM.property_id == property_id)
            .order_by(RoomHousekeepingStatusORM.floor.asc(), RoomHousekeepingStatusORM.room_number.asc())
        )
    ).scalars().all()

    active_stays = (
        await session.execute(
            select(OtaBookingLogORM).where(
                OtaBookingLogORM.property_id == property_id,
                OtaBookingLogORM.id != stay.id,
                OtaBookingLogORM.processing_status.notin_(["cancelled", "checked_out", "duplicate_ignored"]),
            )
        )
    ).scalars().all()

    occupied_rooms: set[str] = set()
    for other in active_stays:
        other_room = (other.assigned_room_number or "").strip()
        if not other_room:
            continue
        if _dates_overlap(stay.check_in_date, stay.check_out_date, other.check_in_date, other.check_out_date):
            occupied_rooms.add(other_room.lower())

    curr_room_low = (stay.assigned_room_number or "").strip().lower()
    available: list[RoomHousekeepingStatusORM] = []
    for u in hk_rows:
        rn_low = (u.room_number or "").strip().lower()
        if not rn_low or rn_low == curr_room_low or rn_low in occupied_rooms:
            continue
        if u.status in ("ready_for_checkin", "supervisor_inspected"):
            available.append(u)
    return available


async def _estimate_current_nightly_rate(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
    room_types: list[RoomTypeORM],
) -> float:
    curr_type_low = (stay.room_type_name or "").strip().lower()
    for rt in room_types:
        if rt.name.lower() in curr_type_low or curr_type_low in rt.name.lower():
            return float(rt.base_rate_usd or 0.0)
    total_nights = _compute_total_nights(stay.check_in_date, stay.check_out_date)
    if stay.payout_total_usd and stay.payout_total_usd > 0:
        return round(float(stay.payout_total_usd) / total_nights, 2)
    return float(room_types[0].base_rate_usd) if room_types else 180.0


def _match_units_for_category(
    cat_name: str,
    available_units: list[RoomHousekeepingStatusORM],
) -> list[dict[str, Any]]:
    cat_low = cat_name.lower()
    keywords = [w for w in cat_low.split() if len(w) > 3 and w not in ("room", "lake", "view")]
    matched: list[RoomHousekeepingStatusORM] = []
    for u in available_units:
        u_cat = (u.room_category or "").lower()
        if cat_low in u_cat or u_cat in cat_low or any(kw in u_cat for kw in keywords):
            matched.append(u)
    if not matched:
        matched = available_units[:5]
    return [
        {
            "room_number": u.room_number,
            "floor": u.floor,
            "room_category": u.room_category,
            "bed_configuration": u.bed_configuration,
            "status": u.status,
        }
        for u in matched[:8]
    ]


async def list_room_change_options(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
) -> dict[str, Any]:
    """Return available room categories, conflict-free clean rooms, transparent rate deltas, and existing requests."""
    room_types = (
        await session.execute(
            select(RoomTypeORM)
            .where(RoomTypeORM.property_id == property_id, RoomTypeORM.is_active.is_(True))
            .order_by(RoomTypeORM.base_rate_usd.asc())
        )
    ).scalars().all()

    available_units = await _find_conflict_free_units(session, property_id, stay)
    nights_rem = _compute_nights_remaining(stay.check_in_date, stay.check_out_date)
    curr_rate = await _estimate_current_nightly_rate(session, property_id, stay, list(room_types))
    is_suppressed = bool(getattr(stay, "rate_suppressed", False))

    categories = []
    for rt in room_types:
        delta = max(0.0, round(float(rt.base_rate_usd or 0.0) - curr_rate, 2))
        total_delta = round(delta * nights_rem, 2)
        units = _match_units_for_category(rt.name, available_units)
        categories.append(
            {
                "room_type_id": rt.id,
                "room_type_name": rt.name,
                "bed_type": rt.beds,
                "size_sqm": rt.size_m2,
                "nightly_rate_usd": None if is_suppressed else round(float(rt.base_rate_usd or 0.0), 2),
                "nightly_delta_usd": None if is_suppressed else delta,
                "total_delta_usd": None if is_suppressed else total_delta,
                "is_same_or_complimentary": delta <= 0.0,
                "available_units_count": len(units),
                "available_units": units,
            }
        )

    existing_reqs = (
        await session.execute(
            select(HotelRoomChangeRequestORM)
            .where(
                HotelRoomChangeRequestORM.property_id == property_id,
                or_(
                    HotelRoomChangeRequestORM.stay_ref == stay.ota_confirmation_no,
                    HotelRoomChangeRequestORM.ota_booking_id == stay.id,
                ),
            )
            .order_by(desc(HotelRoomChangeRequestORM.created_at))
        )
    ).scalars().all()

    return {
        "property_id": property_id,
        "stay_ref": stay.ota_confirmation_no,
        "current_room_number": stay.assigned_room_number,
        "current_room_type": stay.room_type_name,
        "nights_remaining": nights_rem,
        "stay_phase": "in_house" if (stay.processing_status or "").lower() == "checked_in" else "pre_arrival",
        "rate_suppressed": is_suppressed,
        "categories": categories,
        "conflict_free_units": [
            {
                "room_number": u.room_number,
                "room_category": u.room_category,
                "bed_configuration": u.bed_configuration,
                "floor": u.floor,
                "status": u.status,
            }
            for u in available_units[:20]
        ],
        "requests": [_serialize_room_change(r) for r in existing_reqs],
    }


async def create_room_change_request(
    session: AsyncSession,
    property_id: str,
    stay: OtaBookingLogORM,
    *,
    requested_room_type: str,
    reason: str = "upgrade",
    preferred_room_number: str | None = None,
    guest_notes: str | None = None,
) -> dict[str, Any]:
    """Create a pending Front Desk Room Change / Upgrade request without unilaterally moving the guest."""
    clean_type = (requested_room_type or stay.room_type_name or "Classic Room").strip()
    clean_reason = (reason or "upgrade").strip().lower()
    if clean_reason not in VALID_CHANGE_REASONS:
        clean_reason = "other"

    stay_phase = "in_house" if (stay.processing_status or "").lower() == "checked_in" else "pre_arrival"
    nights_rem = _compute_nights_remaining(stay.check_in_date, stay.check_out_date)

    room_types = (
        await session.execute(
            select(RoomTypeORM).where(RoomTypeORM.property_id == property_id, RoomTypeORM.is_active.is_(True))
        )
    ).scalars().all()
    curr_rate = await _estimate_current_nightly_rate(session, property_id, stay, list(room_types))
    target_rt = next(
        (rt for rt in room_types if rt.name.lower() == clean_type.lower() or clean_type.lower() in rt.name.lower()),
        None,
    )
    target_rate = float(target_rt.base_rate_usd) if target_rt else curr_rate

    if clean_reason == "maintenance_issue":
        nightly_delta = 0.0
        total_delta = 0.0
        is_complimentary = True
    else:
        nightly_delta = max(0.0, round(target_rate - curr_rate, 2))
        total_delta = round(nightly_delta * nights_rem, 2)
        is_complimentary = total_delta <= 0.0

    req = HotelRoomChangeRequestORM(
        id=f"rc_{uuid.uuid4().hex[:12]}",
        property_id=property_id,
        stay_ref=stay.ota_confirmation_no,
        ota_booking_id=stay.id,
        guest_name=stay.guest_name,
        current_room_number=stay.assigned_room_number,
        current_room_type=stay.room_type_name,
        requested_room_type=target_rt.name if target_rt else clean_type,
        preferred_room_number=(preferred_room_number or "").strip() or None,
        reason=clean_reason,
        guest_notes=(guest_notes or "").strip() or None,
        stay_phase=stay_phase,
        nightly_delta_usd=nightly_delta,
        total_delta_usd=total_delta,
        nights_remaining=nights_rem,
        is_complimentary=is_complimentary,
        status="pending",
        created_at=_utcnow(),
    )
    session.add(req)

    # Log guest-visible message into Reception thread
    delta_txt = "Complimentary / Same Tier" if is_complimentary else f"+${nightly_delta:.2f}/night (+${total_delta:.2f} total for {nights_rem} night(s))"
    session.add(
        HotelServiceChatMessageORM(
            id=f"schat_rc_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            stay_ref=stay.ota_confirmation_no,
            room_number=stay.assigned_room_number or "Pre-Arrival",
            guest_name=stay.guest_name,
            sender_role="guest",
            sender_name=stay.guest_name,
            message_text=(
                f"Room Change Request ({clean_reason.replace('_', ' ').title()}): Moving from "
                f"{stay.assigned_room_number or 'Unassigned'} ({stay.room_type_name}) to {req.requested_room_type}"
                + (f" (Preferred Room {req.preferred_room_number})" if req.preferred_room_number else "")
                + f". Rate Delta: {delta_txt}. {req.guest_notes or ''}"
            ).strip(),
            created_at=_utcnow(),
        )
    )
    await session.flush()

    from app.services.hotel_notification_service import dispatch_staff_notification

    await dispatch_staff_notification(
        session,
        property_id,
        category="room_change",
        severity="high" if (stay_phase == "in_house" or clean_reason == "maintenance_issue") else "info",
        title=f"Room Change Request: {stay.guest_name} ({stay.ota_confirmation_no})",
        message=(
            f"{stay.guest_name} requested a {stay_phase.replace('_', '-')} room change to {req.requested_room_type}"
            + (f" (Preferred Room {req.preferred_room_number})" if req.preferred_room_number else "")
            + f" due to {clean_reason.replace('_', ' ')}. Quote impact: {delta_txt}."
        ),
        stay_ref=stay.ota_confirmation_no,
        source_channel="Guest Portal",
        target_role="Front Office Supervisor",
        commit=False,
    )
    await session.commit()
    return _serialize_room_change(req)


async def list_room_change_requests_for_property(
    session: AsyncSession,
    property_id: str,
    *,
    stay_ref: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    stmt = select(HotelRoomChangeRequestORM).where(HotelRoomChangeRequestORM.property_id == property_id)
    if stay_ref:
        stmt = stmt.where(HotelRoomChangeRequestORM.stay_ref == stay_ref)
    if status and status != "all":
        stmt = stmt.where(HotelRoomChangeRequestORM.status == status)
    stmt = stmt.order_by(desc(HotelRoomChangeRequestORM.created_at))
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_room_change(r) for r in rows]


async def resolve_room_change_request(
    session: AsyncSession,
    property_id: str,
    request_id: str,
    *,
    action: str,
    new_room_number: str | None = None,
    waive_upgrade_fee: bool = False,
    staff_name: str = "Alice Namubiru",
    staff_notes: str | None = None,
) -> dict[str, Any]:
    """Approve & execute a verified zero-overlap room move, OR politely decline."""
    from app.services.hotel_domain_service import BookingMetadataCodec

    req = (
        await session.execute(
            select(HotelRoomChangeRequestORM).where(
                HotelRoomChangeRequestORM.property_id == property_id,
                HotelRoomChangeRequestORM.id == request_id,
            ).limit(1)
        )
    ).scalars().first()
    if not req:
        raise KeyError(f"Room change request '{request_id}' not found for property '{property_id}'.")

    stay = (
        await session.execute(
            select(OtaBookingLogORM).where(
                OtaBookingLogORM.property_id == property_id,
                or_(
                    OtaBookingLogORM.ota_confirmation_no == req.stay_ref,
                    OtaBookingLogORM.id == req.ota_booking_id,
                ),
            ).limit(1)
        )
    ).scalars().first()
    if not stay:
        raise KeyError(f"Associated stay '{req.stay_ref}' not found.")

    clean_action = (action or "").strip().lower()
    now = _utcnow()

    if clean_action == "decline":
        req.status = "declined"
        req.handled_by_staff_name = staff_name
        req.staff_notes = (staff_notes or "Requested room category unavailable for those dates.").strip()
        req.resolved_at = now
        session.add(
            HotelServiceChatMessageORM(
                id=f"schat_rcr_{uuid.uuid4().hex[:10]}",
                property_id=property_id,
                stay_ref=stay.ota_confirmation_no,
                room_number=stay.assigned_room_number or "Reception",
                guest_name=stay.guest_name,
                sender_role="front_desk",
                sender_name=staff_name,
                message_text=f"Regarding your Room Change Request: {req.staff_notes}",
                created_at=now,
            )
        )
        await session.commit()
        return _serialize_room_change(req)

    if clean_action != "approve":
        raise ValueError("Action must be 'approve' or 'decline'.")

    available_units = await _find_conflict_free_units(session, property_id, stay)
    available_map = {u.room_number.strip().lower(): u for u in available_units}

    target_room_clean = (new_room_number or req.preferred_room_number or "").strip()
    if target_room_clean:
        # Check strict date overlap across active stays on this property
        active_others = (
            await session.execute(
                select(OtaBookingLogORM).where(
                    OtaBookingLogORM.property_id == property_id,
                    OtaBookingLogORM.id != stay.id,
                    OtaBookingLogORM.processing_status.notin_(["cancelled", "checked_out", "duplicate_ignored"]),
                )
            )
        ).scalars().all()
        for other in active_others:
            if (other.assigned_room_number or "").strip().lower() == target_room_clean.lower():
                if _dates_overlap(stay.check_in_date, stay.check_out_date, other.check_in_date, other.check_out_date):
                    raise ValueError(
                        f"Room {target_room_clean} overlaps with booking {other.ota_confirmation_no} ({other.check_in_date} to {other.check_out_date})."
                    )
        chosen_room = target_room_clean
    else:
        matched = _match_units_for_category(req.requested_room_type, available_units)
        if not matched:
            raise ValueError(f"No conflict-free clean rooms available for {req.requested_room_type}.")
        chosen_room = str(matched[0]["room_number"])

    old_room = stay.assigned_room_number
    stay.raw_email_snippet = BookingMetadataCodec.set_assigned_room(stay.raw_email_snippet, chosen_room)
    if req.requested_room_type:
        stay.room_type_name = req.requested_room_type

    # Flip vacated occupied room to priority housekeeping turnaround
    if old_room and old_room.strip().lower() != chosen_room.lower() and (stay.processing_status or "").lower() == "checked_in":
        old_hk = (
            await session.execute(
                select(RoomHousekeepingStatusORM).where(
                    RoomHousekeepingStatusORM.property_id == property_id,
                    RoomHousekeepingStatusORM.room_number == old_room,
                ).limit(1)
            )
        ).scalars().first()
        if old_hk:
            old_hk.status = "vacant_dirty"
            old_hk.is_priority_rush = True
            old_hk.rush_reason = f"Guest Room Move Turnaround ({old_room} -> {chosen_room})"
            old_hk.notes = f"Guest relocated to Room {chosen_room} by {staff_name}"

    # Post Folio B upgrade fee delta if applicable & not waived
    charge_id: str | None = None
    if req.total_delta_usd > 0 and not waive_upgrade_fee and req.reason != "maintenance_issue":
        pol = (
            await session.execute(
                select(HotelOperationalPolicyORM).where(HotelOperationalPolicyORM.property_id == property_id).limit(1)
            )
        ).scalars().first()
        rate = float(pol.usd_to_ugx_rate) if pol and pol.usd_to_ugx_rate else 3750.0
        charge_id = f"fchg_rc_{uuid.uuid4().hex[:10]}"
        session.add(
            FolioChargeRecordORM(
                id=charge_id,
                property_id=property_id,
                stay_ref=stay.ota_confirmation_no,
                guest_name=stay.guest_name,
                room_number=chosen_room,
                folio_type="personal",
                department="accommodation",
                billing_category="room_upgrade",
                rate_suppressed=bool(getattr(stay, "rate_suppressed", False)),
                description=f"Room Upgrade to {req.requested_room_type} (Room {chosen_room}, {req.nights_remaining} night(s))",
                amount_usd=req.total_delta_usd,
                amount_ugx=round(req.total_delta_usd * rate, 2),
                exchange_rate=rate,
                payment_status="pending",
                authorized_by=staff_name,
                posted_at=now,
            )
        )
    elif waive_upgrade_fee:
        req.is_complimentary = True
        req.total_delta_usd = 0.0

    req.status = "approved_completed"
    req.assigned_new_room_number = chosen_room
    req.folio_charge_id = charge_id
    req.handled_by_staff_name = staff_name
    req.staff_notes = (staff_notes or f"Assigned Room {chosen_room}; old keycards deactivated upon key swap.").strip()
    req.resolved_at = now

    session.add(
        HotelAuditLogORM(
            id=f"aud_rc_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            event_category="room_change",
            event_title=f"Room Move Executed: {stay.ota_confirmation_no} ({old_room or 'Unassigned'} -> {chosen_room})",
            staff_name=staff_name,
            staff_role="Front Office Reception",
            details_json=json.dumps({
                "request_id": req.id,
                "stay_ref": stay.ota_confirmation_no,
                "old_room": old_room,
                "new_room": chosen_room,
                "requested_room_type": req.requested_room_type,
                "folio_charge_id": charge_id,
                "total_delta_usd": req.total_delta_usd,
            }),
            status="success",
        )
    )
    session.add(
        HotelServiceChatMessageORM(
            id=f"schat_rca_{uuid.uuid4().hex[:10]}",
            property_id=property_id,
            stay_ref=stay.ota_confirmation_no,
            room_number=chosen_room,
            guest_name=stay.guest_name,
            sender_role="front_desk",
            sender_name=staff_name,
            message_text=(
                f"Room Change Approved: Your reservation is now updated to Room {chosen_room} "
                f"({req.requested_room_type}). Please swap your keycards at Reception whenever convenient."
            ),
            created_at=now,
        )
    )
    await session.flush()

    try:
        from app.services.hotel_email_service import dispatch_room_change_status_email

        await dispatch_room_change_status_email(session, stay, req)
    except Exception:
        pass

    await session.commit()
    return _serialize_room_change(req)
