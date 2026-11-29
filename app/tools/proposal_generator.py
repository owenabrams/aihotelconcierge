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
"""generate_proposal / update_proposal: Jinja2 -> HTML proposal artifact,
append-only ProposalRecord versions.

The tool functions in this module never touch `CaseRepository` directly —
agents run remotely on Agent Runtime, so they POST to the FastAPI app's
`/internal/cases/{id}/proposals` route (Task 6), which is the one that
renders the template, stores the artifact via `LiveSafariManager`, appends
the `ProposalRecord`, and runs the QUALIFYING -> PROPOSAL_SENT transition
(or, for `update_proposal`, stays in NEGOTIATING).

The template-rendering logic itself lives *here* (not in the server) so it
is unit-testable in isolation and importable by both the tool layer and the
FastAPI internal route: `render_proposal_html(case, package, pricing,
version, accept_url)`. `compute_adjusted_pricing` is the pure pricing-adjustment
helper (discount capped at `settings.MAX_DISCOUNT_PCT`) both the tool and the
server route use before rendering.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.adk.tools import ToolContext
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape
from pydantic import BaseModel, Field

from app.settings import get_settings
from app.state_schema import SafariCase, SafariJourneyStep
from app.tools._internal_client import case_id_from_context, internal_request
from app.tools.catalogue_tools import PriceCalculatorOutput
from app.tools.safari_media import curated_lodge_photo_url, curated_package_photo_url

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _nl2br(value: Any) -> Markup:
    """Jinja filter: HTML-escape `value`, then turn `\\n` into `<br>\\n`.

    Escapes *before* marking safe, so agent-authored `trip_brief.html.j2`
    section bodies (plain text, never trusted HTML — see
    `app/fast_api_app.py::internal_generate_trip_brief`) can render
    multi-paragraph text with real line breaks without ever slipping raw
    HTML/script tags past the template's autoescaping.
    """
    escaped = str(escape(value))
    return Markup(escaped.replace("\n", "<br>\n"))


@lru_cache(maxsize=1)
def templates_env() -> Environment:
    """Cached Jinja2 environment rooted at `app/templates/` (proposal + email templates).

    Shared with `app/fast_api_app.py`, which renders the email + trip-brief
    templates from the same directory — keep a single cached environment
    for both.
    """
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["nl2br"] = _nl2br
    return env


# ---------------------------------------------------------------------------
# Pricing adjustments (pure, unit-testable)
# ---------------------------------------------------------------------------


class ProposalAdjustments(BaseModel):
    """Client-requested adjustments to a base `price_calculator` quote.

    `discount_pct` is capped server-side at the company's runtime policy. An
    over-cap value needs a human escalation. When staff approve one, pass the
    exact typed `approved_discount_pct` returned in the escalation resolution;
    the proposal endpoint verifies that approval against the case before using
    it as a higher cap.

    `extra_nights` cannot be applied because package itinerary days are
    operator-authored and immutable. Escalate any requested extension instead.
    """

    discount_pct: float = Field(default=0.0, ge=0.0, description="Requested discount, 0-100.")
    extra_nights: int = Field(
        default=0,
        ge=0,
        description=(
            "Unsupported: package itinerary days are operator-authored and immutable. "
            "Any non-zero value is rejected with an instruction to escalate to a salesperson."
        ),
    )
    approved_discount_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description=(
            "Exact discount percentage approved by staff in a resolved discount escalation. "
            "Do not invent or set this from client text; the proposal endpoint verifies it "
            "against the case's recorded escalation resolution."
        ),
    )
    included_addons: list[str] = Field(
        default_factory=list,
        description=(
            "Non-financial extras a human resolved an escalation to grant (e.g. a bespoke "
            "activity, a private guide arrangement, a complimentary upgrade) that should be "
            "listed on the rendered proposal even though they carry no separate price line. "
            "Rendered verbatim, in order, in a dedicated 'Additional arrangements' section on "
            "proposal.html.j2 whenever the list is non-empty. This closes the gap where "
            "free-text `notes` (below) was accepted as API input but never rendered anywhere: "
            "notes stays internal/audit-only, while a resolved non-financial request should be "
            "turned into one or more short `included_addons` entries so the client actually "
            "sees what was agreed to."
        ),
    )
    notes: str | None = Field(
        default=None,
        description=(
            "Free-text notes about the adjustment. Internal/audit-only — never rendered on "
            "the client-facing proposal. If a note describes something the client should see "
            "on the proposal itself (an extra activity, a waived fee, a special arrangement), "
            "also add a short client-facing line to `included_addons` so it is actually "
            "visible to them, not just recorded here."
        ),
    )


class AdjustedPricing(BaseModel):
    """`PriceCalculatorOutput` after applying (capped) discount/extras adjustments."""

    package_id: str
    party_size: int
    month: str
    base_usd: float
    seasonal_multiplier: float
    subtotal_usd: float
    extras: list[dict[str, Any]]
    extra_nights: int = Field(
        default=0, description="Extra nights applied on top of the package itinerary."
    )
    extra_nights_usd: float = Field(
        default=0.0,
        description="Cost of `extra_nights`, already folded into `total_usd` and reflected "
        "as a line item in `extras` when non-zero.",
    )
    included_addons: list[str] = Field(
        default_factory=list,
        description="Non-financial extras granted for this proposal (carried through from "
        "`ProposalAdjustments.included_addons` unchanged — no pricing impact). Rendered in "
        "the 'Additional arrangements' section of proposal.html.j2 when non-empty.",
    )
    discount_pct_requested: float
    discount_pct_applied: float
    discount_pct_cap: float = Field(
        description="Maximum discount applied for this proposal after company policy and approval."
    )
    discount_capped: bool = Field(
        description="True if the requested discount exceeded the discount_pct_cap."
    )
    discount_usd: float
    total_usd: float = Field(
        description="subtotal + extras + extra_nights_usd, after the discount is applied."
    )
    deposit_pct: float
    deposit_usd: float


def compute_adjusted_pricing(
    pricing: PriceCalculatorOutput,
    adjustments: ProposalAdjustments | None = None,
    max_discount_pct: float | None = None,
) -> AdjustedPricing:
    """Apply a capped discount to a base ``price_calculator`` quote.

    The caller supplies the company's effective runtime cap (or an explicitly
    verified staff approval); absent that, the global setting is used. A
    non-zero ``extra_nights`` adjustment is rejected because it would mutate
    the operator-authored itinerary.
    """
    adjustments = adjustments or ProposalAdjustments()
    cap = max_discount_pct if max_discount_pct is not None else get_settings().MAX_DISCOUNT_PCT
    requested = max(adjustments.discount_pct, 0.0)
    applied = min(requested, cap)
    capped = requested > cap

    if adjustments.extra_nights:
        raise ValueError(
            "extra nights would change the operator-authored itinerary; escalate to a salesperson"
        )
    extra_nights = 0
    extra_nights_usd = 0.0
    extras = [extra.model_dump() for extra in pricing.extras]
    total_before_discount = pricing.total_usd
    discount_usd = total_before_discount * applied / 100.0
    total_after_discount = total_before_discount - discount_usd
    deposit_usd = total_after_discount * pricing.deposit_pct / 100.0

    return AdjustedPricing(
        package_id=pricing.package_id,
        party_size=pricing.party_size,
        month=pricing.month,
        base_usd=pricing.base_usd,
        seasonal_multiplier=pricing.seasonal_multiplier,
        subtotal_usd=pricing.subtotal_usd,
        extras=extras,
        extra_nights=extra_nights,
        extra_nights_usd=extra_nights_usd,
        included_addons=list(adjustments.included_addons),
        discount_pct_requested=requested,
        discount_pct_applied=applied,
        discount_pct_cap=cap,
        discount_capped=capped,
        discount_usd=discount_usd,
        total_usd=total_after_discount,
        deposit_pct=pricing.deposit_pct,
        deposit_usd=deposit_usd,
    )


# ---------------------------------------------------------------------------
# HTML rendering (shared by the tool layer and the FastAPI internal route)
# ---------------------------------------------------------------------------


def _index_lodge_media(package: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Map lodge IDs and lowercase lodge names to uploaded hero image URLs."""
    by_id: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for lodge in package.get("lodges", []) or []:
        if not isinstance(lodge, dict):
            continue
        url = lodge.get("hero_image_url")
        if not url:
            continue
        lid = str(lodge.get("id") or "").strip()
        lname = str(lodge.get("name") or "").strip().lower()
        if lid:
            by_id[lid] = str(url)
        if lname:
            by_name[lname] = str(url)
    return by_id, by_name


