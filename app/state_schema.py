# Copyright 2026 Safari Client Onboarding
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
"""The Safari Journey state machine + `SafariCase` pydantic model + ORM tables.

`SafariJourneyStep` is the 8-state enum ("never skip a state" — see README.md
and GEMINI.md). `ALLOWED_TRANSITIONS` is the single source of truth for legal
transitions; `app/resume_handler.py` (Task 2) is the ONLY place that mutates
`SafariCase.current_step`, and it must consult this table.

MVP activated the first five states (`MVP_ACTIVE_STEPS`); Phase A adds
PRE_DEPARTURE (`PHASE_A_ACTIVE_STEPS`). IN_TRIP/POST_TRIP remain real enum
values with inert/placeholder sub-agents so the state machine stays "8-wide"
from day one.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from datetime import date as _date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import (
    JSON,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.vocabulary import VOCABULARY_VERSION


def _utcnow() -> datetime:
    """Timezone-aware UTC now, used for all timestamp defaults."""
    return datetime.now(timezone.utc)


def _new_id() -> str:
    """Generate a new opaque string id (UUID4 hex)."""
    return uuid.uuid4().hex


class SafariJourneyStep(enum.StrEnum):
    """The 8-state safari onboarding journey. Never skip a state.

    See README.md / GEMINI.md "State Machine" sections for the narrative.
    """

    INQUIRY_RECEIVED = "INQUIRY_RECEIVED"
    QUALIFYING = "QUALIFYING"
    PROPOSAL_SENT = "PROPOSAL_SENT"  # idle gate
    NEGOTIATING = "NEGOTIATING"
    DEPOSIT_PAID = "DEPOSIT_PAID"  # payment gate
    PRE_DEPARTURE = "PRE_DEPARTURE"  # post-MVP (inert)
    IN_TRIP = "IN_TRIP"  # active in Phase B
    POST_TRIP = "POST_TRIP"  # post-MVP (inert)


MVP_ACTIVE_STEPS: frozenset[SafariJourneyStep] = frozenset(
    {
        SafariJourneyStep.INQUIRY_RECEIVED,
        SafariJourneyStep.QUALIFYING,
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.NEGOTIATING,
        SafariJourneyStep.DEPOSIT_PAID,
    }
)
"""The first five journey steps, active in the MVP build."""


PHASE_A_ACTIVE_STEPS: frozenset[SafariJourneyStep] = frozenset(
    {
        SafariJourneyStep.INQUIRY_RECEIVED,
        SafariJourneyStep.QUALIFYING,
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.NEGOTIATING,
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
    }
)
"""The first six journey steps, active as of Phase A (adds PRE_DEPARTURE).

`MVP_ACTIVE_STEPS` is left untouched above so its historical "first five"
meaning stays pinned; new Phase A code and prompts reference this set
instead. IN_TRIP/POST_TRIP remain inert placeholders.
"""


PHASE_B_ACTIVE_STEPS: frozenset[SafariJourneyStep] = frozenset(
    {
        SafariJourneyStep.INQUIRY_RECEIVED,
        SafariJourneyStep.QUALIFYING,
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.NEGOTIATING,
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
        SafariJourneyStep.IN_TRIP,
    }
)
"""The first seven journey steps, active as of Phase B (adds IN_TRIP).

`MVP_ACTIVE_STEPS` / `PHASE_A_ACTIVE_STEPS` are left untouched above so their
historical "first five" / "first six" meanings stay pinned; new Phase B code
and prompts reference this set instead. POST_TRIP remains an inert
placeholder (gate reason "not active in Phase B").
"""


PHASE_C_ACTIVE_STEPS: frozenset[SafariJourneyStep] = frozenset(
    {
        SafariJourneyStep.INQUIRY_RECEIVED,
        SafariJourneyStep.QUALIFYING,
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.NEGOTIATING,
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
        SafariJourneyStep.IN_TRIP,
        SafariJourneyStep.POST_TRIP,
    }
)
"""All eight journey steps, active as of Phase C (adds POST_TRIP).

