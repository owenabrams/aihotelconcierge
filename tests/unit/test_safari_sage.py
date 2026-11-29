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
"""Unit tests for Safari Sage intake coprocessor and Zuri integration."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.fast_api_app import app
from app.services.safari_sage_engine import (
    MockSafariSageAdapter,
    SafariIntakeTriage,
    SafariSageIntakeEngine,
    Sage2SafariIntakeAdapter,
    evaluate_safari_sage_intake,
    get_safari_sage_engine,
)
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep, TripPreferences
from app.tools.safari_sage_tool import (
    EvaluateSafariIntakeInput,
    EvaluateSafariIntakeOutput,
    evaluate_safari_intake,
)


@pytest.mark.asyncio
async def test_mock_safari_sage_extraction_basic():
    """Verify that MockSafariSageAdapter reliably extracts party, budget, month, duration, and tier."""
    adapter = MockSafariSageAdapter()
    msg = (
        "My wife and I want to celebrate our 10th anniversary with a safari in Uganda "
        "and Tanzania next August for 10 days. Our total budget is around $12,000. "
        "We're looking for luxury lodges and definitely want to see mountain gorillas."
    )
    triage = await adapter.evaluate(msg)

    assert isinstance(triage, SafariIntakeTriage)
    assert triage.party_size == 2
    assert triage.budget_usd == 12000
    assert triage.travel_month == "aug"
    assert triage.duration_days == 10
    assert triage.tier == "luxury"
    assert "Uganda" in triage.destinations or "Tanzania" in triage.destinations
    assert "gorillas" in triage.interests
    assert any("gorilla" in w.lower() for w in triage.wishlist_items)
    assert triage.requires_custom_operator_quote is False
    assert triage.lead_hotness >= 0.8
    assert len(triage.matched_packages) > 0


@pytest.mark.asyncio
async def test_mock_safari_sage_escalation_large_group():
    """Verify that large group sizes (>= 8) trigger custom operator quote escalation."""
    adapter = MockSafariSageAdapter()
    msg = (
        "We have a group of 12 adults from an alumni association planning a 7-day trip "
        "in July with a budget of $20,000. We want to see the Serengeti wildebeest migration."
    )
    triage = await adapter.evaluate(msg)

    assert triage.party_size == 12
    assert triage.travel_month == "jul"
    assert triage.duration_days == 7
    assert triage.requires_custom_operator_quote is True
    assert "12 travelers" in (triage.custom_quote_reason or "")
    assert "great_migration" in triage.interests


@pytest.mark.asyncio
async def test_mock_safari_sage_escalation_charter():
    """Verify that mentions of private aviation / helicopter charter trigger escalation."""
    adapter = MockSafariSageAdapter()
    msg = "Looking for a high-end fly-in safari with a private helicopter charter between camps for 2 people."
    triage = await adapter.evaluate(msg)

    assert triage.party_size == 2
    assert triage.requires_custom_operator_quote is True
    assert "charter" in (triage.custom_quote_reason or "").lower() or "aviation" in (triage.custom_quote_reason or "").lower()


@pytest.mark.asyncio
async def test_sage2_adapter_fallback_on_network_error():
    """Verify Sage2 adapter cascades gracefully to deterministic fallback on network or auth errors."""
    adapter = Sage2SafariIntakeAdapter(
        api_key="invalid_test_key",
        api_url="https://api.levanto.ai/v1/decide_nonexistent_endpoint",
    )
    msg = "Solo traveler looking for a budget camping safari in Kenya for 5 days in September with $1,500."
    triage = await adapter.evaluate(msg)

    assert isinstance(triage, SafariIntakeTriage)
    assert triage.party_size == 1
    assert triage.budget_usd == 1500
    assert triage.travel_month == "sep"
    assert triage.duration_days == 5
    assert triage.tier == "budget"


@pytest.mark.asyncio
async def test_safari_sage_engine_enrich_case():
    """Verify that enrich_case updates case preferences, wishlist, and matches without duplication."""
    engine = get_safari_sage_engine()
    case = SafariCase(
        id="case_test_sage_01",
        user_id="user_test_01",
        current_step=SafariJourneyStep.INQUIRY_RECEIVED,
        client=ClientProfile(name="Sarah Jenkins", email="sarah@example.com"),
        preferences=TripPreferences(interests=["birding"]),
        wishlist=["Sunset game drive"],
    )

    msg = "We are 4 friends with $10,000 budget visiting in June. We want to do a hot air balloon flight."
    updated_case, triage, modified = await engine.enrich_case(case, msg)

    assert modified is True
    assert updated_case.preferences.party_size == 4
    assert updated_case.preferences.budget_usd == 10000
    assert updated_case.preferences.travel_month == "jun"
    assert "birding" in updated_case.preferences.interests
    assert "hot_air_balloon" in updated_case.preferences.interests
    assert "Sunset game drive" in updated_case.wishlist
    assert any("balloon" in w.lower() for w in updated_case.wishlist)
    assert len(updated_case.latest_matches) > 0


@pytest.mark.asyncio
async def test_evaluate_safari_intake_tool():
    """Verify the ADK FunctionTool evaluate_safari_intake output shape and summary."""
    input_data = EvaluateSafariIntakeInput(
        message="2 guests, $8000 total budget, August travel, mountain gorillas in Bwindi."
    )
    result = await evaluate_safari_intake(input_data)

    assert isinstance(result, EvaluateSafariIntakeOutput)
    assert result.party_size == 2
    assert result.budget_usd == 8000
    assert result.travel_month == "aug"
    assert "gorillas" in result.interests
    assert len(result.wishlist_items) > 0
    assert len(result.top_matches) > 0
    assert "Party: 2 traveler(s)" in result.summary
    assert "Budget: $8,000 USD" in result.summary


@pytest.mark.asyncio
async def test_case_creation_with_initial_sage_intake():
    """Verify that creating a case with message/notes immediately enriches preferences via Sage2."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/cases",
            json={
                "name": "David Livingstone",
                "email": "david@livingstone.org",
                "source": "website",
                "message": (
                    "My wife and I want a luxury 7-day safari in Tanzania next October with $14,000 budget. "
                    "We want a hot air balloon over Serengeti."
                ),
            },
        )
        assert resp.status_code == 200
        data = resp.json()["case"]
        assert data["preferences"] is not None
        assert data["preferences"]["party_size"] == 2
        assert data["preferences"]["budget_usd"] == 14000
        assert data["preferences"]["travel_month"] == "oct"
        assert data["preferences"]["duration_days"] == 7
        assert any("balloon" in w.lower() for w in data["wishlist"])
        assert len(data["latest_matches"]) > 0


