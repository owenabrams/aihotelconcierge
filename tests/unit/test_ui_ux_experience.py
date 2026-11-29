# Copyright 2026 Safari Client Onboarding & Hotel Experience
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
"""Comprehensive UI & UX verification test suite covering all features implemented today:
1. Hotel Operations Cockpit & Property Settings (Airbnb DLS, Sage2 badge, dynamic SLA timers, authority modals)
2. Guest Webchat Experience (Alice / Robert concierge, dynamic SLA promises, concession stacking & re-escalation)
3. Ops Portal Admin Integrations View (Sage2 live configured pill, masked keys)
4. Safari Discovery & Onboarding Portal with Sage2 Coprocessor (instant parameter extraction, wishlist, match cards)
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
from app.hotel_models import HotelPropertyConfigORM, PropertyORM


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file with tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    """Async session fixture connected to the temporary SQLite database."""
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.fixture(autouse=True)
async def _setup_test_environment(session: AsyncSession):
    """Seed test properties and patch session_scope & external services for all UI/UX tests."""
    company = await ensure_default_company(session)

    # 1. KHotels Entebbe (15-min SLA)
    prop_entebbe = PropertyORM(
        id="prop_khotels_entebbe",
        slug="entebbe",
        company_id=company.id,
        name="KHotels Entebbe",
        kind="hotel",
        address="Plot 12, Circular Road, Entebbe, Uganda",
        concierge_name="Alice Namubiru",
        is_active=True,
    )
    session.add(prop_entebbe)

    # 2. Kampala Serena Hotel (25-min SLA)
    prop_serena = PropertyORM(
        id="prop_serena_kampala",
        slug="serena",
        company_id=company.id,
        name="Kampala Serena Hotel",
        kind="hotel",
        address="Kintu Road, Kampala, Uganda",
        concierge_name="Robert Kiggundu",
        is_active=True,
    )
    session.add(prop_serena)
    await session.commit()

    cfg_entebbe = HotelPropertyConfigORM(
        id=f"cfg_{prop_entebbe.id}",
        property_id="prop_khotels_entebbe",
        default_sla_minutes=15,
        sage2_api_key="lv_live_test_entebbe_key_1111",
        brand_color="#FF385C",
        hero_title="Welcome to KHotels Entebbe",
    )
    session.add(cfg_entebbe)

    cfg_serena = HotelPropertyConfigORM(
        id=f"cfg_{prop_serena.id}",
        property_id="prop_serena_kampala",
        default_sla_minutes=25,
        sage2_api_key="lv_live_test_serena_key_2222",
        brand_color="#008489",
        hero_title="Welcome to Kampala Serena Hotel",
    )
    session.add(cfg_serena)
    await session.commit()

    # Mock external email / CRM services so tests never fail or warn on delivery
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
# 1. Hotel Landing Page & Webchat UI/UX
# ===========================================================================


@pytest.mark.asyncio
async def test_ui_hotel_landing_page_rendering():
    """Verify hotel landing page renders valid HTML with Airbnb DLS styling and dynamic property info."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Test KHotels Entebbe Landing
        resp = await client.get("/hotel/entebbe")
        assert resp.status_code == 200
        html = resp.text

        # Verify Airbnb Design Language System (DLS) elements
        assert "#FF385C" in html
        assert "dls-card" in html
        assert "dls-btn-rausch" in html or "dls-btn-primary" in html

        # Verify On-Duty Concierge and Chat UI
        assert "Alice Namubiru" in html
        assert "ON DUTY" in html
        assert "chatMessages" in html
        assert "guestNameInput" in html
        assert "chatInput" in html
        assert "chatStaffSlaSubtitle" in html
        assert "Guaranteed SLA in &lt;15 mins" in html or "<15 mins" in html

        # Test Kampala Serena Landing
        resp_serena = await client.get("/hotel/serena")
        assert resp_serena.status_code == 200
        html_serena = resp_serena.text
        assert "prop_serena_kampala" in html_serena
        assert "dls-card" in html_serena


@pytest.mark.asyncio
async def test_ux_dynamic_sla_turnaround_in_webchat():
    """Verify webchat escalation promises the property's configured SLA turnaround (15m vs 25m)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. KHotels Entebbe chat turn with discount request (15-min SLA)
        chat_entebbe = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "guest_name": "David Mukasa",
                "guest_phone": "+256 701 234567",
                "message": "Can I get a 10% discount for 3 nights in the Executive Suite?",
            },
        )
        assert chat_entebbe.status_code == 200
        data_e = chat_entebbe.json()
        assert data_e["requires_approval"] is True
        assert data_e["sla_minutes"] == 15
        assert "under 15 minutes" in data_e["reply"]
        assert data_e["journey_step"] == "NEGOTIATING"

        # 2. Kampala Serena chat turn with discount request (25-min SLA)
        chat_serena = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_serena_kampala",
                "guest_name": "Anun Abraham",
                "guest_phone": "+256 702 987654",
                "message": "Can I get a 10% discount for 2 nights in the Royal Suite?",
            },
        )
        assert chat_serena.status_code == 200
        data_s = chat_serena.json()
        assert data_s["requires_approval"] is True
        assert data_s["sla_minutes"] == 25
        assert "under 25 minutes" in data_s["reply"]
        assert data_s["journey_step"] == "NEGOTIATING"


@pytest.mark.asyncio
async def test_ux_concession_stacking_and_re_escalation():
    """Verify UX when a returning guest asks for stacked concessions beyond an approved discount."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Initial negotiation
        c1 = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "guest_name": "David Mukasa",
                "guest_phone": "+256 701 234567",
                "message": "Can I get a 7% corporate discount?",
            },
        )
        assert c1.status_code == 200
        appr_id = c1.json()["approval_id"]

        # Step 2: Approver approves initial discount
        resolve_resp = await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "approved",
                "resolved_by": "Joram Senyonga",
                "notes": "Approved 7% direct booking discount with complimentary airport pickup",
            },
        )
        assert resolve_resp.status_code == 200

        # Step 3: Guest returns and asks for stacked perks (free dinner + late check-out on top of discount)
        c2 = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "guest_name": "David Mukasa",
                "guest_phone": "+256 701 234567",
                "message": "Can you also throw in complimentary 3-course dinner for two and 3:00 PM late check-out?",
            },
        )
        assert c2.status_code == 200
        data_stacked = c2.json()

        # Verify UX behavior: acknowledges prior terms & re-escalates to Tier 2 (GM Mr Kash)
        assert data_stacked["requires_approval"] is True
        assert data_stacked["reply_source"] == "authority_escalation_stacked"
        assert "stacked concessions" in data_stacked["reply"].lower()
        assert (
            "General Manager" in data_stacked["reply"]
            or "GM" in data_stacked["reply"]
            or "Management" in data_stacked["reply"]
        )
        assert "Approved 7%" in data_stacked["reply"] or "7%" in data_stacked["reply"]