def _build_itinerary(package: dict[str, Any], extra_nights: int = 0) -> list[dict[str, Any]]:
    """Return the exact operator-authored day list for a published package.

    The compatibility fallback preserves legacy lodge summaries only when the
    package has no itinerary status. Any authored itinerary is immutable here:
    missing days are never filled and extra-night changes are rejected.
    """
    if extra_nights:
        raise ValueError(
            "extra nights would change the operator-authored itinerary; escalate to a salesperson"
        )
    by_id, by_name = _index_lodge_media(package)
    authored = package.get("itinerary") or package.get("itinerary_days")
    status = package.get("itinerary_status")
    if status == "published" and not authored:
        raise ValueError(
            f"published package {package.get('id')!r} has no itinerary days"
        )
    if authored and status in (None, "published"):
        stops: list[dict[str, Any]] = []
        for index, day in enumerate(authored):
            lodge_name = str(day.get("lodge_name") or "").strip()
            location = str(day.get("location") or "").strip()
            lodge_id = str(day.get("lodge_id") or "").strip() or None
            lodge_hero = (
                day.get("lodge_hero_image_url")
                or (by_id.get(lodge_id) if lodge_id else None)
                or (by_name.get(lodge_name.lower()) if lodge_name else None)
                or curated_lodge_photo_url(lodge_name or location, location, index=index)
            )
            stops.append(
                {
                    "day_range": f"Day {day.get('day_number', index + 1)}",
                    "park": location,
                    "lodge_name": lodge_name,
                    "nights": 1,
                    "extra_nights": 0,
                    "headline": day.get("headline"),
                    "description": day.get("description"),
                    "meals": list(day.get("meals") or []),
                    "lodge_hero_image_url": lodge_hero,
                    "lodge_id": day.get("lodge_id"),
                    "lodge_lat": day.get("lodge_lat"),
                    "lodge_lng": day.get("lodge_lng"),
                }
            )
        return stops
    if status is not None:
        return []
    # Legacy JSON proposals retain their original lodge-summary presentation.
    return [
        {
            "day_range": f"Day {index + 1}",
            "park": lodge.get("park", ""),
            "lodge_name": lodge.get("name", ""),
            "nights": int(lodge.get("nights", 0)) or 1,
            "extra_nights": 0,
            "lodge_hero_image_url": (
                lodge.get("hero_image_url")
                or curated_lodge_photo_url(
                    str(lodge.get("name", "")),
                    str(lodge.get("park", "")),
                    index=index,
                )
            ),
        }
        for index, lodge in enumerate(package.get("lodges", []))
    ]


def _pick_unique_stay_photo(
    preferred_url: str | None,
    *,
    lodge_name: str,
    park: str,
    index: int,
    used_urls: set[str],
) -> str:
    """Return a stay-card photo URL not already used by the hero or sibling cards."""
    if preferred_url and preferred_url not in used_urls:
        used_urls.add(preferred_url)
        return preferred_url
    chosen = curated_lodge_photo_url(lodge_name, park, index=index, exclude=used_urls)
    used_urls.add(chosen)
    return chosen


