# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""Decision Classifier abstraction: Jev System One + Gemini Fast fallback.

Jev (TypeSafe AI) is a specialized System One decision model that evaluates
structured questions in a single forward pass (~130ms, $0.042/1M input tokens,
free output tokens, calibrated probabilities, zero text hallucination).

When JEV_API_KEY is unset or unreachable, this module transparently falls back
to Gemini Fast (AGENT_MODEL_FAST) structured generation, or MockDecisionAdapter
in test environments.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured Triage Output Model
# ---------------------------------------------------------------------------


class TriageDecision(BaseModel):
    """The normalized 5-question decision result evaluated in one pass."""

    intent: Literal[
        "room_booking",
        "group_block",
        "conference",
        "airport_shuttle",
        "tour_operator_rate",
        "room_upgrade",
        "complimentary_meal",
        "late_checkout",
        "equipment_waiver",
        "general_faq",
    ] = Field(
        ...,
        description="Core intent classification for routing to the correct sub-agent or human queue.",
    )
    urgency: Literal[
        "immediate_today",
        "this_week",
        "future_planning",
        "window_shopper",
    ] = Field(
        ...,
        description="Urgency tier determining the SLA clock countdown.",
    )
    policy_envelope: Literal[
        "within_ai_envelope",
        "requires_manager",
        "requires_gm",
        "out_of_scope",
    ] = Field(
        ...,
        description="Whether this request can be autonomously closed by the AI or requires human escalation.",
    )
    lead_hotness: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Probability score (0.0 to 1.0) indicating conversion likelihood.",
    )
    auto_reply_safe: bool = Field(
        ...,
        description="True if the concierge can auto-reply without prior human signoff.",
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Calibrated model confidence in the decision.",
    )
    evaluator: str = Field(
        default="mock",
        description="Model or adapter used ('jev_systemone', 'gemini_fast', 'mock').",
    )
    latency_ms: float = Field(
        default=0.0,
        description="Evaluation elapsed time in milliseconds.",
    )
    reasoning_summary: str | None = Field(
        default=None,
        description="Optional brief note on why this decision was reached.",
    )
    extracted_slots: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured entities extracted in sub-150ms: party, dates, room, occasion, perks.",
    )
    changed_slots: list[str] = Field(
        default_factory=list,
        description="Slot keys newly extracted or updated on the current turn.",
    )
    missing_slots: list[str] = Field(
        default_factory=list,
        description="Core booking slots not yet provided by the guest (null).",
    )
    matched_catalog_sku: str | None = Field(
        default=None,
        description="Exact property catalog SKU matched when guest requests an in-stay item or package.",
    )


# ---------------------------------------------------------------------------
# Universal Slot Extraction (Sage2 / Jev Glass-Box Parameter Intelligence)
# ---------------------------------------------------------------------------


_CATALOG_SKU_RULES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "lobster_thermidor",
        "f_and_b",
        "Fresh Lobster Thermidor",
        ("lobster", "thermidor", "shellfish"),
    ),
    (
        "tilapia_fillet",
        "f_and_b",
        "Grilled Lake Victoria Tilapia Fillet & Organic Greens",
        ("tilapia", "fresh fish", "lake fish", "light from the lake", "fish from the lake"),
    ),
    (
        "nile_perch_fillet",
        "f_and_b",
        "Pan-Seared Nile Perch Fillet with Lemon Herb Butter",
        ("nile perch", "perch fillet"),
    ),
    (
        "vegan_buffet_platter",
        "f_and_b",
        "Pure Vegetarian / Vegan Organic Entebbe Mezze & Curry",
        ("vegan", "plant-based", "vegetarian platter", "vegetarian mezze"),
    ),
    (
        "safari_breakfast_box",
        "f_and_b",
        "Sunrise Safari Early Morning Packed Breakfast",
        ("breakfast box", "packed breakfast", "early flight", "5am", "5:00 am", "sunrise breakfast"),
    ),
    (
        "luwombo_local",
        "f_and_b",
        "Local Organic Chicken or Beef Luwombo in Banana Leaf",
        ("luwombo", "ugandan dish", "local delicacy", "traditional stew"),
    ),
    (
        "reserve_wine",
        "f_and_b",
        "Bottle of Robertson Reserve Wine (Shiraz or Sauvignon Blanc)",
        ("reserve wine", "bottle of wine", "red wine", "white wine", "sauvignon"),
    ),
    (
        "baby_cot_setup",
        "housekeeping",
        "Baby Cot, Hypoallergenic Linens & Bottle Warmer Setup",
        ("baby cot", "crib", "toddler", "infant", "baby bed", "place for my baby to sleep"),
    ),
    (
        "iron_steamer_kit",
        "housekeeping",
        "Professional Garment Steamer & Ironing Board Delivery",
        ("steamer", "ironing", "iron", "wrinkled", "press my shirt", "press shirt", "press suit"),
    ),
    (
        "extra_twin_bed",
        "housekeeping",
        "Twin Bed Separation & Extra Feather Pillows Setup",
        ("twin bed", "twin separation", "separate beds", "rollaway", "2 beds"),
    ),
    (
        "bamboo_pillow_set",
        "housekeeping",
        "Hypoallergenic Bamboo Pillow & Memory Foam Set",
        ("bamboo pillow", "feather pillow", "extra pillow", "memory foam"),
    ),
    (
        "late_night_laundry",
        "housekeeping",
        "Express Same-Hour Midnight Dry Cleaning",
        ("midnight laundry", "same-hour laundry", "express laundry", "dry clean"),
    ),
    (
        "eucalyptus_steam",
        "spa",
        "30-Min Eucalyptus Steam Bath & Sauna Session",
        ("eucalyptus", "steam bath", "sauna"),
    ),
    (
        "foot_reflexology",
        "spa",
        "45-Min Jetlag Recovery Foot Reflexology Session",
        ("reflexology", "foot massage", "tired feet"),
    ),
    (
        "swedish_massage",
        "spa",
        "60-Min Full Body Swedish Relaxation Massage",
        ("swedish massage", "relaxation massage", "full body massage", "spa massage"),
    ),
    (
        "ebb_airport_shuttle",
        "transport",
        "VIP Entebbe International Airport (EBB) Chauffeur Transfer",
        ("airport pickup", "airport shuttle", "airport transfer", "ebb pickup", "pick me up at entebbe"),
    ),
    (
        "private_chauffeur_half_day",
        "transport",
        "Half-Day Dedicated Chauffeur & Vehicle",
        ("half-day chauffeur", "private driver", "hire a car", "dedicated car", "city tour"),
    ),
    (
        "celebration_amenity",
        "front_desk",
        "Anniversary / Birthday Lake View Wine & Fresh Flowers Setup",
        ("anniversary flowers", "rose bouquet", "fresh flowers", "birthday cake", "celebration wine"),
    ),
    (
        "ac_maintenance",
        "maintenance",
        "In-Room Climate Control / Smart TV Calibration",
        ("aircon", "air conditioning", "a/c", "ac not", "tv not working", "smart tv", "thermostat"),
    ),
)


def match_service_catalog_sku(message: str) -> dict[str, Any]:
    """Match a free-text guest request to the nearest property service SKU (Pattern D)."""
    msg_lower = (message or "").lower()
    if not msg_lower.strip():
        return {"sku": None, "department": None, "title": None, "confidence": 0.0}

    for sku, dept, title, keywords in _CATALOG_SKU_RULES:
        if any(kw in msg_lower for kw in keywords):
            return {"sku": sku, "department": dept, "title": title, "confidence": 0.94}
    return {"sku": None, "department": None, "title": None, "confidence": 0.0}


