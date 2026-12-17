"""Privacy-filtered, renderer-neutral safari journey story projection."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import date, datetime, timezone

from app.booking_snapshot import booking_days
from app.memory_spine import (
    align_corridor_with_beats,
    compute_evidence_tier,
    project_point_to_corridor_chainage,
)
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
    occurred = _occurred_sort_value(item.occurred_at)
    if item.kind == "sighting":
        chainage_part = (
            f"{max(0.0, item.route_chainage_m):012.2f}"
            if item.route_chainage_m is not None
            else "999999999999.99"
        )
        occurred = f"{occurred}|{chainage_part}"
    return (occurred, _KIND_ORDER[item.kind], item.id)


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
                    width=getattr(sighting.photo, "width", None),
                    height=getattr(sighting.photo, "height", None),
                    aspect_ratio=getattr(sighting.photo, "aspect_ratio", None),
                    framing_hint=getattr(sighting.photo, "framing_hint", None),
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
        photo = sighting.photo
        tier = getattr(sighting, "evidence_tier", None)
        summary = getattr(sighting, "evidence_summary", None)
        if not tier or not summary:
            tier, summary = compute_evidence_tier(
                location_source=sighting.location_source,
                location_discrepancy=sighting.location_discrepancy,
                accuracy_m=sighting.accuracy_m,
                exif_taken_at=photo.exif_taken_at if photo else None,
                exif_lat=photo.exif_lat if photo else None,
                exif_lng=photo.exif_lng if photo else None,
                captured_at=sighting.captured_at,
                has_photo=photo is not None,
                has_video=bool(photo and photo.content_type and photo.content_type.startswith("video/")),
                has_day_or_route_anchor=bool(sighting_day is not None or sighting.provenance),
            )
        moment_kind = _safe_moment_kind(getattr(sighting, "moment_kind", None))
        showcase_consented = bool(
            getattr(sighting, "showcase_consent", False)
            and sighting.media_consent
            and moment_kind != "person_met"
        )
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
                moment_kind=moment_kind,
                visibility_scope=_safe_visibility_scope(
                    getattr(sighting, "visibility_scope", None),
                    getattr(sighting, "tags", None),
                ),
                person_name=getattr(sighting, "person_name", None),
                person_role=getattr(sighting, "person_role", None),
                elevation_m=getattr(sighting, "elevation_m", None),
                species_slugs=list(getattr(sighting, "species_slugs", []) or [])[:20],
                tags=list(getattr(sighting, "tags", []) or [])[:32],
                evidence_tier=tier,
                evidence_summary=summary,
                route_chainage_m=getattr(sighting, "route_chainage_m", None),
                route_progress_pct=getattr(sighting, "route_progress_pct", None),
                showcase_consent=showcase_consented,
                showcase_attribution=(
                    getattr(sighting, "showcase_attribution", None) if showcase_consented else None
                ),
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


def _extract_corridor_polyline(
    items: list[JourneyStoryItem],
    segments: list[JourneyStorySegment],
) -> list[tuple[float, float]]:
    recorded = [segment for segment in segments if segment.kind == "recorded"]
    corridor: list[tuple[float, float]] = []
    source_segments = recorded or segments
    for seg in source_segments:
        for pt in seg.coordinates:
            coord = (float(pt[0]), float(pt[1]))
            if not corridor or corridor[-1] != coord:
                corridor.append(coord)
    if len(corridor) >= 2:
        return corridor
    fallback = [
        (float(item.location.lng), float(item.location.lat))
        for item in items
        if item.kind in ("day", "lodge") and item.location is not None
    ]
    return fallback


def _apply_corridor_chainage(
    items: list[JourneyStoryItem],
    corridor_lng_lat: list[tuple[float, float]],
) -> list[JourneyStoryItem]:
    if len(corridor_lng_lat) < 2:
        return items
    enriched: list[JourneyStoryItem] = []
    for item in items:
        if item.location is None:
            enriched.append(item)
            continue
        chainage_m, progress_pct, _ = project_point_to_corridor_chainage(
            item.location.lat,
            item.location.lng,
            corridor_lng_lat,
        )
        if chainage_m is None or progress_pct is None:
            enriched.append(item)
            continue
        enriched.append(
            item.model_copy(
                update={
                    "route_chainage_m": chainage_m,
                    "route_progress_pct": progress_pct,
                }
            )
        )
    return enriched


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
    raw_items = _story_items(case)
    all_segments = _story_segments(raw_items, events, case=case)

    # Align primary trail corridor through all nearby located beats so both legacy
    # expeditions and newly added tourist memories never dangle off-trail.
    located_sighting_pts = [
        (float(item.location.lng), float(item.location.lat))
        for item in raw_items
        if item.kind == "sighting" and item.location is not None
    ]
    if all_segments and located_sighting_pts:
        recorded_indices = [i for i, seg in enumerate(all_segments) if seg.kind == "recorded"]
        target_indices = recorded_indices if recorded_indices else [0]
        if len(target_indices) == 1:
            t_idx = target_indices[0]
            seg = all_segments[t_idx]
            aligned = align_corridor_with_beats(seg.coordinates, located_sighting_pts)
            if len(aligned) >= 2 and aligned != list(seg.coordinates):
                all_segments = list(all_segments)
                all_segments[t_idx] = seg.model_copy(update={"coordinates": aligned})
        else:
            # Multi-segment recorded route: align each beat to whichever segment sits closest.
            seg_polys = [list(all_segments[i].coordinates) for i in target_indices]
            aligned_polys = [
                align_corridor_with_beats(poly, located_sighting_pts)
                for poly in seg_polys
            ]
            all_segments = list(all_segments)
            for idx_pos, seg_idx in enumerate(target_indices):
                if len(aligned_polys[idx_pos]) >= 2 and aligned_polys[idx_pos] != seg_polys[idx_pos]:
                    all_segments[seg_idx] = all_segments[seg_idx].model_copy(
                        update={"coordinates": aligned_polys[idx_pos]}
                    )

    corridor_lng_lat = _extract_corridor_polyline(raw_items, all_segments)
    all_items = sorted(
        _apply_corridor_chainage(raw_items, corridor_lng_lat),
        key=_sort_key,
    )
    canonical = {
        "items": [item.model_dump(mode="json") for item in all_items],
        "segments": [
            segment.model_dump(mode="json")
            for segment in all_segments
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
    segments = all_segments if start == 0 else []
    recorded = [segment for segment in segments if segment.kind == "recorded"]
    latest_sighting = (
        max(case.sightings, key=lambda item: item.captured_at.isoformat()).captured_at
        if case.sightings
        else None
    )

    from app.journey_flight_director import build_deterministic_flight_plan, get_cached_flight_plan
    from app.terrain_profile import compute_terrain_profile

    beat_elev_lookup: dict[tuple[float, float], float] = {
        (round(float(item.location.lat), 3), round(float(item.location.lng), 3)): float(item.elevation_m)
        for item in all_items
        if item.location is not None and item.elevation_m is not None
    }

    terrain_coords: list[tuple[float, float]] = []
    known_elevs: list[float | None] = []
    recorded_all = [segment for segment in all_segments if segment.kind == "recorded"]
    profile_segments = recorded_all or all_segments
    if profile_segments:
        for seg in profile_segments:
            for lng_pt, lat_pt in seg.coordinates:
                lat_f, lng_f = float(lat_pt), float(lng_pt)
                terrain_coords.append((lat_f, lng_f))
                known_elevs.append(beat_elev_lookup.get((round(lat_f, 3), round(lng_f, 3))))
    else:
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

    story_page = JourneyStoryPage(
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
        terrain_profile=None,
        next_cursor=next_cursor,
    )
    if start == 0:
        flight_plan = get_cached_flight_plan(case.id, revision) or build_deterministic_flight_plan(
            story_page.model_copy(update={"items": all_items}),
            terrain_profile,
        )
        terrain_profile = terrain_profile.model_copy(
            update={"flight_director": flight_plan.model_dump(mode="json")}
        )
        story_page = story_page.model_copy(
            update={"terrain_profile": terrain_profile.model_dump(mode="json")}
        )
    return story_page


__all__ = ["build_journey_story"]
