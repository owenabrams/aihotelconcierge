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
"""Integration tests for explorer avatar upload, travel documents (permits/visas), and destination weather."""

from __future__ import annotations

import io
import pytest
from PIL import Image

from app.adapters.payments import make_sandbox_event

from .conftest import internal_headers, publish_test_package


def _sample_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (24, 24), color=(36, 98, 62))
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_explorer_avatar_upload_and_case_access_token_fetch(api_client) -> None:
    created = await api_client.post(
        "/api/cases",
        json={"name": "Amina K.", "email": "amina.portrait@example.com"},
    )
    assert created.status_code == 200
    payload = created.json()["case"]
    case_id = payload["id"]
    access_token = payload["access_token"]
    assert payload["client"]["avatar_url"] is None

    # Reject non-image uploads cleanly
    bad = await api_client.post(
        f"/api/cases/{case_id}/avatar",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert bad.status_code == 415

    # Upload real PNG portrait
    png = _sample_png_bytes()
    up = await api_client.post(
        f"/api/cases/{case_id}/avatar",
        files={"file": ("portrait.png", png, "image/png")},
    )
    assert up.status_code == 200
    updated = up.json()["case"]
    assert updated["client"]["avatar_url"]
    assert updated["client"]["avatar_artifact_id"].startswith("avatar-")

    # Fetch via `?t=<case-access-token>` query auth (matching browser <img> tags)
    img_resp = await api_client.get(
        f"{updated['client']['avatar_url']}&t={access_token}"
    )
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/png")
    assert img_resp.content == png


@pytest.mark.asyncio
async def test_safari_pass_permits_visas_upload_list_and_delete(api_client) -> None:
    created = await api_client.post(
        "/api/cases",
        json={"name": "Tariq M.", "email": "tariq.docs@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]
    access_token = created.json()["case"]["access_token"]

    # Reject invalid binary file
    bad = await api_client.post(
        f"/api/cases/{case_id}/documents",
        data={"doc_type": "permit", "title": "Bad"},
        files={"file": ("bad.bin", b"not-an-image-or-pdf", "application/octet-stream")},
    )
    assert bad.status_code == 415

    # Upload PNG permit
    png = _sample_png_bytes()
    up_permit = await api_client.post(
        f"/api/cases/{case_id}/documents",
        data={"doc_type": "permit", "title": "Bwindi Gorilla Permit"},
        files={"file": ("bwindi_permit.png", png, "image/png")},
    )
    assert up_permit.status_code == 200
    permit_doc = up_permit.json()["document"]
    assert permit_doc["doc_type"] == "permit"
    assert permit_doc["title"] == "Bwindi Gorilla Permit"

    # Upload PDF e-visa
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    up_visa = await api_client.post(
        f"/api/cases/{case_id}/documents",
        data={"doc_type": "visa", "title": "Uganda E-Visa"},
        files={"file": ("uganda_visa.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_visa.status_code == 200
    docs = up_visa.json()["case"]["travel_documents"]
    assert len(docs) == 2
    visa_doc = docs[1]
    assert visa_doc["content_type"] == "application/pdf"

    # Download both documents via token query param
    get_permit = await api_client.get(f"{permit_doc['url']}?t={access_token}")
    assert get_permit.status_code == 200
    assert get_permit.content == png

    get_visa = await api_client.get(f"{visa_doc['url']}?t={access_token}")
    assert get_visa.status_code == 200
    assert get_visa.headers["content-type"] == "application/pdf"
    assert get_visa.content == pdf_bytes

    # Delete permit document
    deleted = await api_client.delete(f"{permit_doc['url']}?t={access_token}")
    assert deleted.status_code == 200
    remaining = deleted.json()["case"]["travel_documents"]
    assert len(remaining) == 1
    assert remaining[0]["id"] == visa_doc["id"]


@pytest.mark.asyncio
async def test_case_weather_tailors_to_bwindi_destination(api_client) -> None:
    await publish_test_package("ug-bwindi-gorilla-classic-5d")
    created = await api_client.post(
        "/api/cases",
        json={"name": "Grace N.", "email": "grace.weather@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]

    await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "QUALIFYING", "reason": "Test setup"},
    )
    ov_prop = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={
            "to_step": "PROPOSAL_SENT",
            "reason": "Send Bwindi package",
            "package_id": "ug-bwindi-gorilla-classic-5d",
            "party_size": 2,
            "month": "jul",
        },
    )
    assert ov_prop.status_code == 200

    weather_resp = await api_client.get(f"/api/cases/{case_id}/weather")
    assert weather_resp.status_code == 200
    weather = weather_resp.json()
    assert weather["country"] == "Uganda"
    assert "Bwindi" in weather["location"]
    assert len(weather["hourly"]) == 5


@pytest.mark.asyncio
async def test_document_upload_with_checklist_key_marks_requirement_done(api_client) -> None:
    package_id = "tz-serengeti-budget-camping-6d"
    await publish_test_package(package_id)
    created = await api_client.post(
        "/api/cases",
        json={"name": "Nadia O.", "email": "nadia.predep@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]

    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Nadia O.", "email": "nadia.predep@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert lead.status_code == 200

    prop = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": package_id, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert prop.status_code == 200

    acc = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-accept-doc-test"},
    )
    assert acc.status_code == 200

    pay_link = await api_client.post(
        f"/internal/cases/{case_id}/payment-link",
        json={"amount_usd": 500},
        headers=internal_headers(),
    )
    assert pay_link.status_code == 200
    checkout_session_id = pay_link.json()["checkout_session_id"]

    payload, sig_header = make_sandbox_event(
        case_id,
        amount=50000,
        checkout_session_id=checkout_session_id,
        secret="test-internal-token",
    )
    stripe = await api_client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sig_header, "Content-Type": "application/json"},
    )
    assert stripe.status_code == 200

    # Upload Yellow Fever vaccination proof linked to checklist_key="vaccinations"
    png = _sample_png_bytes()
    upload = await api_client.post(
        f"/api/cases/{case_id}/documents",
        data={
            "doc_type": "vaccination",
            "title": "Yellow Fever Certificate",
            "checklist_key": "vaccinations",
        },
        files={"file": ("yellow_fever.png", png, "image/png")},
    )
    assert upload.status_code == 200
    body = upload.json()
    doc = body["document"]
    assert doc["doc_type"] == "vaccination"
    assert doc["checklist_key"] == "vaccinations"

    updated_case = body["case"]
    assert updated_case["current_step"] == "PRE_DEPARTURE"
    vacc_item = next((c for c in updated_case["checklist"] if c["key"] == "vaccinations"), None)
    assert vacc_item is not None
    assert vacc_item["status"] == "done"
    assert "Uploaded: Yellow Fever Certificate" in (vacc_item.get("note") or "")

    events_resp = await api_client.get(f"/api/cases/{case_id}/events")
    assert events_resp.status_code == 200
    events = events_resp.json()["events"]
    assert any(
        e.get("kind") == "checklist_updated"
        and (e["payload"].get("item_key") == "vaccinations" if "payload" in e else True)
        for e in events
    )