def _build_stay_cards(
    package: dict[str, Any],
    itinerary: list[dict[str, Any]],
    *,
    exclude_urls: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Build deduplicated 'Where you'll stay' cards guaranteed to have distinct photos."""
    stays: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    used_urls: set[str] = {str(u) for u in (exclude_urls or ()) if u}
    _, by_name = _index_lodge_media(package)

    for idx, stop in enumerate(itinerary):
        lodge_name = str(stop.get("lodge_name") or "").strip()
        if not lodge_name:
            continue
        park = str(stop.get("park") or "").strip()
        display_name = lodge_name
        key = display_name.lower()
        nights = int(stop.get("nights") or 1)
        if key in seen:
            seen[key]["nights"] += nights
            continue
        preferred = stop.get("lodge_hero_image_url") or by_name.get(key)
        photo_url = _pick_unique_stay_photo(
            preferred,
            lodge_name=display_name,
            park=park,
            index=len(stays) or idx,
            used_urls=used_urls,
        )
        card = {
            "lodge_name": display_name,
            "park": park or "On safari circuit",
            "nights": nights,
            "lodge_hero_image_url": photo_url,
            "description": stop.get("description") or "",
        }
        seen[key] = card
        stays.append(card)

    for idx, lodge in enumerate(package.get("lodges", []) or []):
        if not isinstance(lodge, dict):
            continue
        lodge_name = str(lodge.get("name") or "").strip()
        if not lodge_name:
            continue
        key = lodge_name.lower()
        park = str(lodge.get("park") or "").strip()
        if key in seen:
            candidate = lodge.get("hero_image_url")
            if candidate and candidate not in used_urls:
                used_urls.discard(seen[key]["lodge_hero_image_url"])
                seen[key]["lodge_hero_image_url"] = candidate
                used_urls.add(candidate)
            continue
        photo_url = _pick_unique_stay_photo(
            lodge.get("hero_image_url"),
            lodge_name=lodge_name,
            park=park,
            index=len(stays) + idx,
            used_urls=used_urls,
        )
        card = {
            "lodge_name": lodge_name,
            "park": park or "Safari reserve",
            "nights": int(lodge.get("nights") or 1),
            "lodge_hero_image_url": photo_url,
            "description": str(lodge.get("description") or ""),
        }
        seen[key] = card
        stays.append(card)

    return stays


# ---------------------------------------------------------------------------
# "What to Expect" value-add card (Feature 5)
# ---------------------------------------------------------------------------
#
# Generated alongside a proposal so the client gets a short, grounded preview of
# the trip ahead: expected weather for the travel month in the primary park,
# itinerary-specific packing tips, and a "Did you know?" park fact. The data is
# derived deterministically from the catalogue's parks/month/tier (the same
# geospatial facts Maps Grounding Lite would confirm at runtime) rather than
# from a live MCP lookup, so the internal proposal route — which has no Maps
# toolset — can build it server-side, fully unit-testable, with no network
# dependency. Keep the tone warm and concrete; never invent prices or sightings.

# "Did you know?" fact per primary park (keyed by lowercased park name).
_PARK_FACTS: dict[str, str] = {
    "serengeti": (
        "The Serengeti plains stage the Great Migration — over 1.5 million wildebeest "
        "and zebras on the move, one of the planet's greatest wildlife spectacles."
    ),
    "ngorongoro crater": (
        "The Ngorongoro Crater is the world's largest intact volcanic caldera, a natural "
        "amphitheatre that shelters a remarkably dense concentration of wildlife year-round."
    ),
    "tarangire": (
        "Tarangire is famous for its ancient baobab trees and one of the highest densities "
        "of elephants anywhere in Africa."
    ),
    "lake manyara": (
        "Lake Manyara is renowned for tree-climbing lions and vast flocks of flamingos that "
        "turn the shallows pink in season."
    ),
    "masai mara": (
        "The Masai Mara is the Kenyan stage of the Great Migration and offers some of the "
        "highest big-cat densities on earth — lions, leopards, and cheetahs all thrive here."
    ),
    "amboseli": (
        "Amboseli frames its wildlife against the snow-capped peak of Kilimanjaro — classic "
        "elephant herds with Africa's tallest mountain rising behind them."
    ),
    "bwindi impenetrable forest": (
        "Bwindi shelters roughly half the world's mountain gorillas; trekking here is one of "
        "the rarest wildlife encounters on the planet."
    ),
    "lake mburo": (
        "Lake Mburo is a compact savannah park of lakes and acacia woodland — the only place "
        "in Uganda to see impala, zebra, and eland together in the wild."
    ),
    "volcanoes national park": (
        "Rwanda's Volcanoes National Park protects the endangered mountain gorilla among a "
        "chain of misty, bamboo-covered volcanoes."
    ),
    "zanzibar coast": (
        "Zanzibar's coast offers turquoise water, white-sand beaches, and Stone Town's "
        "spice-trade heritage — a serene way to close out a safari."
    ),
}

_MONTH_NAMES: dict[str, str] = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "may": "May",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}


def _normalize_month_key(month: str | None) -> str:
    """Normalize a free-text month to a 3-letter lowercase key, '' if unknown."""
    if not month:
        return ""
    key = month.strip().lower()
    aliases = {
        "january": "jan", "february": "feb", "march": "mar", "april": "apr",
        "june": "jun", "july": "jul", "august": "aug", "september": "sep",
        "sept": "sep", "october": "oct", "november": "nov", "december": "dec",
    }
    if key in aliases:
        return aliases[key]
    if len(key) >= 3 and key[:3] in _MONTH_NAMES:
        return key[:3]
    return ""


