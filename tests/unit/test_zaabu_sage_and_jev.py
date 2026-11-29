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
"""Unit tests for Sage2 integration with Zaabu (post-trip campfire reflection)
and Jev support across both Zuri and Zaabu.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_all_tables, ensure_default_company, get_session_factory
from app.fast_api_app import app
from app.services.campfire_sage_engine import (
    CampfireReflectionTriage,
    CampfireSageEngine,
    MockCampfireSageAdapter,
    Sage2CampfireAdapter,
    get_campfire_sage_engine,
)
from app.services.safari_jev_engine import (
    CampfireJevDecision,
    LiveSafariJevAdapter,
    MockSafariJevAdapter,
    evaluate_campfire_jev_decision,
    score_safari_lead,
)
from app.state_schema import SafariCase, SafariJourneyStep
from app.tools.campfire_sage_tool import (
    EvaluateCampfireReflectionInput,
    EvaluateCampfireReflectionOutput,
    evaluate_campfire_reflection,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_zaabu_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.fixture(autouse=True)
async def _setup_test_env(session: AsyncSession):
    await ensure_default_company(session)
    mock_email = MagicMock()
    mock_email.send = AsyncMock()
    mock_crm = MagicMock()
    mock_crm.upsert_contact = AsyncMock()
    app.state.services = MagicMock(email_provider=mock_email, crm_adapter=mock_crm)

    @asynccontextmanager
    async def mock_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_scope):
        yield


# ===========================================================================
# 1. Sage2 for Zaabu (Campfire Reflection & Memoir Coprocessor)
# ===========================================================================


def test_mock_campfire_sage_extraction_basic():
    """Verify that MockCampfireSageAdapter extracts memories, species, parks, and guides."""
    text = (
        "We had the most magical time in Bwindi Impenetrable National Park! Seeing the "
        "mountain gorilla family with the huge silverback was unforgettable. Our guide Peter "
        "was phenomenal, and we loved every minute."
    )
    triage = MockCampfireSageAdapter.extract(text)

    assert "Mountain Gorilla" in triage.species_highlighted or any("gorilla" in s.lower() for s in triage.species_highlighted)
    assert any("bwindi" in p.lower() for p in triage.parks_highlighted)
    assert any("peter" in g.lower() for g in triage.guide_shoutouts)
    assert triage.sentiment == "ecstatic"
    assert triage.sentiment_score >= 0.90
    assert triage.service_issue_flag is False


def test_mock_campfire_sage_memoir_regeneration_request():
    """Verify that explicit requests to update or regenerate memoir are extracted."""
    text = (
        "Could you please regenerate our keepsake memoir album? We want to make sure the photo "
        "of the lion pride in Queen Elizabeth National Park is on the cover."
    )
    triage = MockCampfireSageAdapter.extract(text)

    assert triage.memoir_action == "regenerate_memoir"
    assert any("lion" in s.lower() for s in triage.species_highlighted)
    assert any("queen elizabeth" in p.lower() for p in triage.parks_highlighted)


def test_mock_campfire_sage_service_issue_detection():
    """Verify that service complaints or defects are immediately flagged for human attention."""
    text = (
        "The savanna was beautiful, but our safari vehicle broke down on the dirt track, and "
        "the lodge served cold food. We were quite disappointed with that day."
    )
    triage = MockCampfireSageAdapter.extract(text)

    assert triage.service_issue_flag is True
    assert triage.sentiment in ("disappointed", "mixed")
    assert triage.sentiment_score <= 0.60
    assert triage.service_issue_description is not None
    assert "broke down" in triage.service_issue_description.lower() or "disappointed" in triage.service_issue_description.lower()


@pytest.mark.asyncio
async def test_evaluate_campfire_reflection_tool():
    """Verify the ADK FunctionTool for Zaabu."""
    tool_input = EvaluateCampfireReflectionInput(
        message="Our trek through Kibale Forest with guide Kato to see the chimpanzees was pure joy!"
    )
    output = await evaluate_campfire_reflection(tool_input)

    assert isinstance(output, EvaluateCampfireReflectionOutput)
    assert any("chimpanzee" in s.lower() for s in output.species_highlighted)
    assert any("kibale" in p.lower() for p in output.parks_highlighted)
    assert any("kato" in g.lower() for g in output.guide_shoutouts)
    assert output.sentiment in ("positive", "ecstatic")
    assert "Kibale" in output.summary or "Chimpanzee" in output.summary


@pytest.mark.asyncio
async def test_sage2_campfire_adapter_fallback():
    """Verify graceful fallback to mock adapter when Levanto API is unreachable."""
    adapter = Sage2CampfireAdapter(api_key="invalid_test_key", api_url="https://invalid.example.com/decide")
    triage = await adapter.extract_reflection("We saw tree climbing lions in Ishasha! Breathtaking experience.")

    assert triage is not None
    assert any("lion" in s.lower() for s in triage.species_highlighted)
    assert triage.sentiment == "ecstatic"


# ===========================================================================
# 2. How Jev Supports Zuri (Pre-Trip Safari Lead Scoring & Operator Gate)
# ===========================================================================


def test_jev_lead_scoring_for_zuri_hot_lead():
    """Verify Jev scores high-intent, high-budget safari inquiry as a HOT lead."""
    lead = score_safari_lead(
        message="Family of 4 planning luxury gorilla trekking in Uganda in July with $15,000 budget.",
        party_size=4,
        budget_usd=15000.0,
        travel_month="July",
        has_phone=True,
    )

    assert lead.score >= 75
    assert lead.temperature == "hot"
    assert "VIP Priority Queue" in lead.sales_queue_action
    assert any(b["points"] == 25 for b in lead.breakdown)


def test_jev_lead_scoring_for_zuri_cold_lead():
    """Verify Jev scores vague, unconstrained inquiry as a COLD lead for automated nurture."""
    lead = score_safari_lead(
        message="Thinking about maybe visiting Africa sometime in the future.",
        party_size=None,
        budget_usd=None,
        travel_month=None,
        has_phone=False,
    )

    assert lead.score < 45
    assert lead.temperature == "cold"
    assert "Nurture Stream" in lead.sales_queue_action


def test_jev_lead_scoring_vip_charter_flag():
    """Verify Jev identifies private helicopter or air charter requests."""
    lead = score_safari_lead(
        message="We need private helicopter charter transfers between remote camps for 6 people.",
        party_size=6,
        budget_usd=30000.0,
        has_phone=True,
    )

    assert lead.vip_charter_flag is True
    assert lead.temperature == "hot"


# ===========================================================================
# 3. How Jev Supports Zaabu (Post-Trip Campfire System One Decisions)
# ===========================================================================


@pytest.mark.asyncio
async def test_jev_campfire_sighting_reminisce():
    """Verify Jev classifies sighting reminisce intent and high delight score."""
    decision = await evaluate_campfire_jev_decision(
        "Sitting by the fire thinking about the sunset over the Serengeti and hearing the lions roar at night."
    )

    assert decision.intent in ("reminisce_sighting", "general_reflection")
    assert decision.delight_score >= 0.85
    assert decision.escalate_to_ops is False
    assert decision.should_rebuild_memoir is False


@pytest.mark.asyncio
async def test_jev_campfire_memoir_rebuild_intent():
    """Verify Jev detects explicit memoir rebuild command for Zaabu."""
    decision = await evaluate_campfire_jev_decision(
        "Please regenerate our safari memoir PDF album with the new photos we uploaded!"
    )

    assert decision.intent == "memoir_action"
    assert decision.should_rebuild_memoir is True
    assert decision.escalate_to_ops is False


@pytest.mark.asyncio
async def test_jev_campfire_service_incident_escalation():
    """Verify Jev intercepts complaints and flags immediate human ops escalation."""
    decision = await evaluate_campfire_jev_decision(
        "The trip had terrible issues: our luggage was lost and the guide was two hours late. We demand a refund."
    )

    assert decision.intent == "service_incident"
    assert decision.escalate_to_ops is True
    assert decision.delight_score <= 0.40
    assert decision.should_rebuild_memoir is False


@pytest.mark.asyncio
async def test_jev_campfire_rebooking_handoff_to_zuri():
    """Verify Jev detects repeat booking intent and signals handoff back to Zuri."""
    decision = await evaluate_campfire_jev_decision(
        "We loved this safari so much! Next year we want to plan another safari to visit Tanzania for the migration."
    )

    assert decision.intent == "future_trip_rebook"
    assert decision.rebook_handoff_ready is True
    assert decision.rebook_destination == "Tanzania"
    assert decision.delight_score >= 0.85


# ===========================================================================
# 4. API Endpoints for Sage2 and Jev on Cases
# ===========================================================================


@pytest.mark.asyncio
async def test_api_case_campfire_sage_reflection_endpoint():
    """Verify explicit POST /api/cases/{case_id}/campfire/sage-reflection endpoint."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create a post-trip case
        case_res = await client.post(
            "/api/cases",
            json={
                "name": "Dr. Marcus Brody",
                "email": "marcus@museum.org",
                "message": "Planning a journey.",
            },
        )
        assert case_res.status_code == 200
        case_id = case_res.json()["case"]["id"]

        # Call Sage2 Campfire Reflection endpoint
        reflect_res = await client.post(
            f"/api/cases/{case_id}/campfire/sage-reflection",
            json={
                "message": "Seeing the silverback gorilla in Bwindi with Peter was the best moment of my life. Please update our keepsake album!",
            },
        )
        assert reflect_res.status_code == 200
        triage = reflect_res.json()["triage"]
        assert any("gorilla" in s.lower() for s in triage["species_highlighted"])
        assert any("bwindi" in p.lower() for p in triage["parks_highlighted"])
        assert triage["memoir_action"] == "regenerate_memoir"
        assert triage["sentiment"] == "ecstatic"