PHASE_B_ACTIVE_STEPS is left untouched above so its historical "first seven"
meaning stays pinned; new Phase C code and prompts reference this set instead.
"""


ALLOWED_TRANSITIONS: dict[SafariJourneyStep, set[SafariJourneyStep]] = {
    SafariJourneyStep.INQUIRY_RECEIVED: {SafariJourneyStep.QUALIFYING},
    SafariJourneyStep.QUALIFYING: {SafariJourneyStep.PROPOSAL_SENT},
    # NOTE: PROPOSAL_SENT -> DEPOSIT_PAID is intentionally NOT allowed.
    # Accepting a proposal moves the case to NEGOTIATING first (via the
    # client-action webhook), then the payment webhook completes
    # DEPOSIT_PAID. This keeps "never skip a state" honest even though a
    # client can accept-and-pay in one sitting.
    SafariJourneyStep.PROPOSAL_SENT: {SafariJourneyStep.NEGOTIATING},
    SafariJourneyStep.NEGOTIATING: {SafariJourneyStep.DEPOSIT_PAID},
    SafariJourneyStep.DEPOSIT_PAID: {SafariJourneyStep.PRE_DEPARTURE},
    SafariJourneyStep.PRE_DEPARTURE: {SafariJourneyStep.IN_TRIP},
    SafariJourneyStep.IN_TRIP: {SafariJourneyStep.POST_TRIP},
    SafariJourneyStep.POST_TRIP: set(),
}
"""Strictly linear transition table: every step has at most one successor."""


# ---------------------------------------------------------------------------
# Pydantic domain models
# ---------------------------------------------------------------------------


class ClientProfile(BaseModel):
    """PII-minimal client contact profile. No passport/health data in MVP."""

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    country: str | None = None
    avatar_artifact_id: str | None = None
    avatar_content_type: str | None = None


class TravelDocumentRecord(BaseModel):
    """Client-uploaded travel document (permit, visa, passport, flight, insurance, vaccination)."""

    id: str = Field(default_factory=_new_id)
    doc_type: Literal["permit", "visa", "passport", "flight", "insurance", "vaccination", "other"] = "permit"
    title: str
    checklist_key: str | None = None
    filename: str | None = None
    content_type: str = "image/jpeg"
    size_bytes: int = 0
    artifact_id: str
    uploaded_at: datetime = Field(default_factory=_utcnow)
    page_count: int | None = None
    extracted_summary: str | None = None
    is_scanned: bool = False
    is_encrypted: bool = False
    extraction_engine: str | None = None


class TripPreferences(BaseModel):
    """Trip preferences captured during the inspiration/discovery conversation."""

    party_size: int | None = None
    budget_usd: int | None = None
    travel_month: str | None = None
    interests: list[str] = Field(default_factory=list)
    duration_days: int | None = None
    travel_date: date | None = None
    """Departure date (Phase A). Drives the client-side countdown and the
    trip brief; optional and independent of `travel_month` (which is a
    free-text preference captured earlier, during qualifying)."""


class BookingVisualSnapshot(BaseModel):
    """One published visual reference retained with an accepted itinerary."""

    id: str | None = None
    storage_url: str
    alt_text: str | None = None
    usage: str | None = None


class BookingLodgeSnapshot(BaseModel):
    """A lodge stay copied into an accepted booking; repeated stays are valid."""

    id: str | None = None
    name: str | None = None
    park: str | None = None
    country: str | None = None
    nights: int = 0
    lat: float | None = None
    lng: float | None = None
    hero_image_url: str | None = None
    visuals: list[BookingVisualSnapshot] = Field(default_factory=list)


class ItineraryDaySnapshot(BaseModel):
    """Exact operator-authored published itinerary day, never regenerated."""

    day_number: int
    date: _date | None = None
    headline: str | None = None
    location: str | None = None
    description: str | None = None
    meals: list[str] | None = None
    lodge: BookingLodgeSnapshot | None = None
    visuals: list[BookingVisualSnapshot] = Field(default_factory=list)


class BookingSnapshot(BaseModel):
    """Immutable accepted-proposal contract consumed after acceptance."""

    proposal_version: int
    package_id: str
    package_name: str | None = None
    price_usd: float
    duration_days: int | None = None
    itinerary: list[ItineraryDaySnapshot] = Field(default_factory=list)
    lodges: list[BookingLodgeSnapshot] = Field(default_factory=list)
    hero_image_url: str | None = None
    visuals: list[BookingVisualSnapshot] = Field(default_factory=list)
    # Frozen at proposal acceptance. ``None`` means this is a legacy booking
    # written before checklist extras were part of the accepted contract.
    pre_departure_checklist_extras: list[dict[str, str]] | None = None
    legacy_normalized: bool = False


class ProposalRecord(BaseModel):
    """One rendered proposal version. Proposals are append-only; the last is active."""

    version: int
    package_id: str
    price_usd: float
    html_artifact_id: str
    token: str
    premium_html_artifact_id: str | None = None
    """Immutable premium HTML artifact reference for this exact proposal version."""
    premium_pdf_artifact_id: str | None = None
    """Immutable premium PDF artifact reference for this exact proposal version."""
    created_at: datetime = Field(default_factory=_utcnow)
    assigned_specialist: str | None = None
    """Display name of the human safari specialist assigned to this case, surfaced
    to the client as the named human touchpoint alongside the proposal (Feature 1).
    Populated server-side in ``internal_create_proposal`` from the case company's
    active escalation agents; ``None`` when no specialist is configured."""
    follow_up: dict[str, Any] | None = None
    """"What to Expect" value-add card generated alongside the proposal (Feature 5):
    weather for the travel month in the primary park, itinerary-specific packing
    tips, and a "Did you know?" park fact. ``None`` when generation was skipped."""
    hero_image_url: str | None = None
    """The proposed package's uploaded hero image URL, snapshotted at proposal
    creation time (from the package dict's own ``hero_image_url`` -- see
    ``_build_package_dict`` in app/catalogue_db.py). Lets the client-portal
    proposal page's `.hero` header show the package's real photo instead of
    its decorative gradient. ``None`` when the package has no hero photo."""
    itinerary_snapshot: list[dict[str, Any]] | None = None
    """Legacy untyped itinerary data retained for historical case JSON."""
    booking_snapshot: BookingSnapshot | None = None
    """Exact published proposal contract, copied unchanged at acceptance."""
    delivery_idempotency_key: str | None = None
    """Stable provider-neutral key for this proposal-ready delivery attempt."""
    delivery_provider: str | None = None
    """Configured provider that accepted the latest recorded delivery attempt."""
    delivery_message_id: str | None = None
    """Provider message id returned for the latest recorded delivery attempt."""
    delivery_attempted_at: datetime | None = None
    """When the latest proposal-ready delivery attempt was recorded."""
    delivery_status: Literal["pending", "attempting", "sent", "failed", "skipped"] = "pending"
    """Durable local send state; ``attempting`` is never blindly retried."""
    delivery_attempt_count: int = 0
    """Number of provider calls begun for this proposal-ready email."""
    delivery_error_category: str | None = None
    """Sanitized failure category, never a provider response body or exception text."""


class EscalationRecord(BaseModel):
    """A human-in-the-loop escalation raised by a sub-agent (e.g. out-of-policy discount)."""

    id: str = Field(default_factory=_new_id)
    reason: str
    thread_blocked: bool = True
    status: Literal["open", "resolved"] = "open"
    created_by: str
    resolved_by: str | None = None
    notes: str | None = None
    approved_discount_pct: float | None = None
    """Exact over-policy discount authorized by staff, if any."""
    created_at: datetime = Field(default_factory=_utcnow)
    resolved_at: datetime | None = None


class CaseEvent(BaseModel):
    """One entry in the append-only audit log for a case.

    `kind` is a free-form str (not an enum) so new event kinds never require
    a schema migration. Known kinds include `state_transition`,
    `payment_confirmed`, `client_action`, `escalation_created`,
    `escalation_resolved`, `proposal_created`, `proposal_updated`,
    `reservation_locked`, plus the Phase A additions: `checklist_updated`,
    `travel_date_set`, `trip_brief_generated`, `auto_advance_failed`, the
    Phase B additions: `sighting_recorded`, `trail_reconstructed`,
    `trip_started`, the Phase C additions: `memoir_generated`,
    `trip_ended`, `rating_submitted`, and the Phase C discovery additions:
    `package_matches`, `wishlist_add`.
    """

    id: str = Field(default_factory=_new_id)
    ts: datetime = Field(default_factory=_utcnow)
    actor: Literal["agent", "client", "ops", "webhook", "system"]
    kind: str
    detail: str | None = None
    payload: dict = Field(default_factory=dict)


PaymentKind = Literal["deposit", "balance", "extra_settlement", "refund"]
ExtraChargeCategory = Literal[
    "upgrade",
    "permit",
    "activity",
    "lodge_incidentals",
    "transport",
    "gear_porter",
    "other",
]
ExtraChargeStatus = Literal["open", "settled", "voided"]


class PaymentRecord(BaseModel):
    """A verified payment installment or refund recorded on a Safari case.

    Written from two paths: the Stripe/sandbox webhook (`provider="stripe"`) and the
    staff manual-payment route (`provider="manual"`, used when a client pays
    out-of-band via bank transfer / cash / mobile money). `amount` is in the
    provider's minor units (cents for USD) on both paths so the ops portal's
    single `/100` display stays uniform. `kind` classifies each ledger entry
    (`deposit`, `balance`, `extra_settlement`, `refund`).
    """

    id: str = Field(default_factory=_new_id)
    checkout_session_id: str
    amount: int
    currency: str
    paid_at: datetime = Field(default_factory=_utcnow)
    event_id: str
    provider: str = "stripe"
    status: str = "confirmed"
    kind: PaymentKind = "deposit"
    payment_method: str | None = None
    reference: str | None = None
    notes: str | None = None


class ExtraChargeRecord(BaseModel):
    """An itemized extra cost or add-on added before, during, or after the safari.

    Audit-safe append ledger: charges are never hard-deleted; staff void them
    (`status="voided"`) with a required reason and timestamp.
    """

    id: str = Field(default_factory=_new_id)
    category: ExtraChargeCategory = "other"
    title: str
    description: str | None = None
    amount_cents: int = Field(gt=0)
    currency: str = "USD"
    incurred_at: datetime = Field(default_factory=_utcnow)
    stage: str = "PRE_DEPARTURE"
    added_by: str = "ops"
    status: ExtraChargeStatus = "open"
    settled_by_payment_id: str | None = None
    void_reason: str | None = None
    voided_by: str | None = None
    voided_at: datetime | None = None


class ChecklistItem(BaseModel):
    """One readiness-checklist entry tracked during PRE_DEPARTURE.

    Self-attested ticks only — no file uploads in Phase A. `status` flips to
    "done" only when the client (or agent, on the client's explicit
    confirmation) says so; `note` carries free text like a policy or flight
    number.
    """

    key: str
    label: str
    status: Literal["pending", "done"] = "pending"
    required: bool = True
    note: str | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None
    """"client" | "agent" | "ops:<email>" — who last changed this item."""


class TripBriefRecord(BaseModel):
    """Metadata for the latest agent-composed, server-rendered trip brief.

    The HTML itself lives in the artifact store (`html_artifact_id`,
    resolved via `LiveSafariManager.store_artifact` / `artifact_response`);
    this record is what gets stored on the case so the brief is never
    regenerated per view.
    """

    version: int
    html_artifact_id: str
    summary: str
    # Grounded facts are a short-lived cache, not durable itinerary truth.
    as_of: datetime | None = None
    expires_at: datetime | None = None
    sources: list[dict[str, str]] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=_utcnow)


class SightingPhoto(BaseModel):
    """A photo attached to a sighting record (bytes live in the media store).

    Only an `artifact_id` reference is stored on the case payload; the image
    bytes are written out-of-band via the media storage adapter
    (`app/adapters/media.py`). EXIF fields are extracted server-side on
    upload; `exif_taken_at` is tz-naive trip-local (DateTimeOriginal).
    """

    artifact_id: str
    content_type: str  # "image/jpeg" | "image/png" | "image/webp"
    size_bytes: int
    exif_taken_at: datetime | None = None
    exif_lat: float | None = None
    exif_lng: float | None = None
    width: int | None = None
    height: int | None = None
    aspect_ratio: float | None = None
    framing_hint: Literal["portrait", "landscape", "square"] | None = None


VALID_MOMENT_KINDS = frozenset({"fauna", "flora", "person_met", "milestone", "culture_audio"})
VALID_VISIBILITY_SCOPES = frozenset({"private", "guide", "trail_pulse"})


class SightingRecord(BaseModel):
    """One append-only journal entry recorded during IN_TRIP.

    This persisted model intentionally accepts historical and future vocabulary
    values. New request models validate current vocabulary; stored case JSON
    must never become unreadable when the append-only vocabulary grows.
    """

    id: str
    captured_at: datetime
    note: str | None = None
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    heading_deg: float | None = None
    photo: SightingPhoto | None = None
    location_source: Literal["client_gps", "exif", "none"] = "none"
    location_discrepancy: bool = False
    recorded_by: str = "client"  # "client" | "agent"
    synced_at: datetime = Field(default_factory=_utcnow)
    moment_kind: str = "fauna"
    visibility_scope: str = "private"
    person_name: str | None = None
    person_role: str | None = None
    encounter_case_id: str | None = None
    elevation_m: float | None = None
    category_slug: str | None = None
    species_slugs: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    provenance: str | None = None
    location_consent: bool = False
    media_consent: bool = False
    moderation_status: str = "pending"
    primary_media_id: str | None = None
    gallery_media_ids: list[str] = Field(default_factory=list)
    story_media_ids: list[str] = Field(default_factory=list)
    location_precision: str | None = None
    evidence_tier: str | None = None
    evidence_summary: str | None = None
    route_chainage_m: float | None = None
    route_progress_pct: float | None = None
    showcase_consent: bool = False
    showcase_consent_at: datetime | None = None
    showcase_attribution: str | None = None
    vocabulary_version: str = VOCABULARY_VERSION

    @field_validator("species_slugs", "tags", "gallery_media_ids", "story_media_ids", mode="before")
    @classmethod
    def normalize_legacy_lists(cls, value: list[str] | None) -> list[str]:
        """Treat legacy JSON ``null`` lists as the historical empty list."""
        return [] if value is None else value


class LocationUpdate(BaseModel):
    """A single GPS breadcrumb posted by the client during IN_TRIP.

    ``lat`` and ``lng`` are required (the PWA's geolocation API always returns
    them). ``accuracy_m``, ``heading_deg``, and ``speed_mps`` are optional
    (device-dependent). ``ts`` is the client clock at capture time.
    """

    lat: float
    lng: float
    accuracy_m: float | None = None
    heading_deg: float | None = None
    speed_mps: float | None = None
    ts: datetime = Field(default_factory=_utcnow)


class CampfirePrompt(BaseModel):
    """A scheduled post-trip reflection prompt delivered to the client."""

    id: str = Field(default_factory=_new_id)
    case_id: str
    prompt_text: str
    schedule_kind: str  # Display label (legacy rows use "2h" / "24h" / "3d" / "7d" / "30d")
    definition_id: str | None = None
    """Stable source definition identity; null only for legacy prompt rows."""
    delivery_channel: str | None = None  # "email" / "in_app_chat" / None
    delivered_at: datetime | None = None
    opened_at: datetime | None = None
    responded_at: datetime | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class SafariCase(BaseModel):
    """The authoritative, DB-persisted state of one client's safari onboarding journey."""

    id: str = Field(default_factory=_new_id)
    session_id: str | None = None
    user_id: str
    company_id: str | None = None
    """Tenant id of the safari operator that owns this case (Stream B). Null on
    pre-migration cases — they are visible to all staff until backfilled. The
    seed script (Task 9) creates the default company with id
    ``Settings.DEFAULT_COMPANY_ID``; new cases should carry that id."""

    current_step: SafariJourneyStep = SafariJourneyStep.INQUIRY_RECEIVED

    client: ClientProfile = Field(default_factory=ClientProfile)
    preferences: TripPreferences | None = None

    proposals: list[ProposalRecord] = Field(default_factory=list)
    escalations: list[EscalationRecord] = Field(default_factory=list)
    payment: PaymentRecord | None = None
    payments: list[PaymentRecord] = Field(default_factory=list)
    """Append-only chronological list of confirmed installments and refunds."""
    extra_charges: list[ExtraChargeRecord] = Field(default_factory=list)
    """Itemized pre-departure, in-trip, and post-trip add-ons / extra costs."""
    checklist: list[ChecklistItem] = Field(default_factory=list)
    trip_brief: TripBriefRecord | None = None
    sightings: list[SightingRecord] = Field(default_factory=list)
    booking: BookingSnapshot | None = None
    """Accepted immutable booking contract. All post-acceptance consumers use this."""
    booking_snapshot: dict[str, Any] | None = None
    """Deprecated untyped legacy payload, retained solely for old persisted JSON."""

    @model_validator(mode="after")
    def normalize_legacy_booking_snapshot(self) -> "SafariCase":
        """Make prior ``booking_snapshot`` payloads readable as typed bookings."""
        if self.booking is None and self.booking_snapshot:
            try:
                self.booking = BookingSnapshot.model_validate(self.booking_snapshot)
            except Exception:
                # Historical partial data is normalized explicitly on accepted
                # cases; do not make unrelated old case rows unreadable here.
                pass
        return self

    latest_matches: list[dict[str, Any]] = Field(default_factory=list)
    """The most recent `match_packages` top-N results, persisted so the client
    portal can render them as visual comparison cards (Feature 3) from the
    authoritative case payload rather than from ephemeral tool-call frames.
    Each entry is a `match_summary` dict (package_id, name, tier, duration_days,
    lodges_count, parks, best_for, score, reasons, discovery_status,
    preliminary_message). Replaced on each match call."""
    wishlist: list[str] = Field(default_factory=list)
    """Experiences/animals/places the client has asked Zuri to keep on their wish
    list (Feature 4), appended by the `add_to_wishlist` tool. Carried in the chat
    context every turn so the agent keeps it in mind during matching."""

    location_sharing_enabled: bool = False
    """Whether the client has opted in to real-time location sharing with their
    assigned human safari specialist (`ProposalRecord.assigned_specialist` —
    not tied to any one office location or country). OFF by default; toggled
    via the client portal. Auto-disables when the case leaves IN_TRIP."""

    location_sharing_scope: Literal["private", "guide", "trackers"] = "guide"
    """Granular real-time sharing scope during IN_TRIP: 'private' (personal 3D map
    and memoir only), 'guide' (private map + assigned guide/ranger), or 'trackers'
    (also shares anonymized real-time sightings with verified animal trackers)."""

    location_trail: list[dict[str, Any]] = Field(default_factory=list)
    """Legacy two-hour GPS breadcrumb list — each entry is
    ``{lat, lng, accuracy_m, heading_deg, speed_mps, ts}``. Task 14 no
    longer writes GPS here: samples land in the dedicated
    ``location_samples`` table and this field is dual-read (then pruned)
    only during the bounded compatibility window / rollback mode. Kept as a
    legacy reader contract so old application versions stay compatible."""

    location_telemetry_summary: dict[str, Any] | None = None
    """Bounded, coordinate-free telemetry summary for old consumers:
    ``{consent, storage, retention_hours, recorded_samples}``. Written on
    consent toggle and trip transitions — never per sample, never with
    positions. ``None`` on legacy snapshots means no telemetry state."""

    memoir_artifact_id: str | None = None
    """Immutable HTML artifact reference for the generated memoir."""
    memoir_generated_at: datetime | None = None
    """When the memoir PDF was last generated."""
    memoir_version: int = 0
    """Monotonic generation counter, incremented on each regenerate."""
    memoir_cover_media_id: str | None = None
    """Optional selected sighting/media asset used as the memoir cover."""
    travel_documents: list[TravelDocumentRecord] = Field(default_factory=list)
    """Client-uploaded permits, visas, passes, and travel documents displayed on Safari Pass."""
    trip_ended_at: datetime | None = None
    """When the trip ended and the case entered POST_TRIP."""

    step_entered_at: datetime = Field(default_factory=_utcnow)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# SQLAlchemy ORM (async-compatible, SQLAlchemy 2.x declarative)
