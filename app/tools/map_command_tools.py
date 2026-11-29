"""Privacy-safe map tools backed exclusively by published curated catalogue data."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.catalog_models import CatalogEventORM, CatalogPoiORM
from app.db import CaseRepository, get_session_factory
from app.map_commands import (
    FlyToPoiPayload,
    MapCommand,
    TrackTrailPayload,
    WildlifeObservation,
    WildlifePayload,
    approximate_location,
)
from app.settings import get_settings
from app.state_schema import SafariJourneyStep
from app.tools._internal_client import case_id_from_context


class ShowWildlifeLocationInput(BaseModel):
    species_slug: str | None = Field(default=None, max_length=80)
    poi_id: str | None = Field(default=None, max_length=64)


class FlyToPoiInput(BaseModel):
    poi_id: str = Field(min_length=1, max_length=64)


class ListCuratedPoisInput(BaseModel):
    query: str | None = Field(default=None, max_length=120)
    include_events: bool = True


class CuratedPoiSummary(BaseModel):
    id: str
    name: str
    category: str
    kind: str
    description: str | None = None


class ListCuratedPoisOutput(BaseModel):
    pois: list[CuratedPoiSummary]


async def _case_for_context(tool_context):
    case_id = case_id_from_context(tool_context)
    session_factory = get_session_factory()
    async with session_factory() as session:
        case = await CaseRepository(session).get(case_id)
    if case is None:
        raise ValueError("case no longer exists")
    return case


def _company_id(case) -> str:
    """Legacy cases predate tenancy; resolve them to the default tenant."""
    return case.company_id or get_settings().DEFAULT_COMPANY_ID


def _coordinates(row) -> tuple[float, float] | None:
    """Return a curated point only when publication permits a client map use."""
    if row.location_precision == "withheld":
        return None
    location = row.location or {}
    coordinates = location.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) != 2:
        return None
    lng, lat = coordinates
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return None
    return float(lat), float(lng)


def _current_event(row, now: datetime) -> bool:
    starts_at, ends_at = row.starts_at, row.ends_at
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    if ends_at.tzinfo is None:
        ends_at = ends_at.replace(tzinfo=timezone.utc)
    return starts_at <= now <= ends_at


async def _published_curated_entries(
    company_id: str, *, poi_id: str | None = None, include_events: bool = True
) -> list[tuple[str, CatalogPoiORM | CatalogEventORM]]:
    """Fetch the map-safe published projection; never query legacy raw POIs."""
    session_factory = get_session_factory()
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        poi_stmt = select(CatalogPoiORM).where(
            CatalogPoiORM.company_id == company_id,
            CatalogPoiORM.status == "published",
        )
        if poi_id:
            poi_stmt = poi_stmt.where(CatalogPoiORM.id == poi_id)
        results: list[tuple[str, CatalogPoiORM | CatalogEventORM]] = [
            ("poi", row) for row in (await session.execute(poi_stmt)).scalars()
            if _coordinates(row) is not None
        ]
        if include_events:
            event_stmt = select(CatalogEventORM).where(
                CatalogEventORM.company_id == company_id,
                CatalogEventORM.status == "published",
            )
            if poi_id:
                event_stmt = event_stmt.where(CatalogEventORM.id == poi_id)
            results.extend(
                ("event", row) for row in (await session.execute(event_stmt)).scalars()
                if _coordinates(row) is not None and _current_event(row, now)
            )
    return results


async def list_curated_pois(
    input: ListCuratedPoisInput, tool_context
) -> ListCuratedPoisOutput:
    """List searchable published curated places and ids for the map tools.

    Always call this first to resolve a requested place name to a ``poi_id``;
    then pass that id to ``fly_to_poi`` or ``show_wildlife_location``. It never
    exposes coordinates, draft entries, withheld places, or legacy raw POIs.
    """
    case = await _case_for_context(tool_context)
    entries = await _published_curated_entries(
        _company_id(case), include_events=input.include_events
    )
    query = (input.query or "").casefold().strip()
    return ListCuratedPoisOutput(
        pois=[
            CuratedPoiSummary(
                id=row.id,
                name=row.name,
                category=row.category_slug,
                kind=kind,
                description=row.description,
            )
            for kind, row in entries
            if not query
            or query in row.name.casefold()
            or query in row.category_slug.casefold()
            or query in " ".join(row.tags or []).casefold()
        ][:20]
    )


async def show_wildlife_location(input: ShowWildlifeLocationInput, tool_context) -> MapCommand:
    """Show journal and published curated wildlife entries as approximate circles."""
    case = await _case_for_context(tool_context)
    entries = await _published_curated_entries(_company_id(case), poi_id=input.poi_id)
    observations: list[WildlifeObservation] = []
    # The caller's own journal remains an allowed source and is always projected.
    if input.poi_id is None:
        for sighting in case.sightings:
            if sighting.lat is None or sighting.lng is None or not sighting.species_slugs:
                continue
            if input.species_slug and input.species_slug not in sighting.species_slugs:
                continue
            observations.append(WildlifeObservation(
                label=sighting.note or sighting.species_slugs[0].replace("-", " ").title(),
                species_slug=sighting.species_slugs[0],
                location=approximate_location(
                    sighting.lat, sighting.lng, stable_key=sighting.id,
                    location_precision=sighting.location_precision,
                ),
                observed_at=sighting.captured_at.isoformat(), source="your_journal",
            ))
    for _kind, row in entries:
        species = list(getattr(row, "species_slugs", []) or [])
        if not species or (input.species_slug and input.species_slug not in species):
            continue
        coords = _coordinates(row)
        if coords is None:  # defensive: withheld points never reach a command
            continue
        observations.append(WildlifeObservation(
            label=row.name, species_slug=species[0],
            location=approximate_location(
                *coords, stable_key=row.id, safety_radius_m=row.safety_radius_m,
                location_precision=row.location_precision,
            ),
            observed_at=row.published_at.isoformat() if row.published_at else None,
            source="ranger" if row.provenance == "guide" else "operator",
        ))
    if not observations:
        raise ValueError("no published curated wildlife location is available for that request")
    return MapCommand(command="show_wildlife_location", payload=WildlifePayload(observations=observations))


async def fly_to_poi(input: FlyToPoiInput, tool_context) -> MapCommand:
    """Fly to a published curated POI/event using only an approximate location."""
    case = await _case_for_context(tool_context)
    entries = await _published_curated_entries(_company_id(case), poi_id=input.poi_id)
    if not entries:
        raise ValueError("published curated point of interest not found; use list_curated_pois first")
    _kind, row = entries[0]
    coords = _coordinates(row)
    if coords is None:  # makes future query changes fail closed for withheld data
        raise ValueError("point of interest location is withheld")
    return MapCommand(
        command="fly_to_poi",
        payload=FlyToPoiPayload(
            label=row.name,
            location=approximate_location(
                *coords, stable_key=row.id, safety_radius_m=row.safety_radius_m,
                location_precision=row.location_precision,
            ),
        ),
    )


async def track_tourist_trail(tool_context) -> MapCommand:
    """Open only the caller's existing Track mode after IN_TRIP has started."""
    case = await _case_for_context(tool_context)
    if case.current_step != SafariJourneyStep.IN_TRIP:
        raise ValueError("trail playback is available once the trip is in progress")
    return MapCommand(command="track_tourist_trail", payload=TrackTrailPayload())


__all__ = [
    "FlyToPoiInput", "ListCuratedPoisInput", "ListCuratedPoisOutput", "ShowWildlifeLocationInput",
    "fly_to_poi", "list_curated_pois", "show_wildlife_location", "track_tourist_trail",
]
