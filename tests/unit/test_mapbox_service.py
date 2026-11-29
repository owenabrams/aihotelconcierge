"""Focused unit coverage for the token-hidden Mapbox service."""

from __future__ import annotations

import httpx
import pytest

from app import mapbox_service
from app.settings import get_settings


@pytest.mark.asyncio
async def test_directions_without_token_is_a_safe_osm_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MAPBOX_ACCESS_TOKEN", raising=False)
    get_settings.cache_clear()
    try:
        result = await mapbox_service.get_directions([(34.8, -2.3), (34.9, -2.4)])
        assert result.available is False
        assert result.geometry is None
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_directions_proxies_token_and_returns_normalized_geometry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAPBOX_ACCESS_TOKEN", "test-token")
    get_settings.cache_clear()
    mapbox_service._directions_cache.clear()
    seen_params: dict[str, str] = {}

    async def fake_get(self, url: str, *, params: dict[str, str]):
        assert "test-token" not in url
        assert "/directions/v5/mapbox/walking/34.800000,-2.300000;34.900000,-2.400000" in url
        seen_params.update(params)
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[34.8, -2.3], [34.9, -2.4]],
                        },
                        "distance": 123.4,
                        "duration": 45.6,
                    }
                ]
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    try:
        result = await mapbox_service.get_directions(
            [(34.8, -2.3), (34.9, -2.4)], profile="walking"
        )
        assert result.available is True
        assert result.geometry == {
            "type": "LineString",
            "coordinates": [[34.8, -2.3], [34.9, -2.4]],
        }
        assert result.distance_m == 123.4
        assert result.duration_s == 45.6
        assert seen_params["access_token"] == "test-token"
    finally:
        get_settings.cache_clear()


def test_directions_coordinates_reject_invalid_pairs() -> None:
    with pytest.raises(ValueError, match="longitude"):
        mapbox_service.validate_directions_coordinates([(34.8, -2.3), (999, 0)])


@pytest.mark.asyncio
async def test_geocode_without_token_returns_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAPBOX_ACCESS_TOKEN", raising=False)
    get_settings.cache_clear()
    try:
        assert await mapbox_service.geocode("Serengeti") is None
    finally:
        get_settings.cache_clear()