def compute_missing_hotel_slots(slots: dict[str, Any], intent: str | None = None) -> list[str]:
    """Identify core booking slots that remain null/unspecified so the concierge asks naturally."""
    if intent in ("general_faq",):
        return []
    if intent == "airport_shuttle":
        required = ("Flight", "Landing ETA")
    else:
        required = ("Arrival", "Party", "Room")
    return [field for field in required if not slots.get(field)]


def _extract_single_message_slots(message: str, intent: str | None = None) -> dict[str, str]:
    """Extract structured parameter slots from a single guest message (<1ms deterministic pass)."""
    msg_lower = (message or "").lower()
    slots: dict[str, str] = {}

    # Occasion / Purpose
    if any(w in msg_lower for w in ["anniversary", "aniversa"]):
        nth = re.search(r"(\d+(?:st|nd|rd|th))\s+anniversa", msg_lower)
        slots["Occasion"] = f"{nth.group(1).title()} Anniversary" if nth else "Anniversary Celebration"
    elif "honeymoon" in msg_lower:
        slots["Occasion"] = "Honeymoon"
    elif any(w in msg_lower for w in ["birthday", "bday"]):
        slots["Occasion"] = "Birthday Celebration"
    elif any(w in msg_lower for w in ["conference", "meeting", "workshop", "delegat", "symposium"]):
        slots["Occasion"] = "Corporate Conference"

    # Room / Suite Preference
    if any(w in msg_lower for w in ["lake view", "lake suite", "victoria suite"]):
        slots["Room"] = "Lake Victoria Suite"
    elif any(w in msg_lower for w in ["suite"]):
        slots["Room"] = "Executive Suite"
    elif any(w in msg_lower for w in ["deluxe", "executive"]):
        slots["Room"] = "Executive Deluxe Room"
    elif any(w in msg_lower for w in ["twin", "2 beds", "separate beds"]):
        slots["Room"] = "Classic Twin Room"
    elif any(w in msg_lower for w in ["standard", "classic", "single"]):
        slots["Room"] = "Classic Room"

    # Party Size
    party_match = re.search(
        r"(?<![\-/])\b(\d+)[ \t]*(?:adults?|guests?|people|persons?|pax|delegates?)\b",
        msg_lower,
    ) or re.search(
        r"\b(?:adults?|guests?|party size)\s*[:\-]\s*(\d+)\b",
        msg_lower,
    )
    if party_match:
        slots["Party"] = f"{party_match.group(1)} Guests"
    elif any(w in msg_lower for w in ["couple", "wife", "husband", "partner", "fianc"]):
        slots["Party"] = "2 Guests (Couple)"
    elif any(w in msg_lower for w in ["family", "kids", "children", "toddler", "infant", "baby"]):
        slots["Party"] = "Family Stay"

    # Travel Window / Dates
    iso_date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", msg_lower)
    day_month_match = re.search(
        r"\b(\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)(?:\s+20\d{2})?)\b",
        msg_lower,
    )
    month_match = re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b",
        msg_lower,
    )
    if iso_date_match:
        slots["Arrival"] = iso_date_match.group(1)
    elif day_month_match:
        slots["Arrival"] = day_month_match.group(1).title()
    elif any(w in msg_lower for w in ["today", "tonight", "arriving now", "urgent"]):
        slots["Arrival"] = "Today (Express)"
    elif "tomorrow" in msg_lower:
        slots["Arrival"] = "Tomorrow (Express Arrival)"
    elif any(w in msg_lower for w in ["next friday", "this weekend", "weekend"]):
        slots["Arrival"] = "Next Friday" if "next friday" in msg_lower else "This Weekend"
    elif month_match:
        slots["Arrival"] = month_match.group(1).title() + " 2026"

    # Airport Transfer / Perks
    if any(w in msg_lower for w in ["shuttle", "airport", "pickup", "transfer", "ebb", "chauffeur"]):
        slots["Transfer"] = "Complimentary EBB Chauffeur"
    if any(w in msg_lower for w in ["late checkout", "late check-out", "extend check"]):
        slots["Perk"] = "Late Checkout Privileged"

    # Flight Number & Airline Detection
    airline_map = {
        "qr": "Qatar Airways",
        "ek": "Emirates",
        "kq": "Kenya Airways",
        "et": "Ethiopian Airlines",
        "kl": "KLM Royal Dutch Airlines",
        "sn": "Brussels Airlines",
        "wb": "RwandAir",
        "ur": "Uganda Airlines",
        "tk": "Turkish Airlines",
        "fz": "Flydubai",
    }
    flight_match = re.search(r"\b(qr|ek|kq|et|kl|sn|wb|ur|tk|fz)\s*(\d{3,4})\b", msg_lower)
    if flight_match:
        carrier = flight_match.group(1).upper()
        num = flight_match.group(2)
        al_name = airline_map.get(carrier.lower(), "Airline")
        slots["Flight"] = f"{carrier} {num} ({al_name})"
    elif re.search(r"\bflight\s*(?:no\.?|number|#)?\s*([a-z0-9]{3,7})\b", msg_lower):
        gen_fl = re.search(r"\bflight\s*(?:no\.?|number|#)?\s*([a-z0-9]{3,7})\b", msg_lower)
        if gen_fl and gen_fl.group(1).lower() not in ("radar", "status", "mode", "time", "pass", "arrival"):
            slots["Flight"] = f"Flight {gen_fl.group(1).upper()}"

    # Landing ETA / Arrival Time
    eta_match = re.search(r"\b(?:landing|arriving|touchdown|eta|arrival|landing\s+time)\s*(?:at\s*)?(\d{1,2}(?::\d{2})?\s*(?:am|pm|eat)?)\b", msg_lower)
    if eta_match:
        slots["Landing ETA"] = f"{eta_match.group(1).upper()} (EBB)"

    # Dietary Requirements & Allergies
    diets = []
    if "vegan" in msg_lower or "plant-based" in msg_lower:
        diets.append("Vegan")
    if "vegetarian" in msg_lower or "veggie" in msg_lower:
        diets.append("Vegetarian")
    if "halal" in msg_lower:
        diets.append("Halal")
    if "kosher" in msg_lower:
        diets.append("Kosher")
    if "gluten" in msg_lower or "celiac" in msg_lower:
        diets.append("Gluten-Free")
    if any(w in msg_lower for w in ["nut allergy", "peanut", "allergic to nuts"]):
        diets.append("Nut Allergy")
    if diets:
        slots["Dietary"] = " & ".join(diets) + " Menu"

    # In-Room Comfort & Housekeeping (includes natural-language synonyms)
    comforts = []
    if any(w in msg_lower for w in ["baby cot", "crib", "baby bed", "toddler", "infant"]):
        comforts.append("Baby Cot")
    if any(w in msg_lower for w in ["steamer", "ironing", "iron", "wrinkled", "press my shirt", "press suit"]):
        comforts.append("Garment Steamer")
    if any(w in msg_lower for w in ["twin bed", "2 beds", "separate bed"]):
        comforts.append("Twin Separation")
    if any(w in msg_lower for w in ["feather pillow", "bamboo pillow", "extra pillow"]):
        comforts.append("Hypoallergenic Pillows")
    if any(w in msg_lower for w in ["laundry", "dry clean"]):
        comforts.append("Express Valet Laundry")
    if comforts:
        slots["Room Comfort"] = " & ".join(comforts)

    # Culinary & Dining Orders (includes natural-language synonyms)
    if any(w in msg_lower for w in ["tilapia", "fresh tilapia", "fresh fish", "lake fish", "light from the lake"]):
        slots["Dining"] = "Whole Grilled Tilapia & Greens"
    elif any(w in msg_lower for w in ["nile perch", "perch"]):
        slots["Dining"] = "Pan-Seared Nile Perch Fillet"
    elif any(w in msg_lower for w in ["luwombo"]):
        slots["Dining"] = "Traditional Luwombo in Banana Leaf"
    elif any(w in msg_lower for w in ["wine", "champagne", "prosecco"]):
        slots["Dining"] = "Robertson Reserve Wine Service"
    elif any(w in msg_lower for w in ["breakfast box", "safari breakfast", "packed breakfast", "early flight"]):
        slots["Dining"] = "Packed Safari Early Breakfast Box"

    # Wellness & Spa Services
    if any(w in msg_lower for w in ["massage", "swedish"]):
        slots["Wellness"] = "60-Min Swedish Relaxation Massage"
    elif any(w in msg_lower for w in ["steam", "sauna", "eucalyptus"]):
        slots["Wellness"] = "Eucalyptus Herbal Steam Session"
    elif any(w in msg_lower for w in ["reflexology", "foot massage"]):
        slots["Wellness"] = "Jetlag Recovery Foot Reflexology"

    # Payment Rail & Currency Preference
    if any(w in msg_lower for w in ["mtn momo", "mtn", "momo"]):
        slots["Payment"] = "MTN Mobile Money (*165*3#)"
    elif any(w in msg_lower for w in ["airtel money", "airtel"]):
        slots["Payment"] = "Airtel Money (*185*9#)"
    elif any(w in msg_lower for w in ["bank wire", "eft", "bank transfer"]):
        slots["Payment"] = "Bank Wire Direct (EFT)"
    elif any(w in msg_lower for w in ["cash"]):
        slots["Payment"] = "Cash at Front Desk"
    if any(w in msg_lower for w in ["ugx", "shillings", "uganda shilling"]):
        slots["Currency"] = "UGX (Local Settlement)"
    elif any(w in msg_lower for w in ["usd", "dollars"]):
        slots["Currency"] = "USD (United States Dollar)"

    # Custom / Bespoke Guest Wishes
    if any(w in msg_lower for w in ["boardroom", "meeting room pass"]):
        slots["Custom Need"] = "Executive Boardroom 2h Pass"
    elif any(w in msg_lower for w in ["flower", "bouquet", "roses"]):
        slots["Custom Need"] = "Fresh Rose Bouquet & Celebration Setup"
    elif any(w in msg_lower for w in ["quiet", "top floor", "high floor", "away from elevator"]):
        slots["Custom Need"] = "Quiet Top-Floor Unit"
    elif any(w in msg_lower for w in ["lake view balcony", "lake balcony", "terrace view"]):
        slots["Custom Need"] = "Panoramic Lake Victoria Balcony"
    elif any(w in msg_lower for w in ["early checkin", "early check-in"]):
        slots["Custom Need"] = "Priority Early Check-In"

    # Concession / Discount
    pct_match = re.search(r"(\d+)\s*%", msg_lower)
    if pct_match:
        slots["Concession"] = f"{pct_match.group(1)}% Rate Requested"
    elif any(w in msg_lower for w in ["discount", "cheaper", "lower rate", "best rate", "promo"]):
        slots["Concession"] = "Special Rate Requested"

    return slots


