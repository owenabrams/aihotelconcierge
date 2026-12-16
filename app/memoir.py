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
"""Memoir PDF generation for post-trip Safari cases.

Renders a Jinja2 HTML template populated with case data, then converts it to
a printable PDF via WeasyPrint. The HTML artifact is stored via
``LiveSafariManager.store_artifact``; both immutable HTML and PDF artifacts
are persisted through the same durable storage boundary.

The template is rendered through the same autoescaped Jinja environment as
the proposal and trip-brief artifacts (``app.tools.proposal_generator.
templates_env``), so client/agent-authored sighting notes and semantic
memory chunks are always HTML-escaped — never trusted as raw HTML.

Sighting photos are base64-embedded as data URIs (``_build_photo_data_uris``)
so the photo-grid (``.photo-tile``) and day-by-day carousel
(``.carousel-thumb``) sections show the real uploaded photo -- falling back
to their ``repeating-linear-gradient`` placeholder stripe when no photo is
available -- the same "gradient is default, real image replaces it" pattern
used across the admin portal and proposal templates.
"""

from __future__ import annotations

import base64
import logging
import os
import sys
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.adapters.artifacts import content_addressed_artifact_id
from app.admin_models import MediaAssetORM
from app.booking_snapshot import booking_days
from app.live_safari import LiveSafariManager
from app.settings import get_settings
from app.state_schema import CaseEventORM, SafariCase, _utcnow
from app.story_privacy import valid_wgs84_coordinates
from app.tools.geo import park_center
from app.tools.proposal_generator import templates_env
from app.tools.static_map import Waypoint, render_route_map

if TYPE_CHECKING:  # pragma: no cover - typing only
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# `location_trail` needs at least this many breadcrumbs to be worth mapping
# on its own — a trail with 0-1 points can't draw a route line, and most
# seeded/demo cases never opt in to location sharing (it's OFF by default,
# see `SafariCase.location_sharing_enabled`), so the lodge/park waypoint
# fallback below is the common path in practice (design plan Phase 1).
_MIN_TRAIL_POINTS_FOR_ROUTE = 2

_MEMOIR_TEMPLATE = "memoir.html.j2"


# A broad "best moments" probe for ``search_memories`` — ranked by cosine
# similarity against the case's ingested sighting notes / chat memories.
_MEMORY_QUERY = "most memorable exciting beautiful moment experience wildlife"


def _valid_waypoint_coordinates(lat: object, lng: object) -> bool:
    """Accept only finite WGS84 coordinates before rendering a permanent map."""
    return valid_wgs84_coordinates(lat, lng)


async def _approved_route_points(
    case: SafariCase, events: list, session: AsyncSession
) -> list[dict]:
    """Derive permanent memoir route points only from consented GPS evidence.

    Task 14 consent-qualified source reader: legacy ``location_update``
    events grouped by the shared consent-segment policy (only intervals
    where sharing was explicitly enabled) plus any retained dedicated-store
    samples, deduped. Social/community presence is never a source. This
    does not start or extend tracking after checkout.
    """
    from app.tracking.service import (
        TrackingService,  # noqa: PLC0415 - avoid widening module imports
    )

    return await TrackingService(session).consented_route_points(case, events)


async def _synthesize_memoir_narrative(
    case: SafariCase,
    sightings: list,
    case_events: list,
    memories: list[dict],
    session: AsyncSession,
) -> dict | None:
    """Optional whole-trip editorial synthesis powered by SubQ Savant (4M context)."""
    try:
        from app.adapters.subq_client import get_subq_client

        client = await get_subq_client(session=session, company_id=case.company_id)
        if client is None:
            return None

        trip_context = {
            "case_id": case.id,
            "guest_name": case.client.name or "Guest",
            "destinations": (
                getattr(case.preferences, "destinations", None)
                or getattr(case.preferences, "parks", None)
                or []
            ) if case.preferences else [],
            "travel_date": (
                getattr(case.trip_brief, "travel_date", None)
                if getattr(case, "trip_brief", None)
                else (
                    getattr(case.preferences, "travel_month", None)
                    if case.preferences
                    else None
                )
            ),
            "sightings": [
                {
                    "title": getattr(s, "species", None) or getattr(s, "moment_kind", "moment"),
                    "location": getattr(s, "location", None),
                    "note": getattr(s, "note", None),
                    "captured_at": s.captured_at.isoformat() if getattr(s, "captured_at", None) else None,
                    "elevation_m": getattr(s, "elevation_m", None),
                }
                for s in sightings
            ],
            "reflections": [
                ev.payload.get("response")
                for ev in case_events
                if getattr(ev, "kind", None) == "campfire_response" and isinstance(ev.payload, dict)
            ],
            "memories": [m.get("content") for m in memories if isinstance(m, dict) and m.get("content")],
        }
        narrative = await client.synthesize_memoir_narrative(trip_context)
        return narrative.model_dump() if narrative is not None else None
    except Exception:
        logger.warning("SubQ memoir narrative synthesis skipped", exc_info=True)
        return None