def _park_weather(park: str, month_key: str) -> str:
    """Return a short, grounded weather note for `park` in the given month.

    Destination-specific seasonal patterns are refined with park-specific
    flavour (highland gorilla parks are wetter/cool; Amboseli is dust-dry;
    the coast is tropical). Falls back to a generic seasonal note for parks
    not in the flavour map.
    """
    month_name = _MONTH_NAMES.get(month_key, "your travel month")
    park_lower = park.lower()

    # Highland gorilla trekking parks are cooler and wetter year-round.
    if "bwindi" in park_lower or "volcanoes" in park_lower:
        return (
            f"{month_name} in {park} brings misty, cool highland weather — daytime highs "
            "around 16–20°C dropping to near 10°C on the slopes, with rain possible any "
            "month, so a waterproof layer is essential."
        )
    if "zanzibar" in park_lower or "coast" in park_lower:
        return (
            f"{month_name} on the Zanzibar coast is tropical and warm — highs around "
            "29–31°C with sea breezes; the short rains can pass through in November and "
            "April–May but are usually brief."
        )
    if "amboseli" in park_lower:
        return (
            f"{month_name} in Amboseli is dry and warm — daytime highs near 26–28°C with "
            "cool mornings, and very little rain outside the November and April–May "
            "short-rain windows."
        )

    # Standard savannah parks (Serengeti, Mara, Ngorongoro, Tarangire, Manyara).
    if month_key in {"jun", "jul", "aug", "sep", "oct"}:
        return (
            f"{month_name} is dry season in {park} — mild days around 24–27°C, cool "
            "mornings near 12°C, and very little rain. Game viewing is excellent as "
            "wildlife gathers around scarce water."
        )
    if month_key in {"dec", "jan", "feb"}:
        return (
            f"{month_name} is the short dry window in {park} — warm days around 27–29°C, "
            "pleasant mornings, and mostly clear skies; a great time for photography."
        )
    if month_key in {"mar", "apr", "may", "nov"}:
        season = "long rains" if month_key in {"apr", "may"} else "short rains"
        return (
            f"{month_name} falls in the {season} in {park} — warm but with afternoon "
            "downpours; the landscape turns vividly green and crowds thin out, though "
            "some tracks become harder to pass."
        )
    return (
        f"Expect warm days and cooler mornings in {park} during {month_name}; pack "
        "layers and a light rain jacket just in case."
    )


def _packing_tips(package: dict[str, Any], month_key: str) -> list[str]:
    """2–3 itinerary-specific packing tips derived from the parks, tier, and month."""
    parks = [p.lower() for p in package.get("parks", [])]
    tier = (package.get("tier") or "").lower()
    tips: list[str] = []

    # Dawn game drives are cool everywhere; highland parks need real layers.
    if any("bwindi" in p or "volcanoes" in p for p in parks):
        tips.append(
            "Pack sturdy waterproof hiking boots and long trousers for gorilla trekking — "
            "trails are steep, muddy, and brushed with stinging nettle."
        )
        tips.append(
            "A warm fleece and rain shell are essential; the highland forest is "
            "cool and wet."
        )
    else:
        tips.append(
            "Layer up for chilly dawn game drives — a fleece or light jacket over a "
            "long-sleeve shirt, then peel off as the day warms up."
        )

    # Neutral colours + sun protection for savannah photography trips.
    if not any("zanzibar" in p or "coast" in p for p in parks):
        tips.append(
            "Wear neutral, earth-toned clothing (khaki, olive, brown) to blend in on game "
            "drives, and bring a wide-brimmed hat, sunglasses, and high-SPF sunscreen."
        )

    # Rain season tip.
    if month_key in {"mar", "apr", "may", "nov"}:
        tips.append(
            "A compact lightweight rain poncho handles the afternoon downpours "
            "without taking much luggage space."
        )

    # Tier-aware touch.
    if tier == "budget":
        tips.append(
            "Binoculars make a big difference on a camping safari — a basic 8x "
            "pair is well worth the space."
        )
    elif tier == "luxury":
        tips.append(
            "Smart-casual evening wear is welcome at the lodges, but keep it "
            "comfortable — safari days are relaxed."
        )

    # Coast add-on.
    if any("zanzibar" in p or "coast" in p for p in parks):
        tips.append(
            "Add swimwear, reef-safe sunscreen, and a dry bag for the Zanzibar "
            "beach leg of your trip."
        )

    # Always include a camera/charging reminder if there's room.
    if not any("camera" in t.lower() for t in tips):
        tips.append(
            "Bring a camera with a zoom lens for wildlife, plus a spare battery "
            "and power bank — lodges can have limited charging windows."
        )

    return tips[:3]


def build_what_to_expect(package: dict[str, Any], month: str | None) -> dict[str, Any]:
    """Build the "What to Expect" value-add card for a proposal (Feature 5).

    Pure and deterministic — no I/O — so it is unit-testable and safe to call
    from the server-side ``internal_create_proposal`` route. Derives the primary
    park from ``package["parks"][0]`` (falling back to a generic note), the
    weather from the travel month, packing tips from the parks/tier/month, and a
    "Did you know?" fact for the primary park.

    Args:
        package: The full catalogue package dict the proposal is for.
        month: The travel month (free-text, e.g. 'jul' or 'July'). May be ``None``.

    Returns:
        A dict ``{"park", "weather", "packing_tips", "did_you_know"}`` — the
        exact shape the client portal renders and the proposal email embeds.
    """
    parks = package.get("parks") or []
    primary_park = parks[0] if parks else "your destination"
    month_key = _normalize_month_key(month)

    fact = _PARK_FACTS.get(primary_park.lower())
    if fact is None:
        # Fall back to a destination-neutral note for unknown parks.
        fact = (
            "Your destination's protected landscapes offer remarkable wildlife — every drive "
            "holds the promise of an unforgettable encounter."
        )

    return {
        "park": primary_park,
        "weather": _park_weather(primary_park, month_key),
        "packing_tips": _packing_tips(package, month_key),
        "did_you_know": fact,
    }


_PRESERVED_ACRONYMS = {
    "uwa": "UWA",
    "rdb": "RDB",
    "4x4": "4x4",
    "pdf": "PDF",
    "vip": "VIP",
    "amref": "AMREF",
    "usd": "USD",
    "gps": "GPS",
    "eta": "eTA",
    "e-visa": "e-Visa",
    "evisa": "e-Visa",
}


def _format_inclusion_label(raw: str) -> str:
    """Format lowercase/raw catalogue bullet text into polished sentence casing."""
    text = str(raw or "").strip()
    if not text:
        return ""
    words = text.split()
    formatted: list[str] = []
    for idx, word in enumerate(words):
        stripped = re.sub(r"^[^A-Za-z0-9-]+|[^A-Za-z0-9-]+$", "", word)
        lower_stripped = stripped.lower()
        if lower_stripped in _PRESERVED_ACRONYMS and stripped:
            formatted.append(word.replace(stripped, _PRESERVED_ACRONYMS[lower_stripped]))
        elif idx == 0 and word[:1].islower():
            formatted.append(word[:1].upper() + word[1:])
        else:
            formatted.append(word)
    return " ".join(formatted)


