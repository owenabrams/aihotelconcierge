"""Comprehensive unit and integration tests for SubQ Savant & QVAC VisionPsy2."""

from __future__ import annotations

import json
import subprocess
import tempfile
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
import re
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.adapters.decision_classifier import evaluate_image_decision
from app.adapters.subq_client import (
    MockSubQClient,
    OtaThreadReconciliation,
    SubQClient,
)
from app.auth import Principal, require_staff
from app.db import CaseRepository, create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data
from app.live_safari import LiveSafariManager
from app.memoir import generate_memoir
from app.services.hotel_domain_service import HotelDomainService
from app.services.ota_email_parser import ingest_ota_booking_email
from app.settings import (
    Settings,
    SubQEffectiveConfig,
    effective_local_vision_config,
    effective_subq_config,
    get_settings,
)
from app.state_schema import ClientProfile, ProposalRecord, SafariJourneyStep


def _super_admin_override() -> Principal:
    return Principal(
        uid="test-superadmin",
        email="super@bigten.test",
        is_staff=True,
        company_id="*",
    )


@pytest.mark.asyncio
async def test_runtime_settings_subq_and_visionpsy2_crud_and_capabilities():
    """Admin RuntimeSettings persists SubQ & VisionPsy2 config, masks keys write-only, and exposes non-secret capabilities."""
    await create_all_tables()
    app.dependency_overrides[require_staff] = _super_admin_override
    orig: dict | None = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            initial = await client.get("/api/admin/runtime-settings")
            assert initial.status_code == 200, initial.text
            orig = initial.json()

            put_resp = await client.put(
                "/api/admin/runtime-settings",
                json={
                    "subq_enabled": True,
                    "subq_api_key": "subq-test-secret-xyz",
                    "subq_base_url": "https://subq-staging.example/v1",
                    "subq_model": "subq-savant-1.4-custom",
                    "local_vision_pwa_enabled": True,
                    "local_vision_model_id": "qvac/VisionPsy2-490M",
                    "local_vision_endpoint": "http://127.0.0.1:8081/v1",
                    "local_vision_api_key": "lv-test-secret-abc",
                },
            )
            assert put_resp.status_code == 200, put_resp.text
            saved = put_resp.json()
            assert saved["subq_api_key"] is None
            assert saved["local_vision_api_key"] is None
            assert saved["subq_api_key_configured"] is True
            assert saved["subq_api_key_source"] == "admin_override"
            assert saved["subq_effective_enabled"] is True
            assert saved["subq_model"] == "subq-savant-1.4-custom"
            assert saved["local_vision_api_key_configured"] is True
            assert saved["local_vision_api_key_source"] == "admin_override"

            # Subsequent update omitting secret keys must preserve them
            patch_resp = await client.put(
                "/api/admin/runtime-settings",
                json={"subq_model": "subq-savant-1.4"},
            )
            assert patch_resp.status_code == 200
            patched = patch_resp.json()
            assert patched["subq_api_key_configured"] is True
            assert patched["subq_api_key_source"] == "admin_override"
            assert patched["subq_model"] == "subq-savant-1.4"

            # Public capabilities must NEVER leak secret strings
            caps_resp = await client.get("/api/client/ai-capabilities")
            assert caps_resp.status_code == 200
            caps = caps_resp.json()
            assert "subq-test-secret-xyz" not in caps_resp.text
            assert "lv-test-secret-abc" not in caps_resp.text
            assert caps["subq_long_context_available"] is True
            assert caps["subq_model"] == "subq-savant-1.4"
            assert caps["local_vision_pwa_enabled"] is True
            assert caps["local_vision_edge_configured"] is True

            # Health endpoint includes subq_savant and local_vision without secrets
            health_resp = await client.get("/api/health/ai")
            assert health_resp.status_code == 200
            health = health_resp.json()
            assert "subq-test-secret-xyz" not in health_resp.text
            assert "lv-test-secret-abc" not in health_resp.text
            assert health["subq_savant"]["enabled"] is True
            assert health["subq_savant"]["configured"] is True
            assert health["local_vision"]["edge_sidecar_configured"] is True

            # Kill switch overrides env even when env SUBQ_ENABLED=true
            await client.put(
                "/api/admin/runtime-settings",
                json={"subq_enabled": False},
            )
            async with session_scope() as session:
                fake_env = Settings(SUBQ_ENABLED=True, SUBQ_API_KEY="env-key")
                eff_off = await effective_subq_config(fake_env, session=session)
                assert eff_off.enabled is False

            # Explicit null clears admin override keys
            cleared_resp = await client.put(
                "/api/admin/runtime-settings",
                json={
                    "subq_enabled": None,
                    "subq_api_key": None,
                    "subq_base_url": None,
                    "subq_model": None,
                    "local_vision_pwa_enabled": None,
                    "local_vision_model_id": None,
                    "local_vision_endpoint": None,
                    "local_vision_api_key": None,
                },
            )
            assert cleared_resp.status_code == 200
            cleared = cleared_resp.json()
            assert cleared["subq_api_key_source"] != "admin_override"
            assert cleared["local_vision_api_key_source"] != "admin_override"

            async with session_scope() as session:
                lv_eff = await effective_local_vision_config(Settings(), session=session)
                assert lv_eff.model_id == "qvac/VisionPsy2-490M"
    finally:
        if orig is not None:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                await client.put(
                    "/api/admin/runtime-settings",
                    json={
                        "subq_enabled": orig.get("subq_enabled"),
                        "subq_api_key": None,
                        "subq_base_url": orig.get("subq_base_url"),
                        "subq_model": orig.get("subq_model"),
                        "local_vision_pwa_enabled": orig.get("local_vision_pwa_enabled"),
                        "local_vision_model_id": orig.get("local_vision_model_id"),
                        "local_vision_endpoint": orig.get("local_vision_endpoint"),
                        "local_vision_api_key": None,
                    },
                )
        app.dependency_overrides.pop(require_staff, None)