async def generate_memoir(
    case: SafariCase,
    manager: LiveSafariManager,
    session: AsyncSession,
) -> str:
    """Generate a memoir HTML artifact for ``case`` and store it.

    Renders ``app/templates/memoir.html.j2`` with the case's sightings, trip
    stats, and top semantic memories, then persists the HTML via
    ``LiveSafariManager.store_artifact``. The version number is chosen so the
    returned ``artifact_id`` (e.g. ``"memoir-v1"``) matches the
    ``memoir_version`` the caller should persist:

      * First generation (``memoir_artifact_id`` is None): use the case's
        current ``memoir_version`` — the POST_TRIP on-enter hook seeds it to
        ``1`` as the "due" version, so the first memoir is ``v1``. Defaults
        to ``1`` when no hook has run (``memoir_version == 0``).
      * Regeneration (``memoir_artifact_id`` already set): increment
        ``memoir_version`` by one, so each regenerate yields the next version.

    Args:
        case: The post-trip ``SafariCase`` to render a memoir for.
        manager: The ``LiveSafariManager`` used to store the HTML artifact.
        session: An async DB session for semantic memory search.

    Returns:
        The artifact id (e.g. ``"memoir-v1"``).
    """
    template = templates_env().get_template(_MEMOIR_TEMPLATE)

    sightings = case.sightings or []
    events = [
        row.payload
        for row in (await session.execute(
            select(CaseEventORM).where(CaseEventORM.case_id == case.id).order_by(CaseEventORM.ts.asc())
        )).scalars().all()
    ]
    from app.state_schema import CaseEvent  # noqa: PLC0415 - avoid widening module imports
    case_events = [CaseEvent.model_validate(payload) for payload in events]
    stats = _build_trip_stats(case, sightings)
    route_points = await _approved_route_points(case, case_events, session)
    campfire_media = await _build_campfire_media_data_uris(case, case_events)
    gallery_media = await _build_gallery_media_data_uris(case, sightings, session)
    reflections = [event.payload for event in case_events if event.kind == "campfire_response"]
    ratings = [event.payload for event in case_events if event.kind == "rating_submitted"]

    # Best-effort semantic memory search: Vertex AI / pgvector may be
    # unavailable (local SQLite, no GCP creds), in which case we render the
    # memoir without the "moments to remember" section rather than failing.
    memories: list[dict] = []
    try:
        from app.embeddings import search_memories  # noqa: PLC0415 - lazy import

        memories = await search_memories(
            case.id,
            _MEMORY_QUERY,
            top_k=10,
            session=session,
        )
    except Exception:  # noqa: BLE001 - never block memoir generation on search
        logger.warning("Failed to fetch semantic memories, continuing without", exc_info=True)

    # Polarsteps-style route map (design plan Phase 1) — best-effort: a
    # rendering failure (network, Pillow, bad coordinates) must never block
    # the rest of the memoir from generating.
    route_map_data_uri: str | None = None
    route_map_attribution: str | None = None
    waypoints: list[Waypoint] = []
    try:
        waypoints = await _build_route_waypoints(case, sightings, session, route_points=route_points)
        if waypoints:
            # Mapbox is optional and server-side only. The static-map renderer
            # uses its tiles (and, best-effort, Directions geometry) when the
            # deployment supplies a token, otherwise retaining its tested OSM
            # tiles plus a straight-line route fallback.
            result = await render_route_map(
                waypoints, mapbox_access_token=get_settings().MAPBOX_ACCESS_TOKEN
            )
            if result is not None:
                route_map_data_uri = result.data_uri
                route_map_attribution = result.attribution
    except Exception:  # noqa: BLE001 - never block memoir generation on the map
        logger.warning("Failed to render memoir route map, continuing without", exc_info=True)

    # Clickable interactive trail-map link for the PDF memoir —
    # opens the client portal map showing the trail, POIs, and sightings.
    # Best-effort: a missing PUBLIC_BASE_URL simply omits the link rather
    # than failing the entire memoir generation.
    map_view_url: str | None = None
    try:
        settings = get_settings()
        base_url = (settings.PUBLIC_BASE_URL or "").rstrip("/")
        if base_url:
            map_view_url = f"{base_url}/?case_id={case.id}&view=map&mode=post_trip"
    except Exception:  # noqa: BLE001 - never block memoir generation on base URL
        logger.warning("Failed to build memoir map view URL, continuing without", exc_info=True)

    # Photo-tile / carousel-thumb real images (gradient-is-default, real
    # photo replaces it when present -- same pattern as the route map's
    # photo waypoints above, extended to every photo sighting).
    sighting_days = _sighting_trip_days(case, sightings)
    people_met_moments = [
        s for s in sightings if (getattr(s, "moment_kind", None) or "fauna") == "person_met"
    ]
    photo_data_uris: dict[str, str] = await _build_photo_data_uris(case, sightings)
    cover_image_data_uri = await _build_cover_image_data_uri(case, sightings, session)
    caption_waypoints = _caption_waypoints(waypoints)
    subq_narrative = await _synthesize_memoir_narrative(case, sightings, case_events, memories, session)

    if case.memoir_artifact_id:
        version = (case.memoir_version or 0) + 1
    else:
        version = case.memoir_version or 1
    html = template.render(
        case=case,
        stats=stats,
        sightings=sightings,
        sighting_days=sighting_days,
        people_met_moments=people_met_moments,
        memories=memories,
        subq_narrative=subq_narrative,
        route_map_data_uri=route_map_data_uri,
        route_map_attribution=route_map_attribution,
        route_waypoints=caption_waypoints,
        map_view_url=map_view_url,
        photo_data_uris=photo_data_uris,
        cover_image_data_uri=cover_image_data_uri,
        campfire_media=campfire_media,
        gallery_media=gallery_media,
        reflections=reflections,
        ratings=ratings,
        generated_at=_utcnow().isoformat(),
    )

    # Content-addressed references make a failed attempt harmless: an exact
    # retry is idempotent and revised content for the same logical version gets
    # a new immutable object rather than poisoning the old version-only key.
    artifact_id = content_addressed_artifact_id(f"memoir-v{version}", html.encode("utf-8"))
    title = f"Safari Memoir — {case.client.name or 'Guest'}"
    pdf = memoir_html_to_pdf(html)

    await manager.store_artifact(
        case_id=case.id,
        artifact_id=artifact_id,
        html=html,
        title=title,
        kind="memoir",
    )
    await manager.store_artifact_bytes(
        case.id,
        f"{artifact_id}-pdf",
        pdf,
        content_type="application/pdf",
        title=title,
        kind="memoir_pdf",
    )

    logger.info("Memoir generated for case %s (v%d)", case.id, version)
    return artifact_id


