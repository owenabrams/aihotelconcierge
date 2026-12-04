"""Unit and API tests for PDF upload fixes (Issues 1, 2, 3, 6) and AI PDF ingestion."""

from __future__ import annotations

import io
import uuid
from unittest.mock import patch

import pypdf
import pytest
from httpx import ASGITransport, AsyncClient

from app.auth import Principal, require_staff
from app.db import CaseRepository, create_all_tables, ensure_default_company, session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data
from app.live_safari import LiveSafariManager
from app.services.hotel_registration_service import (
    _resolve_paper_scan_content_type,
    save_paper_scan_durable,
)
from app.services.pdf_ingestion import (
    PdfCorruptError,
    PdfEncryptedError,
    extract_pdf_document,
    ingest_pdf_with_ai,
    is_valid_pdf_bytes,
)
from app.settings import get_settings
from app.state_schema import ClientProfile, SafariJourneyStep


def _super_admin_override() -> Principal:
    return Principal(
        uid="test-pdf-admin",
        email="pdf-admin@bigten.test",
        is_staff=True,
        company_id="*",
    )


def _make_text_pdf(text: str = "Uganda Gorilla Permit REF-BV-2026-8841 USD 800 Valid 2026-08-14.") -> bytes:
    """Create a real single-page PDF with selectable text via pypdf."""
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=400, height=400)
    # Attach a Helvetica font and simple BT ... ET text stream to the blank page.
    font_dict = pypdf.generic.DictionaryObject(
        {
            pypdf.generic.NameObject("/Type"): pypdf.generic.NameObject("/Font"),
            pypdf.generic.NameObject("/Subtype"): pypdf.generic.NameObject("/Type1"),
            pypdf.generic.NameObject("/BaseFont"): pypdf.generic.NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page[pypdf.generic.NameObject("/Resources")] = pypdf.generic.DictionaryObject(
        {pypdf.generic.NameObject("/Font"): pypdf.generic.DictionaryObject({pypdf.generic.NameObject("/F1"): font_ref})}
    )
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = pypdf.generic.DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 40 340 Td ({safe_text}) Tj ET".encode("latin-1"))
    page[pypdf.generic.NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_scanned_pdf() -> bytes:
    """Create a blank/image-only PDF without any extractable text layer."""
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=400, height=400)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_encrypted_pdf(password: str = "secret123") -> bytes:
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_is_valid_pdf_bytes_accepts_bom_and_leading_padding():
    raw_pdf = _make_text_pdf("Permit Ref PERMIT-1029 USD 750")
    bom_pdf = b"\xef\xbb\xbf  \n" + raw_pdf
    assert is_valid_pdf_bytes(raw_pdf) is True
    assert is_valid_pdf_bytes(bom_pdf) is True
    assert is_valid_pdf_bytes(b"not a pdf at all") is False
    assert is_valid_pdf_bytes(b"") is False

    extracted = extract_pdf_document(bom_pdf, filename="permit.pdf")
    assert extracted.page_count == 1
    assert "PERMIT-1029" in extracted.text
    assert extracted.is_scanned is False


def test_scanned_and_encrypted_and_corrupt_pdf_detection():
    scanned = extract_pdf_document(_make_scanned_pdf(), filename="scan_passport.pdf")
    assert scanned.page_count == 1
    assert scanned.is_scanned is True
    assert scanned.needs_ocr is True
    assert scanned.warnings

    with pytest.raises(PdfEncryptedError):
        extract_pdf_document(_make_encrypted_pdf(), filename="locked.pdf")

    with pytest.raises(PdfCorruptError):
        extract_pdf_document(b"%PDF-1.7\n%%CORRUPT_NO_OBJECTS_AT_ALL", filename="broken.pdf")


@pytest.mark.asyncio
async def test_paper_scan_accepts_octet_stream_pdf_and_bom_pdf(tmp_path, monkeypatch):
    """Issue 2: application/octet-stream + leading-BOM PDFs must resolve to application/pdf."""
    monkeypatch.setenv("LOCAL_ARTIFACTS_DIR", str(tmp_path))
    # Patch module-level ARTIFACTS_ROOT for isolated test writes
    import app.services.hotel_registration_service as reg_svc

    monkeypatch.setattr(reg_svc, "ARTIFACTS_ROOT", tmp_path.resolve())
    bom_pdf = b"\xef\xbb\xbf\r\n" + _make_text_pdf("Signed registration card test")

    resolved = _resolve_paper_scan_content_type(bom_pdf, "application/octet-stream", "scan.bin")
    assert resolved == "application/pdf"

    rel_path, stored_ctype = await save_paper_scan_durable(
        property_id="khotels-entebbe",
        stay_ref="TEST-REF-1",
        scan_bytes=bom_pdf,
        scan_content_type="application/octet-stream",
        scan_filename="signed_card.pdf",
    )
    assert stored_ctype == "application/pdf"
    assert rel_path.endswith(".pdf")
    assert (tmp_path / rel_path).is_file()

    with pytest.raises(ValueError, match="JPG, PNG, WebP, or PDF"):
        _resolve_paper_scan_content_type(b"random binary junk", "application/octet-stream", "payload.bin")


@pytest.mark.asyncio
async def test_safari_travel_document_bom_and_encrypted_pdf_upload(monkeypatch):
    """Issue 1 + Safari encrypted PDF tolerance: BOM-padded & encrypted PDFs store cleanly on /documents."""
    await create_all_tables()
    async with session_scope() as session:
        await ensure_default_company(session)
        repo = CaseRepository(session)
        manager = LiveSafariManager(repo)
        case = await manager.create_case(
            ClientProfile(name="PDF Explorer", email="pdf@example.com"),
            source="website",
        )
        case = case.model_copy(update={"current_step": SafariJourneyStep.PRE_DEPARTURE})
        await repo.save(case)

    bom_pdf = b"\xef\xbb\xbf " + _make_text_pdf("Gorilla Permit REF-BV-4455 USD 800 on 2026-09-12.")
    locked_pdf = _make_encrypted_pdf("pass123")

    monkeypatch.setenv("USE_MOCK_SUBQ", "false")
    app.dependency_overrides[require_staff] = _super_admin_override
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                r1 = await client.post(
                    f"/api/cases/{case.id}/documents",
                    data={"doc_type": "permit", "title": "Bwindi Permit"},
                    files={"file": ("permit.pdf", bom_pdf, "application/octet-stream")},
                )
                assert r1.status_code == 200, r1.text
                doc1 = r1.json()["document"]
                assert doc1["content_type"] == "application/pdf"
                assert doc1["page_count"] == 1
                assert doc1["is_encrypted"] is False
                assert "REF-BV-4455" in (doc1.get("extracted_summary") or "")

                r2 = await client.post(
                    f"/api/cases/{case.id}/documents",
                    data={"doc_type": "insurance", "title": "Protected Policy"},
                    files={"file": ("policy.pdf", locked_pdf, "application/pdf")},
                )
                assert r2.status_code == 200, r2.text
                doc2 = r2.json()["document"]
                assert doc2["content_type"] == "application/pdf"
                assert doc2["is_encrypted"] is True
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_admin_and_property_pdf_ingestion_endpoints_subq_and_deterministic(monkeypatch):
    """Admin and Hotel Ops AI PDF ingestion endpoints handle SubQ mock, deterministic fallback, scanned, encrypted, non-PDF."""
    await create_all_tables()
    async with session_scope() as session:
        company_id = get_settings().DEFAULT_COMPANY_ID
        await ensure_default_company(session)
        await ensure_hotel_seed_data(session, company_id)

    sample_pdf = _make_text_pdf(
        "Serengeti Tariff 2026 Rate USD 1,450 per night REF-SR-2026 effective 2026-07-01."
    )
    scanned_pdf = _make_scanned_pdf()
    encrypted_pdf = _make_encrypted_pdf()

    app.dependency_overrides[require_staff] = _super_admin_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. SubQ Savant mock enabled
            monkeypatch.setenv("USE_MOCK_SUBQ", "true")
            res_ai = await client.post(
                "/api/admin/documents/ingest-pdf",
                data={"doc_kind": "rate_sheet", "title": "Serengeti 2026 Tariff"},
                files={"file": ("tariff.pdf", sample_pdf, "application/pdf")},
            )
            assert res_ai.status_code == 200, res_ai.text
            payload_ai = res_ai.json()
            assert payload_ai["status"] == "ok"
            assert payload_ai["analysis"]["evaluator"] == "mock_subq_savant"
            assert payload_ai["extraction"]["page_count"] == 1

            # 2. Deterministic fallback (SubQ disabled + Hotel Ops route)
            monkeypatch.setenv("USE_MOCK_SUBQ", "false")
            with patch("app.services.pdf_ingestion.get_subq_client", return_value=None):
                res_ops = await client.post(
                    "/api/properties/khotels-entebbe/documents/ingest-pdf",
                    data={"doc_kind": "hotel_sop"},
                    files={"file": ("tariff.pdf", sample_pdf, "application/octet-stream")},
                )
            assert res_ops.status_code == 200, res_ops.text
            payload_ops = res_ops.json()
            assert payload_ops["analysis"]["evaluator"] == "deterministic"
            assert "2026-07-01" in payload_ops["analysis"]["dates"]
            assert any("1,450" in amt for amt in payload_ops["analysis"]["amounts"])

            # 3. Scanned PDF notice
            res_scan = await client.post(
                "/api/properties/khotels-entebbe/documents/ingest-pdf",
                data={"doc_kind": "hotel_sop"},
                files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
            )
            assert res_scan.status_code == 200, res_scan.text
            assert res_scan.json()["status"] == "scanned_needs_ocr"
            assert res_scan.json()["extraction"]["is_scanned"] is True

            # 4. Encrypted PDF rejected cleanly with 422
            res_enc = await client.post(
                "/api/admin/documents/ingest-pdf",
                data={"doc_kind": "contract"},
                files={"file": ("locked.pdf", encrypted_pdf, "application/pdf")},
            )
            assert res_enc.status_code == 422
            assert "password-protected" in res_enc.json()["detail"].lower()

            # 5. Non-PDF rejected with 415
            res_bad = await client.post(
                "/api/admin/documents/ingest-pdf",
                data={"doc_kind": "general"},
                files={"file": ("notes.txt", b"plain text only", "text/plain")},
            )
            assert res_bad.status_code == 415

            # 6. Oversized PDF rejected cleanly with 413
            import app.fast_api_app as fastapi_mod

            monkeypatch.setattr(fastapi_mod, "_PDF_INGEST_MAX_BYTES", 64)
            res_big = await client.post(
                "/api/admin/documents/ingest-pdf",
                data={"doc_kind": "general"},
                files={"file": ("big.pdf", sample_pdf, "application/pdf")},
            )
            assert res_big.status_code == 413
            assert "4.5 mb" in res_big.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
