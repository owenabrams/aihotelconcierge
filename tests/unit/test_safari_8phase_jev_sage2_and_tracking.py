# Copyright 2026 Safari Client Onboarding
"""Verification suite for 8-phase Jev+Sage2 grounding and seamless 3D/tracker sharing."""

from __future__ import annotations

import importlib
import json
import pathlib
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

import app.chat_service as chat_service
from app.db import get_engine
from app.safari_coordinator.agent import _build_case_summary
from app.services.safari_jev_engine import MockSafariJevAdapter
from app.services.safari_sage_engine import SafariSageIntakeEngine
from app.settings import get_settings
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep, TripPreferences


class _FakeSessionService:
    def __init__(self) -> None:
        self._sessions: dict[str, SimpleNamespace] = {}

    async def get_session(self, *, app_name, user_id, session_id):  # noqa: ANN001
        return self._sessions.get(session_id)

    async def create_session(self, *, app_name, user_id, session_id=None, state=None):  # noqa: ANN001
        resolved_id = session_id or f"fake-session-{len(self._sessions) + 1}"
        session = SimpleNamespace(id=resolved_id, state=state or {})
        self._sessions[resolved_id] = session
        return session


class _FakeRunner:
    def __init__(self, text: str = "I have updated that for you.") -> None:
        self._text = text
        self.run_calls: list[dict] = []

    async def run_async(self, **kwargs):  # noqa: ANN003
        self.run_calls.append(kwargs)
        part = SimpleNamespace(text=self._text, function_call=None)
        yield SimpleNamespace(content=SimpleNamespace(parts=[part]))


def _parse_sse(body: str) -> list[dict]:
    frames = []
    for chunk in body.split("\n\n"):
        chunk = chunk.strip()
        if chunk.startswith("data: "):
            frames.append(json.loads(chunk[len("data: ") :]))
    return frames


def test_coordinator_build_case_summary_grounds_all_sections() -> None:
    summary = _build_case_summary(
        {
            "client_profile": {"name": "Amara", "email": "amara@example.com", "country": "UK"},
            "trip_preferences": {"party_size": 2, "budget_usd": 12000, "travel_month": "jul"},
            "wishlist": ["Mountain gorillas"],
            "latest_proposal": {
                "version": 1,
                "package_id": "ug-gorilla-bwindi-5d",
                "package_name": "Bwindi Gorilla Escape",
                "price_usd": 11500.0,
                "assigned_specialist": "Simeo",
            },
            "catalogue_summary": [
                {
                    "package_id": "tz-serengeti-classic-7d",
                    "name": "Classic Serengeti Migration",
                    "country": "Tanzania",
                    "tier": "classic",
                    "duration_days": 7,
                    "price_usd": 4850,
                    "best_months": ["jul", "aug"],
                    "itinerary_status": "published",
                }
            ],
            "policy_summary": {"max_discount_pct": 10, "deposit_pct": 30},
            "coprocessor_summary": "jev_intent=request_proposal",
        }
    )
    assert "Amara" in summary
    assert "Bwindi Gorilla Escape" in summary
    assert "Classic Serengeti Migration" in summary
    assert "max_auto_discount_pct=10%" in summary
    assert "jev_intent=request_proposal" in summary


def test_jev_safari_turn_routing_across_phases() -> None:
    d_qual = MockSafariJevAdapter.evaluate_safari_turn(
        "We are 2 adults in July with $12,000 looking for gorillas",
        current_step="QUALIFYING",
        party_size=2,
        budget_usd=12000,
        travel_month="jul",
    )
    assert d_qual.intent == "discovery_preferences"
    assert d_qual.auto_reply_safe is True

    d_disc = MockSafariJevAdapter.evaluate_safari_turn(
        "Can we get 18% off this proposal?",
        current_step="PROPOSAL_SENT",
        has_proposal=True,
        discount_cap_pct=10.0,
    )
    assert d_disc.should_enter_negotiation is True
    assert d_disc.policy_envelope in {"requires_specialist", "requires_gm"}
    assert d_disc.auto_reply_safe is False

    d_accept = MockSafariJevAdapter.evaluate_safari_turn(
        "Sounds great, we accept this proposal and are ready to pay deposit!",
        current_step="PROPOSAL_SENT",
        has_proposal=True,
    )
    assert d_accept.intent == "accept_proposal"
    assert d_accept.should_enter_negotiation is True
    assert d_accept.client_action_hint == "proposal_accepted"

    d_trip = MockSafariJevAdapter.evaluate_safari_turn(
        "Where is our lodge driver meeting us today?",
        current_step="IN_TRIP",
    )
    assert d_trip.intent == "in_trip_help"


