"""Validated, privacy-preserving imperative map command contracts.

Only server-issued commands from the small allowlist in this module may reach
client SSE streams. Coordinates are deliberately projected away from their
stored/raw source point before they are serialized.
"""

from __future__ import annotations

import hashlib
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAP_COMMAND_SCHEMA_VERSION = 1
MAP_COMMAND_ACTIONS = frozenset({"show_wildlife_location", "fly_to_poi", "track_tourist_trail"})


class _StrictMapModel(BaseModel):
    """Reject unexpected fields at the server/client command boundary."""

    model_config = ConfigDict(extra="forbid")


class ApproximateMapLocation(_StrictMapModel):
    """A deliberately displaced display location; never a stored GPS point."""

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_m: float = Field(ge=100, le=20_000)
    precision: Literal["approximate", "area"] = "approximate"


class WildlifeObservation(_StrictMapModel):
    label: str = Field(min_length=1, max_length=120)
    species_slug: str = Field(min_length=1, max_length=80)
    location: ApproximateMapLocation
    observed_at: str | None = None
    source: Literal["operator", "ranger", "your_journal", "community"]


class FlyToPoiPayload(_StrictMapModel):
    label: str = Field(min_length=1, max_length=120)
    location: ApproximateMapLocation


class WildlifePayload(_StrictMapModel):
    observations: list[WildlifeObservation] = Field(min_length=1, max_length=20)


class TrackTrailPayload(_StrictMapModel):
    mode: Literal["track"] = "track"


class MapCommand(_StrictMapModel):
    """Version-one imperative map command sent in a dedicated SSE frame."""

    schema_version: Literal[1] = MAP_COMMAND_SCHEMA_VERSION
    command: Literal["show_wildlife_location", "fly_to_poi", "track_tourist_trail"]
    payload: WildlifePayload | FlyToPoiPayload | TrackTrailPayload

    @model_validator(mode="after")
    def validate_payload_for_command(self) -> "MapCommand":
        expected = {
            "show_wildlife_location": WildlifePayload,
            "fly_to_poi": FlyToPoiPayload,
            "track_tourist_trail": TrackTrailPayload,
        }[self.command]
        if not isinstance(self.payload, expected):
            raise ValueError(f"payload does not match map command {self.command!r}")
        return self


def approximate_location(
    lat: float,
    lng: float,
    *,
    stable_key: str,
    safety_radius_m: float | None = None,
    location_precision: str | None = None,
) -> ApproximateMapLocation:
    """Project a raw point to a stable, bounded approximate display location.

    A deterministic offset makes repeated commands visually stable while
    ensuring neither raw latitude nor longitude leave the server. Exact source
    precision is never honored for map commands; it receives at least a 1 km
    safety radius.
    """
    base_radius = {"area": 3_000, "withheld": 5_000}.get(location_precision or "", 1_000)
    radius_m = min(20_000, max(100, base_radius, int(safety_radius_m or 0)))
    digest = hashlib.sha256(stable_key.encode("utf-8")).digest()
    bearing = int.from_bytes(digest[:2], "big") / 65535 * 2 * math.pi
    # Keep the displayed marker well inside the displayed uncertainty circle.
    offset_m = radius_m * (0.45 + (digest[2] / 255) * 0.35)
    delta_lat = (offset_m * math.cos(bearing)) / 111_320
    lng_scale = max(0.1, math.cos(math.radians(lat)))
    delta_lng = (offset_m * math.sin(bearing)) / (111_320 * lng_scale)
    return ApproximateMapLocation(
        lat=max(-89.999, min(89.999, lat + delta_lat)),
        lng=((lng + delta_lng + 180) % 360) - 180,
        radius_m=radius_m,
        precision="area" if location_precision == "area" else "approximate",
    )


def validate_map_command(value: object) -> MapCommand | None:
    """Return a valid allowlisted command or ``None`` for any other tool output."""
    try:
        command = MapCommand.model_validate(value)
    except (TypeError, ValueError):
        return None
    return command if command.command in MAP_COMMAND_ACTIONS else None


__all__ = [
    "ApproximateMapLocation",
    "FlyToPoiPayload",
    "MAP_COMMAND_ACTIONS",
    "MAP_COMMAND_SCHEMA_VERSION",
    "MapCommand",
    "TrackTrailPayload",
    "WildlifeObservation",
    "WildlifePayload",
    "approximate_location",
    "validate_map_command",
]
