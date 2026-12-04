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
"""SQLAlchemy ORM models for the Platform Admin / multi-company catalogue.

Admin entities (companies, tour packages, lodges, availability, discounts,
checklist definitions) use explicit mapped columns — every field is its own
queryable column — rather than the single JSON ``payload`` column used by
``CaseORM`` in ``app/state_schema.py``. Admin portal card grids, filter
chips, and search need filterable/sortable columns; digging values out of a
JSON blob on every list query would be expensive, and these entities have a
stable, well-known schema. Both ORM patterns coexist under the same
``Base.metadata`` and ``create_all_tables()`` — ``CaseRepository`` uses the
JSON pattern, ``AdminRepository`` (Task 3) uses the column pattern. Future
agents should not "fix" this to one pattern.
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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base
from app.vocabulary import VOCABULARY_VERSION


def _utcnow() -> datetime:
    """Timezone-aware UTC now, used for all timestamp defaults/onupdates."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Companies
# ---------------------------------------------------------------------------


class CompanyORM(Base):
    """A safari operator / tenant. Owns packages, lodges, discounts, checklists."""

    __tablename__ = "companies"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    brand_color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    logo_artifact_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    support_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Outbound "From" address used when this company's cases trigger a
    # transactional email (welcome / proposal_ready / escalation). Distinct
    # from `support_email` (a display/contact address shown to clients):
    # `sender_email` must belong to a domain the active `EmailProvider` has
    # actually verified for sending (e.g. a Resend-verified domain) or the
    # send will fail/bounce, whereas `support_email` has no such constraint.
    # Falls back to the global `Settings.RESEND_FROM_EMAIL`/`SALESPERSON_EMAIL`
    # default when unset — see `EmailProvider.send(from_email=...)`.
    sender_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    booking_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Jitsi Meet video call settings — editable via admin company settings so
    # operators can point at their own self-hosted instance or a cloud account
    # without touching code.
    jitsi_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    jitsi_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    jitsi_room_prefix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