def _build_route_summary(itinerary: list[dict[str, Any]], package: dict[str, Any]) -> list[str]:
    """Return ordered unique parks/locations across the itinerary for the route ribbon."""
    stops: list[str] = []
    seen: set[str] = set()
    for day in itinerary:
        park = str(day.get("park") or "").strip()
        if park and park.lower() not in seen:
            seen.add(park.lower())
            stops.append(park)
    if not stops:
        for park in package.get("parks", []) or []:
            text = str(park or "").strip()
            if text and text.lower() not in seen:
                seen.add(text.lower())
                stops.append(text)
    return stops


def _enrich_pricing_view(pricing_dict: dict[str, Any]) -> dict[str, Any]:
    """Compute exact per-person rate, signed seasonal delta, and remaining balance."""
    enriched = dict(pricing_dict)
    party_size = max(int(enriched.get("party_size") or 1), 1)
    base_usd = float(enriched.get("base_usd") or 0.0)
    per_person_base_usd = round(base_usd / party_size, 2)
    subtotal_usd = float(enriched.get("subtotal_usd") if enriched.get("subtotal_usd") is not None else base_usd)
    seasonal_multiplier = float(enriched.get("seasonal_multiplier") if enriched.get("seasonal_multiplier") is not None else 1.0)
    seasonal_delta_usd = round(subtotal_usd - base_usd, 2)
    total_usd = float(enriched.get("total_usd") if enriched.get("total_usd") is not None else subtotal_usd)
    deposit_usd = float(enriched.get("deposit_usd") or 0.0)
    balance_usd = round(max(0.0, total_usd - deposit_usd), 2)
    enriched.update(
        {
            "party_size": party_size,
            "base_usd": base_usd,
            "per_person_base_usd": per_person_base_usd,
            "subtotal_usd": subtotal_usd,
            "seasonal_multiplier": seasonal_multiplier,
            "seasonal_delta_usd": seasonal_delta_usd,
            "total_usd": total_usd,
            "deposit_usd": deposit_usd,
            "balance_usd": balance_usd,
        }
    )
    return enriched


def render_proposal_html(
    case: "SafariCase",
    package: dict[str, Any],
    pricing: PriceCalculatorOutput | AdjustedPricing,
    version: int,
    accept_url: str,
    *,
    company_logo_url: str | None = None,
    company_name: str = "Big Ten Safaris",
    assigned_specialist: str | None = None,
    follow_up: dict[str, Any] | None = None,
    pdf_url: str | None = None,
) -> str:
    """Render the client-facing proposal HTML artifact via `proposal.html.j2`.

    Pure with respect to the filesystem template (no network/DB I/O) so it
    is trivially unit-testable and reusable from both the ADK tool
    (`generate_proposal`/`update_proposal`) and the FastAPI internal route
    that actually stores the resulting artifact.

    Args:
        case: The `SafariCase` the proposal is for (used for the client's
            name greeting).
        package: The full catalogue package dict (name, tier, lodges, parks,
            includes, etc — see `app/profiles/tour_catalogue.json`).
        pricing: The (optionally discount-adjusted) itemised price quote.
        version: The proposal version number being rendered (1-indexed).
        accept_url: The client-action webhook / accept-and-reserve URL for
            the "Reserve my safari" call-to-action button.

    Returns:
        A self-contained HTML string (inline CSS, no external image/network
        dependencies) suitable for storing as an artifact and serving as-is.
    """
    pricing_dict = _enrich_pricing_view(
        pricing.model_dump() if hasattr(pricing, "model_dump") else dict(pricing)
    )
    client_name = case.client.name if case.client and case.client.name else "there"
    extra_nights = int(pricing_dict.get("extra_nights", 0) or 0)
    itinerary = _build_itinerary(package, extra_nights=extra_nights)
    hero_image_url = package.get("hero_image_url") or curated_package_photo_url(package)
    stays = _build_stay_cards(
        package,
        itinerary,
        exclude_urls={hero_image_url} if hero_image_url else None,
    )
    is_deposit_paid = case.current_step in {
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
        SafariJourneyStep.IN_TRIP,
        SafariJourneyStep.POST_TRIP,
    } or bool(case.payment and case.payment.status in ("paid", "confirmed"))

    raw_travel_date = case.preferences.travel_date if case.preferences else None
    raw_month = (
        (case.preferences.travel_month if case.preferences else None)
        or pricing_dict.get("month")
        or package.get("travel_month")
    )
    if raw_travel_date is not None:
        travel_date_label = raw_travel_date.strftime("%b %d, %Y")
    elif raw_month:
        mk = str(raw_month).strip().lower()[:3]
        travel_date_label = _MONTH_NAMES.get(mk, str(raw_month).strip().capitalize())
    else:
        travel_date_label = "Flexible Dates"

    includes_raw = list(package.get("includes", []) or [])
    excludes_raw = list(package.get("excludes", []) or [])
    includes_display = [_format_inclusion_label(item) for item in includes_raw if str(item).strip()]
    excludes_display = [_format_inclusion_label(item) for item in excludes_raw if str(item).strip()]
    route_stops = _build_route_summary(itinerary, package)

    template = templates_env().get_template("proposal.html.j2")
    return template.render(
        client_name=client_name,
        package=package,
        package_name=package.get("name"),
        pricing=pricing_dict,
        itinerary=itinerary,
        stays=stays,
        includes=includes_raw,
        excludes=excludes_raw,
        includes_display=includes_display,
        excludes_display=excludes_display,
        route_stops=route_stops,
        version=version,
        generated_at=datetime.now(timezone.utc).strftime("%B %d, %Y"),
        accept_url=accept_url,
        pdf_url=pdf_url,
        assigned_specialist=assigned_specialist,
        follow_up=follow_up,
        is_deposit_paid=is_deposit_paid,
        travel_date_label=travel_date_label,
        maps_places=package.get("maps_places"),
        hero_image_url=hero_image_url,
        company_logo_url=company_logo_url,
        company_name=company_name,
    )


# ---------------------------------------------------------------------------
# ADK tools: generate_proposal / update_proposal
# ---------------------------------------------------------------------------


