"""Server-side Mapbox API access with safe unavailable fallbacks.

This module is intentionally the only place that puts ``MAPBOX_ACCESS_TOKEN``
in an upstream URL. Callers return normalized results rather than redirecting
browsers, so the token never appears in a client response or log message.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Sequence
from urllib.parse import quote

import httpx

from app.settings import get_settings

MAPBOX_API_BASE = "https://api.mapbox.com"
DIRECTIONS_CACHE_SECONDS = 300
_MAX_DIRECTIONS_COORDINATES = 25


@dataclass(frozen=True)
class DirectionsResult:
    """A normalized directions response safe to return to a browser."""

    available: bool
    geometry: dict[str, Any] | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    source: str | None = None


_directions_cache: dict[
    tuple[str, tuple[tuple[float, float], ...]], tuple[float, DirectionsResult]
] = {}
_directions_lock = asyncio.Lock()


def _access_token() -> str | None:
    """Return a configured token without ever including it in an error."""
    return get_settings().MAPBOX_ACCESS_TOKEN


def _valid_coordinate(value: Sequence[float]) -> tuple[float, float] | None:
    if len(value) != 2:
        return None
    lng, lat = value
    if not isinstance(lng, (int, float)) or not isinstance(lat, (int, float)):
        return None
    if not (-180 <= float(lng) <= 180 and -90 <= float(lat) <= 90):
        return None
    return float(lng), float(lat)


def validate_directions_coordinates(
    coordinates: Sequence[Sequence[float]],
) -> tuple[tuple[float, float], ...]:
    """Validate Mapbox Directions coordinates in ``[lng, lat]`` order."""
    if not 2 <= len(coordinates) <= _MAX_DIRECTIONS_COORDINATES:
        raise ValueError(f"directions requires 2 to {_MAX_DIRECTIONS_COORDINATES} coordinates")
    parsed = tuple(_valid_coordinate(point) for point in coordinates)
    if any(point is None for point in parsed):
        raise ValueError("coordinates must be valid [longitude, latitude] pairs")
    return tuple(point for point in parsed if point is not None)


async def get_directions(
    coordinates: Sequence[Sequence[float]], *, profile: str = "driving"
) -> DirectionsResult:
    """Get a driving/walking/cycling route, or return unavailable safely.

    The caller should draw its existing straight-line route when ``available``
    is false. Recorded GPS trails must not be passed here: they are already
    authoritative observations and should never be road-snapped.
    """
    if profile not in {"driving", "walking", "cycling"}:
        raise ValueError("profile must be driving, walking, or cycling")
    points = validate_directions_coordinates(coordinates)
    token = _access_token()
    if not token:
        return DirectionsResult(available=False)

    cache_key = (profile, points)
    now = time.monotonic()
    async with _directions_lock:
        cached = _directions_cache.get(cache_key)
        if cached is not None and now - cached[0] < DIRECTIONS_CACHE_SECONDS:
            return cached[1]

    coordinate_path = ";".join(f"{lng:.6f},{lat:.6f}" for lng, lat in points)
    url = f"{MAPBOX_API_BASE}/directions/v5/mapbox/{profile}/{coordinate_path}"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                url,
                params={"access_token": token, "geometries": "geojson", "overview": "full"},
            )
            response.raise_for_status()
            route = response.json().get("routes", [None])[0]
    except (httpx.HTTPError, ValueError, IndexError, TypeError):
        return DirectionsResult(available=False)

    geometry = route.get("geometry") if isinstance(route, dict) else None
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        return DirectionsResult(available=False)
    result = DirectionsResult(
        available=True,
        geometry=geometry,
        distance_m=float(route["distance"]) if route.get("distance") is not None else None,
        duration_s=float(route["duration"]) if route.get("duration") is not None else None,
        source="mapbox",
    )
    async with _directions_lock:
        _directions_cache[cache_key] = (now, result)
    return result


async def geocode(query: str, *, limit: int = 5) -> list[dict[str, Any]] | None:
    """Forward-geocode a place name through Mapbox v6 without caching it.

    Mapbox's temporary geocoding results may not be cached. This intentionally
    returns only a small client-safe projection and never uses it as a POI
    catalogue source; curated records remain the application's POI authority.
    """
    token = _access_token()
    normalized = " ".join(query.split())
    if not token or not normalized:
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{MAPBOX_API_BASE}/search/geocode/v6/forward",
                params={"q": normalized, "limit": max(1, min(limit, 10)), "access_token": token},
            )
            response.raise_for_status()
            features = response.json().get("features", [])
    except (httpx.HTTPError, ValueError, TypeError):
        return None

    projected: list[dict[str, Any]] = []
    for feature in features:
        properties = feature.get("properties") if isinstance(feature, dict) else None
        geometry = feature.get("geometry") if isinstance(feature, dict) else None
        coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
        point = _valid_coordinate(coordinates) if isinstance(coordinates, list) else None
        if point is None:
            continue
        projected.append(
            {
                "name": (properties or {}).get("full_address")
                or (properties or {}).get("name")
                or feature.get("place_name"),
                "longitude": point[0],
                "latitude": point[1],
            }
        )
    return projected


def mapbox_style_url(style_id: str, access_token: str) -> str:
    """Build a server-only style URL. Kept here alongside other token handling."""
    return f"{MAPBOX_API_BASE}/styles/v1/{quote(style_id, safe='/')}?access_token={access_token}"
