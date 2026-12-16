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
"""Google AI Studio Gemini Decision 2 (`gemini-decision-2`) client & domain gates.

Uses the Decisions API (`POST /v1beta/decisions`) for ultra-fast (~120-170ms),
zero-output-token ($0 output, $0.10/1M input) single-pass evaluation across:
  1. Hotel guest multi-department routing, concession stacking & lost-reason triage
  2. PDF / paper-scan / travel document & cover/TOC triage
  3. Safari intake escalation, protected-species GPS gating & sentiment/NPS scoring

Strictly an online Tier-2 enhancement: returns `None` cleanly whenever offline,
in unit tests (unless `allow_in_test=True`), when no API key is configured, or on
upstream error/timeout so callers always execute their existing Jev / Sage2 /
SubQ / deterministic fallback without interruption.
"""

from __future__ import annotations

import base64
import logging
import os
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.settings import get_settings

logger = logging.getLogger(__name__)

DECISIONS_API_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
DEFAULT_DECISION_MODEL = "gemini-decision-2"
DECISION2_INPUT_PRICE_PER_1M = 0.10
MAX_INLINE_DOC_BYTES = 4_000_000


class DecisionAnswer(BaseModel):
    """Normalized answer entry returned by `/v1beta/decisions`."""

    type: str = "noul"
    noul: float | None = None
    choice: str | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)
    score: int | None = None
    legend: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class GeminiDecisionResult(BaseModel):
    """Full parsed Decisions API response envelope."""

    model: str = DEFAULT_DECISION_MODEL
    answers: dict[str, DecisionAnswer] = Field(default_factory=dict)
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    evaluator: str = "gemini_decision_2"


def resolve_gemini_decision_api_key(
    explicit_key: str | None = None,
    *,
    allow_in_test: bool = False,
) -> str | None:
    """Resolve Google AI Studio / Gemini API key without making test calls."""
    is_test_runtime = (
        os.getenv("ENVIRONMENT") == "test" or bool(os.getenv("PYTEST_CURRENT_TEST"))
    )
    if is_test_runtime and not allow_in_test and not explicit_key:
        return None
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    env_gemini = (os.getenv("GEMINI_API_KEY") or "").strip()
    if env_gemini:
        return env_gemini
    env_google_ai = (os.getenv("GOOGLE_AI_API_KEY") or "").strip()
    if env_google_ai:
        return env_google_ai
    settings_key = (get_settings().GOOGLE_API_KEY or "").strip()
    if settings_key:
        return settings_key
    env_google = (os.getenv("GOOGLE_API_KEY") or "").strip()
    return env_google or None


