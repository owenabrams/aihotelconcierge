"""Task 5 regressions for proposal mode and immutable structured inputs."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.proposal_pricing import ProposalPricingError, calculate_pricing
from app.proposal_schema import ProposalDraftPayload
from app.proposal_workflow import ProposalWorkflowError, effective_creation_mode, published_package_days


def _package() -> dict:
    return {
        "id": "pkg", "name": "Complete safari", "itinerary_status": "published",
        "itinerary": [
            {"id": 1, "day_number": 1, "headline": "Arrival", "location": "Arusha", "description": "Meet your specialist"},
            {"id": 2, "day_number": 2, "headline": "Game drive", "location": "Serengeti", "description": "Morning drive"},
        ],
    }


def test_effective_mode_defaults_automatic_and_never_invents_days() -> None:
    assert effective_creation_mode(None) == "automatic_zuri"
    assert effective_creation_mode("unknown") == "automatic_zuri"
    assert effective_creation_mode("operator_review") == "operator_review"
    assert published_package_days(_package()) == _package()["itinerary"]
    incomplete = _package()
    incomplete["itinerary"] = incomplete["itinerary"][:1]
    incomplete["itinerary"][0]["day_number"] = 2
    with pytest.raises(ProposalWorkflowError, match="contiguous"):
        published_package_days(incomplete)


def test_rich_text_rejects_xss_and_unsafe_links() -> None:
    base = {
        "content": {"title": "Trip", "summary": "Summary"},
        "pricing": {"currency": "USD", "total_minor": 100},
        "presentation": {"template_key": "timeline"},
    }
    bad_html = {**base, "content": {**base["content"], "sections": [{"key": "notes", "heading": "Notes", "blocks": [{"kind": "copy", "rich_text": [{"type": "script", "content": []}]}]}]}}
    with pytest.raises(ValidationError, match="not allowed"):
        ProposalDraftPayload.model_validate(bad_html)
    bad_link = {**base, "content": {**base["content"], "sections": [{"key": "notes", "heading": "Notes", "blocks": [{"kind": "copy", "rich_text": [{"type": "link", "attrs": {"href": "javascript:alert(1)"}, "content": [{"type": "text", "text": "Click"}]}]}]}]}}
    with pytest.raises(ValidationError, match="unsafe"):
        ProposalDraftPayload.model_validate(bad_link)


def test_decimal_minor_unit_pricing_is_deterministic() -> None:
    result = calculate_pricing(
        currency="USD", base=Decimal("100.005"), fees=[("Park fee", "1.005")],
        discounts=[("Courtesy", "2.00")], deposit_pct="30",
    )
    assert result.subtotal_minor == 10001
    assert result.fees_minor == 101
    assert result.discounts_minor == -200
    assert result.total_minor == 9902
    assert result.deposit_minor == 2971
    with pytest.raises(ProposalPricingError, match="cannot exceed"):
        calculate_pricing(currency="USD", base="1", discounts=[("Too much", "2")])
