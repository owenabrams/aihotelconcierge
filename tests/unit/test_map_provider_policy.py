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
"""Table-driven policy tests for the immersive-map provider control plane.

Covers: catalog completeness, precedence validity, secret-reference namespace
and project rules, probe-error redaction, health evaluation categories,
budget validation with platform-dominance, and effective config resolution
where global kills always dominate tenant flags.
"""

from __future__ import annotations

import pytest

from app.map_providers import budget as budget_module
from app.map_providers.health import evaluate_provider_health
from app.map_providers.registry import (
    PRESET_IDS,
    PROVIDER_IDS,
    TERRAIN_IDS,
    PrecedenceError,
    provider_spec,
    validate_precedence,
)
from app.map_providers.secrets import (
    SecretReferenceError,
    parse_secret_reference,
    redact_probe_error,
    validate_secret_reference,
)
from app.map_providers.settings import (
    build_map_config_payload,
    effective_immersive_capabilities,
    effective_precedence,
    effective_provider_configs,
)
from app.settings import Settings

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class Row:
    """Minimal stand-in for MapProviderConfigORM."""

    def __init__(
        self,
        provider_id: str,
        *,
        scope: str = "tenant",
        tenant_id: str | None = "tenant-a",
        precedence: int = 0,
        enabled: bool = True,
        secret_reference: str | None = None,
        entitlement_status: str = "unconfigured",
        config_revision: int = 1,
        last_probe_status: str | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.scope = scope
        self.tenant_id = tenant_id
        self.precedence = precedence
        self.enabled = enabled
        self.secret_reference = secret_reference
        self.entitlement_status = entitlement_status
        self.config_revision = config_revision
        self.last_probe_status = last_probe_status


class Flags:
    def __init__(self, **values: bool | None) -> None:
        self.story_experience_enabled = values.get("story_experience_enabled", True)
        self.map_3d_enabled = values.get("map_3d_enabled", True)
        self.live_community_enabled = values.get("live_community_enabled", False)
        self.scene_publishing_enabled = values.get("scene_publishing_enabled", False)
        self.video_processing_enabled = values.get("video_processing_enabled", False)


def _global_settings(**overrides: bool) -> Settings:
    settings = Settings(
        STORY_EXPERIENCE_ENABLED=overrides.get("story", True),
        IMMERSIVE_MAP_ENABLED=overrides.get("immersive", True),
        IMMERSIVE_MAP_PROVIDERS_ENABLED=overrides.get("providers", True),
        IMMERSIVE_MAP_TERRAIN_ENABLED=overrides.get("terrain", True),
        LIVE_COMMUNITY_ENABLED=overrides.get("live", True),
        SCENE_PUBLISHING_ENABLED=overrides.get("scenes", True),
        VIDEO_PROCESSING_ENABLED=overrides.get("video", True),
    )
    return settings


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def test_catalog_covers_every_client_source_and_terrain() -> None:
    assert len(PROVIDER_IDS) == 10
    assert len(set(PROVIDER_IDS)) == 10
    for provider_id in PROVIDER_IDS:
        assert provider_spec(provider_id) is not None
    assert len(TERRAIN_IDS) == 4 and len(set(TERRAIN_IDS)) == 4
    assert len(PRESET_IDS) == 10 and len(set(PRESET_IDS)) == 10


def test_precedence_must_be_an_acyclic_permutation() -> None:
    ordered = validate_precedence(["google-photoreal-direct", "mapbox-globe", "osm-standard"])
    assert ordered[0] == "google-photoreal-direct"
    with pytest.raises(PrecedenceError):
        validate_precedence(["unknown-provider"])
    with pytest.raises(PrecedenceError):
        validate_precedence(["mapbox-globe", "mapbox-globe"])


# ---------------------------------------------------------------------------
# Secret references — references only, never values
# ---------------------------------------------------------------------------


def test_secret_reference_shape() -> None:
    parsed = parse_secret_reference(
        "projects/safari-prod/secrets/map-tenant-a-google-direct/versions/3"
    )
    assert parsed.project == "safari-prod"
    assert parsed.version == "3"
    # Display form never includes the version suffix or any value.
    assert parsed.display() == "projects/safari-prod/secrets/map-tenant-a-google-direct"


@pytest.mark.parametrize(
    "reference",
    [
        "",
        "not-a-reference",
        "projects/UPPER/secrets/x/versions/1",
        "projects/safari-prod/secrets/../evil/versions/1",
    ],
)
def test_malformed_secret_references_rejected(reference: str) -> None:
    with pytest.raises(SecretReferenceError):
        parse_secret_reference(reference)


def test_tenant_cannot_reference_another_tenants_secret() -> None:
    with pytest.raises(SecretReferenceError, match="namespace"):
        validate_secret_reference(
            "projects/safari-prod/secrets/map-tenant-b-google-direct/versions/1",
            scope="tenant",
            tenant_id="tenant-a",
            allowed_projects=["safari-prod"],
        )


def test_unapproved_project_rejected_and_empty_allowlist_fails_closed() -> None:
    with pytest.raises(SecretReferenceError, match="allowlist"):
        validate_secret_reference(
            "projects/other-project/secrets/map-tenant-a-x/versions/1",
            scope="tenant",
            tenant_id="tenant-a",
            allowed_projects=["safari-prod"],
        )
    with pytest.raises(SecretReferenceError):
        validate_secret_reference(
            "projects/safari-prod/secrets/map-tenant-a-x/versions/1",
            scope="tenant",
            tenant_id="tenant-a",
            allowed_projects=[],
        )


def test_probe_errors_are_redacted() -> None:
    message = (
        "probe failed for projects/safari-prod/secrets/map-tenant-a-k/versions/1"
        " key=AIzaSyD-1234567890abcdefghij"
    )
    redacted = redact_probe_error(message)
    assert "AIzaSyD" not in redacted
    assert "[REDACTED]" in redacted
    assert len(redacted) <= 500


# ---------------------------------------------------------------------------
# Health — a configured key alone is not health
# ---------------------------------------------------------------------------


def test_health_requires_entitlement_and_reference() -> None:
    state = evaluate_provider_health(
        provider_id="google-photoreal-direct",
        global_providers_enabled=True,
        row_enabled=True,
        secret_reference=None,
        entitlement_status="approved",
    )
    assert state.status == "unavailable" and state.reason == "secret_reference_missing"

    state = evaluate_provider_health(
        provider_id="google-photoreal-direct",
        global_providers_enabled=True,
        row_enabled=True,
        secret_reference="projects/safari-prod/secrets/map-tenant-a-k/versions/1",
        entitlement_status="pending",
    )
    assert state.status == "unavailable" and state.reason == "entitlement_pending"

    state = evaluate_provider_health(
        provider_id="google-photoreal-direct",
        global_providers_enabled=True,
        row_enabled=True,
        secret_reference="projects/safari-prod/secrets/map-tenant-a-k/versions/1",
        entitlement_status="approved",
    )
    assert state.status == "ready" and state.reason is None


def test_health_failures_and_kills() -> None:
    state = evaluate_provider_health(
        provider_id="mapbox-globe",
        global_providers_enabled=False,
        row_enabled=True,
        secret_reference="projects/safari-prod/secrets/map-tenant-a-k/versions/1",
        entitlement_status="approved",
    )
    assert state.reason == "global_provider_kill_active"

    state = evaluate_provider_health(
        provider_id="mapbox-globe",
        global_providers_enabled=True,
        row_enabled=False,
        secret_reference=None,
        entitlement_status="approved",
    )
    assert state.reason == "disabled_by_admin"

    state = evaluate_provider_health(
        provider_id="mapbox-globe",
        global_providers_enabled=True,
        row_enabled=True,
        secret_reference="projects/safari-prod/secrets/map-tenant-a-k/versions/1",
        entitlement_status="approved",
        last_probe_status="probe_failed",
    )
    assert state.status == "unavailable"


def test_non_entitlement_sources_need_no_reference() -> None:
    state = evaluate_provider_health(
        provider_id="osm-standard",
        global_providers_enabled=True,
        row_enabled=True,
        secret_reference=None,
        entitlement_status="unconfigured",
    )
    assert state.status == "ready"


# ---------------------------------------------------------------------------
# Budgets — tenant limits may only be lower than platform limits
# ---------------------------------------------------------------------------


def test_budget_validation_bounds() -> None:
    with pytest.raises(budget_module.BudgetConfigError):
        budget_module.validate_budget_config({"monthly_request_cap": -5})
    with pytest.raises(budget_module.BudgetConfigError):
        budget_module.validate_budget_config({"shaders": "arbitrary"})
    limits = budget_module.validate_budget_config({"monthly_request_cap": 1000})
    assert limits.monthly_request_cap == 1000


def test_effective_budget_takes_the_lower_limit() -> None:
    platform = budget_module.BudgetLimits(monthly_request_cap=10_000, monthly_spend_cap_usd=100.0)
    tenant = budget_module.BudgetLimits(monthly_request_cap=2_000)
    effective = budget_module.effective_budget(platform, tenant)
    assert effective.monthly_request_cap == 2_000
    assert effective.monthly_spend_cap_usd == 100.0
    # Tenant can never raise a platform limit.
    raised = budget_module.effective_budget(
        platform, budget_module.BudgetLimits(monthly_request_cap=99_999)
    )
    assert raised.monthly_request_cap == 10_000


def test_budget_exceeded_dimensions() -> None:
    limits = budget_module.BudgetLimits(monthly_request_cap=10, monthly_spend_cap_usd=5.0)
    assert budget_module.budget_exceeded(limits, requests_used=11) == "monthly_request_cap"
    assert budget_module.budget_exceeded(limits, spend_used_usd=6.0) == "monthly_spend_cap_usd"
    assert budget_module.budget_exceeded(limits, requests_used=5, spend_used_usd=1.0) is None


# ---------------------------------------------------------------------------
# Effective capabilities and map-config payload — global dominates tenant
# ---------------------------------------------------------------------------


def test_global_kills_dominate_tenant_flags() -> None:
    flags = Flags(story_experience_enabled=True, map_3d_enabled=True)
    assert effective_immersive_capabilities(_global_settings(), flags).providers is True

    caps = effective_immersive_capabilities(
        _global_settings(immersive=False), flags
    )
    assert caps.immersive_map is False and caps.providers is False

    caps = effective_immersive_capabilities(
        _global_settings(live=False), Flags(live_community_enabled=True)
    )
    assert caps.live_community is False


def test_absent_tenant_flags_mean_disabled() -> None:
    caps = effective_immersive_capabilities(
        _global_settings(),
        Flags(story_experience_enabled=None, map_3d_enabled=None),
    )
    assert caps.immersive_map is False


def test_effective_configs_cover_every_provider_and_fail_closed() -> None:
    providers = effective_provider_configs(
        _global_settings(), rows=[], scope="tenant", tenant_id="tenant-a"
    )
    assert [provider.provider_id for provider in providers] == list(PROVIDER_IDS)
    assert all(provider.health == "unavailable" for provider in providers)


def test_enabled_ready_providers_form_precedence_order() -> None:
    mapbox = Row(
        "mapbox-globe",
        precedence=2,
        secret_reference="projects/safari-prod/secrets/map-tenant-a-mb/versions/1",
    )
    google = Row(
        "google-photoreal-direct",
        precedence=1,
        entitlement_status="approved",
        secret_reference="projects/safari-prod/secrets/map-tenant-a-g/versions/1",
    )
    rows = [mapbox, google, Row("offline-story", precedence=0)]
    providers = effective_provider_configs(
        _global_settings(), rows=rows, scope="tenant", tenant_id="tenant-a"
    )
    assert effective_precedence(providers) == [
        "offline-story",
        "google-photoreal-direct",
        "mapbox-globe",
    ]


def test_map_config_payload_is_credential_free_and_fail_closed() -> None:
    google = Row(
        "google-photoreal-direct",
        entitlement_status="approved",
        secret_reference="projects/safari-prod/secrets/map-tenant-a-g/versions/1",
    )
    rows = [google]
    payload = build_map_config_payload(
        _global_settings(), rows=rows, scope="tenant", tenant_id="tenant-a"
    )
    assert payload["immersiveEnabled"] is True
    assert "secret_reference" not in str(payload)
    # Global kill off: everything disabled with a truthful reason.
    killed = build_map_config_payload(
        _global_settings(immersive=False), rows=rows, scope="tenant", tenant_id="tenant-a"
    )
    assert killed["immersiveEnabled"] is False
    assert killed["unavailableReason"] == "global_kill"
    assert all(source["enabled"] is False for source in killed["sources"])