async def call_gemini_decision_2(
    input_content: str | list[dict[str, Any]],
    questions: dict[str, dict[str, Any]],
    *,
    api_key: str | None = None,
    model: str | None = None,
    timeout_s: float = 2.5,
    allow_in_test: bool = False,
) -> GeminiDecisionResult | None:
    """Execute a single-pass Decisions API call (`gemini-decision-2`), returning `None` on failure."""
    resolved_key = resolve_gemini_decision_api_key(
        explicit_key=api_key,
        allow_in_test=allow_in_test,
    )
    if not resolved_key:
        return None

    payload = {
        "model": (model or DEFAULT_DECISION_MODEL).strip(),
        "input": input_content,
        "questions": questions,
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.post(
                DECISIONS_API_URL,
                headers={
                    "x-goog-api-key": resolved_key,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Gemini Decision 2 unavailable (%s); using fallback evaluator.", exc)
        return None

    raw_answers = body.get("answers")
    if not isinstance(raw_answers, dict):
        logger.warning("Gemini Decision 2 returned unexpected payload without answers dict.")
        return None

    parsed_answers: dict[str, DecisionAnswer] = {}
    for qid, raw_val in raw_answers.items():
        if isinstance(raw_val, dict):
            parsed_answers[qid] = DecisionAnswer(
                type=str(raw_val.get("type") or "noul"),
                noul=float(raw_val["noul"]) if raw_val.get("noul") is not None else None,
                choice=str(raw_val["choice"]) if raw_val.get("choice") is not None else None,
                probabilities={
                    str(k): float(v)
                    for k, v in (raw_val.get("probabilities") or {}).items()
                },
                score=int(raw_val["score"]) if raw_val.get("score") is not None else None,
                legend=[str(x) for x in (raw_val.get("legend") or [])],
                confidence=float(raw_val.get("confidence") or 0.0),
            )

    usage = body.get("usage") or {}
    latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
    return GeminiDecisionResult(
        model=(model or DEFAULT_DECISION_MODEL),
        answers=parsed_answers,
        latency_ms=latency_ms,
        input_tokens=int(usage.get("total_input_tokens") or 0),
        output_tokens=int(usage.get("total_output_tokens") or 0),
    )


async def evaluate_hotel_guest_triage(
    message: str,
    *,
    context: dict[str, Any] | None = None,
    api_key: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | None:
    """Single-pass Hotel department routing, concession stacking, urgency, and lost-reason triage."""
    ctx_str = ""
    if context:
        ctx_str = f"Context: room={context.get('room', '')}, property={context.get('property_id', '')}, step={context.get('step', '')}\n"
    input_text = f"{ctx_str}Guest message: {message}"

    questions = {
        "primary_department": {
            "type": "choice",
            "instructions": "Which hotel department should handle the primary guest request?",
            "criteria": {
                "f_and_b": "Food, dining, drinks, room service meals, dietary requests, coffee or bar orders.",
                "housekeeping": "Towels, pillows, linen, room cleaning, laundry, spa items, toiletries.",
                "transport": "Airport transfer, pickup, shuttle, chauffeur, taxi, flight arrival or safari jeep.",
                "maintenance": "AC, temperature, Wi-Fi, internet, TV, water pressure, shower, lights, socket repair.",
                "front_desk": "Billing, folio, invoice, checkout time extension, keycards, rate negotiation, GM escalation.",
            },
        },
        "concession_stacking": {
            "type": "noul",
            "instructions": "Is the guest asking for an additional discount, free upgrade, waived fee, or stacked perks beyond an approved rate?",
            "criteria": {
                "true_description": "Guest asks for extra free nights, complimentary meals, stacked upgrades, or unapproved discounts.",
                "false_description": "Standard paid service request, normal stay question, or single routine inquiry.",
            },
        },
        "urgency": {
            "type": "score",
            "instructions": "Rate the operational urgency of this guest message.",
            "criteria": [
                "Low: routine informational query or future date question.",
                "Standard: normal in-stay request (towels, meal, scheduled checkout).",
                "Urgent: room breakdown, safety issue, VIP/GM escalation, or imminent flight.",
            ],
        },
        "abandoned_reason": {
            "type": "choice",
            "instructions": "If the guest is hesitating or declining a booking, which lost-reason category best matches?",
            "criteria": {
                "found_cheaper_ota": "Mentions cheaper price on Booking.com, Expedia, or another OTA.",
                "price_too_high": "Says rate exceeds budget or is too expensive.",
                "slow_reply": "Mentions waiting too long for a response or quote.",
                "dates_unavailable": "Requested room dates or hall unavailable.",
                "policy_strict": "Objects to strict non-refundable cancellation or deposit rules.",
                "payment_friction": "Card declined or prefers Mobile Money / EFT invoice.",
                "trip_postponed": "Travel dates postponed or cancelled.",
                "booked_elsewhere": "Already booked another hotel.",
                "missing_information": "Missing dietary, AV, or pickup details.",
                "none": "Guest is actively requesting in-stay service or not abandoning a booking.",
            },
        },
    }

    res = await call_gemini_decision_2(
        input_text,
        questions,
        api_key=api_key,
        allow_in_test=allow_in_test,
    )
    if res is None:
        return None

    dept_ans = res.answers.get("primary_department")
    concession_ans = res.answers.get("concession_stacking")
    urgency_ans = res.answers.get("urgency")
    lost_ans = res.answers.get("abandoned_reason")

    primary_dept = (dept_ans.choice if dept_ans and dept_ans.choice else "front_desk")
    secondary_depts = sorted(
        [
            dept
            for dept, prob in (dept_ans.probabilities if dept_ans else {}).items()
            if dept != primary_dept and prob >= 0.25
        ],
        key=lambda d: (dept_ans.probabilities.get(d, 0.0) if dept_ans else 0.0),
        reverse=True,
    )
    concession_prob = float(concession_ans.noul or 0.0) if concession_ans else 0.0

    return {
        "primary_department": primary_dept,
        "secondary_departments": secondary_depts,
        "department_confidence": float(dept_ans.confidence or 0.0) if dept_ans else 0.0,
        "department_probabilities": dept_ans.probabilities if dept_ans else {},
        "concession_stacking_probability": concession_prob,
        "concession_escalation_required": concession_prob >= 0.72,
        "urgency_score": int(urgency_ans.score if urgency_ans and urgency_ans.score is not None else 1),
        "abandoned_reason": (lost_ans.choice if lost_ans and lost_ans.choice else "none"),
        "abandoned_confidence": float(lost_ans.confidence or 0.0) if lost_ans else 0.0,
        "latency_ms": res.latency_ms,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "evaluator": "gemini_decision_2",
    }


async def evaluate_document_triage(
    data_bytes: bytes = b"",
    *,
    mime_type: str = "application/pdf",
    text_excerpt: str = "",
    doc_kind: str = "general",
    filename: str = "",
    api_key: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | None:
    """Single-pass PDF/image screening (legibility, category, TOC exclusion, completeness)."""
    prompt_header = (
        f"Filename: {filename or 'unknown'} | Declared kind: {doc_kind}\n"
        f"Text excerpt:\n{(text_excerpt or '')[:6000]}"
    )
    input_blocks: str | list[dict[str, Any]]
    if data_bytes and len(data_bytes) <= MAX_INLINE_DOC_BYTES:
        b64 = base64.b64encode(data_bytes).decode("ascii")
        input_blocks = [
            {
                "role": "user",
                "parts": [
                    {"text": prompt_header},
                    {"inline_data": {"mime_type": mime_type, "data": b64}},
                ],
            }
        ]
    else:
        input_blocks = prompt_header

    questions = {
        "is_legible": {
            "type": "noul",
            "instructions": "Is the uploaded document clearly readable and usable for travel/hotel compliance?",
        },
        "document_category": {
            "type": "choice",
            "instructions": "Classify the document into the closest category.",
            "criteria": {
                "yellow_fever_cert": "International Vaccination / Yellow Fever ICVP certificate.",
                "visa": "Electronic visa or entry authorization.",
                "passport": "Passport bio page or travel ID.",
                "gorilla_permit": "UWA wildlife trekking permit or park entry pass.",
                "flight_itinerary": "Flight e-ticket, PNR, or airline boarding schedule.",
                "insurance": "Travel or medical evacuation insurance policy.",
                "night_audit": "Hotel night audit ledger, folio batch, or revenue reconciliation.",
                "learning_module": "Hospitality SOP, staff training manual, or operational guide.",
                "general": "Other correspondence or uncategorized PDF.",
            },
        },
        "is_cover_or_toc_only": {
            "type": "noul",
            "instructions": "Does this excerpt contain primarily a cover page, copyright boilerplate, or table of contents rather than substantive body content?",
        },
        "needs_heavy_ocr": {
            "type": "noul",
            "instructions": "Does this file appear scanned or image-heavy requiring OCR extraction?",
        },
        "compliance_completeness": {
            "type": "score",
            "instructions": "Rate compliance completeness (names, valid dates, reference number).",
            "criteria": [
                "Incomplete or unreadable.",
                "Partially complete; missing explicit dates or reference number.",
                "Complete and ready for verification.",
            ],
        },
    }

    res = await call_gemini_decision_2(
        input_blocks,
        questions,
        api_key=api_key,
        allow_in_test=allow_in_test,
    )
    if res is None:
        return None

    legible = res.answers.get("is_legible")
    cat = res.answers.get("document_category")
    toc = res.answers.get("is_cover_or_toc_only")
    ocr = res.answers.get("needs_heavy_ocr")
    comp = res.answers.get("compliance_completeness")

    return {
        "is_legible": (float(legible.noul or 0.5) >= 0.5) if legible else True,
        "document_category": (cat.choice if cat and cat.choice else doc_kind),
        "category_confidence": float(cat.confidence or 0.0) if cat else 0.0,
        "is_cover_or_toc_only": (float(toc.noul or 0.0) >= 0.75) if toc else False,
        "needs_heavy_ocr": (float(ocr.noul or 0.0) >= 0.65) if ocr else False,
        "compliance_completeness": int(comp.score if comp and comp.score is not None else 1),
        "latency_ms": res.latency_ms,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "evaluator": "gemini_decision_2",
    }


async def evaluate_safari_safety_and_intake(
    text: str,
    *,
    context: dict[str, Any] | None = None,
    api_key: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | None:
    """Single-pass Safari escalation, protected-species GPS risk, and sentiment/NPS gate."""
    ctx_note = f"Step: {context.get('step', '')} | Visibility: {context.get('visibility_scope', '')}\n" if context else ""
    questions = {
        "out_of_policy_discount": {
            "type": "noul",
            "instructions": "Is the traveler demanding a steep discount, price override, or freebie requiring senior specialist sign-off?",
        },
        "protected_species_gps_risk": {
            "type": "noul",
            "instructions": "Does this sighting mention endangered species (mountain gorilla, rhino, pangolin) in a context where exact GPS coordinates pose poaching risk?",
        },
        "requires_custom_quote": {
            "type": "noul",
            "instructions": "Does this inquiry require a custom operator quote (party >= 8, private charter, multi-country bespoke routing)?",
        },
        "sentiment_nps_tier": {
            "type": "score",
            "instructions": "Classify traveler sentiment / NPS tier from this text.",
            "criteria": [
                "Detractor or dissatisfied / frustrated.",
                "Passive or neutral / factual.",
                "Promoter or delighted / enthusiastic.",
            ],
        },
    }

    res = await call_gemini_decision_2(
        f"{ctx_note}{text}",
        questions,
        api_key=api_key,
        allow_in_test=allow_in_test,
    )
    if res is None:
        return None

    disc = res.answers.get("out_of_policy_discount")
    gps = res.answers.get("protected_species_gps_risk")
    custom = res.answers.get("requires_custom_quote")
    nps = res.answers.get("sentiment_nps_tier")

    return {
        "out_of_policy_discount": bool(disc and (disc.noul or 0.0) >= 0.72),
        "protected_species_gps_risk": bool(gps and (gps.noul or 0.0) >= 0.70),
        "requires_custom_quote": bool(custom and (custom.noul or 0.0) >= 0.72),
        "sentiment_nps_tier": int(nps.score if nps and nps.score is not None else 1),
        "confidence": float(
            max(
                disc.confidence if disc else 0.0,
                gps.confidence if gps else 0.0,
                nps.confidence if nps else 0.0,
            )
        ),
        "latency_ms": res.latency_ms,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "evaluator": "gemini_decision_2",
    }
