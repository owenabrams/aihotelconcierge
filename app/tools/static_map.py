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
"""Static route-map rendering for the post-trip memoir (design plan Phase 1).

The memoir is rendered server-side via Jinja2 -> WeasyPrint with no
JS/browser available at render time, so any Polarsteps-style route map has
to be a pre-rendered raster image, not an interactive Leaflet widget. Two
approaches were considered (see
``/memory/testing/bigtenonboarding/map-and-memoir-design-plan.md`` Phase 1):
a keyed static-maps HTTP API, or a keyless composite of public OpenStreetMap
raster tiles + drawn overlays. No usable Google Static Maps key exists in
this environment (``GOOGLE_MAPS_API_KEY`` is unset; the Static Maps API is
billed/keyed separately from the Maps Grounding capability
``app/tools/maps_tools.py`` already uses, and the available
``GOOGLE_APPLICATION_CREDENTIALS`` service account cannot authenticate to
it), so this module takes the keyless path: fetch OSM tiles (the same public
tile server ``TravelMap.tsx`` already uses client-side,
``https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png``, no API key required
for low-volume use) and composite waypoint markers, a connecting route line,
and numbered circular photo thumbnails onto them with Pillow.

Design mirrors ``app/trail.py``: a pure, unit-testable core (tile math,
compositing) plus a thin async I/O layer (``render_route_map``) so tests
never need live network access — they inject a fake tile-fetcher.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Awaitable, Callable, Sequence

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# Public OSM tile server — no API key required for low-volume, clearly
# identified (User-Agent) requests. Matches TravelMap.tsx's client-side tile
# layer (frontend/client-portal/src/components/TravelMap.tsx line ~232).
_TILE_URL_TEMPLATE = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
_MAPBOX_TILE_URL_TEMPLATE = (
    "https://api.mapbox.com/styles/v1/mapbox/outdoors-v12/tiles/256/{z}/{x}/{y}@2x"
)
_TILE_SIZE = 256
_USER_AGENT = "bigtenonboarding-memoir-map/1.0 (+https://github.com/owenabrams2002/bigtenonboarding)"
_TILE_FETCH_TIMEOUT_SECONDS = 5.0
_TILE_CACHE_TTL_SECONDS = 10 * 60
_TILE_CACHE_MAX_ENTRIES = 256

# The small process-local cache avoids repeatedly billing/fetching identical
# tiles while a memoir is generated or retried. It stores rendered map imagery
# only, never a case id, waypoint, or access token.
_tile_cache: OrderedDict[str, tuple[float, bytes]] = OrderedDict()

_DEJAVU_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
_DEJAVU_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

# Wanderlust design tokens (mirrors app/templates/memoir.html.j2 :root vars),
# duplicated here since Pillow draws pixels, not CSS.
_COLOR_PURPLE = (74, 35, 90)
_COLOR_TERRACOTTA = (194, 101, 61)
_COLOR_GOLD = (192, 138, 45)
_COLOR_CREAM = (251, 247, 240)
_COLOR_WHITE = (255, 255, 255)


@dataclass
class Waypoint:
    """One stop on the memoir route map.

    ``lat``/``lng`` are required; ``label`` is the short place name shown in
    the caption/carousel. ``day`` is the 1-based day-of-trip number (for the
    numbered waypoint marker); ``photo_bytes`` is the optional decoded image
    used to render a circular thumbnail instead of a plain numbered dot.
    """

    lat: float
    lng: float
    label: str = ""
    day: int | None = None
    photo_bytes: bytes | None = None
    kind: str = "waypoint"  # "waypoint" | "poi" — POIs get a smaller gold marker
    route_eligible: bool = True  # planned stop only; never road-snap observed positions


@dataclass
class RouteMapResult:
    """Output of a route-map render: PNG bytes plus a ready-to-embed data URI."""

    png_bytes: bytes
    width: int
    height: int
    attribution: str = "© OpenStreetMap contributors"

    @property
    def data_uri(self) -> str:
        encoded = base64.b64encode(self.png_bytes).decode("ascii")
        return f"data:image/png;base64,{encoded}"


TileFetcher = Callable[[int, int, int], Awaitable[bytes | None]]
"""``(zoom, x, y) -> PNG bytes or None`` (None on fetch failure — the tile
slot is then left as a flat cream fill rather than failing the whole map)."""


# ---------------------------------------------------------------------------
# Pure core: tile math + compositing (no I/O, fully unit-testable)
# ---------------------------------------------------------------------------


def _lonlat_to_pixel(lat: float, lng: float, zoom: int) -> tuple[float, float]:
    """Project (lat, lng) to global pixel coordinates at ``zoom`` (Web Mercator)."""
    lat = max(min(lat, 85.05112878), -85.05112878)  # Web Mercator clamp
    n = 2**zoom
    x = (lng + 180.0) / 360.0 * n * _TILE_SIZE
    lat_rad = math.radians(lat)
    y = (
        (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi)
        / 2.0
        * n
        * _TILE_SIZE
    )
    return x, y


def choose_zoom(waypoints: Sequence[Waypoint], canvas_w: int, canvas_h: int) -> int:
    """Pick the highest zoom (most detail) whose bounding box still fits the canvas.

    Falls back to zoom 5 (roughly country-scale) when there are fewer than 2
    waypoints with coordinates, since a bounding box needs at least two
    distinct points to be meaningful.
    """
    pts = [(w.lat, w.lng) for w in waypoints]
    if len(pts) < 2:
        return 6
    for zoom in range(15, 1, -1):
        xs = [_lonlat_to_pixel(lat, lng, zoom)[0] for lat, lng in pts]
        ys = [_lonlat_to_pixel(lat, lng, zoom)[1] for lat, lng in pts]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        # Leave ~18% padding on each axis for markers/margins.
        if span_x <= canvas_w * 0.82 and span_y <= canvas_h * 0.82:
            return zoom
    return 2


def _tiles_needed(
    waypoints: Sequence[Waypoint], zoom: int, canvas_w: int, canvas_h: int
) -> tuple[int, int, int, int, float, float]:
    """Return (min_tile_x, min_tile_y, tiles_x, tiles_y, origin_px_x, origin_px_y).

    ``origin_px_x``/``origin_px_y`` is the global-pixel coordinate of the
    canvas's top-left corner, letting callers convert any (lat, lng) to a
    canvas-local pixel via ``_lonlat_to_pixel(...) - origin``.
    """
    pts = [(w.lat, w.lng) for w in waypoints] or [(0.0, 0.0)]
    xs = [_lonlat_to_pixel(lat, lng, zoom)[0] for lat, lng in pts]
    ys = [_lonlat_to_pixel(lat, lng, zoom)[1] for lat, lng in pts]
    center_x = (min(xs) + max(xs)) / 2.0
    center_y = (min(ys) + max(ys)) / 2.0
    origin_x = center_x - canvas_w / 2.0
    origin_y = center_y - canvas_h / 2.0

    min_tile_x = math.floor(origin_x / _TILE_SIZE)
    min_tile_y = math.floor(origin_y / _TILE_SIZE)
    max_tile_x = math.floor((origin_x + canvas_w) / _TILE_SIZE)
    max_tile_y = math.floor((origin_y + canvas_h) / _TILE_SIZE)
    tiles_x = max_tile_x - min_tile_x + 1
    tiles_y = max_tile_y - min_tile_y + 1
    return min_tile_x, min_tile_y, tiles_x, tiles_y, origin_x, origin_y


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    path = _DEJAVU_BOLD if bold else _DEJAVU_REGULAR
    try:
        return ImageFont.truetype(path, size)
    except OSError:  # pragma: no cover - font missing on an unusual image
        return ImageFont.load_default()


def _catmull_rom_spline(
    control_points: Sequence[tuple[float, float]], num_intermediate: int = 16
) -> list[tuple[float, float]]:
    """Compute a smooth Catmull-Rom spline through 2D points for natural expedition curve tracing."""
    if len(control_points) < 2:
        return list(control_points)
    if len(control_points) == 2:
        p0, p1 = control_points[0], control_points[1]
        return [
            (
                p0[0] + (t / float(num_intermediate)) * (p1[0] - p0[0]),
                p0[1] + (t / float(num_intermediate)) * (p1[1] - p0[1]),
            )
            for t in range(num_intermediate + 1)
        ]

    # Duplicate end points for natural clamped boundary tangents
    pts = [control_points[0]] + list(control_points) + [control_points[-1]]
    curve_points: list[tuple[float, float]] = []

    for i in range(1, len(pts) - 2):
        p0 = pts[i - 1]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2]

        for step in range(num_intermediate):
            t = step / float(num_intermediate)
            t2 = t * t
            t3 = t2 * t

            x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            curve_points.append((x, y))

    curve_points.append(control_points[-1])
    return curve_points


def _draw_route_line(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]]) -> None:
    """Draw a rich Polarsteps-style multi-pass glowing expedition route line."""
    if len(points) < 2:
        return

    # If points are sparse (< 60 points), interpolate with Catmull-Rom spline curves
    smoothed = _catmull_rom_spline(points, num_intermediate=16) if len(points) < 60 else points

    # Layer 1: Radiant translucent glow halo
    draw.line(smoothed, fill=(235, 140, 95), width=12, joint="curve")
    # Layer 2: Deep terracotta expedition track
    draw.line(smoothed, fill=_COLOR_TERRACOTTA, width=7, joint="curve")
    # Layer 3: Brilliant golden cream luminous core
    draw.line(smoothed, fill=_COLOR_CREAM, width=3, joint="curve")


def _draw_route_points(
    draw: ImageDraw.ImageDraw,
    route_points: Sequence[tuple[float, float]] | None,
    waypoint_points: list[tuple[float, float]],
) -> None:
    """Draw a routed geometry when available, otherwise join the waypoints."""
    _draw_route_line(draw, list(route_points) if route_points else waypoint_points)


def _draw_waypoint_marker(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    point: tuple[float, float],
    waypoint: Waypoint,
    radius: int = 26,
) -> None:
    """Draw one numbered circular waypoint marker, or a photo thumbnail if available."""
    x, y = point
    bbox = (x - radius, y - radius, x + radius, y + radius)

    if waypoint.kind == "poi":
        # POI markers are smaller gold circles (matching the client-side
        # catalogue POI pin). No day badge — POIs are not trip-day specific.
        poi_radius = 16
        poi_bbox = (x - poi_radius, y - poi_radius, x + poi_radius, y + poi_radius)
        draw.ellipse(poi_bbox, fill=_COLOR_GOLD, outline=_COLOR_WHITE, width=2)
        # Small white dot in the centre for contrast.
        dot_r = 5
        dot_bbox = (x - dot_r, y - dot_r, x + dot_r, y + dot_r)
        draw.ellipse(dot_bbox, fill=_COLOR_WHITE)
        return  # no photo, no day badge for POI markers

    if waypoint.photo_bytes:
        try:
            thumb = Image.open(io.BytesIO(waypoint.photo_bytes)).convert("RGB")
            side = min(thumb.size)
            left = (thumb.width - side) // 2
            top = (thumb.height - side) // 2
            thumb = thumb.crop((left, top, left + side, top + side))
            thumb = thumb.resize((radius * 2, radius * 2))
            mask = Image.new("L", thumb.size, 0)
            ImageDraw.Draw(mask).ellipse((0, 0, thumb.size[0], thumb.size[1]), fill=255)
            canvas.paste(thumb, (int(x - radius), int(y - radius)), mask)
        except Exception:  # noqa: BLE001 - a broken photo must never break the map
            logger.warning("Failed to composite waypoint photo thumbnail", exc_info=True)
            draw.ellipse(bbox, fill=_COLOR_GOLD, outline=_COLOR_WHITE, width=3)
    else:
        draw.ellipse(bbox, fill=_COLOR_PURPLE, outline=_COLOR_WHITE, width=3)

    # White ring on top so both photo thumbnails and plain dots read clearly.
    draw.ellipse(bbox, outline=_COLOR_WHITE, width=3)

    if waypoint.day is not None:
        badge_r = 11
        badge_bbox = (
            x + radius - badge_r * 0.6,
            y + radius - badge_r * 0.6,
            x + radius + badge_r * 1.4,
            y + radius + badge_r * 1.4,
        )
        draw.ellipse(badge_bbox, fill=_COLOR_TERRACOTTA, outline=_COLOR_WHITE, width=2)
        text = str(waypoint.day)
        font = _font(13)
        tb = draw.textbbox((0, 0), text, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        cx = (badge_bbox[0] + badge_bbox[2]) / 2
        cy = (badge_bbox[1] + badge_bbox[3]) / 2
        draw.text((cx - tw / 2, cy - th / 2 - tb[1]), text, fill=_COLOR_WHITE, font=font)


def render_route_map_sync(
    waypoints: Sequence[Waypoint],
    tiles: dict[tuple[int, int], bytes | None],
    zoom: int,
    canvas_w: int = 1000,
    canvas_h: int = 620,
    route_geometry: Sequence[tuple[float, float]] | None = None,
) -> RouteMapResult:
    """Pure compositor: given already-fetched tile bytes, draw the full map.

    ``tiles`` maps ``(tile_x, tile_y)`` -> PNG bytes (or ``None`` for a tile
    that failed to fetch, rendered as a flat cream fill). No network I/O
    happens here, so this function is directly unit-testable.
    """
    canvas = Image.new("RGB", (canvas_w, canvas_h), _COLOR_CREAM)

    min_tile_x, min_tile_y, tiles_x, tiles_y, origin_x, origin_y = _tiles_needed(
        waypoints, zoom, canvas_w, canvas_h
    )

    for dx in range(tiles_x):
        for dy in range(tiles_y):
            tile_x = min_tile_x + dx
            tile_y = min_tile_y + dy
            tile_bytes = tiles.get((tile_x, tile_y))
            paste_x = int(tile_x * _TILE_SIZE - origin_x)
            paste_y = int(tile_y * _TILE_SIZE - origin_y)
            if tile_bytes:
                try:
                    tile_img = Image.open(io.BytesIO(tile_bytes)).convert("RGB")
                    canvas.paste(tile_img, (paste_x, paste_y))
                    continue
                except Exception:  # noqa: BLE001 - corrupt tile bytes fall through to fill
                    logger.warning("Failed to decode OSM tile, using flat fill", exc_info=True)
            draw_fill = ImageDraw.Draw(canvas)
            draw_fill.rectangle(
                (paste_x, paste_y, paste_x + _TILE_SIZE, paste_y + _TILE_SIZE),
                fill=(230, 222, 205),
            )

    draw = ImageDraw.Draw(canvas)

    def _canvas_point(wp: Waypoint) -> tuple[float, float]:
        gx, gy = _lonlat_to_pixel(wp.lat, wp.lng, zoom)
        return gx - origin_x, gy - origin_y

    canvas_points = [_canvas_point(wp) for wp in waypoints]
    routed_canvas_points = (
        [
            (
                _lonlat_to_pixel(lat, lng, zoom)[0] - origin_x,
                _lonlat_to_pixel(lat, lng, zoom)[1] - origin_y,
            )
            for lat, lng in route_geometry
        ]
        if route_geometry
        else None
    )
    line_canvas_points = [
        pt for wp, pt in zip(waypoints, canvas_points) if wp.route_eligible
    ]
    if len(line_canvas_points) < 2:
        line_canvas_points = canvas_points
    _draw_route_points(draw, routed_canvas_points, line_canvas_points)
    dense_trail = len(line_canvas_points) > 20
    for wp, pt in zip(waypoints, canvas_points):
        if dense_trail and wp.route_eligible and wp.day is None and not wp.photo_bytes and wp.kind == "waypoint":
            continue
        _draw_waypoint_marker(canvas, draw, pt, wp)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return RouteMapResult(png_bytes=buf.getvalue(), width=canvas_w, height=canvas_h)


# ---------------------------------------------------------------------------
# Thin async I/O layer
# ---------------------------------------------------------------------------


def _cached_bytes(cache_key: str) -> bytes | None:
    entry = _tile_cache.get(cache_key)
    if entry is None:
        return None
    expires_at, content = entry
    if expires_at <= time.monotonic():
        _tile_cache.pop(cache_key, None)
        return None
    _tile_cache.move_to_end(cache_key)
    return content


def _cache_bytes(cache_key: str, content: bytes) -> bytes:
    _tile_cache[cache_key] = (time.monotonic() + _TILE_CACHE_TTL_SECONDS, content)
    _tile_cache.move_to_end(cache_key)
    while len(_tile_cache) > _TILE_CACHE_MAX_ENTRIES:
        _tile_cache.popitem(last=False)
    return content


async def _fetch_tile(url: str, cache_key: str) -> bytes | None:
    """Fetch and cache a public raster tile without logging token-bearing URLs."""
    cached = _cached_bytes(cache_key)
    if cached is not None:
        return cached
    import httpx  # noqa: PLC0415 - keep this module importable without network deps at import time

    try:
        async with httpx.AsyncClient(
            timeout=_TILE_FETCH_TIMEOUT_SECONDS, headers={"User-Agent": _USER_AGENT}
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            return _cache_bytes(cache_key, response.content)
    except Exception:  # noqa: BLE001 - a missing tile must never break a memoir
        return None


async def _default_tile_fetcher(zoom: int, x: int, y: int) -> bytes | None:
    """Fetch one OSM tile over HTTPS. Returns ``None`` on any failure."""
    return await _fetch_tile(
        _TILE_URL_TEMPLATE.format(z=zoom, x=x, y=y), f"osm:{zoom}:{x}:{y}"
    )


async def _mapbox_tile_fetcher(access_token: str, zoom: int, x: int, y: int) -> bytes | None:
    """Fetch a server-side Mapbox tile; the token is never returned or logged."""
    url = _MAPBOX_TILE_URL_TEMPLATE.format(z=zoom, x=x, y=y)
    return await _fetch_tile(f"{url}?access_token={access_token}", f"mapbox:{zoom}:{x}:{y}")


async def _mapbox_directions_geometry(
    waypoints: Sequence[Waypoint], access_token: str
) -> list[tuple[float, float]] | None:
    """Return Mapbox driving geometry, bounded and optional for a memoir trail."""
    # Only planned itinerary stops are eligible for road routing. Recorded
    # GPS and photo points are authoritative observations, not directions
    # waypoints, and must remain on their own straight recorded trail.
    route_stops = [wp for wp in waypoints if wp.route_eligible and wp.kind == "waypoint"][:25]
    if len(route_stops) < 2:
        return None
    coordinates = ";".join(f"{wp.lng:.6f},{wp.lat:.6f}" for wp in route_stops)
    # Hash the coordinate list: cache keys must not retain case-specific route
    # locations after the short TTL.
    cache_key = f"directions:{hashlib.sha256(coordinates.encode()).hexdigest()}"
    cached = _cached_bytes(cache_key)
    if cached is not None:
        try:
            import json  # noqa: PLC0415

            return [tuple(point) for point in json.loads(cached)]
        except Exception:  # noqa: BLE001 - discard malformed cache entry
            _tile_cache.pop(cache_key, None)

    import httpx  # noqa: PLC0415 - keep this module importable without network deps at import time

    url = f"https://api.mapbox.com/directions/v5/mapbox/driving/{coordinates}"
    try:
        async with httpx.AsyncClient(timeout=_TILE_FETCH_TIMEOUT_SECONDS) as client:
            response = await client.get(
                url,
                params={"access_token": access_token, "geometries": "geojson", "overview": "full"},
            )
            response.raise_for_status()
        coordinates_json = response.json().get("routes", [{}])[0].get("geometry", {}).get("coordinates", [])
        geometry = [
            (float(lng_lat[1]), float(lng_lat[0]))
            for lng_lat in coordinates_json
            if isinstance(lng_lat, list) and len(lng_lat) >= 2
        ]
        if len(geometry) < 2:
            return None
        import json  # noqa: PLC0415

        _cache_bytes(cache_key, json.dumps(geometry).encode("utf-8"))
        return geometry
    except Exception:  # noqa: BLE001 - fall back to a straight line without exposing credentials
        logger.info("Mapbox Directions unavailable; using straight memoir route line")
        return None


async def render_route_map(
    waypoints: Sequence[Waypoint],
    canvas_w: int = 1000,
    canvas_h: int = 620,
    tile_fetcher: TileFetcher | None = None,
    mapbox_access_token: str | None = None,
    directions_fetcher: Callable[[Sequence[Waypoint], str], Awaitable[list[tuple[float, float]] | None]] | None = None,
) -> RouteMapResult | None:
    """Render a Polarsteps-style route map for ``waypoints``.

    Fetches the OSM tiles covering the waypoints' bounding box (via
    ``tile_fetcher``, defaulting to a real HTTPS fetch — inject a fake in
    tests to avoid live network access) and composites markers/route line
    with Pillow. Returns ``None`` when there are no usable waypoints (fewer
    than 1 with both lat and lng set) — the caller should omit the map
    section entirely rather than render an empty canvas.
    """
    usable = [wp for wp in waypoints if wp.lat is not None and wp.lng is not None]
    if not usable:
        return None

    mapbox_tiles_used = False
    if tile_fetcher is not None:
        fetcher = tile_fetcher
    elif mapbox_access_token:
        async def fetcher(zoom: int, x: int, y: int) -> bytes | None:
            nonlocal mapbox_tiles_used
            # A token can be revoked or Mapbox can be transiently unavailable.
            # Fall back tile-by-tile to the established OSM renderer rather
            # than leaving a memoir map partially blank.
            mapbox_tile = await _mapbox_tile_fetcher(mapbox_access_token, zoom, x, y)
            if mapbox_tile is not None:
                mapbox_tiles_used = True
                return mapbox_tile
            return await _default_tile_fetcher(zoom, x, y)
    else:
        fetcher = _default_tile_fetcher

    route_geometry: list[tuple[float, float]] | None = None
    if mapbox_access_token and len(usable) >= 2:
        route_geometry = await (directions_fetcher or _mapbox_directions_geometry)(
            usable, mapbox_access_token
        )

    zoom = choose_zoom(usable, canvas_w, canvas_h)
    min_tile_x, min_tile_y, tiles_x, tiles_y, _, _ = _tiles_needed(usable, zoom, canvas_w, canvas_h)

    tiles: dict[tuple[int, int], bytes | None] = {}
    n = 2**zoom
    for dx in range(tiles_x):
        for dy in range(tiles_y):
            tile_x = (min_tile_x + dx) % n
            tile_y = min_tile_y + dy
            if tile_y < 0 or tile_y >= n:
                tiles[(min_tile_x + dx, tile_y)] = None
                continue
            tiles[(min_tile_x + dx, tile_y)] = await fetcher(zoom, tile_x, tile_y)

    result = render_route_map_sync(
        usable, tiles, zoom, canvas_w, canvas_h, route_geometry=route_geometry
    )
    if mapbox_tiles_used:
        result.attribution = "© Mapbox © OpenStreetMap contributors"
    return result


__all__ = [
    "RouteMapResult",
    "TileFetcher",
    "Waypoint",
    "choose_zoom",
    "render_route_map",
    "render_route_map_sync",
]