def _build_trip_stats(case: SafariCase, sightings: list) -> dict:
    """Build the trip-stats dict consumed by the memoir template.

    Parks and species are derived from each sighting's ``location`` and
    ``species`` fields when present (forward-compatible — not every sighting
    model carries them yet, in which case those counts stay at zero and the
    template omits the corresponding stat lines). Duration falls back to the
    booked ``preferences.duration_days`` then a 7-day default.
    """
    parks: set[str] = set()
    species: set[str] = set()
    photo_count = 0
    people_met_count = 0
    flora_count = 0
    for sighting in sightings:
        m_kind = getattr(sighting, "moment_kind", None) or "fauna"
        if m_kind == "person_met":
            people_met_count += 1
        elif m_kind == "flora":
            flora_count += 1
        # Current persisted fields are category/species slugs; legacy `location`
        # and singular `species` remain a read-only compatibility fallback.
        category = getattr(sighting, "category_slug", None) or getattr(sighting, "location", None)
        if category:
            parks.add(str(category))
        if m_kind in ("fauna", "flora"):
            sighting_species = getattr(sighting, "species_slugs", None) or [getattr(sighting, "species", None)]
            species.update(str(value) for value in sighting_species if value)
        if getattr(sighting, "photo", None) is not None:
            photo_count += 1
        photo_count += len(getattr(sighting, "gallery_media_ids", []) or [])

    duration = 7
    if case.preferences and case.preferences.duration_days:
        duration = case.preferences.duration_days

    return {
        "duration_days": duration,
        "parks_visited": len(parks),
        "parks_list": sorted(parks),
        "species_count": len(species),
        "species_list": sorted(species),
        "sightings_count": len(sightings),
        "photo_count": photo_count,
        "people_met_count": people_met_count,
        "flora_count": flora_count,
        "trip_dates": _format_trip_dates(case),
    }


