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
"""SQLAlchemy ORM models for Hotel Concierge, Authority Matrix, SLA Ledger, and iCal sync.

These models run in parallel with the safari onboarding tables and are
created additively via Base.metadata.create_all without altering or breaking
existing safari tables.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base


def _utcnow() -> datetime:
    """Timezone-aware UTC now for defaults and audit logs."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Properties (Hotels, Lodges, Resorts, Camps)
# ---------------------------------------------------------------------------


class PropertyORM(Base):
    """A physical accommodation property (e.g., KHotels Entebbe).

    Scoped to a tenant/company (CompanyORM).
    """

    __tablename__ = "properties"
    __table_args__ = (
        UniqueConstraint("company_id", "slug", name="uq_properties_company_slug"),
        Index("ix_properties_company_active", "company_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="hotel"
    )  # hotel | lodge | camp | resort
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Africa/Kampala"
    )
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_in_time: Mapped[str] = mapped_column(
        String(16), nullable=False, default="14:00"
    )
    check_out_time: Mapped[str] = mapped_column(
        String(16), nullable=False, default="10:00"
    )
    concierge_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="KHotels Concierge"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Room Types & Guaranteed Allotment Blocks
# ---------------------------------------------------------------------------


class RoomTypeORM(Base):
    """Room category within a property (Classic Room, Classic Suite, Lake Suites).

    Includes occupancy rates (single/double), view details, seasonal pricing,
    amenities association, and 'allotment_rooms' for non-PMS partner allotment management.
    """

    __tablename__ = "hotel_room_types"
    __table_args__ = (
        Index("ix_hotel_room_types_prop_active", "property_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="STD"
    )  # e.g. STD, STE, LK_STE, JR_LK
    max_adults: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_children: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    beds: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # e.g. "1 King Bed or 2 Twin Beds"
    size_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    view_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # "City View", "Lake View", "Garden View"
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_rate_usd: Mapped[float] = mapped_column(Float, nullable=False, default=180.0)
    price_single_usd: Mapped[float] = mapped_column(Float, nullable=False, default=180.0)
    price_double_usd: Mapped[float] = mapped_column(Float, nullable=False, default=180.0)
    seasonal_rates_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # JSON seasonal overrides/multipliers
    amenities_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # JSON array of amenity names/IDs
    images_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # JSON array of image objects
    total_rooms: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    allotment_rooms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3
    )  # Allocated to AI direct booking
    release_hours_prior: Mapped[int] = mapped_column(
        Integer, nullable=False, default=48
    )  # Auto-release if unsold
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HotelFacilityPackageORM(Base):
    """Bookable non-room catalogue item: MICE venue, wellness/pool/gym pass, safari or curated package.

    Mirrors `RoomTypeORM` admin power (rates, capacity, photos, hotspots, components) and
    carries carousel merchandising controls for the public `/hotel` showcase.
    """

    __tablename__ = "hotel_facility_packages"
    __table_args__ = (Index("ix_hotel_facility_pkg_prop", "property_id", "category"),)

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    short_title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="curated_package"
    )  # mice_conference | wellness_facility | safari_package | curated_package
    category_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pricing_basis: Mapped[str] = mapped_column(
        String(32), nullable=False, default="per_night"
    )  # per_night | per_delegate_day | flat_venue_day | day_pass_non_resident | per_session
    price_single_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    price_double_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    resident_rate_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    non_resident_rate_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    size_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    view_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    layout: Mapped[str | None] = mapped_column(String(200), nullable=True)
    max_capacity_pax: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allotment_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    linked_room_type_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    images_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    hotspots_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    components_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Carousel merchandising
    is_featured_on_carousel: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    carousel_sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_default_spotlight: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# Hotel & Room Amenities (Universal wellness + In-Room Features)
# ---------------------------------------------------------------------------


class HotelAmenityORM(Base):
    """Amenity definition per property (complimentary wellness, in-room features)."""

    __tablename__ = "hotel_amenities"
    __table_args__ = (
        Index("ix_hotel_amenity_prop", "property_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(
        String(64), nullable=False, default="in_room"
    )  # complimentary_wellness, in_room_beverage, in_room_comfort, view, charged_service
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)  # FontAwesome class
    is_complimentary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_property_wide: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # True for Gym, Steam, 15-min Foot Massage, Swimming Pool (all rooms get access)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )





# ---------------------------------------------------------------------------
# Room Images (Curated Photography, Hero/Gallery Management)
# ---------------------------------------------------------------------------


class RoomImageORM(Base):
    """Curated photography and gallery images for room categories."""

    __tablename__ = "hotel_room_images"
    __table_args__ = (
        Index("ix_hotel_room_img_room", "room_type_id"),
        Index("ix_hotel_room_img_prop", "property_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    room_type_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("hotel_room_types.id", ondelete="CASCADE"), nullable=False, index=True
    )
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    caption: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alt_text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )





