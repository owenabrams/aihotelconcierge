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
"""Synthetic, configuration-only provider health evaluation.

A configured key alone is not health. Server-side health combines:

- global admission switches (settings) — off means *unavailable*, with a reason;
- tenant/provider enablement;
- whether a required secret reference is present and structurally valid;
- entitlement/approval status recorded on the config row.

Actual client first-frame/tile errors and the circuit breaker live with the
renderers (Task 7 client); the control plane never performs outbound provider
requests here. Probe actions (admin route) only validate configuration and
record a redacted result category.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.map_providers.registry import provider_spec
from app.map_providers.secrets import SecretReferenceError, parse_secret_reference


@dataclass(frozen=True, slots=True)
class ProviderHealthState:
    """Non-secret health result safe to serialize to an authorized admin UI."""

    provider_id: str
    status: str
    """ready | unavailable | unknown"""
    reason: str | None
    checked_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "status": self.status,
            "reason": self.reason,
            "checked_at": self.checked_at,
        }


def evaluate_provider_health(
    *,
    provider_id: str,
    global_providers_enabled: bool,
    row_enabled: bool,
    secret_reference: str | None,
    entitlement_status: str,
    last_probe_status: str | None = None,
    has_browser_env_key: bool = False,
) -> ProviderHealthState:
    """Evaluate one provider's configuration health. No outbound calls.

    ``last_probe_status`` is the redacted category recorded by the last admin
    probe action (``ok`` | ``invalid_reference`` | ``probe_failed``); a failed
    probe keeps the provider ``unavailable`` until a later successful probe.
    """
    spec = provider_spec(provider_id)
    now = datetime.now(timezone.utc).isoformat()
    if spec is None:
        return ProviderHealthState(provider_id, "unavailable", "unknown_provider", now)
    if not global_providers_enabled:
        return ProviderHealthState(
            provider_id, "unavailable", "global_provider_kill_active", now
        )
    if not row_enabled:
        return ProviderHealthState(provider_id, "unavailable", "disabled_by_admin", now)
    if last_probe_status in {"invalid_reference", "probe_failed"}:
        return ProviderHealthState(provider_id, "unavailable", f"probe_{last_probe_status}", now)
    if spec.requires_secret_reference and not secret_reference and not has_browser_env_key:
        return ProviderHealthState(provider_id, "unavailable", "secret_reference_missing", now)
    if secret_reference:
        try:
            parse_secret_reference(secret_reference)
        except SecretReferenceError as exc:
            return ProviderHealthState(provider_id, "unavailable", f"invalid_reference: {exc}", now)
    if spec.requires_entitlement and entitlement_status != "approved" and not has_browser_env_key and spec.credential_kind != "none":
        return ProviderHealthState(
            provider_id, "unavailable", f"entitlement_{entitlement_status or 'unconfigured'}", now
        )
    return ProviderHealthState(provider_id, "ready", None, now)


__all__ = ["ProviderHealthState", "evaluate_provider_health"]