def _sighting_trip_days(case: SafariCase, sightings: list) -> dict[str, int]:
    """Resolve each sighting's 1-based trip day bounded within the trip duration."""
    if not sightings:
        return {}
    travel_date = case.preferences.travel_date if case.preferences else None
    duration = (
        case.booking.duration_days
        if case.booking and case.booking.duration_days
        else (case.preferences.duration_days if case.preferences and case.preferences.duration_days else 30)
    )
    resolved: dict[str, int] = {}
    parsed_dates: dict[str, object] = {}
    for sighting in sightings:
        cap = getattr(sighting, "captured_at", None)
        if cap is None:
            continue
        cap_dt = cap if isinstance(cap, datetime) else datetime.fromisoformat(str(cap))
        cap_d = cap_dt.date()
        parsed_dates[sighting.id] = cap_d
        if travel_date is not None:
            diff = (cap_d - travel_date).days
            resolved[sighting.id] = max(1, min(duration, diff + 1))

    if travel_date is None and parsed_dates:
        distinct_dates = sorted(set(parsed_dates.values()))
        date_rank = {d: min(duration, idx + 1) for idx, d in enumerate(distinct_dates)}
        for sid, cap_d in parsed_dates.items():
            resolved[sid] = date_rank[cap_d]
    return resolved


def _caption_waypoints(waypoints: list[Waypoint]) -> list[Waypoint]:
    """Return deduplicated named stops (lodges, POIs, dated photo stops) for text captions."""
    named: list[Waypoint] = []
    seen: set[tuple[int | None, str]] = set()
    for wp in waypoints:
        label = (wp.label or "").strip()
        if not label or wp.day is None:
            continue
        key = (wp.day, label)
        if key in seen:
            continue
        seen.add(key)
        named.append(wp)
    named.sort(key=lambda w: (w.day or 0, w.label))
    return named


