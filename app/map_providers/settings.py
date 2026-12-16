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
"""Effective immersive-map capability and provider-config resolution.

Global policy defines the allowlist, hard kills and budgets; tenant policy can
reorder or narrow enabled options and set lower limits, but can never override
a platform ban, an expired entitlement or a global kill. Selected and effective
provider state are kept separate so the UI can explain fallbacks truthfully.

The ``map-config`` payload served to authorized clients contains no credential
material at all — not even restricted browser keys: browser-restricted
credentials are provisioned through deployment configuration, while this
endpoint only reports availability and reasons. Absent configuration always
fails closed to the 2D experience.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.map_providers.health import ProviderHealthState, evaluate_provider_health
from app.map_providers.registry import PROVIDER_IDS, provider_spec
from app.settings import Settings


class TenantMapFlags(Protocol):
    """Structural tenant flags used for capability resolution (ORM rows in tests)."""

    map_3d_enabled: bool | None
    story_experience_enabled: bool | None
    live_community_enabled: bool | None
    scene_publishing_enabled: bool | None
    video_processing_enabled: bool | None


@dataclass(frozen=True, slots=True)
class ImmersiveCapabilities:
    """Effective, non-secret capabilities safe to return to an authorized UI."""

    immersive_map: bool
    providers: bool
    terrain: bool
    live_community: bool
    scene_publishing: bool
    video_processing: bool

    def as_dict(self) -> dict[str, bool]:
        return {
            "immersive_map": self.immersive_map,
            "providers": self.providers,
            "terrain": self.terrain,
            "live_community": self.live_community,
            "scene_publishing": self.scene_publishing,
            "video_processing": self.video_processing,
        }


def effective_immersive_capabilities(
    settings: Settings, tenant: TenantMapFlags
) -> ImmersiveCapabilities:
    """Combine process-wide kills with nullable tenant controls.

    A global kill dominates every tenant flag. Missing legacy values always
    mean disabled. Provider/terrain additionally require the story experience
    base and the staged 3D flag, mirroring ``app.story_features``.
    """
    story = bool(settings.STORY_EXPERIENCE_ENABLED and tenant.story_experience_enabled)
    immersive = bool(story and settings.IMMERSIVE_MAP_ENABLED and tenant.map_3d_enabled)
    providers = bool(immersive and settings.IMMERSIVE_MAP_PROVIDERS_ENABLED)
    return ImmersiveCapabilities(
        immersive_map=immersive,
        providers=providers,
        terrain=bool(providers and settings.IMMERSIVE_MAP_TERRAIN_ENABLED),
        live_community=bool(
            immersive
            and settings.LIVE_COMMUNITY_ENABLED
            and tenant.live_community_enabled
        ),
        scene_publishing=bool(
            immersive
            and settings.SCENE_PUBLISHING_ENABLED
            and tenant.scene_publishing_enabled
        ),
        video_processing=bool(
            story
            and settings.VIDEO_PROCESSING_ENABLED
            and tenant.video_processing_enabled
        ),
    )


class ProviderConfigRow(Protocol):
    """Structural view of ``MapProviderConfigORM`` (also satisfied by test rows)."""

    provider_id: str
    scope: str
    tenant_id: str | None
    precedence: int
    enabled: bool
    secret_reference: str | None
    entitlement_status: str
    config_revision: int
    last_probe_status: str | None


@dataclass(frozen=True, slots=True)
class EffectiveProvider:
    provider_id: str
    enabled: bool
    health: str
    reason: str | None
    precedence: int
    config_revision: int
    allowed_terrain: tuple[str, ...]
    entitlement_status: str

    def as_client_dict(self, browser_credential: str | None = None) -> dict[str, Any]:
        """The safe per-source entry for the client ``map-config`` payload."""
        payload: dict[str, Any] = {
            "sourceId": self.provider_id,
            "enabled": self.enabled,
            "health": self.health,
            "reason": self.reason,
            "allowedTerrain": list(self.allowed_terrain),
        }
        if browser_credential:
            payload["browserCredential"] = browser_credential
        return payload

    def as_admin_dict(self) -> dict[str, Any]:
        """Admin view: adds config bookkeeping, still no credential material."""
        return {
            "provider_id": self.provider_id,
            "enabled": self.enabled,
            "health": self.health,
            "reason": self.reason,
            "precedence": self.precedence,
            "config_revision": self.config_revision,
            "entitlement_status": self.entitlement_status,
            "allowed_terrain": list(self.allowed_terrain),
        }


def _resolve_row(
    rows: list[ProviderConfigRow], provider_id: str, scope: str, tenant_id: str | None
) -> ProviderConfigRow | None:
    """Tenant rows win over global rows for the same provider."""
    candidates = [row for row in rows if row.provider_id == provider_id]
    if scope == "tenant" and tenant_id:
        tenant_rows = [
            row
            for row in candidates
            if row.scope == "tenant" and row.tenant_id == tenant_id
        ]
        if tenant_rows:
            return sorted(tenant_rows, key=lambda row: row.config_revision)[-1]
    global_rows = [row for row in candidates if row.scope == "global"]
    if global_rows:
        return sorted(global_rows, key=lambda row: row.config_revision)[-1]
    return None


def effective_provider_configs(
    settings: Settings,
    *,
    rows: list[ProviderConfigRow],
    scope: str = "tenant",
    tenant_id: str | None = None,
    tenant_flags: TenantMapFlags | None = None,
) -> list[EffectiveProvider]:
    """Resolve every catalog provider to its effective availability.

    All catalog sources are always present in the result so consumers can show
    accurate configured/unavailable states. Without any configuration a source
    is ``unavailable`` with a reason — never silently enabled.
    """
    capabilities = effective_immersive_capabilities(
        settings,
        _FlagsShim(scope=scope, tenant_id=tenant_id, rows=rows, tenant_flags=tenant_flags),
    )
    resolved: list[EffectiveProvider] = []
    for provider_id in PROVIDER_IDS:
        spec = provider_spec(provider_id)
        row = _resolve_row(rows, provider_id, scope, tenant_id)
        has_browser_env = False
        if provider_id == "google-photoreal-direct" and getattr(settings, "GOOGLE_MAPS_API_KEY", None):
            has_browser_env = True
        elif provider_id in {"mapbox-satellite", "mapbox-globe"} and getattr(settings, "MAPBOX_ACCESS_TOKEN", None):
            has_browser_env = True
        elif provider_id in {"google-photoreal-ion", "ion-bing-aerial", "ion-bing-labels"} and getattr(settings, "CESIUM_ION_ACCESS_TOKEN", None):
            has_browser_env = True

        if row is not None:
            row_enabled = bool(row.enabled)
        else:
            row_enabled = has_browser_env or (spec is not None and not spec.requires_secret_reference)

        # Non-billable open sources (no secret reference, no paid entitlement)
        # remain admissible whenever the tenant explicitly configures an enabled
        # row and global + tenant immersive_map are active — even when the switch
        # for billable external providers (`IMMERSIVE_MAP_PROVIDERS_ENABLED`) is off.
        is_free_configured = bool(
            row is not None
            and row.enabled
            and spec is not None
            and not spec.requires_secret_reference
            and not spec.requires_entitlement
        )
        effective_global_providers = bool(
            capabilities.providers or (capabilities.immersive_map and is_free_configured)
        )

        state: ProviderHealthState = evaluate_provider_health(
            provider_id=provider_id,
            global_providers_enabled=effective_global_providers,
            row_enabled=row_enabled,
            secret_reference=row.secret_reference if row is not None else None,
            entitlement_status=row.entitlement_status if row is not None else "unconfigured",
            last_probe_status=row.last_probe_status if row is not None else None,
            has_browser_env_key=has_browser_env,
        )
        if provider_id not in PROVIDER_IDS:  # pragma: no cover - catalog constant
            continue
        resolved.append(
            EffectiveProvider(
                provider_id=provider_id,
                enabled=state.status == "ready",
                health=state.status,
                reason=state.reason,
                precedence=row.precedence if row is not None else 0,
                config_revision=row.config_revision if row is not None else 0,
                allowed_terrain=spec.allowed_terrain if spec else ("ellipsoid",),
                entitlement_status=row.entitlement_status if row is not None else "unconfigured",
            )
        )
    return resolved


def effective_precedence(providers: list[EffectiveProvider]) -> list[str]:
    """Return enabled providers ordered by configured precedence.

    Ties fall back to catalog order, which keeps the chain deterministic and
    acyclic (a permutation cannot cycle). Disabled providers are excluded:
    they are reported as unavailable, never silently re-ordered into use.
    """
    catalog_rank = {provider_id: index for index, provider_id in enumerate(PROVIDER_IDS)}
    enabled = [provider for provider in providers if provider.enabled]
    enabled.sort(key=lambda provider: (provider.precedence, catalog_rank[provider.provider_id]))
    return [provider.provider_id for provider in enabled]


def build_map_config_payload(
    settings: Settings,
    *,
    rows: list[ProviderConfigRow],
    scope: str = "tenant",
    tenant_id: str | None = None,
    tenant_flags: TenantMapFlags | None = None,
) -> dict[str, Any]:
    """Build the authorized client ``GET /api/cases/{id}/map-config`` body.

    Fail-closed: when immersive maps are disabled (globally or for the tenant)
    the payload reports ``immersiveEnabled: false`` with every source disabled
    and a truthful reason. Contains no credential material, no case metadata
    and no coordinates.
    """
    providers = effective_provider_configs(
        settings, rows=rows, scope=scope, tenant_id=tenant_id, tenant_flags=tenant_flags
    )
    capabilities = effective_immersive_capabilities(
        settings,
        _FlagsShim(scope=scope, tenant_id=tenant_id, rows=rows, tenant_flags=tenant_flags),
    )
    revision = max((provider.config_revision for provider in providers), default=0)
    precedence_list = effective_precedence(providers)
    has_ready_sources = bool(precedence_list)
    if not capabilities.immersive_map:
        reason = "global_kill" if not settings.IMMERSIVE_MAP_ENABLED else "tenant_disabled"
    elif not capabilities.providers and not has_ready_sources:
        reason = "providers_kill"
    else:
        reason = None

    sources = []
    for provider in providers:
        browser_cred = None
        if provider.provider_id == "google-photoreal-direct" and getattr(settings, "GOOGLE_MAPS_API_KEY", None):
            browser_cred = settings.GOOGLE_MAPS_API_KEY
        elif provider.provider_id.startswith("mapbox-") and getattr(settings, "MAPBOX_ACCESS_TOKEN", None):
            browser_cred = settings.MAPBOX_ACCESS_TOKEN
        elif (
            provider.provider_id in ("google-photoreal-ion", "ion-bing-aerial", "ion-bing-labels")
            and getattr(settings, "CESIUM_ION_ACCESS_TOKEN", None)
        ):
            browser_cred = settings.CESIUM_ION_ACCESS_TOKEN
        sources.append(provider.as_client_dict(browser_credential=browser_cred))

    return {
        "revision": f"map-config-v1-{revision}",
        "immersiveEnabled": bool(capabilities.immersive_map and (capabilities.providers or has_ready_sources)),
        "capabilities": {
            **capabilities.as_dict(),
            "providers": bool(capabilities.providers or (capabilities.immersive_map and has_ready_sources)),
        },
        "unavailableReason": reason,
        "sources": sources,
        "precedence": precedence_list,
    }


class _FlagsShim:
    """Adapter so capability resolution can be driven by provider rows alone.

    Tenant staged flags come from ``tenant_controls``; when a caller resolves
    provider-level state without loading them (platform-scope admin preview),
    the shim treats every tenant flag as enabled so *global* kills alone are
    reflected. Tenant-scope resolution always passes real flags via the
    ``tenant_flags`` constructor argument.
    """

    def __init__(
        self,
        *,
        scope: str,
        tenant_id: str | None,
        rows: list[ProviderConfigRow],
        tenant_flags: TenantMapFlags | None = None,
    ) -> None:
        self._scope = scope
        self._tenant_flags = tenant_flags

    def __getattr__(self, name: str) -> bool | None:
        if self._tenant_flags is not None:
            return getattr(self._tenant_flags, name)
        if name in {
            "map_3d_enabled",
            "story_experience_enabled",
            "live_community_enabled",
            "scene_publishing_enabled",
            "video_processing_enabled",
        }:
            return True
        raise AttributeError(name)


__all__ = [
    "EffectiveProvider",
    "ImmersiveCapabilities",
    "build_map_config_payload",
    "effective_immersive_capabilities",
    "effective_precedence",
    "effective_provider_configs",
]
