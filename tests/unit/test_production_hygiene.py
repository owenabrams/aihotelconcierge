from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import agent_models
from app.adapters.artifacts import LocalArtifactStorage
from app.adapters.media import LocalMediaStorage
from app.admin_models import TenantControlsORM
from app.chat_service import _state_delta_for_case
from app.db import CaseRepository, ensure_default_company
from app.hotel_models import (
    AbandonedBookingInsightORM,
    ApprovalRequestORM,
    FlightArrivalTrackingORM,
    FolioChargeRecordORM,
    GuestServiceRequestORM,
    HotelStaffNotificationORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    RoomImageORM,
)
from app.map_providers.settings import build_map_config_payload
from app.memoir import _fallback_html_to_pdf
from app.production_hygiene import replace_blocked_khotels_urls, run_production_data_hygiene
from app.safari_coordinator.agent import _build_case_summary
from app.settings import Settings, resolve_public_asset_url
from app.showcase_seed import (
    PIPELINE_FULL_SHOWCASE_IDS,
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_POST_TRIP_ID,
    SHOWCASE_PRE_DEPARTURE_ID,
)
from app.state_schema import Base, ClientProfile, SafariCase, SafariJourneyStep
from app.story_models import CampfireMessageORM, MapProviderConfigORM, MemoirEditionORM


def test_resolve_public_asset_url_prefixes_subpath():
    s = Settings(APP_BASE_PATH="/aihotelconcierge", PUBLIC_BASE_URL="https://microsavings.vercel.app/aihotelconcierge")
    assert resolve_public_asset_url("/client/landing/lion-pride-800.webp", s) == "/aihotelconcierge/client/landing/lion-pride-800.webp"
    assert resolve_public_asset_url("/aihotelconcierge/client/landing/lion-pride-800.webp", s) == "/aihotelconcierge/client/landing/lion-pride-800.webp"
    assert resolve_public_asset_url("https://images.unsplash.com/photo-1.jpg", s) == "https://images.unsplash.com/photo-1.jpg"


def test_fallback_html_to_pdf_produces_valid_pdf():
    pdf = _fallback_html_to_pdf("<h1>Safari Memoir</h1><p>Gorilla trek at Bwindi Forest.</p>")
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert len(pdf) > 250


def test_replace_blocked_khotels_urls():
    out = replace_blocked_khotels_urls("https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp")
    assert out is not None and "images.unsplash.com" in out and "khotels.ug" not in out