def _merge_slots(accumulated: dict[str, str], incoming: dict[str, str]) -> None:
    """Merge incoming slots into accumulated multi-turn slots without losing specific values."""
    for key, val in incoming.items():
        if not val:
            continue
        if key == "Party" and val == "Family Stay" and accumulated.get("Party"):
            if "Family" not in accumulated["Party"]:
                accumulated["Party"] = f"{accumulated['Party']} (Family)"
            continue
        accumulated[key] = val


def extract_decision_slots(
    message: str,
    intent: str | None = None,
    *,
    history: list[dict[str, Any]] | None = None,
    prior_slots: dict[str, str] | None = None,
) -> dict[str, str]:
    """Universal sub-150ms cumulative slot extractor (Pattern B: multi-turn accumulation)."""
    accumulated: dict[str, str] = {}
    if prior_slots:
        _merge_slots(accumulated, {k: str(v) for k, v in prior_slots.items() if v})

    if history:
        for item in history:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role", "user")).lower()
            if role in ("user", "client", "guest"):
                content = str(item.get("content") or item.get("text") or "")
                if content.strip():
                    _merge_slots(accumulated, _extract_single_message_slots(content, intent))

    _merge_slots(accumulated, _extract_single_message_slots(message, intent))
    return accumulated


# ---------------------------------------------------------------------------
# DecisionClassifier Protocol
# ---------------------------------------------------------------------------


