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
"""Conversation-aware package resolution shared by Zuri tools, ops overrides, and fallbacks."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import get_settings
from app.state_schema import SafariCase
from app.tools.package_matcher import (
    TripPreferencesInput,
    get_package,
    get_packages,
    load_catalogue,
    rank_packages,
)


def _is_offerable(package: dict[str, Any]) -> bool:
    """True when a package has a published authored itinerary or comes from a static JSON catalogue."""
    status = package.get("itinerary_status")
    itinerary = package.get("itinerary")
    if status is None:
        return True
    return status == "published" and bool(itinerary)


def _find_conversation_match(
    pool: list[dict[str, Any]], conversation_texts: list[str]
) -> dict[str, Any] | None:
    """Return the most recently named package id or title in conversation turns."""
    if not pool or not conversation_texts:
        return None
    by_longest_name = sorted(
        pool,
        key=lambda p: len(str(p.get("name") or "")),
        reverse=True,
    )
    for raw_text in reversed(conversation_texts):
        lower = raw_text.lower()
        for pkg in pool:
            pkg_id = str(pkg.get("id") or "").lower()
            if pkg_id and pkg_id in lower:
                return pkg
        for pkg in by_longest_name:
            name = str(pkg.get("name") or "").strip().lower()
            if name and len(name) >= 4 and name in lower:
                return pkg
    return None


def _extract_conversation_keywords(
    pool: list[dict[str, Any]], conversation_texts: list[str]
) -> list[str]:
    """Pull destination/country/park tokens mentioned in conversation to inform fallback scoring."""
    if not conversation_texts:
        return []
    joined = " ".join(conversation_texts).lower()
    tokens: list[str] = []
    seen: set[str] = set()
    for pkg in pool:
        for raw in (pkg.get("country"), *(pkg.get("parks") or [])):
            label = str(raw or "").strip()
            low = label.lower()
            if low and low not in seen and low in joined:
                seen.add(low)
                tokens.append(label)
    for kw in ("gorilla", "gorillas", "chimp", "chimpanzee", "rafting", "nile", "beach", "migration"):
        if kw in joined and kw not in seen:
            seen.add(kw)
            tokens.append(kw)
    return tokens


def resolve_best_package_for_case_sync(
    case: SafariCase,
    *,
    preferred_package_id: str | None = None,
    conversation_texts: list[str] | None = None,
    candidates: list[dict[str, Any]] | None = None,
    prefer_published: bool = True,
) -> dict[str, Any] | None:
    """Deterministically resolve the catalogue package that best aligns with ``case``.

    Precedence:
    1. Explicit ``preferred_package_id`` (e.g. chosen by ops staff or client UI click)
    2. Latest existing proposal package on the case
    3. Most recently named package id/title in ``conversation_texts``
    4. Top matching package in ``case.latest_matches``
    5. Ranked best match from ``case.preferences`` + ``case.wishlist`` + conversation keywords
    6. First available package in the company's catalogue (never a hardcoded Serengeti slug)
    """
    raw_pool = list(candidates) if candidates is not None else list(get_packages())
    if not raw_pool:
        raw_pool = list(load_catalogue().get("packages", []))
    all_pool = [p for p in raw_pool if isinstance(p, dict) and p.get("id")]
    if not all_pool:
        return None

    offerable_pool = [p for p in all_pool if _is_offerable(p)]
    search_pools = (
        [offerable_pool, all_pool] if (prefer_published and offerable_pool) else [all_pool]
    )

    # 1. Explicit package id
    if preferred_package_id:
        for pool in search_pools:
            found = next((p for p in pool if p.get("id") == preferred_package_id), None)
            if found is not None:
                return found
        direct = get_package(preferred_package_id)
        if direct is not None:
            return direct

    # 2. Existing latest proposal
    if case.proposals:
        existing_id = case.proposals[-1].package_id
        for pool in search_pools:
            found = next((p for p in pool if p.get("id") == existing_id), None)
            if found is not None:
                return found
        direct = get_package(existing_id)
        if direct is not None:
            return direct

    # 3. Package explicitly named in conversation turns
    if conversation_texts:
        for pool in search_pools:
            found = _find_conversation_match(pool, conversation_texts)
            if found is not None:
                return found

    # 4. Persisted match cards shown to the client
    if case.latest_matches:
        for pool in search_pools:
            by_id = {p["id"]: p for p in pool}
            for match in case.latest_matches:
                if not isinstance(match, dict):
                    continue
                match_id = match.get("package_id") or match.get("id") or (
                    (match.get("package") or {}).get("id")
                    if isinstance(match.get("package"), dict)
                    else None
                )
                if match_id and match_id in by_id:
                    return by_id[match_id]

    # 5. Re-score from preferences + wishlist + conversation destination hints
    prefs = case.preferences
    conv_keywords = _extract_conversation_keywords(all_pool, conversation_texts or [])
    combined_interests = list(
        dict.fromkeys(
            [
                *(prefs.interests if prefs else []),
                *(case.wishlist or []),
                *conv_keywords,
            ]
        )
    )
    if prefs is not None or combined_interests:
        scoring_input = TripPreferencesInput(
            party_size=prefs.party_size if prefs else None,
            budget_usd=prefs.budget_usd if prefs else None,
            travel_month=prefs.travel_month if prefs else None,
            duration_days=prefs.duration_days if prefs else None,
            interests=combined_interests,
        )
        for pool in search_pools:
            normalized = [
                {**p, "itinerary_status": p.get("itinerary_status") or "published"}
                for p in pool
            ]
            ranked = rank_packages(scoring_input, packages=normalized, top_n=1)
            if ranked and ranked[0].score > 0:
                return next(
                    (p for p in pool if p.get("id") == ranked[0].package.get("id")),
                    pool[0],
                )

    # 6. First available catalogue package for this tenant
    for pool in search_pools:
        if pool:
            return pool[0]
    return all_pool[0]


async def resolve_best_package_for_case(
    case: SafariCase,
    session: AsyncSession,
    *,
    preferred_package_id: str | None = None,
    conversation_texts: list[str] | None = None,
    prefer_published: bool = True,
) -> dict[str, Any] | None:
    """Async DB-backed wrapper for ``resolve_best_package_for_case_sync``."""
    from app.catalogue_db import (
        get_discovery_packages_from_db,
        get_package_from_db,
        get_packages_from_db,
    )

    company_id = case.company_id or get_settings().DEFAULT_COMPANY_ID
    if preferred_package_id:
        db_pkg = await get_package_from_db(preferred_package_id, session)
        if db_pkg is not None:
            return db_pkg

    candidates = await get_discovery_packages_from_db(company_id, session)
    if not candidates:
        candidates = await get_packages_from_db(company_id, session)
    return resolve_best_package_for_case_sync(
        case,
        preferred_package_id=preferred_package_id,
        conversation_texts=conversation_texts,
        candidates=candidates or None,
        prefer_published=prefer_published,
    )


__all__ = [
    "resolve_best_package_for_case",
    "resolve_best_package_for_case_sync",
]
