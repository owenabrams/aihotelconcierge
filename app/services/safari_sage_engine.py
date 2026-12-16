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
"""Safari Sage Intake & Discovery Engine.

Leverages Levanto AI Sage-2 (~150ms streaming decision & extraction model)
to supercharge Zuri during client onboarding (INQUIRY_RECEIVED and QUALIFYING).

Extracts travel parameters, intent, budget fit, and wish-list items from messy
client messages, scores packages in sub-second time, and triages whether custom
operator escalation is required (e.g. VIP charters or large group blocks).

Fail-Safe Hierarchy:
    1. Sage2 (Levanto AI API: https://api.levanto.ai/v1/decide)
    2. Gemini Fast (Flash) Structured Extraction
    3. Deterministic Mock Safari Sage Rule-Based Extractor (offline/sandboxed)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.settings import get_settings
from app.state_schema import SafariCase, TripPreferences
from app.tools.package_matcher import (
    TripPreferencesInput,
    get_packages,
    match_summary,
    rank_packages,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Output Schema
# ---------------------------------------------------------------------------


class SafariIntakeTriage(BaseModel):
    """Structured extraction and intake triage from client messages."""

    party_size: int | None = Field(default=None, description="Number of travelers.")
    budget_usd: int | None = Field(default=None, description="Total party budget in USD.")
    travel_month: str | None = Field(default=None, description="Preferred travel month (e.g. aug).")
    duration_days: int | None = Field(default=None, description="Trip length in days.")
    tier: str | None = Field(default=None, description="Tier preference: budget, classic, or luxury.")
    destinations: list[str] = Field(default_factory=list, description="Mentioned destinations/parks.")
    interests: list[str] = Field(default_factory=list, description="Wildlife/activity interests.")
    wishlist_items: list[str] = Field(default_factory=list, description="Specific client dream experiences.")
    primary_interest: str = Field(default="general_wildlife", description="Primary safari theme.")
    lead_hotness: float = Field(default=0.7, description="Lead readiness score (0.0 to 1.0).")
    urgency: str = Field(default="future_planning", description="Travel timing urgency.")
    requires_custom_operator_quote: bool = Field(
        default=False,
        description="True if party >= 8, ultra-luxury charter, or bespoke multi-country routing.",
    )
    custom_quote_reason: str | None = Field(
        default=None,
        description="Reason why custom operator escalation is required.",
    )
    confidence: float = Field(default=0.9, description="Extraction confidence score.")
    evaluator: str = Field(default="mock_safari_sage", description="Evaluator used.")
    latency_ms: float = Field(default=0.0, description="Latency in milliseconds.")
    matched_packages: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Top scored packages from tour catalogue.",
    )
    missing_fields: list[str] = Field(
        default_factory=list,
        description="Core qualification dimensions still null/unspecified (ask client naturally).",
    )
    field_confidences: dict[str, float] = Field(
        default_factory=dict,
        description="Per-field calibrated extraction confidence scores.",
    )
    out_of_policy_discount: bool = Field(
        default=False,
        description="True when client requests out-of-policy pricing concessions.",
    )
    protected_species_gps_risk: bool = Field(
        default=False,
        description="True when text mentions endangered gorilla/rhino/pangolin coordinates.",
    )
    sentiment_nps_tier: int | None = Field(
        default=None,
        description="0=Detractor, 1=Passive, 2=Promoter scored by Decision 2 gate.",
    )
    decision_gate_evaluator: str | None = Field(
        default=None,
        description="Primary decision gate used (gemini_decision_2 or deterministic_fallback).",
    )


def _compute_safari_missing_and_confidences(
    *,
    party_size: int | None,
    budget_usd: int | None,
    travel_month: str | None,
    duration_days: int | None,
    destinations: list[str],
    base_conf: float = 0.92,
) -> tuple[list[str], dict[str, float]]:
    """Compute which core safari qualification dimensions remain null (Pattern A)."""
    missing: list[str] = []
    confs: dict[str, float] = {}
    if party_size is not None:
        confs["party_size"] = base_conf
    else:
        missing.append("party_size")
    if budget_usd is not None:
        confs["budget_usd"] = base_conf
    else:
        missing.append("budget_usd")
    if travel_month is not None:
        confs["travel_month"] = base_conf
    else:
        missing.append("travel_month")
    if duration_days is not None:
        confs["duration_days"] = base_conf
    else:
        missing.append("duration_days")
    if destinations:
        confs["destinations"] = base_conf
    else:
        missing.append("destinations")
    return missing, confs


# ---------------------------------------------------------------------------
# 1. Deterministic Rule-Based Fallback Extractor (Runs in ~1ms)
# ---------------------------------------------------------------------------


class MockSafariSageAdapter:
    """Deterministic, resilient extractor for offline sandbox, CI/CD, and fallback."""

    # Common destinations in East Africa
    DESTINATION_KEYWORDS: dict[str, str] = {
        "serengeti": "Serengeti",
        "ngorongoro": "Ngorongoro Crater",
        "bwindi": "Bwindi Impenetrable Forest",
        "uganda": "Uganda",
        "tanzania": "Tanzania",
        "rwanda": "Rwanda",
        "kenya": "Kenya",
        "zanzibar": "Zanzibar",
        "queen elizabeth": "Queen Elizabeth National Park",
        "murchison": "Murchison Falls",
        "masai mara": "Masai Mara",
        "amboseli": "Amboseli",
        "tarangire": "Tarangire",
        "lake manyara": "Lake Manyara",
        "volcanoes": "Volcanoes National Park",
        "kibale": "Kibale Forest",
    }

    # Month mapping
    MONTH_MAP: dict[str, str] = {
        "january": "jan", "jan": "jan",
        "february": "feb", "feb": "feb",
        "march": "mar", "mar": "mar",
        "april": "apr", "apr": "apr",
        "may": "may", "may": "may",
        "june": "jun", "jun": "jun",
        "july": "jul", "jul": "jul",
        "august": "aug", "aug": "aug",
        "september": "sep", "sept": "sep", "sep": "sep",
        "october": "oct", "oct": "oct",
        "november": "nov", "nov": "nov",
        "december": "dec", "dec": "dec",
    }

    async def evaluate(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> SafariIntakeTriage:
        t0 = time.perf_counter()
        lowered = message.lower()

        # 1. Party Size
        party_size: int | None = None
        if "wife and i" in lowered or "husband and i" in lowered or "partner and i" in lowered or "couple" in lowered:
            party_size = 2
        elif "solo" in lowered or "just myself" in lowered or "just me" in lowered:
            party_size = 1
        else:
            match = re.search(
                r"(?<![\-/])\b(\d+)[ \t]*(?:people|persons|adults?|travelers|guests?|friends|pax)\b",
                lowered,
            ) or re.search(
                r"\b(?:adults?|guests?|travelers|party size)\s*[:\-]\s*(\d+)\b",
                lowered,
            )
            if match:
                party_size = int(match.group(1))
            else:
                match_family = re.search(r"\bfamily of (\d+)\b", lowered)
                if match_family:
                    party_size = int(match_family.group(1))

        # 2. Budget USD
        budget_usd: int | None = None
        budget_match = re.search(r"\$\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,6})", message)
        if budget_match:
            raw_num = budget_match.group(1).replace(",", "")
            budget_usd = int(raw_num)
        else:
            budget_match_alt = re.search(
                r"\b([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{4,6})\s*(?:usd|\$|dollars)\b",
                lowered,
            )
            if budget_match_alt:
                raw_num = budget_match_alt.group(1).replace(",", "")
                budget_usd = int(raw_num)

        # 3. Travel Month
        travel_month: str | None = None
        for name, norm in self.MONTH_MAP.items():
            if re.search(rf"\b{name}\b", lowered):
                travel_month = norm
                break

        # 4. Duration Days
        duration_days: int | None = None
        duration_match = re.search(r"\b(\d+)\s*[-]?\s*(?:days|day|nights|night)\b", lowered)
        if duration_match:
            duration_days = int(duration_match.group(1))

        # 5. Tier
        tier: str | None = None
        if any(w in lowered for w in ("luxury", "5-star", "five-star", "ultra-luxury", "high-end")):
            tier = "luxury"
        elif any(w in lowered for w in ("budget", "camping", "backpack")):
            tier = "budget"
        elif any(w in lowered for w in ("classic", "mid-range", "comfort", "4-star")):
            tier = "classic"

        # 6. Destinations & Parks
        destinations: list[str] = []
        for kw, canonical in self.DESTINATION_KEYWORDS.items():
            if kw in lowered and canonical not in destinations:
                destinations.append(canonical)

        # 7. Interests & Wishlist Synthesis
        interests: list[str] = []
        wishlist_items: list[str] = []

        if "gorilla" in lowered or "bwindi" in lowered or "volcanoes" in lowered:
            interests.append("gorillas")
            wishlist_items.append("Mountain gorilla trekking permit")
        if "migration" in lowered or "wildebeest" in lowered:
            interests.append("great_migration")
            wishlist_items.append("Wildebeest Great Migration river crossing")
        if "balloon" in lowered:
            interests.append("hot_air_balloon")
            wishlist_items.append("Sunrise hot air balloon flight with champagne breakfast")
        if "zanzibar" in lowered or "beach" in lowered:
            interests.append("beach")
            wishlist_items.append("Zanzibar beach and spice island relaxation")
        if "chimpanzee" in lowered or "chimp" in lowered or "kibale" in lowered:
            interests.append("chimpanzees")
            wishlist_items.append("Chimpanzee tracking in Kibale Forest")
        if "tree-climbing" in lowered or "ishasha" in lowered:
            interests.append("tree_climbing_lions")
            wishlist_items.append("Tree-climbing lions in Ishasha sector")
        if "crater" in lowered or "ngorongoro" in lowered:
            interests.append("ngorongoro_crater")
            wishlist_items.append("Ngorongoro Crater floor game drive")
        if "anniversary" in lowered or "honeymoon" in lowered:
            interests.append("romance")
            wishlist_items.append("Private romantic bush dinner celebration")

        # 8. Primary theme
        primary_interest = "general_wildlife"
        if "gorillas" in interests:
            primary_interest = "gorilla_trekking"
        elif "great_migration" in interests:
            primary_interest = "great_migration"
        elif "romance" in interests:
            primary_interest = "honeymoon_anniversary"
        elif "beach" in interests:
            primary_interest = "beach_and_safari"

        # 9. Custom Quote / Escalation Rules
        requires_custom = False
        custom_reason: str | None = None
        if party_size and party_size >= 8:
            requires_custom = True
            custom_reason = f"Group of {party_size} travelers requires dedicated lodge allocation & guide block"
        elif budget_usd and budget_usd >= 30000:
            requires_custom = True
            custom_reason = f"High-tier investment (${budget_usd:,}) qualifies for bespoke private concession access"
        elif any(w in lowered for w in ("charter", "private jet", "helicopter", "fly-in safari")):
            requires_custom = True
            custom_reason = "Private aviation charter routing requested"

        # 10. Lead Hotness & Urgency
        lead_hotness = 0.65
        if party_size and budget_usd:
            lead_hotness = 0.90
        if travel_month:
            lead_hotness = min(1.0, lead_hotness + 0.1)

        urgency = "future_planning"
        if any(w in lowered for w in ("asap", "this week", "next week", "immediate", "urgent")):
            urgency = "immediate"
        elif any(w in lowered for w in ("next month", "soon")):
            urgency = "this_month"

        # 11. Match tour catalogue packages (merging any prior preferences from context for ranking only)
        prior_ctx_prefs = (context or {}).get("existing_preferences") or {}
        if isinstance(prior_ctx_prefs, dict):
            rank_party = party_size if party_size is not None else prior_ctx_prefs.get("party_size")
            rank_budget = budget_usd if budget_usd is not None else prior_ctx_prefs.get("budget_usd")
            rank_month = travel_month if travel_month is not None else prior_ctx_prefs.get("travel_month")
            rank_duration = duration_days if duration_days is not None else prior_ctx_prefs.get("duration_days")
            rank_interests = list(
                dict.fromkeys([*(prior_ctx_prefs.get("interests") or []), *interests, *destinations])
            )
        else:
            rank_party = party_size
            rank_budget = budget_usd
            rank_month = travel_month
            rank_duration = duration_days
            rank_interests = list(dict.fromkeys([*interests, *destinations]))

        has_any_signal = any(
            (
                rank_party,
                rank_budget,
                rank_month,
                rank_duration,
                tier,
                rank_interests,
            )
        )
        matched_summaries: list[dict[str, Any]] = []
        if has_any_signal:
            prefs_input = TripPreferencesInput(
                party_size=rank_party,
                budget_usd=rank_budget,
                travel_month=rank_month,
                duration_days=rank_duration,
                tier=tier,
                interests=rank_interests,
            )
            try:
                raw_packages = get_packages()
                norm_packages = [
                    {**p, "itinerary_status": p.get("itinerary_status") or "published"}
                    for p in raw_packages
                ]
                matches = rank_packages(prefs_input, packages=norm_packages, top_n=3)
                matched_summaries = [match_summary(m) for m in matches]
            except Exception as e:
                logger.warning("Error ranking packages during intake triage: %s", e)
                matched_summaries = []

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        missing_fields, field_confidences = _compute_safari_missing_and_confidences(
            party_size=party_size,
            budget_usd=budget_usd,
            travel_month=travel_month,
            duration_days=duration_days,
            destinations=destinations,
            base_conf=0.92,
        )

        return SafariIntakeTriage(
            party_size=party_size,
            budget_usd=budget_usd,
            travel_month=travel_month,
            duration_days=duration_days,
            tier=tier,
            destinations=destinations,
            interests=interests,
            wishlist_items=wishlist_items,
            primary_interest=primary_interest,
            lead_hotness=lead_hotness,
            urgency=urgency,
            requires_custom_operator_quote=requires_custom,
            custom_quote_reason=custom_reason,
            confidence=0.92,
            evaluator="mock_safari_sage",
            latency_ms=elapsed_ms,
            matched_packages=matched_summaries,
            missing_fields=missing_fields,
            field_confidences=field_confidences,
        )


# ---------------------------------------------------------------------------
# 2. Sage2 (Levanto AI Streaming Decision & Extraction) Adapter
# ---------------------------------------------------------------------------


class Sage2SafariIntakeAdapter:
    """Production adapter for Levanto AI Sage 2 (https://sage.levanto.ai).

    Runs batch classification (`POST /decide/batch`) and typed extraction (`POST /v1/extract`)
    concurrently, surfaces explicit `missing_fields` when values return `null`, and cascades
    cleanly to the deterministic fallback if offline or misconfigured.
    """

    DEFAULT_BASE_URL = "https://sage.levanto.ai"

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str = DEFAULT_BASE_URL,
        candidate_keys: list[str] | None = None,
    ) -> None:
        self.api_key = api_key or ""
        self.candidate_keys = list(
            dict.fromkeys(k for k in ([self.api_key] + (candidate_keys or [])) if k and k.strip())
        )
        self.api_url = (api_url or self.DEFAULT_BASE_URL).rstrip("/")
        self.fallback = MockSafariSageAdapter()

    async def evaluate(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> SafariIntakeTriage:
        from app.adapters.decision_classifier import Sage2DecisionAdapter

        if not self.candidate_keys:
            return await self.fallback.evaluate(message, context)

        quick_det = await self.fallback.evaluate(message, context)
        words = (message or "").strip().split()
        if (
            len(words) < 3
            and not any(ch.isdigit() for ch in (message or ""))
            and not any(
                (
                    quick_det.party_size,
                    quick_det.budget_usd,
                    quick_det.travel_month,
                    quick_det.duration_days,
                    quick_det.tier,
                    quick_det.destinations,
                    quick_det.interests,
                    quick_det.wishlist_items,
                )
            )
        ):
            return quick_det

        t0 = time.perf_counter()
        ctx_str = f"Context: {context or {}}\nClient safari inquiry: {message}"

        batch_payload = {
            "requests": [
                {
                    "content": ctx_str,
                    "questions": [
                        {
                            "id": "primary_interest",
                            "kind": "choice",
                            "instructions": "What is the primary wildlife and safari interest?",
                            "options": [
                                {"option": "gorilla_trekking", "description": "Mountain gorilla trekking in Uganda or Rwanda"},
                                {"option": "great_migration", "description": "Wildebeest Great Migration in Serengeti or Maasai Mara"},
                                {"option": "big_five_game_viewing", "description": "Classic Big Five game drives"},
                                {"option": "chimpanzee_tracking", "description": "Chimpanzee tracking in Kibale or Kyambura"},
                                {"option": "beach_and_safari", "description": "Bush and beach combination with Zanzibar or coast"},
                                {"option": "honeymoon_anniversary", "description": "Romantic celebration, honeymoon, or anniversary"},
                                {"option": "family_safari", "description": "Family or multi-generational safari"},
                                {"option": "general_wildlife", "description": "General East Africa wildlife itinerary"},
                            ],
                        },
                        {
                            "id": "tier",
                            "kind": "choice",
                            "instructions": "What accommodation tier is requested? Return null if unspecified.",
                            "options": [
                                {"option": "budget", "description": "Budget, tented camping, or backpacker"},
                                {"option": "classic", "description": "Mid-range comfort lodges"},
                                {"option": "luxury", "description": "Luxury or 5-star boutique camps"},
                            ],
                        },
                        {
                            "id": "urgency",
                            "kind": "choice",
                            "instructions": "What is the client's travel timing urgency?",
                            "options": [
                                {"option": "immediate", "description": "Traveling ASAP, this week, or next week"},
                                {"option": "this_month", "description": "Traveling within ~30 days"},
                                {"option": "future_planning", "description": "Planning months or next season ahead"},
                                {"option": "exploratory", "description": "Vague wishlist without dates"},
                            ],
                        },
                        {
                            "id": "requires_custom_quote",
                            "kind": "yesno",
                            "instructions": "Does this inquiry require custom operator escalation (group >= 8, private charter, helicopter, or budget >= $30,000)?",
                        },
                    ],
                }
            ]
        }

        extract_payload = {
            "content": ctx_str,
            "extract": {
                "party_size": {"type": "number", "definition": "number of travelers or guests"},
                "budget_usd": {"type": "money", "definition": "total safari trip budget"},
                "travel_month": "preferred travel month name (null if unstated)",
                "duration_days": {"type": "number", "definition": "trip duration in days or nights"},
                "destinations": ["national park, reserve, or country requested"],
                "wishlist_items": ["special experience such as gorilla trek, hot air balloon, or bush dinner"],
            },
        }

        try:
            batch_data: dict[str, Any] = {}
            extract_data: dict[str, Any] = {}
            async with httpx.AsyncClient(timeout=4.0) as client:
                last_exc: Exception | None = None
                for key in self.candidate_keys:
                    headers = {
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    }
                    if "/decide" in self.api_url:
                        legacy_payload = {
                            "model": "levanto-sage-2",
                            "text": ctx_str,
                            "questions": batch_payload["requests"][0]["questions"],
                        }
                        resp = await client.post(self.api_url, json=legacy_payload, headers=headers)
                        if resp.status_code in (401, 403):
                            last_exc = httpx.HTTPStatusError("Auth rejected", request=resp.request, response=resp)
                            continue
                        resp.raise_for_status()
                        batch_data = resp.json()
                        extract_data = {}
                        last_exc = None
                        break
                    else:
                        b_task = client.post(f"{self.api_url}/decide/batch", json=batch_payload, headers=headers)
                        e_task = client.post(f"{self.api_url}/v1/extract", json=extract_payload, headers=headers)
                        b_resp, e_resp = await asyncio.gather(b_task, e_task, return_exceptions=True)
                        if isinstance(b_resp, Exception):
                            last_exc = b_resp
                            continue
                        if b_resp.status_code in (401, 403):
                            last_exc = httpx.HTTPStatusError("Auth rejected", request=b_resp.request, response=b_resp)
                            continue
                        b_resp.raise_for_status()
                        batch_data = b_resp.json()
                        extract_data = (
                            e_resp.json()
                            if not isinstance(e_resp, Exception) and e_resp.status_code == 200
                            else {}
                        )
                        last_exc = None
                        break
                if last_exc is not None:
                    raise last_exc

            answers_map = Sage2DecisionAdapter._parse_decide_answers(batch_data)
            primary_interest_ans = Sage2DecisionAdapter._extract_choice(
                answers_map.get("primary_interest"), default="general_wildlife"
            )
            tier_ans_raw = Sage2DecisionAdapter._extract_choice(answers_map.get("tier"), default="unspecified")
            tier_ans = tier_ans_raw if tier_ans_raw in ("budget", "classic", "luxury") else None
            urgency_ans = Sage2DecisionAdapter._extract_choice(
                answers_map.get("urgency"), default="future_planning"
            )
            custom_raw = Sage2DecisionAdapter._extract_choice(
                answers_map.get("requires_custom_quote"), default="no"
            )
            requires_custom = custom_raw.lower() in ("yes", "true", "1")

            mock_triage = await self.fallback.evaluate(message, context)

            # Merge real Sage2 /v1/extract values when present; preserve null when missing (Pattern A)
            ext_vals = extract_data.get("values") if isinstance(extract_data, dict) else None
            ext_res = extract_data.get("results") if isinstance(extract_data, dict) else None
            party_size = mock_triage.party_size
            budget_usd = mock_triage.budget_usd
            travel_month = mock_triage.travel_month
            duration_days = mock_triage.duration_days
            destinations = list(mock_triage.destinations)
            wishlist_items = list(mock_triage.wishlist_items)
            confs = dict(mock_triage.field_confidences)

            if isinstance(ext_vals, dict):
                if ext_vals.get("party_size") is not None:
                    party_size = int(ext_vals["party_size"])
                if isinstance(ext_vals.get("budget_usd"), dict) and ext_vals["budget_usd"].get("amount"):
                    budget_usd = int(float(ext_vals["budget_usd"]["amount"]))
                elif isinstance(ext_vals.get("budget_usd"), (int, float)):
                    budget_usd = int(ext_vals["budget_usd"])
                if ext_vals.get("travel_month"):
                    m_key = str(ext_vals["travel_month"]).strip().lower()
                    travel_month = self.fallback.MONTH_MAP.get(m_key, m_key[:3])
                if ext_vals.get("duration_days") is not None:
                    duration_days = int(ext_vals["duration_days"])
                if isinstance(ext_vals.get("destinations"), list) and ext_vals["destinations"]:
                    for d in ext_vals["destinations"]:
                        if d and str(d) not in destinations:
                            destinations.append(str(d))
                if isinstance(ext_vals.get("wishlist_items"), list) and ext_vals["wishlist_items"]:
                    for w in ext_vals["wishlist_items"]:
                        if w and str(w) not in wishlist_items:
                            wishlist_items.append(str(w))

            if isinstance(ext_res, dict):
                for fk, fmeta in ext_res.items():
                    if isinstance(fmeta, dict) and fmeta.get("probability") is not None:
                        confs[fk] = round(float(fmeta["probability"]), 3)

            missing_fields, default_confs = _compute_safari_missing_and_confidences(
                party_size=party_size,
                budget_usd=budget_usd,
                travel_month=travel_month,
                duration_days=duration_days,
                destinations=destinations,
                base_conf=0.96,
            )
            for k, v in default_confs.items():
                confs.setdefault(k, v)

            # Re-rank packages with merged Sage2 /v1/extract + prior context preferences
            merged_interests = list(dict.fromkeys([*mock_triage.interests, *destinations]))
            prior_ctx = (context or {}).get("existing_preferences") or {}
            rank_party = party_size if party_size is not None else prior_ctx.get("party_size")
            rank_budget = budget_usd if budget_usd is not None else prior_ctx.get("budget_usd")
            rank_month = travel_month if travel_month is not None else prior_ctx.get("travel_month")
            rank_duration = duration_days if duration_days is not None else prior_ctx.get("duration_days")
            rank_tier = tier_ans or mock_triage.tier
            rank_interests = list(dict.fromkeys([*(prior_ctx.get("interests") or []), *merged_interests]))
            matched_packages: list[dict[str, Any]] = []
            if any((rank_party, rank_budget, rank_month, rank_duration, rank_tier, rank_interests)):
                try:
                    raw_packages = get_packages()
                    norm_packages = [
                        {**p, "itinerary_status": p.get("itinerary_status") or "published"}
                        for p in raw_packages
                    ]
                    re_matches = rank_packages(
                        TripPreferencesInput(
                            party_size=rank_party,
                            budget_usd=rank_budget,
                            travel_month=rank_month,
                            duration_days=rank_duration,
                            tier=rank_tier,
                            interests=rank_interests,
                        ),
                        packages=norm_packages,
                        top_n=3,
                    )
                    matched_packages = [match_summary(m) for m in re_matches]
                except Exception as rank_exc:
                    logger.warning("Package re-ranking after Sage2 extract failed: %s", rank_exc)
                    matched_packages = mock_triage.matched_packages

            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            return SafariIntakeTriage(
                party_size=party_size,
                budget_usd=budget_usd,
                travel_month=travel_month,
                duration_days=duration_days,
                tier=rank_tier,
                destinations=destinations,
                interests=merged_interests,
                wishlist_items=wishlist_items,
                primary_interest=primary_interest_ans,
                lead_hotness=mock_triage.lead_hotness,
                urgency=urgency_ans,
                requires_custom_operator_quote=requires_custom or mock_triage.requires_custom_operator_quote,
                custom_quote_reason=mock_triage.custom_quote_reason,
                confidence=0.96,
                evaluator="sage2_levanto",
                latency_ms=elapsed_ms,
                matched_packages=matched_packages,
                missing_fields=missing_fields,
                field_confidences=confs,
            )
        except Exception as exc:
            logger.warning("Levanto Sage2 API call failed (%s); cascading to deterministic fallback", exc)
            return await self.fallback.evaluate(message, context)


# ---------------------------------------------------------------------------
# 3. Safari Sage Intake Engine & Factory
# ---------------------------------------------------------------------------


def _resolve_sage2_keys(explicit_key: str | None = None) -> list[str]:
    settings = get_settings()
    candidates = [
        explicit_key,
        os.getenv("SAGE2_API_KEY"),
        os.getenv("LEVANTO_API_KEY"),
        getattr(settings, "SAGE2_API_KEY", None),
        getattr(settings, "LEVANTO_API_KEY", None),
    ]
    return list(dict.fromkeys(k.strip() for k in candidates if k and str(k).strip()))


def _is_test_runtime() -> bool:
    if os.environ.get("SAFARI_ALLOW_LIVE_COPROCESSOR_IN_TESTS") == "1":
        return False
    return os.environ.get("ENVIRONMENT", "").lower() == "test" or bool(
        os.environ.get("PYTEST_CURRENT_TEST")
    )


class SafariSageIntakeEngine:
    """Intake & Discovery Engine that drives ~150ms triaging for Zuri."""

    def __init__(self, api_key: str | None = None, *, _allow_in_test: bool = False) -> None:
        keys = _resolve_sage2_keys(api_key)
        self.api_key = keys[0] if keys else None
        is_test_env = _is_test_runtime()
        if keys and (not is_test_env or _allow_in_test or api_key is not None):
            self.adapter: MockSafariSageAdapter | Sage2SafariIntakeAdapter = Sage2SafariIntakeAdapter(
                api_key=keys[0],
                candidate_keys=keys,
            )
        else:
            self.adapter = MockSafariSageAdapter()

    async def evaluate_intake(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> SafariIntakeTriage:
        """Evaluate a client discovery message with primary Decision 2 safety gate + Sage2/deterministic backup."""
        d2_gate = None
        try:
            from app.adapters.gemini_decision_client import evaluate_safari_safety_and_intake

            d2_gate = await evaluate_safari_safety_and_intake(message, context=context)
        except Exception:
            d2_gate = None

        triage = await self.adapter.evaluate(message, context)
        if d2_gate:
            updates: dict[str, Any] = {
                "out_of_policy_discount": bool(d2_gate.get("out_of_policy_discount")),
                "protected_species_gps_risk": bool(d2_gate.get("protected_species_gps_risk")),
                "sentiment_nps_tier": d2_gate.get("sentiment_nps_tier"),
                "decision_gate_evaluator": d2_gate.get("evaluator") or "gemini_decision_2",
            }
            if d2_gate.get("requires_custom_quote") and not triage.requires_custom_operator_quote:
                updates["requires_custom_operator_quote"] = True
                updates["custom_quote_reason"] = (
                    triage.custom_quote_reason
                    or "Flagged for specialist quote review by Gemini Decision 2 gate"
                )
            triage = triage.model_copy(update=updates)
        else:
            lowered = (message or "").lower()
            triage = triage.model_copy(
                update={
                    "out_of_policy_discount": any(
                        tok in lowered for tok in ("free night", "30% off", "50% off", "waive fee")
                    ),
                    "protected_species_gps_risk": any(
                        tok in lowered for tok in ("rhino", "pangolin", "gorilla")
                    ),
                    "decision_gate_evaluator": "deterministic_fallback",
                }
            )
        return triage

    async def enrich_case(
        self,
        case: SafariCase,
        message: str,
    ) -> tuple[SafariCase, SafariIntakeTriage, bool]:
        """Enrich a SafariCase with extracted preferences, wishlist items, and fresh matches."""
        prefs = case.preferences or TripPreferences()
        triage = await self.evaluate_intake(
            message,
            context={
                "case_id": case.id,
                "client_name": case.client.name,
                "existing_preferences": prefs.model_dump(mode="json"),
            },
        )

        modified = False
        new_prefs_dict = prefs.model_dump()

        if triage.party_size is not None and new_prefs_dict.get("party_size") != triage.party_size:
            new_prefs_dict["party_size"] = triage.party_size
            modified = True
        if triage.budget_usd is not None and new_prefs_dict.get("budget_usd") != triage.budget_usd:
            new_prefs_dict["budget_usd"] = triage.budget_usd
            modified = True
        if triage.travel_month is not None and new_prefs_dict.get("travel_month") != triage.travel_month:
            new_prefs_dict["travel_month"] = triage.travel_month
            modified = True
        if triage.duration_days is not None and new_prefs_dict.get("duration_days") != triage.duration_days:
            new_prefs_dict["duration_days"] = triage.duration_days
            modified = True

        # Append new interests and destinations without duplicates
        existing_interests = list(prefs.interests or [])
        interest_set = set(existing_interests)
        for interest in [*triage.interests, *triage.destinations]:
            if interest and interest not in interest_set:
                existing_interests.append(interest)
                interest_set.add(interest)
                modified = True
        new_prefs_dict["interests"] = existing_interests

        # Append new wishlist items without duplicates
        updated_wishlist = list(case.wishlist or [])
        for item in triage.wishlist_items:
            if item not in updated_wishlist:
                updated_wishlist.append(item)
                modified = True

        # Recompute cumulative package matches only when preferences/interests/wishlist changed
        merged_matches = list(case.latest_matches or [])
        if modified:
            try:
                raw_packages = get_packages()
                norm_packages = [
                    {**p, "itinerary_status": p.get("itinerary_status") or "published"}
                    for p in raw_packages
                ]
                ranked = rank_packages(
                    TripPreferencesInput(
                        party_size=new_prefs_dict.get("party_size"),
                        budget_usd=new_prefs_dict.get("budget_usd"),
                        travel_month=new_prefs_dict.get("travel_month"),
                        duration_days=new_prefs_dict.get("duration_days"),
                        tier=triage.tier,
                        interests=list(existing_interests),
                    ),
                    packages=norm_packages,
                    top_n=3,
                )
                merged_matches = [match_summary(m) for m in ranked]
                triage.matched_packages = merged_matches
            except Exception as rank_exc:
                logger.warning("Cumulative match recomputation failed: %s", rank_exc)
                if triage.matched_packages:
                    merged_matches = triage.matched_packages

        updated_case = case
        if modified or merged_matches != list(case.latest_matches or []):
            updated_case = updated_case.model_copy(
                update={
                    "preferences": TripPreferences(**new_prefs_dict),
                    "wishlist": updated_wishlist,
                    "latest_matches": merged_matches,
                }
            )
            modified = True

        return updated_case, triage, modified


def get_safari_sage_engine(api_key: str | None = None) -> SafariSageIntakeEngine:
    """Return configured SafariSageIntakeEngine."""
    return SafariSageIntakeEngine(api_key=api_key)


async def evaluate_safari_sage_intake(
    message: str,
    context: dict[str, Any] | None = None,
    api_key: str | None = None,
) -> SafariIntakeTriage:
    """One-shot helper to evaluate a message with the Safari Sage engine."""
    engine = get_safari_sage_engine(api_key=api_key)
    return await engine.evaluate_intake(message, context=context)


__all__ = [
    "SafariIntakeTriage",
    "MockSafariSageAdapter",
    "Sage2SafariIntakeAdapter",
    "SafariSageIntakeEngine",
    "get_safari_sage_engine",
    "evaluate_safari_sage_intake",
]
