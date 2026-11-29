# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Integration tests for Full Guest Check-In (Digital Registration Card + Signature Pad + Paper Fallback)."""

from __future__ import annotations

import base64
import re
import struct
import zlib

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables
from app.fast_api_app import app

RAW_EMOJI_PATTERN = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def _make_sample_signature_data_url() -> str:
    """Create a valid >200-byte PNG image data URL simulating a guest signature stroke."""
    width, height = 160, 44
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            is_stroke = abs(y - 22) <= 1 and 12 <= x <= 148
            val = 20 if is_stroke else 255
            rows.extend((val, val, val))

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows)))
        + _chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


@pytest.mark.asyncio
async def test_opera_digital_registration_card_validation_and_persistence() -> None:
    """Verify digital e-Sign rejects missing damage/incidental T&C or empty sig, and persists masked ID + PDF."""
    await create_all_tables()
    sig_url = _make_sample_signature_data_url()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Ensure seed data exists for KHotels Entebbe
        await client.post("/api/properties/prop_khotels_entebbe/seed")

        stay_ref = "BK-84920193"

        # 1. Reject missing Damage Liability acceptance on strict digital endpoint
        bad_terms = await client.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/registration-card/digital",
            json={
                "signature_data": sig_url,
                "accepted_terms_and_damages": False,
                "accepted_incidentals_policy": True,
                "signer_name": "Dr. Aris Thorne",
            },
        )
        assert bad_terms.status_code == 422
        assert "damage" in bad_terms.json()["detail"].lower()

        # 2. Reject invalid / empty signature
        bad_sig = await client.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/registration-card/digital",
            json={
                "signature_data": "data:image/png;base64,AA==",
                "accepted_terms_and_damages": True,
                "accepted_incidentals_policy": True,
                "signer_name": "Dr. Aris Thorne",
            },
        )
        assert bad_sig.status_code == 422

        # 3. Valid Guest Mobile Check-In submission with require_registration_card=True
        checkin_res = await client.post(
            f"/api/stays/{stay_ref}/checkin",
            json={
                "property_id": "prop_khotels_entebbe",
                "flight_number": "QR 1387",
                "flight_eta": "14:15 EAT",
                "dietary_preferences": ["Halal"],
                "id_type": "passport",
                "passport_number": "A09283120",
                "nationality": "British",
                "emergency_contact_name": "Helena Thorne",
                "emergency_contact_phone": "+44 7700 900777",
                "signer_name": "Dr. Aris Thorne",
                "signature_data": sig_url,
                "accepted_terms_and_damages": True,
                "accepted_incidentals_policy": True,
                "accepted_house_rules": True,
                "registration_channel": "guest_mobile",
                "require_registration_card": True,
            },
        )
        assert checkin_res.status_code == 200
        cdata = checkin_res.json()
        assert cdata["processing_status"] in ("pre_arrival_checked_in", "checked_in")
        rc = cdata["registration_card"]
        assert rc["status"] == "signed_digital"
        assert rc["registration_channel"] == "guest_mobile"
        assert rc["id_number_masked"] == "****3120"
        assert "A09283120" not in str(cdata)
        assert len(rc["policy_text_hash"]) == 64

        # 4. Verify Dossier & OTA listing reflect e-Signed status
        dossier = await client.get(f"/api/guests/dossier/{stay_ref}")
        assert dossier.status_code == 200
        djson = dossier.json()
        assert djson["registration_card"]["status"] == "signed_digital"
        assert djson["registration_card"]["signature_data_url"].startswith("data:image/png;base64,")

        ota_list = await client.get("/api/properties/prop_khotels_entebbe/ota-bookings")
        assert ota_list.status_code == 200
        matched = [row for row in ota_list.json() if row["ota_confirmation_no"] == stay_ref]
        assert matched and matched[0]["registration_card_status"] == "signed_digital"

        # 5. Verify Printable HTML (signed + blank) & WeasyPrint PDF
        html_signed = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/registration-card/print"
        )
        assert html_signed.status_code == 200
        assert "DIGITAL e-SIGNED" in html_signed.text
        assert "Room &amp; Property Damage" in html_signed.text
        assert not re.search(r"\bopera\b", html_signed.text, re.IGNORECASE)
        assert not RAW_EMOJI_PATTERN.search(html_signed.text)

        html_blank = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/registration-card/print?blank=1"
        )
        assert html_blank.status_code == 200
        assert "GUEST WET-INK SIGNATURE" in html_blank.text
        assert "FRONT DESK VERIFICATION" not in html_blank.text
        assert "Keycard Issued" not in html_blank.text
        assert not re.search(r"\bopera\b", html_blank.text, re.IGNORECASE)
        assert not RAW_EMOJI_PATTERN.search(html_blank.text)

        pdf_res = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/registration-card/pdf"
        )
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"].startswith("application/pdf")
        assert pdf_res.content.startswith(b"%PDF-")

        # 6. Verify Front Desk check-in endpoint works WITHOUT any pre-auth ledger gate
        stays_res = await client.get("/api/properties/prop_khotels_entebbe/stays")
        assert stays_res.status_code == 200
        stay_row = next(s for s in stays_res.json() if s["ota_confirmation_no"] == stay_ref)
        fd_ci = await client.post(f"/api/properties/prop_khotels_entebbe/stays/{stay_row['id']}/check-in")
        assert fd_ci.status_code == 200
        assert fd_ci.json()["processing_status"] == "checked_in"
        assert fd_ci.json()["registration_card_status"] == "signed_digital"


