"""Request contracts for the curated POI/event catalogue APIs."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ParkCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    country: str | None = Field(default=None, max_length=64)
    model_config = ConfigDict(extra="forbid")


class GeofenceCreate(BaseModel):
    geometry: dict[str, Any]
    model_config = ConfigDict(extra="forbid")


class CatalogueEntryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    park_id: str | None = None
    geofence_version_id: str | None = None
    category_slug: str
    description: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list)
    species_slugs: list[str] = Field(default_factory=list)
    location: dict[str, Any] | None = None
    location_precision: str = "exact"
    safety_radius_m: float | None = Field(default=None, ge=0)
    is_sensitive: bool = False
    provenance: str = "operator"
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    model_config = ConfigDict(extra="forbid")


class CatalogueEntryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    park_id: str | None = None
    geofence_version_id: str | None = None
    category_slug: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = None
    species_slugs: list[str] | None = None
    location: dict[str, Any] | None = None
    location_precision: str | None = None
    safety_radius_m: float | None = Field(default=None, ge=0)
    is_sensitive: bool | None = None
    provenance: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    model_config = ConfigDict(extra="forbid")


class PublicationAction(BaseModel):
    scheduled_for: datetime | None = None
    model_config = ConfigDict(extra="forbid")


class CatalogueMediaRegister(BaseModel):
    """Register a verified image from the existing upload registry, never a URL."""

    media_asset_id: str
    source: str | None = Field(default=None, max_length=255)
    creator: str | None = Field(default=None, max_length=255)
    license: str | None = Field(default=None, max_length=255)
    credit: str | None = Field(default=None, max_length=1000)
    model_config = ConfigDict(extra="forbid")


class MediaLinkCreate(BaseModel):
    media_id: str
    is_primary: bool = False
    sort_order: int = Field(default=0, ge=0)
    focal_point: dict[str, float] | None = None
    crop: dict[str, float] | None = None
    alt_text: str | None = Field(default=None, max_length=1000)
    caption: str | None = Field(default=None, max_length=2000)
    model_config = ConfigDict(extra="forbid")


class MediaReorderItem(BaseModel):
    id: str
    sort_order: int = Field(ge=0)


class MediaReorder(BaseModel):
    links: list[MediaReorderItem] = Field(min_length=1)
    model_config = ConfigDict(extra="forbid")
