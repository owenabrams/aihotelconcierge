from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.adapters.gemini_decision_client import (
    DECISIONS_API_URL,
    call_gemini_decision_2,
    evaluate_hotel_guest_triage,
)
from app.db import create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data
from app.jev_engine import classify_lost_reason_with_decision2
from app.services.hotel_domain_service import HotelDomainService
from app.services.pdf_ingestion import ingest_pdf_with_ai
from app.services.safari_sage_engine import SafariSageIntakeEngine
from app.settings import get_settings


@pytest.mark.asyncio
async def test_call_gemini_decision_2_parses_single_pass_and_handles_failure():
    mock_payload = {
        "answers": {
            "primary_department": {
                "type": "choice",
                "choice": "housekeeping",
                "probabilities": {"housekeeping": 0.88, "f_and_b": 0.31, "front_desk": 0.05},
                "confidence": 0.88,
            },
            "concession_stacking": {"type": "noul", "noul": 0.04, "confidence": 0.96},
            "urgency": {"type": "score", "score": 1, "confidence": 0.90},
            "abandoned_reason": {"type": "choice", "choice": "none", "confidence": 0.95},
        },
        "usage": {"total_input_tokens": 115, "total_output_tokens": 0},
    }

    request = httpx.Request("POST", DECISIONS_API_URL)
    ok_response = httpx.Response(200, json=mock_payload, request=request)

    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=ok_response)) as mock_post:
        triage = await evaluate_hotel_guest_triage(
            "Please bring extra towels to Room 204 and sparkling water.",
            context={"room": "Room 204", "property_id": "prop_khotels_entebbe"},
            api_key="test-google-ai-studio-key",
            allow_in_test=True,
        )
    assert mock_post.called
    assert triage is not None
    assert triage["evaluator"] == "gemini_decision_2"
    assert triage["primary_department"] == "housekeeping"
    assert "f_and_b" in triage["secondary_departments"]
    assert triage["concession_escalation_required"] is False
    assert triage["output_tokens"] == 0

    with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ConnectTimeout("timeout"))):
        failed = await call_gemini_decision_2(
            "Timeout check",
            {"q": {"type": "noul", "instructions": "Test?"}},
            api_key="test-google-ai-studio-key",
            allow_in_test=True,
        )
    assert failed is None


@pytest.mark.asyncio
async def test_hotel_service_chat_and_lost_reason_primary_and_fallback():
    await create_all_tables()
    settings = get_settings()

    d2_concession_triage = {
        "primary_department": "front_desk",
        "secondary_departments": [],
        "department_confidence": 0.94,
        "concession_stacking_probability": 0.92,
        "concession_escalation_required": True,
        "urgency_score": 2,
        "abandoned_reason": "price_too_high",
        "abandoned_confidence": 0.89,
        "latency_ms": 135.0,
        "evaluator": "gemini_decision_2",
    }

    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        with patch(
            "app.adapters.gemini_decision_client.evaluate_hotel_guest_triage",
            new=AsyncMock(return_value=d2_concession_triage),
        ):
            res = await HotelDomainService.post_guest_service_chat_message(
                session=session,
                stay_ref="stay_d2_test_01",
                property_id="prop_khotels_entebbe",
                room_number="Room 204",
                guest_name="Elena",
                message_text="I already got a discounted rate, can I also get a complimentary suite upgrade and free dinner?",
            )
            assert res["assigned_staff"]["role"] == "gm"
            assert "Mr Kash" in res["assigned_staff"]["name"]
            assert res["assigned_staff"]["sla_minutes"] == 15
            assert res["decision_triage"]["evaluator"] == "gemini_decision_2"

            lost = await classify_lost_reason_with_decision2(
                "Your $200 rate was a bit over our budget",
                allow_in_test=True,
            )
            assert lost["reason_code"] == "price_too_high"
            assert lost["evaluator"] == "gemini_decision_2"

        # Backup path when Decision 2 returns None
        with patch(
            "app.adapters.gemini_decision_client.evaluate_hotel_guest_triage",
            new=AsyncMock(return_value=None),
        ):
            fb = await HotelDomainService.post_guest_service_chat_message(
                session=session,
                stay_ref="stay_d2_test_02",
                property_id="prop_khotels_entebbe",
                room_number="Room 108",
                guest_name="Daniel",
                message_text="Need airport pickup transfer to EBB",
            )
            assert fb["assigned_staff"]["role"] == "chauffeur"
            assert fb["decision_triage"]["evaluator"] == "keyword_fallback"


@pytest.mark.asyncio
async def test_pdf_ingestion_and_safari_safety_gates_with_fallback():
    import io
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=300, height=400)
    buf = io.BytesIO()
    writer.write(buf)
    minimal_pdf = buf.getvalue()
    mock_doc_triage = {
        "is_legible": True,
        "document_category": "learning_module",
        "category_confidence": 0.93,
        "is_cover_or_toc_only": True,
        "needs_heavy_ocr": False,
        "compliance_completeness": 1,
        "latency_ms": 140.0,
        "evaluator": "gemini_decision_2",
    }
    with patch(
        "app.adapters.gemini_decision_client.evaluate_document_triage",
        new=AsyncMock(return_value=mock_doc_triage),
    ):
        pdf_res = await ingest_pdf_with_ai(minimal_pdf, filename="manual.pdf", doc_kind="general")
    assert pdf_res.analysis.evaluator == "gemini_decision_2"
    assert pdf_res.analysis.document_category == "learning_module"
    assert pdf_res.analysis.decision_triage is not None
    assert pdf_res.analysis.decision_triage["is_cover_or_toc_only"] is True
    assert any("Cover/TOC page detected" in item for item in pdf_res.analysis.action_items)

    # Fallback on failed PDF triage still returns deterministic result cleanly
    with patch(
        "app.adapters.gemini_decision_client.evaluate_document_triage",
        new=AsyncMock(return_value=None),
    ):
        fb_pdf = await ingest_pdf_with_ai(minimal_pdf, filename="manual.pdf", doc_kind="general")
    assert fb_pdf.analysis.evaluator == "deterministic"

    # Safari safety gate primary + backup
    mock_safari_gate = {
        "out_of_policy_discount": True,
        "protected_species_gps_risk": True,
        "requires_custom_quote": True,
        "sentiment_nps_tier": 2,
        "evaluator": "gemini_decision_2",
    }
    engine = SafariSageIntakeEngine()
    with patch(
        "app.adapters.gemini_decision_client.evaluate_safari_safety_and_intake",
        new=AsyncMock(return_value=mock_safari_gate),
    ):
        intake = await engine.evaluate_intake(
            "Group of 10 chartering to Bwindi mountain gorillas — can we get 40% off?"
        )
    assert intake.decision_gate_evaluator == "gemini_decision_2"
    assert intake.out_of_policy_discount is True
    assert intake.protected_species_gps_risk is True
    assert intake.requires_custom_operator_quote is True
    assert intake.sentiment_nps_tier == 2


@pytest.mark.asyncio
async def test_decisions_status_and_evaluate_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        st = await client.get("/api/decisions/status")
        assert st.status_code == 200
        sbody = st.json()
        assert sbody["primary_model"] == "gemini-decision-2"
        assert "deterministic_fallback" in sbody["backup_chain"]

        ev = await client.post(
            "/api/decisions/evaluate",
            json={"domain": "hotel_triage", "text": "Fresh towels in room 302"},
        )
        assert ev.status_code == 200
        ebody = ev.json()
        assert ebody["primary_department"] == "housekeeping"
        assert ebody["evaluator"] == "deterministic_fallback"