# ---------------------------------------------------------------------------
# Rate Plans (Audience-segmented: public, tour_operator, corporate, group)
# ---------------------------------------------------------------------------


class RatePlanORM(Base):
    """Rate plan structure for a property."""

    __tablename__ = "hotel_rate_plans"
    __table_args__ = (
        Index("ix_hotel_rate_plans_prop_aud", "property_id", "audience"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(
        String(128), nullable=False
    )  # e.g. "Standard Best Available Rate", "Verified Tour Operator Rate"
    audience: Mapped[str] = mapped_column(
        String(32), nullable=False, default="public"
    )  # public | resident | tour_operator | corporate | group
    board_basis: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bed_and_breakfast"
    )
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    cancellation_policy: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )





# ---------------------------------------------------------------------------
# Dynamic Authority Matrix (Per property, per tier)
# ---------------------------------------------------------------------------


class AuthorityRuleORM(Base):
    """Dynamic authority threshold for negotiations and approvals.

    Tier 0: AI Concierge (Autonomous Envelope)
    Tier 1: Reservations Manager (Joram / Sarah)
    Tier 2: General Manager (Mr Kash)
    Tier 3: Owner / Board
    """

    __tablename__ = "hotel_authority_rules"
    __table_args__ = (
        Index("ix_hotel_auth_prop_tier", "property_id", "tier"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    tier: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # 0: AI, 1: Res Mgr, 2: GM, 3: Owner
    tier_name: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # e.g. "AI Concierge", "Reservations Manager", "General Manager"
    action_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "discount_pct", "value_add_usd", "room_upgrade", "credit_waiver"
    max_percentage: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )  # e.g. 5.0 for AI, 12.0 for Res Mgr, 20.0 for GM
    max_usd_value: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )  # e.g. 30.0 for AI, 500.0 for Res Mgr, 2500.0 for GM
    requires_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )  # False for Tier 0
    approver_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approver_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approver_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approver_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Dynamic SLA Policies (Response targets, reminders, ladder)
# ---------------------------------------------------------------------------


class SlaPolicyORM(Base):
    """Dynamic SLA configuration per property and intent."""

    __tablename__ = "hotel_sla_policies"
    __table_args__ = (
        Index("ix_hotel_sla_prop_intent", "property_id", "intent"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    intent: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "discount_request", "group_booking", "conference_hall", "airport_shuttle", "front_office_exception"
    target_response_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=15
    )  # SLA limit
    remind_at_pct: Mapped[float] = mapped_column(
        Float, nullable=False, default=50.0
    )  # E.g. at 50% = 7.5 min send reminder
    escalate_after_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=15
    )  # Escalate to next tier on breach
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Africa/Kampala"
    )
    business_hours_start: Mapped[str] = mapped_column(
        String(16), nullable=False, default="08:00"
    )
    business_hours_end: Mapped[str] = mapped_column(
        String(16), nullable=False, default="20:00"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Approval Requests (Ledger of escalations, one-tap decisions, closure receipts)
# ---------------------------------------------------------------------------


class ApprovalRequestORM(Base):
    """Relational record of an escalated approval with exact resolution timestamps."""

    __tablename__ = "hotel_approval_requests"
    __table_args__ = (
        Index("ix_hotel_appr_prop_status", "property_id", "status"),
        Index("ix_hotel_appr_case", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    case_kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="hotel_stay"
    )  # "hotel_stay" or "safari_case"
    request_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "discount_negotiation", "group_offer", "front_office_exception"
    current_tier: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    requested_by: Mapped[str] = mapped_column(
        String(128), nullable=False, default="AI Concierge"
    )
    current_assignee_role: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Reservations Manager"
    )
    current_assignee_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_assignee_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_terms: Mapped[str] = mapped_column(
        String(500), nullable=False
    )  # e.g. "15% discount for 8 rooms, 3 nights"
    ai_recommendation: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )  # e.g. "Counter at 10% + complimentary shuttle; protects margin"
    value_at_risk_usd: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending | reminded | escalated | approved | countered | declined
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    escalated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolution_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # "approved", "countered", "declined"
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    closure_receipt_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )


# ---------------------------------------------------------------------------
# Durable Scheduled Actions (SLA timers, dormant wakeups, release triggers)
# ---------------------------------------------------------------------------


