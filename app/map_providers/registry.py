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
"""Immutable map source/terrain catalog and precedence validation.

The catalog mirrors the renderer-neutral client contract in
``frontend/client-portal/src/maps/mapTypes.ts`` (Task 7). This module must
never import a rendering engine or a provider SDK: support detection and
imagery stay on the client, and the control plane only decides availability.

Every source listed here exists in the catalog so the admin UI and the client
can each show accurate configured/unavailable states — presence in the catalog
never implies entitlement, coverage or an active billing account.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PROVIDER_IDS: tuple[str, ...] = (
    "google-photoreal-direct",
    "google-photoreal-ion",
    "ion-bing-aerial",
    "ion-bing-labels",
    "esri-satellite",
    "mapbox-globe",
    "mapbox-satellite",
    "osm-standard",
    "offline-raster",
    "offline-story",
)

TERRAIN_IDS: tuple[str, ...] = (
    "ion-world-terrain",
    "reearth-mapterhorn",
    "mapbox-dem",
    "ellipsoid",
)

PRESET_IDS: tuple[str, ...] = (
    "calm",
    "natural",
    "contrast",
    "cinematic",
    "high-contrast",
    "minimal-label",
    "noir",
    "crt",
    "night-vision",
    "thermal",
)

LAYER_IDS: tuple[str, ...] = (
    "own-journal",
    "own-trail",
    "estimated-joins",
    "planned-route",
    "itinerary-lodges",
    "context-pois",
    "weather-notices",
    "live-contacts",
    "recorded-route",
    "sightings",
    "entities",
)

_SCENE_SHOT_KINDS: tuple[str, ...] = (
    "overview",
    "journey_segment",
    "day_stop",
    "sighting",
    "reflection",
    "text",
)

_SCENE_STATUSES: tuple[str, ...] = ("draft", "in_review", "published", "revoked")


@dataclass(frozen=True, slots=True)
class MapProviderSpec:
    """Static control-plane facts about one map source."""

    provider_id: str
    renderer: str
    """Renderer family required to draw this source (cesium | mapbox | leaflet | none)."""
    credential_kind: str
    """``browser-restricted`` | ``server`` | ``none``.

    Browser-restricted credentials are inherently visible in provider URLs and
    developer tools; ``never reveal keys`` applies to admin UI/logging and
    private/server secrets only."""
    requires_secret_reference: bool
    requires_entitlement: bool
    approved_endpoints: tuple[str, ...] = field(default_factory=tuple)
    allowed_terrain: tuple[str, ...] = ("ellipsoid",)
    attribution: str = ""


def provider_spec(provider_id: str) -> MapProviderSpec | None:
    """Return the catalog spec for ``provider_id`` or None if unknown."""
    return _SPECS.get(provider_id)


# Endpoint allowlists are prefixes; arbitrary outbound URL probes are rejected
# against them by the admin actions (see app/map_admin_api.py).
_SPECS: dict[str, MapProviderSpec] = {
    spec.provider_id: spec
    for spec in (
        MapProviderSpec(
            provider_id="google-photoreal-direct",
            renderer="cesium",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=True,
            approved_endpoints=(
                "https://tile.googleapis.com/",
                "https://maps.googleapis.com/",
            ),
            allowed_terrain=("ellipsoid", "ion-world-terrain", "reearth-mapterhorn"),
            attribution="Imagery © Google",
        ),
        MapProviderSpec(
            provider_id="google-photoreal-ion",
            renderer="cesium",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=True,
            approved_endpoints=("https://api.cesium.com/",),
            allowed_terrain=("ellipsoid", "ion-world-terrain", "reearth-mapterhorn"),
            attribution="Imagery © Google, courtesy of Cesium ion",
        ),
        MapProviderSpec(
            provider_id="ion-bing-aerial",
            renderer="cesium",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=True,
            approved_endpoints=("https://api.cesium.com/",),
            allowed_terrain=("ellipsoid", "ion-world-terrain", "reearth-mapterhorn"),
            attribution="Imagery © Bing Maps, courtesy of Cesium ion",
        ),
        MapProviderSpec(
            provider_id="ion-bing-labels",
            renderer="cesium",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=True,
            approved_endpoints=("https://api.cesium.com/",),
            allowed_terrain=("ellipsoid", "ion-world-terrain", "reearth-mapterhorn"),
            attribution="Imagery © Bing Maps, courtesy of Cesium ion",
        ),
        MapProviderSpec(
            provider_id="esri-satellite",
            renderer="cesium",
            credential_kind="none",
            requires_secret_reference=False,
            requires_entitlement=True,
            approved_endpoints=(
                "https://services.arcgisonline.com/",
                "https://server.arcgisonline.com/",
            ),
            allowed_terrain=("ellipsoid", "reearth-mapterhorn"),
            attribution="Imagery © Esri and the GIS community",
        ),
        MapProviderSpec(
            provider_id="mapbox-globe",
            renderer="mapbox",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=False,
            approved_endpoints=("https://api.mapbox.com/",),
            allowed_terrain=("ellipsoid", "mapbox-dem"),
            attribution="© Mapbox © OpenStreetMap",
        ),
        MapProviderSpec(
            provider_id="mapbox-satellite",
            renderer="mapbox",
            credential_kind="browser-restricted",
            requires_secret_reference=True,
            requires_entitlement=False,
            approved_endpoints=("https://api.mapbox.com/",),
            allowed_terrain=("ellipsoid", "mapbox-dem"),
            attribution="© Mapbox © OpenStreetMap © Maxar",
        ),
        MapProviderSpec(
            provider_id="osm-standard",
            renderer="leaflet",
            credential_kind="none",
            requires_secret_reference=False,
            requires_entitlement=False,
            approved_endpoints=("https://tile.openstreetmap.org/",),
            allowed_terrain=("ellipsoid",),
            attribution="© OpenStreetMap contributors",
        ),
        MapProviderSpec(
            provider_id="offline-raster",
            renderer="mapbox",
            credential_kind="none",
            requires_secret_reference=False,
            requires_entitlement=False,
            allowed_terrain=("ellipsoid",),
            attribution="© Mapbox © OpenStreetMap (offline package)",
        ),
        MapProviderSpec(
            provider_id="offline-story",
            renderer="text",
            credential_kind="none",
            requires_secret_reference=False,
            requires_entitlement=False,
            allowed_terrain=("ellipsoid",),
            attribution="Map-independent cached story",
        ),
    )
}


class PrecedenceError(ValueError):
    """Raised when a provider precedence ordering is not a valid permutation."""


def validate_precedence(ordered_ids: list[str]) -> list[str]:
    """Validate a precedence ordering over the provider catalog.

    The ordering must be an acyclic permutation of known provider IDs: every
    known provider may appear at most once, unknown IDs are rejected, and the
    list order *is* the fallback chain (first entry is the preferred source).
    Both Google transports share one upstream, so a caller that wants true
    outage redundancy must interleave non-Google providers — this function only
    enforces structural validity, never coverage claims.
    """
    if not isinstance(ordered_ids, list):
        raise PrecedenceError("precedence must be a list of provider ids")
    seen: set[str] = set()
    for provider_id in ordered_ids:
        if provider_id not in _SPECS:
            raise PrecedenceError(f"unknown provider id: {provider_id!r}")
        if provider_id in seen:
            raise PrecedenceError(f"duplicate provider id in precedence: {provider_id!r}")
        seen.add(provider_id)
    return list(ordered_ids)


def validate_scene_shot_kind(kind: str) -> bool:
    """Return True when ``kind`` is an allowlisted scene shot kind."""
    return kind in _SCENE_SHOT_KINDS


def scene_statuses() -> tuple[str, ...]:
    return _SCENE_STATUSES


__all__ = [
    "LAYER_IDS",
    "PRESET_IDS",
    "PROVIDER_IDS",
    "PrecedenceError",
    "MapProviderSpec",
    "TERRAIN_IDS",
    "provider_spec",
    "scene_statuses",
    "validate_precedence",
    "validate_scene_shot_kind",
]
