from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables
from app.fast_api_app import app


@pytest.mark.asyncio
async def test_edge_ai_evidence_batch_and_disaggregated_summary():
    await create_all_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        batch = {
            "events": [
                {
                    "domain": "savings",
                    "property_or_group_id": "grp_bweyale_12",
                    "approach_arm": "deterministic_fact_card",
                    "modality": "text",
                    "connectivity_condition": "offline_zero_signal",
                    "stress_context": "meeting_day",
                    "language": "ach",
                    "gender_segment": "female",
                    "income_segment": "low_income",
                    "device_class": "budget_android_2gb",
                    "outcome_signal": "guidance_unclear",
                    "action_completed": False,
                    "grounded_math": True,
                    "latency_ms": 14,
                },
                {
                    "domain": "savings",
                    "property_or_group_id": "grp_bweyale_12",
                    "approach_arm": "qvac_on_device_slm",
                    "modality": "vision_ocr",
                    "connectivity_condition": "offline_zero_signal",
                    "stress_context": "climate_shock",
                    "language": "ach",
                    "gender_segment": "female",
                    "income_segment": "low_income",
                    "device_class": "budget_android_2gb",
                    "outcome_signal": "verified_savings_action",
                    "action_completed": True,
                    "grounded_math": True,
                    "latency_ms": 2100,
                },
                {
                    "domain": "hotel",
                    "property_or_group_id": "prop_khotels_entebbe",
                    "approach_arm": "deterministic_fact_card",
                    "modality": "service_dispatch",
                    "connectivity_condition": "offline_zero_signal",
                    "stress_context": "guest_service_sla",
                    "language": "en",
                    "gender_segment": "unspecified",
                    "income_segment": "unspecified",
                    "device_class": "mobile_handset",
                    "outcome_signal": "service_queued_offline",
                    "action_completed": True,
                    "grounded_math": True,
                    "latency_ms": 9,
                },
            ]
        }
        post_resp = await client.post("/api/edge-ai/evidence", json=batch)
        assert post_resp.status_code == 200
        assert post_resp.json()["recorded"] == 3

        sav_summary = await client.get("/api/edge-ai/evidence/summary?domain=savings")
        assert sav_summary.status_code == 200
        data = sav_summary.json()
        assert data["total_events"] >= 2
        assert data["grounded_math_pct"] == 100.0
        assert "qvac_on_device_slm" in data["by_approach"]
        assert "deterministic_fact_card" in data["by_approach"]
        assert (
            data["by_approach"]["qvac_on_device_slm"]["delta_action_rate_vs_baseline_pct"]
            == 100.0
        )
        assert "female" in data["by_cohort"]["gender"]
        assert "ach" in data["by_cohort"]["language"]
        assert "offline_zero_signal" in data["by_condition"]["connectivity"]
        assert len(data["evidence_insights"]) >= 1


@pytest.mark.asyncio
async def test_hotel_edge_ai_runtime_script_serves_all_four_specialists():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/edge-ai/hotel-runtime.js")
    assert resp.status_code == 200
    assert "application/javascript" in resp.headers.get("content-type", "")
    body = resp.text
    for specialist in ("Chef Emmanuel", "Grace Nakato", "Godfrey Mukasa", "Alice Namubiru"):
        assert specialist in body
    assert "hotel-offline-outbox-v1" in body
    assert "runOfflineSelfTest" in body