@pytest.mark.asyncio
async def test_api_case_jev_lead_score_endpoint():
    """Verify POST /api/cases/{case_id}/jev/lead-score endpoint for Zuri."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_res = await client.post(
            "/api/cases",
            json={
                "name": "Lady Eleanor",
                "email": "eleanor@royals.uk",
                "phone": "+256 701 999888",
                "message": "We have 4 people with $20,000 budget for August luxury safari in Tanzania to see the great migration.",
            },
        )
        assert case_res.status_code == 200
        case_id = case_res.json()["case"]["id"]

        score_res = await client.post(f"/api/cases/{case_id}/jev/lead-score", json={})
        assert score_res.status_code == 200
        lead = score_res.json()["lead_score"]
        assert lead["score"] >= 75
        assert lead["temperature"] == "hot"


@pytest.mark.asyncio
async def test_api_case_campfire_jev_decision_endpoint():
    """Verify POST /api/cases/{case_id}/campfire/jev-decision endpoint for Zaabu."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_res = await client.post(
            "/api/cases",
            json={
                "name": "Samuel Jackson",
                "email": "sam@hollywood.com",
                "message": "Safari completed.",
            },
        )
        assert case_res.status_code == 200
        case_id = case_res.json()["case"]["id"]

        dec_res = await client.post(
            f"/api/cases/{case_id}/campfire/jev-decision",
            json={
                "message": "We want to plan another safari to visit Kenya next summer!",
            },
        )
        assert dec_res.status_code == 200
        decision = dec_res.json()["jev_decision"]
        assert decision["intent"] == "future_trip_rebook"
        assert decision["rebook_handoff_ready"] is True
        assert decision["rebook_destination"] == "Kenya"