@pytest.mark.asyncio
async def test_run_production_data_hygiene_full_end_to_end(tmp_path: Path):
    agent_models.clear_runtime_retirements()
    db_path = tmp_path / "hygiene.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    media = LocalMediaStorage(root=tmp_path / "media")
    artifacts = LocalArtifactStorage(root=tmp_path / "artifacts")

    try:
        async with session_factory() as session:
            company = await ensure_default_company(session)
            company_id = company.id

            # Seed known orphan/test Safari probe before hygiene
            repo = CaseRepository(session)
            await repo.create(
                SafariCase(
                    id="9bb874d46b3e432f98dcdd208225f580",
                    user_id="audit.probe@example.com",
                    company_id=company_id,
                    current_step=SafariJourneyStep.QUALIFYING,
                    client=ClientProfile(name="AI Audit Probe", email="audit.probe@example.com"),
                )
            )

            # Run hygiene twice to confirm idempotency
            await run_production_data_hygiene(
                session,
                company_id=company_id,
                media_storage=media,
                artifact_storage=artifacts,
            )
            summary = await run_production_data_hygiene(
                session,
                company_id=company_id,
                media_storage=media,
                artifact_storage=artifacts,
            )
            assert summary["status"] == "ok"
            assert summary["safari_pipeline"]["total_stages"] == 8

            # 1. Orphan deleted & all 8 Safari stages present chronologically
            assert await repo.get("9bb874d46b3e432f98dcdd208225f580") is None
            steps_found = set()
            for cid in PIPELINE_FULL_SHOWCASE_IDS:
                c = await repo.get(cid)
                assert c is not None, f"Missing showcase stage {cid}"
                steps_found.add(c.current_step.value)
            assert steps_found == {s.value for s in SafariJourneyStep}

            # 2. Elena paid in full + docs + itinerary dates + agent grounding context
            elena = await repo.get(SHOWCASE_IN_TRIP_ID)
            assert elena is not None
            assert len(elena.payments) == 2
            assert sum(p.amount for p in elena.payments) == 1748000
            assert len(elena.travel_documents) == 3
            assert all(d.date is not None for d in elena.booking.itinerary)
            delta = _state_delta_for_case(elena)
            assert delta["folio_summary"]["status"] == "paid_in_full"
            assert len(delta["documents_summary"]) == 3
            assert isinstance(delta["itinerary_summary"], str) and "Day 1 (" in delta["itinerary_summary"]
            agent_summary = _build_case_summary(delta)
            assert "Folio: status=paid_in_full" in agent_summary
            assert "Travel documents:" in agent_summary

            # 3. Noah chronological future balance_due_date + open extra charge in agent summary + doc bytes in media storage
            noah = await repo.get(SHOWCASE_PRE_DEPARTURE_ID)
            assert noah is not None and noah.preferences.travel_date > datetime.now(timezone.utc).date() + timedelta(days=30)
            noah_delta = _state_delta_for_case(noah)
            assert noah_delta["folio_summary"]["balance_due_date"] > datetime.now(timezone.utc).date().isoformat()
            assert "Additional Gorilla Habituation Permit Upgrade" in _build_case_summary(noah_delta)
            doc_bytes, _ = await media.get(noah.id, "doc-doc_noah_visa")
            assert doc_bytes.startswith(b"%PDF-")

            # 4. Sofia memoir PDF + edition + campfire messages exist
            sofia = await repo.get(SHOWCASE_POST_TRIP_ID)
            assert sofia is not None and sofia.memoir_artifact_id
            pdf_data, _ = await artifacts.get(sofia.id, f"{sofia.memoir_artifact_id}-pdf", content_type="application/pdf")
            assert pdf_data.startswith(b"%PDF-")
            ed = (await session.execute(select(MemoirEditionORM).where(MemoirEditionORM.case_id == sofia.id))).scalars().first()
            assert ed is not None and ed.completeness == "complete"
            cmsgs = (await session.execute(select(CampfireMessageORM).where(CampfireMessageORM.case_id == sofia.id))).scalars().all()
            assert len(cmsgs) >= 2

            # 5. Hotel hygiene: no test stays, no double-booked room 104, Josire has 8 HK units, 0 khotels.ug URLs
            for bad_stay in ("ota_5faeae6821a9", "ota_0862bf423941", "ota_4729286bf143"):
                assert await session.get(OtaBookingLogORM, bad_stay) is None
            sarah = await session.get(OtaBookingLogORM, "ota_exp_9381023")
            assert sarah is not None and "[Room: 204]" in (sarah.raw_email_snippet or "")
            assert await session.get(FlightArrivalTrackingORM, "flt_5e1833f44a") is None
            assert await session.get(GuestServiceRequestORM, "srv_3dafda7e8b") is None
            assert await session.get(ApprovalRequestORM, "appr_khotels_live_equipment_01") is None
            assert await session.get(AbandonedBookingInsightORM, "ab_6df1f3e25a") is None
            assert await session.get(HotelStaffNotificationORM, "notif_khe_live_fb_01") is not None

            josire_hk = (
                await session.execute(
                    select(RoomHousekeepingStatusORM).where(
                        RoomHousekeepingStatusORM.property_id == "prop_josire_residence"
                    )
                )
            ).scalars().all()
            assert len(josire_hk) == 8

            usaid_folios = (
                await session.execute(
                    select(FolioChargeRecordORM).where(
                        FolioChargeRecordORM.stay_ref == "stay_usaid_conf_2026",
                        FolioChargeRecordORM.folio_type == "master",
                    )
                )
            ).scalars().all()
            assert sum(f.amount_usd for f in usaid_folios) == pytest.approx(11540.0)

            kh_urls = [
                img.url
                for img in (await session.execute(select(RoomImageORM))).scalars().all()
                if "khotels.ug" in (img.url or "").lower()
            ]
            assert kh_urls == []

            # 6. Maps enabled cleanly even when billable IMMERSIVE_MAP_PROVIDERS_ENABLED=False
            rows = (await session.execute(select(MapProviderConfigORM))).scalars().all()
            flags = await session.get(TenantControlsORM, company_id)
            map_payload = build_map_config_payload(
                Settings(
                    STORY_EXPERIENCE_ENABLED=True,
                    IMMERSIVE_MAP_ENABLED=True,
                    IMMERSIVE_MAP_PROVIDERS_ENABLED=False,
                ),
                rows=rows,
                scope="tenant",
                tenant_id=company_id,
                tenant_flags=flags,
            )
            assert map_payload["immersiveEnabled"] is True
            assert map_payload["unavailableReason"] is None
            assert "osm-standard" in map_payload["precedence"]

            # 7. Active model override matches regional Vertex or non-Vertex target
            expected_fast = summary["map_and_models"]["effective_fast_model"]
            assert expected_fast in ("gemini-2.5-flash", "gemini-3.8-flash")
            assert agent_models.get_effective_fast_model_id() == expected_fast
    finally:
        agent_models.clear_runtime_retirements()
        await engine.dispose()


