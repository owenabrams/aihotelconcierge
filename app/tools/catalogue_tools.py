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
"""lodge_availability, price_calculator — sandbox-deterministic catalogue lookups.

Both tools read the runtime catalogue selected by `app.tools.package_matcher`.
`lodge_availability` reads the operator-managed `LodgeAvailabilityORM` data;
an unconfigured record is returned as null rather than invented availability.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_models import LodgeAvailabilityORM
from app.settings import get_settings
from app.tools.package_matcher import _normalize_month, get_package, get_packages

# ---------------------------------------------------------------------------
# lodge_availability
# ---------------------------------------------------------------------------


class LodgeAvailabilityInput(BaseModel):
    """Input for `lodge_availability`."""

    package_id: str = Field(description="Catalogue package id, e.g. 'tz-serengeti-classic-7d'.")
    month: str = Field(description="Travel month, e.g. 'jul' or 'July' (case-insensitive).")
    year: int | None = Field(default=None, description="Travel year; defaults to the next requested month.")


class LodgeSlot(BaseModel):
    """Operator-maintained availability for one lodge within a package."""

    lodge_id: str
    name: str
    park: str
    nights: int
    available_slots: int | None = Field(
        description="Configured open slots, or null when the operator has not published inventory."
    )


class LodgeAvailabilityOutput(BaseModel):
    """Per-lodge availability for a package/month/year combination."""

    package_id: str
    month: str
    year: int
    lodges: list[LodgeSlot]


def _availability_year(month: str, year: int | None) -> int:
    """Resolve an omitted year to the next calendar occurrence of *month*."""
    now = datetime.now(timezone.utc)
    if year is not None:
        if year < now.year:
            raise ValueError("availability year cannot be in the past")
        return year
    month_number = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec").index(month) + 1
    return now.year + (month_number < now.month)


async def _availability_from_db(
    package: dict[str, Any], month: str, year: int, db: AsyncSession
) -> list[LodgeSlot]:
    """Read only rows belonging to the package's tenant and active lodges."""
    lodges = list(package.get("lodges") or [])
    lodge_ids = [str(lodge.get("id")) for lodge in lodges if lodge.get("id")]
    if not lodge_ids:
        return []
    company_id = package.get("company_id")
    rows = (await db.execute(select(LodgeAvailabilityORM).where(
        LodgeAvailabilityORM.lodge_id.in_(lodge_ids),
        LodgeAvailabilityORM.month == month,
        LodgeAvailabilityORM.year == year,
    ))).scalars().all()
    inventory = {row.lodge_id: row.available_slots for row in rows}
    from app.admin_models import LodgeORM
    active_stmt = select(LodgeORM.id).where(LodgeORM.id.in_(lodge_ids), LodgeORM.is_active.is_(True))
    if company_id:
        active_stmt = active_stmt.where(LodgeORM.company_id == company_id)
    active_ids = set((await db.execute(active_stmt)).scalars().all())
    return [
        LodgeSlot(
            lodge_id=lodge_id,
            name=str(lodge.get("name") or ""),
            park=str(lodge.get("park") or ""),
            nights=int(lodge.get("nights") or 0),
            available_slots=inventory.get(lodge_id),
        )
        for lodge in lodges
        if (lodge_id := str(lodge.get("id") or "")) in active_ids
    ]


async def lodge_availability(
    package_id: str,
    month: str,
    year: int | None = None,
    db: AsyncSession | None = None,
) -> LodgeAvailabilityOutput:
    """Read configured operator inventory; unconfigured slots are returned as null."""
    package = get_package(package_id)
    if package is None:
        raise ValueError(f"Unknown package_id: {package_id!r}")
    normalized_month = _normalize_month(month)
    if normalized_month is None:
        raise ValueError(f"Unknown month: {month!r}")
    target_year = _availability_year(normalized_month, year)
    if db is not None:
        slots = await _availability_from_db(package, normalized_month, target_year, db)
    else:
        from app.db import get_session_factory
        session_factory = get_session_factory()
        async with session_factory() as session:
            slots = await _availability_from_db(package, normalized_month, target_year, session)
    return LodgeAvailabilityOutput(package_id=package_id, month=normalized_month, year=target_year, lodges=slots)


async def lodge_availability_tool(
    package_id: str, month: str, year: int | None = None
) -> LodgeAvailabilityOutput:
    """Read operator-configured lodge slots before discussing availability.

    A null ``available_slots`` is unconfigured inventory, not availability; ask
    the operator to confirm it rather than promising a room.
    """
    return await lodge_availability(package_id, month, year)


