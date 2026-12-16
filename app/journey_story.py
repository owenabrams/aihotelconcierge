"""Privacy-filtered, renderer-neutral safari journey story projection."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import date, datetime, timezone

from app.booking_snapshot import booking_days
from app.state_schema import CaseEvent, SafariCase
from app.tools.safari_media import curated_lodge_photo_url
from app.story_privacy import (
    consented_route_segments,
    sighting_media_is_story_eligible,
    story_location_for_sighting,
    valid_wgs84_coordinates,
)
from app.story_schema import (
    JourneyStoryItem,
    JourneyStoryPage,
    JourneyStorySegment,
    JourneyStorySourceStatus,
    JourneyStoryTrip,
    StoryLocation,
    StoryMedia,
)

_KIND_ORDER = {"day": 0, "lodge": 1, "sighting": 2}


def _occurred_sort_value(value: date | datetime | None) -> str:
    if value is None:
        return "9999-12-31T23:59:59.999999+00:00"
    if isinstance(value, datetime):
        return value.isoformat()
    return f"{value.isoformat()}T00:00:00"


def _sort_key(item: JourneyStoryItem) -> tuple[str, int, str]:
    return (_occurred_sort_value(item.occurred_at), _KIND_ORDER[item.kind], item.id)


def _encode_cursor(item: JourneyStoryItem) -> str:
    raw = json.dumps(_sort_key(item), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[str, int, str]:
    if len(cursor) > 512:
        raise ValueError("story cursor is too long")
    try:
        padding = "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(cursor + padding))
    except Exception as exc:
        raise ValueError("invalid story cursor") from exc
    if (
        not isinstance(value, list)
        or len(value) != 3
        or not isinstance(value[0], str)
        or not isinstance(value[1], int)
        or not isinstance(value[2], str)
    ):
        raise ValueError("invalid story cursor")
    return value[0], value[1], value[2]


def _format_slug_or_label(slug: str) -> str:
    cleaned = slug.replace("_", " ").replace("-", " ").strip()
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return "Safari Memory"
    if cleaned == cleaned.lower() or "_" in slug or "-" in slug:
        return cleaned.title()
    return cleaned


_ALLOWED_MOMENT_KINDS = frozenset({"fauna", "flora", "person_met", "milestone", "culture_audio"})
_ALLOWED_VISIBILITY_SCOPES = frozenset({"private", "guide", "trail_pulse"})


def _safe_moment_kind(value: str | None) -> str:
    return value if value in _ALLOWED_MOMENT_KINDS else "fauna"


def _safe_visibility_scope(value: str | None, tags: list[str] | None) -> str:
    if value in _ALLOWED_VISIBILITY_SCOPES:
        return value
    if tags and "tracker_shared" in tags:
        return "trail_pulse"
    return "private"


def _sighting_title(case_sighting) -> str:
    kind = _safe_moment_kind(getattr(case_sighting, "moment_kind", None))
    person_name = getattr(case_sighting, "person_name", None)
    if kind == "person_met" and person_name:
        return f"Met {person_name}"
    if case_sighting.species_slugs:
        return ", ".join(_format_slug_or_label(slug) for slug in case_sighting.species_slugs[:3])
    if case_sighting.category_slug:
        return _format_slug_or_label(case_sighting.category_slug)
    return {
        "flora": "Botanical Note",
        "person_met": "Trail Encounter",
        "milestone": "Trail Milestone",
        "culture_audio": "Field & Culture Note",
    }.get(kind, "Safari memory")


def _story_items(case: SafariCase) -> list[JourneyStoryItem]:
    items: list[JourneyStoryItem] = []
    travel_date = case.preferences.travel_date if case.preferences else None
    duration_days = (
        case.booking.duration_days
        if case.booking and case.booking.duration_days
        else (case.preferences.duration_days if case.preferences and case.preferences.duration_days else None)
    )
    if case.booking is not None:
        days = booking_days(case.booking, travel_date)
        if duration_days is None and days:
            duration_days = len(days)
        hero_fallback = case.booking.hero_image_url
        for day in days:
            location = None
            lodge = day.lodge
            if lodge and valid_wgs84_coordinates(lodge.lat, lodge.lng):
                location = StoryLocation(
                    lat=float(lodge.lat),
                    lng=float(lodge.lng),
                    precision="planned",
                    source="booking",
                )
            day_media_url = (
                (day.visuals[0].storage_url if day.visuals else None)
                or (lodge.hero_image_url if lodge and lodge.hero_image_url else None)
                or hero_fallback
                or curated_lodge_photo_url(
                    (lodge.name if lodge else None) or day.headline or f"Day {day.day_number}",
                    (lodge.park if lodge else None) or day.location or "",
                    index=max(day.day_number - 1, 0),
                )
            )
            day_media = [
                StoryMedia(
                    id=f"day-media-{day.day_number}",
                    kind="image",
                    url=day_media_url,
                )
            ] if day_media_url else []
            items.append(
                JourneyStoryItem(
                    id=f"day:{day.day_number}",
                    kind="day",
                    occurred_at=day.date,
                    day_number=day.day_number,
                    title=day.headline or f"Day {day.day_number}",
                    description=day.description,
                    location_label=day.location or (lodge.park if lodge else None),
                    location=location,
                    media=day_media,
                )
            )
            if lodge is not None:
                lodge_media_url = (
                    lodge.hero_image_url
                    or (lodge.visuals[0].storage_url if lodge.visuals else None)
                    or curated_lodge_photo_url(
                        lodge.name or "Safari lodge",
                        lodge.park or day.location or "",
                        index=max(day.day_number - 1, 0),
                    )
                )
                lodge_media = [
                    StoryMedia(
                        id=f"lodge-media-{day.day_number}-{lodge.id or 'stay'}",
                        kind="image",
                        url=lodge_media_url,
                    )
                ] if lodge_media_url else []
                items.append(
                    JourneyStoryItem(
                        id=f"lodge:{day.day_number}:{lodge.id or 'stay'}",
                        kind="lodge",
                        occurred_at=day.date,
                        day_number=day.day_number,
                        title=lodge.name or "Planned stay",
                        location_label=lodge.park or day.location,
                        location=location,
                        media=lodge_media,
                    )
                )

    sighting_date_ranks: dict[date, int] = {}
    if travel_date is None and case.sightings:
        parsed_dates: list[date] = []
        for s in case.sightings:
            if not s.captured_at:
                continue
            try:
                cap_dt = (
                    s.captured_at
                    if isinstance(s.captured_at, datetime)
                    else datetime.fromisoformat(str(s.captured_at))
                )
                parsed_dates.append(cap_dt.date())
            except Exception:
                continue
        for idx, d_val in enumerate(sorted(set(parsed_dates))):
            rank = idx + 1
            if duration_days is not None:
                rank = min(duration_days, rank)
            sighting_date_ranks[d_val] = rank

    for sighting in case.sightings:
        media: list[StoryMedia] = []
        if sighting.photo and sighting_media_is_story_eligible(sighting):
            media.append(
                StoryMedia(
                    id=sighting.photo.artifact_id,
                    kind="video" if getattr(sighting.photo, "is_video", False) else "image",
                    url=f"/api/cases/{case.id}/sightings/{sighting.id}/photo",
                )
            )
        sighting_day: int | None = None
        if sighting.captured_at:
            try:
                cap_dt = (
                    sighting.captured_at
                    if isinstance(sighting.captured_at, datetime)
                    else datetime.fromisoformat(str(sighting.captured_at))
                )
                if travel_date is not None:
                    diff = (cap_dt.date() - travel_date).days
                    sighting_day = max(1, diff + 1)
                elif cap_dt.date() in sighting_date_ranks:
                    sighting_day = sighting_date_ranks[cap_dt.date()]
            except Exception:
                pass
        if sighting_day is None and sighting.provenance and "Day " in sighting.provenance:
            try:
                import re

                m = re.search(r"Day\s+(\d+)", sighting.provenance)
                if m:
                    sighting_day = int(m.group(1))
            except Exception:
                pass
        if sighting_day is not None and duration_days is not None and duration_days >= 1:
            sighting_day = max(1, min(duration_days, sighting_day))
        items.append(
            JourneyStoryItem(
                id=f"sighting:{sighting.id}",
                kind="sighting",
                occurred_at=sighting.captured_at,
                day_number=sighting_day,
                title=_sighting_title(sighting),
                description=sighting.note,
                location_label=sighting.provenance,
                location=story_location_for_sighting(sighting),
                media=media,
                moment_kind=_safe_moment_kind(getattr(sighting, "moment_kind", None)),
                visibility_scope=_safe_visibility_scope(
                    getattr(sighting, "visibility_scope", None),
                    getattr(sighting, "tags", None),
                ),
                person_name=getattr(sighting, "person_name", None),
                person_role=getattr(sighting, "person_role", None),
                elevation_m=getattr(sighting, "elevation_m", None),
                species_slugs=list(getattr(sighting, "species_slugs", []) or [])[:20],
                tags=list(getattr(sighting, "tags", []) or [])[:32],
            )
        )
    return sorted(items, key=_sort_key)


def _story_segments(
    items: list[JourneyStoryItem],
    events: list[CaseEvent],
    case: SafariCase | None = None,
) -> list[JourneyStorySegment]:
    from app.road_network import snap_to_road_network

    segments: list[JourneyStorySegment] = []
    for index, points in enumerate(consented_route_segments(events), start=1):
        raw_wps = [(point["lat"], point["lng"]) for point in points]
        coordinates = snap_to_road_network(raw_wps)
        if len(coordinates) < 2:
            continue
        started_raw = points[0]["ts"]
        ended_raw = points[-1]["ts"]
        started = (
            started_raw
            if isinstance(started_raw, datetime)
            else datetime.fromisoformat(started_raw)
        )
        ended = (
            ended_raw if isinstance(ended_raw, datetime) else datetime.fromisoformat(ended_raw)
        )
        segments.append(
            JourneyStorySegment(
                id=f"recorded:{index}",
                kind="recorded",
                coordinates=coordinates,
                started_at=started,
                ended_at=ended,
            )
        )

    # If events yielded no recorded segments, check case.location_trail
    if not segments and case and getattr(case, "location_trail", None):
        trail = case.location_trail
        if len(trail) >= 2:
            # Preserve user-placed and bent coordinates directly without forced road snapping
            coordinates = [
                [round(float(point["lng"]), 6), round(float(point["lat"]), 6)]
                for point in trail
                if "lat" in point and "lng" in point
            ]

            if len(coordinates) >= 2:
                started_raw = trail[0].get("ts")
                ended_raw = trail[-1].get("ts")
                started = (
                    datetime.fromisoformat(started_raw)
                    if isinstance(started_raw, str)
                    else datetime.now(timezone.utc)
                )
                ended = (
                    datetime.fromisoformat(ended_raw)
                    if isinstance(ended_raw, str)
                    else datetime.now(timezone.utc)
                )
                segments.append(
                    JourneyStorySegment(
                        id="recorded:1",
                        kind="recorded",
                        coordinates=coordinates,
                        started_at=started,
                        ended_at=ended,
                    )
                )

    planned = [item for item in items if item.kind == "day" and item.location]
    for previous, current in zip(planned, planned[1:], strict=False):
        if previous.location is None or current.location is None:
            continue
        wps = [
            (previous.location.lat, previous.location.lng),
            (current.location.lat, current.location.lng),
        ]
        snapped_coords = snap_to_road_network(wps)
        if len(snapped_coords) < 2:
            continue
        segments.append(
            JourneyStorySegment(
                id=f"planned:{previous.id}:{current.id}",
                kind="planned",
                coordinates=snapped_coords,
            )
        )
    return segments


def build_journey_story(
    case: SafariCase,
    events: list[CaseEvent],
    *,
    cursor: str | None = None,
    limit: int = 50,
) -> JourneyStoryPage:
    """Build one bounded story page from authoritative, approved sources."""

    if limit < 1 or limit > 200:
        raise ValueError("story limit must be between 1 and 200")
    all_items = _story_items(case)
    canonical = {
        "items": [item.model_dump(mode="json") for item in all_items],
        "segments": [
            segment.model_dump(mode="json")
            for segment in _story_segments(all_items, events, case=case)
        ],
        "trip_ended_at": case.trip_ended_at.isoformat() if case.trip_ended_at else None,
    }
    revision = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    start = 0
    if cursor:
        cursor_key = _decode_cursor(cursor)
        start = next(
            (index + 1 for index, item in enumerate(all_items) if _sort_key(item) == cursor_key),
            -1,
        )
        if start < 0:
            raise ValueError("story cursor does not match this story")
    page_items = all_items[start : start + limit]
    next_cursor = None
    if start + limit < len(all_items) and page_items:
        next_cursor = _encode_cursor(page_items[-1])
    travel_date = case.preferences.travel_date if case.preferences else None
    duration_days = case.booking.duration_days if case.booking else None
    segments = _story_segments(all_items, events, case=case) if start == 0 else []
    recorded = [segment for segment in segments if segment.kind == "recorded"]
    latest_sighting = (
        max(case.sightings, key=lambda item: item.captured_at.isoformat()).captured_at
        if case.sightings
        else None
    )

    from app.terrain_profile import compute_terrain_profile

    terrain_coords: list[tuple[float, float]] = []
    known_elevs: list[float | None] = []
    if recorded:
        for seg in recorded:
            for lng_pt, lat_pt in seg.coordinates:
                terrain_coords.append((float(lat_pt), float(lng_pt)))
                known_elevs.append(None)
    elif segments:
        for seg in segments:
            for lng_pt, lat_pt in seg.coordinates:
                terrain_coords.append((float(lat_pt), float(lng_pt)))
                known_elevs.append(None)
    for item in all_items:
        if item.location is not None:
            terrain_coords.append((float(item.location.lat), float(item.location.lng)))
            known_elevs.append(item.elevation_m)

    title_hint = (
        (case.booking.package_name if case.booking and case.booking.package_name else "")
        + " "
        + (case.preferences.destination if case.preferences and getattr(case.preferences, "destination", None) else "")
    ).strip()
    terrain_profile = compute_terrain_profile(
        terrain_coords,
        known_elevations=known_elevs,
        title=title_hint,
        elevation_source="story_dem_calibrated",
    )

    return JourneyStoryPage(
        case_id=case.id,
        revision=revision,
        generated_at=datetime.now(timezone.utc),
        trip=JourneyStoryTrip(
            travel_date=travel_date,
            duration_days=duration_days,
            trip_ended_at=case.trip_ended_at,
            day_basis="booking" if travel_date else "utc",
        ),
        items=page_items,
        segments=segments,
        sources=[
            JourneyStorySourceStatus(
                id="booking",
                status="available" if case.booking else "empty",
                source_label="Accepted itinerary",
            ),
            JourneyStorySourceStatus(
                id="sightings",
                status="available" if case.sightings else "empty",
                source_label="Saved safari journal",
                observed_at=latest_sighting,
            ),
            JourneyStorySourceStatus(
                id="recorded_route",
                status="available" if recorded else "empty",
                source_label="Consented recorded route",
                observed_at=max((segment.ended_at for segment in recorded), default=None),
            ),
        ],
        terrain_profile=terrain_profile.model_dump() if start == 0 else None,
        next_cursor=next_cursor,
    )


__all__ = ["build_journey_story"]