@pytest.mark.asyncio
async def test_opera_paper_fallback_tenant_isolation_and_zero_emoji() -> None:
    """Verify East Africa wet-ink Paper Registration fallback with scan upload and strict tenant isolation."""
    await create_all_tables()
    fake_jpg = b"\xff\xd8\xff\xe0" + b"0" * 300 + b"\xff\xd9"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post("/api/properties/prop_khotels_entebbe/seed")
        await client.post("/api/properties/prop_josire_residence/seed")

        josire_ref = "JSR-DIRECT-101"

        # 1. Cross-tenant isolation: Josire stay must NOT resolve under KHotels
        cross_res = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{josire_ref}/registration-card"
        )
        assert cross_res.status_code == 404

        # 2. Reject missing wet-ink Damage T&C attestation
        bad_paper = await client.post(
            f"/api/properties/prop_josire_residence/stays/{josire_ref}/registration-card/paper",
            data={
                "verified_by_staff_name": "Josire Desk",
                "accepted_terms_and_damages": "false",
                "accepted_incidentals_policy": "true",
            },
        )
        assert bad_paper.status_code == 422

        # 3. Record valid wet-ink Paper Registration Card + scanned photo
        ok_paper = await client.post(
            f"/api/properties/prop_josire_residence/stays/{josire_ref}/registration-card/paper",
            data={
                "verified_by_staff_name": "Josire Desk Officer",
                "paper_form_serial": "REG-JSR-TEST-099",
                "id_type": "national_id",
                "id_number": "CM90123456UG",
                "nationality": "Ugandan",
                "accepted_terms_and_damages": "true",
                "accepted_incidentals_policy": "true",
                "accepted_house_rules": "true",
                "notes": "Signed in binder during power changeover",
            },
            files={"scan_file": ("signed_card.jpg", fake_jpg, "image/jpeg")},
        )
        assert ok_paper.status_code == 200
        pdata = ok_paper.json()
        assert pdata["status"] == "signed_paper"
        assert pdata["registration_channel"] == "paper_signed"
        assert pdata["paper_form_serial"] == "REG-JSR-TEST-099"
        assert pdata["id_number_masked"] == "****56UG"
        assert pdata["has_paper_scan"] is True

        # 4. Stream uploaded scan on correct property & block on wrong property
        scan_res = await client.get(
            f"/api/properties/prop_josire_residence/stays/{josire_ref}/registration-card/scan"
        )
        assert scan_res.status_code == 200
        assert scan_res.headers.get("x-content-type-options") == "nosniff"
        assert scan_res.content == fake_jpg

        scan_cross = await client.get(
            f"/api/properties/prop_khotels_entebbe/stays/{josire_ref}/registration-card/scan"
        )
        assert scan_cross.status_code == 404

        # 5. Josire blank/archive PDF carries Josire branding & zero raw Unicode emojis
        jsr_html = await client.get(
            f"/api/properties/prop_josire_residence/stays/{josire_ref}/registration-card/print"
        )
        assert jsr_html.status_code == 200
        assert "Josire Residence" in jsr_html.text
        assert "REG-JSR-TEST-099" in jsr_html.text
        assert not RAW_EMOJI_PATTERN.search(jsr_html.text)

        jsr_pdf = await client.get(
            f"/api/properties/prop_josire_residence/stays/{josire_ref}/registration-card/pdf?blank=1"
        )
        assert jsr_pdf.status_code == 200
        assert jsr_pdf.content.startswith(b"%PDF-")

        # 6. Verify Guest PWA & Ops HTML render cleanly for both properties with zero raw emojis
        for url in (
            "/hotel/khotels-entebbe/guest?ref=BK-84920193",
            "/hotel/khotels-entebbe/ops",
            "/hotel/josire-residence/guest?ref=JSR-DIRECT-101",
            "/hotel/josire-residence/ops",
        ):
            page = await client.get(url)
            assert page.status_code == 200
            assert not re.search(r"\bopera\b", page.text, re.IGNORECASE), f"OPERA reference detected on {url}"
            assert not RAW_EMOJI_PATTERN.search(page.text), f"Raw emoji detected on {url}"