class TourPackageORM(Base):
    """A bookable safari package offered by a company."""

    __tablename__ = "tour_packages"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tier: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    parks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """The country this package's itinerary is primarily set in (e.g. "Tanzania",
    "Kenya", "Uganda", "Rwanda"). Nullable/absent for legacy rows created before
    this field existed — such rows fall back to a park-name lookup (see
    `app/tools/geo.py::country_for_park`) wherever a country is needed for
    display. Explicit and admin-editable rather than parsed from the package
    id's informal 2-letter prefix (e.g. "tz-", "ke-") — that prefix was never a
    real, queryable schema field, just a naming convention, and is not relied
    on anywhere in code."""
    price_usd: Mapped[float] = mapped_column(Float, nullable=False)
    price_basis: Mapped[str] = mapped_column(
        String(64), nullable=False, default="per_person_sharing"
    )
    seasonal_multipliers: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    includes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    excludes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    best_months: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    maps_places: Mapped[list | None] = mapped_column(JSON, nullable=True)
    pre_departure_checklist_extras: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    default_slots_per_month: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    # Nullable additive fields keep rows written before itinerary publishing
    # readable. New operator-authored itineraries carry an explicit status.
    itinerary_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default="needs_review"
    )
    itinerary_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PackageItineraryDayORM(Base):
    """One operator-authored day in a package itinerary.

    A surrogate id permits multiple days at the same lodge. ``sort_order``
    controls rendering while ``day_number`` preserves the operator's visible
    day label. Day numbers are unique within a package; ordering may be
    temporarily duplicated until a later reorder service resolves it.
    """

    __tablename__ = "package_itinerary_days"
    __table_args__ = (
        UniqueConstraint("package_id", "day_number", name="uq_package_itinerary_days_day_number"),
        Index("ix_package_itinerary_days_package_sort_order", "package_id", "sort_order"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    package_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tour_packages.id"), nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    lodge_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("lodges.id"), nullable=True)
    meals: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Lodges
# ---------------------------------------------------------------------------


class LodgeORM(Base):
    """A lodge/accommodation tied to a company and a park."""

    __tablename__ = "lodges"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    park: Mapped[str] = mapped_column(String(255), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """The country this lodge is physically in. Nullable for legacy rows;
    falls back to `app/tools/geo.py::country_for_park(park)` wherever a
    country is needed for display (see `TourPackageORM.country`'s docstring
    for the full rationale)."""
    nightly_rate_usd: Mapped[float] = mapped_column(Float, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    description: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    location_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class PointOfInterestORM(Base):
    """A map point of interest or dated event tied to a company.

    Mirrors ``LodgeORM``'s shape/conventions. Covers both permanent POIs
    (viewpoints, waterholes, ranger posts, picnic sites — ``starts_at`` /
    ``ends_at`` left ``None``) and dated events (seasonal migrations,
    festivals, park closures — date-scoped via ``starts_at`` / ``ends_at``).
    """

    __tablename__ = "points_of_interest"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    park: Mapped[str] = mapped_column(String(255), nullable=False)
    # Legacy category/park remain required. These nullable fields add a
    # structured "thing" contract without breaking existing map records.
    thing_kind: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    category_slug: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    species_slugs: Mapped[list | None] = mapped_column(JSON, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    provenance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    location_precision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    safety_radius_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    moderation_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default="approved", index=True
    )
    vocabulary_version: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=VOCABULARY_VERSION
    )
    description: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    location_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class PackageLodgeORM(Base):
    """Join table: which lodges make up a package, in order, with night counts."""

    __tablename__ = "package_lodges"

    package_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tour_packages.id"), primary_key=True
    )
    lodge_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("lodges.id"), primary_key=True
    )
    nights: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class LodgeAvailabilityORM(Base):
    """Per-lodge monthly slot availability.

    ``month`` is a 3-char lowercase month code, e.g. ``"jan"``. ``year`` is
    nullable; the unique constraint still covers it (NULLs treated as distinct
    on PostgreSQL, as is standard for unique constraints on nullable columns).
    """

    __tablename__ = "lodge_availability"
    __table_args__ = (
        UniqueConstraint(
            "lodge_id", "month", "year", name="uq_lodge_availability_lodge_month_year"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lodge_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("lodges.id"), nullable=False, index=True
    )
    month: Mapped[str] = mapped_column(String(3), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_slots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ---------------------------------------------------------------------------
# Discounts
# ---------------------------------------------------------------------------


class DiscountORM(Base):
    """A percentage discount code, unique per company."""

    __tablename__ = "discounts"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_discounts_company_code"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    pct: Mapped[float] = mapped_column(Float, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Checklist definitions
# ---------------------------------------------------------------------------


class ChecklistDefinitionORM(Base):
    """Company-scoped PRE_DEPARTURE checklist item definitions.

    ``applies_to_package_ids`` is a list of package id strings, or null/empty
    meaning "all packages".
    """

    __tablename__ = "checklist_definitions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(512), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    applies_to_package_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# ---------------------------------------------------------------------------
# Campfire (post-trip reflection) prompt definitions
# ---------------------------------------------------------------------------


class CampfirePromptDefinitionORM(Base):
    """Company-scoped, fully open-ended post-trip reflection prompt schedule.

    Replaces the hardcoded ``app.campfire.SCHEDULE`` / ``CAMPFIRE_PROMPTS``
    dict constants with an editable per-company row set so an operator can
    add, remove, reorder, and re-word reflection prompts from the admin
    portal without a code change. Deliberately NOT constrained to the
    original fixed 5 "kinds" (2h/24h/3d/7d/30d) — ``delay_hours`` is any
    non-negative float and ``sort_order`` drives both display order and the
    delivery chain (see ``app/campfire.py::process_campfire_schedule``),
    so an operator can insert a 6th prompt or delete any of the seeded 5.
    ``schedule_kind`` is kept as a short free-form label purely for display/
    back-compat with already-delivered ``CampfirePromptORM`` rows that
    still carry the old fixed-kind strings; it is no longer used to look up
    the delay or next prompt (that now comes from ``delay_hours`` + row
    order).
    """

    __tablename__ = "campfire_prompt_definitions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    schedule_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    delay_hours: Mapped[float] = mapped_column(Float, nullable=False)
    prompt_text: Mapped[str] = mapped_column(String(2000), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Company FAQ / knowledge base
# ---------------------------------------------------------------------------


class CompanyFaqSeedStateORM(Base):
    """Durable marker that a company's optional FAQ starter set was considered.

    The marker prevents a deliberate delete-all from being mistaken for a fresh
    tenant when the process next starts.
    """

    __tablename__ = "company_faq_seed_state"

    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), primary_key=True
    )
    seeded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class CompanyFaqORM(Base):
    """Company-scoped Q&A knowledge-base row that Zuri (the inspiration /
    conversational agents) can draw on to answer common client questions
    honestly instead of guessing or hallucinating outfitter-specific facts.

    Fully open-ended and admin-editable, mirroring
    ``CampfirePromptDefinitionORM``'s design: an operator can add, remove,
    reorder (``sort_order``), deactivate (``is_active``), or reword any row
    from the admin portal with no code change. Seeded once per company (see
    ``app.db.seed_company_faq_for_company``) with the user's example
    25-question starter set; several of those seeded answers are honest,
    generic-but-safe placeholders that the outfitter should customise (see
    the seed function's docstring for which ones), not fabricated specifics
    about this particular company.

    ``source`` distinguishes how a row came to exist: ``"admin"`` (the
    default — hand-written or seeded starter content) vs.
    ``"client_testimonial"`` (reserved for a future promotion of a real
    client quote into a permanent FAQ row; today, real testimonial quotes
    are pulled live at answer-time from ``rating_submitted`` case events
    rather than materialised as rows here — see
    ``app.tools.faq_tools.get_outfitter_faq``). Nullable so existing/seeded
    rows default to ``None`` and are treated as ``"admin"``-equivalent.
    """

    __tablename__ = "company_faqs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    answer: Mapped[str] = mapped_column(String(4000), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Escalation agents
# ---------------------------------------------------------------------------


class EscalationAgentORM(Base):
    """A human escalation recipient scoped to a company.

    When a case is escalated, the `notify_salesperson` flow fans the
    notification out to every active agent row for the case's company rather
    than a single hardcoded `settings.SALESPERSON_EMAIL`. ``user_id`` is the
    Firebase Identity Platform UID of the staff member so the admin portal can
    bind agents to signed-in users; ``email`` is where the notification lands.
    """

    __tablename__ = "escalation_agents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Transport legs
# ---------------------------------------------------------------------------


class TransportLegORM(Base):
    """A transport segment between lodges/parks (flight, road transfer, boat).

    Scoped to a company (nullable so a leg can be shared/uncategorized), with
    optional ``from_lodge_id``/``to_lodge_id`` FKs into ``lodges`` and/or
    free-form ``from_park``/``to_park`` strings for legs not tied to a lodge.
    ``type`` is one of ``"flight"`` / ``"road_transfer"`` / ``"boat"`` (enforced
    at the API layer via a Pydantic ``Literal``; the column itself is a plain
    string so legacy/seed rows are not rejected by the ORM).
    """

    __tablename__ = "transport_legs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=True, index=True
    )
    from_lodge_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("lodges.id"), nullable=True
    )
    to_lodge_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("lodges.id"), nullable=True
    )
    from_park: Mapped[str | None] = mapped_column(String(255), nullable=True)
    to_park: Mapped[str | None] = mapped_column(String(255), nullable=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class PackageTransportORM(Base):
    """Join table: which transport legs make up a package, in order.

    Mirrors ``PackageLodgeORM`` — a composite ``(package_id, transport_leg_id)``
    primary key with a ``sort_order`` so an itinerary's transport legs read in
    the order the admin portal authored them.
    """

    __tablename__ = "package_transports"

    package_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tour_packages.id"), primary_key=True
    )
    transport_leg_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("transport_legs.id"), primary_key=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ---------------------------------------------------------------------------
