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
"""Tests for `app/tools/proposal_generator.py` (Task 5).

Covers:
- `render_proposal_html` renders real catalogue package data into HTML
  (client name, package name, itinerary, pricing, accept CTA all present);
- `compute_adjusted_pricing` caps a requested discount at `MAX_DISCOUNT_PCT`;
- `app.live_safari.make_proposal_token` / `verify_proposal_token` roundtrip
  and reject a tampered token (imported here since the token helpers live in
  `app/live_safari.py` per plan §2.4, but proposal rendering — this module —
  is what actually uses them end to end).
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.live_safari import make_proposal_token, verify_proposal_token
from app.state_schema import ClientProfile, SafariCase
from app.tools import _internal_client, package_matcher, proposal_generator
from app.tools.catalogue_tools import price_calculator
from app.tools.package_matcher import get_package
from app.tools.proposal_generator import (
    GenerateProposalInput,
    ProposalAdjustments,
    UpdateProposalInput,
    _build_itinerary,
    compute_adjusted_pricing,
    generate_proposal,
    render_proposal_html,
    render_proposal_premium_html,
    update_proposal,
)


@pytest.fixture(autouse=True)
def _static_catalogue_for_unit_rendering():
    """Unit rendering intentionally exercises the immutable legacy JSON fixture."""
    package_matcher.clear_db_catalogue()
    package_matcher.reset_catalogue_path()
    yield
    package_matcher.clear_db_catalogue()


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _patched_internal_request(monkeypatch, expected_path, response_json, expected_body=None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == expected_path
        if expected_body is not None:
            assert json.loads(request.content) == expected_body
        return httpx.Response(200, json=response_json)

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(proposal_generator, "internal_request", fake_internal_request)


def _make_case(**overrides) -> SafariCase:
    defaults = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


async def test_render_proposal_html_with_real_catalogue_package() -> None:
    package = get_package("tz-serengeti-budget-camping-6d")
    assert package is not None

    pricing = await price_calculator(package["id"], party_size=2, month="jul")
    case = _make_case()

    html = render_proposal_html(
        case, package, pricing, version=1, accept_url="https://example.com/accept/abc"
    )

    assert case.client.name in html
    assert package["name"] in html
    assert "Reserve my safari" in html
    assert "https://example.com/accept/abc" in html
    assert "version 1" in html.lower() or "v1" in html.lower()
    # Every lodge in the package appears somewhere in the rendered itinerary/lodge cards.
    for lodge in package["lodges"]:
        assert lodge["name"] in html


def test_proposal_templates_use_africa_wide_fallback_copy() -> None:
    package = {"tier": "classic", "parks": [], "lodges": [], "includes": [], "excludes": []}
    case = _make_case()
    pricing = {
        "party_size": 2,
        "base_usd": 1000,
        "seasonal_multiplier": 1,
        "subtotal_usd": 1000,
        "extras": [],
        "total_usd": 1000,
        "deposit_usd": 300,
        "discount_usd": 0,
    }

    standard = render_proposal_html(case, package, pricing, version=1, accept_url="https://x/accept")
    premium = render_proposal_premium_html(case, package, version=1, accept_url="https://x/accept")

    assert "African safari itinerary" in standard
    assert "Your African Safari" in premium
    assert "personalised East Africa safari itinerary" not in standard
    assert "Your East Africa Safari" not in premium


async def test_render_proposal_html_shows_discount_line_when_adjusted() -> None:
    package = get_package("tz-serengeti-budget-camping-6d")
    pricing = await price_calculator(package["id"], party_size=2, month="jul")
    adjusted = compute_adjusted_pricing(pricing, ProposalAdjustments(discount_pct=5))
    case = _make_case()

    html = render_proposal_html(case, package, adjusted, version=2, accept_url="https://x/accept")

    assert "Discount" in html
    assert f"{adjusted.discount_pct_applied}%" in html


async def test_render_proposal_html_shows_included_addons_when_present() -> None:
    """Non-financial escalation resolutions must actually render on the proposal.

    Regression test for the gap where `ProposalAdjustments.notes` was accepted
    as API input but never surfaced anywhere on the client-facing proposal —
    `included_addons` is the structured, renderable replacement.
    """
    package = get_package("tz-serengeti-budget-camping-6d")
    pricing = await price_calculator(package["id"], party_size=2, month="jul")
    adjusted = compute_adjusted_pricing(
        pricing,
        ProposalAdjustments(included_addons=["Complimentary private game drive on your final day"]),
    )
    case = _make_case()

    html = render_proposal_html(case, package, adjusted, version=3, accept_url="https://x/accept")

    assert "Additional arrangements" in html
    assert "Complimentary private game drive on your final day" in html


async def test_render_proposal_html_omits_additional_arrangements_when_empty() -> None:
    package = get_package("tz-serengeti-budget-camping-6d")
    pricing = await price_calculator(package["id"], party_size=2, month="jul")
    adjusted = compute_adjusted_pricing(pricing, ProposalAdjustments())
    case = _make_case()

    html = render_proposal_html(case, package, adjusted, version=1, accept_url="https://x/accept")

    assert "Additional arrangements" not in html


def test_compute_adjusted_pricing_carries_included_addons_through_unchanged() -> None:
    from app.tools.catalogue_tools import PriceCalculatorOutput

    pricing = PriceCalculatorOutput(
        package_id="pkg", party_size=2, month="jul", base_usd=1000.0,
        seasonal_multiplier=1.0, subtotal_usd=1000.0, extras=[], total_usd=1000.0,
        deposit_pct=30.0, deposit_usd=300.0,
    )
    adjustments = ProposalAdjustments(included_addons=["Waived park-entry fee for one extra day"])
    adjusted = compute_adjusted_pricing(pricing, adjustments)

    assert adjusted.included_addons == ["Waived park-entry fee for one extra day"]
    # No pricing impact — addons are non-financial by definition.
    assert adjusted.total_usd == 1000.0


def test_compute_adjusted_pricing_caps_discount_at_policy_max() -> None:
    from app.tools.catalogue_tools import PriceCalculatorOutput

    pricing = PriceCalculatorOutput(
        package_id="pkg",
        party_size=2,
        month="jul",
        base_usd=1000.0,
        seasonal_multiplier=1.0,
        subtotal_usd=1000.0,
        extras=[],
        total_usd=1000.0,
        deposit_pct=30.0,
        deposit_usd=300.0,
    )

    result = compute_adjusted_pricing(
        pricing, ProposalAdjustments(discount_pct=50), max_discount_pct=10
    )

    assert result.discount_pct_requested == 50
    assert result.discount_pct_applied == 10
    assert result.discount_pct_cap == 10
    assert result.discount_capped is True
    assert result.discount_usd == pytest.approx(100.0)
    assert result.total_usd == pytest.approx(900.0)
    assert result.deposit_usd == pytest.approx(900.0 * 0.30)


def test_compute_adjusted_pricing_no_adjustments_is_a_noop() -> None:
    from app.tools.catalogue_tools import PriceCalculatorOutput

    pricing = PriceCalculatorOutput(
        package_id="pkg",
        party_size=1,
        month="jul",
        base_usd=500.0,
        seasonal_multiplier=1.0,
        subtotal_usd=500.0,
        extras=[],
        total_usd=500.0,
        deposit_pct=30.0,
        deposit_usd=150.0,
    )

    result = compute_adjusted_pricing(pricing, None)

    assert result.discount_pct_applied == 0
    assert result.discount_capped is False
    assert result.total_usd == pytest.approx(500.0)
    assert result.deposit_usd == pytest.approx(150.0)


def test_compute_adjusted_pricing_rejects_extra_night_mutation() -> None:
    """Extra nights require a human because authored days are immutable."""
    from app.tools.catalogue_tools import PriceCalculatorOutput

    pricing = PriceCalculatorOutput(
        package_id="pkg", party_size=2, month="jul", base_usd=1000.0,
        seasonal_multiplier=1.0, subtotal_usd=1000.0, extras=[], total_usd=1000.0,
        deposit_pct=30.0, deposit_usd=300.0,
    )
    with pytest.raises(ValueError, match="operator-authored itinerary"):
        compute_adjusted_pricing(pricing, ProposalAdjustments(extra_nights=2))


def test_build_itinerary_preserves_exact_authored_days_without_gap_filling() -> None:
    package = {
        "itinerary_status": "published",
        "itinerary": [
            {
                "day_number": 1,
                "headline": "Arrival",
                "location": "Arusha",
                "description": "Meet the team",
                "meals": [],
            },
            {
                "day_number": 2,
                "headline": "Game drive",
                "location": "Serengeti",
                "description": "Morning drive",
                "meals": ["breakfast"],
            },
        ],
        "lodges": [],
    }
    itinerary = _build_itinerary(package)
    assert [day["day_range"] for day in itinerary] == ["Day 1", "Day 2"]
    assert [day["headline"] for day in itinerary] == ["Arrival", "Game drive"]


def test_build_itinerary_rejects_extra_night_mutation() -> None:
    with pytest.raises(ValueError, match="operator-authored itinerary"):
        _build_itinerary({"itinerary_status": "published", "itinerary": []}, extra_nights=1)


def test_build_itinerary_does_not_render_draft_authored_days() -> None:
    package = {
        "itinerary_status": "draft",
        "itinerary": [{"day_number": 1, "headline": "Unpublished draft"}],
        "lodges": [],
    }

    assert _build_itinerary(package) == []


def test_proposal_token_roundtrip_and_tamper_detection() -> None:
    token = make_proposal_token("case-123", 1, secret="test-secret")
    assert verify_proposal_token("case-123", 1, token, secret="test-secret") is True

    # Wrong version.
    assert verify_proposal_token("case-123", 2, token, secret="test-secret") is False
    # Wrong case id.
    assert verify_proposal_token("case-999", 1, token, secret="test-secret") is False
    # Tampered token.
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
    assert verify_proposal_token("case-123", 1, tampered, secret="test-secret") is False
    # Wrong secret.
    assert verify_proposal_token("case-123", 1, token, secret="different-secret") is False


async def test_generate_proposal_tool_posts_to_internal_api(monkeypatch) -> None:
    case_id = "case-42"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/proposals",
        {"proposal_version": 1, "url": "https://x/api/proposals/case-42/1?t=abc"},
        expected_body={"package_id": "tz-serengeti-budget-camping-6d"},
    )

    result = await generate_proposal(
        GenerateProposalInput(package_id="tz-serengeti-budget-camping-6d"),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.proposal_version == 1
    assert result.url.endswith("t=abc")


async def test_generate_proposal_tool_returns_discount_details(monkeypatch) -> None:
    case_id = "case-discount"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/proposals",
        {
            "proposal_version": 1,
            "url": "https://x/api/proposals/case-discount/1?t=abc",
            "discount_pct_requested": 15,
            "discount_pct_applied": 10,
            "discount_pct_cap": 10,
            "discount_capped": True,
        },
    )

    result = await generate_proposal(
        GenerateProposalInput(
            package_id="tz-serengeti-budget-camping-6d",
            adjustments=ProposalAdjustments(discount_pct=15),
        ),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.discount_pct_requested == 15
    assert result.discount_pct_applied == 10
    assert result.discount_pct_cap == 10
    assert result.discount_capped is True


async def test_update_proposal_tool_posts_changes(monkeypatch) -> None:
    case_id = "case-43"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/proposals",
        {"proposal_version": 2, "url": "https://x/api/proposals/case-43/2?t=def"},
        expected_body={"changes": {"adjustments": {"discount_pct": 5}}},
    )

    result = await update_proposal(
        UpdateProposalInput(changes={"adjustments": {"discount_pct": 5}}),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.proposal_version == 2