@pytest.mark.asyncio
async def test_sage_engine_enrich_case_ignores_hi_and_updates_cumulatively() -> None:
    engine = SafariSageIntakeEngine()
    blank = SafariCase(
        id="case-blank-1",
        user_id="user-1",
        current_step=SafariJourneyStep.INQUIRY_RECEIVED,
        client=ClientProfile(name="Alex", email="alex@example.com"),
    )
    unchanged_case, _, modified_hi = await engine.enrich_case(blank, "hi")
    assert modified_hi is False
    assert unchanged_case.latest_matches == []

    enriched, _, modified_1 = await engine.enrich_case(
        blank,
        "2 travelers in July with $9000 budget interested in Tanzania migration",
    )
    assert modified_1 is True
    assert enriched.preferences is not None
    assert enriched.preferences.party_size == 2
    assert enriched.preferences.budget_usd == 9000
    assert len(enriched.latest_matches) > 0

    re_enriched, _, modified_2 = await engine.enrich_case(
        enriched,
        "Actually we are 2 travelers for 5 days in Uganda looking for Bwindi mountain gorillas with $11,500",
    )
    assert modified_2 is True
    assert re_enriched.preferences is not None
    assert re_enriched.preferences.duration_days == 5
    assert re_enriched.preferences.budget_usd == 11500
    assert "gorillas" in re_enriched.preferences.interests
    assert any("gorilla" in str(m).lower() for m in re_enriched.latest_matches)