# ---------------------------------------------------------------------------


class Base(DeclarativeBase):
    """Shared declarative base for all Safari Onboarding ORM tables."""


class CaseORM(Base):
    """Persisted `SafariCase` rows. `payload` holds the full pydantic-serialised case."""

    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    current_step: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    client_email: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    company_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)


class CaseEventORM(Base):
    """Append-only audit log rows, one per `CaseEvent`."""

    __tablename__ = "case_events"
    __table_args__ = (Index("ix_case_events_case_id_ts", "case_id", "ts"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)


class CampfirePromptORM(Base):
    """Persisted campfire prompt rows."""

    __tablename__ = "campfire_prompts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    prompt_text: Mapped[str] = mapped_column(String(2000), nullable=False)
    schedule_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    delivery_channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    # Stable source definition identity. Nullable for historical rows created
    # before definition-backed scheduling; deliberately no FK so definition
    # deletion never prevents preserving a delivered prompt's provenance.
    # Declared last to match the migration's `ADD COLUMN` append order.
    definition_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class WebhookEventORM(Base):
    """Dedupe table for inbound webhook deliveries (provider, event_id) unique."""

    __tablename__ = "webhook_events"
    __table_args__ = (
        UniqueConstraint("provider", "event_id", name="uq_webhook_events_provider_event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    event_id: Mapped[str] = mapped_column(String(255), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PushSubscriptionORM(Base):
    """A browser Web Push subscription registered by a client during a case.

    Case-keyed (not company-keyed), mirroring `CampfirePromptORM` above: no
    SQLAlchemy `ForeignKey("cases.id")` — this codebase's convention is a
    plain indexed string column matching `CaseORM.id` (cases have no declared
    FK relationships anywhere). One case may have multiple rows (e.g. the
    client subscribes from more than one device); `endpoint` is unique so
    re-subscribing the same browser/device updates rather than duplicates.
    """

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        UniqueConstraint("endpoint", name="uq_push_subscriptions_endpoint"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1000), nullable=False)
    keys_p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    keys_auth: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AggregatedTrailPointORM(Base):
    """An anonymized GPS breadcrumb contributed by a consenting client (Phase 5).

    Keyed by `package_id` (NOT `case_id`), so this survives past any single
    case's own data-retention window and never carries case/client identity —
    only the point data plus package/park linkage and a creation timestamp.
    Populated by `POST /api/cases/{case_id}/rating` when
    `share_trail_consent=True`; purged by the same 30-day schedule as the
    source `location_trail` (see `LOCATION_TRAIL_PURGE_DAYS` in
    `app/fast_api_app.py` and the `/internal/trails/purge` tick route, which
    mirrors the `/internal/campfire/tick` cron pattern. `app/resume_handler.py`
    does exist in this repo, but it only clears an individual case's own
    trail on a state transition — it has no scheduled aggregate-purge job,
    so `/internal/campfire/tick` is the correct precedent to mirror here.
    """

    __tablename__ = "aggregated_trail_points"
    __table_args__ = (
        Index("ix_aggregated_trail_points_package_id", "package_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    package_id: Mapped[str] = mapped_column(String(64), nullable=False)
    park: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lat: Mapped[float] = mapped_column(nullable=False)
    lng: Mapped[float] = mapped_column(nullable=False)
    recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """Original trail-point timestamp (for future path ordering), NOT this
    row's creation time — that's `created_at`. No case/client link is stored."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CaseEmbeddingORM(Base):
    """Semantic memory embeddings for post-trip reflection search.

    On SQLite the ``embedding`` column stores JSON (list[float]); on Postgres it
    uses pgvector.VECTOR(768). The dialect choice is made at table creation time.
    """

    __tablename__ = "case_embeddings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    content: Mapped[str] = mapped_column(String(5000), nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    """768-dimension embedding vector. SQLite stores JSON (list[float]); Postgres
    stores pgvector.VECTOR(768). Column type is overridden at table creation."""
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    """What kind of source: 'sighting', 'chat', 'note', 'stat'."""
    source_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """Reference to the source entity (sighting id, event id, etc.)."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


__all__ = [
    "ALLOWED_TRANSITIONS",
    "AggregatedTrailPointORM",
    "Base",
    "CampfirePrompt",
    "CampfirePromptORM",
    "CaseEmbeddingORM",
    "BookingLodgeSnapshot",
    "BookingSnapshot",
    "BookingVisualSnapshot",
    "CaseEvent",
    "CaseEventORM",
    "CaseORM",
    "ChecklistItem",
    "ClientProfile",
    "EscalationRecord",
    "ItineraryDaySnapshot",
    "MVP_ACTIVE_STEPS",
    "PHASE_A_ACTIVE_STEPS",
    "PHASE_B_ACTIVE_STEPS",
    "PHASE_C_ACTIVE_STEPS",
    "PaymentRecord",
    "ProposalRecord",
    "PushSubscriptionORM",
    "SafariCase",
    "SafariJourneyStep",
    "SightingPhoto",
    "SightingRecord",
    "TripBriefRecord",
    "TripPreferences",
    "WebhookEventORM",
]
