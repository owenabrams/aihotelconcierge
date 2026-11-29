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
"""Phase 4 integration tests: package/lodge media, Safari file links, and proposal UI."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from app.adapters.media import LocalMediaStorage
from app.admin_models import MediaAssetORM
from app.auth import require_case_access
from app.db import session_scope
from app.live_safari import LiveSafariManager, make_proposal_token
from app.settings import Settings, get_settings
from app.state_schema import (
    ClientProfile,
    PaymentRecord,
    SafariCase,
    SafariJourneyStep,
    TripPreferences,
)
from app.tools.catalogue_tools import PriceCalculatorOutput
from app.tools.proposal_generator import (
    _build_stay_cards,
    compute_adjusted_pricing,
    render_proposal_html,
    render_proposal_premium_html,
    ProposalAdjustments,
)
from app.tools.safari_media import (
    _EXCLUSIVE_PACKAGE_IMAGES,
    _LODGE_PHOTO_POOL,
    curated_lodge_photo_url,
    curated_package_photo_url,
)
from app.visual_surfaces import VisualSurface, resolve_visual_surface

from .conftest import internal_headers, publish_test_package

_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PUBLIC_LANDING = _REPO_ROOT / "frontend" / "client-portal" / "public" / "landing"


def _minimal_pdf_bytes() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<<>>endobj\n"
        b"trailer<<>>\n"
        b"%%EOF\n"
    )


def _minimal_png_bytes() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
        b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_package_hero_media_and_visual_surface_compatibility() -> None:
    """All 12 packages map to exclusive existing WebPs disjoint from lodges, and PACKAGE_HERO resolves legacy proposal_hero."""
    assert len(_EXCLUSIVE_PACKAGE_IMAGES) == 12
    pkg_urls = set(_EXCLUSIVE_PACKAGE_IMAGES.values())
    assert len(pkg_urls) == 12

    for pkg_id, url in _EXCLUSIVE_PACKAGE_IMAGES.items():
        assert url.startswith("/client/landing/pkg-")
        assert url.endswith("-800.webp")
        filename = url.rsplit("/", 1)[-1]
        assert (_PUBLIC_LANDING / filename).is_file(), f"Missing {filename} on disk"
        assert curated_package_photo_url({"id": pkg_id}) == url

    assert "/client/landing/dancer-800.webp" not in _LODGE_PHOTO_POOL
    assert set(_LODGE_PHOTO_POOL).isdisjoint(pkg_urls)
    zanzibar_lodge_url = curated_lodge_photo_url("White Sand Luxury Villas", "Zanzibar Coast")
    assert zanzibar_lodge_url == "/client/landing/zanzibar-beach-800.webp"

    legacy_asset = {
        "id": "a1",
        "entity_type": "package",
        "entity_id": "tz-serengeti-classic-7d",
        "asset_kind": "hero",
        "usage": "proposal_hero",
        "storage_url": "/client/landing/pkg-serengeti-classic-800.webp",
        "is_active": True,
    }
    resolved = resolve_visual_surface(
        VisualSurface.PACKAGE_HERO,
        [legacy_asset],
        entity_ids=["tz-serengeti-classic-7d"],
    )
    assert resolved.url == "/client/landing/pkg-serengeti-classic-800.webp"


@pytest.mark.asyncio
async def test_require_case_access_supports_dev_token_query_when_auth_enabled() -> None:
    """When AUTH_DISABLED=false and FIREBASE_AUTH_ENABLED=false, ?token=dev-token-... grants staff access."""
    case = SafariCase(
        id="case-auth-query",
        user_id="u1",
        company_id="bigten",
        client=ClientProfile(name="Noah S.", email="noah@example.com"),
    )
    strict_settings = Settings(
        AUTH_DISABLED=False,
        FIREBASE_AUTH_ENABLED=False,
        PROPOSAL_TOKEN_SECRET="test-secret",
    )
    principal = await require_case_access(
        case,
        authorization=None,
        token="dev-token-ops@bigtensafaris.com",
        settings=strict_settings,
    )
    assert principal.is_staff is True
    assert principal.email == "ops@bigtensafaris.com"


@pytest.mark.asyncio
async def test_safari_file_and_document_routes_support_token_view_and_download(
    api_client, tmp_path
) -> None:
    """Every Safari file route supports ?t= and ?token=, ?download=1, PDF .pdf storage, and /view HTML."""
    # Verify LocalMediaStorage stores PDF bytes with `.pdf` extension rather than `.bin`.
    store = LocalMediaStorage(root=tmp_path)
    await store.put("case-pdf-ext", "art-pdf-1", _minimal_pdf_bytes(), "application/pdf")
    assert (tmp_path / "case-pdf-ext" / "media" / "art-pdf-1.pdf").is_file()
    got_bytes, got_ct = await store.get("case-pdf-ext", "art-pdf-1")
    assert got_ct == "application/pdf"
    assert got_bytes.startswith(b"%PDF")

    package_id = "tz-serengeti-budget-camping-6d"
    await publish_test_package(package_id)
    company_id = get_settings().DEFAULT_COMPANY_ID
    async with session_scope() as session:
        session.add(
            MediaAssetORM(
                id="pkg_hero_test_phase4",
                company_id=company_id,
                entity_type="package",
                entity_id=package_id,
                asset_kind="hero",
                usage="package_hero",
                storage_url="/client/landing/pkg-serengeti-budget-camping-800.webp",
                alt_text="Serengeti",
                sort_order=0,
                is_active=True,
            )
        )
        await session.commit()

    pkgs_resp = await api_client.get("/api/admin/packages?active_only=false")
    assert pkgs_resp.status_code == 200
    pkg_row = next(p for p in pkgs_resp.json()["packages"] if p["id"] == package_id)
    assert pkg_row["hero_image_url"] == "/client/landing/pkg-serengeti-budget-camping-800.webp"

    created = await api_client.post(
        "/api/cases",
        json={"name": "Noah S.", "email": "noah@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]
    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Noah S.", "email": "noah@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    prop_resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": package_id, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert prop_resp.status_code == 200
    prop_token = make_proposal_token(case_id, 1, secret=get_settings().PROPOSAL_TOKEN_SECRET)

    # Seed memoir PDF so /memoir route returns 200 for both ?t= and ?token= + ?download=0.
    from app.db import CaseRepository

    memoir_id = "memoir-v1-test"
    async with session_scope() as session:
        repo = CaseRepository(session)
        manager = LiveSafariManager(repo, session_service=None, settings=get_settings())
        await manager.store_artifact_bytes(
            case_id,
            f"{memoir_id}-pdf",
            _minimal_pdf_bytes(),
            content_type="application/pdf",
            title="Safari Memoir",
            kind="memoir_pdf",
        )
        c = await repo.get(case_id)
        assert c is not None
        updated_c = c.model_copy(update={"memoir_artifact_id": memoir_id, "memoir_version": 1})
        await repo.save(updated_c)

    # Upload both PNG permit and PDF vaccination card
    up_png = await api_client.post(
        f"/api/cases/{case_id}/documents?t={prop_token}",
        data={"doc_type": "permit", "title": "Park Permit"},
        files={"file": ("permit.png", _minimal_png_bytes(), "image/png")},
    )
    assert up_png.status_code == 200, up_png.text
    docs = up_png.json()["case"]["travel_documents"]
    png_doc_id = docs[-1]["id"]

    up_pdf = await api_client.post(
        f"/api/cases/{case_id}/documents?t={prop_token}",
        data={"doc_type": "vaccination", "title": "Yellow Fever Card"},
        files={"file": ("yellow_fever.pdf", _minimal_pdf_bytes(), "application/pdf")},
    )
    assert up_pdf.status_code == 200, up_pdf.text
    pdf_doc_id = up_pdf.json()["case"]["travel_documents"][-1]["id"]

    # Raw inline + ?token= + ?download=1 + nosniff
    for did, expect_ct in [(png_doc_id, "image/png"), (pdf_doc_id, "application/pdf")]:
        r_t = await api_client.get(f"/api/cases/{case_id}/documents/{did}?t={prop_token}")
        assert r_t.status_code == 200
        assert r_t.headers["content-type"].startswith(expect_ct)
        assert "inline" in r_t.headers["content-disposition"]
        assert r_t.headers.get("x-content-type-options") == "nosniff"

        r_tok = await api_client.get(
            f"/api/cases/{case_id}/documents/{did}?token={prop_token}&download=1"
        )
        assert r_tok.status_code == 200
        assert r_tok.headers["content-disposition"].startswith("attachment;")
        assert r_tok.headers.get("x-content-type-options") == "nosniff"

        r_view = await api_client.get(f"/api/cases/{case_id}/documents/{did}/view?token={prop_token}")
        assert r_view.status_code == 200
        assert "Download" in r_view.text
        assert "Open raw file" in r_view.text
        assert not _EMOJI_RE.search(r_view.text)

    # Proposal HTML, PDF, Folio Statement HTML/PDF, and Memoir accept both ?t= and ?token=
    for path in [
        f"/api/proposals/{case_id}/1?token={prop_token}",
        f"/api/proposals/{case_id}/1/pdf?token={prop_token}&download=0",
        f"/api/cases/{case_id}/folio/statement?token={prop_token}",
        f"/api/cases/{case_id}/folio/statement/pdf?token={prop_token}&download=1",
        f"/api/cases/{case_id}/memoir?token={prop_token}&download=0",
        f"/api/cases/{case_id}/memoir?t={prop_token}",
    ]:
        res = await api_client.get(path)
        assert res.status_code == 200, f"GET {path} failed: {res.status_code} {res.text[:200]}"
    mem_inline = await api_client.get(f"/api/cases/{case_id}/memoir?token={prop_token}&download=0")
    assert "inline;" in mem_inline.headers["content-disposition"]
    mem_att = await api_client.get(f"/api/cases/{case_id}/memoir?t={prop_token}")
    assert "attachment;" in mem_att.headers["content-disposition"]


def test_proposal_ui_omits_phantom_stays_formats_seasonal_delta_and_state_cta() -> None:
    """Proposal HTML drops blank-lodge departure days, renders signed seasonal delta, and tracks deposit status."""
    package = {
        "id": "ug-bwindi-gorilla-classic-5d",
        "name": "Bwindi Gorilla Trekking Classic",
        "tier": "classic",
        "duration_days": 5,
        "parks": ["Lake Mburo", "Bwindi Impenetrable Forest"],
        "hero_image_url": "/client/landing/pkg-bwindi-gorilla-classic-800.webp",
        "lodges": [
            {
                "id": "mburo-eagle-nest",
                "name": "Mihingo Lodge",
                "park": "Lake Mburo",
                "nights": 1,
                "hero_image_url": "/client/landing/lodge-mihingo-kopje-800.webp",
            },
            {
                "id": "bwindi-gorilla-safari-lodge",
                "name": "Bwindi Gorilla Safari Lodge",
                "park": "Bwindi Impenetrable Forest",
                "nights": 3,
                "hero_image_url": "/client/landing/lodge-bwindi-forest-villa-800.webp",
            },
        ],
        "itinerary": [
            {
                "day_number": 1,
                "headline": "Entebbe to Lake Mburo",
                "location": "Lake Mburo",
                "lodge_id": "mburo-eagle-nest",
                "lodge_name": "Mihingo Lodge",
                "description": "Transfer south to granite kopjes.",
                "meals": ["Lunch", "Dinner"],
            },
            {
                "day_number": 2,
                "headline": "Lake Mburo to Bwindi",
                "location": "Bwindi Impenetrable Forest",
                "lodge_id": "bwindi-gorilla-safari-lodge",
                "lodge_name": "Bwindi Gorilla Safari Lodge",
                "description": "Scenic highland transfer to Rushaga.",
                "meals": ["Breakfast", "Lunch", "Dinner"],
            },
            {
                "day_number": 3,
                "headline": "Mountain Gorilla Tracking",
                "location": "Bwindi Impenetrable Forest",
                "lodge_id": "bwindi-gorilla-safari-lodge",
                "lodge_name": "Bwindi Gorilla Safari Lodge",
                "description": "Guided dawn gorilla trek in Rushaga.",
                "meals": ["Breakfast", "Lunch", "Dinner"],
            },
            {
                "day_number": 4,
                "headline": "Batwa Trail & Forest Canopy",
                "location": "Bwindi Impenetrable Forest",
                "lodge_id": "bwindi-gorilla-safari-lodge",
                "lodge_name": "Bwindi Gorilla Safari Lodge",
                "description": "Morning community walk and forest views.",
                "meals": ["Breakfast", "Lunch", "Dinner"],
            },
            {
                "day_number": 5,
                "headline": "Return Flight to Entebbe & Departure",
                "location": "Entebbe, Uganda",
                "lodge_id": None,
                "lodge_name": "",
                "description": "Morning flight from Kihihi to Entebbe.",
                "meals": ["Breakfast"],
            },
        ],
        "includes": ["gorilla trekking permit", "4x4 safari vehicle"],
        "excludes": ["international flights"],
    }

    stays = _build_stay_cards(
        package,
        package["itinerary"],
        exclude_urls={package["hero_image_url"]},
    )
    stay_names = [s["lodge_name"] for s in stays]
    assert stay_names == ["Mihingo Lodge", "Bwindi Gorilla Safari Lodge"]
    assert "Entebbe, Uganda" not in stay_names

    base_pricing = PriceCalculatorOutput(
        package_id=package["id"],
        party_size=2,
        month="jul",
        base_usd=11200.0,
        seasonal_multiplier=1.2,
        subtotal_usd=13440.0,
        extras=[],
        total_usd=13440.0,
        deposit_pct=30.0,
        deposit_usd=4032.0,
    )
    adjusted = compute_adjusted_pricing(base_pricing, ProposalAdjustments())

    pending_case = SafariCase(
        id="case-noah-pending",
        user_id="u-noah",
        current_step=SafariJourneyStep.PROPOSAL_SENT,
        client=ClientProfile(name="Noah & Sofia", email="noah@example.com"),
        preferences=TripPreferences(travel_month="jul", party_size=2),
    )
    html_pending = render_proposal_html(
        pending_case,
        package,
        adjusted,
        version=1,
        accept_url="http://127.0.0.1:8000/client/?case_id=case-noah-pending&t=tok1",
        assigned_specialist="Sarah Namukasa",
        follow_up={
            "weather": "Crisp highland mornings near 10C.",
            "packing": ["Waterproof hiking boots", "Rain shell"],
            "did_you_know": "Bwindi protects nearly half of the world's mountain gorillas.",
        },
        pdf_url="http://127.0.0.1:8000/api/proposals/case-noah-pending/1/pdf?t=tok1",
    )

    assert not _EMOJI_RE.search(html_pending)
    assert "+$2,240.00" in html_pending
    assert "$11,200.00" in html_pending
    assert "$5,600.00 per person x 2" in html_pending
    assert "Gorilla trekking permit" in html_pending
    assert "4x4 safari vehicle" in html_pending
    assert "Sarah Namukasa" in html_pending
    assert "Download PDF" in html_pending
    assert "Reserve my safari" in html_pending
    assert "Deposit Received" not in html_pending
    assert '<img src="/client/landing/pkg-bwindi-gorilla-classic-800.webp" class="hero-img"' in html_pending
    assert 'fetchpriority="high"' in html_pending
    # Ensure hero <img> never carries loading="lazy"
    hero_img_tag = html_pending.split('class="hero-img"', 1)[0] + 'class="hero-img"' + html_pending.split('class="hero-img"', 1)[1].split(">", 1)[0]
    assert 'loading="lazy"' not in hero_img_tag
    assert 'loading="lazy"' in html_pending  # present on below-the-fold stay photos
    # Stays section should only list the two real lodges, never an Entebbe stay card
    stays_section = html_pending.split('id="stays"', 1)[1].split("</section>", 1)[0]
    assert "Entebbe, Uganda" not in stays_section
    assert "Mihingo Lodge" in stays_section
    assert "Bwindi Gorilla Safari Lodge" in stays_section

    paid_case = pending_case.model_copy(
        update={
            "current_step": SafariJourneyStep.PRE_DEPARTURE,
            "payment": PaymentRecord(
                checkout_session_id="cs_test",
                amount=403200,
                currency="usd",
                event_id="evt_test",
                status="confirmed",
                kind="deposit",
            ),
        }
    )
    html_paid = render_proposal_html(
        paid_case,
        package,
        adjusted,
        version=1,
        accept_url="http://127.0.0.1:8000/client/?case_id=case-noah-pending&t=tok1",
    )
    assert "Deposit Received" in html_paid
    assert "Reserve my safari" not in html_paid

    premium_html = render_proposal_premium_html(
        pending_case,
        package,
        version=1,
        accept_url="http://127.0.0.1:8000/client/?case_id=case-noah-pending&t=tok1",
        assigned_specialist="Sarah Namukasa",
    )
    assert not _EMOJI_RE.search(premium_html)
    assert "Your African Safari" not in premium_html or package["name"] in premium_html
    assert "Mihingo Lodge" in premium_html
    assert "Wanderlust Safaris" not in premium_html
