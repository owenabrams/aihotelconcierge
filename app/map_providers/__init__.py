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
"""Immersive-map provider/admin control plane (plan Task 12).

Modules:

- ``registry``   — the immutable source/terrain catalog, endpoint allowlists
                   and precedence validation. No engine or provider SDK imports.
- ``settings``   — effective provider/capability resolution where global kills
                   dominate tenant flags, plus the safe ``map-config`` payload.
- ``secrets``    — Secret Manager *reference* validation (never values),
                   tenant/project namespace checks and probe-error redaction.
- ``health``     — synthetic, configuration-only health evaluation with
                   redacted probe results. A configured key alone is not health.
- ``budget``     — bounded budget/quota validation; tenant limits may only be
                   lower than platform limits.

Everything here is fail-closed: missing flags, unconfigured providers and
unavailable dependencies always mean "off", never a best-effort fallback.
"""

from app.map_providers.budget import BudgetLimits, validate_budget_config
from app.map_providers.health import evaluate_provider_health
from app.map_providers.registry import (
    PROVIDER_IDS,
    MapProviderSpec,
    provider_spec,
    validate_precedence,
)
from app.map_providers.secrets import (
    SecretReference,
    redact_probe_error,
    validate_secret_reference,
)
from app.map_providers.settings import (
    build_map_config_payload,
    effective_immersive_capabilities,
    effective_provider_configs,
)

__all__ = [
    "BudgetLimits",
    "MapProviderSpec",
    "PROVIDER_IDS",
    "SecretReference",
    "build_map_config_payload",
    "effective_immersive_capabilities",
    "effective_provider_configs",
    "evaluate_provider_health",
    "provider_spec",
    "redact_probe_error",
    "validate_budget_config",
    "validate_precedence",
    "validate_secret_reference",
]
