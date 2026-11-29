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
"""Unit tests for `app/tools/offline_map.py` (design plan Phase 6).

Everything in this module is pure tile math -- no network I/O anywhere, so
these tests never touch a real Mapbox endpoint (mirrors
`tests/unit/test_static_map.py`'s pure-core testing style).
"""

from __future__ import annotations

from app.tools.offline_map import (
    DEFAULT_MAX_ZOOM,
    DEFAULT_MIN_ZOOM,
    PROXY_TILE_URL_TEMPLATE,
    BoundingBox,
    build_offline_manifest,
    compute_bounding_box,
    mapbox_upstream_url,
    tiles_for_bbox,
)
from app.tools.static_map import Waypoint


# --- compute_bounding_box ----------------------------------------------------


def test_compute_bounding_box_returns_none_for_no_waypoints():
    assert compute_bounding_box([]) is None


def test_compute_bounding_box_returns_none_when_no_waypoint_has_coords():
    waypoints = [Waypoint(lat=None, lng=None), Waypoint(lat=None, lng=1.0)]
    assert compute_bounding_box(waypoints) is None


def test_compute_bounding_box_expands_by_buffer_deg():
    waypoints = [
        Waypoint(lat=-2.0, lng=34.0),
        Waypoint(lat=-1.0, lng=35.0),
    ]
    bbox = compute_bounding_box(waypoints, buffer_deg=0.5)
    assert bbox is not None
    assert bbox.min_lat == -2.5
    assert bbox.max_lat == -0.5
    assert bbox.min_lng == 33.5
    assert bbox.max_lng == 35.5


def test_compute_bounding_box_ignores_waypoints_missing_either_coordinate():
    waypoints = [
        Waypoint(lat=-2.0, lng=34.0),
        Waypoint(lat=None, lng=99.0),
        Waypoint(lat=99.0, lng=None),
    ]
    bbox = compute_bounding_box(waypoints, buffer_deg=0.0)
    assert bbox == BoundingBox(min_lat=-2.0, min_lng=34.0, max_lat=-2.0, max_lng=34.0)


def test_compute_bounding_box_clamps_latitude_to_web_mercator_limits():
    waypoints = [Waypoint(lat=84.9, lng=0.0)]
    bbox = compute_bounding_box(waypoints, buffer_deg=1.0)
    assert bbox is not None
    assert bbox.max_lat == 85.05112878


# --- tiles_for_bbox / mapbox_upstream_url ------------------------------------


def test_tiles_for_bbox_returns_at_least_one_tile_for_a_point():
    bbox = BoundingBox(min_lat=-2.0, min_lng=34.0, max_lat=-2.0, max_lng=34.0)
    tiles = tiles_for_bbox(bbox, zoom=8)
    assert len(tiles) >= 1


def test_tiles_for_bbox_grows_with_zoom_for_a_fixed_area():
    bbox = BoundingBox(min_lat=-3.0, min_lng=33.0, max_lat=-1.0, max_lng=36.0)
    low = tiles_for_bbox(bbox, zoom=6)
    high = tiles_for_bbox(bbox, zoom=10)
    assert len(high) >= len(low)


def test_mapbox_upstream_url_includes_token_and_never_appears_in_proxy_template():
    url = mapbox_upstream_url(z=10, x=5, y=6, access_token="secret-token-value")
    assert "secret-token-value" in url
    assert "api.mapbox.com" in url
    assert "/styles/v1/mapbox/satellite-streets-v12/tiles/256/10/5/6" in url
    # The proxy template used for client-facing manifest/browser URLs never
    # contains a token placeholder at all.
    assert "access_token" not in PROXY_TILE_URL_TEMPLATE


# --- build_offline_manifest ---------------------------------------------------


def test_build_offline_manifest_returns_none_with_no_usable_waypoints():
    assert build_offline_manifest([]) is None
    assert build_offline_manifest([Waypoint(lat=None, lng=None)]) is None


def test_build_offline_manifest_uses_proxy_urls_never_a_raw_token():
    waypoints = [Waypoint(lat=-2.33, lng=34.83, label="Serengeti")]
    manifest = build_offline_manifest(waypoints)
    assert manifest is not None
    assert manifest.tiles, "expected at least one tile"
    for tile in manifest.tiles:
        assert tile.url.startswith("/api/map-tile/mapbox/")
        assert "access_token" not in tile.url
        assert "mapbox.com" not in tile.url


def test_build_offline_manifest_default_zoom_range():
    waypoints = [Waypoint(lat=-2.33, lng=34.83)]
    manifest = build_offline_manifest(waypoints)
    assert manifest is not None
    assert manifest.zoom_levels_requested == list(range(DEFAULT_MIN_ZOOM, DEFAULT_MAX_ZOOM + 1))
    assert manifest.zoom_levels_used == manifest.zoom_levels_requested
    assert manifest.capped is False


def test_build_offline_manifest_estimated_bytes_scales_with_tile_count():
    waypoints = [Waypoint(lat=-2.33, lng=34.83)]
    manifest = build_offline_manifest(waypoints)
    assert manifest is not None
    assert manifest.estimated_bytes == len(manifest.tiles) * 25_000


def test_build_offline_manifest_caps_tiles_and_reports_capped():
    # A very wide bounding box + full default zoom range will exceed a tiny
    # max_tiles cap, forcing the higher (more detailed) zoom levels to drop.
    waypoints = [
        Waypoint(lat=-30.0, lng=10.0),
        Waypoint(lat=30.0, lng=50.0),
    ]
    manifest = build_offline_manifest(waypoints, max_tiles=5)
    assert manifest is not None
    assert manifest.capped is True
    assert len(manifest.tiles) <= 5
    assert manifest.zoom_levels_used != manifest.zoom_levels_requested
    assert manifest.zoom_levels_used == manifest.zoom_levels_requested[: len(manifest.zoom_levels_used)]


def test_build_offline_manifest_respects_custom_zoom_range():
    waypoints = [Waypoint(lat=-2.33, lng=34.83)]
    manifest = build_offline_manifest(waypoints, min_zoom=9, max_zoom=9)
    assert manifest is not None
    assert manifest.zoom_levels_used == [9]
    assert all(tile.z == 9 for tile in manifest.tiles)


def test_build_offline_manifest_custom_tile_url_template():
    waypoints = [Waypoint(lat=-2.33, lng=34.83)]
    manifest = build_offline_manifest(
        waypoints, min_zoom=9, max_zoom=9, tile_url_template="https://example.test/{z}/{x}/{y}.png"
    )
    assert manifest is not None
    for tile in manifest.tiles:
        assert tile.url == f"https://example.test/{tile.z}/{tile.x}/{tile.y}.png"