class ScheduledActionORM(Base):
    """Durable timers executed by Cloud Scheduler (POST /internal/sla/tick).

    Eliminates long-running python threads and survives server restarts.
    """

    __tablename__ = "hotel_scheduled_actions"
    __table_args__ = (
        Index("ix_hotel_sched_kind_status_due", "kind", "status", "due_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )  # "sla_reminder", "sla_escalation", "allotment_release", "dormant_wakeup", "memoir_generation"
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )  # pending | completed | failed | cancelled
    idempotency_key: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    executed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# ---------------------------------------------------------------------------
# Universal 2-Way iCal Feeds (Universal PMS/OTA Calendar Bridge)
# ---------------------------------------------------------------------------


class IcalFeedORM(Base):
    """Calendar sync bridge for properties without direct PMS API access."""

    __tablename__ = "hotel_ical_feeds"
    __table_args__ = (
        Index("ix_hotel_ical_prop_dir", "property_id", "direction"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    room_type_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("hotel_room_types.id"), nullable=True
    )
    direction: Mapped[str] = mapped_column(
        String(16), nullable=False
    )  # "inbound" (poll from PMS) or "outbound" (exported to PMS/OTA)
    feed_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )  # Source URL for inbound feeds
    token: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False
    )  # Token used in outbound URL
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )





# ---------------------------------------------------------------------------
# Hotel Staff & Escalation Workers (With Tier, Notifications & On-Duty Status)
# ---------------------------------------------------------------------------


class HotelStaffORM(Base):
    """Hotel staff members and escalation contacts for approvals, alerts, and dynamic concierge pairing."""

    __tablename__ = "hotel_staff"
    __table_args__ = (
        Index("ix_hotel_staff_prop_tier", "property_id", "tier"),
        Index("ix_hotel_staff_prop_duty", "property_id", "is_on_duty"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "Reservations Manager", "General Manager", "Front Office Receptionist", "Owner"
    tier: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )  # 0: Staff / Front Office, 1: Res Mgr, 2: GM, 3: Owner
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)  # WhatsApp / Phone (E.164)
    receives_approval_requests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    receives_closure_receipts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    receives_sla_reminders: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_on_duty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pin_code: Mapped[str | None] = mapped_column(String(32), nullable=True, default="1234")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# OTA Inbound Ingestion Log (Layer 3 Inbound Booking Tracker)
# ---------------------------------------------------------------------------


class OtaBookingLogORM(Base):
    """Log of automatically ingested OTA email confirmations via Resend."""

    __tablename__ = "hotel_ota_booking_logs"
    __table_args__ = (
        Index("ix_hotel_ota_prop_channel", "property_id", "source_channel"),
        Index("ix_hotel_ota_ref", "ota_confirmation_no"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_channel: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # "booking_com", "expedia", "agoda", "direct_forward"
    ota_confirmation_no: Mapped[str] = mapped_column(String(128), nullable=False)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    check_in_date: Mapped[str] = mapped_column(String(32), nullable=False)
    check_out_date: Mapped[str] = mapped_column(String(32), nullable=False)
    room_type_name: Mapped[str] = mapped_column(String(128), nullable=False)
    num_adults: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    num_children: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payout_total_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    raw_email_subject: Mapped[str] = mapped_column(Text, nullable=False)
    raw_email_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="created"
    )  # "created", "duplicate_ignored", "failed"
    guest_id_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # "passport", "national_id"
    guest_id_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)  # e.g. "A****892"
    id_document_disposed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )  # Compliant with Uganda Data Protection and Privacy Act 2019
    complimentary_airport_pickup: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # Automatic for direct direct/AI bookings; add-on/concession for OTAs
    billing_instructions_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # e.g. {"booker_name": "UNDP Uganda", "covered_by_booker": ["accommodation", "breakfast", "conference_ddr"], "covered_by_guest": ["beverage_alcohol", "laundry", "spa_healthclub"]}
    rate_suppressed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # Confidential tour operator / wholesale rate hiding
    tour_operator_voucher: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )  # e.g. "Matoke-Tours-Voucher-#MT-884"
    is_non_resident_delegate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # True for conference day delegates / health club walk-ins
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )




    @property
    def assigned_room_number(self) -> str | None:
        """Extract assigned physical room number via BookingMetadataCodec."""
        from app.services.hotel_domain_service import BookingMetadataCodec

        return BookingMetadataCodec.get_assigned_room(self.raw_email_snippet)

    @property
    def operational_business_date(self) -> str | None:
        """Extract stamped night-audit business date via BookingMetadataCodec."""
        from app.services.hotel_domain_service import BookingMetadataCodec

        return BookingMetadataCodec.get_business_date(self.raw_email_snippet)