# Media assets
# ---------------------------------------------------------------------------


class MediaAssetORM(Base):
    """An image / photo / logo attached to a package, lodge, or company.

    Polymorphic by ``entity_type`` (``"package"`` / ``"lodge"`` / ``"company"``):
    ``entity_id`` holds the id of whichever entity ``entity_type`` names. Because
    a single column cannot declare a database-level foreign key into three
    different tables, ``entity_id`` is a plain indexed string with the logical FK
    enforced at the API layer (the route resolves the owning entity first, so a
    typo cannot create a dangling media row — the same in-route guard pattern the
    codebase uses for ``package_lodges`` / ``package_transports`` join rows).
    ``asset_kind`` is one of ``"hero"`` / ``"gallery"`` / ``"thumbnail"`` /
    ``"logo"`` (validated at the schema layer via a Pydantic ``Literal``; the
    column itself is a plain string so legacy/seed rows are not rejected).
    ``storage_url`` is a URL or local path — actual GCS upload is a deployment
    concern, so the admin portal stores whatever URL the operator pastes.
    """

    __tablename__ = "media_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=True, index=True
    )
    # Case media is optional: existing catalogue media remains independent of
    # a client case while sighting/memoir media can carry this logical link.
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    asset_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    usage: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    storage_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    # Additive video metadata (immersive-map Task 12): existing rows are all
    # images, so every column is nullable and legacy readers ignore them. The
    # media_assets table is deliberately *extended*, never duplicated — private
    # case videos are not public catalogue assets (see app/map_models.py).
    # Kept last because the additive migration ALTERs them onto existing
    # tables in this order (schema-parity test compares physical order).
    media_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """``image`` | ``video``; NULL on legacy image rows."""
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    processing_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """Video pipeline state mirror: quarantined/processing/ready/failed/rejected."""