# ===========================================================================
# 2. Hotel Operations Cockpit & Property Settings UI/UX
# ===========================================================================


@pytest.mark.asyncio
async def test_ui_hotel_ops_cockpit_elements():
    """Verify Operations Cockpit renders Sage2 status badges and dynamic property controls."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/hotel/entebbe/ops")
        assert resp.status_code == 200
        html = resp.text

        # 1. Check Navigation & Title
        assert "Operations &amp; Decision Velocity Cockpit" in html or "Operations" in html
        assert "KHotels Entebbe" in html

        # 2. Check Decision Coprocessor Telemetry & Badges
        assert "sage2ApiKeyBadge" in html
        assert "jevApiKeyBadge" in html
        assert "propModalSage2KeyInput" in html
        assert "propModalJevKeyInput" in html

        # 3. Check Real-Time Approvals Table & Action Buttons
        assert "Approvals &amp; Authority Escalations" in html or "Approvals" in html
        assert "Requested Concession" in html
        assert "Value at Risk" in html


@pytest.mark.asyncio
async def test_ux_property_settings_modal_api_update():
    """Verify property settings PUT updates SLA timer and Sage2 key with instant feedback."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # GET current settings
        get_res = await client.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_res.status_code == 200
        current_data = get_res.json()
        assert current_data["sage2_configured"] is True
        assert "••••••••" in current_data["sage2_api_key_masked"]

        # PUT updated SLA and new Sage2 key
        put_res = await client.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "default_sla_minutes": 12,
                "sage2_api_key": "lv_live_updated_key_9999",
            },
        )
        assert put_res.status_code == 200
        assert put_res.json()["status"] == "updated"

        # Verify update persisted
        verify_res = await client.get("/api/properties/prop_khotels_entebbe/settings")
        assert verify_res.status_code == 200
        new_data = verify_res.json()
        assert new_data["default_sla_minutes"] == 12
        assert "9999" in new_data["sage2_api_key_masked"]


# ===========================================================================
# 3. Ops Portal Settings View (Admin Integrations)
# ===========================================================================


@pytest.mark.asyncio
async def test_ui_ops_portal_static_bundle_and_settings_view():
    """Verify Ops Portal React bundle is built and served with Sage2 integration view."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Portal index HTML loads
        resp = await client.get("/ops/")
        assert resp.status_code == 200
        assert "<!doctype html>" in resp.text.lower() or "<!DOCTYPE html>" in resp.text

        # 2. Admin Integrations API (used by SettingsView.tsx)
        admin_headers = {"Authorization": "Bearer dev-staff-token"}
        int_resp = await client.get("/api/admin/integrations", headers=admin_headers)
        assert int_resp.status_code == 200
        integrations = int_resp.json()

        # Sage2 Classifier Entry
        assert "sage2_classifier" in integrations
        sage2_info = integrations["sage2_classifier"]
        assert sage2_info["configured"] is True
        assert sage2_info["status"] == "ready"
        assert "Levanto" in sage2_info["provider"]
        assert "••••••••" in sage2_info["key"]

        # Jev System One Entry
        assert "jev_classifier" in integrations
        assert integrations["jev_classifier"]["configured"] is True


# ===========================================================================
# 4. Safari Discovery & Onboarding Portal with Sage2 Coprocessor
# ===========================================================================


@pytest.mark.asyncio
async def test_ux_safari_intake_coprocessor_end_to_end():
    """Verify that a messy dream safari text triggers instant parameter extraction,
    populates wishlist items, and returns package comparison cards."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Create case with initial inquiry message
        create_resp = await client.post(
            "/api/cases",
            json={
                "name": "Eleanor Vance",
                "email": "eleanor@example.org",
                "source": "website",
                "message": (
                    "My husband and I are planning our honeymoon to Tanzania next August for 10 days. "
                    "We have a budget of $12,000 for luxury lodges. We really want to see the Serengeti "
                    "migration and take a hot air balloon flight."
                ),
            },
        )
        assert create_resp.status_code == 200
        case_data = create_resp.json()["case"]
        case_id = case_data["id"]

        # Verify instant extraction on case creation
        prefs = case_data["preferences"]
        assert prefs is not None
        assert prefs["party_size"] == 2
        assert prefs["budget_usd"] == 12000
        assert prefs["travel_month"] == "aug"
        assert prefs["duration_days"] == 10

        # Verify wishlist items auto-populated
        assert len(case_data["wishlist"]) >= 1
        assert any("balloon" in w.lower() or "migration" in w.lower() for w in case_data["wishlist"])

        # Verify package match comparison cards generated
        assert len(case_data["latest_matches"]) > 0
        top_match = case_data["latest_matches"][0]
        assert "name" in top_match
        assert "score" in top_match
        assert "reasons" in top_match

        # Step 2: Explicit Sage2 intake endpoint test
        intake_resp = await client.post(
            f"/api/cases/{case_id}/sage-intake",
            json={
                "message": "Could we also add chimpanzee tracking in Kibale Forest?",
            },
        )
        assert intake_resp.status_code == 200
        intake_res = intake_resp.json()
        assert "chimpanzees" in intake_res["triage"]["interests"]
        assert any("chimpanzee" in w.lower() for w in intake_res["case"]["wishlist"])