class HotelRegistrationCardORM(Base):
    """Hotel Guest Registration Card & Damage/Incidentals Liability Agreement.

    Supports both digital eRegistration (Guest PWA mobile + Front Desk Tablet Kiosk
    with PNG canvas signature) and the East Africa non-digital fallback (printed
    wet-ink physical paper registration cards logged by Reception with optional scan).
    """

    __tablename__ = "hotel_registration_cards"
    __table_args__ = (
        Index("ix_hotel_reg_prop_stay", "property_id", "stay_ref"),
        Index("ix_hotel_reg_prop_status", "property_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True, default="prop_khotels_entebbe"
    )
    stay_ref: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    ota_booking_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(128), nullable=True)
    id_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # "passport", "national_id", "driving_permit"
    id_number_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)
    id_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    emergency_contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vehicle_plate: Mapped[str | None] = mapped_column(String(64), nullable=True)
    num_adults: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    num_children: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    check_in_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    check_out_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    room_type_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    room_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    registration_channel: Mapped[str] = mapped_column(
        String(32), nullable=False, default="guest_mobile"
    )  # "guest_mobile", "front_desk_tablet", "paper_signed"
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # "pending", "signed_digital", "signed_paper"
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False, default="2026-v1")
    policy_text_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    accepted_terms_and_damages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    accepted_incidentals_policy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    accepted_house_rules: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    signature_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    paper_form_serial: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paper_scan_artifact_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    paper_scan_content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    signer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_by_staff_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_by_staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signed_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signed_user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class HotelRoomChangeRequestORM(Base):
    """Industry-standard guest room move / category upgrade request & front-desk execution log.

    Preserves 0-overlap physical room integrity and keycard security by routing requests
    through Reception approval, Folio B delta posting, and Housekeeping turnaround for occupied rooms.
    """

    __tablename__ = "hotel_room_change_requests"
    __table_args__ = (
        Index("ix_hotel_rc_prop_stay", "property_id", "stay_ref"),
        Index("ix_hotel_rc_prop_status", "property_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True, default="prop_khotels_entebbe"
    )
    stay_ref: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    ota_booking_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    current_room_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_room_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requested_room_type: Mapped[str] = mapped_column(String(128), nullable=False)
    preferred_room_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(
        String(64), nullable=False, default="upgrade"
    )  # "upgrade", "noise_or_view", "bed_configuration", "maintenance_issue", "accessibility", "other"
    guest_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    stay_phase: Mapped[str] = mapped_column(String(32), nullable=False, default="pre_arrival")  # "pre_arrival", "in_house"
    nightly_delta_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_delta_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    nights_remaining: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_complimentary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # "pending", "approved_completed", "declined"
    assigned_new_room_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    folio_charge_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handled_by_staff_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    staff_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HotelStaffNotificationORM(Base):
    """Durable property-scoped real-time alert log for inbound OTAs, escalations, SLA breaches, and room moves."""

    __tablename__ = "hotel_staff_notifications"
    __table_args__ = (
        Index("ix_hotel_notif_prop_read", "property_id", "is_read", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True, default="prop_khotels_entebbe"
    )
    category: Mapped[str] = mapped_column(
        String(48), nullable=False, default="ota_inbound"
    )  # "ota_inbound", "ota_payment_failed", "ota_cancellation", "escalation", "sla_breach", "room_change"
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="high")  # "info", "high", "critical"
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_channel: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stay_ref: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_role: Mapped[str | None] = mapped_column(String(128), nullable=True)
    target_staff_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_alert_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    whatsapp_alert_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dedup_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# TypeSafe AI Jev Decision Coprocessor Audit & Cost Telemetry Log
# ---------------------------------------------------------------------------


class JevDecisionLogORM(Base):
    """Audit trail of TypeSafe AI Jev (Choice / Noul / Score) decisions, confidence, fallback, and token savings."""

    __tablename__ = "hotel_jev_decision_logs"
    __table_args__ = (
        Index("ix_hotel_jev_prop_created", "property_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    primitive: Mapped[str] = mapped_column(
        String(32), nullable=False, default="Choice"
    )  # "Choice" | "Noul" | "Score"
    task_area: Mapped[str] = mapped_column(
        String(64), nullable=False, default="coordinator_routing"
    )  # "coordinator_routing", "lead_priority_score", "lost_reason_classification", "faq_vs_research", "proposal_change_intent"
    input_snippet: Mapped[str] = mapped_column(String(500), nullable=False)
    decision_label: Mapped[str] = mapped_column(String(128), nullable=False)
    score_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.92)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=118.0)
    mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="shadow"
    )  # "shadow" | "active"
    fallback_triggered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fallback_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    jev_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=420)
    gemini_tokens_saved: Mapped[int] = mapped_column(Integer, nullable=False, default=1450)
    estimated_savings_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.000417)
    explanation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )





# ---------------------------------------------------------------------------
# Abandoned-Booking Intelligence & Nurture / Dormant / Win-Back Ledger
# ---------------------------------------------------------------------------


