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
"""Strict request schemas for the immersive-map admin control plane.

Everything is allowlisted and bounded: provider ids, layer/preset ids, scene
shot kinds, camera-intent ranges and budget keys. Scenes are *not* user
uploaded executable JSON — no arbitrary URLs, scripts, shaders or CSS.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.map_providers.registry import (
    LAYER_IDS,
    PRESET_IDS,
    PROVIDER_IDS,
    TERRAIN_IDS,
    validate_scene_shot_kind,
)

# Camera-intent bounds (authenticated JSON body only — camera geometry is
# private authorized content, never URL or log data).
_CAMERA_BOUNDS = {
    "longitude": (-180.0, 180.0),
    "latitude": (-90.0, 90.0),
    "height": (0.0, 20_000_000.0),
    # Up to orbital distance so globe-return overview shots remain expressible.
    "heading": (0.0, 360.0),
    "pitch": (-90.0, 90.0),
}

_SCENE_ENTITLEMENT_STATUSES = ("unconfigured", "pending", "approved", "expired", "revoked")


class MapProviderUpsert(BaseModel):
    """One provider configuration row in an admin PUT."""

    provider_id: str
    enabled: bool = False
    precedence: int = Field(default=0, ge=0, le=1000)
    secret_reference: str | None = Field(default=None, max_length=512)
    approved_endpoints: list[str] = Field(default_factory=list, max_length=16)
    entitlement_status: str = "unconfigured"
    budget_config: dict = Field(default_factory=dict)
    expected_revision: int | None = Field(default=None, ge=1)
    """Optimistic concurrency: absent on first create, required on update."""

    @field_validator("provider_id")
    @classmethod
    def validate_provider(cls, value: str) -> str:
        if value not in PROVIDER_IDS:
            raise ValueError(f"unknown provider id: {value!r}")
        return value

    @field_validator("entitlement_status")
    @classmethod
    def validate_entitlement(cls, value: str) -> str:
        if value not in _SCENE_ENTITLEMENT_STATUSES:
            raise ValueError(f"unknown entitlement status: {value!r}")
        return value

    @field_validator("approved_endpoints")
    @classmethod
    def validate_endpoints(cls, value: list[str]) -> list[str]:
        for endpoint in value:
            if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
                raise ValueError("approved endpoints must be https URLs")
        return value


class MapProviderActionBody(BaseModel):
    """Body for provider actions (probe / rotate-reference)."""

    secret_reference: str | None = Field(default=None, max_length=512)
    expected_revision: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")


class MapLayerUpsert(BaseModel):
    """One tenant layer configuration row."""

    layer_id: str
    enabled: bool = False
    config: dict = Field(default_factory=dict)
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator("layer_id")
    @classmethod
    def validate_layer(cls, value: str) -> str:
        if value not in LAYER_IDS:
            raise ValueError(f"unknown layer id: {value!r}")
        return value


class MapPresetUpsert(BaseModel):
    """One tenant visual preset row.

    Presets store allowlisted bounded values (e.g. ``{'intensity': 0.4}``),
    never shaders, scripts or arbitrary CSS. Synthetic color effects (noir /
    CRT / night-vision / thermal) must stay labeled as effects — never as real
    thermal sensors or safety information.
    """

    preset_id: str
    enabled: bool = False
    values: dict = Field(default_factory=dict)
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator("preset_id")
    @classmethod
    def validate_preset(cls, value: str) -> str:
        if value not in PRESET_IDS:
            raise ValueError(f"unknown preset id: {value!r}")
        return value

    @field_validator("values")
    @classmethod
    def validate_values(cls, value: dict) -> dict:
        unknown = set(value) - {"intensity", "gamma", "tint"}
        if unknown:
            raise ValueError(f"unknown preset values: {sorted(unknown)!r}")
        for key, number in value.items():
            if isinstance(number, bool) or not isinstance(number, (int, float)):
                raise ValueError(f"preset value {key!r} must be a number")
            if not -1.0 <= float(number) <= 1.0:
                raise ValueError(f"preset value {key!r} out of range [-1, 1]")
        return value


class MapSafetyUpdate(BaseModel):
    """Body for ``PUT /api/admin/map-safety``.

    Toggles are tenant staged controls; ``exclusion_policy`` (when present)
    creates a new immutable policy version referencing published reserve
    geofences — never a competing park geometry source.
    """

    live_community_enabled: bool | None = None
    scene_publishing_enabled: bool | None = None
    video_processing_enabled: bool | None = None
    exclusion_policy: "ExclusionPolicyCreate | None" = None

    model_config = ConfigDict(extra="forbid")


class ExclusionPolicyCreate(BaseModel):
    """A new exclusion-zone policy version (bounded, coordinate-free)."""

    name: str = Field(min_length=1, max_length=128)
    buffer_m: int = Field(default=300, ge=300, le=5000)
    """Reviewed minimum buffer is 300m; jurisdictions may only tighten."""
    geofence_version_ids: list[str] = Field(default_factory=list, max_length=100)
    zone_labels: list[str] = Field(default_factory=list, max_length=100)
    """Coarse labels only (e.g. ``lodge``, ``sensitive_wildlife``); broad
    reasons may be shown to travelers, protected features are not disclosed."""

    model_config = ConfigDict(extra="forbid")


class MapModelAssetCreate(BaseModel):
    """Registration request for a safari GLB/model registry entry."""

    asset_type: str
    storage_ref: str = Field(min_length=1, max_length=512)
    sha256: str = Field(min_length=64, max_length=64)
    license_url: str = Field(min_length=1, max_length=2048)
    rights: dict = Field(default_factory=dict)
    asset_metadata: dict = Field(default_factory=dict)

    @field_validator("asset_type")
    @classmethod
    def validate_asset_type(cls, value: str) -> str:
        allowed = {"person", "foot", "safari_vehicle", "bicycle", "boat", "balloon",
                   "terrain", "icon"}
        if value not in allowed:
            raise ValueError(f"unknown asset type: {value!r}")
        return value

    @field_validator("license_url")
    @classmethod
    def validate_license(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("license_url must be an https URL")
        return value

    @field_validator("asset_metadata")
    @classmethod
    def validate_metadata(cls, value: dict) -> dict:
        unknown = set(value) - {
            "creator",
            "attribution",
            "revision",
            "dimensions",
            "animations",
            "lod_levels",
            "anchors",
        }
        if unknown:
            raise ValueError(f"unknown asset metadata keys: {sorted(unknown)!r}")
        return value


class SceneShotSpec(BaseModel):
    """One bounded shot of a scene draft/update body."""

    ordinal: int = Field(ge=0, le=999)
    kind: str
    stop_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=255)
    camera_intent: dict = Field(default_factory=dict)
    layer_intent: dict = Field(default_factory=dict)
    media_asset_id: str | None = Field(default=None, max_length=64)
    caption: str | None = Field(default=None, max_length=4000)
    duration_ms: int = Field(default=4000, ge=0, le=120000)

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, value: str) -> str:
        if not validate_scene_shot_kind(value):
            raise ValueError(f"unknown scene shot kind: {value!r}")
        return value

    @field_validator("camera_intent")
    @classmethod
    def validate_camera(cls, value: dict) -> dict:
        allowed = set(_CAMERA_BOUNDS) | {"altitude_basis", "range_m"}
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown camera intent keys: {sorted(unknown)!r}")
        for key, number in value.items():
            if key in _CAMERA_BOUNDS:
                if isinstance(number, bool) or not isinstance(number, (int, float)):
                    raise ValueError(f"camera {key!r} must be a number")
                low, high = _CAMERA_BOUNDS[key]
                if not low <= float(number) <= high:
                    raise ValueError(f"camera {key!r} out of range [{low}, {high}]")
        if "altitude_basis" in value and value["altitude_basis"] not in {
            "measured",
            "authored",
            "ground_clamp",
            "ellipsoid",
        }:
            raise ValueError("unknown altitude_basis")
        return value

    @field_validator("layer_intent")
    @classmethod
    def validate_layer_intent(cls, value: dict) -> dict:
        unknown = set(value) - set(LAYER_IDS)
        if unknown:
            raise ValueError(f"unknown layer intent keys: {sorted(unknown)!r}")
        for key, enabled in value.items():
            if not isinstance(enabled, bool):
                raise ValueError(f"layer intent {key!r} must be a boolean")
        return value


class SceneDraftCreate(BaseModel):
    """Body for ``POST /api/admin/cases/{case_id}/scenes/drafts``."""

    scene_key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    title: str = Field(min_length=1, max_length=255)
    source_revision: str = Field(min_length=1, max_length=64)
    audience: str = "private"
    config: dict = Field(default_factory=dict)
    shots: list[SceneShotSpec] = Field(default_factory=list, max_length=200)

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, value: str) -> str:
        if value not in {"private", "staff", "community"}:
            raise ValueError(f"unknown audience: {value!r}")
        return value

    @field_validator("config")
    @classmethod
    def validate_config(cls, value: dict) -> dict:
        allowed = {"default_terrain", "default_preset", "transition_easing"}
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown scene config keys: {sorted(unknown)!r}")
        if "default_terrain" in value and value["default_terrain"] not in TERRAIN_IDS:
            raise ValueError("unknown default_terrain")
        if "default_preset" in value and value["default_preset"] not in PRESET_IDS:
            raise ValueError("unknown default_preset")
        return value


class SceneUpdate(BaseModel):
    """Partial update of a draft scene, with optimistic concurrency."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    audience: str | None = None
    config: dict | None = None
    shots: list[SceneShotSpec] | None = Field(default=None, max_length=200)
    expected_revision: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, value: str | None) -> str | None:
        if value is not None and value not in {"private", "staff", "community"}:
            raise ValueError(f"unknown audience: {value!r}")
        return value

    @field_validator("config")
    @classmethod
    def validate_config(cls, value: dict | None) -> dict | None:
        if value is None:
            return value
        allowed = {"default_terrain", "default_preset", "transition_easing"}
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown scene config keys: {sorted(unknown)!r}")
        return value


class SceneActionBody(BaseModel):
    """Body for scene review/publish/revoke actions."""

    expected_revision: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=2000)

    model_config = ConfigDict(extra="forbid")


MapSafetyUpdate.model_rebuild()

__all__ = [
    "ExclusionPolicyCreate",
    "MapLayerUpsert",
    "MapModelAssetCreate",
    "MapPresetUpsert",
    "MapProviderActionBody",
    "MapProviderUpsert",
    "MapSafetyUpdate",
    "SceneActionBody",
    "SceneDraftCreate",
    "SceneShotSpec",
    "SceneUpdate",
]
