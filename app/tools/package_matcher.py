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
"""match_packages: deterministic scoring of TripPreferences against the tour catalogue.

Loads `app/profiles/tour_catalogue.json` once (module-level cache, override-able
for tests via `load_catalogue(path=...)` / `set_catalogue_path()`), scores every
package against a `TripPreferences`-shaped input with a pure, deterministic
function (`score_package`), and exposes `match_packages` — an async function
suitable for wrapping in an ADK `FunctionTool` — that returns the top-N scored
packages with human-readable reasons.

The package list itself is served either from that JSON file or, when a DB
session is available, from the admin tables via `set_db_catalogue()` (see
`app.catalogue_db`); `get_packages()` / `get_package()` stay synchronous by
consuming pre-loaded DB dicts, falling back to the JSON file otherwise.

Scoring rubric (plan §2.7 / §2.12), max 100 points:
    - budget fit: 0-40
    - travel_month in package.best_months: 0-25
    - duration proximity to package.duration_days: 0-15
    - interest / park keyword overlap: 0-15
    - tier preference match: 0-5
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.tools._internal_client import case_id_from_context, internal_request

logger = logging.getLogger(__name__)

_DEFAULT_CATALOGUE_PATH = (
    Path(__file__).resolve().parent.parent / "profiles" / "tour_catalogue.json"
)

# Module-level override for the catalogue path, primarily used by tests so they
# can point `match_packages` at a small fixture catalogue without monkeypatching
# internals. `load_catalogue()` is `lru_cache`d, so changing the path clears the
# cache via `load_catalogue.cache_clear()`.
_catalogue_path: Path = _DEFAULT_CATALOGUE_PATH


def set_catalogue_path(path: str | Path) -> None:
    """Point the module at a different catalogue file (e.g. a test fixture).

    Clears the cached catalogue so the next `load_catalogue()` call re-reads
    from the new path.
    """
    global _catalogue_path
    _catalogue_path = Path(path)
    load_catalogue.cache_clear()


def reset_catalogue_path() -> None:
    """Restore the default `app/profiles/tour_catalogue.json` catalogue path."""
    set_catalogue_path(_DEFAULT_CATALOGUE_PATH)


@lru_cache(maxsize=1)
def load_catalogue() -> dict[str, Any]:
    """Load and cache the tour catalogue JSON from the currently configured path.

    Cached at module level (`lru_cache`) since the catalogue file does not
    change at runtime. Call `set_catalogue_path()` (tests) to point at a
    different file — this clears the cache automatically.
    """
    with open(_catalogue_path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# DB-backed catalogue override
# ---------------------------------------------------------------------------
#
# `get_packages_from_db()` / `get_package_from_db()` in `app.catalogue_db` are
# async, but the callers of `get_packages()` / `get_package()` here are
# synchronous (`rank_packages`, `match_packages`, the agent tool chain). To
# bridge that without forcing the whole tool chain async, a caller that holds
# an `AsyncSession` (e.g. `internal_create_proposal` in `fast_api_app.py`) loads
# the DB packages itself and pre-seeds them here via `set_db_catalogue()`. The
# accessors below then serve those pre-loaded dicts synchronously, falling back
# to the JSON file when nothing is seeded. A custom catalogue path (tests) always
# wins over the DB override so existing `set_catalogue_path()` tests are unchanged.
_db_packages: list[dict[str, Any]] | None = None
_db_packages_by_id: dict[str, dict[str, Any]] | None = None


def set_db_catalogue(packages: list[dict[str, Any]]) -> None:
    """Pre-load DB packages for use by `get_packages()` / `get_package()`.

    Call this from an async context that holds a live `AsyncSession` —
    typically `packages = await get_packages_from_db(company_id, session)` then
    `set_db_catalogue(packages)` — before the synchronous agent tool chain runs.
    The override is ignored when a custom catalogue path is set (tests).
    """
    global _db_packages, _db_packages_by_id
    _db_packages = list(packages)
    _db_packages_by_id = {p["id"]: p for p in packages}


def clear_db_catalogue() -> None:
    """Clear pre-loaded DB packages, falling back to the JSON catalogue file."""
    global _db_packages, _db_packages_by_id
    _db_packages = None
    _db_packages_by_id = None


async def refresh_db_catalogue(company_id: str, session: AsyncSession) -> None:
    """Reload the module-level catalogue cache from the database.

    Call this from an async admin route right after a package mutation commits
    (create / update / delete / lodge or transport reassignment) so the
    synchronous agent tool chain — `get_packages()` / `get_package()` — serves
    the freshly edited catalogue without a process restart. Encapsulates the
    manual `get_packages_from_db()` + `set_db_catalogue()` seeding pair so every
    mutation site applies it uniformly; the `app.catalogue_db` import is
    deferred into the body to avoid a circular import at module load time.
    """
    from app.catalogue_db import get_discovery_packages_from_db

    packages = await get_discovery_packages_from_db(company_id, session)
    set_db_catalogue(packages)


def get_packages() -> list[dict[str, Any]]:
    """Return the `packages` list from the currently loaded catalogue.

    Precedence: a custom catalogue path (tests) always wins; otherwise
    DB-seeded packages (see `set_db_catalogue()`); otherwise the JSON file.
    """
    if _catalogue_path != _DEFAULT_CATALOGUE_PATH:
        return load_catalogue().get("packages", [])
    if _db_packages is not None:
        return _db_packages
    return load_catalogue().get("packages", [])


def get_package(package_id: str) -> dict[str, Any] | None:
    """Look up a single package dict by id, or `None` if not found.

    When DB packages are seeded this is an O(1) dict lookup; otherwise it scans
    the JSON catalogue list. A custom catalogue path (tests) always reads from
    the file.
    """
    if _catalogue_path != _DEFAULT_CATALOGUE_PATH:
        for package in load_catalogue().get("packages", []):
            if package.get("id") == package_id:
                return package
        return None
    if _db_packages_by_id is not None:
        return _db_packages_by_id.get(package_id)
    for package in load_catalogue().get("packages", []):
        if package.get("id") == package_id:
            return package
    return None


# ---------------------------------------------------------------------------
# I/O models
# ---------------------------------------------------------------------------


class TripPreferencesInput(BaseModel):
    """Trip preferences used to score packages. Mirrors `app.state_schema.TripPreferences`.

    All fields are optional so the matcher degrades gracefully (e.g. during
    early qualifying conversation before every preference is known) — missing
    fields simply score their category as 0 rather than raising.
    """

    party_size: int | None = Field(default=None, description="Number of travelers.")
    budget_usd: int | None = Field(
        default=None, description="Total budget in USD for the whole party."
    )
    travel_month: str | None = Field(
        default=None,
        description="Intended travel month, e.g. 'jul' or 'July' (case-insensitive).",
    )
    interests: list[str] = Field(
        default_factory=list,
        description="Free-text interests/keywords, e.g. ['gorillas', 'beach', 'wildlife'].",
    )
    duration_days: int | None = Field(default=None, description="Desired trip length in days.")
    tier: str | None = Field(
        default=None,
        description="Preferred tier: 'budget', 'classic', or 'luxury' (case-insensitive).",
    )


class PackageMatch(BaseModel):
    """One scored discovery result, including its offerability state."""

    package: dict[str, Any] = Field(description="The full catalogue package dict.")
    score: float = Field(description="Total match score, 0-100.")
    reasons: list[str] = Field(description="Human-readable reasons explaining the score.")
    discovery_status: str = Field(
        default="preliminary",
        description="`offerable` for published packages, otherwise `preliminary`.",
    )
    preliminary_message: str | None = Field(
        default=None,
        description="Required client-facing confirmation notice for preliminary options.",
    )


class MatchPackagesOutput(BaseModel):
    """Top-N scored packages, best match first."""

    matches: list[PackageMatch]


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

_MONTH_ALIASES: dict[str, str] = {
    "january": "jan",
    "february": "feb",
    "march": "mar",
    "april": "apr",
    "may": "may",
    "june": "jun",
    "july": "jul",
    "august": "aug",
    "september": "sep",
    "sept": "sep",
    "october": "oct",
    "november": "nov",
    "december": "dec",
}


def _normalize_month(month: str | None) -> str | None:
    """Normalize a free-text month to its 3-letter lowercase abbreviation."""
    if not month:
        return None
    key = month.strip().lower()
    if key in _MONTH_ALIASES:
        return _MONTH_ALIASES[key]
    if len(key) >= 3 and key[:3] in _MONTH_ALIASES.values():
        return key[:3]
    return key


def _score_budget(
    budget_usd: int | None, party_size: int | None, price_usd: float
) -> tuple[float, str | None]:
    """Score budget fit (0-40). Party-adjusted total price vs. per-person budget cap.

    `budget_usd` is treated as the total party budget (matching
    `TripPreferences.budget_usd` semantics). If `party_size` is unknown, one
    traveler is assumed. Within budget scores highest; the further over
    budget, the lower the score (floor 0); slightly under budget still scores
    well since there is room for extras.
    """
    if budget_usd is None:
        return 0.0, None
    party = party_size or 1
    total_price = price_usd * party
    if total_price <= budget_usd:
        # Reward being close to (but under) budget: full 40 at >=90% utilized.
        utilization = total_price / budget_usd if budget_usd else 0
        points = 30.0 + 10.0 * min(utilization, 1.0)
        return points, f"within budget (${total_price:,.0f} of ${budget_usd:,.0f})"
    over_ratio = (total_price - budget_usd) / budget_usd
    points = max(0.0, 40.0 - over_ratio * 80.0)
    return points, f"over budget by ${total_price - budget_usd:,.0f}"


def _score_month(travel_month: str | None, best_months: list[str]) -> tuple[float, str | None]:
    """Score travel month match against `best_months` (0-25)."""
    normalized = _normalize_month(travel_month)
    if normalized is None:
        return 0.0, None
    if normalized in [m.lower() for m in best_months]:
        return 25.0, f"{normalized} is a best month for this package"
    return 0.0, f"{normalized} is outside the recommended travel window"


def _score_duration(duration_days: int | None, package_duration: int) -> tuple[float, str | None]:
    """Score duration proximity (0-15): full points on exact match, decaying with distance."""
    if duration_days is None:
        return 0.0, None
    diff = abs(duration_days - package_duration)
    if diff == 0:
        return 15.0, f"exact duration match ({package_duration} days)"
    points = max(0.0, 15.0 - diff * 3.0)
    if points <= 0:
        return 0.0, f"duration differs by {diff} days"
    return points, f"duration close ({package_duration} vs requested {duration_days} days)"


_INTEREST_ALIASES: dict[str, tuple[str, ...]] = {
    "maasai": ("masai", "maasai"),
    "masai mara": ("masai mara", "maasai mara"),
    "maasai mara": ("masai mara", "maasai mara"),
    "gorillas": ("gorilla",),
    "gorilla": ("gorilla",),
    "chimpanzees": ("chimp", "chimpanzee"),
    "chimps": ("chimp", "chimpanzee"),
    "great_migration": ("migration", "serengeti", "masai mara"),
    "ngorongoro_crater": ("ngorongoro", "crater"),
    "hot_air_balloon": ("balloon",),
    "beach": ("zanzibar", "beach", "coast"),
    "big_five": ("serengeti", "masai mara", "ngorongoro", "tarangire"),
    "tree_climbing_lions": ("ishasha", "manyara", "lion"),
}


def _score_interests(interests: list[str], package: dict[str, Any]) -> tuple[float, str | None]:
    """Score interest/park/country keyword overlap (0-15).

    Compares free-text interests against the package name, country, parks,
    lodge names, and includes list (case-insensitive substring or synonym match).
    """
    if not interests:
        return 0.0, None
    lodge_names = [
        str(l.get("name", ""))
        for l in (package.get("lodges") or [])
        if isinstance(l, dict) and l.get("name")
    ]
    haystack = " ".join(
        [str(package.get("name", "")), str(package.get("country", ""))]
        + list(package.get("parks", []))
        + lodge_names
        + list(package.get("includes", []))
    ).lower()
    matched: list[str] = []
    for interest in interests:
        if not interest:
            continue
        low = interest.strip().lower()
        if low in haystack:
            matched.append(interest)
            continue
        aliases = _INTEREST_ALIASES.get(low, ())
        if any(alias in haystack for alias in aliases):
            matched.append(interest)
    if not matched:
        return 0.0, None
    points = min(15.0, 5.0 * len(matched))
    return points, f"matches interests: {', '.join(matched)}"


def _score_tier(tier: str | None, package_tier: str) -> tuple[float, str | None]:
    """Score tier preference match (0-5)."""
    if not tier:
        return 0.0, None
    if tier.strip().lower() == package_tier.strip().lower():
        return 5.0, f"matches preferred tier ({package_tier})"
    return 0.0, None


def score_package(
    preferences: TripPreferencesInput, package: dict[str, Any]
) -> tuple[float, list[str]]:
    """Score one catalogue package against `preferences`. Pure and deterministic.

    Returns `(total_score, reasons)` where `total_score` is 0-100 and
    `reasons` lists the human-readable explanation for each non-zero
    scoring category (in rubric order: budget, month, duration, interests,
    tier).
    """
    reasons: list[str] = []
    total = 0.0

    budget_points, budget_reason = _score_budget(
        preferences.budget_usd, preferences.party_size, package.get("price_usd", 0)
    )
    total += budget_points
    if budget_reason:
        reasons.append(budget_reason)

    month_points, month_reason = _score_month(
        preferences.travel_month, package.get("best_months", [])
    )
    total += month_points
    if month_reason:
        reasons.append(month_reason)

    duration_points, duration_reason = _score_duration(
        preferences.duration_days, package.get("duration_days", 0)
    )
    total += duration_points
    if duration_reason:
        reasons.append(duration_reason)

    interest_points, interest_reason = _score_interests(preferences.interests, package)
    total += interest_points
    if interest_reason:
        reasons.append(interest_reason)

    tier_points, tier_reason = _score_tier(preferences.tier, package.get("tier", ""))
    total += tier_points
    if tier_reason:
        reasons.append(tier_reason)

    return total, reasons


def rank_packages(
    preferences: TripPreferencesInput, packages: list[dict[str, Any]] | None = None, top_n: int = 3
) -> list[PackageMatch]:
    """Score every catalogue package against `preferences` and return the top-N, best first.

    Pure function (no I/O beyond the already-loaded `packages` list) so it is
    trivially unit-testable. Ties are broken by catalogue order (stable sort)
    so results are fully deterministic.
    """
    candidates = packages if packages is not None else get_packages()
    # Matching is a discovery projection: active database packages may be
    # compared before itinerary review is complete. Their machine-readable
    # preliminary state makes this distinct from proposal/booking eligibility,
    # which remains enforced at proposal creation.
    candidates = [
        package
        for package in candidates
        if package.get("itinerary_status") in {"needs_review", "draft", "published"}
        or (
            packages is None
            and _catalogue_path != _DEFAULT_CATALOGUE_PATH
            and package.get("itinerary_status") is None
        )
    ]
    scored = [
        PackageMatch(
            package=package,
            score=round(score, 2),
            reasons=reasons,
            discovery_status=(
                "offerable" if package.get("itinerary_status") == "published" else "preliminary"
            ),
            preliminary_message=(
                None
                if package.get("itinerary_status") == "published"
                else "Preliminary option: itinerary and availability require admin confirmation."
            ),
        )
        for package, (score, reasons) in (
            (package, score_package(preferences, package)) for package in candidates
        )
    ]
    scored.sort(key=lambda match: match.score, reverse=True)
    return scored[:top_n]


# ---------------------------------------------------------------------------
# ADK tool entry point
# ---------------------------------------------------------------------------


def _best_for(package: dict[str, Any]) -> str:
    """Derive a short "Best for" highlight for a package card (Feature 3).

    Deterministic, from the package's parks/tier — the same data the matcher
    and Maps Grounding Lite ground on. Priority: gorilla trekking > beach combo
    > Great Migration > luxury/honeymoon > first-time > classic game viewing.
    """
    parks = " ".join(package.get("parks", [])).lower()
    tier = (package.get("tier") or "").lower()
    if "bwindi" in parks or "volcanoes" in parks:
        return "Gorilla trekking"
    if "zanzibar" in parks or "coast" in parks:
        return "Beach & safari combo"
    if "serengeti" in parks or "masai mara" in parks:
        return "The Great Migration"
    if tier == "luxury":
        return "Luxury & honeymoons"
    if tier == "budget":
        return "First-time safari"
    return "Classic game viewing"


def match_summary(match: PackageMatch) -> dict[str, Any]:
    """Flatten a `PackageMatch` into the client-card summary stored on the case.

    Feature 3: the portal renders visual comparison cards from
    `case.latest_matches`, so each entry carries exactly the fields a card needs
    (package id/name, tier, duration, lodge count, parks, a "Best for" highlight,
    the score, the human-readable reasons, and the package's hero image URL) —
    never the full package dict.

    `hero_image_url` is passed through from `package.get("hero_image_url")`
    (populated by `catalogue_db._build_package_dict`/`get_packages_from_db`),
    so `PackageCompare.tsx` can render a real photo instead of the gradient
    placeholder, falling back to `None` when no hero image has been uploaded.
    """
    package = match.package
    return {
        "package_id": package.get("id"),
        "name": package.get("name"),
        "country": package.get("country"),
        "tier": package.get("tier"),
        "duration_days": package.get("duration_days"),
        "price_usd": package.get("price_usd"),
        "price_basis": package.get("price_basis", "per_person_sharing"),
        "lodges_count": len(package.get("lodges", [])),
        "lodges": [
            l.get("name")
            for l in (package.get("lodges") or [])
            if isinstance(l, dict) and l.get("name")
        ],
        "parks": package.get("parks", []),
        "includes": list(package.get("includes", []))[:5],
        "best_months": list(package.get("best_months", [])),
        "best_for": _best_for(package),
        "score": match.score,
        "reasons": match.reasons,
        "hero_image_url": package.get("hero_image_url"),
        "discovery_status": match.discovery_status,
        "preliminary_message": match.preliminary_message,
    }


async def match_packages(
    preferences: TripPreferencesInput,
    top_n: int = 3,
    tool_context: "ToolContext | None" = None,
) -> MatchPackagesOutput:
    """Score the client's trip preferences against the tour catalogue.

    Use this tool during the QUALIFYING conversation once you know some or
    all of the client's party size, budget, travel month, interests, and
    desired duration. Returns the top-N best-fit safari packages, each with a
    numeric match score (0-100) and a list of human-readable reasons
    explaining why it scored the way it did (budget fit, month, duration,
    interest overlap, tier preference). Missing preference fields simply
    contribute 0 to their scoring category rather than causing an error, so
    this tool is safe to call early with partial information.

    When called from an agent turn (`tool_context` present), the top-N
    summaries are also POSTed to the internal `matches` route so the client
    portal can render them as visual comparison cards (Feature 3). That
    persistence is best-effort — a failure is logged and never blocks the
    matching result this tool returns.

    Args:
        preferences: The client's captured trip preferences.
        top_n: How many top matches to return (default 3).
        tool_context: ADK tool context; when present, the matches are
            persisted for the portal. ``None`` (e.g. direct unit-test calls)
            skips persistence.

    Returns:
        `MatchPackagesOutput` containing up to `top_n` `PackageMatch` entries,
        sorted best match first.
    """
    matches = rank_packages(preferences, top_n=top_n)

    if tool_context is not None:
        try:
            case_id = case_id_from_context(tool_context)
            await internal_request(
                "POST",
                f"/internal/cases/{case_id}/matches",
                json={"matches": [match_summary(m) for m in matches]},
            )
        except Exception as exc:  # noqa: BLE001 - best-effort persistence
            logger.warning("failed to persist package matches for case: %s", exc)

    return MatchPackagesOutput(matches=matches)