class AbandonedBookingInsightORM(Base):
    """3-Layer Abandoned-Booking Intelligence (Funnel Metadata + 1-Tap Poll + AI Thread Classification + MLOps Risk)."""

    __tablename__ = "hotel_abandoned_booking_insights"
    __table_args__ = (
        Index("ix_hotel_aband_prop_state", "property_id", "lifecycle_state"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_channel: Mapped[str] = mapped_column(String(64), nullable=False, default="WhatsApp")
    room_type_name: Mapped[str] = mapped_column(String(128), nullable=False, default="Classic Room / Standard Room")
    stay_nights: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    value_at_risk_usd: Mapped[float] = mapped_column(Float, nullable=False, default=540.0)
    drop_off_stage: Mapped[str] = mapped_column(
        String(64), nullable=False, default="deposit_link_unpaid"
    )  # "quote_opened", "deposit_link_unpaid", "negotiation_stalled", "hold_expired"
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="abandoned"
    )  # "abandoned" | "nurture" | "dormant" | "won_back"
    wake_up_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    one_tap_poll_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    one_tap_poll_response: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # Guest 1-tap selection: "price_too_high", "dates_unavailable", "found_cheaper_ota", "trip_postponed", "slow_reply"
    ai_classified_reason: Mapped[str] = mapped_column(
        String(64), nullable=False, default="found_cheaper_ota"
    )  # Mandatory lost-reason code from Jev/Gemini thread analysis
    ai_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.91)
    churn_risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=82)
    lead_priority_score: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    lead_score_breakdown_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    chat_excerpt: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    winback_offer: Mapped[str | None] = mapped_column(String(500), nullable=True)
    winback_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # "pending" | "offer_sent" | "dormant_scheduled" | "recovered"
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# In-House Guest Service Requests & F&B Menu Order SLA Routing
# ---------------------------------------------------------------------------


class GuestServiceRequestORM(Base):
    """In-house guest requests (F&B menu orders, Housekeeping, Maintenance, Transport) with SLA clock & supervisor escalation."""

    __tablename__ = "hotel_guest_service_requests"
    __table_args__ = (
        Index("ix_hotel_srv_prop_status", "property_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    room_number: Mapped[str] = mapped_column(String(32), nullable=False, default="104")
    department: Mapped[str] = mapped_column(
        String(32), nullable=False, default="f_and_b"
    )  # "f_and_b" | "housekeeping" | "maintenance" | "transport" | "front_desk"
    request_title: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_items: Mapped[str] = mapped_column(Text, nullable=False)
    item_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    alternative_offered: Mapped[str | None] = mapped_column(String(500), nullable=True)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    assigned_staff_name: Mapped[str] = mapped_column(String(128), nullable=False, default="Chef Emmanuel")
    assigned_staff_role: Mapped[str] = mapped_column(String(64), nullable=False, default="Executive Kitchen & F&B")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # "pending" | "alternative_suggested" | "acknowledged" | "escalated_to_supervisor" | "served_posted_to_folio"
    sla_target_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )



    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    folio_posted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_rushed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


# ---------------------------------------------------------------------------
# Property Operational Policies (Seasonal Guard, Business-Date Late-Close, Jev Config, RBAC)
# ---------------------------------------------------------------------------


class HotelOperationalPolicyORM(Base):
    """Configurable property policies: seasonal occupancy mode, late-close business date cutoff, Jev tenant config, and RBAC."""

    __tablename__ = "hotel_operational_policies"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), unique=True, nullable=False, index=True
    )
    seasonal_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="average"
    )  # "low" (~20% occ) | "average" (~50% occ) | "peak" (~100% occ)
    pause_ota_promos_in_peak: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    business_date_cutoff_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4
    )  # 04:00 EAT cutoff so late check-ins/bar bills between 00:00-04:00 land on the prior business date
    active_business_date: Mapped[str] = mapped_column(
        String(32), nullable=False, default="2026-11-02"
    )
    jev_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active"
    )  # "shadow" | "active" | "disabled"
    jev_confidence_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.82)
    jev_timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=250)
    jev_kill_switch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    channel_manager_vendor: Mapped[str] = mapped_column(
        String(128), nullable=False, default="SiteMinder / Cloudbeds 2-Way Bridge"
    )
    pms_vendor: Mapped[str] = mapped_column(
        String(128), nullable=False, default="KHotels HMS & Night-Audit Folio Ledger"
    )
    last_channel_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rbac_matrix_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    usd_to_ugx_rate: Mapped[float] = mapped_column(Float, nullable=False, default=3750.0)
    momo_merchant_code: Mapped[str] = mapped_column(String(64), nullable=False, default="619420")
    airtel_merchant_code: Mapped[str] = mapped_column(String(64), nullable=False, default="KHOTELS")
    absa_pos_terminal_id: Mapped[str] = mapped_column(String(64), nullable=False, default="ABSA-ENT-01")
    equity_pos_terminal_id: Mapped[str] = mapped_column(String(64), nullable=False, default="EQTY-ENT-02")
    stk_push_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_pay_on_arrival: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class HotelPropertyConfigORM(Base):
    """Per-hotel isolated settings & individual homepage CMS configuration.

    Implements a non-breaking 2-tier cascade: any field left ``None`` on this
    row falls back automatically to the global platform ``Settings`` in
    ``app/settings.py`` so single-hotel deployments and legacy callers continue
    to work without modification.
    """

    __tablename__ = "hotel_property_configs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), unique=True, nullable=False, index=True
    )

    # 1. Per-Hotel OTA Email Host (IMAP + Webhook) Overrides
    ota_imap_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ota_imap_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ota_imap_user: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ota_imap_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ota_imap_use_ssl: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    ota_imap_folder: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ota_imap_search_criteria: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ota_inbound_webhook_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # 2. Per-Hotel Commercial, Escalation & Notification Overrides
    from_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gm_escalation_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whatsapp_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deposit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_ai_discount_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_sla_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 3. Per-Hotel Decision Engine & Outbound Email API Keys (Optional Property Overrides)
    sage2_api_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    jev_api_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resend_api_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # 4. Per-Hotel Individual Homepage / Website CMS Branding
    brand_color: Mapped[str] = mapped_column(String(32), nullable=False, default="#FF385C")
    hero_badge: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hero_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    hero_subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    hero_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    direct_perk_label: Mapped[str] = mapped_column(
        String(128), nullable=False, default="Free Airport Transfer"
    )
    airport_lifeline_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    airport_lifeline_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    cuisine_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cuisine_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    room_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    dining_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    chauffeur_image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    guest_background_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # 5. Per-Hotel External Payment Gateway & Merchant Credentials
    payment_gateway_vendor: Mapped[str | None] = mapped_column(String(64), nullable=True, default="Pesapal Uganda")
    payment_gateway_link: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)
    payment_gateway_merchant_id: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
    payment_gateway_api_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stripe_publishable_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stripe_secret_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stripe_webhook_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flutterwave_public_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flutterwave_secret_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flutterwave_encryption_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flutterwave_merchant_id: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
    flutterwave_webhook_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pesapal_consumer_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pesapal_consumer_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pesapal_ipn_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flexipay_client_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flexipay_client_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    flexipay_merchant_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bank_wire_details: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Live Flight Arrival Tracking & EBB Touchdown Chauffeur Dispatch