async def _build_route_waypoints(
    case: SafariCase,
    sightings: list,
    session: "AsyncSession",
    *,
    route_points: list[dict] | None = None,
) -> list[Waypoint]:
    """Build a privacy-approved route and trip-owned photo/curated markers.

    GPS breadcrumbs supply dense route geometry (`route_eligible=True, day=None`),
    while booked lodge stops supply dated named pins (`day=day_number`), and
    photographed sightings attach onto their real trip day rather than counting
    raw GPS breadcrumbs.
    """
    waypoints: list[Waypoint] = []

    trail = route_points or []
    if route_points is None or (
        len(trail) < _MIN_TRAIL_POINTS_FOR_ROUTE and case.location_sharing_enabled
    ):
        trail = case.location_trail or []
    has_trail_line = len(trail) >= _MIN_TRAIL_POINTS_FOR_ROUTE
    if has_trail_line:
        for point in sorted(trail, key=lambda p: p.get("ts") or ""):
            lat = point.get("lat")
            lng = point.get("lng")
            if not _valid_waypoint_coordinates(lat, lng):
                continue
            waypoints.append(
                Waypoint(
                    lat=float(lat), lng=float(lng), label=case.client.name or "", route_eligible=True
                )
            )
    if case.booking is not None:
        travel_date = case.preferences.travel_date if case.preferences else None
        for day in booking_days(case.booking, travel_date):
            lodge = day.lodge
            if lodge is None:
                continue
            lat, lng = lodge.lat, lodge.lng
            if lat is None or lng is None:
                center = park_center(lodge.park or day.location or "")
                if center is not None:
                    lat, lng = center
            if _valid_waypoint_coordinates(lat, lng):
                waypoints.append(
                    Waypoint(
                        lat=float(lat),
                        lng=float(lng),
                        label=lodge.name or "",
                        day=day.day_number,
                        route_eligible=not has_trail_line,
                    )
                )
    elif case.proposals and not has_trail_line:
        # Legacy cases are normalized by request consumers; retain this read
        # fallback for direct memoir rendering while old payloads are migrated.
        pkg_id = case.proposals[-1].package_id
        from app.admin_repo import AdminRepository  # noqa: PLC0415 - lazy import
        try:
            admin_repo = AdminRepository(session)
            if await admin_repo.get_package(pkg_id) is not None:
                lodge_rows = await admin_repo.get_package_lodges(pkg_id)
                legacy_day = 1
                for row in sorted(lodge_rows, key=lambda r: r.sort_order):
                    legacy_lodge = await admin_repo.get_lodge(row.lodge_id)
                    if legacy_lodge is None or not legacy_lodge.is_active:
                        continue
                    lat, lng = legacy_lodge.location_lat, legacy_lodge.location_lng
                    if lat is None or lng is None:
                        center = park_center(legacy_lodge.park)
                        if center is not None:
                            lat, lng = center
                    if _valid_waypoint_coordinates(lat, lng):
                        waypoints.append(
                            Waypoint(
                                lat=float(lat), lng=float(lng), label=legacy_lodge.name, day=legacy_day
                            )
                        )
                    legacy_day += max(int(row.nights or 1), 1)
        except Exception:
            logger.warning(
                "Failed to resolve legacy lodge waypoints for case %s", case.id, exc_info=True
            )

    # Photo waypoints: sightings with their own GPS fix and a photo become
    # numbered photo markers stamped with their real trip day rather than
    # counting dense GPS trail points.
    photo_sightings = [
        s
        for s in sightings
        if getattr(s, "photo", None) is not None
        and _valid_waypoint_coordinates(getattr(s, "lat", None), getattr(s, "lng", None))
    ]
    photo_sightings.sort(key=lambda s: s.captured_at)
    travel_date = case.preferences.travel_date if case.preferences else None
    sighting_days = _sighting_trip_days(case, photo_sightings)
    named_days = [w.day for w in waypoints if w.day is not None]
    next_fallback_day = (named_days[-1] + 1) if named_days else 1
    photo_bytes_by_artifact: dict[str, bytes] = {}
    if photo_sightings:
        try:
            from app.adapters.media import get_media_storage  # noqa: PLC0415 - lazy import

            media_storage = get_media_storage()
            for sighting in photo_sightings:
                try:
                    data, _content_type = await media_storage.get(
                        case.id, sighting.photo.artifact_id
                    )
                    photo_bytes_by_artifact[sighting.photo.artifact_id] = data
                except Exception:  # noqa: BLE001 - a missing photo just skips the thumbnail
                    logger.warning(
                        "Failed to fetch sighting photo %s for case %s memoir map",
                        sighting.photo.artifact_id,
                        case.id,
                        exc_info=True,
                    )
        except Exception:  # noqa: BLE001 - media storage misconfigured: skip thumbnails, not the map
            logger.warning("Failed to load media storage for memoir map photos", exc_info=True)

    for sighting in photo_sightings:
        if travel_date is not None:
            wp_day = sighting_days.get(sighting.id, next_fallback_day)
        else:
            wp_day = next_fallback_day
            next_fallback_day += 1
        waypoints.append(
            Waypoint(
                lat=float(sighting.lat),
                lng=float(sighting.lng),
                label=getattr(sighting, "location", None) or getattr(sighting, "provenance", None) or "",
                day=wp_day,
                photo_bytes=photo_bytes_by_artifact.get(sighting.photo.artifact_id),
                route_eligible=False,
            )
        )

    # ---- Catalogue POI waypoints -------------------------------------------
    # Published view-points, ranger posts, waterholes and other operator-
    # curated POIs that fall within the trip's parks and date window become
    # additional markers on the static route map. Sensitive entries stay
    # hidden (the memoir PDF is a permanent keepsake). This mirrors the
    # client-facing projection in `_published_catalogue_pois()` but scoped
    # to the trip's actual parks rather than all company POIs.
    try:
        from app.catalog_models import CatalogEventORM, CatalogPoiORM, ParkORM  # noqa: PLC0415

        company_id = case.company_id or get_settings().DEFAULT_COMPANY_ID
        # Determine which parks this trip visited (by name → id lookup).
        trip_park_names: set[str] = set()
        if case.booking:
            travel_date = case.preferences.travel_date if case.preferences else None
            for day in booking_days(case.booking, travel_date):
                if day.location:
                    trip_park_names.add(day.location)
        if not trip_park_names:
            return waypoints

        parks = (await session.execute(
            select(ParkORM).where(
                ParkORM.company_id == company_id,
                ParkORM.name.in_(trip_park_names),
            )
        )).scalars().all()
        park_ids = {p.id for p in parks}

        trip_start = travel_date
        trip_end = None
        if travel_date:
            duration = case.booking.duration_days if case.booking is not None else None
            if duration:
                from datetime import timedelta  # noqa: PLC0415

                trip_end = travel_date + timedelta(days=max(duration - 1, 0))

        for entity_type, cls in (("poi", CatalogPoiORM), ("event", CatalogEventORM)):
            rows = (await session.execute(
                select(cls).where(cls.company_id == company_id, cls.status == "published")
            )).scalars().all()
            for row in rows:
                if row.park_id not in park_ids:
                    continue
                if row.is_sensitive or row.location_precision == "withheld":
                    continue
                location = row.location or {}
                coordinates = location.get("coordinates", [])
                if len(coordinates) != 2:
                    continue
                lat, lng = coordinates[1], coordinates[0]
                if not _valid_waypoint_coordinates(lat, lng):
                    continue
                # Date-window filter for events.
                starts_at = getattr(row, "starts_at", None)
                ends_at = getattr(row, "ends_at", None)
                if starts_at is not None and hasattr(starts_at, "date"):
                    starts_at = starts_at.date()
                if ends_at is not None and hasattr(ends_at, "date"):
                    ends_at = ends_at.date()
                if starts_at and trip_end and starts_at > trip_end:
                    continue
                if ends_at and trip_start and trip_start > ends_at:
                    continue
                waypoints.append(
                    Waypoint(
                        lat=float(lat), lng=float(lng), label=row.name or "", kind="poi", route_eligible=False
                    )
                )
    except Exception:
        logger.warning("Failed to add catalogue POI waypoints for case %s", case.id, exc_info=True)

    return waypoints


