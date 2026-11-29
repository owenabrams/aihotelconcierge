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
"""Unit tests for `app/tools/static_map.py` (design plan Phase 1).

`render_route_map_sync` / `choose_zoom` are pure and exercised directly with
hand-built tile dicts — no network. `render_route_map`'s async I/O layer is
exercised with an injected fake `tile_fetcher`, so no live network access is
required anywhere in this file, mirroring `tests/unit/test_trail.py`'s
pure-core testing style.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.tools.static_map import (
    RouteMapResult,
    Waypoint,
    choose_zoom,
    render_route_map,
    render_route_map_sync,
)


def _solid_png(color: tuple[int, int, int] = (200, 220, 200), size: int = 256) -> bytes:
    """Build a small solid-color PNG, used as a stand-in for a real OSM tile."""
    img = Image.new("RGB", (size, size), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# --- choose_zoom -------------------------------------------------------------


def test_choose_zoom_defaults_for_fewer_than_two_waypoints():
    assert choose_zoom([], 1000, 620) == 6
    assert choose_zoom([Waypoint(lat=-2.33, lng=34.83)], 1000, 620) == 6


def test_choose_zoom_returns_higher_zoom_for_closely_spaced_points():
    close = [
        Waypoint(lat=-2.3333, lng=34.8333),
        Waypoint(lat=-2.34, lng=34.84),
    ]
    far = [
        Waypoint(lat=-2.3333, lng=34.8333),
        Waypoint(lat=-6.1357, lng=39.3621),
    ]
    zoom_close = choose_zoom(close, 1000, 620)
    zoom_far = choose_zoom(far, 1000, 620)
    assert zoom_close > zoom_far


def test_choose_zoom_never_exceeds_bounds():
    pts = [Waypoint(lat=0.0, lng=0.0), Waypoint(lat=0.0001, lng=0.0001)]
    zoom = choose_zoom(pts, 1000, 620)
    assert 2 <= zoom <= 15


# --- render_route_map_sync (pure compositor) --------------------------------


def test_render_route_map_sync_produces_valid_png():
    waypoints = [
        Waypoint(lat=-2.3333, lng=34.8333, label="Serengeti", day=1),
        Waypoint(lat=-3.2000, lng=35.5000, label="Ngorongoro Crater", day=3),
        Waypoint(lat=-3.6000, lng=35.8167, label="Lake Manyara", day=4),
    ]
    zoom = choose_zoom(waypoints, 1000, 620)
    # Hand-build a tiles dict covering a generous range around the waypoints;
    # render_route_map_sync fills anything missing with a flat cream tile.
    tiles = {(x, y): _solid_png() for x in range(0, 50) for y in range(0, 50)}

    result = render_route_map_sync(waypoints, tiles, zoom, canvas_w=1000, canvas_h=620)

    assert isinstance(result, RouteMapResult)
    assert result.width == 1000
    assert result.height == 620
    assert result.png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    # Round-trip through Pillow to make sure the bytes are a decodable image.
    img = Image.open(io.BytesIO(result.png_bytes))
    assert img.size == (1000, 620)


def test_render_route_map_sync_data_uri_is_embeddable():
    waypoints = [Waypoint(lat=0.0, lng=0.0, day=1), Waypoint(lat=1.0, lng=1.0, day=2)]
    zoom = choose_zoom(waypoints, 400, 300)
    tiles: dict[tuple[int, int], bytes | None] = {}
    result = render_route_map_sync(waypoints, tiles, zoom, canvas_w=400, canvas_h=300)

    assert result.data_uri.startswith("data:image/png;base64,")


def test_render_route_map_sync_handles_missing_and_corrupt_tiles():
    waypoints = [Waypoint(lat=-1.5, lng=35.15, day=1), Waypoint(lat=-2.65, lng=37.27, day=2)]
    zoom = choose_zoom(waypoints, 500, 400)
    # A mix of None (fetch failure) and garbage bytes (corrupt tile) must
    # never raise — both degrade to a flat fill.
    tiles: dict[tuple[int, int], bytes | None] = {(0, 0): None, (1, 1): b"not a png"}
    result = render_route_map_sync(waypoints, tiles, zoom, canvas_w=500, canvas_h=400)
    assert result.width == 500 and result.height == 400


def test_render_route_map_sync_single_waypoint_no_route_line():
    # A single waypoint has no line to draw but must still render cleanly.
    waypoints = [Waypoint(lat=-2.3333, lng=34.8333, label="Serengeti", day=1)]
    zoom = choose_zoom(waypoints, 800, 500)
    result = render_route_map_sync(waypoints, {}, zoom, canvas_w=800, canvas_h=500)
    assert result.width == 800 and result.height == 500


def test_render_route_map_sync_renders_photo_waypoint_thumbnail():
    photo_bytes = _solid_png(color=(150, 90, 30), size=64)
    waypoints = [
        Waypoint(lat=-1.0, lng=35.0, day=1),
        Waypoint(lat=-1.1, lng=35.1, label="Camp", day=2, photo_bytes=photo_bytes),
    ]
    zoom = choose_zoom(waypoints, 600, 400)
    result = render_route_map_sync(waypoints, {}, zoom, canvas_w=600, canvas_h=400)
    assert result.png_bytes[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_route_map_sync_falls_back_gracefully_on_broken_photo_bytes():
    waypoints = [
        Waypoint(lat=-1.0, lng=35.0, day=1, photo_bytes=b"not-a-real-image"),
    ]
    zoom = choose_zoom(waypoints, 400, 300)
    # Must not raise even though the photo bytes are garbage.
    result = render_route_map_sync(waypoints, {}, zoom, canvas_w=400, canvas_h=300)
    assert result.width == 400


# --- render_route_map (async I/O layer, fake fetcher — no network) ---------


@pytest.mark.asyncio
async def test_render_route_map_returns_none_for_no_usable_waypoints():
    assert await render_route_map([]) is None
    assert await render_route_map([Waypoint(lat=None, lng=None)]) is None  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_render_route_map_uses_injected_fetcher_not_network():
    calls: list[tuple[int, int, int]] = []

    async def fake_fetcher(zoom: int, x: int, y: int) -> bytes | None:
        calls.append((zoom, x, y))
        return _solid_png()

    waypoints = [
        Waypoint(lat=-2.3333, lng=34.8333, label="Serengeti", day=1),
        Waypoint(lat=-3.2000, lng=35.5000, label="Ngorongoro Crater", day=3),
    ]
    result = await render_route_map(waypoints, tile_fetcher=fake_fetcher)

    assert result is not None
    assert result.width == 1000 and result.height == 620
    assert len(calls) > 0


@pytest.mark.asyncio
async def test_render_route_map_tolerates_all_tiles_failing():
    async def failing_fetcher(zoom: int, x: int, y: int) -> bytes | None:
        return None

    waypoints = [Waypoint(lat=-1.5, lng=35.15, day=1), Waypoint(lat=-2.65, lng=37.27, day=2)]
    result = await render_route_map(waypoints, tile_fetcher=failing_fetcher)

    assert result is not None  # degrades to flat fills, never fails


@pytest.mark.asyncio
async def test_render_route_map_filters_waypoints_missing_coordinates():
    async def fake_fetcher(zoom: int, x: int, y: int) -> bytes | None:
        return _solid_png()

    waypoints = [
        Waypoint(lat=-1.5, lng=35.15, day=1),
        Waypoint(lat=None, lng=None, day=2),  # type: ignore[arg-type]
        Waypoint(lat=-2.65, lng=37.27, day=3),
    ]
    result = await render_route_map(waypoints, tile_fetcher=fake_fetcher)
    assert result is not None