@pytest.mark.asyncio
async def test_explicit_sage_intake_endpoint():
    """Verify POST /api/cases/{case_id}/sage-intake executes Sage2 discovery and returns triage."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create empty case
        create_resp = await client.post(
            "/api/cases",
            json={"name": "Alice Wonderland", "email": "alice@wonderland.co.uk"},
        )
        assert create_resp.status_code == 200
        case_id = create_resp.json()["case"]["id"]

        # Run Sage2 intake
        intake_resp = await client.post(
            f"/api/cases/{case_id}/sage-intake",
            json={
                "message": "3 travelers, $9,000 budget, September, tree-climbing lions in Ishasha.",
            },
        )
        assert intake_resp.status_code == 200
        result = intake_resp.json()
        assert "triage" in result
        assert "case" in result
        triage = result["triage"]
        assert triage["party_size"] == 3
        assert triage["budget_usd"] == 9000
        assert triage["travel_month"] == "sep"
        assert any("lion" in w.lower() for w in triage["wishlist_items"])

        # Verify case was persisted with new preferences
        get_resp = await client.get(f"/api/cases/{case_id}")
        assert get_resp.status_code == 200
        case_data = get_resp.json()["case"]
        assert case_data["preferences"]["party_size"] == 3
        assert case_data["preferences"]["budget_usd"] == 9000
        assert case_data["preferences"]["travel_month"] == "sep"


@pytest.mark.asyncio
async def test_null_safe_intake_preserves_missing_fields():
    """Pattern A: Unmentioned dimensions stay None and appear in missing_fields rather than fake defaults."""
    input_data = EvaluateSafariIntakeInput(message="We would love to see mountain gorillas in Bwindi.")
    result = await evaluate_safari_intake(input_data)

    assert result.party_size is None
    assert result.budget_usd is None
    assert result.travel_month is None
    assert "party_size" in result.missing_fields
    assert "budget_usd" in result.missing_fields
    assert "travel_month" in result.missing_fields
    assert "destinations" not in result.missing_fields
    assert "Missing (ask client naturally):" in result.summary


@pytest.mark.asyncio
async def test_cumulative_slots_sku_match_and_image_verify():
    """Patterns B, D, E: Cumulative chat slots, conversational SKU lookup, and image verification endpoint."""
    from app.adapters.decision_classifier import extract_decision_slots, match_service_catalog_sku

    slots = extract_decision_slots(
        "My toddler needs a crib and something light from the lake for dinner.",
        history=[{"role": "user", "content": "We are 2 adults arriving next Friday for a Deluxe room."}],
    )
    assert "2 Guests" in slots["Party"]
    assert slots["Arrival"] == "Next Friday"
    assert "Baby Cot" in slots["Room Comfort"]
    assert "Tilapia" in slots["Dining"]

    sku_baby = match_service_catalog_sku("Can we get a place for my baby toddler to sleep?")
    assert sku_baby["sku"] == "baby_cot_setup"
    sku_fish = match_service_catalog_sku("Please send something light from the lake for dinner")
    assert sku_fish["sku"] == "tilapia_fillet"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/sage2/verify-image",
            json={
                "image_base64": "AQID",
                "context_text": "Silverback mountain gorilla in Bwindi forest",
                "purpose": "safari_sighting",
            },
        )
        assert resp.status_code == 200
        img_res = resp.json()
        assert img_res["verified"] is True
        assert img_res["category"] == "mountain_gorilla"
        assert img_res["memoir_cover_candidate"] is True
