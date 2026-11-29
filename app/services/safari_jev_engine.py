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
"""Safari Jev Intelligence Engine for Zuri (Pre-Trip) and Zaabu (Post-Trip).

Uses TypeSafe AI Jev (`jev-1.13` / System One) calibrated decision primitives
(`Choice`, `Score`, `Noul`) at $0.042/1M input tokens vs $0.30/1M Gemini Flash:

1. For Zuri (Safari Concierge):
   - Explainable 0-100 Safari Lead Priority Scoring (Hot >= 75, Warm 45-74, Cold < 45).
   - Fast Coordinator Sub-Agent Routing (`Choice`).
   - Operator VIP Charter & Group Escalation Gate (`Choice` + `Score`).

2. For Zaabu (Campfire Reflection Concierge):
   - Campfire Intent Classification (`Choice`: reminisce_sighting, guide_gratitude,
     memoir_action, service_incident, future_trip_rebook, review_referral).
   - Net Promoter / Client Delight Scoring (`Score`: 0.0 to 1.0).
   - Memoir Rebuild Throttling Gate (prevents expensive PDF re-renders on trivial chat).
   - Closed-Loop Rebooking Handoff (Zaabu -> Zuri for repeat safari bookings).
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.settings import get_settings

logger = logging.getLogger(__name__)

# Token pricing constants
JEV_INPUT_PRICE_PER_1M = 0.042
GEMINI_FLASH_INPUT_PRICE_PER_1M = 0.300


# ---------------------------------------------------------------------------
# Output Schemas
# ---------------------------------------------------------------------------


class SafariLeadScore(BaseModel):
    """Explainable 0-100 Lead Priority Score for Zuri."""

    score: int = Field(ge=0, le=100, description="Lead score from 0 to 100.")
    temperature: Literal["hot", "warm", "cold"] = Field(description="Lead temperature category.")
    vip_charter_flag: bool = Field(default=False, description="Whether private charter/VIP group detected.")
    sales_queue_action: str = Field(description="Recommended action for sales / coordinator.")
    breakdown: list[dict[str, Any]] = Field(default_factory=list, description="Score component rubric.")


class CampfireJevDecision(BaseModel):
    """Calibrated System One decision for Zaabu."""

    intent: Literal[
        "reminisce_sighting",
        "guide_gratitude",
        "memoir_action",
        "service_incident",
        "future_trip_rebook",
        "review_referral",
        "general_reflection",
    ] = Field(description="Core post-trip campfire intent.")
    delight_score: float = Field(ge=0.0, le=1.0, description="Client satisfaction/delight (0.0 to 1.0).")
    should_rebuild_memoir: bool = Field(description="True if memoir PDF regeneration should be triggered.")
    rebook_handoff_ready: bool = Field(description="True if client wants to plan their next safari with Zuri.")
    rebook_destination: str | None = Field(default=None, description="Next destination mentioned.")
    escalate_to_ops: bool = Field(description="True if service defect requires human guest relations intervention.")
    confidence: float = Field(default=0.92, description="Model decision confidence.")
    evaluator: str = Field(default="mock_safari_jev", description="Evaluator used.")
    latency_ms: float = Field(default=0.0, description="Decision latency in milliseconds.")


class SafariJevTurnDecision(BaseModel):
    """Calibrated System One decision for Zuri across INQUIRY_RECEIVED -> IN_TRIP."""

    intent: Literal[
        "discovery_preferences",
        "package_question",
        "request_proposal",
        "negotiate_price_or_changes",
        "accept_proposal",
        "payment_request",
        "pre_departure_help",
        "in_trip_help",
        "escalation_needed",
        "general_question",
    ] = Field(default="general_question", description="Primary operational safari intent.")
    policy_envelope: Literal["within_ai_envelope", "requires_specialist", "requires_gm"] = Field(
        default="within_ai_envelope", description="Policy authority envelope for this request."
    )
    auto_reply_safe: bool = Field(default=True, description="Whether Zuri may answer directly without escalation.")
    lead_score: int = Field(default=50, ge=0, le=100, description="0-100 safari lead priority score.")
    lead_temperature: Literal["hot", "warm", "cold"] = Field(default="warm", description="Lead temperature.")
    sales_queue_action: str = Field(default="", description="Recommended sales/coordinator routing action.")
    should_enter_negotiation: bool = Field(
        default=False,
        description="True when the case is in PROPOSAL_SENT and client asks for changes or accepts.",
    )
    client_action_hint: Literal["none", "revision_requested", "proposal_accepted"] = Field(
        default="none",
        description="Server-side ClientAction webhook trigger implied by the message in PROPOSAL_SENT.",
    )
    confidence: float = Field(default=0.92, description="Decision confidence.")
    evaluator: str = Field(default="mock_safari_jev", description="Evaluator used.")
    latency_ms: float = Field(default=0.0, description="Decision latency in milliseconds.")


# ---------------------------------------------------------------------------
# 1. Deterministic System One Evaluator (Sub-millisecond)
# ---------------------------------------------------------------------------


class MockSafariJevAdapter:
    """Deterministic, resilient rule-based evaluator for offline, CI/CD, and fallback."""

    @staticmethod
    def score_safari_lead(
        message: str = "",
        party_size: int | None = None,
        budget_usd: float | None = None,
        travel_month: str | None = None,
        has_phone: bool = False,
        is_repeat: bool = False,
    ) -> SafariLeadScore:
        """Compute explainable 0-100 Safari Lead Priority Score for Zuri."""
        txt = (message or "").lower()
        score = 0
        breakdown: list[dict[str, Any]] = []

        # 1. Budget Viability (up to +25)
        if budget_usd:
            if budget_usd >= 10000.0 or (party_size and budget_usd / party_size >= 2500.0):
                score += 25
                breakdown.append({"signal": "High-value luxury budget (>= $10k or >= $2.5k/pax)", "points": 25})
            elif budget_usd >= 5000.0:
                score += 15
                breakdown.append({"signal": "Solid classic safari budget (>= $5k)", "points": 15})
        elif any(w in txt for w in ("$10,000", "$15,000", "$20,000", "$12,000", "luxury", "high-end")):
            score += 20
            breakdown.append({"signal": "Luxury tier text signal", "points": 20})

        # 2. Specific Travel Window / Month (up to +20)
        if travel_month or any(
            m in txt
            for m in (
                "january", "february", "march", "april", "may", "june",
                "july", "august", "september", "october", "november", "december",
                "jul", "aug", "sep", "oct", "2026", "2027",
            )
        ):
            score += 20
            breakdown.append({"signal": "Specific travel month or season defined", "points": 20})

        # 3. Party Size Defined (+15)
        if party_size or any(p in txt for p in ("people", "travelers", "friends", "couple", "family", "adults", "pax")):
            score += 15
            breakdown.append({"signal": "Defined group / party size", "points": 15})

        # 4. Specific Wildlife / Park Target (+15)
        if any(w in txt for w in ("gorilla", "chimpanzee", "serengeti", "migration", "bwindi", "crater", "lions")):
            score += 15
            breakdown.append({"signal": "Named flagship wildlife experience (Gorillas / Migration / Big 5)", "points": 15})

        # 5. Direct Contact (+10)
        if has_phone or any(c in txt for c in ("+256", "+1", "+44", "whatsapp", "phone", "call")):
            score += 10
            breakdown.append({"signal": "Direct phone / WhatsApp contact provided", "points": 10})

        # 6. VIP Charter / Large Group (+15)
        is_vip = any(w in txt for w in ("helicopter", "charter", "private plane", "fly-in", "8 people", "10 people", "12 people"))
        if is_vip:
            score += 15
            breakdown.append({"signal": "VIP private charter or large group block", "points": 15})

        # Clamp score
        final_score = max(5, min(99, score))
        if is_vip:
            final_score = max(final_score, 85)
            temp: Literal["hot", "warm", "cold"] = "hot"
            action = "VIP Priority Queue — VIP private charter/large group requires senior outfitter quote within 1 hour"
        elif final_score >= 75:
            temp = "hot"
            action = "VIP Priority Queue — Fast-track proposal within 1 hour & notify senior outfitter"
        elif final_score >= 45:
            temp = "warm"
            action = "Standard Concierge Stream — Match packages & refine preferences"
        else:
            temp = "cold"
            action = "Nurture Stream — Low-touch inspirational itinerary guide"

        return SafariLeadScore(
            score=final_score,
            temperature=temp,
            vip_charter_flag=is_vip,
            sales_queue_action=action,
            breakdown=breakdown,
        )

    @classmethod
    def evaluate_campfire_turn(cls, text: str) -> CampfireJevDecision:
        """Evaluate post-trip campfire intent and sentiment using calibrated Jev rules."""
        start_t = time.perf_counter()
        txt = (text or "").lower()

        # Service Incident Check
        has_incident = any(
            w in txt
            for w in (
                "complaint", "awful", "terrible", "broke down", "dirty", "food poisoning",
                "sick", "missed flight", "lost luggage", "refund", "unacceptable",
            )
        )
        if has_incident:
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            return CampfireJevDecision(
                intent="service_incident",
                delight_score=0.25,
                should_rebuild_memoir=False,
                rebook_handoff_ready=False,
                escalate_to_ops=True,
                evaluator="mock_safari_jev",
                latency_ms=elapsed_ms,
            )

        # Future Rebooking Intent
        has_rebook = any(
            r in txt
            for r in (
                "next trip", "next safari", "next year", "plan another", "come back",
                "visit kenya", "visit tanzania", "visit rwanda", "rebook",
            )
        )
        rebook_dest = None
        if has_rebook:
            for dest in ("tanzania", "kenya", "rwanda", "uganda", "serengeti", "mara", "zanzibar"):
                if dest in txt:
                    rebook_dest = dest.capitalize()
                    break

        # Memoir Action Check
        has_memoir = any(
            m in txt
            for m in (
                "regenerate", "re-render", "update memoir", "new memoir", "album",
                "change cover", "keepsake", "add photo", "photo book",
            )
        )

        # Guide Gratitude
        has_guide = any(
            g in txt
            for g in ("peter", "kato", "ssali", "driver", "guide", "tracker", "ranger")
        ) and any(p in txt for p in ("great", "wonderful", "amazing", "best", "thank", "loved", "incredible"))

        # Review / Referral
        has_review = any(
            r in txt
            for r in ("review", "tripadvisor", "google", "recommend", "tell our friends", "referral")
        )

        # Sighting / Story Recall
        has_sighting = any(
            s in txt
            for s in ("gorilla", "lion", "leopard", "cheetah", "elephant", "sunset", "balloon", "savanna", "sightings")
        )

        # Resolve primary intent
        if has_rebook:
            intent = "future_trip_rebook"
        elif has_memoir:
            intent = "memoir_action"
        elif has_guide:
            intent = "guide_gratitude"
        elif has_review:
            intent = "review_referral"
        elif has_sighting:
            intent = "reminisce_sighting"
        else:
            intent = "general_reflection"

        # Delight Score
        if any(w in txt for w in ("breathtaking", "unbelievable", "magical", "incredible", "best trip", "life-changing")):
            delight = 0.98
        elif any(w in txt for w in ("loved", "wonderful", "great", "amazing", "enjoyed")) or has_sighting or has_guide:
            delight = 0.88
        else:
            delight = 0.78

        elapsed_ms = (time.perf_counter() - start_t) * 1000.0

        return CampfireJevDecision(
            intent=intent,
            delight_score=delight,
            should_rebuild_memoir=has_memoir,
            rebook_handoff_ready=has_rebook,
            rebook_destination=rebook_dest,
            escalate_to_ops=False,
            confidence=0.94,
            evaluator="mock_safari_jev",
            latency_ms=elapsed_ms,
        )

    @classmethod
    def evaluate_safari_turn(
        cls,
        message: str,
        *,
        current_step: str = "QUALIFYING",
        party_size: int | None = None,
        budget_usd: float | None = None,
        travel_month: str | None = None,
        has_phone: bool = False,
        has_proposal: bool = False,
        discount_cap_pct: float = 10.0,
    ) -> SafariJevTurnDecision:
        """Deterministic System One triage for Zuri across pre-trip, booking, and in-trip steps."""
        start_t = time.perf_counter()
        txt = (message or "").lower()
        lead = cls.score_safari_lead(
            message=message,
            party_size=party_size,
            budget_usd=budget_usd,
            travel_month=travel_month,
            has_phone=has_phone,
        )

        # Check discount requests vs cap
        pct_matches = re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:off|discount)?", txt)
        requested_discount = max((float(p) for p in pct_matches), default=0.0)
        asks_extension = any(
            kw in txt for kw in ("extra night", "additional night", "extend by", "add a night", "add 2 nights", "add nights")
        )
        asks_charter = bool(lead.vip_charter_flag) or (party_size is not None and party_size >= 8)
        asks_refund_or_legal = any(
            kw in txt for kw in ("refund", "cancel my", "cancellation policy", "lawsuit", "chargeback", "lawyer")
        )

        policy_envelope: Literal["within_ai_envelope", "requires_specialist", "requires_gm"] = "within_ai_envelope"
        auto_reply_safe = True
        if asks_charter or requested_discount > max(discount_cap_pct + 5.0, 20.0):
            policy_envelope = "requires_gm"
            auto_reply_safe = False
        elif requested_discount > discount_cap_pct or asks_extension or asks_refund_or_legal:
            policy_envelope = "requires_specialist"
            auto_reply_safe = False

        # Detect intent & PROPOSAL_SENT state advance hints
        is_accept = any(
            kw in txt
            for kw in (
                "accept the proposal",
                "accept this proposal",
                "approve the proposal",
                "let's reserve",
                "lets reserve",
                "ready to reserve",
                "ready to book",
                "book this package",
                "proceed with this proposal",
                "i accept",
                "we accept",
            )
        )
        is_negotiate = (
            requested_discount > 0
            or asks_extension
            or any(
                kw in txt
                for kw in (
                    "discount",
                    "cheaper",
                    "lower the price",
                    "reduce price",
                    "switch to",
                    "different package",
                    "change lodge",
                    "change the lodge",
                    "customiz",
                    "adjust",
                    "modify",
                    "revision",
                    "instead of",
                )
            )
        )
        is_payment = any(
            kw in txt
            for kw in ("payment link", "pay deposit", "pay now", "checkout", "how do i pay", "pay the deposit")
        )
        is_request_proposal = any(
            kw in txt
            for kw in (
                "send proposal",
                "send a proposal",
                "build proposal",
                "create proposal",
                "prepare proposal",
                "official quote",
                "formal quote",
                "go with this package",
                "choose this package",
            )
        )
        is_package_q = any(
            kw in txt
            for kw in (
                "how much",
                "price",
                "cost",
                "package",
                "itinerary",
                "lodge",
                "include",
                "availability",
                "tell me more",
                "compare",
            )
        )

        intent: SafariJevTurnDecision.__annotations__["intent"] = "general_question"  # type: ignore[assignment]
        if current_step == "PRE_DEPARTURE":
            intent = "pre_departure_help"
        elif current_step == "IN_TRIP":
            intent = "in_trip_help"
        elif not auto_reply_safe:
            intent = "escalation_needed" if asks_refund_or_legal or asks_charter else "negotiate_price_or_changes"
        elif is_accept and has_proposal:
            intent = "accept_proposal"
        elif is_payment and has_proposal:
            intent = "payment_request"
        elif is_negotiate and has_proposal:
            intent = "negotiate_price_or_changes"
        elif is_request_proposal:
            intent = "request_proposal"
        elif is_package_q:
            intent = "package_question"
        elif any(kw in txt for kw in ("people", "travel", "safari", "gorilla", "serengeti", "budget", "month", "aug", "jul", "jun", "sep", "oct", "dec")):
            intent = "discovery_preferences"

        client_action_hint: Literal["none", "revision_requested", "proposal_accepted"] = "none"
        should_enter_negotiation = False
        if current_step == "PROPOSAL_SENT":
            if is_accept or is_payment:
                client_action_hint = "proposal_accepted"
                should_enter_negotiation = True
            elif is_negotiate or not auto_reply_safe:
                client_action_hint = "revision_requested"
                should_enter_negotiation = True

        elapsed_ms = (time.perf_counter() - start_t) * 1000.0
        return SafariJevTurnDecision(
            intent=intent,  # type: ignore[arg-type]
            policy_envelope=policy_envelope,
            auto_reply_safe=auto_reply_safe,
            lead_score=lead.score,
            lead_temperature=lead.temperature,
            sales_queue_action=lead.sales_queue_action,
            should_enter_negotiation=should_enter_negotiation,
            client_action_hint=client_action_hint,
            confidence=0.92,
            evaluator="mock_safari_jev",
            latency_ms=elapsed_ms,
        )


# ---------------------------------------------------------------------------
# 2. Live TypeSafe AI Jev Adapter (`jev-latest` System One)
# ---------------------------------------------------------------------------


class LiveSafariJevAdapter:
    """TypeSafe AI Jev live System One decision adapter (`model="jev-latest"`)."""

    DEFAULT_API_URL = "https://api.typesafe.ai/v1/systemone"

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout: float = 3.5,
        _allow_in_test: bool = False,
    ) -> None:
        settings = get_settings()
        self.api_key = (
            api_key
            or os.environ.get("JEV_API_KEY")
            or getattr(settings, "JEV_API_KEY", "")
        )
        self.api_url = (
            api_url
            or os.environ.get("JEV_API_URL")
            or self.DEFAULT_API_URL
        )
        self.timeout = timeout
        self._explicit_api_key = api_key is not None
        self._allow_in_test = _allow_in_test

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def _should_skip_live_network(self) -> bool:
        if not self.is_configured:
            return True
        if os.environ.get("SAFARI_ALLOW_LIVE_COPROCESSOR_IN_TESTS") == "1":
            return False
        is_test_env = os.environ.get("ENVIRONMENT", "").lower() == "test" or bool(
            os.environ.get("PYTEST_CURRENT_TEST")
        )
        if is_test_env and not self._allow_in_test and not self._explicit_api_key:
            return True
        return False

    async def evaluate_campfire_decision(self, message: str) -> CampfireJevDecision:
        """Call Jev System One (`jev-latest`) for post-trip campfire intent and satisfaction."""
        if self._should_skip_live_network():
            return MockSafariJevAdapter.evaluate_campfire_turn(message)

        start_t = time.perf_counter()
        payload = {
            "model": "jev-latest",
            "state": f"Post-trip safari campfire message from returning guest:\n{message}",
            "questions": {
                "intent": {
                    "type": "choice",
                    "instructions": "Classify the traveler's post-trip campfire intent.",
                    "criteria": {
                        "reminisce_sighting": "Recalling a wildlife sighting, landscape, or safari highlight",
                        "guide_gratitude": "Praising or thanking a safari guide, driver, tracker, or lodge team",
                        "memoir_action": "Requesting to regenerate, update, edit cover, add captions, or print the memoir",
                        "service_incident": "Reporting a service problem, vehicle breakdown, complaint, or refund demand",
                        "future_trip_rebook": "Asking to plan, customize, or book a future safari trip",
                        "review_referral": "Offering a review, testimonial, or referral to friends",
                        "general_reflection": "General warm post-trip campfire reflection",
                    },
                },
                "should_rebuild_memoir": {
                    "type": "noul",
                    "instructions": "Did the guest explicitly ask to regenerate, update, or rebuild their memoir/album?",
                },
                "rebook_handoff_ready": {
                    "type": "noul",
                    "instructions": "Is the guest asking to plan or book another future safari trip?",
                },
                "escalate_to_ops": {
                    "type": "noul",
                    "instructions": "Does this message report a service failure, complaint, or refund request needing human ops follow-up?",
                },
            },
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Client-Domain": "safari-campfire-jev",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            answers = data.get("answers") or {}
            det = MockSafariJevAdapter.evaluate_campfire_turn(message)

            raw_intent = str(answers.get("intent", {}).get("choice") or det.intent)
            valid_intents = {
                "reminisce_sighting",
                "guide_gratitude",
                "memoir_action",
                "service_incident",
                "future_trip_rebook",
                "review_referral",
                "general_reflection",
            }
            if raw_intent not in valid_intents:
                raw_intent = det.intent

            should_rebuild = float(answers.get("should_rebuild_memoir", {}).get("noul", 0.0)) >= 0.5
            rebook_ready = float(answers.get("rebook_handoff_ready", {}).get("noul", 0.0)) >= 0.5
            ops_escalate = float(answers.get("escalate_to_ops", {}).get("noul", 0.0)) >= 0.5
            conf = float(answers.get("intent", {}).get("confidence", 0.95))

            if ops_escalate or raw_intent == "service_incident":
                delight = min(det.delight_score, 0.30)
            else:
                delight = max(det.delight_score, 0.85) if conf >= 0.7 else det.delight_score

            return CampfireJevDecision(
                intent=raw_intent,  # type: ignore[arg-type]
                delight_score=round(delight, 2),
                should_rebuild_memoir=should_rebuild or det.should_rebuild_memoir,
                rebook_handoff_ready=rebook_ready or det.rebook_handoff_ready,
                rebook_destination=det.rebook_destination,
                escalate_to_ops=ops_escalate or det.escalate_to_ops,
                confidence=round(conf, 3),
                evaluator="jev_systemone",
                latency_ms=elapsed_ms,
            )
        except Exception as exc:
            logger.warning("Live Jev call failed (%s); cascading to deterministic fallback", exc)
            fallback = MockSafariJevAdapter.evaluate_campfire_turn(message)
            fallback.evaluator = "mock_safari_jev_fallback"
            return fallback

    async def evaluate_safari_turn(
        self,
        message: str,
        *,
        current_step: str = "QUALIFYING",
        party_size: int | None = None,
        budget_usd: float | None = None,
        travel_month: str | None = None,
        has_phone: bool = False,
        has_proposal: bool = False,
        discount_cap_pct: float = 10.0,
    ) -> SafariJevTurnDecision:
        """Call Jev System One (`jev-latest`) for Zuri turn intent, policy envelope, and negotiation routing."""
        det = MockSafariJevAdapter.evaluate_safari_turn(
            message,
            current_step=current_step,
            party_size=party_size,
            budget_usd=budget_usd,
            travel_month=travel_month,
            has_phone=has_phone,
            has_proposal=has_proposal,
            discount_cap_pct=discount_cap_pct,
        )
        if self._should_skip_live_network():
            return det

        start_t = time.perf_counter()
        state_str = (
            f"Safari concierge stage={current_step}, has_proposal={has_proposal}, "
            f"party_size={party_size}, budget_usd={budget_usd}, discount_cap_pct={discount_cap_pct}%\n"
            f"Guest message: {message}"
        )
        payload = {
            "model": "jev-latest",
            "state": state_str,
            "questions": {
                "intent": {
                    "type": "choice",
                    "instructions": "What is the traveler's primary request in this safari concierge turn?",
                    "criteria": {
                        "discovery_preferences": "Sharing travel dates, group size, budget, or wildlife interests",
                        "package_question": "Asking about safari packages, prices, itineraries, lodges, or availability",
                        "request_proposal": "Selecting a package or asking to build or send a formal safari proposal",
                        "negotiate_price_or_changes": "Asking for a discount, extra nights, lodge change, or proposal modification",
                        "accept_proposal": "Explicitly accepting or approving the proposal to reserve the safari",
                        "payment_request": "Asking for the deposit checkout link or how to pay the deposit",
                        "pre_departure_help": "Asking about pre-departure checklist, visas, vaccines, travel date, or trip brief",
                        "in_trip_help": "On-trip question about wildlife journal, sightings, 3D map, lodge, or route",
                        "escalation_needed": "Legal/refund demand, private helicopter charter, or large group buyout needing human manager",
                        "general_question": "Greeting or general safari question",
                    },
                },
                "policy_envelope": {
                    "type": "choice",
                    "instructions": f"Policy authority needed (AI discount cap is {discount_cap_pct}%; itinerary days/nights are fixed by policy):",
                    "criteria": {
                        "within_ai_envelope": f"Standard catalogue package, within {discount_cap_pct}% discount, no custom itinerary extension",
                        "requires_specialist": "Discount over policy cap, custom extra nights, or bespoke itinerary change needing sales specialist",
                        "requires_gm": "Private helicopter/charter aviation, group >= 8 buyout, refund dispute, or > 20% concession",
                    },
                },
                "auto_reply_safe": {
                    "type": "noul",
                    "instructions": "Is it safe for the AI concierge to answer and quote within catalogue & policy without escalating to a human specialist?",
                },
            },
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Client-Domain": "safari-concierge-jev",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            answers = data.get("answers") or {}
            raw_intent = str(answers.get("intent", {}).get("choice") or det.intent)
            valid_intents = {
                "discovery_preferences",
                "package_question",
                "request_proposal",
                "negotiate_price_or_changes",
                "accept_proposal",
                "payment_request",
                "pre_departure_help",
                "in_trip_help",
                "escalation_needed",
                "general_question",
            }
            if raw_intent not in valid_intents:
                raw_intent = det.intent

            raw_policy = str(answers.get("policy_envelope", {}).get("choice") or det.policy_envelope)
            if raw_policy not in {"within_ai_envelope", "requires_specialist", "requires_gm"}:
                raw_policy = det.policy_envelope

            safe_noul = float(answers.get("auto_reply_safe", {}).get("noul", 1.0 if det.auto_reply_safe else 0.0))
            auto_safe = (safe_noul >= 0.5) and det.auto_reply_safe and (raw_policy == "within_ai_envelope")
            conf = float(answers.get("intent", {}).get("confidence", 0.94))

            # Deterministic policy/action invariants win over ambiguous classifier labels
            action_hint = det.client_action_hint
            enter_neg = det.should_enter_negotiation
            if current_step == "PROPOSAL_SENT" and action_hint == "none":
                if raw_intent == "accept_proposal":
                    action_hint = "proposal_accepted"
                    enter_neg = True
                elif raw_intent == "negotiate_price_or_changes" or not auto_safe:
                    action_hint = "revision_requested"
                    enter_neg = True

            effective_policy = raw_policy if det.policy_envelope == "within_ai_envelope" else det.policy_envelope

            return SafariJevTurnDecision(
                intent=raw_intent,  # type: ignore[arg-type]
                policy_envelope=effective_policy,  # type: ignore[arg-type]
                auto_reply_safe=auto_safe,
                lead_score=det.lead_score,
                lead_temperature=det.lead_temperature,
                sales_queue_action=det.sales_queue_action,
                should_enter_negotiation=enter_neg,
                client_action_hint=action_hint,
                confidence=round(conf, 3),
                evaluator="jev_systemone",
                latency_ms=elapsed_ms,
            )
        except Exception as exc:
            logger.warning("Live Jev safari turn call failed (%s); cascading to deterministic fallback", exc)
            det.evaluator = "mock_safari_jev_fallback"
            return det


# ---------------------------------------------------------------------------
# Global Singleton & Helper Functions
# ---------------------------------------------------------------------------

_SAFARI_JEV_ADAPTER: LiveSafariJevAdapter | None = None


def get_safari_jev_adapter() -> LiveSafariJevAdapter:
    global _SAFARI_JEV_ADAPTER
    if _SAFARI_JEV_ADAPTER is None:
        _SAFARI_JEV_ADAPTER = LiveSafariJevAdapter()
    return _SAFARI_JEV_ADAPTER


def score_safari_lead(
    message: str = "",
    party_size: int | None = None,
    budget_usd: float | None = None,
    travel_month: str | None = None,
    has_phone: bool = False,
    is_repeat: bool = False,
) -> SafariLeadScore:
    """Helper to compute Safari Lead Priority Score for Zuri."""
    return MockSafariJevAdapter.score_safari_lead(
        message=message,
        party_size=party_size,
        budget_usd=budget_usd,
        travel_month=travel_month,
        has_phone=has_phone,
        is_repeat=is_repeat,
    )


async def evaluate_campfire_jev_decision(message: str) -> CampfireJevDecision:
    """Helper to evaluate campfire intent, satisfaction, and rebooking with Jev for Zaabu."""
    adapter = get_safari_jev_adapter()
    return await adapter.evaluate_campfire_decision(message)


async def evaluate_safari_jev_turn(
    message: str,
    *,
    current_step: str = "QUALIFYING",
    party_size: int | None = None,
    budget_usd: float | None = None,
    travel_month: str | None = None,
    has_phone: bool = False,
    has_proposal: bool = False,
    discount_cap_pct: float = 10.0,
) -> SafariJevTurnDecision:
    """Helper to evaluate safari intent, policy envelope, and negotiation routing with Jev."""
    adapter = get_safari_jev_adapter()
    return await adapter.evaluate_safari_turn(
        message,
        current_step=current_step,
        party_size=party_size,
        budget_usd=budget_usd,
        travel_month=travel_month,
        has_phone=has_phone,
        has_proposal=has_proposal,
        discount_cap_pct=discount_cap_pct,
    )


__all__ = [
    "CampfireJevDecision",
    "LiveSafariJevAdapter",
    "MockSafariJevAdapter",
    "SafariJevTurnDecision",
    "SafariLeadScore",
    "evaluate_campfire_jev_decision",
    "evaluate_safari_jev_turn",
    "get_safari_jev_adapter",
    "score_safari_lead",
]
