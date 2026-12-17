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
"""Universal DEM Elevation Sampling, WGS84 Safeguards, and Terrain Flight Profiling.

Turns any sequence of WGS84 coordinates (anywhere on Earth — mountains, canyons,
river corridors, savannahs, or lakes) into a calibrated `TerrainProfile` so 3D
overview framing, beat flyovers, and Trail Cruise automatically adapt altitude,
speed, and camera pitch for both existing showcase trips and 100+ concurrent
guest-created journeys without manual tuning.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

EARTH_RADIUS_M = 6_371_000.0
_RIVER_KEYWORDS = (
    "river",
    "nile",
    "raft",
    "rafting",
    "kayak",
    "rapids",
    "falls",
    "waterfall",
    "gorge",
    "canyon",
    "channel",
    "bujagali",
    "itanda",
    "trishuli",
    "kazinga",
)

# Shared process-wide elevation cell cache (~110m grid) so concurrent users reuse
# previously sampled DEM elevations instead of repeating external Elevation API calls.
_ELEVATION_CACHE: dict[tuple[float, float], float] = {}
_MAX_CACHE_ENTRIES = 20_000


TerrainArchetype = Literal["alpine", "river_gorge", "savannah_plains", "coastal_lake"]


class TerrainProfile(BaseModel):
    archetype: TerrainArchetype
    min_elev_m: float
    max_elev_m: float
    relief_m: float
    p90_slope_deg: float
    corridor_length_m: float
    recommended_overview_agl_m: float
    recommended_beat_agl_m: float
    recommended_cruise_agl_m: float
    recommended_cruise_speed_mps: float
    recommended_pitch_deg: float
    elevation_source: str = "dem_fallback"
    sample_points: list[dict[str, float]] = Field(default_factory=list, max_length=160)
    flight_director: dict[str, Any] | None = None


def validate_wgs84_coord(lat: float, lng: float) -> tuple[float, float]:
    """Validate a WGS84 `(lat, lng)` pair and reject Null Island / invalid floats."""
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError) as exc:
        raise ValueError("Coordinates must be valid numeric degrees.") from exc
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)):
        raise ValueError("Coordinates must be finite numbers.")
    if lat_f < -90.0 or lat_f > 90.0 or lng_f < -180.0 or lng_f > 180.0:
        raise ValueError("Coordinates out of WGS84 range (lat -90..90, lng -180..180).")
    if abs(lat_f) < 0.0001 and abs(lng_f) < 0.0001:
        raise ValueError("Coordinates near Null Island (0, 0) are not allowed; provide real GPS coordinates.")
    return round(lat_f, 6), round(lng_f, 6)


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    d_lat = math.radians(lat2 - lat1)
    d_lng = math.radians(lng2 - lng1)
    r_lat1 = math.radians(lat1)
    r_lat2 = math.radians(lat2)
    a = math.sin(d_lat / 2) ** 2 + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(d_lng / 2) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def estimate_elevation_fallback_m(lat: float, lng: float) -> float:
    """Fast global topographic elevation fallback (meters MSL) when offline."""
    # Nepal Himalayas (Rasuwagadhi / Timure / Syafrubesi / Trishuli)
    if 25.0 <= lat <= 32.0 and 78.0 <= lng <= 90.0:
        if lat >= 28.25:
            return 2650.0
        if lat >= 28.14:
            return 1950.0
        return 1450.0

    # East & Central Africa key zones
    if 28.0 <= lng <= 39.0 and -6.0 <= lat <= 5.0:
        # Rwenzori Mountains (Nyakalengija 1,615m -> Margherita Peak 5,109m)
        if 0.30 <= lat <= 0.45 and 29.80 <= lng <= 30.10:
            if lng <= 29.875:
                return 5020.0
            if lng <= 29.882:
                return 4500.0
            if lng <= 29.900:
                return 3960.0
            if lng <= 29.930:
                return 3500.0
            if lng <= 29.970:
                return 2650.0
            if lng <= 29.995:
                return 2050.0
            return 1620.0

        # Mount Elgon & Sipi Falls (Mbale 1,140m -> Sipi 1,775m -> Wagagai 4,321m)
        if 0.95 <= lat <= 1.50 and 34.10 <= lng <= 34.70:
            if lng >= 34.52 and 1.08 <= lat <= 1.20:
                return 4280.0
            if lng >= 34.47:
                return 3520.0
            if lng >= 34.39:
                return 2100.0
            if lat >= 1.28:
                return 1775.0
            return 1200.0

        # Mount Kilimanjaro (Machame Gate 1,800m -> Uhuru Peak 5,895m)
        if -3.30 <= lat <= -2.90 and 37.10 <= lng <= 37.60:
            dist_summit_km = _haversine_m(lat, lng, -3.0674, 37.3556) / 1000.0
            if dist_summit_km <= 3.0:
                return 5750.0
            if dist_summit_km <= 8.0:
                return 4200.0
            if dist_summit_km <= 14.0:
                return 2950.0
            return 1820.0

        # Jinja / Upper Victoria Nile Gorge
        if 0.35 <= lat <= 0.85 and 32.85 <= lng <= 33.40:
            return 1135.0

        # Bwindi Impenetrable Forest
        if -1.30 <= lat <= -0.85 and 29.50 <= lng <= 29.90:
            return 2180.0

        # Queen Elizabeth / Kazinga Channel
        if -0.35 <= lat <= 0.05 and 29.80 <= lng <= 30.20:
            return 940.0

        # Ngorongoro Conservation Area / Crater Rim & Floor
        if -3.35 <= lat <= -2.95 and 35.25 <= lng <= 35.75:
            return 2150.0

        # Serengeti / Mara Corridor
        if -2.80 <= lat <= -1.30 and 34.50 <= lng <= 35.30:
            return 1460.0

        # Lake Victoria / Entebbe
        if -0.20 <= lat <= 0.25 and 32.30 <= lng <= 32.70:
            return 1140.0

        return 1200.0

    # Temperate / global mountain fallbacks (European Alps etc.)
    if 45.5 <= lat <= 48.0 and 5.5 <= lng <= 16.5:
        return 1100.0

    return 250.0 if abs(lat) < 60.0 else 100.0


def _evenly_sample(coords: Sequence[tuple[float, float]], limit: int = 80) -> list[tuple[float, float]]:
    if len(coords) <= limit:
        return list(coords)
    step = (len(coords) - 1) / float(limit - 1)
    return [coords[round(i * step)] for i in range(limit)]


async def fetch_dem_elevations(
    coords: Sequence[tuple[float, float]],
    *,
    api_key: str | None = None,
    timeout_s: float = 3.5,
) -> list[float]:
    """Batch-resolve elevations (meters MSL) for `(lat, lng)` coords with caching & fallback."""
    if not coords:
        return []

    results: list[float | None] = [None] * len(coords)
    uncached_indices: list[int] = []
    for idx, (lat, lng) in enumerate(coords):
        key = (round(lat, 3), round(lng, 3))
        if key in _ELEVATION_CACHE:
            results[idx] = _ELEVATION_CACHE[key]
        else:
            uncached_indices.append(idx)

    if uncached_indices and api_key:
        batch_indices = uncached_indices[:96]
        loc_param = "|".join(f"{coords[i][0]:.5f},{coords[i][1]:.5f}" for i in batch_indices)
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.get(
                    "https://maps.googleapis.com/maps/api/elevation/json",
                    params={"locations": loc_param, "key": api_key},
                )
            if resp.status_code == 200:
                data = resp.json()
                api_results = data.get("results") or []
                if len(api_results) == len(batch_indices):
                    for idx, item in zip(batch_indices, api_results, strict=False):
                        elev = item.get("elevation")
                        if isinstance(elev, (int, float)) and math.isfinite(elev):
                            elev_f = round(float(elev), 1)
                            results[idx] = elev_f
                            if len(_ELEVATION_CACHE) < _MAX_CACHE_ENTRIES:
                                _ELEVATION_CACHE[(round(coords[idx][0], 3), round(coords[idx][1], 3))] = elev_f
        except Exception:
            pass

    final: list[float] = []
    for idx, val in enumerate(results):
        if val is not None:
            final.append(val)
            continue
        lat, lng = coords[idx]
        est = estimate_elevation_fallback_m(lat, lng)
        if len(_ELEVATION_CACHE) < _MAX_CACHE_ENTRIES:
            _ELEVATION_CACHE[(round(lat, 3), round(lng, 3))] = est
        final.append(est)
    return final


def compute_terrain_profile(
    coords: Sequence[tuple[float, float]],
    *,
    known_elevations: Sequence[float | None] | None = None,
    title: str = "",
    tags: Sequence[str] = (),
    elevation_source: str = "dem_fallback",
) -> TerrainProfile:
    """Derive a calibrated `TerrainProfile` from route coordinates, elevations & context."""
    valid_pts: list[tuple[float, float, float]] = []
    for idx, (lat, lng) in enumerate(coords):
        if not (math.isfinite(lat) and math.isfinite(lng)):
            continue
        if abs(lat) > 90.0 or abs(lng) > 180.0 or (abs(lat) < 0.0001 and abs(lng) < 0.0001):
            continue
        known = known_elevations[idx] if known_elevations and idx < len(known_elevations) else None
        elev = (
            float(known)
            if known is not None and math.isfinite(known)
            else estimate_elevation_fallback_m(lat, lng)
        )
        valid_pts.append((float(lat), float(lng), elev))

    if not valid_pts:
        return TerrainProfile(
            archetype="savannah_plains",
            min_elev_m=1200.0,
            max_elev_m=1200.0,
            relief_m=0.0,
            p90_slope_deg=0.0,
            corridor_length_m=0.0,
            recommended_overview_agl_m=4200.0,
            recommended_beat_agl_m=1100.0,
            recommended_cruise_agl_m=300.0,
            recommended_cruise_speed_mps=72.0,
            recommended_pitch_deg=-24.0,
            elevation_source=elevation_source,
            sample_points=[],
        )

    lats = [p[0] for p in valid_pts]
    lngs = [p[1] for p in valid_pts]
    elevs = [p[2] for p in valid_pts]

    min_elev_m = round(min(elevs), 1)
    max_elev_m = round(max(elevs), 1)
    relief_m = round(max(0.0, max_elev_m - min_elev_m), 1)

    corridor_length_m = 0.0
    slopes: list[float] = []
    for p1, p2 in zip(valid_pts, valid_pts[1:], strict=False):
        seg_m = _haversine_m(p1[0], p1[1], p2[0], p2[1])
        corridor_length_m += seg_m
        if seg_m >= 25.0:
            slope_deg = math.degrees(math.atan2(abs(p2[2] - p1[2]), seg_m))
            slopes.append(slope_deg)

    if slopes:
        slopes.sort()
        p90_idx = min(len(slopes) - 1, int(0.9 * len(slopes)))
        p90_slope_deg = round(slopes[p90_idx], 1)
    else:
        p90_slope_deg = 0.0

    diag_span_m = _haversine_m(min(lats), min(lngs), max(lats), max(lngs)) if len(valid_pts) >= 2 else 5000.0
    hint_blob = f"{title} {' '.join(tags)}".lower()
    is_river_hint = any(tok in hint_blob for tok in _RIVER_KEYWORDS)

    is_mountain_gradient = (
        max_elev_m >= 2800.0
        or (relief_m >= 800.0 and (p90_slope_deg >= 6.0 or corridor_length_m <= 120_000.0))
    )

    if is_mountain_gradient:
        archetype: TerrainArchetype = "alpine"
        overview_agl = max(2400.0, min(5200.0, diag_span_m * 0.42))
        beat_agl = 780.0
        cruise_agl = 280.0
        cruise_speed_mps = max(38.0, min(70.0, corridor_length_m / 260.0 if corridor_length_m > 0 else 48.0))
        pitch_deg = -29.0
    elif is_river_hint or (corridor_length_m <= 55_000.0 and relief_m < 600.0 and diag_span_m <= 45_000.0):
        archetype = "river_gorge"
        overview_agl = max(1600.0, min(3400.0, diag_span_m * 0.34))
        beat_agl = 360.0
        cruise_agl = 180.0
        cruise_speed_mps = max(24.0, min(42.0, corridor_length_m / 300.0 if corridor_length_m > 0 else 30.0))
        pitch_deg = -25.0
    elif max_elev_m <= 120.0 and relief_m <= 150.0:
        archetype = "coastal_lake"
        overview_agl = max(1800.0, min(4200.0, diag_span_m * 0.35))
        beat_agl = 460.0
        cruise_agl = 200.0
        cruise_speed_mps = max(35.0, min(68.0, corridor_length_m / 240.0 if corridor_length_m > 0 else 45.0))
        pitch_deg = -24.0
    else:
        archetype = "savannah_plains"
        overview_agl = max(2800.0, min(7500.0, diag_span_m * 0.32))
        beat_agl = 820.0
        cruise_agl = 290.0
        cruise_speed_mps = max(48.0, min(95.0, corridor_length_m / 260.0 if corridor_length_m > 0 else 72.0))
        pitch_deg = -26.0

    sampled = _evenly_sample(
        [(lat, lng) for lat, lng, _ in valid_pts],
        limit=120,
    )
    elev_by_coord = {(round(lat, 5), round(lng, 5)): elev for lat, lng, elev in valid_pts}
    sample_points = [
        {
            "lat": round(lat, 6),
            "lng": round(lng, 6),
            "elev_m": round(elev_by_coord.get((round(lat, 5), round(lng, 5)), estimate_elevation_fallback_m(lat, lng)), 1),
        }
        for lat, lng in sampled
    ]

    return TerrainProfile(
        archetype=archetype,
        min_elev_m=min_elev_m,
        max_elev_m=max_elev_m,
        relief_m=relief_m,
        p90_slope_deg=p90_slope_deg,
        corridor_length_m=round(corridor_length_m, 1),
        recommended_overview_agl_m=round(overview_agl, 1),
        recommended_beat_agl_m=round(beat_agl, 1),
        recommended_cruise_agl_m=round(cruise_agl, 1),
        recommended_cruise_speed_mps=round(cruise_speed_mps, 1),
        recommended_pitch_deg=round(pitch_deg, 1),
        elevation_source=elevation_source,
        sample_points=sample_points,
    )


__all__ = [
    "TerrainArchetype",
    "TerrainProfile",
    "compute_terrain_profile",
    "estimate_elevation_fallback_m",
    "fetch_dem_elevations",
    "validate_wgs84_coord",
]
