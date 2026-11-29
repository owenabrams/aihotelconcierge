"""Focused Mapbox/static-map behavior tests; all HTTP is injected."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.tools import static_map
from app.tools.static_map import Waypoint, render_route_map


def _tile() -> bytes:
    image = Image.new("RGB", (256, 256), (70, 120, 90))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_mapbox_token_uses_mapbox_tiles_and_directions(monkeypatch):
    tile_calls: list[tuple[str, str]] = []

    async def fake_fetch(url: str, key: str) -> bytes:
        tile_calls.append((url, key))
        return _tile()

    async def directions(waypoints, token):
        assert token == "server-only-token"
        return [(-2.33, 34.83), (-2.7, 35.1), (-3.2, 35.5)]

    monkeypatch.setattr(static_map, "_fetch_tile", fake_fetch)
    result = await render_route_map(
        [Waypoint(lat=-2.33, lng=34.83, day=1), Waypoint(lat=-3.2, lng=35.5, day=2)],
        mapbox_access_token="server-only-token",
        directions_fetcher=directions,
    )

    assert result is not None
    assert result.attribution == "© Mapbox © OpenStreetMap contributors"
    assert tile_calls
    assert all("api.mapbox.com" in url for url, _ in tile_calls)
    assert all("server-only-token" not in key for _, key in tile_calls)


@pytest.mark.asyncio
async def test_mapbox_tile_failure_uses_osm_and_directions_failure_straight_line(monkeypatch):
    attempted_urls: list[str] = []

    async def fake_fetch(url: str, key: str) -> bytes | None:
        attempted_urls.append(url)
        return _tile() if "tile.openstreetmap.org" in url else None

    async def unavailable_directions(waypoints, token):
        return None

    monkeypatch.setattr(static_map, "_fetch_tile", fake_fetch)
    result = await render_route_map(
        [Waypoint(lat=-2.33, lng=34.83, day=1), Waypoint(lat=-3.2, lng=35.5, day=2)],
        mapbox_access_token="server-only-token",
        directions_fetcher=unavailable_directions,
    )

    assert result is not None
    assert result.png_bytes.startswith(b"\x89PNG")
    assert result.attribution == "© OpenStreetMap contributors"
    assert any("api.mapbox.com" in url for url in attempted_urls)
    assert all("server-only-token" not in url for url in attempted_urls if "tile.openstreetmap.org" in url)
    assert any("tile.openstreetmap.org" in url for url in attempted_urls)


@pytest.mark.asyncio
async def test_absent_token_uses_osm_without_directions(monkeypatch):
    calls: list[tuple[int, int, int]] = []

    async def osm_fetcher(zoom: int, x: int, y: int) -> bytes:
        calls.append((zoom, x, y))
        return _tile()

    result = await render_route_map(
        [Waypoint(lat=-2.33, lng=34.83), Waypoint(lat=-3.2, lng=35.5)],
        tile_fetcher=osm_fetcher,
    )

    assert result is not None
    assert result.attribution == "© OpenStreetMap contributors"
    assert calls