async def _build_gallery_media_data_uris(
    case: SafariCase, sightings: list, session: "AsyncSession"
) -> list[dict[str, str]]:
    """Embed selected gallery/story assets, not merely each legacy primary photo."""
    media_ids = {
        media_id
        for sighting in sightings
        for media_id in [*(getattr(sighting, "gallery_media_ids", []) or []), *(getattr(sighting, "story_media_ids", []) or [])]
    }
    if not media_ids:
        return []
    rows = (await session.execute(
        select(MediaAssetORM).where(
            MediaAssetORM.id.in_(media_ids),
            MediaAssetORM.case_id == case.id,
            MediaAssetORM.entity_type == "sighting",
        )
    )).scalars().all()
    try:
        from app.adapters.media import get_media_storage  # noqa: PLC0415

        storage = get_media_storage()
        result: list[dict[str, str]] = []
        for row in rows:
            try:
                data, content_type = await storage.get(case.id, row.id)
                result.append({
                    "data_uri": f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}",
                    "alt_text": row.alt_text or "Safari gallery photo",
                })
            except Exception:  # noqa: BLE001
                logger.warning("Failed to fetch gallery media %s for memoir", row.id)
        return result
    except Exception:  # noqa: BLE001
        logger.warning("Failed to load gallery media for memoir %s", case.id)
        return []