@pytest.mark.asyncio
async def test_subq_client_completion_and_fail_safe():
    """SubQClient parses OpenAI-compatible JSON completions and returns None on HTTP error."""
    cfg = SubQEffectiveConfig(
        enabled=True,
        api_key="subq-mock-key",
        api_key_source="env",
        base_url="https://api.subq.ai/v1",
        model="subq-savant-1.4",
        timeout_seconds=10.0,
    )
    client = SubQClient(cfg)

    mock_response = httpx.Response(
        200,
        json={
            "model": "subq-savant-1.4",
            "choices": [
                {
                    "message": {
                        "content": '```json\n{"action": "apply_amendment", "confidence": 0.92}\n```'
                    }
                }
            ],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 45},
        },
        request=httpx.Request("POST", "https://api.subq.ai/v1/chat/completions"),
    )

    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_response)):
        res = await client.chat_completion(
            [{"role": "user", "content": "Test"}],
            json_mode=True,
        )
        assert res is not None
        assert res.evaluator == "subq_savant"
        assert res.parsed_json == {"action": "apply_amendment", "confidence": 0.92}
        assert res.input_tokens == 1200

    with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ConnectError("offline"))):
        failed = await client.chat_completion([{"role": "user", "content": "Test"}])
        assert failed is None


@pytest.mark.asyncio
async def test_generate_memoir_renders_subq_narrative_and_fallback(tmp_path: Path):
    """generate_memoir includes SubQ narrative foreword/closing when active and falls back cleanly."""
    await create_all_tables()
    async with session_scope() as session:
        repo = CaseRepository(session)
        settings = Settings(ARTIFACTS_DIR=str(tmp_path))
        manager = LiveSafariManager(repo, settings=settings)

        case = await manager.create_case(
            ClientProfile(name="Elena Vance", email="elena@example.com"),
            source="website",
        )
        case.current_step = SafariJourneyStep.POST_TRIP
        case.trip_ended_at = datetime(2026, 8, 15, 18, 0, tzinfo=timezone.utc)
        case.memoir_version = 1
        case.proposals = [
            ProposalRecord(
                version=1,
                package_id="pkg-bwindi-gorilla-classic",
                price_usd=4200.0,
                html_artifact_id="proposal-v1",
                token="tok-v1",
            )
        ]
        await repo.save(case)

        loaded_case = await repo.get(case.id)
        assert loaded_case is not None

        with patch("app.adapters.subq_client.get_subq_client", new=AsyncMock(return_value=MockSubQClient())):
            artifact_with_subq = await generate_memoir(loaded_case, manager, session)

        resp_with_subq = await manager.stored_html_response(case.id, artifact_with_subq)
        html_text = bytes(resp_with_subq.body).decode("utf-8")
        assert "A Note From the Trail" in html_text
        assert "The Road Home" in html_text
        assert "Elena Vance" in html_text

        with patch("app.adapters.subq_client.get_subq_client", new=AsyncMock(return_value=None)):
            artifact_without_subq = await generate_memoir(loaded_case, manager, session)

        resp_without_subq = await manager.stored_html_response(case.id, artifact_without_subq)
        fallback_html = bytes(resp_without_subq.body).decode("utf-8")
        assert "Elena Vance" in fallback_html
        assert "A Note From the Trail" not in fallback_html