@pytest.fixture
async def isolated_client(tmp_path, monkeypatch):
    db_path = tmp_path / f"test_8phase_{uuid.uuid4().hex}.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("PROPOSAL_TOKEN_SECRET", "test-secret-0123456789abcdef")
    monkeypatch.setenv("INTERNAL_API_TOKEN", "test-internal-token")
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    monkeypatch.setenv("CRM_PROVIDER", "sandbox")
    monkeypatch.setenv("RESERVATION_PROVIDER", "sandbox")
    monkeypatch.delenv("ALLOW_ORIGINS", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    get_settings.cache_clear()
    get_engine.cache_clear()

    import app.fast_api_app as fast_api_app_module

    importlib.reload(fast_api_app_module)

    from tests.integration.conftest import publish_test_package

    async with fast_api_app_module.app.router.lifespan_context(fast_api_app_module.app):
        await publish_test_package("tz-serengeti-budget-camping-6d")
        transport = httpx.ASGITransport(app=fast_api_app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, fast_api_app_module

    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.mark.asyncio
async def test_proposal_sent_chat_auto_enters_negotiating_via_jev(isolated_client, monkeypatch) -> None:
    client, _ = isolated_client
    monkeypatch.setattr(
        chat_service,
        "_get_local_runtime",
        lambda: chat_service._LocalRuntime(
            runner=_FakeRunner("Let's customize that extra Serengeti night for you."),
            session_service=_FakeSessionService(),
        ),
    )

    c_resp = await client.post(
        "/api/cases",
        json={"name": "Clara Vance", "email": "clara@example.com"},
    )
    assert c_resp.status_code == 200
    case_id = c_resp.json()["case"]["id"]

    lead_resp = await client.post(
        f"/internal/cases/{case_id}/lead",
        headers={"Authorization": "Bearer test-internal-token"},
        json={"name": "Clara Vance", "email": "clara@example.com", "party_size": 2},
    )
    assert lead_resp.status_code == 200

    # Legal internal progression to PROPOSAL_SENT
    p_resp = await client.post(
        f"/internal/cases/{case_id}/proposals",
        headers={"Authorization": "Bearer test-internal-token"},
        json={
            "package_id": "tz-serengeti-budget-camping-6d",
            "party_size": 2,
            "month": "jul",
        },
    )
    assert p_resp.status_code == 200

    # Chat message requesting changes in PROPOSAL_SENT auto-advances via Jev -> NEGOTIATING
    chat_resp = await client.post(
        f"/api/cases/{case_id}/chat",
        json={"message": "Can we customize the lodges and add an extra night in Ngorongoro?"},
    )
    assert chat_resp.status_code == 200
    frames = _parse_sse(chat_resp.text)
    case_update = [f for f in frames if f.get("type") == "case_update"][-1]
    assert case_update["case"]["current_step"] == "NEGOTIATING"


@pytest.mark.asyncio
async def test_tracker_sharing_coarsens_sensitive_species_and_hides_pii(isolated_client) -> None:
    from datetime import date
    from app.adapters.payments import make_sandbox_event

    client, _ = isolated_client

    async def _make_in_trip_case(name: str, email: str, company_id: str | None = None) -> str:
        payload: dict = {"name": name, "email": email}
        if company_id:
            payload["company_id"] = company_id
        r = await client.post("/api/cases", json=payload)
        assert r.status_code == 200
        cid = r.json()["case"]["id"]
        # Walk every legal gate cleanly: lead -> proposal -> accept -> stripe webhook -> travel_date -> start-trip
        lr = await client.post(
            f"/internal/cases/{cid}/lead",
            headers={"Authorization": "Bearer test-internal-token"},
            json={"name": name, "email": email, "party_size": 2},
        )
        assert lr.status_code == 200
        p = await client.post(
            f"/internal/cases/{cid}/proposals",
            headers={"Authorization": "Bearer test-internal-token"},
            json={"package_id": "tz-serengeti-budget-camping-6d", "party_size": 2, "month": "jul"},
        )
        assert p.status_code == 200
        acc = await client.post(
            "/api/webhooks/client-action",
            json={"case_id": cid, "action": "proposal_accepted", "event_id": f"evt-accept-{cid}"},
        )
        assert acc.status_code == 200
        pl = await client.post(
            f"/internal/cases/{cid}/payment-link",
            json={"amount_usd": 500},
            headers={"Authorization": "Bearer test-internal-token"},
        )
        assert pl.status_code == 200
        cs_id = pl.json()["checkout_session_id"]
        wh_payload, sig_header = make_sandbox_event(
            cid, amount=50000, checkout_session_id=cs_id, secret="test-internal-token"
        )
        wh = await client.post(
            "/api/webhooks/stripe",
            content=wh_payload,
            headers={"Stripe-Signature": sig_header, "Content-Type": "application/json"},
        )
        assert wh.status_code == 200
        td = await client.put(
            f"/api/cases/{cid}/travel-date",
            json={"travel_date": date.today().isoformat()},
        )
        assert td.status_code == 200
        st = await client.post(f"/api/cases/{cid}/start-trip")
        assert st.status_code == 200
        assert st.json()["case"]["current_step"] == "IN_TRIP"
        return cid

    case_a = await _make_in_trip_case("Maya Lin", "maya.secret@example.com")
    case_b = await _make_in_trip_case("Jonas Berg", "jonas@example.com")

    co_resp = await client.post(
        "/api/admin/companies",
        json={"name": "Other Safaris", "slug": "other-safaris"},
    )
    assert co_resp.status_code == 201
    other_co_id = co_resp.json()["id"]
    case_other_resp = await client.post(
        "/api/cases",
        json={"name": "Other Tenant Guest", "email": "other@example.com", "company_id": other_co_id},
    )
    assert case_other_resp.status_code == 200
    case_other = case_other_resp.json()["case"]["id"]

    # Enable tracker sharing scope on Case A
    tog = await client.post(
        f"/api/cases/{case_a}/location-sharing",
        json={"enabled": True, "sharing_scope": "trackers"},
    )
    assert tog.status_code == 200
    assert tog.json()["case"]["location_sharing_enabled"] is True
    assert tog.json()["case"]["location_sharing_scope"] == "trackers"

    now_iso = datetime.now(timezone.utc).isoformat()
    # Rhino sighting (protected species -> coarsened to 1 decimal place for others)
    s_rhino = await client.post(
        f"/api/cases/{case_a}/sightings",
        data={
            "payload": json.dumps(
                {
                    "sighting_id": str(uuid.uuid4()),
                    "captured_at": now_iso,
                    "note": "Black rhino grazing near marsh",
                    "lat": -1.04567,
                    "lng": 29.67891,
                    "location_consent": True,
                    "media_consent": False,
                    "species_slugs": ["rhino"],
                    "share_with_trackers": True,
                }
            )
        },
    )
    assert s_rhino.status_code == 200

    # Lion sighting (non-sensitive -> full field_gps coords)
    s_lion = await client.post(
        f"/api/cases/{case_a}/sightings",
        data={
            "payload": json.dumps(
                {
                    "sighting_id": str(uuid.uuid4()),
                    "captured_at": now_iso,
                    "note": "Lion pride resting on kopje",
                    "lat": -2.3333,
                    "lng": 34.8333,
                    "location_consent": True,
                    "media_consent": False,
                    "species_slugs": ["lion"],
                    "share_with_trackers": True,
                }
            )
        },
    )
    assert s_lion.status_code == 200

    # Same-tenant guest queries tracker sightings
    feed_b = await client.get(f"/api/cases/{case_b}/tracker-sightings")
    assert feed_b.status_code == 200
    body_text = feed_b.text
    assert "Maya" not in body_text
    assert "maya.secret" not in body_text
    assert case_a not in body_text

    sightings = feed_b.json()["sightings"]
    assert len(sightings) == 2
    rhino_row = next(r for r in sightings if r["species_slugs"] == ["rhino"])
    lion_row = next(r for r in sightings if r["species_slugs"] == ["lion"])

    assert rhino_row["tracker_handle"].startswith("Scout-")
    assert rhino_row["sensitive_protected"] is True
    assert rhino_row["location_precision"] == "sector_only"
    assert rhino_row["lat"] == -1.0
    assert rhino_row["lng"] == 29.7

    assert lion_row["sensitive_protected"] is False
    assert lion_row["location_precision"] == "field_gps"
    assert lion_row["lat"] == -2.3333

    # Tenant isolation check
    feed_other = await client.get(f"/api/cases/{case_other}/tracker-sightings")
    assert feed_other.status_code == 200
    assert feed_other.json()["count"] == 0


def test_edited_safari_files_have_zero_unicode_emojis() -> None:
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    checked_paths = [
        "app/services/safari_jev_engine.py",
        "app/services/safari_sage_engine.py",
        "app/services/campfire_sage_engine.py",
        "app/safari_coordinator/agent.py",
        "app/safari_coordinator/personas.py",
        "app/safari_coordinator/prompt.py",
        "app/sub_agents/inspiration/prompt.py",
        "app/sub_agents/planning/prompt.py",
        "app/sub_agents/booking/prompt.py",
        "app/sub_agents/pre_departure/prompt.py",
        "app/sub_agents/in_trip/prompt.py",
        "app/sub_agents/post_trip/prompt.py",
        "frontend/client-portal/src/components/LiveJourneyCompanionBar.tsx",
        "frontend/client-portal/src/components/SightingForm.tsx",
        "frontend/client-portal/src/components/InTripView.tsx",
        "frontend/client-portal/src/components/CampfireChat.tsx",
        "frontend/client-portal/src/components/PostTripView.tsx",
        "frontend/client-portal/src/components/ChatDrawer.tsx",
        "frontend/client-portal/src/components/PackageCompare.tsx",
        "frontend/client-portal/src/components/Sage2ChipInspector.tsx",
        "frontend/client-portal/src/App.tsx",
    ]
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    for rel in checked_paths:
        txt = (repo_root / rel).read_text(encoding="utf-8")
        found = emoji_re.findall(txt)
        assert not found, f"Raw Unicode emojis found in {rel}: {found}"