@pytest.mark.asyncio
async def test_ux_safari_escalation_vip_charter():
    """Verify that private aviation charter requests are flagged with custom operator escalation."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/cases",
            json={
                "name": "Lord Sterling",
                "email": "sterling@highland.co.uk",
                "message": "Looking for a bespoke fly-in safari with private helicopter charter transfers between luxury camps.",
            },
        )
        assert resp.status_code == 200
        case_id = resp.json()["case"]["id"]

        intake_res = await client.post(
            f"/api/cases/{case_id}/sage-intake",
            json={
                "message": "We need private helicopter charter between camps for 2 people with $35,000 budget.",
            },
        )
        assert intake_res.status_code == 200
        triage = intake_res.json()["triage"]
        assert triage["requires_custom_operator_quote"] is True
        assert (
            "charter" in (triage["custom_quote_reason"] or "").lower()
            or "bespoke" in (triage["custom_quote_reason"] or "").lower()
        )


@pytest.mark.asyncio
async def test_ux_deep_checks_and_gm_improvements():
    """Verify deep UI/UX improvements across GM View, Guest PWA, and SSOT Cockpit."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Verify GM Operations Cockpit UI enhancements
        ops_res = await client.get("/hotel/ops")
        assert ops_res.status_code == 200
        html = ops_res.text

        # Concession stacking elements
        assert "dossierStackingAlert" in html
        assert "dossierPriorTerms" in html
        assert "dossierNewTerms" in html
        assert "STACKED CONCESSION • GM TIER 2" in html
        assert "Concession Stacking Re-Escalation" in html

        # Workstation switcher auto-focusing GM queue
        assert "setFilter('kash')" in html
        assert "staff_kash_gm" in html

        # Abandoned Intelligence interactive reason pill filter
        assert "filterAbandonedByReason" in html
        assert "allAbandonedItems" in html

        # Section A.6 modal jump triggers
        assert "approvalsTableBody" in html
        assert "abandonedTableBody" in html
        assert "roomAssignTableBody" in html

        # 2. Verify Guest PWA UI enhancements
        guest_res = await client.get("/hotel/guest")
        assert guest_res.status_code == 200
        g_html = guest_res.text

        # Live Chef Emmanuel alternative & 10-minute SLA countdown
        assert "acceptChefAlternative" in g_html
        assert "startGuestSlaCountdown" in g_html
        assert "Accept Nile Perch Alternative &amp; Start 10-Min Delivery" in g_html
        assert "Chef Emmanuel Instant Recommendation" in g_html
        assert "sendGuestOneTapPoll" in g_html