class GenerateProposalInput(BaseModel):
    """Input for `generate_proposal`."""

    package_id: str = Field(
        description="Catalogue package id to propose, e.g. from match_packages."
    )
    case_id: str | None = Field(
        default=None,
        description="Case id to generate the proposal for; defaults to the session's case.",
    )
    party_size: int | None = Field(default=None, description="Number of travelers.")
    month: str | None = Field(default=None, description="Travel month, e.g. 'jul'.")
    adjustments: ProposalAdjustments | None = Field(
        default=None,
        description="Optional capped discount and approved proposal additions; extra nights are unsupported.",
    )


class UpdateProposalInput(BaseModel):
    """Input for `update_proposal`."""

    case_id: str | None = Field(
        default=None,
        description="Case id whose proposal to revise; defaults to the session's case.",
    )
    changes: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Fields to change from the previous proposal version, e.g. "
            "{'package_id': ..., 'party_size': ..., 'month': ..., "
            "'adjustments': {'discount_pct': 15}}. Omitted fields keep their "
            "previous value."
        ),
    )


class ProposalToolOutput(BaseModel):
    """Result of a Zuri proposal intent in either delivery mode."""

    status: str = "sent"
    message: str | None = None
    document_id: str | None = None
    proposal_version: int | None = None
    url: str | None = Field(
        default=None, description="Exact-revision view URL when the proposal has been sent."
    )
    assigned_specialist: str | None = Field(
        default=None,
        description=(
            "Display name of the human safari specialist assigned to this case (Feature 1), "
            "e.g. 'Sarah M.'. Mention them by first name in your reply so the client knows a "
            "real person is curating their trip. None when no specialist is configured."
        ),
    )
    follow_up: dict[str, Any] | None = Field(
        default=None,
        description=(
            "The 'What to Expect' value-add card (Feature 5): weather for the travel month "
            "in the primary park, packing tips, and a 'Did you know?' fact. Summarise it in "
            "your reply so the client knows what to expect on the ground."
        ),
    )
    discount_pct_requested: float | None = Field(
        default=None, description="Discount percentage requested for this proposal."
    )
    discount_pct_applied: float | None = Field(
        default=None, description="Discount percentage actually applied to this proposal."
    )
    discount_pct_cap: float | None = Field(
        default=None, description="Effective company-policy or staff-approved discount cap."
    )
    discount_capped: bool | None = Field(
        default=None,
        description=(
            "Whether the requested discount exceeded the effective cap. Never tell the client "
            "a higher discount than discount_pct_applied."
        ),
    )


async def generate_proposal(
    input: GenerateProposalInput, tool_context: "ToolContext"
) -> ProposalToolOutput:
    """Generate and send a new safari proposal for the client.

    Call this once you and the client have settled on a specific catalogue
    package (from `match_packages`) and have enough of party size/month to
    price it. This renders a proposal HTML artifact, stores it, appends a new
    `ProposalRecord` version, and moves the case from QUALIFYING to
    PROPOSAL_SENT — after this call the case is in the idle gate and waits
    for the client to respond.

    Args:
        input: The package, optional party size/month, and optional capped
            discount/proposal-addition adjustments.
        tool_context: ADK tool context; `case_id` defaults to session state.

    Returns:
        `ProposalToolOutput` with the new proposal version, its tokenized view
        URL, the assigned specialist's display name (Feature 1 — mention them by
        first name so the client knows a real person is curating their trip), and
        the "What to Expect" value-add card (Feature 5 — summarise it briefly).
    """
    case_id = input.case_id or case_id_from_context(tool_context)
    payload: dict[str, Any] = {"package_id": input.package_id}
    if input.party_size is not None:
        payload["party_size"] = input.party_size
    if input.month is not None:
        payload["month"] = input.month
    if input.adjustments is not None:
        payload["adjustments"] = input.adjustments.model_dump()

    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/proposals", json=payload, timeout=120.0
    )
    if body.get("status") == "draft":
        return ProposalToolOutput(
            status="draft",
            message=(
                "I've prepared a structured safari proposal for our safari specialist to review. "
                "They'll confirm the details before anything is sent."
            ),
            document_id=body.get("document_id"),
            discount_pct_requested=body.get("discount_pct_requested"),
            discount_pct_applied=body.get("discount_pct_applied"),
            discount_pct_cap=body.get("discount_pct_cap"),
            discount_capped=body.get("discount_capped"),
        )
    return ProposalToolOutput(
        status="sent",
        message="Your safari proposal is ready and has been sent to you.",
        proposal_version=body.get("proposal_version"),
        url=body.get("url"),
        assigned_specialist=body.get("assigned_specialist"),
        follow_up=body.get("follow_up"),
        discount_pct_requested=body.get("discount_pct_requested"),
        discount_pct_applied=body.get("discount_pct_applied"),
        discount_pct_cap=body.get("discount_pct_cap"),
        discount_capped=body.get("discount_capped"),
    )


async def update_proposal(
    input: UpdateProposalInput, tool_context: "ToolContext"
) -> ProposalToolOutput:
    """Revise the client's existing proposal with the requested changes.

    Call this during negotiation when the client asks for something
    different (a different package or a discount within policy, for example).
    This renders and stores a new proposal version on top of the previous one
    — proposals are append-only, so nothing is lost — and keeps the case in
    NEGOTIATING. Extra nights require a salesperson escalation. If a requested
    discount exceeds policy, call `notify_salesperson` instead of (or in
    addition to) this tool.

    After a human resolves a non-financial escalation (e.g. approves a bespoke
    activity, a complimentary upgrade, or a custom arrangement outside the
    catalogue), pass a short client-facing description of what was granted via
    `changes = {"adjustments": {"included_addons": ["..."]}}` so it actually
    appears on the client's rendered proposal (in the "Additional arrangements"
    section) — not just in the internal escalation resolution note.

    Args:
        input: The case id (defaults to the session's case) and a dict of
            fields to change relative to the previous proposal version.
        tool_context: ADK tool context; `case_id` defaults to session state.

    Returns:
        `ProposalToolOutput` with the new proposal version, its tokenized view
        URL, the assigned specialist's display name (Feature 1), and the "What
        to Expect" value-add card (Feature 5) — both re-derived for the revised
        proposal.
    """
    case_id = input.case_id or case_id_from_context(tool_context)
    body = await internal_request(
        "POST",
        f"/internal/cases/{case_id}/proposals",
        json={"changes": input.changes},
        timeout=120.0,
    )
    if body.get("status") == "draft":
        return ProposalToolOutput(
            status="draft",
            message=(
                "I've prepared a structured safari proposal for our safari specialist to review. "
                "They'll confirm the details before anything is sent."
            ),
            document_id=body.get("document_id"),
            discount_pct_requested=body.get("discount_pct_requested"),
            discount_pct_applied=body.get("discount_pct_applied"),
            discount_pct_cap=body.get("discount_pct_cap"),
            discount_capped=body.get("discount_capped"),
        )
    return ProposalToolOutput(
        status="sent",
        message="Your safari proposal is ready and has been sent to you.",
        proposal_version=body.get("proposal_version"),
        url=body.get("url"),
        assigned_specialist=body.get("assigned_specialist"),
        follow_up=body.get("follow_up"),
        discount_pct_requested=body.get("discount_pct_requested"),
        discount_pct_applied=body.get("discount_pct_applied"),
        discount_pct_cap=body.get("discount_pct_cap"),
        discount_capped=body.get("discount_capped"),
    )


