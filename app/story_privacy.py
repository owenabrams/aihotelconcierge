"""Shared location and media privacy rules for stories and memoirs."""

from __future__ import annotations

import math
from typing import Iterable

from app.state_schema import CaseEvent, SightingRecord
from app.story_schema import StoryLocation


def valid_wgs84_coordinates(lat: object, lng: object) -> bool:
    """Return true only for finite coordinates inside WGS84 bounds."""

    try:
        latitude = float(lat)
        longitude = float(lng)
    except (TypeError, ValueError):
        return False
    return (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def story_location_for_sighting(sighting: SightingRecord) -> StoryLocation | None:
    """Project a consented sighting location without increasing its precision."""

    if (
        not sighting.location_consent
        or sighting.location_source == "none"
        or not valid_wgs84_coordinates(sighting.lat, sighting.lng)
    ):
        return None
    precision = "exact" if sighting.location_precision == "exact" else "area"
    digits = 6 if precision == "exact" else 2
    return StoryLocation(
        lat=round(float(sighting.lat), digits),
        lng=round(float(sighting.lng), digits),
        precision=precision,
        source=sighting.location_source,
    )


def sighting_media_is_story_eligible(sighting: SightingRecord) -> bool:
    """Require explicit media consent and completed moderation for story display."""

    return bool(
        sighting.media_consent
        and sighting.moderation_status in {"approved", "published"}
    )


def approved_route_points(events: Iterable[CaseEvent]) -> list[dict]:
    """Return durable points captured while private sharing was enabled."""

    return [point for segment in consented_route_segments(events) for point in segment]


def consented_route_segments(events: Iterable[CaseEvent]) -> list[list[dict]]:
    """Split durable location events at every consent-off interval."""

    sharing_enabled = False
    current: list[dict] = []
    segments: list[list[dict]] = []
    for event in sorted(events, key=lambda item: item.ts):
        if event.kind == "location_sharing_toggled":
            enabled = bool(event.payload.get("enabled"))
            if sharing_enabled and not enabled and len(current) >= 2:
                segments.append(current)
            if not enabled:
                current = []
            sharing_enabled = enabled
            continue
        if event.kind != "location_update" or not sharing_enabled:
            continue
        point = event.payload
        if not valid_wgs84_coordinates(point.get("lat"), point.get("lng")):
            continue
        current.append(
            {
                "lat": float(point["lat"]),
                "lng": float(point["lng"]),
                "ts": point.get("ts") or event.ts.isoformat(),
            }
        )
    if len(current) >= 2:
        segments.append(current)
    return segments


__all__ = [
    "approved_route_points",
    "consented_route_segments",
    "sighting_media_is_story_eligible",
    "story_location_for_sighting",
    "valid_wgs84_coordinates",
]