# ---------------------------------------------------------------------------


class FlightArrivalTrackingORM(Base):
    """Live flight tracking for EBB arrivals (Runway 17/35) and automated chauffeur dispatch."""

    __tablename__ = "hotel_flight_arrivals"
    __table_args__ = (
        Index("ix_hotel_flight_prop_status", "property_id", "status"),
        Index("ix_hotel_flight_num", "flight_number"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    flight_number: Mapped[str] = mapped_column(String(32), nullable=False)  # e.g. "QR1383", "EK729"
    airline: Mapped[str] = mapped_column(String(64), nullable=False)  # "Qatar Airways"
    origin_airport: Mapped[str] = mapped_column(String(32), nullable=False, default="DOH")
    scheduled_arrival: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    estimated_arrival: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actual_arrival: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="scheduled"
    )  # "scheduled" | "airborne" | "landed" | "baggage_claim" | "chauffeur_dispatched" | "completed"
    assigned_chauffeur_name: Mapped[str] = mapped_column(
        String(128), nullable=False, default="Godfrey (On-Duty Chauffeur)"
    )
    assigned_chauffeur_phone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="+256 702 112233"
    )
    terminal_gate: Mapped[str] = mapped_column(String(32), nullable=False, default="EBB Terminal 1 Arrivals")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Room Housekeeping Turnaround State Machine
# ---------------------------------------------------------------------------


class RoomHousekeepingStatusORM(Base):
    """Housekeeping state machine for all 52 physical units (48 rooms + 4 suites)."""

    __tablename__ = "hotel_room_housekeeping_status"
    __table_args__ = (
        UniqueConstraint("property_id", "room_number", name="uq_prop_room_housekeeping"),
        Index("ix_hotel_hk_prop_status", "property_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    room_number: Mapped[str] = mapped_column(String(32), nullable=False)
    room_category: Mapped[str] = mapped_column(String(64), nullable=False, default="Classic Room")
    floor: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    bed_configuration: Mapped[str | None] = mapped_column(String(64), nullable=True, default="1 King Bed")
    amenities_summary: Mapped[str | None] = mapped_column(String(255), nullable=True, default="Lake Balcony, AC, High-Speed WiFi")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ready_for_checkin"
    )  # "vacant_dirty" | "cleaning_in_progress" | "supervisor_inspected" | "ready_for_checkin" | "out_of_order"
    is_priority_rush: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rush_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    assigned_attendant_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    inspected_by_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_cleaned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Split-Folio Ledger (Master Account vs Personal Incidentals)
# ---------------------------------------------------------------------------


class FolioChargeRecordORM(Base):
    """Dual-folio charge allocation: Folio A (Master Company) vs Folio B (Personal Guest)."""

    __tablename__ = "hotel_folio_charges"
    __table_args__ = (
        Index("ix_hotel_folio_stay_type", "stay_ref", "folio_type"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False)
    room_number: Mapped[str] = mapped_column(String(32), nullable=False, default="104")
    folio_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="personal"
    )  # "master" (company-billed) or "personal" (guest incidentals)
    department: Mapped[str] = mapped_column(
        String(32), nullable=False, default="f_and_b"
    )  # "accommodation", "f_and_b", "spa", "transport", "conference", "laundry", "mini_bar"
    description: Mapped[str] = mapped_column(Text, nullable=False)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    exchange_rate: Mapped[float] = mapped_column(Float, nullable=False, default=3750.0)
    payment_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # "pending", "billed_to_company", "paid_card", "paid_momo", "paid_cash"
    payment_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    authorized_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    verified_by_staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cashier_pin_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    billing_category: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default="incidentals"
    )  # "accommodation", "conference_ddr", "f_and_b_package", "f_and_b_extra", "beverage_alcohol", "laundry", "spa_healthclub", "airport_transfer", "incidentals"
    rate_suppressed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # True when billed under confidential tour operator / B2B wholesale voucher
    is_non_resident: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )  # True for conference day delegates (DDR) and health club / pool walk-ins
    itemized_breakdown_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # JSON array of line items with item name, qty, unit price
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# Shift Handover Briefing & Float Reconciliation Log
# ---------------------------------------------------------------------------