def render_proposal_revision_html(
    *,
    client_name: str | None,
    revision: dict[str, Any],
    accept_url: str,
    premium: bool = False,
    company_logo_url: str | None = None,
    company_name: str = "Big Ten Safaris",
    assigned_specialist: str | None = None,
    follow_up: dict[str, Any] | None = None,
    pdf_url: str | None = None,
) -> str:
    """Render only a persisted immutable revision snapshot.

    This is intentionally separate from legacy compatibility rendering. No
    mutable case, catalogue, or pricing lookup occurs after a revision exists.
    """
    content = revision["content"]
    pricing = revision["pricing"]
    package = dict(content.get("package_snapshot") or {})
    package["name"] = content["title"]
    package["includes"] = content.get("includes", [])
    package["excludes"] = content.get("excludes", [])
    by_id, by_name = _index_lodge_media(package)
    itinerary = []
    for idx, day in enumerate(content.get("itinerary", [])):
        lodge_name = str(day.get("lodge_name") or "").strip()
        location = str(day.get("location") or "").strip()
        lodge_id = str(day.get("lodge_id") or "").strip() or None
        lodge_hero = (
            day.get("lodge_hero_image_url")
            or (by_id.get(lodge_id) if lodge_id else None)
            or (by_name.get(lodge_name.lower()) if lodge_name else None)
            or curated_lodge_photo_url(lodge_name or location, location, index=idx)
        )
        itinerary.append(
            {
                "day_range": f"Day {day['day_number']}",
                "park": location,
                "lodge_name": lodge_name,
                "nights": 1,
                "extra_nights": 0,
                "headline": day["headline"],
                "description": day["description"],
                "meals": day.get("meals", []),
                "lodge_hero_image_url": lodge_hero,
            }
        )
    resolved_hero = package.get("hero_image_url") or curated_package_photo_url(package)
    stays = _build_stay_cards(
        package,
        itinerary,
        exclude_urls={resolved_hero} if resolved_hero else None,
    )
    enriched_lodges = [
        {
            **lodge,
            "hero_image_url": (
                lodge.get("hero_image_url")
                or curated_lodge_photo_url(str(lodge.get("name") or ""), str(lodge.get("park") or ""), index=idx)
            ),
        }
        for idx, lodge in enumerate(package.get("lodges", []) or [])
        if isinstance(lodge, dict)
    ]
    if enriched_lodges:
        package["lodges"] = enriched_lodges
    party_size = max(pricing.get("inputs", {}).get("party_size", 1), 1)
    subtotal_minor = pricing.get("subtotal_minor") or pricing["total_minor"]
    subtotal_usd = subtotal_minor / 100
    base_usd = subtotal_usd
    discounts_minor = abs(pricing.get("discounts_minor", 0))
    discount_usd = discounts_minor / 100
    discount_pct = round(discount_usd / subtotal_usd * 100, 1) if subtotal_usd > 0 else 0.0

    pricing_view = _enrich_pricing_view(
        {
            **dict(pricing),
            "base_usd": base_usd,
            "seasonal_multiplier": 1.0,
            "subtotal_usd": subtotal_usd,
            "total_usd": pricing["total_minor"] / 100,
            "deposit_usd": (pricing.get("deposit_minor") or 0) / 100,
            "deposit_pct": float(pricing.get("deposit_pct", "30") or "30"),
            "discount_usd": discount_usd,
            "discount_pct_applied": discount_pct,
            "extras": [],
            "included_addons": [],
            "party_size": party_size,
        }
    )
    includes_raw = list(content.get("includes", []) or [])
    excludes_raw = list(content.get("excludes", []) or [])
    includes_display = [_format_inclusion_label(item) for item in includes_raw if str(item).strip()]
    excludes_display = [_format_inclusion_label(item) for item in excludes_raw if str(item).strip()]
    route_stops = _build_route_summary(itinerary, package)
    template = templates_env().get_template("proposal_premium.html.j2" if premium else "proposal.html.j2")
    return template.render(
        client_name=client_name or "there",
        package=package,
        package_name=content["title"],
        pricing=pricing_view,
        itinerary=itinerary,
        stays=stays,
        includes=includes_raw,
        excludes=excludes_raw,
        includes_display=includes_display,
        excludes_display=excludes_display,
        route_stops=route_stops,
        version=revision["sequence"],
        generated_at=revision.get("created_at", ""),
        accept_url=accept_url,
        pdf_url=pdf_url,
        assigned_specialist=assigned_specialist,
        follow_up=follow_up,
        is_deposit_paid=False,
        travel_date_label="Flexible Dates",
        maps_places=package.get("maps_places"),
        hero_image_url=resolved_hero,
        company_logo_url=company_logo_url,
        company_name=company_name,
    )


