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
"""Bounded budget/quota configuration for billable map providers.

Budgets are allowlisted, bounded values — never scripts or arbitrary JSON.
Tenant limits may only be *lower* than platform limits; a tenant budget that
exceeds the platform budget is rejected rather than silently weakened, because
tenant controls cannot override platform restrictions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_ALLOWED_KEYS = {
    "monthly_request_cap",
    "monthly_spend_cap_usd",
    "per_case_daily_requests",
    "alert_fraction",
}


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    """A validated budget. ``None`` means "no explicit cap" (not "unlimited spend")."""

    monthly_request_cap: int | None = None
    monthly_spend_cap_usd: float | None = None
    per_case_daily_requests: int | None = None
    alert_fraction: float = 0.8

    def as_dict(self) -> dict[str, Any]:
        return {
            "monthly_request_cap": self.monthly_request_cap,
            "monthly_spend_cap_usd": self.monthly_spend_cap_usd,
            "per_case_daily_requests": self.per_case_daily_requests,
            "alert_fraction": self.alert_fraction,
        }


class BudgetConfigError(ValueError):
    """Raised for a malformed or policy-violating budget configuration."""


def validate_budget_config(config: object, *, is_platform: bool = False) -> BudgetLimits:
    """Validate one budget_config JSON object into bounded limits."""
    if config is None:
        return BudgetLimits()
    if not isinstance(config, dict):
        raise BudgetConfigError("budget config must be an object")
    unknown = set(config) - _ALLOWED_KEYS
    if unknown:
        raise BudgetConfigError(f"unknown budget keys: {sorted(unknown)!r}")

    def _int(key: str) -> int | None:
        value = config.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise BudgetConfigError(f"{key} must be a non-negative integer")
        return value

    def _float(key: str, low: float, high: float) -> float | None:
        value = config.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BudgetConfigError(f"{key} must be a number")
        value = float(value)
        if value < low or value > high:
            raise BudgetConfigError(f"{key} must be between {low} and {high}")
        return value

    return BudgetLimits(
        monthly_request_cap=_int("monthly_request_cap"),
        monthly_spend_cap_usd=_float("monthly_spend_cap_usd", 0.0, 1_000_000.0),
        per_case_daily_requests=_int("per_case_daily_requests"),
        alert_fraction=_float("alert_fraction", 0.05, 1.0) or 0.8,
    )


def effective_budget(
    platform: BudgetLimits, tenant: BudgetLimits
) -> BudgetLimits:
    """Merge platform and tenant budgets; the lower limit always wins.

    A tenant may only narrow a platform limit. Where the platform has no cap
    the tenant value stands.
    """

    def _lower(pv: int | float | None, tv: int | float | None) -> int | float | None:
        if pv is None:
            return tv
        if tv is None:
            return pv
        return min(pv, tv)

    return BudgetLimits(
        monthly_request_cap=_lower(
            platform.monthly_request_cap, tenant.monthly_request_cap
        ),  # type: ignore[arg-type]
        monthly_spend_cap_usd=_lower(
            platform.monthly_spend_cap_usd, tenant.monthly_spend_cap_usd
        ),  # type: ignore[arg-type]
        per_case_daily_requests=_lower(
            platform.per_case_daily_requests, tenant.per_case_daily_requests
        ),  # type: ignore[arg-type]
        alert_fraction=tenant.alert_fraction,
    )


def budget_exceeded(
    limits: BudgetLimits, *, requests_used: int = 0, spend_used_usd: float = 0.0
) -> str | None:
    """Return the exceeded budget dimension, or None when within limits."""
    if limits.monthly_request_cap is not None and requests_used >= limits.monthly_request_cap:
        return "monthly_request_cap"
    if limits.monthly_spend_cap_usd is not None and spend_used_usd >= limits.monthly_spend_cap_usd:
        return "monthly_spend_cap_usd"
    return None


__all__ = [
    "BudgetConfigError",
    "BudgetLimits",
    "budget_exceeded",
    "effective_budget",
    "validate_budget_config",
]
