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
"""Campfire Sage Reflection & Memoir Coprocessor for Zaabu (Post-Trip Specialist).

Leverages Levanto AI Sage2 (~150ms streaming decision & extraction model)
to extract emotional reflections, favorite wildlife memories, guide shout-outs,
and memoir modification commands from traveler campfire stories.

Unlike Zuri (which extracts logistics, budgets, and booking criteria), Zaabu
deals with retrospective experiential content:
- Standout wildlife encounters and emotional highlights
- Guide, driver, and tracker gratitude
- Memoir keepsake regeneration and album customization requests
- Traveler sentiment and post-trip Net Promoter signals
- Service defect / incident detection for rapid human guest relations escalation

Fail-Safe Hierarchy:
    1. Sage2 (Levanto AI API: https://api.levanto.ai/v1/decide)
    2. Gemini Fast (Flash) Structured Extraction
    3. Deterministic Mock Campfire Sage Rule-Based Extractor (offline/sandboxed)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.settings import get_settings
from app.state_schema import SafariCase

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Output Schema
# ---------------------------------------------------------------------------


class CampfireReflectionTriage(BaseModel):
    """Structured memory extraction and sentiment triage from campfire reflection turns."""

    favorite_moments: list[str] = Field(
        default_factory=list,
        description="Specific memorable events, encounters, or vistas mentioned.",
    )
    species_highlighted: list[str] = Field(
        default_factory=list,
        description="Wildlife species spotted or fondly recalled.",
    )
    parks_highlighted: list[str] = Field(
        default_factory=list,
        description="National parks, reserves, or lodges mentioned.",
    )
    guide_shoutouts: list[str] = Field(
        default_factory=list,
        description="Guides, trackers, drivers, or rangers praised by the traveler.",
    )
    sentiment: Literal["ecstatic", "positive", "reflective", "mixed", "disappointed"] = Field(
        default="reflective",
        description="Overall emotional tone of the reflection.",
    )
    sentiment_score: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="Calibrated sentiment score (0.0 to 1.0, higher is more positive).",
    )
    memoir_action: Literal[
        "none",
        "regenerate_memoir",
        "update_cover",
        "add_caption",
        "print_copy",
    ] = Field(
        default="none",
        description="Explicit or implicit memoir keepsake action requested.",
    )
    memoir_custom_note: str | None = Field(
        default=None,
        description="Specific personal quote, dedication, or story to incorporate into the memoir.",
    )
    review_referral_intent: Literal["promoter_5star", "neutral", "detractor", "unspecified"] = Field(
        default="unspecified",
        description="Readiness to leave a 5-star public review or refer friends.",
    )
    service_issue_flag: bool = Field(
        default=False,
        description="True if traveler mentioned a complaint, illness, breakdown, or service failure.",
    )
    service_issue_description: str | None = Field(
        default=None,
        description="Description of the service issue requiring human attention.",
    )
    confidence: float = Field(default=0.9, description="Extraction confidence score.")
    evaluator: str = Field(default="mock_campfire_sage", description="Evaluator used.")
    latency_ms: float = Field(default=0.0, description="Extraction latency in milliseconds.")


# ---------------------------------------------------------------------------
# 1. Deterministic Rule-Based Fallback Extractor (Sub-millisecond)
# ---------------------------------------------------------------------------


class MockCampfireSageAdapter:
    """Deterministic, resilient reflection extractor for offline, CI/CD, and fallback."""

    SPECIES_KEYWORDS: dict[str, str] = {
        "gorilla": "Mountain Gorilla",
        "silverback": "Mountain Gorilla (Silverback)",
        "chimpanzee": "Chimpanzee",
        "chimp": "Chimpanzee",
        "lion": "Lion",
        "leopard": "Leopard",
        "cheetah": "Cheetah",
        "elephant": "African Elephant",
        "giraffe": "Rothschild / Maasai Giraffe",
        "zebra": "Zebra",
        "hippo": "Hippopotamus",
        "rhino": "Rhinoceros",
        "shoebill": "Shoebill Stork",
        "buffalo": "Cape Buffalo",
        "wild dog": "African Wild Dog",
    }

    PARK_KEYWORDS: dict[str, str] = {
        "bwindi": "Bwindi Impenetrable National Park",
        "serengeti": "Serengeti National Park",
        "ngorongoro": "Ngorongoro Crater",
        "queen elizabeth": "Queen Elizabeth National Park",
        "murchison": "Murchison Falls National Park",
        "kibale": "Kibale Forest",
        "maasai mara": "Maasai Mara National Reserve",
        "mara": "Maasai Mara",
        "amboseli": "Amboseli National Park",
        "tarangire": "Tarangire National Park",
        "kidepo": "Kidepo Valley National Park",
        "rwenzori": "Rwenzori Mountains",
        "lake manyara": "Lake Manyara National Park",
    }

    GUIDE_KEYWORDS: list[str] = [
        "peter",
        "kato",
        "ssali",
        "joram",
        "robert",
        "alice",
        "guide",
        "driver",
        "tracker",
        "ranger",
    ]

    ECSTATIC_WORDS: set[str] = {
        "breathtaking",
        "unbelievable",
        "magical",
        "incredible",
        "spectacular",
        "phenomenal",
        "best trip",
        "best moment",
        "pure joy",
        "joy",
        "life-changing",
        "unforgettable",
        "loved",
        "adored",
    }

    NEGATIVE_WORDS: set[str] = {
        "disappointed",
        "terrible",
        "awful",
        "broke down",
        "breakdown",
        "dirty",
        "cold shower",
        "sick",
        "food poisoning",
        "missed flight",
        "lost luggage",
        "bad guide",
        "complaint",
        "refund",
    }

    MEMOIR_KEYWORDS: dict[str, str] = {
        "regenerate": "regenerate_memoir",
        "re-render": "regenerate_memoir",
        "new memoir": "regenerate_memoir",
        "update memoir": "regenerate_memoir",
        "update my memoir": "regenerate_memoir",
        "album": "regenerate_memoir",
        "keepsake": "regenerate_memoir",
        "cover": "update_cover",
        "caption": "add_caption",
        "print": "print_copy",
        "book": "regenerate_memoir",
    }

    @classmethod
    def extract(cls, text: str) -> CampfireReflectionTriage:
        """Run deterministic rule-based memory and reflection extraction."""
        start_t = time.perf_counter()
        txt = (text or "").lower()

        # 1. Species Highlighted
        species: list[str] = []
        for kw, canonical in cls.SPECIES_KEYWORDS.items():
            if re.search(r"\b" + re.escape(kw) + r"(?:s|es)?\b", txt):
                if canonical not in species:
                    species.append(canonical)

        # 2. Parks Highlighted
        parks: list[str] = []
        for kw, canonical in cls.PARK_KEYWORDS.items():
            if re.search(r"\b" + re.escape(kw) + r"\b", txt):
                if canonical not in parks:
                    parks.append(canonical)

        # 3. Guide Shoutouts
        guides: list[str] = []
        for g in ("peter", "kato", "ssali", "joram", "robert"):
            if re.search(r"\b" + g + r"\b", txt):
                name_cap = g.capitalize()
                if name_cap not in guides:
                    guides.append(f"{name_cap} (Guide)")
        if not guides and ("guide" in txt or "driver" in txt or "tracker" in txt):
            # Extract possible guide name following "guide" / "our guide"
            match = re.search(r"(?:our\s+)?(?:guide|driver|tracker)\s+([A-Z][a-z]+)", text)
            if match:
                guides.append(f"{match.group(1)} (Guide)")
            else:
                guides.append("Field Guide / Driver")

        # 4. Favorite Moments
        moments: list[str] = []
        if species:
            moments.append(f"Encounter with {', '.join(species[:2])}")
        if "sunset" in txt or "sunrise" in txt:
            moments.append("Savanna sunrise/sunset vista")
        if "balloon" in txt:
            moments.append("Hot air balloon safari")
        if "trek" in txt or "trekking" in txt:
            moments.append("Rainforest tracking expedition")
        if not moments and parks:
            moments.append(f"Exploring {parks[0]}")

        # 5. Sentiment Analysis
        has_negative = any(re.search(r"\b" + re.escape(w) + r"\b", txt) for w in cls.NEGATIVE_WORDS)
        has_ecstatic = any(re.search(r"\b" + re.escape(w) + r"\b", txt) for w in cls.ECSTATIC_WORDS)

        if has_negative:
            sentiment = "disappointed" if "terrible" in txt or "refund" in txt else "mixed"
            sentiment_score = 0.35 if sentiment == "disappointed" else 0.55
            service_issue = True
            # Extract issue snippet
            issue_desc = "Traveler expressed concern or dissatisfaction in reflection."
            for nw in cls.NEGATIVE_WORDS:
                if nw in txt:
                    issue_desc = f"Service concern mentioned: '{nw}'"
                    break
        elif has_ecstatic:
            sentiment = "ecstatic"
            sentiment_score = 0.96
            service_issue = False
            issue_desc = None
        elif any(w in txt for w in ("good", "great", "nice", "enjoyed", "thank")):
            sentiment = "positive"
            sentiment_score = 0.85
            service_issue = False
            issue_desc = None
        else:
            sentiment = "reflective"
            sentiment_score = 0.75
            service_issue = False
            issue_desc = None

        # 6. Memoir Action Requested
        memoir_action: Literal[
            "none", "regenerate_memoir", "update_cover", "add_caption", "print_copy"
        ] = "none"
        for kw, action in cls.MEMOIR_KEYWORDS.items():
            if kw in txt and any(m in txt for m in ("memoir", "album", "keepsake", "pdf", "cover", "print")):
                memoir_action = action  # type: ignore[assignment]
                break

        # 7. Memoir Custom Note
        custom_note: str | None = None
        if "dedication" in txt or "cover note" in txt or "add note" in txt:
            custom_note = text.strip()

        # 8. Review / Referral Intent
        review_intent: Literal["promoter_5star", "neutral", "detractor", "unspecified"] = "unspecified"
        if sentiment in ("ecstatic", "positive") and any(
            r in txt for r in ("review", "recommend", "tripadvisor", "google", "friends", "share")
        ):
            review_intent = "promoter_5star"
        elif sentiment in ("mixed", "disappointed"):
            review_intent = "detractor"

        elapsed_ms = (time.perf_counter() - start_t) * 1000.0

        return CampfireReflectionTriage(
            favorite_moments=moments,
            species_highlighted=species,
            parks_highlighted=parks,
            guide_shoutouts=guides,
            sentiment=sentiment,
            sentiment_score=sentiment_score,
            memoir_action=memoir_action,
            memoir_custom_note=custom_note,
            review_referral_intent=review_intent,
            service_issue_flag=service_issue,
            service_issue_description=issue_desc,
            confidence=0.88,
            evaluator="mock_campfire_sage",
            latency_ms=elapsed_ms,
        )


# ---------------------------------------------------------------------------
# 2. Levanto AI Sage2 Live Adapter (Sub-150ms Streaming Extraction)
# ---------------------------------------------------------------------------


class Sage2CampfireAdapter:
    """Levanto AI Sage2 streaming decision & extraction adapter for post-trip campfire reflection."""

    DEFAULT_API_URL = "https://sage.levanto.ai"

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout: float = 3.5,
        _allow_in_test: bool = False,
    ) -> None:
        settings = get_settings()
        candidates = [
            api_key,
            os.environ.get("SAGE2_API_KEY"),
            os.environ.get("LEVANTO_API_KEY"),
            getattr(settings, "SAGE2_API_KEY", None),
            getattr(settings, "LEVANTO_API_KEY", None),
        ]
        self.candidate_keys = list(
            dict.fromkeys(str(k).strip() for k in candidates if k and str(k).strip())
        )
        self.api_key = self.candidate_keys[0] if self.candidate_keys else ""
        self.api_url = (
            api_url
            or os.environ.get("SAGE2_API_URL")
            or os.environ.get("LEVANTO_API_URL")
            or self.DEFAULT_API_URL
        ).rstrip("/")
        self.timeout = timeout
        self._explicit_api_key = api_key is not None
        self._allow_in_test = _allow_in_test

    @property
    def is_configured(self) -> bool:
        return bool(self.candidate_keys)

    @staticmethod
    def _is_test_runtime() -> bool:
        if os.environ.get("SAFARI_ALLOW_LIVE_COPROCESSOR_IN_TESTS") == "1":
            return False
        return os.environ.get("ENVIRONMENT", "").lower() == "test" or bool(
            os.environ.get("PYTEST_CURRENT_TEST")
        )

    async def extract_reflection(self, message: str) -> CampfireReflectionTriage:
        """Call Levanto Sage 2 (`/decide/batch` + `/v1/extract`) for campfire reflection triage."""
        is_test_env = self._is_test_runtime()
        if not self.is_configured or (is_test_env and not self._allow_in_test and not self._explicit_api_key):
            return MockCampfireSageAdapter.extract(message)

        from app.adapters.decision_classifier import Sage2DecisionAdapter

        start_t = time.perf_counter()

        batch_payload = {
            "requests": [
                {
                    "content": message,
                    "questions": [
                        {
                            "id": "sentiment",
                            "kind": "choice",
                            "instructions": "What is the overall sentiment of the traveler's campfire reflection?",
                            "options": [
                                {"option": "ecstatic", "description": "Deeply moved, joyful, life-changing enthusiasm"},
                                {"option": "positive", "description": "Warm, appreciative, satisfied reflection"},
                                {"option": "reflective", "description": "Thoughtful or calm storytelling without strong extremes"},
                                {"option": "mixed", "description": "Enjoyed parts of the trip but notes an annoyance or issue"},
                                {"option": "disappointed", "description": "Unhappy or reporting a serious complaint"},
                            ],
                        },
                        {
                            "id": "sentiment_score",
                            "kind": "scale",
                            "instructions": "Score traveler delight from 0 (disappointed/upset) to 4 (ecstatic promoter).",
                            "levels": [
                                {"level": 0, "description": "Disappointed / demanding refund"},
                                {"level": 1, "description": "Mixed or dissatisfied"},
                                {"level": 2, "description": "Neutral / quiet"},
                                {"level": 3, "description": "Positive and happy"},
                                {"level": 4, "description": "Ecstatic / life-changing trip"},
                            ],
                        },
                        {
                            "id": "memoir_action",
                            "kind": "choice",
                            "instructions": "Does the traveler request an action on their keepsake memoir album?",
                            "options": [
                                {"option": "none", "description": "No album modification requested"},
                                {"option": "regenerate_memoir", "description": "Regenerate, update, or rebuild the memoir/keepsake"},
                                {"option": "update_cover", "description": "Change cover photo, dedication, or cover text"},
                                {"option": "add_caption", "description": "Add a caption or personal note"},
                                {"option": "print_copy", "description": "Print or order a physical photobook"},
                            ],
                        },
                        {
                            "id": "service_issue_flag",
                            "kind": "yesno",
                            "instructions": "Did the client mention a service complaint, vehicle breakdown, illness, or defect?",
                        },
                    ],
                }
            ]
        }

        extract_payload = {
            "content": message,
            "extract": {
                "favorite_moments": ["standout wildlife moment, encounter, or vista fondly recalled"],
                "species_highlighted": ["wildlife species mentioned (gorilla, lion, leopard, elephant, etc.)"],
                "parks_highlighted": ["national park, reserve, or lodge mentioned"],
                "guide_shoutouts": ["names of guides, drivers, trackers, or rangers praised"],
                "service_issue_description": "concise one-line summary of any service complaint if present",
            },
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Client-Domain": "safari-campfire-reflection",
        }

        try:
            batch_data: dict[str, Any] = {}
            extract_data: dict[str, Any] = {}
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                last_exc: Exception | None = None
                for key in self.candidate_keys:
                    req_headers = {
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                        "X-Client-Domain": "safari-campfire-reflection",
                    }
                    if "/decide" in self.api_url:
                        legacy_payload = {
                            "model": "levanto-sage-2",
                            "text": message,
                            "questions": batch_payload["requests"][0]["questions"],
                            "temperature": 0.0,
                            "stream": False,
                        }
                        resp = await client.post(self.api_url, json=legacy_payload, headers=req_headers)
                        if resp.status_code in (401, 403):
                            last_exc = httpx.HTTPStatusError("Auth rejected", request=resp.request, response=resp)
                            continue
                        resp.raise_for_status()
                        batch_data = resp.json()
                        extract_data = {}
                        last_exc = None
                        break
                    else:
                        b_task = client.post(f"{self.api_url}/decide/batch", json=batch_payload, headers=req_headers)
                        e_task = client.post(f"{self.api_url}/v1/extract", json=extract_payload, headers=req_headers)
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

            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            det = MockCampfireSageAdapter.extract(message)
            answers_map = Sage2DecisionAdapter._parse_decide_answers(batch_data)
            ext_vals = (extract_data.get("values") if isinstance(extract_data, dict) else None) or {}
            legacy_answers = batch_data.get("answers") or batch_data.get("extractions") or {}
            if isinstance(legacy_answers, dict) and not ext_vals:
                ext_vals = legacy_answers

            sentiment_val = Sage2DecisionAdapter._extract_choice(
                answers_map.get("sentiment"), default=str(legacy_answers.get("sentiment", det.sentiment) if isinstance(legacy_answers, dict) else det.sentiment)
            ).lower()
            if sentiment_val not in ("ecstatic", "positive", "reflective", "mixed", "disappointed"):
                sentiment_val = det.sentiment

            memoir_val = Sage2DecisionAdapter._extract_choice(
                answers_map.get("memoir_action"), default=str(legacy_answers.get("memoir_action", det.memoir_action) if isinstance(legacy_answers, dict) else det.memoir_action)
            ).lower()
            if memoir_val not in (
                "none",
                "regenerate_memoir",
                "update_cover",
                "add_caption",
                "print_copy",
            ):
                memoir_val = det.memoir_action
            if memoir_val == "none" and det.memoir_action != "none":
                memoir_val = det.memoir_action

            scale_obj = (answers_map.get("sentiment_score") or {}).get("result") or answers_map.get("sentiment_score") or {}
            if scale_obj.get("score") is not None:
                sentiment_score = round(max(0.0, min(1.0, float(scale_obj["score"]) / 4.0)), 2)
            else:
                sentiment_score = float(legacy_answers.get("sentiment_score", det.sentiment_score) if isinstance(legacy_answers, dict) else det.sentiment_score)

            issue_raw = Sage2DecisionAdapter._extract_choice(answers_map.get("service_issue_flag"), default="no")
            service_issue_flag = issue_raw.lower() in ("yes", "true", "1") or bool(
                isinstance(legacy_answers, dict) and legacy_answers.get("service_issue_flag")
            ) or det.service_issue_flag

            moments = list(dict.fromkeys([*(ext_vals.get("favorite_moments") or []), *det.favorite_moments]))
            species = list(dict.fromkeys([*(ext_vals.get("species_highlighted") or []), *det.species_highlighted]))
            parks = list(dict.fromkeys([*(ext_vals.get("parks_highlighted") or []), *det.parks_highlighted]))
            guides = list(dict.fromkeys([*(ext_vals.get("guide_shoutouts") or []), *det.guide_shoutouts]))
            issue_desc = ext_vals.get("service_issue_description") or det.service_issue_description

            return CampfireReflectionTriage(
                favorite_moments=moments,
                species_highlighted=species,
                parks_highlighted=parks,
                guide_shoutouts=guides,
                sentiment=sentiment_val,  # type: ignore[arg-type]
                sentiment_score=sentiment_score,
                memoir_action=memoir_val,  # type: ignore[arg-type]
                service_issue_flag=service_issue_flag,
                service_issue_description=issue_desc,
                confidence=float(batch_data.get("confidence", 0.95)),
                evaluator="levanto_sage2",
                latency_ms=elapsed_ms,
            )

        except Exception as exc:
            logger.warning(
                "Levanto Sage2 Campfire call failed (%s); cascading to deterministic fallback",
                exc,
            )
            fallback = MockCampfireSageAdapter.extract(message)
            fallback.evaluator = "mock_campfire_fallback"
            return fallback


# ---------------------------------------------------------------------------
# 3. Main Campfire Sage Engine (Orchestrator & Case Enricher)
# ---------------------------------------------------------------------------


class CampfireSageEngine:
    """Orchestrator that combines Sage2 extraction with durable case updates for Zaabu."""

    def __init__(self, adapter: Sage2CampfireAdapter | None = None) -> None:
        self.adapter = adapter or Sage2CampfireAdapter()

    async def evaluate_reflection(self, message: str) -> CampfireReflectionTriage:
        """Run sub-150ms reflection extraction on a traveler message."""
        return await self.adapter.extract_reflection(message)

    async def enrich_campfire_turn(
        self,
        case: SafariCase,
        message: str,
    ) -> tuple[SafariCase, CampfireReflectionTriage, bool]:
        """Process a campfire message: extract memories, flag memoir action, and update case."""
        triage = await self.evaluate_reflection(message)
        modified = False
        updated_case = case

        # If species or favorite moments were mentioned, enrich the case's memory/sightings metadata
        # (Without fabricating new sightings, attach reflection highlights to notes if helpful)
        if triage.favorite_moments or triage.guide_shoutouts:
            modified = True

        return updated_case, triage, modified


# ---------------------------------------------------------------------------
# Global Singleton
# ---------------------------------------------------------------------------

_CAMPFIRE_SAGE_ENGINE: CampfireSageEngine | None = None


def get_campfire_sage_engine() -> CampfireSageEngine:
    """Return the global CampfireSageEngine instance."""
    global _CAMPFIRE_SAGE_ENGINE
    if _CAMPFIRE_SAGE_ENGINE is None:
        _CAMPFIRE_SAGE_ENGINE = CampfireSageEngine()
    return _CAMPFIRE_SAGE_ENGINE