def render_proposal_premium_html(
    case: "SafariCase",
    package: dict[str, Any],
    version: int,
    accept_url: str,
    *,
    company_logo_url: str | None = None,
    company_name: str = "Big Ten Safaris",
    assigned_specialist: str | None = None,
) -> str:
    """Render the PREMIUM client-facing proposal HTML via `proposal_premium.html.j2`.

    Same contract as `render_proposal_html`, but uses the Skills/Nueform-inspired
    luxury template. Deliberately excludes ALL pricing data — no dollar amounts,
    no deposit, no seasonal adjustments. Designed for PDF export via WeasyPrint.

    Args:
        case: The `SafariCase` (used for the client name greeting).
        package: The full catalogue package dict.
        version: Proposal version number (1-indexed).
        accept_url: The "Reserve my safari" CTA URL.

    Returns:
        A self-contained HTML string (inline CSS, no external dependencies).
    """
    client_name = case.client.name if case.client and case.client.name else "there"
    itinerary = _build_itinerary(package)
    enriched_lodges = [
        {
            **lodge,
            "hero_image_url": (
                lodge.get("hero_image_url")
                or curated_lodge_photo_url(str(lodge.get("name") or ""), str(lodge.get("park") or ""), index=idx)
            ),
        }
        for idx, lodge in enumerate(package.get("lodges", []) or [])
        if isinstance(lodge, dict)
    ]
    pkg_view = {**package, "lodges": enriched_lodges} if enriched_lodges else package
    resolved_hero = package.get("hero_image_url") or curated_package_photo_url(package)
    stays = _build_stay_cards(
        pkg_view,
        itinerary,
        exclude_urls={resolved_hero} if resolved_hero else None,
    )
    includes_raw = list(package.get("includes", []) or [])
    excludes_raw = list(package.get("excludes", []) or [])
    includes_display = [_format_inclusion_label(item) for item in includes_raw if str(item).strip()]
    excludes_display = [_format_inclusion_label(item) for item in excludes_raw if str(item).strip()]
    route_stops = _build_route_summary(itinerary, pkg_view)

    template = templates_env().get_template("proposal_premium.html.j2")
    return template.render(
        client_name=client_name,
        package=pkg_view,
        package_name=package.get("name"),
        itinerary=itinerary,
        stays=stays,
        includes=includes_raw,
        excludes=excludes_raw,
        includes_display=includes_display,
        excludes_display=excludes_display,
        route_stops=route_stops,
        assigned_specialist=assigned_specialist,
        version=version,
        generated_at=datetime.now(timezone.utc).strftime("%B %d, %Y"),
        accept_url=accept_url,
        maps_places=package.get("maps_places"),
        hero_image_url=resolved_hero,
        company_logo_url=company_logo_url,
        company_name=company_name,
    )


def make_local_weasyprint_fetcher():
    """Return a WeasyPrint URLFetcher that resolves local static & admin media on disk."""
    import mimetypes  # noqa: PLC0415
    from urllib.parse import urlparse  # noqa: PLC0415
    import weasyprint  # noqa: PLC0415

    repo_root = Path(__file__).resolve().parent.parent.parent
    static_landing_dirs = (
        repo_root / "app" / "static" / "client-portal" / "landing",
        repo_root / "frontend" / "client-portal" / "public" / "landing",
    )
    local_admin_media_root = repo_root / "local_artifacts" / "safari" / "admin"

    class _LocalAwareFetcher(weasyprint.URLFetcher):
        def fetch(self, url, headers=None):  # type: ignore[override]
            parsed = urlparse(url)
            if parsed.path.startswith("/client/landing/"):
                filename = Path(parsed.path).name
                if filename and filename == parsed.path.split("/")[-1]:
                    for directory in static_landing_dirs:
                        candidate = directory / filename
                        if candidate.is_file():
                            mime, _ = mimetypes.guess_type(candidate.name)
                            return weasyprint.urls.URLFetcherResponse(
                                url,
                                body=candidate.read_bytes(),
                                headers={"Content-Type": mime or "image/webp"},
                            )
            elif parsed.path.startswith("/api/admin/media/") and parsed.path.endswith("/file"):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) == 5:
                    asset_id = parts[3]
                    if asset_id.isalnum() and local_admin_media_root.exists():
                        for candidate in local_admin_media_root.glob(f"*/*/media/{asset_id}.*"):
                            if candidate.is_file():
                                mime, _ = mimetypes.guess_type(candidate.name)
                                return weasyprint.urls.URLFetcherResponse(
                                    url,
                                    body=candidate.read_bytes(),
                                    headers={"Content-Type": mime or "image/png"},
                                )
            return super().fetch(url, headers=headers)

    return _LocalAwareFetcher()


def proposal_html_to_pdf(html_content: str, base_url: str | None = None) -> bytes:
    """Convert proposal HTML to PDF bytes via WeasyPrint.

    WeasyPrint is imported lazily so importing this module stays light.
    The HTML must be self-contained (all CSS inline, no external deps).
    If base_url is omitted, defaults to PUBLIC_BASE_URL so relative image
    references like /api/admin/media/... resolve cleanly.
    """
    if sys.platform == "darwin":
        _paths = ["/opt/homebrew/lib", "/usr/local/lib"]
        _cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        _p_list = _cur.split(":") if _cur else []
        for _p in _paths:
            if os.path.isdir(_p) and _p not in _p_list:
                _p_list.append(_p)
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(_p_list)

    import weasyprint  # noqa: PLC0415 - lazy import
    from app.settings import get_settings  # noqa: PLC0415

    resolved_base = base_url or get_settings().PUBLIC_BASE_URL or "http://127.0.0.1:8000"
    return weasyprint.HTML(
        string=html_content,
        base_url=resolved_base,
        url_fetcher=make_local_weasyprint_fetcher(),
    ).write_pdf()


__all__ = [
    "AdjustedPricing",
    "GenerateProposalInput",
    "make_local_weasyprint_fetcher",
    "ProposalAdjustments",
    "ProposalToolOutput",
    "UpdateProposalInput",
    "build_what_to_expect",
    "compute_adjusted_pricing",
    "generate_proposal",
    "proposal_html_to_pdf",
    "render_proposal_html",
    "render_proposal_revision_html",
    "render_proposal_premium_html",
    "templates_env",
    "update_proposal",
]