# ---------------------------------------------------------------------------
# Runtime settings — operational toggles editable via admin portal
# ---------------------------------------------------------------------------


class RuntimeSettingsORM(Base):
    """Per-company runtime configuration for infrastructure and model selection.

    These settings let an operator flip between economy mode (in-process agents,
    flash model, free Neon Postgres) and scale mode (Vertex AI Agent Engine,
    reasoning model, Cloud SQL) from the admin portal without touching code or
    redeploying. Stored per-company so a multi-tenant setup can give each
    operator independent control.

    ``database_url`` is a *stored reference* — changing it does not reconnect
    the process in-flight (the DB pool is created at startup). The admin portal
    shows the current value and a note that a restart is needed for changes to
    take effect. ``agent_model_reasoning`` and ``agent_model_fast`` are read at
    agent-construction (import) time, so changing them also requires a restart
    to take effect (see ``app/agent_models.py``). ``agent_engine_enabled`` and
    ``public_base_url`` are read fresh on every relevant request/turn and take
    effect immediately with no restart (see
    ``app.settings.effective_public_base_url()``).
    """

    __tablename__ = "runtime_settings"

    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), primary_key=True
    )
    agent_engine_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    agent_model_reasoning: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    google_maps_api_key: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    database_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    public_base_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    """Root URL for links in emails and proposals (e.g. ``https://wanderlust.com``).
    When set, overrides the ``PUBLIC_BASE_URL`` env var."""
    deposit_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Deposit percentage (e.g. 30 → 30%). When set, overrides ``DEPOSIT_PCT`` env var."""
    max_discount_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Max auto-discount percentage before escalation. Overrides ``MAX_DISCOUNT_PCT`` env var."""
    agent_model_fast: Mapped[str | None] = mapped_column(String(255), nullable=True)
    """Model id for non-reasoning / fast-turn agents. Overrides ``AGENT_MODEL_FAST`` env var."""
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    subq_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    subq_api_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    subq_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    subq_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    local_vision_pwa_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    local_vision_model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    local_vision_endpoint: Mapped[str | None] = mapped_column(String(512), nullable=True)
    local_vision_api_key: Mapped[str | None] = mapped_column(String(512), nullable=True)


class TenantControlsORM(Base):
    """Tenant-scoped proposal workflow and staged-feature controls."""

    __tablename__ = "tenant_controls"

    company_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), primary_key=True
    )
    proposal_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    spatial_map_reads_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    community_map_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    map_3d_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    zaabu_post_trip_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    story_experience_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    memoir_jobs_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Immersive-map Task 12 staged controls. NULL/off is always safe; a global
    # kill dominates these tenant flags (see app/story_features.py and
    # app/map_providers/settings.py). Kept after `updated_by` because the
    # additive migration ALTERs them onto existing tables in this order, and
    # the create-all/Alembic schema-parity test compares physical order.
    live_community_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    scene_publishing_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    video_processing_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


__all__ = [
    "CampfirePromptDefinitionORM",
    "ChecklistDefinitionORM",
    "CompanyORM",
    "DiscountORM",
    "EscalationAgentORM",
    "LodgeAvailabilityORM",
    "LodgeORM",
    "MediaAssetORM",
    "PackageItineraryDayORM",
    "PackageLodgeORM",
    "PackageTransportORM",
    "RuntimeSettingsORM",
    "TenantControlsORM",
    "TourPackageORM",
    "TransportLegORM",
]