class ShiftHandoverLogORM(Base):
    """Front Desk shift handover audit trail and physical cash / MoMo float reconciliation."""

    __tablename__ = "hotel_shift_handovers"
    __table_args__ = (
        Index("ix_hotel_shift_prop_date", "property_id", "shift_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    shift_period: Mapped[str] = mapped_column(
        String(32), nullable=False, default="morning"
    )  # "morning" (06:00-12:45) | "afternoon" (12:45-22:00) | "night" (22:00-06:00)
    shift_date: Mapped[str] = mapped_column(String(32), nullable=False)
    outgoing_staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default="staff_alice_fo")
    incoming_staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default="staff_timothy_cashier")
    handover_status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")  # "draft", "pending_incoming_ack", "acknowledged_sealed"
    outgoing_staff_name: Mapped[str] = mapped_column(String(128), nullable=False, default="Alice Namubiru")
    outgoing_staff_role: Mapped[str] = mapped_column(String(64), nullable=False, default="Front Office Supervisor")
    incoming_staff_name: Mapped[str] = mapped_column(String(128), nullable=False, default="Night Auditor")
    incoming_staff_role: Mapped[str] = mapped_column(String(64), nullable=False, default="Night Auditor")
    # Front Office Cash Drawer Float ($200 USD and UGX 200,000 baseline)
    opening_float_usd: Mapped[float] = mapped_column(Float, nullable=False, default=200.0)
    opening_float_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=200000.0)
    sales_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sales_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cash_collected_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cash_collected_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    card_collected_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    card_collected_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    momo_collected_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Pre-Authorization Held for Incidentals (OTA Bookings & Walk-ins)
    pre_auth_deposited_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pre_auth_deposited_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pre_auth_deducted_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pre_auth_deducted_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pre_auth_balance_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pre_auth_balance_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Till Closing Float & Reconciliation
    closing_float_usd: Mapped[float] = mapped_column(Float, nullable=False, default=200.0)
    closing_float_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=200000.0)
    float_variance_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    float_variance_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Physical Room Keys Balancing (52 total keys: 48 Classic Rooms + 4 Suites)
    room_keys_counted: Mapped[int] = mapped_column(Integer, nullable=False, default=52)
    room_keys_expected: Mapped[int] = mapped_column(Integer, nullable=False, default=52)
    open_slas_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_arrivals_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    night_audit_status: Mapped[str] = mapped_column(String(32), nullable=False, default="open_late_close")
    handover_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    segmented_notes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    outgoing_pin_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    incoming_pin_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outgoing_signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    incoming_signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_signed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# Group / MICE Bulk Rooming List Ingestion Log
# ---------------------------------------------------------------------------


