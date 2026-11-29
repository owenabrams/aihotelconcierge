"""Mode-aware proposal intent helpers shared by Zuri and staff routes."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.proposal_pricing import calculate_pricing
from app.proposal_schema import ProposalDraftPayload
from app.tools.proposal_generator import ProposalAdjustments, compute_adjusted_pricing
from app.tools.catalogue_tools import PriceCalculatorOutput


class ProposalWorkflowError(ValueError):
    """A safe rejection of an invalid proposal intent."""


def effective_creation_mode(value: str | None) -> str:
    """Resolve null/legacy settings once for a new proposal intent."""
    return "operator_review" if value == "operator_review" else "automatic_zuri"


def published_package_days(package: dict[str, Any]) -> list[dict[str, Any]]:
    """Copy complete published authored days without filling or inventing them."""
    days = package.get("itinerary")
    if package.get("itinerary_status") != "published" or not isinstance(days, list) or not days:
        raise ProposalWorkflowError("package itinerary is not published")
    copied = deepcopy(days)
    numbers = [day.get("day_number") for day in copied]
    if numbers != list(range(1, len(copied) + 1)):
        raise ProposalWorkflowError("package itinerary must contain complete contiguous published days")
    return copied


def payload_from_published_package(
    package: dict[str, Any],
    base_pricing: PriceCalculatorOutput,
    adjustments: ProposalAdjustments | None,
    *,
    max_discount_pct: float | None = None,
) -> ProposalDraftPayload:
    """Build a structured draft from immutable package inputs and server pricing."""
    days = published_package_days(package)
    adjusted = compute_adjusted_pricing(
        base_pricing, adjustments, max_discount_pct=max_discount_pct
    )
    discounts = []
    if adjusted.discount_usd:
        discounts.append((f"Discount ({adjusted.discount_pct_applied}%)", adjusted.discount_usd))
    price = calculate_pricing(
        currency="USD",
        base=adjusted.total_usd + adjusted.discount_usd,
        discounts=discounts,
        deposit_pct=adjusted.deposit_pct,
        inputs={
            "package_id": package.get("id"), "party_size": adjusted.party_size,
            "month": adjusted.month, "package_revision": package.get("itinerary_revision"),
        },
    )
    itinerary = []
    for day in days:
        if not all(isinstance(day.get(field), str) and day[field].strip() for field in ("headline", "location", "description")):
            raise ProposalWorkflowError("published package days must include complete client-visible fields")
        itinerary.append({
            "id": f"package-day-{day.get('id', day['day_number'])}",
            "day_number": day["day_number"],
            "headline": day["headline"],
            "location": day["location"],
            "description": day["description"],
            "lodge_id": day.get("lodge_id"),
            "lodge_name": day.get("lodge_name"),
            "meals": day.get("meals") or [],
        })
    package_name = package.get("name")
    if not isinstance(package_name, str) or not package_name.strip():
        raise ProposalWorkflowError("published package must have a name")
    return ProposalDraftPayload.model_validate({
        "content": {
            "title": package_name,
            "summary": package_name,
            "itinerary": itinerary,
            "includes": package.get("includes") or [],
            "excludes": package.get("excludes") or [],
            "package_snapshot": deepcopy(package),
        },
        "pricing": price.model_dump(mode="json"),
        "presentation": {"template_key": "timeline"},
    })


def classify_change(previous: ProposalDraftPayload | None, current: ProposalDraftPayload) -> str:
    """Classify a draft diff for approval policy without trusting client labels."""
    if previous is None:
        return "material"
    if previous.pricing.model_dump(mode="json") != current.pricing.model_dump(mode="json"):
        return "financial"
    if (
        previous.content.itinerary != current.content.itinerary
        or previous.content.terms != current.content.terms
        or previous.content.validity != current.content.validity
    ):
        return "material"
    return "copy_media_layout"


__all__ = [
    "ProposalWorkflowError", "classify_change", "effective_creation_mode", "payload_from_published_package",
    "published_package_days",
]