def test_hotel_landing_endpoint_returns_200_with_resolved_assets():
    from fastapi.testclient import TestClient
    from app.fast_api_app import app

    with TestClient(app) as client:
        resp = client.get("/api/properties/prop_khotels_entebbe/landing")
        assert resp.status_code == 200
        body = resp.json()
        assert body["property"]["id"] == "prop_khotels_entebbe"
        assert body["branding"]["hero_image_url"]
        assert len(body["rooms"]) >= 1


def test_specialist_prompts_include_live_guest_context_placeholders():
    from app.sub_agents.in_trip.prompt import IN_TRIP_INSTR
    from app.sub_agents.post_trip.prompt import POST_TRIP_INSTR
    from app.sub_agents.pre_departure.prompt import PRE_DEPARTURE_INSTR

    for instr in (PRE_DEPARTURE_INSTR, IN_TRIP_INSTR, POST_TRIP_INSTR):
        assert "{travel_date?}" in instr
        assert "{folio_summary?}" in instr
        assert "{documents_summary?}" in instr
        assert "{itinerary_summary?}" in instr


def test_hotel_stay_chat_endpoint_returns_200_with_room_context():
    from fastapi.testclient import TestClient
    from app.fast_api_app import app

    with TestClient(app) as client:
        resp = client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "stay_ref": "EXP-9381023",
                "message": "What room am I in and when is my check-out?",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "reply" in body and body["reply"]


def test_sync_loaded_adk_agent_models_updates_loaded_agents():
    from app.safari_coordinator.agent import root_agent

    sub_by_name = {sa.name: sa for sa in (root_agent.sub_agents or ())}
    planning_agent = sub_by_name["planning_agent"]

    try:
        agent_models.set_runtime_model_overrides(
            fast="gemini-2.5-flash",
            reasoning="gemini-2.5-pro",
        )
        assert getattr(root_agent.canonical_model, "model", root_agent.canonical_model) == "gemini-2.5-flash"
        assert getattr(planning_agent.canonical_model, "model", planning_agent.canonical_model) == "gemini-2.5-pro"
    finally:
        agent_models.clear_runtime_retirements()


def test_sofia_memoir_preview_endpoint_returns_200():
    from fastapi.testclient import TestClient
    from app.fast_api_app import app

    with TestClient(app) as client:
        resp = client.get(
            "/api/cases/case_sofia_bwindi_memoir_2026/memoir/preview?version=1",
            headers={"Authorization": "Bearer dev-token-audit@bigtensafaris.com"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, dict) and "version" in body