# Agent tools are registered by function identity/`__name__` (see
# `_function_tool_declarations.get_callable_name`), and the planning persona
# prompt / eval fixtures both reference the tool by the name
# "lodge_availability" — so this wrapper keeps that exact advertised name.
lodge_availability_tool.__name__ = "lodge_availability"


# ---------------------------------------------------------------------------
# price_calculator
# ---------------------------------------------------------------------------

# Fixed per-person prices for optional extras that clients may add on top of a
# package (balloon safaris, spa treatments, etc.). Anything not listed here
# still gets a stable, deterministic per-person price so the tool never fails
# on an unrecognised (but plausible) extra string.
_EXTRAS_CATALOG_USD: dict[str, int] = {
    "balloon_safari": 550,
    "private_guide_upgrade": 300,
    "spa_treatment": 120,
    "sunset_dhow_cruise": 90,
    "spice_tour": 60,
    "extra_night": 350,
}
_DEFAULT_EXTRA_USD = 150


def extra_night_unit_price_usd() -> float:
    """Per-traveler USD rate for one additional night, from `_EXTRAS_CATALOG_USD`.

    Public accessor so `proposal_generator.compute_adjusted_pricing` can price
    `ProposalAdjustments.extra_nights` using the same rate `price_calculator`
    would use if `"extra_night"` were passed as a named `extras` entry,
    without reaching into this module's private pricing table directly.
    """
    return float(_EXTRAS_CATALOG_USD["extra_night"])


class PriceCalculatorInput(BaseModel):
    """Input for `price_calculator`."""

    package_id: str = Field(description="Catalogue package id.")
    party_size: int = Field(gt=0, description="Number of travelers to price for.")
    month: str = Field(description="Travel month, e.g. 'jul' or 'July' (case-insensitive).")
    extras: list[str] = Field(
        default_factory=list,
        description=(
            "Optional add-ons, e.g. ['balloon_safari']. Unknown extras are priced at a "
            "stable default rather than rejected."
        ),
    )


class ExtraLineItem(BaseModel):
    """One priced extra/add-on line item."""

    name: str
    unit_price_usd: float
    total_usd: float


class PriceCalculatorOutput(BaseModel):
    """Itemised price breakdown for a package + party size + month + extras."""

    package_id: str
    party_size: int
    month: str
    base_usd: float = Field(description="price_usd * party_size, before seasonal adjustment.")
    seasonal_multiplier: float
    subtotal_usd: float = Field(description="base_usd * seasonal_multiplier.")
    extras: list[ExtraLineItem]
    total_usd: float = Field(description="subtotal_usd + sum(extras).")
    deposit_pct: float
    deposit_usd: float
    package_name: str | None = Field(default=None, description="Human-readable package title.")
    duration_days: int | None = Field(default=None, description="Catalogue duration in days.")
    per_person_usd: float | None = Field(default=None, description="Effective per-person rate for the quoted month.")
    parks: list[str] = Field(default_factory=list, description="Parks included in this package.")
    includes: list[str] = Field(default_factory=list, description="Catalogue inclusions.")


def calculate_package_price(
    package: dict[str, Any],
    party_size: int,
    month: str,
    extras: list[str] | None = None,
    *,
    deposit_pct: float | None = None,
) -> PriceCalculatorOutput:
    """Price an already-resolved package without consulting global catalogue state.

    Request handlers that have loaded a package from the tenant database must
    keep using that exact package for the rest of proposal generation. Looking
    it up again through ``get_package`` can select a stale process-global cache
    populated by another app lifespan or tenant. Agent-facing callers continue
    to use ``price_calculator`` below, which resolves a package first and then
    delegates here.
    """
    package_id = str(package.get("id", ""))
    normalized_month = _normalize_month(month) or month.strip().lower()
    price_usd = float(package.get("price_usd", 0))
    base_usd = price_usd * party_size

    seasonal_multipliers: dict[str, float] = package.get("seasonal_multipliers", {})
    seasonal_multiplier = float(seasonal_multipliers.get(normalized_month, 1.0))
    subtotal_usd = base_usd * seasonal_multiplier

    extra_items: list[ExtraLineItem] = []
    for extra in extras or []:
        key = extra.strip().lower()
        unit_price = float(_EXTRAS_CATALOG_USD.get(key, _DEFAULT_EXTRA_USD))
        extra_total = unit_price * party_size
        extra_items.append(
            ExtraLineItem(name=extra, unit_price_usd=unit_price, total_usd=extra_total)
        )

    extras_total = sum(item.total_usd for item in extra_items)
    total_usd = subtotal_usd + extras_total
    effective_deposit_pct = float(
        get_settings().DEPOSIT_PCT if deposit_pct is None else deposit_pct
    )

    return PriceCalculatorOutput(
        package_id=package_id,
        party_size=party_size,
        month=normalized_month,
        base_usd=base_usd,
        seasonal_multiplier=seasonal_multiplier,
        subtotal_usd=subtotal_usd,
        extras=extra_items,
        total_usd=total_usd,
        deposit_pct=effective_deposit_pct,
        deposit_usd=total_usd * effective_deposit_pct / 100.0,
        package_name=package.get("name"),
        duration_days=package.get("duration_days"),
        per_person_usd=round(total_usd / max(1, party_size), 2),
        parks=list(package.get("parks") or []),
        includes=list(package.get("includes") or []),
    )