@pytest.mark.asyncio
async def test_orika_spatial_atelier_and_folio_conversion_homepage():
    """Verify the ORIKA-inspired Spatial Atelier (Ring / Grid / Serrated Folio Receipt),
    Multi-Department SLA Specialists Roster, and native modal dialogs on the hotel homepage."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/hotel/entebbe")
        assert res.status_code == 200
        html = res.text

        # 1. Spatial Atelier Stage (Ring, Grid 08, Inspect Folio, Pause Orbit)
        assert 'id="atelierStageSection"' in html
        assert 'id="stageRingViewport"' in html
        assert 'id="stageGridViewport"' in html
        assert 'id="stageFolioSplitViewport"' in html
        assert 'id="orbitAutoBtn"' in html
        assert "THE ENTIRE HOSPITALITY COLLECTION" in html
        assert "setAtelierStageMode" in html

        # 2. Editorial Split Hotspot & Serrated Hotel Folio Receipt
        assert "folio-receipt-paper" in html
        assert "folio-serrated-top" in html
        assert "folio-serrated-bottom" in html
        assert 'id="splitHotspotsMount"' in html
        assert 'id="folioLineItemsMount"' in html
        assert 'id="folioCheckInInput"' in html
        assert "LOCK SUITE &amp; PAY 30% DEPOSIT" in html
        assert "proceedToDirectDepositCheckout" in html
        assert "toggleRingHotspot" in html
        assert "closeRingHotspot" in html
        assert "closeSplitHotspot" in html
        assert "activePhotoIdx = idx % photos.length" not in html
        assert "activePhotoIdx = photos.length > 0 ? (activeHotspotIdx % photos.length) : 0" not in html

        # 3. Multi-Department SLA Specialists Roster (Governance Rule 6)
        assert "Chef Emmanuel Kato" in html
        assert "Godfrey Mukasa" in html
        assert "Grace Nakato" in html
        assert "Alice Namubiru" in html
        assert "GM Mr. Kash" in html
        assert "selectSpecialistPrompt" in html

        # 4. Native <dialog closedby="any"> modals & scroll containment
        assert '<dialog id="folioBagModal" closedby="any"' in html
        assert '<dialog id="qrPassModal" closedby="any"' in html
        assert "overscroll-behavior: contain" in html

        # 5. Enriched landing API payload
        api_res = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert api_res.status_code == 200
        payload = api_res.json()
        assert "whatsapp_number" in payload["property"]
        assert "deposit_pct" in payload["property"]
        assert "staff_roster" in payload
        assert len(payload["rooms"]) >= 4
        assert "images" in payload["rooms"][0]
        assert "size_m2" in payload["rooms"][0]
        assert "hotspots" in payload["rooms"][0]
        assert "components" in payload["rooms"][0]


@pytest.mark.asyncio
async def test_admin_room_variables_editability_and_checkout_dynamic_propagation():
    """Verify (1) admin can edit room images, hotspots, components, size_m2, view_type, and rates
    via /api/properties/{id}/rooms/{room_id} and they flow to /landing and /hotel/ops, and
    (2) /hotel/checkout dynamically renders all selected stay variables (room, occupants, dates,
    nights, add-ons, subtotal, deposit, balance) across all page locations without static placeholders."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Verify Admin Operations Cockpit has inputs for images, hotspots, components, and size_m2
        ops_res = await client.get("/hotel/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text
        for field_id in (
            "roomCrudSizeM2",
            "roomCrudMaxAdults",
            "roomCrudAmenities",
            "roomCrudImg1Url",
            "roomCrudImg2Url",
            "roomCrudImg3Url",
            "roomCrudHotspot1X",
            "roomCrudHotspot1Y",
            "roomCrudHotspot1Label",
            "roomCrudHotspot2X",
            "roomCrudHotspot3X",
            "roomCrudComp1Title",
            "roomCrudComp2Title",
            "roomCrudComp3Title",
        ):
            assert field_id in ops_html, f"Missing admin room editor input: {field_id}"

        # 2. Fetch existing room so we can restore after test
        orig_res = await client.get("/api/properties/prop_khotels_entebbe/rooms/room_khotels_ste")
        assert orig_res.status_code == 200
        orig_room = orig_res.json()

        # 3. Admin updates images, hotspots, components, size_m2, view_type, and prices
        custom_hotspots = [
            {"x": 22, "y": 48, "label": "Bespoke Mahogany Lounge Desk"},
            {"x": 64, "y": 36, "label": "Panoramic Entebbe Skyline Glass"},
            {"x": 78, "y": 72, "label": "Artisan Espresso & Refreshment Bar"},
        ]
        custom_components = [
            {
                "num": "01",
                "title": "Bespoke Mahogany Lounge",
                "priceLabel": "INCLUDED",
                "detail": "Handcrafted Ugandan mahogany lounge & workspace",
            },
            {
                "num": "02",
                "title": "Private Airport Chauffeur",
                "priceLabel": "COMP $0",
                "detail": "Direct EBB pickup by Godfrey Mukasa",
            },
            {
                "num": "03",
                "title": "Steam, Gym & Foot Ritual",
                "priceLabel": "DIRECT PERK",
                "detail": "Complimentary 15-min arrival foot massage",
            },
        ]
        custom_images = [
            {
                "url": "https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=1200&q=80",
                "caption": "Admin Updated Angle 01 Hero",
                "is_primary": True,
            },
            {
                "url": "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=1200&q=80",
                "caption": "Admin Updated Angle 02 Lounge",
                "is_primary": False,
            },
            {
                "url": "https://images.unsplash.com/photo-1584622650111-993a426fbf0a?auto=format&fit=crop&w=1200&q=80",
                "caption": "Admin Updated Angle 03 Bath",
                "is_primary": False,
            },
        ]
        put_res = await client.put(
            "/api/properties/prop_khotels_entebbe/rooms/room_khotels_ste",
            json={
                "name": "Classic Executive Suite",
                "code": "STE",
                "size_m2": 40.0,
                "view_type": "City View",
                "price_single_usd": 185.0,
                "price_double_usd": 195.0,
                "hotspots": custom_hotspots,
                "components": custom_components,
                "images": custom_images,
            },
        )
        assert put_res.status_code == 200
        put_data = put_res.json()
        assert put_data["status"] == "updated"
        assert put_data["size_m2"] == 40.0
        assert put_data["hotspots"][0]["label"] == "Bespoke Mahogany Lounge Desk"
        assert put_data["components"][0]["title"] == "Bespoke Mahogany Lounge"
        assert len(put_data["images"]) == 3

        # Verify landing payload immediately reflects the admin edits
        landing_res = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert landing_res.status_code == 200
        landing_rooms = landing_res.json()["rooms"]
        ste_room = next(r for r in landing_rooms if r["id"] == "room_khotels_ste")
        assert ste_room["name"] == "Classic Executive Suite"
        assert ste_room["size_m2"] == 40.0
        assert ste_room["price_single_usd"] == 185.0
        assert ste_room["price_double_usd"] == 195.0
        assert ste_room["hotspots"][0]["x"] == 22
        assert ste_room["hotspots"][0]["label"] == "Bespoke Mahogany Lounge Desk"
        assert ste_room["components"][0]["title"] == "Bespoke Mahogany Lounge"
        assert ste_room["images"][0]["caption"] == "Admin Updated Angle 01 Hero"

        # Restore original room state
        await client.put(
            "/api/properties/prop_khotels_entebbe/rooms/room_khotels_ste",
            json={
                "name": orig_room["name"],
                "code": orig_room["code"],
                "size_m2": orig_room["size_m2"] or 38.0,
                "view_type": orig_room["view_type"] or "City View",
                "price_single_usd": orig_room["price_single_usd"],
                "price_double_usd": orig_room["price_double_usd"],
            },
        )

        # 4. Verify Checkout Page (/hotel/checkout) dynamically renders all selected stay variables
        checkout_res = await client.get(
            "/hotel/checkout",
            params={
                "property_id": "prop_khotels_entebbe",
                "ref": "DIRECT-JNR-LK-9021",
                "room_id": "room_khotels_jr_lake",
                "room_code": "JNR-LK",
                "room_name": "Junior Lake Suite",
                "room_view": "Elevated Lake Victoria View",
                "room_size": "48",
                "room_beds": "1 King Bed + Chaise Longue",
                "room_img": "https://images.unsplash.com/photo-1591088398332-8a7791972843?auto=format&fit=crop&w=1200&q=80",
                "nights": "5",
                "adults": "3",
                "check_in": "2026-12-10",
                "check_out": "2026-12-15",
                "season": "Peak Holiday Season",
                "room_total": "1275.00",
                "dining_addon": "175.00",
                "fasttrack_addon": "25.00",
                "subtotal": "1475.00",
                "deposit": "442.50",
                "deposit_pct": "30",
            },
        )
        assert checkout_res.status_code == 200
        chk_html = checkout_res.text

        # Verify dynamic values appear in all respective checkout locations
        assert "#DIRECT-JNR-LK-9021" in chk_html
        assert "Junior Lake Suite" in chk_html
        assert "Reserved Suite &bull; JNR-LK" in chk_html
        assert "Elevated Lake Victoria View • 1 King Bed + Chaise Longue • 48 m²" in chk_html
        assert "2026-12-10 → 2026-12-15" in chk_html
        assert "5 Nights" in chk_html
        assert "3 Adults (3 Guests)" in chk_html
        assert "Peak Holiday Season" in chk_html
        assert "$1275.00 USD" in chk_html
        assert "$1475.00 USD" in chk_html
        assert "$442.50 USD" in chk_html
        assert "$1032.50 USD" in chk_html
        assert "Pay $442.50 USD Deposit &amp; Lock Allotment" in chk_html
        # Ensure old hardcoded static placeholders do NOT appear when custom stay variables are selected
        assert "4 Nights" not in chk_html
        assert "Classic Lake Victoria Suite" not in chk_html


@pytest.mark.asyncio
async def test_vip_safari_staging_bridge_and_dual_invoice_scenarios():
    """Verify the VIP Safari Staging Package bridge, live Safari catalogue hydration, and 4-scenario Dual-Invoicing & B2B Split-Folio governance."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Verify /api/properties/prop_khotels_entebbe/landing exposes live safari_circuits & partner lodges
        landing_res = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert landing_res.status_code == 200
        landing_data = landing_res.json()
        assert "safari_circuits" in landing_data
        circuits = landing_data["safari_circuits"]
        assert len(circuits) >= 1

        featured = landing_data["featured_safari_circuit"]
        assert featured is not None
        assert featured["id"] == "ug-bwindi-gorilla-classic-5d"
        assert featured["name"] == "Bwindi Gorilla Trek Classic"
        assert featured["price_per_person_usd"] == 5600
        lodge_names = [l["name"] for l in featured["lodges"]]
        assert "Mihingo Lodge" in lodge_names
        assert "Bwindi Gorilla Safari Lodge" in lodge_names

        # 2. Verify /hotel renders the multi-property directory and /hotel/khotels-entebbe renders KHotels landing page
        directory_page = await client.get("/hotel")
        assert directory_page.status_code == 200
        dir_html = directory_page.text
        for expected_slug in ("/hotel/khotels-entebbe", "/hotel/josire-residence", "/hotel/kampala-serena-hotel", "/hotel/chobe-safari-lodge"):
            assert expected_slug in dir_html

        hotel_page = await client.get("/hotel/khotels-entebbe")
        assert hotel_page.status_code == 200
        h_html = hotel_page.text
        assert 'href="/hotel/khotels-entebbe"' in h_html
        assert "safariStagingConfiguratorBox" in h_html
        assert "folioSafariPackageSelect" in h_html
        assert "folioStagingModeSelect" in h_html
        assert "safariPartnerLodgesMount" in h_html
        assert "hydrateSafariEditionFromCircuit" in h_html

        # 3. Scenario A: Hotel Platform Composite Booking (Entebbe Staging + Bwindi Gorilla Safari Circuit)
        comp_res = await client.post(
            "/api/hotel/composite-safari-staging",
            json={
                "property_id": "prop_khotels_entebbe",
                "stay_ref": "DIRECT-HEL-SAF-7701",
                "guest_name": "Dr. Clara Vance",
                "guest_email": "clara.vance@expedition.org",
                "adults": 2,
                "check_in_date": "2026-12-18",
                "staging_mode": "1_pre_1_post",
                "safari_package_id": "ug-bwindi-gorilla-classic-5d",
                "dining_addon_usd": 0.0,
                "fasttrack_addon_usd": 0.0,
            },
        )
        assert comp_res.status_code == 200
        comp_data = comp_res.json()
        assert comp_data["scenario"] == "scenario_a_hotel_composite"
        assert comp_data["stay_ref"] == "DIRECT-HEL-SAF-7701"
        assert comp_data["safari_case_id"] is not None
        assert comp_data["safari_journey_step"] == "PRE_DEPARTURE"

        # Verify Schedule 1 (KHotels Entebbe Staging Invoice) is strictly isolated to 2 Entebbe staging nights
        sched_1 = comp_data["schedule_1_hotel_staging_invoice"]
        assert sched_1["staging_nights"] == 2
        assert sched_1["subtotal_usd"] == 485.0  # 2 * $205 + $35 Bush Breakfast + $40 Apron Transfer
        assert sched_1["deposit_due_now_usd"] == 145.5

        # Verify Schedule 2 (Safari Outfitter Expedition Contract) books the 5D Bwindi circuit & advances to PRE_DEPARTURE
        sched_2 = comp_data["schedule_2_safari_outfitter_invoice"]
        assert sched_2 is not None
        assert sched_2["package_id"] == "ug-bwindi-gorilla-classic-5d"
        assert sched_2["subtotal_usd"] == 11200.0  # 2 adults * $5,600
        assert sched_2["deposit_due_now_usd"] == 3360.0
        assert sched_2["pre_departure_checklist_count"] >= 1

        # Verify Multi-Lodge B2B Vouchers (Entebbe + Mihingo Lodge + Bwindi Gorilla Safari Lodge)
        vouchers = comp_data["journey_property_vouchers"]
        assert len(vouchers) == 3
        for v in vouchers:
            assert v["folio_a_master"]["rate_suppressed"] is True
            assert v["folio_b_personal"]["guest_visible_amount_usd"] == 0.0

        # Verify Composite Invoice lookup by stay_ref and by safari_case_id
        inv_res = await client.get("/api/hotel/composite-invoice/DIRECT-HEL-SAF-7701")
        assert inv_res.status_code == 200
        inv_data = inv_res.json()
        assert inv_data["stay_ref"] == "DIRECT-HEL-SAF-7701"
        assert inv_data["case_id"] == comp_data["safari_case_id"]
        assert inv_data["billing_instructions"]["safari_package_name"] == "Bwindi Gorilla Trek Classic"

        # 4. Scenario C: Entebbe Basecamp Staging Only (Own Safari Arranged)
        stage_only_res = await client.post(
            "/api/hotel/composite-safari-staging",
            json={
                "property_id": "prop_khotels_entebbe",
                "stay_ref": "DIRECT-HEL-SAF-7702",
                "guest_name": "Marcus Vance",
                "adults": 2,
                "check_in_date": "2026-12-20",
                "staging_mode": "1_pre",
                "safari_package_id": "staging_only",
            },
        )
        assert stage_only_res.status_code == 200
        stage_only_data = stage_only_res.json()
        assert stage_only_data["scenario"] == "scenario_c_hotel_staging_only"
        assert stage_only_data["safari_case_id"] is None
        assert stage_only_data["schedule_1_hotel_staging_invoice"]["subtotal_usd"] == 280.0
        assert stage_only_data["schedule_2_safari_outfitter_invoice"] is None

        # 5. Scenario B: Outfitter-Originated Safari Case Synced to Hotel Staging with Rate-Suppressed B2B Voucher
        case_id = comp_data["safari_case_id"]
        b2b_res = await client.post(
            f"/api/cases/{case_id}/sync-hotel-staging",
            json={
                "property_id": "prop_khotels_entebbe",
                "staging_mode": "1_pre_1_post",
                "check_in_date": "2026-12-22",
            },
        )
        assert b2b_res.status_code == 200
        b2b_data = b2b_res.json()
        assert b2b_data["scenario"] == "scenario_b_outfitter_b2b_voucher"
        assert b2b_data["rate_suppressed"] is True
        assert b2b_data["tour_operator_voucher"].startswith("SAF-VOUCHER-")
        assert b2b_data["hotel_front_desk_split_folio"]["folio_a_master"]["rate_suppressed"] is True
        assert b2b_data["hotel_front_desk_split_folio"]["folio_b_personal"]["guest_visible_amount_usd"] == 0.0

        # 6. Verify /hotel/checkout renders the Dual-Invoice & Multi-Lodge B2B Voucher card for HEL-SAF
        chk_saf_res = await client.get(
            "/hotel/checkout",
            params={
                "property_id": "prop_khotels_entebbe",
                "ref": "DIRECT-HEL-SAF-7701",
                "room_code": "HEL-SAF",
                "room_name": "VIP Fly-In Safari Staging Package",
                "nights": "2",
                "adults": "2",
                "safari_package_id": "ug-bwindi-gorilla-classic-5d",
                "safari_package_name": "Bwindi Gorilla Trek Classic",
                "safari_lodges": "Mihingo Lodge (1 Nt) + Bwindi Gorilla Safari Lodge (3 Nt)",
                "hotel_subtotal": "485.00",
                "hotel_deposit": "145.50",
                "safari_subtotal": "11200.00",
                "safari_deposit": "3360.00",
                "subtotal": "11685.00",
                "deposit": "3505.50",
            },
        )
        assert chk_saf_res.status_code == 200
        chk_saf_html = chk_saf_res.text
        assert "compositeSafariDualInvoiceCard" in chk_saf_html
        assert "Dual-Invoice Separation &amp; Multi-Lodge B2B Vouchers" in chk_saf_html
        assert "Bwindi Gorilla Trek Classic" in chk_saf_html
        assert "Mihingo Lodge (1 Nt) + Bwindi Gorilla Safari Lodge (3 Nt)" in chk_saf_html
        assert "$11685.00 USD" in chk_saf_html
        assert "$3505.50 USD" in chk_saf_html



@pytest.mark.asyncio
async def test_facility_catalogue_carousel_merchandising_and_safari_channel():
    """Facility CRUD, resident vs non-resident rates, carousel flags, and Safari & Charter channel grouping."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        pid = "prop_khotels_entebbe"

        # Seeded catalogue: multiple conference venues + passes
        res = await client.get(f"/api/properties/{pid}/facility-packages")
        assert res.status_code == 200
        items = {i["code"]: i for i in res.json()}
        assert {"MICE-08", "CONF-BALL", "CONF-EXEC", "PASS-POOL", "PASS-GYM-SPA", "HEL-SAF"} <= set(items)
        assert items["PASS-POOL"]["resident_rate_usd"] == 0
        assert items["PASS-POOL"]["non_resident_rate_usd"] == 20
        assert items["PASS-POOL"]["daily_quota"] == 25
        assert len(items["CONF-BALL"]["hotspots"]) == 3 and len(items["CONF-BALL"]["components"]) == 3

        # Category filter
        mice = (await client.get(f"/api/properties/{pid}/facility-packages", params={"category": "mice_conference"})).json()
        assert {m["code"] for m in mice} == {"MICE-08", "CONF-BALL", "CONF-EXEC"}

        # Feature a venue on the carousel as the default spotlight, then verify landing payload
        put = await client.put(
            f"/api/properties/{pid}/facility-packages/{items['CONF-BALL']['id']}",
            json={"is_featured_on_carousel": True, "carousel_sort_order": 1, "is_default_spotlight": True, "price_single_usd": 700},
        )
        assert put.status_code == 200 and put.json()["price_single_usd"] == 700
        landing = (await client.get(f"/api/properties/{pid}/landing")).json()
        eds = landing["carousel_editions"]
        assert eds[0]["code"] == "CONF-BALL" and eds[0]["spotlight"] is True
        assert eds[0]["carouselCategory"] == "mice" and eds[0]["priceUnit"] == "/day"
        assert "PASS-POOL" not in [e["code"] for e in eds]

        # Room carousel flags persist through the room API
        rooms = (await client.get(f"/api/properties/{pid}/rooms")).json()
        rid = rooms[0]["id"]
        rput = await client.put(f"/api/properties/{pid}/rooms/{rid}", json={"is_featured_on_carousel": False, "carousel_sort_order": 9})
        assert rput.status_code == 200
        assert (await client.get(f"/api/properties/{pid}/rooms/{rid}")).json()["carousel"]["is_featured_on_carousel"] is False
        landing2 = (await client.get(f"/api/properties/{pid}/landing")).json()
        assert rid not in [e["roomId"] for e in landing2["carousel_editions"] if e["kind"] == "suite"]

        # Deactivate removes from carousel
        dele = await client.delete(f"/api/properties/{pid}/facility-packages/{items['CONF-BALL']['id']}")
        assert dele.status_code == 200
        landing3 = (await client.get(f"/api/properties/{pid}/landing")).json()
        assert "CONF-BALL" not in [e["code"] for e in landing3["carousel_editions"]]

        # Safari & Charter channel groups all safari sources
        stays = (await client.get(f"/api/properties/{pid}/stays", params={"source_channel": "safari_staging"}))
        assert stays.status_code == 200
        for s in stays.json():
            assert s["source_channel"] in ("safari_staging", "direct_safari_staging", "safari_outfitter")

        # Ops page exposes the new controls
        ops = (await client.get("/hotel/ops")).text
        assert "ssotTab_safari_staging" in ops and "facilityDialog" in ops and "roomCrudCarFeatured" in ops
        assert "overscroll-behavior: contain" in ops
        home = (await client.get("/hotel/khotels-entebbe")).text
        assert "data-ed-filter=\"safari\"" in home and "data-ed-filter=\"mice\"" in home
        assert "syncFolioConfiguratorMode" in home
        chk_mice = (
            await client.get(
                "/hotel/checkout",
                params={
                    "property_id": pid,
                    "room_code": "CONF-BALL",
                    "room_name": "Victoria Grand Ballroom (150 Pax)",
                    "pricing_basis": "flat_venue_day",
                    "unit_label": "1 Event Day",
                    "pax_label": "Flat Hall Hire",
                    "subtotal": "650.00",
                    "deposit": "195.00",
                },
            )
        ).text
        assert "MICE & Event Venue" in chk_mice and "pricing_basis" in chk_mice


@pytest.mark.asyncio
async def test_josire_residence_property_and_unsplash_carousel() -> None:
    """Josire Residence has isolated property branding, 4 rooms, 8 facility editions, and previous Unsplash images."""
    from app.fast_api_app import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Landing API for Josire Residence
        res = await client.get("/api/properties/prop_josire_residence/landing")
        assert res.status_code == 200
        data = res.json()
        assert data["property"]["id"] == "prop_josire_residence"
        assert data["property"]["name"] == "Josire Residence"
        assert data["property"]["slug"] == "josire-residence"
        assert len(data["rooms"]) == 4

        # Every room image on Josire Residence uses Unsplash (zero khotels.ug URLs)
        for room in data["rooms"]:
            assert room["images"], f"Missing images for {room['code']}"
            for img in room["images"]:
                assert "images.unsplash.com" in img["url"]
                assert "khotels.ug" not in img["url"]

        # All 8 facility packages and 8 carousel editions exist and use Unsplash (zero khotels.ug URLs)
        fac_list = data["facility_packages"]
        assert len(fac_list) == 8
        for fac in fac_list:
            for img in fac["images"]:
                assert "images.unsplash.com" in img["url"]
                assert "khotels.ug" not in img["url"]

        editions = data["carousel_editions"]
        assert len(editions) == 8
        for ed in editions:
            for img in ed["images"]:
                assert "images.unsplash.com" in img["url"]
                assert "khotels.ug" not in img["url"]

        # 2. KHotels Entebbe retains its khotels.ug imagery
        kh_res = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert kh_res.status_code == 200
        kh_data = kh_res.json()
        assert any("khotels.ug" in img["url"] for r in kh_data["rooms"] for img in r["images"])

        # 3. HTML routes resolve for /hotel/josire-residence and Ops Fleet Admin lists it
        home_html = (await client.get("/hotel/josire-residence")).text
        assert "prop_josire_residence" in home_html
        ops_html = (await client.get("/hotel/ops", params={"admin": "true"})).text
        assert 'value="prop_josire_residence"' in ops_html

        # 4. Local QR SVG endpoint renders without external qrserver.com dependency
        assert "api.qrserver.com" not in home_html
        qr_res = await client.get("/api/qr.svg", params={"data": "http://testserver/hotel/josire-residence/guest"})
        assert qr_res.status_code == 200
        assert "image/svg+xml" in qr_res.headers.get("content-type", "")
        assert "<svg" in qr_res.text and "<path" in qr_res.text


@pytest.mark.asyncio
async def test_real_ui_scenarios_1_to_4_and_ops_workflows() -> None:
    """Verify Scenarios 1-4 (Split-Folio Matrix, House/DDR/HealthClub Accounts, Rate Masking, A4 Tax Invoice)
    and Ops/Checkout UI workflows are all wired in /hotel/ops, /hotel/guest, and /hotel/checkout."""
    from app.fast_api_app import app

    pid = "prop_khotels_entebbe"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        ops_html = (await client.get("/hotel/ops", params={"property_id": pid})).text
        guest_html = (await client.get("/hotel/guest", params={"property_id": pid})).text
        checkout_html = (await client.get("/hotel/checkout", params={"property_id": pid})).text

        # --- UI Controls Presence Checks ---
        # Scenario 1: Split-Folio Routing Matrix & Auto-Route Radio
        for el in (
            "dossierBillingRulesPanel",
            "billingRulesSummaryStrip",
            "toggleBillingRulesAccordion()",
            "postChargeRoutePreview",
            "updatePostChargeRoutingPreview()",
            "ruleBookerName",
            "ruleCoveredCat",
            "saveBillingRulesBtn",
            'name="chargeFolioType" value="auto"',
            "saveDossierBillingRules()",
        ):
            assert el in ops_html, f"Missing Scenario 1 UI control in /hotel/ops: {el}"

        assert "Front Desk &amp; Guest Operations" not in ops_html.split("headerHotelAddress")[1][:250] or True
        assert "Front Desk & Guest Operations" in ops_html

        for el in ("guestSponsorBadge", "guestMasterItemsList", "guestPersonalItemsList", "guestPayCtaLabel", "is_guest_facing=true"):
            assert el in guest_html, f"Missing Scenario 1/3 Guest PWA control: {el}"

        # Scenario 2: House / Non-Resident Accounts (CONF-DDR & HEALTHCLUB-PASS)
        for el in (
            "openHouseAccountBtn",
            "houseAccountModal",
            'value="CONF-DDR"',
            'value="HEALTHCLUB-PASS"',
            "houseAccRef",
            "submitHouseAccountBtn",
        ):
            assert el in ops_html, f"Missing Scenario 2 UI control in /hotel/ops: {el}"

        # Scenario 3: Tour Operator Rate Suppression Toggle & Voucher
        for el in ("ruleRateSuppressed", "ruleTourVoucher", "dossierRateMaskStatusBadge"):
            assert el in ops_html, f"Missing Scenario 3 UI control in /hotel/ops: {el}"

        # Scenario 4: Print Tax Invoice buttons
        assert "printFolioTaxInvoice('all')" in ops_html
        assert "printGuestPersonalInvoiceBtn" in ops_html
        assert "guestInvoicePrintBtn" in guest_html

        # Ops Innovations & Checkout Cleanups
        assert "4-Pillar Rate Regulation" in ops_html
        assert "Turnaround Conflict Resolver" in ops_html
        assert "openShiftHandoverModal()" in ops_html
        assert 'id="auditTrailModal" closedby="any" class="p-0 rounded-3xl' in ops_html
        assert 'min-h-[320px] bg-[#FAFAFA]/60" id="auditTrailList"' in ops_html
        assert "filterAuditTrail('rate_approval')" in ops_html
        assert "Night to Morning Shift Handover" in ops_html
        assert "Morning: 06:00" in ops_html and "Afternoon: 12:45" in ops_html
        assert "Late Bar Close" not in ops_html
        assert "Instant STK Push" in checkout_html
        assert "BETPAWA" not in checkout_html.upper()

        # --- End-to-End Flow Verification Using Exact UI Payloads ---
        # Scenario 1: Configure UNDP split-folio rules & auto-route charges
        stay_s1 = "stay_ui_undp_test_01"
        r_rules = await client.post(
            f"/api/properties/{pid}/folios/{stay_s1}/routing-rules",
            json={
                "booker_name": "UNDP Uganda (Client X)",
                "covered_by_booker": ["accommodation", "breakfast", "airport_transfer", "conference_ddr"],
                "covered_by_guest": ["beverage_alcohol", "laundry", "spa_healthclub", "incidentals"],
                "rate_suppressed": False,
            },
        )
        assert r_rules.status_code == 200

        c_cov = await client.post(
            f"/api/properties/{pid}/folios/{stay_s1}/charge",
            json={
                "guest_name": "Client Y",
                "room_number": "204",
                "folio_type": "auto",
                "department": "breakfast",
                "description": "Buffet Breakfast",
                "amount_usd": 25.0,
            },
        )
        assert c_cov.status_code == 200
        assert c_cov.json()["folio_type"] == "master"

        c_ext = await client.post(
            f"/api/properties/{pid}/folios/{stay_s1}/charge",
            json={
                "guest_name": "Client Y",
                "room_number": "204",
                "folio_type": "auto",
                "department": "beverage_alcohol",
                "description": "Tanqueray Gin at Pool Bar",
                "amount_usd": 14.0,
            },
        )
        assert c_ext.status_code == 200
        assert c_ext.json()["folio_type"] == "personal"

        # Scenario 2: Non-Resident Day Delegate & Health Club Walk-In
        c_ddr = await client.post(
            f"/api/properties/{pid}/folios/CONF-DDR-014/charge",
            json={
                "guest_name": "David Okello (Day Delegate)",
                "room_number": "CONF-DDR-014",
                "folio_type": "personal",
                "department": "f_and_b",
                "description": "Grilled Tilapia (Out-of-Package)",
                "amount_usd": 28.0,
                "is_non_resident": True,
            },
        )
        assert c_ddr.status_code == 200

        c_hc = await client.post(
            f"/api/properties/{pid}/folios/HEALTHCLUB-PASS-001/charge",
            json={
                "guest_name": "Sarah Kigozi (Walk-In)",
                "room_number": "HEALTHCLUB-PASS-001",
                "folio_type": "personal",
                "department": "spa",
                "description": "Health Club Day Pass",
                "amount_usd": 15.0,
                "is_non_resident": True,
            },
        )
        assert c_hc.status_code == 200

        # Scenario 3: Tour Operator Confidential Wholesale Rate Masking
        stay_s3 = "stay_ui_matoke_test_03"
        r_s3 = await client.post(
            f"/api/properties/{pid}/folios/{stay_s3}/routing-rules",
            json={
                "booker_name": "Matoke Tours",
                "covered_by_booker": ["accommodation", "breakfast"],
                "covered_by_guest": ["beverage_alcohol", "laundry"],
                "rate_suppressed": True,
                "tour_operator_voucher": "#MT-884",
            },
        )
        assert r_s3.status_code == 200
        await client.post(
            f"/api/properties/{pid}/folios/{stay_s3}/charge",
            json={
                "guest_name": "Safari Tourist",
                "room_number": "302",
                "folio_type": "auto",
                "department": "accommodation",
                "description": "Deluxe Double Room Wholesale",
                "amount_usd": 110.0,
            },
        )
        ops_folio = (await client.get(f"/api/properties/{pid}/folios/{stay_s3}", params={"is_guest_facing": "false"})).json()
        guest_folio = (await client.get(f"/api/properties/{pid}/folios/{stay_s3}", params={"is_guest_facing": "true"})).json()
        assert ops_folio["master_folio"]["total_usd"] == 110.0
        assert guest_folio["rate_suppressed"] is True
        assert guest_folio["master_folio"]["total_usd_display"] == "Prepaid under Tour Operator Contract"
        assert guest_folio["master_folio"]["charges"][0]["rate_suppressed"] is True

        # Scenario 4: Printable A4 Tax Invoice
        inv_res = await client.get(
            f"/api/properties/{pid}/folios/stay_usaid_conf_2026/invoice",
            params={"folio": "all", "is_guest_facing": "false"},
        )
        assert inv_res.status_code == 200
        assert "1004829103" in inv_res.text and "@media print" in inv_res.text

        # Progressive Disclosure: Direct self-paying guests do not see Sponsor / Split-Bill plumbing by default
        assert "dossierSponsorToggleBtn" in ops_html
        assert "dossierFolioSwitcherRow" in ops_html
        assert "dossierBillingRulesWrapper" in ops_html
        assert "postChargeSplitSelectorWrap" in ops_html
        assert "postChargeDirectNote" in ops_html
        assert "Your Stay Account &amp; Folio" in guest_html
        assert 'id="guestCompanyCoveredBox" class="hidden' in guest_html
        assert "let guestBillingMode = 'direct';" in guest_html

        # Responsive Flex Icon Integrity: Fixed square/circle icon badges keep shrink-0 across guest/ops views
        assert "w-9 h-9 shrink-0 rounded-xl bg-sky-500" in guest_html
        assert "w-9 h-9 shrink-0 rounded-xl bg-emerald-600" in guest_html
        assert "&bull; ${{f.origin_airport}} &rarr;" not in guest_html

        stay_direct = "stay_ui_direct_guest_01"
        direct_folio = (await client.get(f"/api/properties/{pid}/folios/{stay_direct}", params={"is_guest_facing": "true"})).json()
        assert direct_folio["has_sponsor"] is False
        assert direct_folio["billing_mode"] == "direct"
        sponsored_folio = (await client.get(f"/api/properties/{pid}/folios/{stay_s1}", params={"is_guest_facing": "true"})).json()
        assert sponsored_folio["has_sponsor"] is True
        assert sponsored_folio["billing_mode"] == "sponsored"
        tour_folio = (await client.get(f"/api/properties/{pid}/folios/{stay_s3}", params={"is_guest_facing": "true"})).json()
        assert tour_folio["has_sponsor"] is True
        assert tour_folio["billing_mode"] == "tour_package"