class DecisionClassifier(Protocol):
    """Protocol for fast System One decision triage."""

    async def classify(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> TriageDecision:
        """Evaluate a guest message against the 5 operational questions."""
        ...


# ---------------------------------------------------------------------------
# 1. Sage2 (Levanto AI Streaming Decision & Extraction) Adapter
# ---------------------------------------------------------------------------


def _build_cumulative_context_text(message: str, context: dict[str, Any] | None = None) -> str:
    """Format conversation history + policy context + latest message for Sage 2 evaluation."""
    ctx = context or {}
    parts: list[str] = []
    if ctx.get("property_name") or ctx.get("written_policy") or ctx.get("max_ai_discount_pct") is not None:
        max_disc = ctx.get("max_ai_discount_pct", 5)
        policy_line = ctx.get("written_policy") or (
            f"Property Policy: Autonomous AI confirmation is allowed for published rates, "
            f"airport shuttle pickups, standard late checkout up to 13:00, and discounts <= {max_disc}%. "
            f"Discounts between 6% and 12%, room upgrades, or complimentary meals require Tier 1 Manager review. "
            f"Group blocks (5+ rooms), conference halls, or discounts > 12% require Tier 2 GM sign-off."
        )
        parts.append(str(policy_line))
    history = ctx.get("history")
    if isinstance(history, list) and history:
        transcript_lines = []
        for turn in history[-8:]:
            if isinstance(turn, dict):
                role = str(turn.get("role", "guest")).title()
                txt = str(turn.get("content") or turn.get("text") or "").strip()
                if txt:
                    transcript_lines.append(f"{role}: {txt}")
        if transcript_lines:
            parts.append("Conversation so far:\n" + "\n".join(transcript_lines))
    meta = {k: v for k, v in ctx.items() if k not in ("history", "written_policy", "prior_slots")}
    if meta:
        parts.append(f"Context metadata: {meta}")
    parts.append(f"Latest Guest message: {message}")
    return "\n\n".join(parts)


class Sage2DecisionAdapter:
    """Production adapter for Levanto AI Sage 2 (https://sage.levanto.ai).

    Runs batch classification (`POST /decide/batch`) and typed extraction (`POST /v1/extract`)
    concurrently, embeds written property policy rules directly into each decision call,
    and escalates uncertain/null `auto_reply_safe` verdicts (< 0.90 probability) to human staff.
    """

    DEFAULT_BASE_URL = "https://sage.levanto.ai"

    def __init__(
        self,
        api_key: str,
        api_url: str = DEFAULT_BASE_URL,
        fallback_api_keys: list[str] | None = None,
        jev_api_key: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.api_url = (api_url or self.DEFAULT_BASE_URL).rstrip("/")
        self.fallback_api_keys = [
            k.strip()
            for k in (fallback_api_keys or [])
            if isinstance(k, str) and k.strip() and k.strip() != api_key
        ]
        self.jev_api_key = (jev_api_key or "").strip() or None

    async def _execute_with_key(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        ctx_str: str,
        batch_payload: dict[str, Any],
        extract_payload: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute one Sage2 batch/extract request pair with the supplied bearer key."""
        hdrs = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if self.api_url.endswith(("/v1/decide", "/decide")):
            legacy_payload = {
                "model": "levanto-sage-2",
                "text": ctx_str,
                "questions": batch_payload["requests"][0]["questions"],
            }
            resp = await client.post(self.api_url, json=legacy_payload, headers=hdrs)
            resp.raise_for_status()
            return resp.json(), {}
        base = self.api_url
        b_task = client.post(f"{base}/decide/batch", json=batch_payload, headers=hdrs)
        e_task = client.post(f"{base}/v1/extract", json=extract_payload, headers=hdrs)
        b_resp, e_resp = await asyncio.gather(b_task, e_task, return_exceptions=True)
        if isinstance(b_resp, Exception):
            raise b_resp
        b_resp.raise_for_status()
        batch_data = b_resp.json()
        extract_data = (
            e_resp.json()
            if not isinstance(e_resp, Exception) and e_resp.status_code == 200
            else {}
        )
        return batch_data, extract_data

    async def classify(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> TriageDecision:
        t0 = time.perf_counter()
        ctx = context or {}
        ctx_str = _build_cumulative_context_text(message, ctx)
        history = ctx.get("history") if isinstance(ctx.get("history"), list) else None
        prior_slots = ctx.get("prior_slots") if isinstance(ctx.get("prior_slots"), dict) else None
        max_disc = ctx.get("max_ai_discount_pct", 5)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        batch_payload = {
            "requests": [
                {
                    "content": ctx_str,
                    "questions": [
                        {
                            "id": "intent",
                            "kind": "choice",
                            "instructions": "What is the primary operational category of this hotel inquiry?",
                            "options": [
                                {"option": "room_booking", "description": "Individual room inquiry, availability, or stay dates"},
                                {"option": "group_block", "description": "Multiple rooms (5+) or corporate/NGO delegation"},
                                {"option": "conference", "description": "Conference hall, boardroom, or MICE event"},
                                {"option": "airport_shuttle", "description": "Airport pickup, drop-off, or flight transfer only"},
                                {"option": "tour_operator_rate", "description": "B2B agency or tour operator contract rate"},
                                {"option": "room_upgrade", "description": "Request to upgrade room category or suite"},
                                {"option": "complimentary_meal", "description": "Request for free/complimentary dinner, breakfast, or catering"},
                                {"option": "late_checkout", "description": "Request to extend checkout time"},
                                {"option": "equipment_waiver", "description": "Request to waive AV, projector, or venue fee"},
                                {"option": "general_faq", "description": "General hotel question on amenities, WiFi, dining, or policy"},
                            ],
                        },
                        {
                            "id": "urgency",
                            "kind": "choice",
                            "instructions": "What is the time urgency of this travel inquiry?",
                            "options": [
                                {"option": "immediate_today", "description": "Checking in today, already landed, or urgent same-day need"},
                                {"option": "this_week", "description": "Arriving within the next 7 days"},
                                {"option": "future_planning", "description": "Specific future dates weeks or months ahead"},
                                {"option": "window_shopper", "description": "Exploratory browsing without travel dates"},
                            ],
                        },
                        {
                            "id": "policy_envelope",
                            "kind": "choice",
                            "instructions": (
                                f"Apply the property policy: discounts <= {max_disc}% and standard rates are within_ai_envelope; "
                                f"discounts 6-12% or upgrades/meals require_manager; groups 5+ rooms or discounts >12% require_gm."
                            ),
                            "options": [
                                {"option": "within_ai_envelope", "description": f"Published rates, airport shuttle, or <= {max_disc}% discount"},
                                {"option": "requires_manager", "description": "6-12% discount, suite upgrade, complimentary meal, or late checkout past 14:00"},
                                {"option": "requires_gm", "description": "Group block (5+ rooms), MICE conference, or >12% discount"},
                                {"option": "out_of_scope", "description": "Full hotel buyout or >20% concession"},
                            ],
                        },
                        {
                            "id": "auto_reply_safe",
                            "kind": "yesno",
                            "instructions": "Does the written policy allow AI confirmation without human manager approval?",
                        },
                        {
                            "id": "lead_hotness",
                            "kind": "scale",
                            "instructions": "Score conversion readiness from 0 (idle browsing) to 4 (ready to book/pay now).",
                            "levels": [
                                {"level": 0, "description": "Idle browsing, no dates or commitment"},
                                {"level": 1, "description": "Early exploratory question"},
                                {"level": 2, "description": "Clear interest with partial trip details"},
                                {"level": 3, "description": "Strong booking intent with dates and party"},
                                {"level": 4, "description": "Immediate booking, delegation, or payment ready"},
                            ],
                        },
                    ],
                }
            ]
        }

        extract_payload = {
            "content": ctx_str,
            "extract": {
                "party_size": {"type": "number", "definition": "total number of guests or travelers"},
                "arrival_date": {"type": "date", "definition": "check-in or arrival date"},
                "room_preference": "preferred room category or suite name",
                "occasion": "special occasion such as anniversary, honeymoon, birthday, or conference",
                "flight_number": "airline flight number such as QR1383 or EK729",
                "dietary": "dietary restrictions such as vegetarian, vegan, halal, or allergies",
                "discount_requested": "any discount percentage or complimentary perk requested",
            },
        }

        candidate_keys = [self.api_key, *self.fallback_api_keys]
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                batch_data: dict[str, Any] = {}
                extract_data: dict[str, Any] = {}
                for idx, key in enumerate(candidate_keys):
                    try:
                        batch_data, extract_data = await self._execute_with_key(
                            client, key, ctx_str, batch_payload, extract_payload
                        )
                        break
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code in (401, 403) and idx < len(candidate_keys) - 1:
                            logger.warning(
                                "Levanto Sage2 key #%d returned HTTP %s; retrying alternate configured key",
                                idx + 1,
                                exc.response.status_code,
                            )
                            continue
                        raise

            answers_map = self._parse_decide_answers(batch_data)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            intent_ans = self._extract_choice(answers_map.get("intent"), default="room_booking")
            urgency_ans = self._extract_choice(answers_map.get("urgency"), default="this_week")
            policy_ans = self._extract_choice(answers_map.get("policy_envelope"), default="within_ai_envelope")

            safe_obj = answers_map.get("auto_reply_safe", {})
            safe_res = safe_obj.get("result") if isinstance(safe_obj.get("result"), dict) else safe_obj
            safe_ans = safe_res.get("answer") or safe_res.get("choice")
            safe_prob = float(safe_res.get("probability", safe_res.get("confidence", 0.0)) or 0.0)
            # Null-safety & confidence bar (video Pattern C: null or <0.90 escalates to human)
            safe_val = str(safe_ans).lower() == "yes" and (safe_prob == 0.0 or safe_prob >= 0.90)

            conf_val = float(
                (answers_map.get("intent", {}).get("result") or answers_map.get("intent", {})).get("probability")
                or answers_map.get("intent", {}).get("confidence")
                or 0.96
            )

            scale_obj = answers_map.get("lead_hotness", {})
            scale_res = scale_obj.get("result") if isinstance(scale_obj.get("result"), dict) else scale_obj
            raw_scale = scale_res.get("score")
            if raw_scale is not None:
                lead_hotness = round(max(0.0, min(1.0, float(raw_scale) / 4.0)), 2)
            elif urgency_ans == "immediate_today":
                lead_hotness = 0.95
            elif urgency_ans == "window_shopper":
                lead_hotness = 0.40
            else:
                lead_hotness = 0.85

            slots = extract_decision_slots(message, intent_ans, history=history, prior_slots=prior_slots)
            ext_vals = extract_data.get("values") if isinstance(extract_data, dict) else None
            if isinstance(ext_vals, dict):
                if ext_vals.get("party_size"):
                    slots["Party"] = f"{int(ext_vals['party_size'])} Guests"
                if ext_vals.get("arrival_date"):
                    slots["Arrival"] = str(ext_vals["arrival_date"])
                if ext_vals.get("room_preference"):
                    slots["Room"] = str(ext_vals["room_preference"])
                if ext_vals.get("occasion"):
                    slots["Occasion"] = str(ext_vals["occasion"])
                if ext_vals.get("flight_number"):
                    slots["Flight"] = str(ext_vals["flight_number"]).upper()
                if ext_vals.get("dietary"):
                    slots["Dietary"] = str(ext_vals["dietary"])
                if ext_vals.get("discount_requested"):
                    slots["Concession"] = str(ext_vals["discount_requested"])

            prior_keys_vals = dict(prior_slots or {})
            changed = [k for k, v in slots.items() if prior_keys_vals.get(k) != v]
            missing = compute_missing_hotel_slots(slots, intent_ans)
            sku_match = match_service_catalog_sku(message)

            return TriageDecision(
                intent=intent_ans,
                urgency=urgency_ans,
                policy_envelope=policy_ans,
                lead_hotness=lead_hotness,
                auto_reply_safe=safe_val,
                confidence=conf_val,
                evaluator="sage2_levanto",
                latency_ms=elapsed_ms,
                reasoning_summary=f"Levanto Sage2 evaluated in {elapsed_ms:.1f}ms (confidence={conf_val:.2f})",
                extracted_slots=slots,
                changed_slots=changed,
                missing_slots=missing,
                matched_catalog_sku=sku_match.get("sku"),
            )
        except Exception as e:
            logger.warning("Levanto Sage2 call failed (%s); falling back to Jev/Gemini Fast", e)
            jev_key = self.jev_api_key or os.getenv("JEV_API_KEY")
            if not jev_key:
                try:
                    from app.settings import get_settings

                    jev_key = getattr(get_settings(), "JEV_API_KEY", None)
                except Exception:
                    pass
            fallback = JevDecisionAdapter(api_key=jev_key) if jev_key else GeminiFastDecisionAdapter()
            return await fallback.classify(message, context)

    @staticmethod
    def _parse_decide_answers(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Normalize `/decide/batch` (`results[0].answers`) or legacy `answers` list/dict."""
        results = data.get("results")
        if isinstance(results, list) and results:
            first_answers = results[0].get("answers", []) if isinstance(results[0], dict) else []
            out: dict[str, dict[str, Any]] = {}
            for item in first_answers:
                if isinstance(item, dict) and item.get("ok", True):
                    res_obj = item.get("result") if isinstance(item.get("result"), dict) else item
                    qid = res_obj.get("id") or item.get("id")
                    if qid:
                        out[str(qid)] = res_obj
            if out:
                return out
        answers = data.get("answers", {})
        if isinstance(answers, list):
            return {str(item.get("id")): item for item in answers if isinstance(item, dict) and item.get("id")}
        return answers if isinstance(answers, dict) else {}

    @staticmethod
    def _extract_choice(item: dict[str, Any] | None, *, default: str) -> str:
        if not isinstance(item, dict):
            return default
        res = item.get("result") if isinstance(item.get("result"), dict) else item
        return str(res.get("chosen") or res.get("answer") or res.get("choice") or default)


# ---------------------------------------------------------------------------
# 2. Jev (TypeSafe AI System One) Adapter
# ---------------------------------------------------------------------------


class JevDecisionAdapter:
    """Production adapter for TypeSafe AI Jev (System One).

    Calls POST https://api.typesafe.ai/v1/systemone with batch questions.
    Typical latency: 120-150ms.
    """

    def __init__(self, api_key: str, api_url: str = "https://api.typesafe.ai/v1/systemone") -> None:
        self.api_key = api_key
        self.api_url = api_url

    async def classify(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> TriageDecision:
        t0 = time.perf_counter()
        ctx_str = f"Context: {context or {}}\nGuest message: {message}"

        payload = {
            "model": "jev-latest",
            "state": ctx_str,
            "questions": {
                "intent": {
                    "type": "choice",
                    "instructions": "What is the primary operational category of this hotel inquiry?",
                    "criteria": {
                        "room_booking": "Standard individual room reservation or stay dates",
                        "group_block": "Group booking with multiple rooms (5+ rooms or delegation)",
                        "conference": "Conference hall, meeting space, board room, or event",
                        "airport_shuttle": "Airport pickup, transfer, or transportation only",
                        "tour_operator_rate": "B2B contract rate for travel agency or tour operator",
                        "general_faq": "General hotel information, pool, wifi, amenities, policies",
                    },
                },
                "urgency": {
                    "type": "choice",
                    "instructions": "What is the time urgency of this travel inquiry?",
                    "criteria": {
                        "immediate_today": "Check-in today or immediate urgent assistance needed",
                        "this_week": "Travel dates within the next 7 days",
                        "future_planning": "Travel dates weeks or months in the future",
                        "window_shopper": "Vague or exploratory questions with no dates",
                    },
                },
                "policy_envelope": {
                    "type": "choice",
                    "instructions": "What level of authority is needed to approve this guest request?",
                    "criteria": {
                        "within_ai_envelope": "Standard published rates or minor discount <= 5%",
                        "requires_manager": "Discount between 6% and 12%, or minor value-add/upgrade",
                        "requires_gm": "Group booking, discount between 13% and 20%, or major concessions",
                        "out_of_scope": "Buyout of the hotel or concession exceeding 20%",
                    },
                },
                "auto_reply_safe": {
                    "type": "noul",
                    "instructions": "Is this inquiry safe for the AI to autonomously confirm and close without human manager approval?",
                },
            },
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            answers = data.get("answers", {})
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            intent_ans = answers.get("intent", {}).get("choice", "room_booking")
            urgency_ans = answers.get("urgency", {}).get("choice", "this_week")
            policy_ans = answers.get("policy_envelope", {}).get("choice", "within_ai_envelope")
            safe_noul = float(answers.get("auto_reply_safe", {}).get("noul", 0.8))
            safe_val = safe_noul >= 0.5
            conf_val = float(answers.get("intent", {}).get("confidence", 0.95))

            lead_hotness = 0.85
            if urgency_ans == "immediate_today":
                lead_hotness = 0.95
            elif urgency_ans == "window_shopper":
                lead_hotness = 0.40

            slots = extract_decision_slots(message, intent_ans)

            return TriageDecision(
                intent=intent_ans,
                urgency=urgency_ans,
                policy_envelope=policy_ans,
                lead_hotness=lead_hotness,
                auto_reply_safe=safe_val,
                confidence=conf_val,
                evaluator="jev_systemone",
                latency_ms=elapsed_ms,
                reasoning_summary=f"Jev System One (jev-latest) evaluated in {elapsed_ms:.1f}ms (confidence={conf_val:.2f}, safe_noul={safe_noul:.2f})",
                extracted_slots=slots,
            )
        except Exception as e:
            logger.warning("Jev System One call failed (%s); falling back to Gemini Fast", e)
            fallback = GeminiFastDecisionAdapter()
            return await fallback.classify(message, context)


# ---------------------------------------------------------------------------
# 2. Gemini Fast (Vertex AI Structured Output) Adapter
# ---------------------------------------------------------------------------


class GeminiFastDecisionAdapter:
    """Fallback classifier using Gemini Fast with structured JSON schema."""

    async def classify(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> TriageDecision:
        t0 = time.perf_counter()
        # Fall back to Mock if no Google credentials configured
        if not os.getenv("GOOGLE_CLOUD_PROJECT") and not os.getenv("GEMINI_API_KEY"):
            mock = MockDecisionAdapter()
            return await mock.classify(message, context)

        try:
            # Import Google GenAI client if available
            from google import genai
            from google.genai import types

            from app.agent_models import get_effective_fast_model_id

            client = genai.Client()
            model_id = get_effective_fast_model_id()

            prompt = (
                f"You are the high-speed intake classifier for KHotels Entebbe.\n"
                f"Context: {context or {}}\n"
                f"Guest Message: {message}\n\n"
                f"Evaluate the 5 operational dimensions strictly and return JSON matching the schema.\n"
                f"Extract all parameters mentioned (Flight, Landing ETA, Dietary, Room, Occasion, Party, Dates, Comfort, Dining, Payment, Custom Needs) into extracted_slots."
            )

            response = await client.aio.models.generate_content(
                model=model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=TriageDecision,
                    temperature=0.0,
                ),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            result = TriageDecision.model_validate_json(response.text)
            result.evaluator = "gemini_fast"
            result.latency_ms = elapsed_ms
            base_slots = extract_decision_slots(message, result.intent)
            result.extracted_slots = {**base_slots, **(result.extracted_slots or {})}
            return result
        except Exception as err:
            logger.warning("Gemini Fast classification failed (%s); falling back to Mock", err)
            mock = MockDecisionAdapter()
            return await mock.classify(message, context)


# ---------------------------------------------------------------------------
# 3. Mock Decision Adapter (Deterministic keywords for tests & offline dev)
# ---------------------------------------------------------------------------


class MockDecisionAdapter:
    """Fast, deterministic decision engine for testing and local development."""

    async def classify(
        self,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> TriageDecision:
        t0 = time.perf_counter()
        msg_lower = message.lower()

        # 1. Intent Detection
        if any(w in msg_lower for w in ["upgrade", "suite upgrade", "executive suite"]):
            intent = "room_upgrade"
        elif any(w in msg_lower for w in ["meal", "buffet", "dinner", "free breakfast", "catering"]):
            intent = "complimentary_meal"
        elif any(w in msg_lower for w in ["late checkout", "late check out", "checkout extension"]):
            intent = "late_checkout"
        elif any(w in msg_lower for w in ["projector", "equipment", "av waiver", "sound system", "audio"]):
            intent = "equipment_waiver"
        elif any(w in msg_lower for w in ["conference", "meeting room", "hall", "event space"]):
            intent = "conference"
        elif any(w in msg_lower for w in ["group", "delegation", "rooms for", "10 rooms", "12 rooms", "14 rooms"]):
            intent = "group_block"
        elif any(w in msg_lower for w in ["shuttle", "airport", "pickup", "dropoff", "transfer"]):
            intent = "airport_shuttle"
        elif any(w in msg_lower for w in ["tour operator", "contract rate", "b2b", "agency rate", "agent rate"]):
            intent = "tour_operator_rate"
        elif any(w in msg_lower for w in ["wifi", "pool", "gym", "restaurant", "breakfast time", "spa"]):
            intent = "general_faq"
        else:
            intent = "room_booking"

        # 2. Urgency Detection
        if any(w in msg_lower for w in ["today", "tonight", "immediate", "arriving now", "urgent"]):
            urgency = "immediate_today"
        elif any(w in msg_lower for w in ["tomorrow", "this weekend", "in 2 days", "friday"]):
            urgency = "this_week"
        elif any(w in msg_lower for w in ["just wondering", "thinking about", "next year", "someday"]):
            urgency = "window_shopper"
        else:
            urgency = "future_planning"

        # 3. Policy Envelope & Authority Thresholds
        # Search for discount percentage requests
        pct_match = re.search(r"(\d+)\s*%", msg_lower)
        discount_pct = int(pct_match.group(1)) if pct_match else 0

        if intent in ["group_block", "conference"] or discount_pct > 12:
            policy_envelope = "requires_gm"  # Mr Kash (Tier 2)
            auto_reply_safe = False
        elif intent in ["room_upgrade", "complimentary_meal", "equipment_waiver"] or discount_pct > 5:
            policy_envelope = "requires_manager"  # Reservations Manager Joram (Tier 1)
            auto_reply_safe = False
        elif intent == "late_checkout":
            if any(w in msg_lower for w in ["15:00", "16:00", "4 hour", "afternoon"]):
                policy_envelope = "requires_manager"
                auto_reply_safe = False
            else:
                policy_envelope = "within_ai_envelope"
                auto_reply_safe = True
        elif any(w in msg_lower for w in ["complimentary", "free upgrade", "credit"]):
            policy_envelope = "requires_manager"
            auto_reply_safe = False
        else:
            policy_envelope = "within_ai_envelope"  # Tier 0 (AI autonomous)
            auto_reply_safe = True

        # 4. Lead Hotness
        hotness = 0.85
        if urgency == "immediate_today":
            hotness = 0.95
        elif urgency == "window_shopper":
            hotness = 0.40
        if policy_envelope == "requires_gm":
            hotness = 0.90  # Large groups are high value

        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # 5. Extract Structured Slots cumulatively across conversation history
        ctx = context or {}
        history = ctx.get("history") if isinstance(ctx.get("history"), list) else None
        prior_slots = ctx.get("prior_slots") if isinstance(ctx.get("prior_slots"), dict) else None
        slots = extract_decision_slots(message, intent, history=history, prior_slots=prior_slots)
        prior_map = dict(prior_slots or {})
        if history:
            prior_map.update(extract_decision_slots("", intent, history=history))
        changed = [k for k, v in slots.items() if prior_map.get(k) != v]
        missing = compute_missing_hotel_slots(slots, intent)
        sku_match = match_service_catalog_sku(message)

        return TriageDecision(
            intent=intent,
            urgency=urgency,
            policy_envelope=policy_envelope,
            lead_hotness=hotness,
            auto_reply_safe=auto_reply_safe,
            confidence=0.95,
            evaluator="mock",
            latency_ms=elapsed_ms,
            reasoning_summary=f"Deterministic rule matched: intent={intent}, discount={discount_pct}%, envelope={policy_envelope}",
            extracted_slots=slots,
            changed_slots=changed,
            missing_slots=missing,
            matched_catalog_sku=sku_match.get("sku"),
        )


# ---------------------------------------------------------------------------
# 4. Pattern E: Sage2 Image Decision Verification (Sightings & Receipts)
# ---------------------------------------------------------------------------


class Sage2ImageDecisionResult(BaseModel):
    """Structured image classification, verification, and quality score (Pattern E)."""

    purpose: Literal["safari_sighting", "payment_receipt", "guest_id"] = "safari_sighting"
    verified: bool = Field(default=True, description="True if image matches the expected document or safe sighting.")
    verified_confidence: float = Field(default=0.92, ge=0.0, le=1.0)
    category: str = Field(default="wildlife_sighting", description="Classified category, species, or document type.")
    quality_score: float = Field(default=0.80, ge=0.0, le=1.0, description="Normalized 0..1 visual quality / memoir score.")
    memoir_cover_candidate: bool = Field(default=False, description="True if visually compelling enough for Memoir cover.")
    needs_human_review: bool = Field(default=False, description="True if verification returned null or low confidence.")
    evaluator: str = Field(default="mock_image_sage2")
    latency_ms: float = Field(default=0.0)


def _normalize_image_media_uri(image_data: str | bytes, mime_type: str = "image/jpeg") -> str:
    if isinstance(image_data, bytes):
        b64 = base64.b64encode(image_data).decode("ascii")
        return f"data:{mime_type};base64,{b64}"
    raw = (image_data or "").strip()
    if raw.startswith("data:image/"):
        return raw
    return f"data:{mime_type};base64,{raw}"


def _mock_image_decision(
    *,
    purpose: Literal["safari_sighting", "payment_receipt", "guest_id"],
    context_text: str,
    elapsed_ms: float,
) -> Sage2ImageDecisionResult:
    lower = (context_text or "").lower()
    if purpose == "payment_receipt":
        is_receipt = any(w in lower for w in ("receipt", "transfer", "wire", "stanbic", "absa", "momo", "paid", "utr", "reference", "slip"))
        verified = is_receipt or not lower.strip()
        return Sage2ImageDecisionResult(
            purpose=purpose,
            verified=verified,
            verified_confidence=0.91 if is_receipt else 0.72,
            category="bank_wire_receipt" if is_receipt else "unverified_upload",
            quality_score=0.85 if is_receipt else 0.50,
            memoir_cover_candidate=False,
            needs_human_review=not is_receipt,
            evaluator="mock_image_sage2",
            latency_ms=elapsed_ms,
        )
    if purpose == "guest_id":
        is_id = any(w in lower for w in ("passport", "id", "national id", "visa", "permit", "border"))
        verified = is_id or not lower.strip()
        return Sage2ImageDecisionResult(
            purpose=purpose,
            verified=verified,
            verified_confidence=0.92 if is_id else 0.74,
            category="travel_passport_or_id" if is_id else "unverified_document",
            quality_score=0.82 if is_id else 0.50,
            memoir_cover_candidate=False,
            needs_human_review=not is_id,
            evaluator="mock_image_sage2",
            latency_ms=elapsed_ms,
        )

    # safari_sighting
    species_map = (
        ("mountain_gorilla", ("gorilla", "silverback", "bwindi")),
        ("african_lion", ("lion", "pride", "ishasha")),
        ("leopard", ("leopard",)),
        ("african_elephant", ("elephant", "herd")),
        ("chimpanzee", ("chimp", "kibale")),
        ("landscape_vista", ("sunset", "sunrise", "crater", "balloon", "lake")),
    )
    category = "wildlife_sighting"
    for cat, kws in species_map:
        if any(k in lower for k in kws):
            category = cat
            break
    quality = 0.92 if category != "wildlife_sighting" else 0.80
    return Sage2ImageDecisionResult(
        purpose=purpose,
        verified=True,
        verified_confidence=0.94,
        category=category,
        quality_score=quality,
        memoir_cover_candidate=quality >= 0.85,
        needs_human_review=False,
        evaluator="mock_image_sage2",
        latency_ms=elapsed_ms,
    )


async def evaluate_image_decision(
    image_data: str | bytes,
    *,
    context_text: str = "",
    purpose: Literal["safari_sighting", "payment_receipt", "guest_id"] = "safari_sighting",
    mime_type: str = "image/jpeg",
    api_key: str | None = None,
    local_vision_endpoint: str | None = None,
    local_vision_api_key: str | None = None,
    local_vision_model_id: str | None = None,
) -> Sage2ImageDecisionResult:
    """Verify and score an uploaded photo/receipt/ID via local QVAC VisionPsy2 edge sidecar or Sage 2."""
    t0 = time.perf_counter()

    eff_edge_endpoint = (local_vision_endpoint or os.getenv("LOCAL_VISION_ENDPOINT") or "").strip().rstrip("/") or None
    eff_edge_key = (local_vision_api_key or os.getenv("LOCAL_VISION_API_KEY") or "").strip() or None
    eff_edge_model = (local_vision_model_id or os.getenv("LOCAL_VISION_MODEL_ID") or "qvac/VisionPsy2-850M").strip()
    if not eff_edge_endpoint:
        try:
            from app.settings import get_settings

            _s = get_settings()
            eff_edge_endpoint = (getattr(_s, "LOCAL_VISION_ENDPOINT", None) or "").strip().rstrip("/") or None
            if not eff_edge_key:
                eff_edge_key = (getattr(_s, "LOCAL_VISION_API_KEY", None) or "").strip() or None
            if getattr(_s, "LOCAL_VISION_MODEL_ID", None):
                eff_edge_model = str(_s.LOCAL_VISION_MODEL_ID).strip()
        except Exception:
            pass

    if eff_edge_endpoint and image_data and os.getenv("USE_MOCK_DECISION_ENGINE") != "true":
        try:
            edge_media_uri = _normalize_image_media_uri(image_data, mime_type=mime_type)
            edge_headers: dict[str, str] = {"Content-Type": "application/json"}
            if eff_edge_key:
                edge_headers["Authorization"] = f"Bearer {eff_edge_key}"
            edge_prompt = (
                f"Evaluate this {purpose} image. Context: {context_text or purpose}. "
                "Reply in strict JSON with keys: verified (boolean), category (string), "
                "quality_score (float 0.0..1.0), confidence (float 0.0..1.0), summary (string)."
            )
            async with httpx.AsyncClient(timeout=8.0) as client:
                edge_resp = await client.post(
                    f"{eff_edge_endpoint}/chat/completions",
                    json={
                        "model": eff_edge_model,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": edge_prompt},
                                    {"type": "image_url", "image_url": {"url": edge_media_uri}},
                                ],
                            }
                        ],
                        "response_format": {"type": "json_object"},
                        "max_tokens": 300,
                        "temperature": 0.1,
                    },
                    headers=edge_headers,
                )
                edge_resp.raise_for_status()
                edge_json = edge_resp.json()
            raw_content = str((((edge_json.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
            parsed = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content.strip(), flags=re.I))
            verified_bool = bool(parsed.get("verified", True))
            qual_norm = round(max(0.0, min(1.0, float(parsed.get("quality_score", 0.85)))), 2)
            conf_norm = round(max(0.0, min(1.0, float(parsed.get("confidence", 0.88)))), 4)
            cat_ans = str(parsed.get("category") or "wildlife_sighting")
            return Sage2ImageDecisionResult(
                purpose=purpose,
                verified=verified_bool,
                verified_confidence=conf_norm,
                category=cat_ans,
                quality_score=qual_norm,
                memoir_cover_candidate=(purpose == "safari_sighting" and verified_bool and qual_norm >= 0.75),
                needs_human_review=(not verified_bool) or conf_norm < 0.75,
                evaluator="qvac_visionpsy2_edge",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            logger.warning("QVAC VisionPsy2 edge sidecar failed (%s); falling through to Sage 2 / mock.", exc)

    if os.getenv("ENVIRONMENT") == "test" or os.getenv("USE_MOCK_DECISION_ENGINE") == "true":
        return _mock_image_decision(
            purpose=purpose,
            context_text=context_text,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        )

    eff_key = api_key or os.getenv("SAGE2_API_KEY") or os.getenv("LEVANTO_API_KEY")
    if not eff_key:
        try:
            from app.settings import get_settings
            eff_key = getattr(get_settings(), "SAGE2_API_KEY", None) or getattr(get_settings(), "LEVANTO_API_KEY", None)
        except Exception:
            eff_key = None

    if not eff_key or not image_data:
        return _mock_image_decision(
            purpose=purpose,
            context_text=context_text,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        )

    if purpose == "payment_receipt":
        yesno_instr = "Does this image clearly show a bank wire slip, mobile money confirmation, or payment receipt?"
        cat_opts = [
            {"option": "bank_wire_receipt", "description": "Bank wire, SWIFT, or EFT transfer confirmation"},
            {"option": "mobile_money_receipt", "description": "MTN MoMo or Airtel Money confirmation screenshot"},
            {"option": "card_receipt", "description": "POS or online card payment receipt"},
            {"option": "unrelated_image", "description": "Not a payment document"},
        ]
    elif purpose == "guest_id":
        yesno_instr = "Does this image show a readable passport bio page or government photo ID without heavy glare?"
        cat_opts = [
            {"option": "passport_bio_page", "description": "International passport photo page"},
            {"option": "national_id", "description": "National identity card or driver license"},
            {"option": "unrelated_image", "description": "Not a valid identity document"},
        ]
    else:
        yesno_instr = "Is this an authentic, family-friendly safari wildlife or landscape photograph suitable for a keepsake memoir?"
        cat_opts = [
            {"option": "mountain_gorilla", "description": "Mountain gorilla or primate sighting"},
            {"option": "african_lion", "description": "Lion or big cat sighting"},
            {"option": "leopard", "description": "Leopard sighting"},
            {"option": "african_elephant", "description": "African elephant sighting"},
            {"option": "chimpanzee", "description": "Chimpanzee sighting"},
            {"option": "landscape_vista", "description": "Safari lodge, sunset, lake, or hot air balloon vista"},
            {"option": "wildlife_sighting", "description": "Other safari wildlife or field memory"},
        ]

    media_uri = _normalize_image_media_uri(image_data, mime_type=mime_type)
    payload = {
        "requests": [
            {
                "content": {
                    "kind": "image",
                    "media": media_uri,
                    "text": context_text or f"Verify {purpose} image",
                },
                "questions": [
                    {"id": "verified", "kind": "yesno", "instructions": yesno_instr},
                    {"id": "category", "kind": "choice", "instructions": f"Classify the {purpose} image", "options": cat_opts},
                    {
                        "id": "quality_score",
                        "kind": "scale",
                        "instructions": "Score visual clarity and cover worthiness from 0 (unusable/blurry) to 4 (crisp, hero-grade).",
                        "levels": [
                            {"level": 0, "description": "Unusable, blurry, or unrelated"},
                            {"level": 1, "description": "Low clarity, barely legible"},
                            {"level": 2, "description": "Acceptable clarity"},
                            {"level": 3, "description": "Sharp and well-framed"},
                            {"level": 4, "description": "Crisp, iconic, memoir cover candidate"},
                        ],
                    },
                ],
            }
        ]
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                "https://sage.levanto.ai/decide/batch",
                json=payload,
                headers={"Authorization": f"Bearer {eff_key}", "Content-Type": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()

        answers = Sage2DecisionAdapter._parse_decide_answers(data)
        ver_res = (answers.get("verified") or {}).get("result") or answers.get("verified") or {}
        ver_ans = ver_res.get("answer")
        ver_prob = float(ver_res.get("probability", 0.0) or 0.0)
        cat_ans = Sage2DecisionAdapter._extract_choice(answers.get("category"), default="wildlife_sighting")
        qual_res = (answers.get("quality_score") or {}).get("result") or answers.get("quality_score") or {}
        qual_norm = round(max(0.0, min(1.0, float(qual_res.get("score", 3.0)) / 4.0)), 2)

        verified_bool = str(ver_ans).lower() == "yes" and (ver_prob == 0.0 or ver_prob >= 0.80)
        needs_review = (ver_ans is None) or (not verified_bool) or (ver_prob > 0.0 and ver_prob < 0.85)

        return Sage2ImageDecisionResult(
            purpose=purpose,
            verified=verified_bool,
            verified_confidence=round(ver_prob or 0.90, 4),
            category=cat_ans,
            quality_score=qual_norm,
            memoir_cover_candidate=(purpose == "safari_sighting" and verified_bool and qual_norm >= 0.75),
            needs_human_review=needs_review,
            evaluator="sage2_image",
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )
    except Exception as exc:
        logger.warning("Sage2 image decision call failed (%s); using deterministic fallback", exc)
        return _mock_image_decision(
            purpose=purpose,
            context_text=context_text,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        )


# ---------------------------------------------------------------------------
# Factory Function
# ---------------------------------------------------------------------------


def get_decision_classifier(
    property_id: str | None = None,
    sage2_api_key: str | None = None,
    jev_api_key: str | None = None,
) -> DecisionClassifier:
    """Return the configured DecisionClassifier implementation (Sage2 -> Jev -> Gemini Fast -> Mock)."""
    # If in test environment or mock requested, use deterministic MockDecisionAdapter
    if os.getenv("ENVIRONMENT") == "test" or os.getenv("USE_MOCK_DECISION_ENGINE") == "true":
        return MockDecisionAdapter()

    env_sage2 = os.getenv("SAGE2_API_KEY")
    env_levanto = os.getenv("LEVANTO_API_KEY")
    env_jev = os.getenv("JEV_API_KEY")
    try:
        from app.settings import get_settings

        st = get_settings()
        env_sage2 = env_sage2 or getattr(st, "SAGE2_API_KEY", None)
        env_levanto = env_levanto or getattr(st, "LEVANTO_API_KEY", None)
        env_jev = env_jev or getattr(st, "JEV_API_KEY", None)
    except Exception:
        pass

    eff_jev_key = (jev_api_key or "").strip() or (env_jev or "").strip() or None
    sage2_candidates: list[str] = []
    for raw_k in (sage2_api_key, env_sage2, env_levanto):
        if isinstance(raw_k, str) and raw_k.strip() and raw_k.strip() not in sage2_candidates:
            sage2_candidates.append(raw_k.strip())

    # Levanto Sage2 streaming decision & extraction model takes priority if configured
    if sage2_candidates:
        return Sage2DecisionAdapter(
            api_key=sage2_candidates[0],
            fallback_api_keys=sage2_candidates[1:],
            jev_api_key=eff_jev_key,
        )

    # TypeSafe AI Jev System One
    if eff_jev_key:
        return JevDecisionAdapter(api_key=eff_jev_key)

    # Default to Gemini Fast adapter (which cascades to Mock if credentials missing)
    return GeminiFastDecisionAdapter()
