"""Offline map-tile manifest math for Phase 6 of the map/memoir rollout plan.

See ``/memory/testing/bigtenonboarding/map-offline-tiles-phase6-design.md``
for the full design. This module is the pure, unit-testable core (bounding
box + tile enumeration + byte-size estimate), mirroring the
``app/tools/static_map.py`` split of "pure tile math" vs. "thin async I/O
layer" -- there is no I/O in this module at all; it never calls Mapbox.
``app/fast_api_app.py``'s ``POST /api/cases/{case_id}/offline-map/prepare``
route is the thin layer that wires this to a live token/settings and the
waypoint-resolution helper in ``app/memoir.py``.

Tile-vendor decision: Mapbox Raster Tiles API (confirmed live and working
against the account's token this round; see design doc §3 "Option A,
confirmed vendor: Mapbox"). The concrete tile endpoint used is the Styles
API raster-tile route, NOT the older "classic" ``mapbox.<tileset>`` v4
tileset-id route -- ``mapbox.satellite-streets-v12`` (v4) 404s ("tileset
does not exist"); the confirmed-working URL shape is::

    https://api.mapbox.com/styles/v1/mapbox/satellite-streets-v12/tiles/256/{z}/{x}/{y}?access_token=...

Token-exposure decision (see also known-issues.md and the settings.py field
docstring): the raw Mapbox token is NEVER handed to the client, not even in
a server-generated per-request URL. Instead ``app/fast_api_app.py`` exposes
a same-origin tile PROXY route, ``GET /api/map-tile/mapbox/{z}/{x}/{y}``,
which reads ``get_settings().MAPBOX_ACCESS_TOKEN`` server-side, fetches the
real Mapbox tile, and streams the bytes back with no token anywhere in the
response. Both the live ``TravelMap.tsx`` base-map style (item 2) and this
module's offline-download manifest (item 3) point at that same proxy path,
never at ``MAPBOX_TILE_URL_TEMPLATE`` directly from a browser -- the
constant below is only ever used server-side, inside the proxy route
itself. This is a stronger guarantee than "short-lived signed URL": a
Mapbox `pk` token has no domain/referrer restriction configured in this
account, so a token embedded in *any* client-visible URL (even one minted
per-request by our backend) would be fully readable via devtools/network
tab and reusable outside our app; proxying the bytes avoids that
entirely, at the cost of our backend paying the egress/compute for every
tile view (acceptable at this app's traffic scale, called out in
known-issues.md for future revisit if usage grows).

Default zoom range and buffer radius (documented here and in
``known-issues.md`` so they can be revisited against real billing data):

- ``DEFAULT_MIN_ZOOM = 8`` / ``DEFAULT_MAX_ZOOM = 12``: z8 is roughly
  country/region scale (enough to see the whole safari route at once); z12
  is roughly town/small-park scale (enough detail to distinguish nearby
  lodges and tracks). z13+ was considered but rejected as a *default* --
  for a bounding box spanning an entire multi-park safari route, the tile
  count at z13+ grows ~4x per level and would make an "approximately N MB"
  download estimate balloon without a corresponding benefit for a
  route-level offline map (this is a route/lodge-location aid, not a
  hiking-trail-detail map). Kept intentionally conservative pending real
  usage data on the account's actual Raster-Tiles-API pricing tier (design
  doc §7 -- this is the one open item that was NOT resolved by the token
  smoke-test, since Mapbox's dashboard tile-request tier isn't
  programmatically inspectable via the public `pk` token alone).
- ``DEFAULT_BUFFER_DEG = 0.15`` (~16.7 km at the equator, less at higher
  latitudes): a modest margin around the waypoints' bounding box so the
  downloaded area includes a bit of the surrounding route, not just exact
  pin locations.
- ``DEFAULT_MAX_TILES = 600``: a hard safety cap. If the requested zoom
  range would produce more than this many tiles for a given bounding box
  (e.g. an unusually spread-out multi-country itinerary), zoom levels are
  dropped from the top (highest/most detailed first) until the count fits,
  so a large-area case degrades to a coarser download rather than an
  unbounded one. The manifest reports which zoom levels were actually
  included (``zoom_levels_used``) so the UI/caller can see when this
  happened.
- ``AVG_TILE_BYTES_ESTIMATE = 25_000`` (25 KB/tile): a rough estimate for
  256x256 JPEG satellite-streets tiles (the confirmed-working style from
  the token smoke test produced tiles in roughly this range at mid zooms;
  actual size varies significantly by terrain/imagery detail). Used only
  to show the client an approximate download size before they confirm --
  never billed or relied on for correctness.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from app.tools.static_map import Waypoint

DEFAULT_MIN_ZOOM = 8
DEFAULT_MAX_ZOOM = 12
DEFAULT_BUFFER_DEG = 0.15
DEFAULT_MAX_TILES = 600
AVG_TILE_BYTES_ESTIMATE = 25_000

# Confirmed-working Mapbox Styles API raster-tile route (see module docstring
# -- the v4 classic "mapbox.satellite-streets-v12" tileset id 404s). Used
# ONLY server-side, inside the `/api/map-tile/mapbox/{z}/{x}/{y}` proxy
# route in app/fast_api_app.py -- never sent to the browser.
MAPBOX_TILE_URL_TEMPLATE = (
    "https://api.mapbox.com/styles/v1/mapbox/satellite-streets-v12/tiles/256/{z}/{x}/{y}"
)
MAPBOX_ATTRIBUTION = (
    '&copy; <a href="https://www.mapbox.com/about/maps/">Mapbox</a> '
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors '
    '<a href="https://www.mapbox.com/map-feedback/">Improve this map</a>'
)

# Same-origin proxy path template -- this is what both TravelMap.tsx's live
# Mapbox layer and the offline-download manifest actually point at. No
# token appears anywhere in this URL.
PROXY_TILE_URL_TEMPLATE = "/api/map-tile/mapbox/{z}/{x}/{y}"


def mapbox_upstream_url(z: int, x: int, y: int, access_token: str) -> str:
    """Build the real upstream Mapbox tile URL, including the token.

    Server-side only -- called exclusively from the
    `/api/map-tile/mapbox/{z}/{x}/{y}` proxy route to fetch the tile bytes
    it then streams back to the client with no token attached.
    """
    return f"{MAPBOX_TILE_URL_TEMPLATE.format(z=z, x=x, y=y)}?access_token={access_token}"


@dataclass
class BoundingBox:
    """A lat/lng bounding box, already expanded by the buffer radius."""

    min_lat: float
    min_lng: float
    max_lat: float
    max_lng: float


@dataclass
class TileManifestEntry:
    """One tile to fetch: coordinates plus the ready-to-use Mapbox URL."""

    z: int
    x: int
    y: int
    url: str


@dataclass
class OfflineMapManifest:
    """Result of building an offline-map download manifest."""

    bbox: BoundingBox
    zoom_levels_requested: list[int]
    zoom_levels_used: list[int]
    tiles: list[TileManifestEntry]
    estimated_bytes: int
    capped: bool
    """True if zoom levels were dropped to stay within ``max_tiles``."""


def compute_bounding_box(
    waypoints: Sequence[Waypoint], buffer_deg: float = DEFAULT_BUFFER_DEG
) -> BoundingBox | None:
    """Compute a buffered lat/lng bounding box covering all usable waypoints.

    Returns ``None`` when there are no waypoints with both lat and lng set
    (mirrors ``render_route_map``'s "no usable waypoints" contract in
    ``app/tools/static_map.py``).
    """
    usable = [wp for wp in waypoints if wp.lat is not None and wp.lng is not None]
    if not usable:
        return None

    lats = [wp.lat for wp in usable]
    lngs = [wp.lng for wp in usable]
    return BoundingBox(
        min_lat=max(min(lats) - buffer_deg, -85.05112878),
        min_lng=min(lngs) - buffer_deg,
        max_lat=min(max(lats) + buffer_deg, 85.05112878),
        max_lng=max(lngs) + buffer_deg,
    )


def _lonlat_to_tile(lat: float, lng: float, zoom: int) -> tuple[int, int]:
    """Standard slippy-map tile-coordinate conversion (Web Mercator)."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    n = 2**zoom
    x = int((lng + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int(
        (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n
    )
    x = max(0, min(n - 1, x))
    y = max(0, min(n - 1, y))
    return x, y


def tiles_for_bbox(bbox: BoundingBox, zoom: int) -> list[tuple[int, int]]:
    """Enumerate all tile (x, y) coordinates covering ``bbox`` at ``zoom``."""
    x_min, y_max = _lonlat_to_tile(bbox.min_lat, bbox.min_lng, zoom)
    x_max, y_min = _lonlat_to_tile(bbox.max_lat, bbox.max_lng, zoom)
    if x_min > x_max:
        x_min, x_max = x_max, x_min
    if y_min > y_max:
        y_min, y_max = y_max, y_min
    return [(x, y) for x in range(x_min, x_max + 1) for y in range(y_min, y_max + 1)]


def build_offline_manifest(
    waypoints: Sequence[Waypoint],
    *,
    min_zoom: int = DEFAULT_MIN_ZOOM,
    max_zoom: int = DEFAULT_MAX_ZOOM,
    buffer_deg: float = DEFAULT_BUFFER_DEG,
    max_tiles: int = DEFAULT_MAX_TILES,
    tile_url_template: str = PROXY_TILE_URL_TEMPLATE,
) -> OfflineMapManifest | None:
    """Build the full tile manifest for an offline-map download.

    Returns ``None`` when there are no usable waypoints (nothing to
    download -- caller should surface "no route to download yet").

    Zoom levels are added low-to-high (least detailed first) until either
    ``max_zoom`` is reached or adding the next level would push the running
    tile count over ``max_tiles``, in which case remaining (higher/more
    detailed) zoom levels are dropped and ``capped=True`` is reported.

    ``tile_url_template`` defaults to the same-origin proxy path
    (``PROXY_TILE_URL_TEMPLATE``) -- no Mapbox access token is ever part of
    a manifest URL; see the module docstring's token-exposure decision. The
    caller does not need to (and must not) pass an access token here.
    """
    bbox = compute_bounding_box(waypoints, buffer_deg)
    if bbox is None:
        return None

    requested_zooms = list(range(min_zoom, max_zoom + 1))
    used_zooms: list[int] = []
    tiles: list[TileManifestEntry] = []
    capped = False

    for zoom in requested_zooms:
        zoom_tiles = tiles_for_bbox(bbox, zoom)
        if len(tiles) + len(zoom_tiles) > max_tiles:
            capped = True
            break
        used_zooms.append(zoom)
        for x, y in zoom_tiles:
            url = tile_url_template.format(z=zoom, x=x, y=y)
            tiles.append(TileManifestEntry(z=zoom, x=x, y=y, url=url))

    return OfflineMapManifest(
        bbox=bbox,
        zoom_levels_requested=requested_zooms,
        zoom_levels_used=used_zooms,
        tiles=tiles,
        estimated_bytes=len(tiles) * AVG_TILE_BYTES_ESTIMATE,
        capped=capped,
    )