async def _build_campfire_media_data_uris(case: SafariCase, events: list) -> list[dict[str, str]]:
    """Fetch verified campfire media references for the regenerated memoir."""
    references = [event.payload for event in events if event.kind == "campfire_media_uploaded"]
    if not references:
        return []
    try:
        from app.adapters.media import get_media_storage  # noqa: PLC0415

        storage = get_media_storage()
        result: list[dict[str, str]] = []
        for reference in references:
            artifact_id = reference.get("artifact_id")
            if not isinstance(artifact_id, str):
                continue
            try:
                data, content_type = await storage.get(case.id, artifact_id)
                result.append({
                    "data_uri": f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}",
                    "filename": str(reference.get("filename") or "Campfire memory"),
                })
            except Exception:  # noqa: BLE001 - one missing attachment must not block a memoir
                logger.warning("Failed to fetch campfire media %s for case %s", artifact_id, case.id)
        return result
    except Exception:  # noqa: BLE001
        logger.warning("Failed to load campfire media storage for case %s", case.id)
        return []


async def _build_photo_data_uris(case: SafariCase, sightings: list) -> dict[str, str]:
    """Fetch every sighting photo and return ``{artifact_id: data_uri}``.

    Used by the photo-grid (``.photo-tile``) and day-by-day carousel
    (``.carousel-thumb``) sections so they can render the real uploaded photo
    instead of always falling back to the ``repeating-linear-gradient``
    placeholder stripe -- mirrors the fetch-and-base64-embed pattern already
    proven for the route-map photo waypoints above (``_build_route_waypoints``'
    ``photo_bytes_by_artifact``), but covers *every* photo sighting rather
    than only the subset that also has a GPS fix (the map only plots
    GPS-located photos; the grid/carousel show all of them).

    Best-effort: a missing photo, unavailable media storage, or a single
    fetch failure never raises -- the sighting's artifact_id is simply
    absent from the returned dict, and the template's existing gradient
    fallback (unconditional ``{% if %}`` guard) takes over for that tile.
    """
    photo_sightings = [s for s in sightings if getattr(s, "photo", None) is not None]
    if not photo_sightings:
        return {}

    data_uris: dict[str, str] = {}
    try:
        from app.adapters.media import get_media_storage  # noqa: PLC0415 - lazy import

        media_storage = get_media_storage()
        for sighting in photo_sightings:
            artifact_id = sighting.photo.artifact_id
            if artifact_id in data_uris:
                continue
            try:
                data, content_type = await media_storage.get(case.id, artifact_id)
                encoded = base64.b64encode(data).decode("ascii")
                data_uris[artifact_id] = f"data:{content_type};base64,{encoded}"
            except Exception:  # noqa: BLE001 - a missing photo just skips that tile
                logger.warning(
                    "Failed to fetch sighting photo %s for case %s memoir grid/carousel",
                    artifact_id,
                    case.id,
                    exc_info=True,
                )
    except Exception:  # noqa: BLE001 - media storage misconfigured: skip photos, not the memoir
        logger.warning("Failed to load media storage for memoir photo tiles", exc_info=True)

    return data_uris


async def _build_cover_image_data_uri(
    case: SafariCase, sightings: list, session: "AsyncSession"
) -> str | None:
    """Choose and embed the memoir cover without relying on a relative URL.

    A valid selected registry asset wins. Otherwise the earliest photographed
    sighting is tried in chronological order. Every fetch is best-effort so a
    storage miss preserves the opaque CSS fallback instead of blocking memoir
    generation.
    """
    artifact_ids: list[str] = []
    if case.memoir_cover_media_id:
        selected = await session.scalar(
            select(MediaAssetORM.id).where(
                MediaAssetORM.id == case.memoir_cover_media_id,
                MediaAssetORM.case_id == case.id,
                MediaAssetORM.entity_type == "sighting",
                MediaAssetORM.is_active.is_(True),
            )
        )
        if selected:
            artifact_ids.append(selected)
    for sighting in sorted(sightings, key=lambda item: (item.captured_at, item.id)):
        photo = getattr(sighting, "photo", None)
        if photo is not None and photo.artifact_id not in artifact_ids:
            artifact_ids.append(photo.artifact_id)
    if not artifact_ids:
        return None
    try:
        from app.adapters.media import get_media_storage  # noqa: PLC0415

        media_storage = get_media_storage()
        for artifact_id in artifact_ids:
            try:
                data, content_type = await media_storage.get(case.id, artifact_id)
                return f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}"
            except Exception:  # noqa: BLE001 - try the next chronological photo
                logger.warning(
                    "Failed to fetch memoir cover candidate %s for case %s",
                    artifact_id,
                    case.id,
                    exc_info=True,
                )
    except Exception:  # noqa: BLE001 - retain fallback when media storage is unavailable
        logger.warning("Failed to load media storage for memoir cover", exc_info=True)
    return None