class BulkRoomingIngestORM(Base):
    """Audit record of batch MICE / conference rooming list ingestion."""

    __tablename__ = "hotel_bulk_rooming_ingests"
    __table_args__ = (
        Index("ix_hotel_bulk_prop", "property_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    group_name: Mapped[str] = mapped_column(String(255), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_delegates: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_rooms_allocated: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    master_folio_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    delegates_json: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_by: Mapped[str] = mapped_column(String(128), nullable=False, default="Alice Namubiru")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


# ---------------------------------------------------------------------------
# System-Wide Operational Audit Trail Log
# ---------------------------------------------------------------------------


class HotelAuditLogORM(Base):
    """System-wide operational audit log for all staff PIN actions, handovers, rate approvals, and payments."""

    __tablename__ = "hotel_audit_logs"
    __table_args__ = (
        Index("ix_hotel_audit_prop_created", "property_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    event_category: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "pin_update", "shift_handover", "rate_approval", "payment_verification", "system_setting"
    event_title: Mapped[str] = mapped_column(String(255), nullable=False)
    staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    staff_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    staff_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# In-House Guest Direct Service & F&B Chat Thread
# ---------------------------------------------------------------------------


class HotelServiceChatMessageORM(Base):
    """Indelible record of two-way in-house service chat messages between guests and staff specialists."""

    __tablename__ = "hotel_service_chat_messages"
    __table_args__ = (
        Index("ix_hotel_service_chat_stay_created", "stay_ref", "created_at"),
        Index("ix_hotel_service_chat_prop", "property_id"),
        Index("ix_hotel_service_chat_req", "service_request_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    service_request_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("hotel_guest_service_requests.id"), nullable=True
    )
    room_number: Mapped[str] = mapped_column(String(32), nullable=False)
    guest_name: Mapped[str] = mapped_column(String(128), nullable=False, default="In-House Guest")
    sender_role: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # "guest" | "chef" | "housekeeping" | "chauffeur" | "engineering" | "front_desk" | "gm"
    sender_name: Mapped[str] = mapped_column(String(128), nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    widget_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )  # "substitution_offer" | "charge_slip" | "sla_timer" | "rating_prompt"
    widget_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    guest_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# betPawa-Style Mobile Money STK Push Transaction Ledger
# ---------------------------------------------------------------------------


class HotelStkPushTransactionORM(Base):
    """betPawa-style Mobile Money STK Push transaction ledger (MTN MoMo & Airtel Money)."""

    __tablename__ = "hotel_stk_push_transactions"
    __table_args__ = (
        Index("ix_hotel_stk_prop_ref", "property_id", "transaction_reference"),
        Index("ix_hotel_stk_stay_ref", "stay_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    transaction_reference: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="mtn")  # "mtn" | "airtel"
    amount_ugx: Mapped[float] = mapped_column(Float, nullable=False)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Float, nullable=False, default=3750.0)
    stay_ref: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    folio_charge_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    guest_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="guest_checkout")  # "guest_checkout" | "ops_desk"
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_pin")  # "pending_pin" | "completed" | "failed" | "cancelled"
    prompt_message: Mapped[str] = mapped_column(Text, nullable=False)
    cashier_staff_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cashier_pin_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pos_bank: Mapped[str | None] = mapped_column(String(32), nullable=True)  # "absa" | "equity"
    terminal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    slip_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    initiated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Canonical Hotel Payment Ledger, Guest Proof Submissions & Payment Links
# ---------------------------------------------------------------------------


class HotelPaymentTransactionORM(Base):
    """Canonical financial receipt/refund ledger for hotel stays and folios."""

    __tablename__ = "hotel_payment_transactions"
    __table_args__ = (
        Index("ix_hotel_pay_tx_prop_stay", "property_id", "stay_ref"),
        Index("ix_hotel_pay_tx_prop_biz", "property_id", "business_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    payment_kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="deposit"
    )  # "deposit" | "balance" | "extra_settlement" | "refund"
    folio_target: Mapped[str] = mapped_column(
        String(16), nullable=False, default="personal"
    )  # "personal" | "master"
    payment_method: Mapped[str] = mapped_column(
        String(64), nullable=False, default="bank_wire"
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    exchange_rate: Mapped[float] = mapped_column(Float, nullable=False, default=3750.0)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="confirmed"
    )  # "confirmed" | "refunded" | "voided"
    external_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(160), unique=True, nullable=True, index=True
    )
    verified_by_staff_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cashier_pin_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_date: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    receipt_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class HotelPaymentSubmissionORM(Base):
    """Guest-submitted out-of-band payment proof (Bank Wire / MoMo / External Link) awaiting Ops verification."""

    __tablename__ = "hotel_payment_submissions"
    __table_args__ = (
        Index("ix_hotel_pay_sub_prop_status", "property_id", "status"),
        Index("ix_hotel_pay_sub_stay", "property_id", "stay_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    guest_name: Mapped[str] = mapped_column(String(255), nullable=False, default="Valued Guest")
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="deposit")
    method: Mapped[str] = mapped_column(
        String(48), nullable=False, default="bank_wire"
    )  # "bank_wire" | "mobile_money" | "external_bank_link" | "cash_promise"
    provider_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(48), nullable=True)
    proof_file_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_review"
    )  # "pending_review" | "approved" | "rejected"
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    linked_transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HotelPaymentLinkORM(Base):
    """Server-generated trackable hosted payment link for hotel deposit, balance, extras, or custom invoice."""

    __tablename__ = "hotel_payment_links"
    __table_args__ = (
        Index("ix_hotel_pay_link_prop_stay", "property_id", "stay_ref"),
        Index("ix_hotel_pay_link_status", "property_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    property_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("properties.id"), nullable=False, index=True
    )
    stay_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    payment_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="deposit")
    folio_target: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_ugx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    gateway_vendor: Mapped[str] = mapped_column(String(64), nullable=False, default="external_bank_link")
    checkout_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    gateway_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active"
    )  # "active" | "paid" | "expired" | "cancelled"
    requires_manual_proof: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    linked_transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


