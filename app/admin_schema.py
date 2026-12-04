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
"""Pydantic request bodies for the staff-only admin CRUD routes in
``app/fast_api_app.py`` (Task 8).

These models validate the JSON bodies for ``POST``/``PUT`` under
``/api/admin/*``. ``*Create`` models carry the required fields for an insert;
``*Update`` models mirror them with every field optional, so a ``PUT`` is a
partial update — only the fields the client actually sends are applied, via
``model_dump(exclude_unset=True)`` at the route layer. Mutable defaults use
``Field(default_factory=...)`` (the idiom used throughout ``app/state_schema.py``)
rather than bare ``[]``/``{}`` literals.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.vocabulary import (
    MEDIA_USAGES,
    MODERATION_STATUSES,
    NOTICE_URGENCIES,
    POI_CATEGORY_SLUGS,
    PRECISION,
    PROVENANCE,
    SPECIES_SLUGS,
    TAGS,
    THING_KINDS,
    validate_vocabulary_value,
    validate_vocabulary_values,
)


class PackageCreate(BaseModel):
    """Body for generic package creation.

    Itinerary publication is intentionally not writable here. New packages are
    created as ``needs_review`` until the later itinerary-editor rollout.
    """

    name: str
    tier: str
    duration_days: int
    parks: list[str] = Field(default_factory=list)
    country: str | None = None
    price_usd: float
    price_basis: str = "per_person_sharing"
    seasonal_multipliers: dict[str, Any] = Field(default_factory=dict)
    includes: list[str] = Field(default_factory=list)
    excludes: list[str] = Field(default_factory=list)
    best_months: list[str] = Field(default_factory=list)
    maps_places: dict[str, Any] | None = None
    pre_departure_checklist_extras: list[dict[str, Any]] = Field(default_factory=list)
    default_slots_per_month: int = 4
    lodge_assignments: list[dict[str, Any]] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class PackageUpdate(BaseModel):
    """Body for generic package updates; publishing belongs to a later flow."""

    name: str | None = None
    tier: str | None = None
    duration_days: int | None = None
    parks: list[str] | None = None
    country: str | None = None
    price_usd: float | None = None
    price_basis: str | None = None
    seasonal_multipliers: dict[str, Any] | None = None
    includes: list[str] | None = None
    excludes: list[str] | None = None
    best_months: list[str] | None = None
    maps_places: dict[str, Any] | None = None
    pre_departure_checklist_extras: list[dict[str, Any]] | None = None
    default_slots_per_month: int | None = None
    is_active: bool | None = None
    lodge_assignments: list[dict[str, Any]] | None = None

    model_config = ConfigDict(extra="forbid")


class PackageItineraryDay(BaseModel):
    """One exact operator-authored package day.

    Day records deliberately contain no generated copy: Zuri may present these
    fields but cannot infer missing stops, nights, or prose.
    """

    day_number: int = Field(ge=1)
    headline: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    lodge_id: str | None = None
    meals: list[str] | None = None

    model_config = ConfigDict(extra="forbid")


class PackageItineraryReplace(BaseModel):
    """Replace the complete authored day list in one atomic save."""

    days: list[PackageItineraryDay] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class LodgeCreate(BaseModel):
    """Body for ``POST /api/admin/lodges``."""

    name: str
    park: str
    country: str | None = None
    nightly_rate_usd: float
    capacity: int = 20
    description: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None


class LodgeUpdate(BaseModel):
    """Body for ``PUT /api/admin/lodges/{id}`` — every field optional."""

    name: str | None = None
    park: str | None = None
    country: str | None = None
    nightly_rate_usd: float | None = None
    capacity: int | None = None
    description: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    is_active: bool | None = None


class _StructuredPoiFields(BaseModel):
    """Shared validation for nullable structured POI fields."""

    thing_kind: str | None = None
    category_slug: str | None = None
    species_slugs: list[str] | None = None
    tags: list[str] | None = None
    provenance: str | None = None
    observed_at: datetime | None = None
    location_precision: str | None = None
    safety_radius_m: float | None = Field(default=None, ge=0)
    moderation_status: str | None = None

    @field_validator(
        "thing_kind",
        "category_slug",
        "provenance",
        "location_precision",
        "moderation_status",
    )
    @classmethod
    def validate_controlled_value(cls, value: str | None, info) -> str | None:
        allowed = {
            "thing_kind": THING_KINDS,
            "category_slug": POI_CATEGORY_SLUGS,
            "provenance": PROVENANCE,
            "location_precision": PRECISION,
            "moderation_status": MODERATION_STATUSES,
        }[info.field_name]
        return validate_vocabulary_value(value, allowed, info.field_name)

    @field_validator("species_slugs")
    @classmethod
    def validate_species_slugs(cls, value: list[str] | None) -> list[str] | None:
        return validate_vocabulary_values(value, SPECIES_SLUGS, "species_slugs")

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return validate_vocabulary_values(value, TAGS, "tags")


class PointOfInterestCreate(_StructuredPoiFields):
    """Body for an operator-authored point of interest."""

    name: str
    category: str
    park: str
    description: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    moderation_status: str | None = "approved"


class PointOfInterestUpdate(_StructuredPoiFields):
    """Body for ``PUT /api/admin/points-of-interest/{id}``."""

    name: str | None = None
    category: str | None = None
    park: str | None = None
    description: str | None = None
    location_lat: float | None = None
    location_lng: float | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool | None = None


class LodgeAvailabilitySet(BaseModel):
    """Body for ``PUT /api/admin/lodges/{id}/availability/{month}``."""

    available_slots: int
    year: int | None = None


class DiscountCreate(BaseModel):
    """Body for ``POST /api/admin/discounts``."""

    code: str
    description: str | None = None
    pct: float
    is_active: bool = True


class DiscountUpdate(BaseModel):
    """Body for ``PUT /api/admin/discounts/{id}`` — every field optional."""

    code: str | None = None
    description: str | None = None
    pct: float | None = None
    is_active: bool | None = None


class ChecklistDefinitionCreate(BaseModel):
    """Body for ``POST /api/admin/checklist-definitions``."""

    key: str
    label: str
    required: bool = True
    sort_order: int = 0
    applies_to_package_ids: list[str] | None = None


class ChecklistDefinitionUpdate(BaseModel):
    """Body for ``PUT /api/admin/checklist-definitions/{id}`` — every field optional."""

    key: str | None = None
    label: str | None = None
    required: bool | None = None
    sort_order: int | None = None
    applies_to_package_ids: list[str] | None = None
    is_active: bool | None = None


class CampfirePromptDefinitionCreate(BaseModel):
    """Body for ``POST /api/admin/campfire-prompts``.

    ``schedule_kind`` is a short free-form label (e.g. ``"2h"``, ``"24h"``,
    or any operator-chosen slug for a newly added prompt) shown in the admin
    UI and stamped onto delivered ``CampfirePromptORM`` rows; ``delay_hours``
    is the actual number of hours after ``trip_ended_at`` this prompt becomes
    due. ``sort_order`` drives both display order and the delivery chain —
    the next prompt after the one just delivered is whichever active row has
    the next-higher ``sort_order`` for that company.
    """

    schedule_kind: str
    delay_hours: float = Field(ge=0)
    prompt_text: str
    sort_order: int = 0


class CampfirePromptDefinitionUpdate(BaseModel):
    """Body for ``PUT /api/admin/campfire-prompts/{id}`` — every field optional."""

    schedule_kind: str | None = None
    delay_hours: float | None = Field(default=None, ge=0)
    prompt_text: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class CompanyFaqCreate(BaseModel):
    """Body for ``POST /api/admin/faq``.

    A single Q&A knowledge-base row Zuri (and other client-facing sub-
    agents) can draw on to answer common questions honestly.
    ``sort_order`` drives display order in both the admin portal and the
    order the FAQ tool returns rows in.
    """

    question: str
    answer: str
    sort_order: int = 0
    source: str | None = "admin"


class CompanyFaqUpdate(BaseModel):
    """Body for ``PUT /api/admin/faq/{id}`` — every field optional."""

    question: str | None = None
    answer: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None
    source: str | None = None


class CompanySettingsUpdate(BaseModel):
    """Body for ``PUT /api/admin/company/settings`` — every field optional.

    ``sender_email`` is the outbound "From" address for this company's
    transactional emails (welcome/proposal_ready/escalation) — it must
    belong to a domain the active ``EmailProvider`` has verified for
    sending, unlike ``support_email`` which is just a display/contact
    address shown to clients and has no such constraint.
    """

    name: str | None = None
    slug: str | None = None
    brand_color: str | None = None
    support_email: str | None = None
    sender_email: str | None = None
    booking_url: str | None = None
    # Jitsi Meet video call settings — admin can configure their own
    # self-hosted or cloud Jitsi instance without code changes.
    jitsi_enabled: bool | None = None
    jitsi_domain: str | None = None
    jitsi_room_prefix: str | None = None


class CompanyCreate(BaseModel):
    """Body for ``POST /api/admin/companies`` (super-admin only).

    ``name`` and ``slug`` are required — everything else mirrors
    ``CompanySettingsUpdate``'s optional fields. Onboarding a brand-new
    outfitter is a super-admin-only operation (a company can't bootstrap
    itself); regular staff use ``PUT /api/admin/company/settings`` to edit
    their own company instead.
    """

    name: str
    slug: str
    brand_color: str | None = None
    support_email: str | None = None
    sender_email: str | None = None
    booking_url: str | None = None
    jitsi_enabled: bool | None = None
    jitsi_domain: str | None = None
    jitsi_room_prefix: str | None = None


class CompanyUpdate(BaseModel):
    """Body for ``PUT /api/admin/companies/{company_id}`` (super-admin only).

    Same field set as ``CompanySettingsUpdate`` plus ``is_active`` — this
    route lets a super-admin edit *any* company (including deactivating an
    outfitter), whereas ``CompanySettingsUpdate`` is scoped to the caller's
    own company and has no ``is_active`` toggle.
    """

    name: str | None = None
    slug: str | None = None
    brand_color: str | None = None
    support_email: str | None = None
    sender_email: str | None = None
    booking_url: str | None = None
    is_active: bool | None = None
    jitsi_enabled: bool | None = None
    jitsi_domain: str | None = None
    jitsi_room_prefix: str | None = None


class TransportLegCreate(BaseModel):
    """Body for ``POST /api/admin/transports``.

    ``company_id`` is optional — the route defaults it to the caller's resolved
    company (``DEFAULT_COMPANY_ID``) when omitted. ``from_lodge_id`` /
    ``to_lodge_id`` and ``from_park`` / ``to_park`` are mutually independent: a
    leg may be lodge-to-lodge, park-to-park, or mixed.
    """

    company_id: str | None = None
    from_lodge_id: str | None = None
    to_lodge_id: str | None = None
    from_park: str | None = None
    to_park: str | None = None
    type: Literal["flight", "road_transfer", "boat"]
    duration_hours: float | None = None
    notes: str | None = None


class TransportLegUpdate(BaseModel):
    """Body for ``PUT /api/admin/transports/{leg_id}`` — every field optional."""

    company_id: str | None = None
    from_lodge_id: str | None = None
    to_lodge_id: str | None = None
    from_park: str | None = None
    to_park: str | None = None
    type: Literal["flight", "road_transfer", "boat"] | None = None
    duration_hours: float | None = None
    notes: str | None = None


class SetPackageTransportsRequest(BaseModel):
    """Body for ``PUT /api/admin/packages/{id}/transports``.

    ``transport_legs`` is a list of ``{transport_leg_id, sort_order}`` dicts
    resolved into ``package_transports`` rows by
    ``AdminRepository.set_package_transports`` (an atomic replace).
    """

    transport_legs: list[dict[str, Any]] = Field(default_factory=list)


class ManualPaymentRequest(BaseModel):
    """Body for ``POST /api/admin/manual-payment``.

    Lets staff mark a deposit, balance installment, or extra-costs settlement
    paid out-of-band — bypassing Stripe — when a client pays via bank
    transfer / cash / mobile money. ``amount_paid_usd`` is converted to cents
    to match the ``PaymentRecord.amount`` minor-unit convention.
    """

    case_id: str
    amount_paid_usd: float = Field(gt=0)
    payment_method: Literal["bank_transfer", "cash", "mobile_money", "other"]
    payment_kind: Literal["deposit", "balance", "extra_settlement", "refund"] | None = None
    reference: str | None = None
    notes: str | None = None


class ExtraChargeCreateRequest(BaseModel):
    """Body for ``POST /api/cases/{case_id}/folio/charges`` (staff-only)."""

    category: Literal[
        "upgrade",
        "permit",
        "activity",
        "lodge_incidentals",
        "transport",
        "gear_porter",
        "other",
    ] = "other"
    title: str = Field(min_length=2, max_length=140)
    description: str | None = Field(default=None, max_length=500)
    amount_usd: float = Field(gt=0, le=250000)


class ExtraChargeVoidRequest(BaseModel):
    """Body for ``POST /api/cases/{case_id}/folio/charges/{charge_id}/void`` (staff-only)."""

    reason: str = Field(min_length=2, max_length=300)


# Allowed values for ``MediaAssetORM.entity_type`` / ``asset_kind``. Mirrors the
# ``Literal["flight", "road_transfer", "boat"]`` used by ``TransportLegCreate``:
# the ORM columns are plain strings (so legacy/seed rows are not rejected), while
# the Pydantic ``Literal`` here rejects bad values at request-validation time
# with FastAPI's default 422.
MediaType = Literal["package", "lodge", "point_of_interest", "company"]
MediaAssetKind = Literal["hero", "gallery", "thumbnail", "logo"]


class MediaAssetCreate(BaseModel):
    """Body for ``POST /api/admin/{entity_type}/{entity_id}/media``.

    ``entity_type`` and ``entity_id`` come from the path; the body carries only
    the asset fields. ``storage_url`` is a URL or local path — this JSON route
    stores whatever URL the operator pastes. For a real file upload (browser
    file picker), see ``POST /api/admin/{entity_type}/{entity_id}/media/upload``
    instead, which stores the bytes via the media adapter and derives
    ``storage_url`` itself.
    """

    # Case-scoped media requires dedicated ownership-checked endpoints.
    model_config = ConfigDict(extra="forbid")

    asset_kind: MediaAssetKind
    storage_url: str
    alt_text: str | None = None
    sort_order: int = 0
    usage: str | None = None

    @field_validator("usage")
    @classmethod
    def validate_usage(cls, value: str | None) -> str | None:
        return validate_vocabulary_value(value, MEDIA_USAGES, "usage")


class MediaAssetUpdate(BaseModel):
    """Body for ``PUT /api/admin/media/{media_id}`` — every field optional."""

    # Case-scoped media requires dedicated ownership-checked endpoints.
    model_config = ConfigDict(extra="forbid")

    asset_kind: MediaAssetKind | None = None
    storage_url: str | None = None
    alt_text: str | None = None
    sort_order: int | None = None
    usage: str | None = None
    is_active: bool | None = None

    @field_validator("usage")
    @classmethod
    def validate_usage(cls, value: str | None) -> str | None:
        return validate_vocabulary_value(value, MEDIA_USAGES, "usage")


__all__ = [
    "ChecklistDefinitionCreate",
    "ChecklistDefinitionUpdate",
    "CompanyCreate",
    "CompanySettingsUpdate",
    "CompanyUpdate",
    "DiscountCreate",
    "DiscountUpdate",
    "LodgeAvailabilitySet",
    "LodgeCreate",
    "LodgeUpdate",
    "ManualPaymentRequest",
    "MediaAssetCreate",
    "MediaAssetUpdate",
    "PackageCreate",
    "PackageUpdate",
    "RuntimeSettingsUpdate",
    "StaffPermissionsUpdate",
    "TenantControlsUpdate",
    "SetPackageTransportsRequest",
    "TransportLegCreate",
    "TransportLegUpdate",
]


# ---------------------------------------------------------------------------
# Runtime settings — infrastructure toggles per company
# ---------------------------------------------------------------------------


class RuntimeSettingsUpdate(BaseModel):
    """Partial update of a company's runtime operational toggles.

    ``agent_engine_enabled``: when True, agent chat turns proxy to Vertex AI
    Agent Engine (scale mode). When False, agents run in-process inside Cloud
    Run (economy mode).

    ``agent_model_reasoning``: override model id for reasoning-heavy sub-agents
    (inspiration, planning). When ``null`` or unset, all agents use the fast
    model (``AGENT_MODEL_FAST``, default ``gemini-2.5-flash``). Set it to a
    pro-tier model when you need higher-quality answers and are willing to
    pay per-token.

    ``google_maps_api_key``: API key for Google Maps Grounding Lite (powers
    `search_places`, `lookup_weather`, and `compute_routes` in agent responses).
    Requires a restart to take effect (MCP toolset is wired at agent construction
    time). When unset, agents fall back to catalogue-only answers.

    ``database_url``: stored reference for the database connection string.
    Changes DO NOT take effect until the process restarts (the connection pool
    is created at startup). Shown in the admin UI for visibility; the actual
    switch requires a Cloud Run redeploy with the new ``DATABASE_URL`` env var.
    """

    agent_engine_enabled: bool | None = None
    agent_model_reasoning: str | None = None
    google_maps_api_key: str | None = None
    database_url: str | None = None
    public_base_url: str | None = None
    """Root URL for links in emails and proposals. Overrides ``PUBLIC_BASE_URL``
    env var. Takes effect immediately, no restart needed — every proposal/
    accept/ops link builder calls ``app.settings.effective_public_base_url()``,
    which reads this override from the database on each request rather than
    reading ``PUBLIC_BASE_URL`` once at import time."""
    deposit_pct: int | None = None
    """Deposit percentage (e.g. 30 → 30%). Overrides ``DEPOSIT_PCT`` env var.
    Takes effect immediately — payment math reads the setting on each request."""
    max_discount_pct: int | None = None
    """Max auto-discount percentage before escalation to staff. Overrides
    ``MAX_DISCOUNT_PCT`` env var. Takes effect immediately."""
    agent_model_fast: str | None = None
    """Model id for non-reasoning / fast-turn agents. Overrides
    ``AGENT_MODEL_FAST`` env var. Requires restart to take effect (model
    instances are constructed at agent initialization time)."""
    subq_enabled: bool | None = None
    """Enable/disable SubQ Savant 4M-context reasoning immediately without restart."""
    subq_api_key: str | None = None
    """Write-only SubQ.AI bearer credential; overrides ``SUBQ_API_KEY`` env var."""
    subq_base_url: str | None = None
    """Override OpenAI-compatible SubQ base URL (defaults to ``https://api.subq.ai/v1``)."""
    subq_model: str | None = None
    """Override SubQ Savant model identifier (defaults to ``subq-savant-1.4``)."""
    local_vision_pwa_enabled: bool | None = None
    """Enable/disable opt-in on-device QVAC VisionPsy2-490M browser vision features."""
    local_vision_model_id: str | None = None
    """Override QVAC VisionPsy2 model identifier (defaults to ``qvac/VisionPsy2-490M``)."""
    local_vision_endpoint: str | None = None
    """Optional self-hosted QVAC VisionPsy2-850M-GGUF OpenAI-compatible edge sidecar URL."""
    local_vision_api_key: str | None = None
    """Write-only bearer API key for the optional VisionPsy2-850M edge sidecar."""
    model_config = ConfigDict(extra="forbid")


class TenantControlsUpdate(BaseModel):
    """Partial update of tenant-scoped proposal workflow and staged features."""

    proposal_mode: Literal["automatic_zuri", "operator_review"] | None = None
    spatial_map_reads_enabled: bool | None = None
    community_map_enabled: bool | None = None
    map_3d_enabled: bool | None = None
    zaabu_post_trip_enabled: bool | None = None
    story_experience_enabled: bool | None = None
    memoir_jobs_enabled: bool | None = None
    # Immersive-map Task 12 staged controls; NULL/off is always safe and a
    # global kill dominates every tenant flag.
    live_community_enabled: bool | None = None
    scene_publishing_enabled: bool | None = None
    video_processing_enabled: bool | None = None

    model_config = ConfigDict(extra="forbid")


class StaffInviteCreate(BaseModel):
    """Body for ``POST /api/admin/staff`` — self-serve admin/staff creation.

    Creates a brand-new Identity Platform user (email + temporary password)
    and grants the ``role=staff`` custom claim, replacing the
    ``deployment/set_staff_claim.py`` CLI-only workflow.

    ``is_super_admin`` requests the cross-company ``company_id="*"`` claim
    (full access to every outfitter) instead of a single-tenant scope — only
    an existing super-admin caller may set this to ``True`` (enforced at the
    route layer, not here, since it depends on the caller's own Principal).
    When ``False``, the new staff member is scoped to ``company_id`` (the
    caller's own company for a company-scoped caller, or an explicit
    ``company_id`` a super-admin may pass to onboard staff for a different
    outfitter).
    """

    email: str
    password: str
    display_name: str | None = None
    is_super_admin: bool = False
    company_id: str | None = None
    permissions: list[str] = Field(default_factory=list)
    """Explicit least-privilege plan permission IDs to grant to the staff user."""
    website_role: Literal["administrator", "editor", "contributor", "viewer"] | None = None
    """Optional shorthand that folds a full website permission bundle into ``permissions``."""


class StaffPermissionsUpdate(BaseModel):
    """Super-admin replacement of a tenant staff member's explicit claims."""

    company_id: str
    permissions: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class NoticeCreate(BaseModel):
    """Body for ``POST /api/admin/catalogue/notices`` — an operator safety alert.

    Mirrors the curated POI contract (park scoping, location precision,
    sensitivity) but adds an ``urgency`` level and an optional ``expires_at``
    after which the notice auto-archives. Notices are not wildlife POIs, so they
    carry no ``species_slugs`` or ``safety_radius_m``.
    """

    name: str = Field(min_length=1, max_length=255)
    park_id: str | None = None
    geofence_version_id: str | None = None
    category_slug: str = "notice"
    description: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list)
    location: dict[str, Any] | None = None
    location_precision: str = "exact"
    is_sensitive: bool = False
    provenance: str = "operator"
    urgency: str = "info"
    expires_at: datetime | None = None

    @field_validator("category_slug", "location_precision", "provenance")
    @classmethod
    def validate_controlled_value(cls, value: str, info) -> str:
        allowed = {
            "category_slug": {*POI_CATEGORY_SLUGS, "notice"},
            "location_precision": PRECISION,
            "provenance": PROVENANCE,
        }[info.field_name]
        return validate_vocabulary_value(value, allowed, info.field_name)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        return validate_vocabulary_values(value, TAGS, "tags")

    @field_validator("urgency")
    @classmethod
    def validate_urgency(cls, value: str) -> str:
        return validate_vocabulary_value(value, NOTICE_URGENCIES, "urgency")

    model_config = ConfigDict(extra="forbid")


class NoticeUpdate(BaseModel):
    """Body for ``PUT /api/admin/catalogue/notices/{id}`` — every field optional."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    park_id: str | None = None
    geofence_version_id: str | None = None
    category_slug: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = None
    location: dict[str, Any] | None = None
    location_precision: str | None = None
    is_sensitive: bool | None = None
    provenance: str | None = None
    urgency: str | None = None
    expires_at: datetime | None = None

    @field_validator("category_slug", "location_precision", "provenance")
    @classmethod
    def validate_controlled_value(cls, value: str | None, info) -> str | None:
        allowed = {
            "category_slug": {*POI_CATEGORY_SLUGS, "notice"},
            "location_precision": PRECISION,
            "provenance": PROVENANCE,
        }[info.field_name]
        return validate_vocabulary_value(value, allowed, info.field_name)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return validate_vocabulary_values(value, TAGS, "tags")

    @field_validator("urgency")
    @classmethod
    def validate_urgency(cls, value: str | None) -> str | None:
        return validate_vocabulary_value(value, NOTICE_URGENCIES, "urgency")

    model_config = ConfigDict(extra="forbid")