def _format_trip_dates(case: SafariCase) -> str:
    """Render a human-readable trip date range string for the cover page."""
    travel = case.preferences.travel_date if case.preferences else None
    ended = case.trip_ended_at
    fmt = "%d %B %Y"
    if travel and ended:
        return f"{travel.strftime(fmt)} — {ended.strftime(fmt)}"
    if travel:
        return travel.strftime(fmt)
    return ""


def _fallback_html_to_pdf(html_content: str) -> bytes:
    """Pure-Python valid PDF 1.4 fallback when WeasyPrint native libs are unavailable."""
    import re
    import textwrap
    from html import unescape

    cleaned = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_content or "")
    cleaned = re.sub(r"(?i)<(br|p|div|li|h[1-6]|tr)[^>]*>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = unescape(cleaned)

    raw_lines: list[str] = []
    for line in cleaned.splitlines():
        compact = " ".join(line.split())
        if compact:
            raw_lines.extend(textwrap.wrap(compact, width=84) or [""])
    if not raw_lines:
        raw_lines = ["Big Ten Safaris — Safari Memoir"]

    def _pdf_escape(text: str) -> str:
        ascii_text = text.encode("latin-1", errors="replace").decode("latin-1")
        return ascii_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    lines_per_page = 44
    pages = [raw_lines[i : i + lines_per_page] for i in range(0, len(raw_lines), lines_per_page)]
    objects: list[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font (placeholders appended first)
    objects.append(b"")  # idx 0 -> obj 1
    objects.append(b"")  # idx 1 -> obj 2
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")  # obj 3

    page_obj_nums: list[int] = []
    for page_idx, page_lines in enumerate(pages):
        stream_parts = ["BT", "/F1 10 Tf", "50 760 Td", "15 TL"]
        for line_idx, line in enumerate(page_lines):
            esc = _pdf_escape(line)
            if line_idx == 0:
                stream_parts.append(f"({esc}) Tj")
            else:
                stream_parts.append(f"T* ({esc}) Tj")
        stream_parts.append("ET")
        stream_bytes = "\n".join(stream_parts).encode("latin-1")
        content_obj_num = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        page_obj_num = len(objects) + 1
        page_obj_nums.append(page_obj_num)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>".encode("latin-1")
        )

    kids = " ".join(f"{num} 0 R" for num in page_obj_nums)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>".encode("latin-1")

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("latin-1"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(buf)


def memoir_html_to_pdf(html_content: str, base_url: str | None = None) -> bytes:
    """Convert already-rendered memoir HTML to PDF without filesystem reads.

    If base_url is omitted, defaults to PUBLIC_BASE_URL so relative image
    references like /api/admin/media/... resolve cleanly. Falls back cleanly
    to a pure-Python valid PDF 1.4 renderer when WeasyPrint native libs are
    missing in minimal container runtimes.
    """
    if sys.platform == "darwin":
        _paths = ["/opt/homebrew/lib", "/usr/local/lib"]
        _cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        _p_list = _cur.split(":") if _cur else []
        for _p in _paths:
            if os.path.isdir(_p) and _p not in _p_list:
                _p_list.append(_p)
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(_p_list)

    try:
        import weasyprint  # noqa: PLC0415 - lazy import keeps module import light
        from app.settings import get_settings  # noqa: PLC0415
        from app.tools.proposal_generator import make_local_weasyprint_fetcher  # noqa: PLC0415

        resolved_base = base_url or get_settings().PUBLIC_BASE_URL or "http://127.0.0.1:8000"
        return weasyprint.HTML(
            string=html_content,
            base_url=resolved_base,
            url_fetcher=make_local_weasyprint_fetcher(),
        ).write_pdf()
    except Exception:
        logger.warning("WeasyPrint memoir PDF render unavailable; using pure-Python PDF fallback", exc_info=True)
        return _fallback_html_to_pdf(html_content)


__all__ = [
    "_build_cover_image_data_uri",
    "_build_route_waypoints",
    "generate_memoir",
    "memoir_html_to_pdf",
]
