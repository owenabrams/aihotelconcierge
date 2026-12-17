"""Bounded request/read contracts shared by safari-story services."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CampfireTurnCreate(BaseModel):
    client_turn_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=10_000)
    stop_id: str | None = Field(default=None, max_length=128)
    prompt_id: str | None = Field(default=None, max_length=64)
    attachment_ids: list[str] = Field(default_factory=list, max_length=8)
    mode: Literal["send", "save_only"] = "send"


class CampfireMessageUpdate(BaseModel):
    expected_revision: int = Field(ge=0)
    reviewed_text: str | None = Field(default=None, max_length=10_000)
    include_in_memoir: bool | None = None
    card_hidden: bool | None = None


class CampfireMessageRead(BaseModel):
    id: str
    turn_id: str | None
    role: Literal["traveler", "assistant", "prompt"]
    text: str
    status: Literal["partial", "final"]
    include_in_memoir: bool
    inclusion_revision: int
    reviewed_text: str | None = None
    card_hidden: bool = False
    attachment_ids: list[str] = Field(default_factory=list)
    created_at: datetime


class StoryProgressUpdate(BaseModel):
    expected_revision: int = Field(ge=1)
    last_stop_id: str | None = Field(default=None, max_length=128)
    replay_completed_revision: str | None = Field(default=None, max_length=64)
    previewed_edition_id: str | None = Field(default=None, max_length=64)
    reflection_snoozed_until: datetime | None = None
    reflection_dismissed: bool | None = None


class MemoirRequest(BaseModel):
    source_revision: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=128)


class MapProviderConfigUpdate(BaseModel):
    provider_id: str = Field(min_length=1, max_length=64)
    precedence: int = Field(ge=0, le=100)
    enabled: bool = False
    secret_reference: str | None = Field(default=None, max_length=512)
    approved_endpoints: list[str] = Field(default_factory=list, max_length=16)
    budget_config: dict = Field(default_factory=dict)
    expected_revision: int = Field(ge=1)

    @field_validator("approved_endpoints")
    @classmethod
    def endpoints_are_bounded(cls, values: list[str]) -> list[str]:
        if any(len(value) > 512 for value in values):
            raise ValueError("approved endpoint exceeds 512 characters")
        return values


class ReplayShotCreate(BaseModel):
    stop_id: str | None = Field(default=None, max_length=128)
    kind: Literal["overview", "segment", "day", "sighting", "reflection", "text"]
    camera_intent: dict = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list, max_length=32)
    duration_ms: int = Field(default=0, ge=0, le=120_000)


class StoryLocation(BaseModel):
    lat: float
    lng: float
    precision: Literal["area", "exact", "planned"]
    source: Literal["client_gps", "exif", "booking"]


class StoryMedia(BaseModel):
    id: str
    kind: Literal["image", "video"]
    url: str
    width: int | None = None
    height: int | None = None
    aspect_ratio: float | None = None
    framing_hint: Literal["portrait", "landscape", "square"] | None = None


class JourneyStoryItem(BaseModel):
    id: str = Field(min_length=1, max_length=160)
    kind: Literal["day", "sighting", "lodge"]
    occurred_at: date | datetime | None = None
    day_number: int | None = Field(default=None, ge=1)
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=4_000)
    location_label: str | None = Field(default=None, max_length=240)
    location: StoryLocation | None = None
    media: list[StoryMedia] = Field(default_factory=list, max_length=20)
    moment_kind: Literal["fauna", "flora", "person_met", "milestone", "culture_audio"] | None = None
    visibility_scope: Literal["private", "guide", "trail_pulse"] | None = None
    person_name: str | None = Field(default=None, max_length=120)
    person_role: str | None = Field(default=None, max_length=60)
    elevation_m: float | None = None
    species_slugs: list[str] = Field(default_factory=list, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=32)
    evidence_tier: Literal[
        "verified_exif_gps",
        "device_gps",
        "exif_only",
        "discrepancy_review",
        "route_inferred",
        "unverified_note",
    ] | None = None
    evidence_summary: str | None = Field(default=None, max_length=120)
    route_chainage_m: float | None = None
    route_progress_pct: float | None = None
    showcase_consent: bool = False
    showcase_attribution: str | None = Field(default=None, max_length=80)


class JourneyStorySegment(BaseModel):
    id: str = Field(min_length=1, max_length=160)
    kind: Literal["recorded", "estimated", "planned"]
    coordinates: list[tuple[float, float]] = Field(min_length=2, max_length=2_000)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class JourneyStoryTrip(BaseModel):
    travel_date: date | None = None
    duration_days: int | None = Field(default=None, ge=1)
    trip_ended_at: datetime | None = None
    day_basis: Literal["utc", "booking"] = "utc"


class JourneyStorySourceStatus(BaseModel):
    id: Literal["booking", "sightings", "recorded_route"]
    status: Literal["available", "empty", "unavailable", "not_permitted"]
    source_label: str = Field(min_length=1, max_length=120)
    observed_at: datetime | None = None
    fetched_at: datetime | None = None
    expires_at: datetime | None = None


class JourneyStoryPage(BaseModel):
    schema_version: Literal["journey_story.v1"] = "journey_story.v1"
    case_id: str
    revision: str
    generated_at: datetime
    trip: JourneyStoryTrip
    items: list[JourneyStoryItem]
    segments: list[JourneyStorySegment]
    sources: list[JourneyStorySourceStatus]
    terrain_profile: dict | None = None
    next_cursor: str | None = None