@pytest.mark.asyncio
async def test_deep_property_audit_and_shift_handover_endpoints():
    """Deep property audit works both deterministically and with mocked SubQ enrichment."""
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        await session.commit()

        with patch(
            "app.adapters.subq_client.get_subq_client",
            new=AsyncMock(return_value=None),
        ):
            baseline = await HotelDomainService.generate_deep_property_audit(
                session, "prop_khotels_entebbe", days=30
            )
            assert baseline["property_id"] == "prop_khotels_entebbe"
            assert baseline["window_days"] == 30
            assert baseline["evaluator"] == "deterministic"
            assert "metrics" in baseline

        mock_client = SubQClient(
            SubQEffectiveConfig(
                enabled=True,
                api_key="k",
                api_key_source="env",
                base_url="https://api.subq.ai/v1",
                model="subq-savant-1.4",
                timeout_seconds=10.0,
            )
        )
        enriched_json = json.dumps(
            {
                "executive_summary": "30-day review complete: zero unposted folio leakage.",
                "revenue_leakage_alerts": [],
                "repeat_vip_patterns": [],
                "sla_bottlenecks": [],
                "shift_handover_priorities": ["Follow up on late checkout suite 204"],
            }
        )
        mock_resp = httpx.Response(
            200,
            json={"choices": [{"message": {"content": enriched_json}}]},
            request=httpx.Request("POST", "https://api.subq.ai/v1/chat/completions"),
        )
        with (
            patch("app.adapters.subq_client.get_subq_client", new=AsyncMock(return_value=mock_client)),
            patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_resp)),
        ):
            enriched = await HotelDomainService.generate_deep_property_audit(
                session, "prop_khotels_entebbe", days=30
            )
            assert enriched["evaluator"] == "subq_savant"
            assert "zero unposted folio leakage" in enriched["executive_summary"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        audit_res = await client.get("/api/properties/prop_khotels_entebbe/deep-audit?days=30")
        assert audit_res.status_code == 200
        assert audit_res.json()["property_id"] == "prop_khotels_entebbe"

        handover_res = await client.get(
            "/api/properties/prop_khotels_entebbe/shift-handover?deep_audit=true"
        )
        assert handover_res.status_code == 200
        assert "deep_audit" in handover_res.json()


@pytest.mark.asyncio
async def test_ota_email_modification_reconciles_with_subq():
    """Outcome A modification email invokes SubQ thread reconciliation and survives failure."""
    await create_all_tables()
    settings = get_settings()
    ota_ref = f"BDC-SUBQ-{uuid.uuid4().hex[:8].upper()}"

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        await session.commit()

        await ingest_ota_booking_email(
            session,
            "prop_khotels_entebbe",
            f"Booking.com New Reservation {ota_ref}",
            (
                f"Reservation Reference: {ota_ref}\n"
                "Guest Name: Marcus Vance\n"
                "Check-in: 2026-12-20\n"
                "Check-out: 2026-12-23\n"
                "Room: Classic Lake Suite\n"
                "Total payout: $660.00 USD\n"
            ),
            from_email="noreply@booking.com",
        )

        fake_subq = SubQClient(
            SubQEffectiveConfig(
                enabled=True,
                api_key="k",
                api_key_source="env",
                base_url="https://api.subq.ai/v1",
                model="subq-savant-1.4",
                timeout_seconds=10.0,
            )
        )
        reconcile_mock = AsyncMock(
            return_value=OtaThreadReconciliation(
                action="apply_amendment",
                net_check_in="2026-12-21",
                net_check_out="2026-12-24",
                net_payout_usd=690.0,
                summary="Extended check-out by 1 night.",
                confidence=0.95,
            )
        )
        with (
            patch("app.adapters.subq_client.get_subq_client", new=AsyncMock(return_value=fake_subq)),
            patch.object(fake_subq, "reconcile_ota_thread", new=reconcile_mock),
        ):
            mod_log = await ingest_ota_booking_email(
                session,
                "prop_khotels_entebbe",
                f"Booking.com Modification for {ota_ref}",
                (
                    f"Reservation Reference: {ota_ref}\n"
                    "Status: MODIFIED\n"
                    "Guest Name: Marcus Vance\n"
                    "Check-in: 2026-12-21\n"
                    "Check-out: 2026-12-24\n"
                    "Total payout: $690.00 USD\n"
                ),
                from_email="noreply@booking.com",
            )
            assert reconcile_mock.await_count >= 1
            assert mod_log.ota_confirmation_no == ota_ref
            assert str(mod_log.check_in_date) == "2026-12-21"
            assert "[SubQ Reconciled: Extended check-out by 1 night.]" in (mod_log.raw_email_snippet or "")

        with (
            patch("app.adapters.subq_client.get_subq_client", new=AsyncMock(return_value=fake_subq)),
            patch.object(fake_subq, "reconcile_ota_thread", new=AsyncMock(side_effect=RuntimeError("boom"))),
        ):
            mod_log_2 = await ingest_ota_booking_email(
                session,
                "prop_khotels_entebbe",
                f"Booking.com Modification for {ota_ref}",
                (
                    f"Reservation Reference: {ota_ref}\n"
                    "Status: MODIFIED\n"
                    "Guest Name: Marcus Vance\n"
                    "Check-in: 2026-12-22\n"
                    "Check-out: 2026-12-25\n"
                    "Total payout: $700.00 USD\n"
                ),
                from_email="noreply@booking.com",
            )
            assert str(mod_log_2.check_in_date) == "2026-12-22"


@pytest.mark.asyncio
async def test_evaluate_image_decision_qvac_edge_and_fallback():
    """evaluate_image_decision calls local QVAC VisionPsy2 edge endpoint and falls back on HTTP failure."""
    edge_ok = httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "verified": True,
                                "confidence": 0.94,
                                "category": "room_ready",
                                "quality_score": 0.9,
                                "memoir_cover_candidate": False,
                                "needs_human_review": False,
                            }
                        )
                    }
                }
            ]
        },
        request=httpx.Request("POST", "http://127.0.0.1:8081/v1/chat/completions"),
    )

    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=edge_ok)):
        res = await evaluate_image_decision(
            b"\xff\xd8\xff\xe0fakejpeg",
            context_text="Room 204 inspection",
            purpose="safari_sighting",
            local_vision_endpoint="http://127.0.0.1:8081/v1",
            local_vision_api_key="edge-tok",
            local_vision_model_id="qvac/VisionPsy2-850M",
        )
        assert res.evaluator == "qvac_visionpsy2_edge"
        assert res.verified is True
        assert res.verified_confidence == pytest.approx(0.94)

    with (
        patch.dict("os.environ", {"USE_MOCK_DECISIONS": "true"}),
        patch(
            "httpx.AsyncClient.post",
            new=AsyncMock(
                return_value=httpx.Response(
                    500,
                    request=httpx.Request("POST", "http://127.0.0.1:8081/v1/chat/completions"),
                )
            ),
        ),
    ):
        fallback_res = await evaluate_image_decision(
            b"\xff\xd8\xff\xe0fakejpeg",
            context_text="elephant in savanna",
            purpose="safari_sighting",
            local_vision_endpoint="http://127.0.0.1:8081/v1",
            local_vision_model_id="qvac/VisionPsy2-850M",
        )
        assert fallback_res.evaluator != "qvac_visionpsy2_edge"
        assert isinstance(fallback_res.verified, bool)


@pytest.mark.asyncio
async def test_hotel_guest_portal_dppa_local_id_scan_and_js_syntax():
    """Hotel guest check-in page renders DPPA-safe local ID check, never uploads raw ID bytes, and passes node --check."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/hotel/khotels-entebbe/guest")
        assert resp.status_code == 200
        html = resp.text
        assert "localIdScanStatus" in html
        assert "On-Device Check (QVAC VisionPsy2)" in html
        assert "async function previewPassport(e)" in html
        assert r"/\b(C[MF][A-Z0-9]{12})\b/" in html

        submit_section = html.split("async function handleCheckinSubmit", 1)[1].split(
            "async function ", 1
        )[0]
        assert "passportFileInput" not in submit_section

        scripts = re.findall(
            r"<script\b(?![^>]*\bsrc=)[^>]*>(.*?)</script>",
            html,
            re.DOTALL | re.IGNORECASE,
        )
        assert len(scripts) >= 1
        for js in scripts:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=True) as tf:
                tf.write(js)
                tf.flush()
                proc = subprocess.run(["node", "--check", tf.name], capture_output=True, text=True)
                assert proc.returncode == 0, proc.stderr