async def price_calculator(
    package_id: str, party_size: int, month: str, extras: list[str] | None = None
) -> PriceCalculatorOutput:
    """Compute an itemised price quote for a package, party size, month, and optional extras.

    Use this tool when drafting or updating a proposal, or when the client
    asks "how much would it cost for X people in Y month". Applies the
    package's seasonal price multiplier for the given month (1.0 if the month
    has no listed multiplier), adds any optional extras at their catalogue
    (or stable default) per-person price, and computes the required deposit
    using the catalogue policy's `deposit_pct` (falling back to
    `settings.DEPOSIT_PCT` if the catalogue has no policy block).

    Args:
        package_id: Catalogue package id.
        party_size: Number of travelers (must be > 0).
        month: Travel month, e.g. 'jul' or 'July'.
        extras: Optional list of add-on identifiers, e.g. ['balloon_safari'].

    Returns:
        `PriceCalculatorOutput` with the full itemised breakdown.

    Raises:
        ValueError: If `package_id` is not found in the catalogue.
    """
    package = get_package(package_id)
    if package is None:
        valid_ids = [p.get("id") for p in get_packages() if p.get("id")]
        raise ValueError(f"Unknown package_id: {package_id!r}. Valid options: {valid_ids}")

    from app.tools.package_matcher import load_catalogue

    catalogue = load_catalogue()
    policy = catalogue.get("policy", {})
    deposit_pct = float(policy.get("deposit_pct", get_settings().DEPOSIT_PCT))
    return calculate_package_price(
        package,
        party_size,
        month,
        extras,
        deposit_pct=deposit_pct,
    )


async def list_catalogue_packages() -> list[dict[str, Any]]:
    """Return every active safari package in the outfitter's live catalogue.

    Always call this before quoting prices, tiers, durations, parks, or best months
    so you never invent or misstate a package from memory.
    """
    out: list[dict[str, Any]] = []
    for p in get_packages():
        out.append(
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "country": p.get("country"),
                "tier": p.get("tier"),
                "duration_days": p.get("duration_days"),
                "price_usd": p.get("price_usd"),
                "price_basis": p.get("price_basis", "per_person_sharing"),
                "parks": list(p.get("parks") or []),
                "best_months": list(p.get("best_months") or []),
                "includes": list(p.get("includes") or []),
                "itinerary_status": p.get("itinerary_status") or "published",
            }
        )
    return out


async def get_package_details(package_id: str) -> dict[str, Any]:
    """Return full authoritative details for one safari package by id.

    Includes pricing, seasonal multipliers, day-by-day itinerary, lodges,
    inclusions, exclusions, and best months.
    """
    package = get_package(package_id)
    if package is None:
        valid_ids = [p.get("id") for p in get_packages() if p.get("id")]
        raise ValueError(f"Unknown package_id: {package_id!r}. Valid options: {valid_ids}")
    return {
        "id": package.get("id"),
        "name": package.get("name"),
        "country": package.get("country"),
        "tier": package.get("tier"),
        "duration_days": package.get("duration_days"),
        "price_usd": package.get("price_usd"),
        "price_basis": package.get("price_basis", "per_person_sharing"),
        "seasonal_multipliers": dict(package.get("seasonal_multipliers") or {}),
        "parks": list(package.get("parks") or []),
        "lodges": list(package.get("lodges") or []),
        "itinerary": list(package.get("itinerary") or []),
        "includes": list(package.get("includes") or []),
        "excludes": list(package.get("excludes") or []),
        "best_months": list(package.get("best_months") or []),
        "itinerary_status": package.get("itinerary_status") or "published",
    }
