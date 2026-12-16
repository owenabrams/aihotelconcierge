# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""PDF validation, text extraction (`pypdf` + pure-Python fallback), and SubQ Savant ingestion."""

from __future__ import annotations

import io
import logging
import re
import zlib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.adapters.subq_client import get_subq_client

logger = logging.getLogger(__name__)

PDF_MAGIC_SEARCH_WINDOW = 1024
DEFAULT_MAX_PAGES = 80
DEFAULT_MAX_CHARS = 120_000

_PAGE_OBJ_RE = re.compile(rb"/Type\s*/Page(?![A-Za-z0-9_])")
_ENCRYPT_OBJ_RE = re.compile(rb"/Encrypt\b")
_PDF_STRUCT_RE = re.compile(rb"(endobj|%%EOF|/Type\s*/Page\b|/Root\b)")
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
_TJ_SINGLE_RE = re.compile(rb"\((?:\\.|[^\\)])*\)\s*Tj")
_TJ_ARRAY_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.S)
_PAREN_STR_RE = re.compile(rb"\(((?:\\.|[^\\)])*)\)")

_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(
    r"(?:(?:USD|UGX|EUR|GBP|KES|TZS)\s*[\d,]+(?:\.\d{1,2})?|\$\s*[\d,]+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_REF_CODE_RE = re.compile(
    r"\b(?:[A-Z]{2,5}-[A-Z0-9]{2,8}(?:-[A-Z0-9]{2,8})?|(?:PNR|REF|BOOKING|PERMIT|VISA)[:\s#-]*([A-Z0-9-]{4,16}))\b"
)


class PdfValidationError(ValueError):
    """Base error raised when an uploaded file fails PDF structural validation."""


class PdfEncryptedError(PdfValidationError):
    """Raised when an uploaded PDF is password-protected / encrypted."""


class PdfCorruptError(PdfValidationError):
    """Raised when an uploaded PDF appears truncated or unreadable."""


class PdfExtractionResult(BaseModel):
    """Low-level page count, text, and diagnostic flags extracted from a PDF."""

    filename: str = ""
    size_bytes: int = 0
    page_count: int = 0
    pages_extracted: int = 0
    text: str = ""
    char_count: int = 0
    truncated: bool = False
    is_scanned: bool = False
    is_encrypted: bool = False
    needs_ocr: bool = False
    engine: str = "pypdf"
    warnings: list[str] = Field(default_factory=list)


class PdfKeyFact(BaseModel):
    """Single structured key/value fact extracted from an ingested PDF."""

    label: str
    value: str


class PdfDocumentAnalysis(BaseModel):
    """Structured semantic summary + entities extracted from a PDF."""

    summary: str
    document_category: str = "general"
    key_facts: list[PdfKeyFact] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    reference_codes: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evaluator: str = "deterministic"
    decision_triage: dict[str, Any] | None = None


class PdfIngestionResult(BaseModel):
    """Full pipeline response combining extraction diagnostics and AI analysis."""

    filename: str
    doc_kind: str
    title: str
    size_bytes: int
    status: Literal["ok", "scanned_needs_ocr", "encrypted"]
    extraction: PdfExtractionResult
    analysis: PdfDocumentAnalysis


def is_valid_pdf_bytes(data: bytes) -> bool:
    """Return True when `%PDF-` header appears within the first 1,024 bytes (ISO 32000)."""
    if not data:
        return False
    return b"%PDF-" in data[:PDF_MAGIC_SEARCH_WINDOW]


def trim_pdf_prefix(data: bytes) -> bytes:
    """Trim leading BOM/whitespace/padding before `%PDF-` inside the ISO 1,024-byte header window."""
    if not data:
        return data
    idx = data[:PDF_MAGIC_SEARCH_WINDOW].find(b"%PDF-")
    if idx > 0:
        return data[idx:]
    return data


def _unescape_pdf_literal(raw: bytes) -> str:
    text = raw.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
    text = text.replace(b"\\n", b"\n").replace(b"\\r", b" ").replace(b"\\t", b" ")
    return text.decode("latin-1", errors="ignore")


def _extract_pdf_text_operators(chunk: bytes) -> list[str]:
    pieces: list[str] = []
    for match in _TJ_SINGLE_RE.finditer(chunk):
        inner = _PAREN_STR_RE.search(match.group(0))
        if inner:
            val = _unescape_pdf_literal(inner.group(1)).strip()
            if val:
                pieces.append(val)
    for arr_match in _TJ_ARRAY_RE.finditer(chunk):
        arr_parts = [_unescape_pdf_literal(m.group(1)) for m in _PAREN_STR_RE.finditer(arr_match.group(1))]
        joined = "".join(arr_parts).strip()
        if joined:
            pieces.append(joined)
    return pieces


def _extract_with_pure_python(
    trimmed: bytes,
    *,
    filename: str,
    size_bytes: int,
    max_pages: int,
    max_chars: int,
) -> PdfExtractionResult:
    if _ENCRYPT_OBJ_RE.search(trimmed):
        raise PdfEncryptedError(
            "This PDF is password-protected. Please unlock or remove the password and re-upload."
        )
    if not _PDF_STRUCT_RE.search(trimmed):
        raise PdfCorruptError("PDF appears corrupted or truncated and could not be parsed.")

    page_count = len(_PAGE_OBJ_RE.findall(trimmed))
    if page_count == 0 and (b"/Pages" not in trimmed and b"endobj" not in trimmed):
        raise PdfCorruptError("PDF contains no readable pages or is corrupted.")
    if page_count == 0 and b"stream" not in trimmed and b"%%EOF" not in trimmed:
        raise PdfCorruptError("PDF contains no readable pages or is corrupted.")
    effective_pages = max(1, page_count) if (page_count > 0 or b"%%EOF" in trimmed) else 0
    if effective_pages == 0:
        raise PdfCorruptError("PDF contains no readable pages or is corrupted.")

    chunks: list[str] = []
    chunks.extend(_extract_pdf_text_operators(trimmed))
    for stream_match in _STREAM_RE.finditer(trimmed):
        raw_stream = stream_match.group(1)
        candidates = [raw_stream]
        try:
            candidates.append(zlib.decompress(raw_stream))
        except Exception:
            pass
        for candidate in candidates:
            extracted = _extract_pdf_text_operators(candidate)
            if extracted:
                chunks.extend(extracted)

    text = "\n".join(dict.fromkeys(chunks)).strip()
    warnings: list[str] = []
    truncated = False
    pages_extracted = min(effective_pages, max_pages)
    if effective_pages > max_pages:
        truncated = True
        warnings.append(f"Extracted first {max_pages} of {effective_pages} pages.")
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
        truncated = True
        warnings.append(f"Extracted text truncated to {max_chars:,} characters.")

    alnum_chars = len(re.findall(r"[A-Za-z0-9]", text))
    is_scanned = effective_pages > 0 and alnum_chars < min(15 * effective_pages, 60)
    if is_scanned:
        warnings.append(
            "Scanned or image-only PDF detected (little or no selectable text). File is valid, but OCR/vision review is recommended."
        )

    return PdfExtractionResult(
        filename=filename,
        size_bytes=size_bytes,
        page_count=effective_pages,
        pages_extracted=pages_extracted,
        text=text,
        char_count=len(text),
        truncated=truncated,
        is_scanned=is_scanned,
        is_encrypted=False,
        needs_ocr=is_scanned,
        engine="pure_python",
        warnings=warnings,
    )


def extract_pdf_document(
    data: bytes,
    *,
    filename: str = "",
    max_pages: int = DEFAULT_MAX_PAGES,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> PdfExtractionResult:
    """Validate PDF bytes and extract page count, text, scanned status, and encryption diagnostics."""
    if not data or not is_valid_pdf_bytes(data):
        raise PdfValidationError("Uploaded file is not a valid PDF document.")

    trimmed = trim_pdf_prefix(data)
    size_bytes = len(data)

    try:
        import pypdf  # type: ignore[import-untyped]
        from pypdf.errors import PdfReadError  # type: ignore[import-untyped]
    except ImportError:
        return _extract_with_pure_python(
            trimmed,
            filename=filename,
            size_bytes=size_bytes,
            max_pages=max_pages,
            max_chars=max_chars,
        )

    try:
        reader = pypdf.PdfReader(io.BytesIO(trimmed), strict=False)
        if getattr(reader, "is_encrypted", False):
            unlocked = False
            try:
                res = reader.decrypt("")
                unlocked = bool(res)
            except Exception:
                unlocked = False
            if not unlocked:
                raise PdfEncryptedError(
                    "This PDF is password-protected. Please unlock or remove the password and re-upload."
                )

        page_count = len(reader.pages)
        if page_count <= 0:
            raise PdfCorruptError("PDF contains no readable pages or is corrupted.")

        warnings: list[str] = []
        truncated = False
        pages_to_read = min(page_count, max_pages)
        if page_count > max_pages:
            truncated = True
            warnings.append(f"Extracted first {max_pages} of {page_count} pages.")

        parts: list[str] = []
        total_len = 0
        pages_extracted = 0
        for idx in range(pages_to_read):
            page_text = (reader.pages[idx].extract_text() or "").strip()
            pages_extracted = idx + 1
            if not page_text:
                continue
            remaining = max_chars - total_len
            if remaining <= 0:
                truncated = True
                warnings.append(f"Extracted text truncated to {max_chars:,} characters.")
                break
            if len(page_text) > remaining:
                parts.append(page_text[:remaining].rstrip())
                total_len += remaining
                truncated = True
                warnings.append(f"Extracted text truncated to {max_chars:,} characters.")
                break
            parts.append(page_text)
            total_len += len(page_text)

        text = "\n\n".join(parts).strip()
        alnum_chars = len(re.findall(r"[A-Za-z0-9]", text))
        is_scanned = page_count > 0 and alnum_chars < min(15 * page_count, 60)
        if is_scanned:
            warnings.append(
                "Scanned or image-only PDF detected (little or no selectable text). File is valid, but OCR/vision review is recommended."
            )

        return PdfExtractionResult(
            filename=filename,
            size_bytes=size_bytes,
            page_count=page_count,
            pages_extracted=pages_extracted,
            text=text,
            char_count=len(text),
            truncated=truncated,
            is_scanned=is_scanned,
            is_encrypted=False,
            needs_ocr=is_scanned,
            engine="pypdf",
            warnings=warnings,
        )
    except PdfEncryptedError:
        raise
    except PdfCorruptError:
        raise
    except (PdfReadError, ValueError, KeyError, IndexError, TypeError, OverflowError) as exc:
        raise PdfCorruptError(f"PDF appears corrupted or unreadable: {exc}") from exc


def _unique_matches(pattern: re.Pattern[str], text: str, *, limit: int = 10) -> list[str]:
    seen: list[str] = []
    for match in pattern.finditer(text):
        raw = match.group(1) if (match.lastindex and match.group(1)) else match.group(0)
        val = " ".join(raw.split()).strip()
        if val and val not in seen:
            seen.append(val)
        if len(seen) >= limit:
            break
    return seen


def _resolve_title(filename: str, doc_kind: str, title: str) -> str:
    clean = (title or "").strip()
    if clean:
        return clean[:120]
    if filename:
        stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
        if stem:
            return stem[:120]
    return doc_kind.replace("_", " ").title()


def build_deterministic_pdf_analysis(
    extraction: PdfExtractionResult,
    *,
    doc_kind: str = "general",
    title: str = "",
) -> PdfDocumentAnalysis:
    """Build deterministic structured metadata + summary without requiring external LLM calls."""
    resolved_title = _resolve_title(extraction.filename, doc_kind, title)
    if extraction.is_encrypted:
        return PdfDocumentAnalysis(
            summary=f"{resolved_title}: Password-protected PDF stored safely. Unlock the document to extract full text.",
            document_category=doc_kind,
            key_facts=[PdfKeyFact(label="Protection", value="Encrypted / password-protected")],
            action_items=["Request an unlocked copy if automated review is needed."],
            confidence=0.95,
            evaluator="deterministic",
        )

    if extraction.is_scanned:
        return PdfDocumentAnalysis(
            summary=(
                f"{resolved_title} ({extraction.page_count} page{'s' if extraction.page_count != 1 else ''}): "
                "Scanned or image-only PDF with minimal selectable text. OCR or manual staff inspection is recommended."
            ),
            document_category=doc_kind,
            key_facts=[
                PdfKeyFact(label="Pages", value=str(extraction.page_count)),
                PdfKeyFact(label="Text Layer", value="Scanned / Image-Only"),
            ],
            action_items=["Verify scanned pages manually or run OCR before quoting figures."],
            confidence=0.45,
            evaluator="deterministic",
        )

    clean_text = " ".join(extraction.text.split())
    dates = _unique_matches(_DATE_RE, extraction.text, limit=8)
    amounts = _unique_matches(_AMOUNT_RE, extraction.text, limit=8)
    ref_codes = _unique_matches(_REF_CODE_RE, extraction.text, limit=8)

    excerpt = clean_text[:340].rstrip()
    if len(clean_text) > 340:
        excerpt += "..."
    summary = (
        f"{resolved_title} ({extraction.page_count} page{'s' if extraction.page_count != 1 else ''}): {excerpt}"
        if excerpt
        else f"{resolved_title} ({extraction.page_count} pages): Document parsed cleanly."
    )

    facts: list[PdfKeyFact] = [
        PdfKeyFact(label="Pages", value=str(extraction.page_count)),
        PdfKeyFact(label="Characters", value=f"{extraction.char_count:,}"),
    ]
    if dates:
        facts.append(PdfKeyFact(label="Detected Dates", value=", ".join(dates[:4])))
    if amounts:
        facts.append(PdfKeyFact(label="Detected Amounts", value=", ".join(amounts[:4])))
    if ref_codes:
        facts.append(PdfKeyFact(label="Reference Codes", value=", ".join(ref_codes[:4])))

    action_items: list[str] = []
    if extraction.truncated:
        action_items.append("Review full PDF for pages/text beyond the extraction window.")

    return PdfDocumentAnalysis(
        summary=summary,
        document_category=doc_kind,
        key_facts=facts,
        action_items=action_items,
        dates=dates,
        amounts=amounts,
        reference_codes=ref_codes,
        confidence=0.78 if extraction.text else 0.4,
        evaluator="deterministic",
    )


async def ingest_pdf_with_ai(
    data: bytes,
    *,
    filename: str = "",
    doc_kind: str = "general",
    title: str = "",
    context: dict[str, Any] | None = None,
    session: Any = None,
    company_id: str | None = None,
    allow_encrypted: bool = False,
) -> PdfIngestionResult:
    """Validate, extract text, and run SubQ Savant structured analysis with deterministic fallback."""
    resolved_title = _resolve_title(filename, doc_kind, title)
    try:
        extraction = extract_pdf_document(data, filename=filename)
    except PdfEncryptedError:
        if not allow_encrypted:
            raise
        extraction = PdfExtractionResult(
            filename=filename,
            size_bytes=len(data),
            page_count=0,
            pages_extracted=0,
            text="",
            char_count=0,
            truncated=False,
            is_scanned=False,
            is_encrypted=True,
            needs_ocr=False,
            engine="encrypted",
            warnings=["Password-protected PDF stored safely; automatic text extraction skipped."],
        )
        return PdfIngestionResult(
            filename=filename or "document.pdf",
            doc_kind=doc_kind,
            title=resolved_title,
            size_bytes=len(data),
            status="encrypted",
            extraction=extraction,
            analysis=build_deterministic_pdf_analysis(extraction, doc_kind=doc_kind, title=resolved_title),
        )

    baseline = build_deterministic_pdf_analysis(extraction, doc_kind=doc_kind, title=resolved_title)
    analysis = baseline

    # Primary fast-screening gate: Gemini Decision 2 (~150ms, $0 output tokens)
    decision_triage: dict[str, Any] | None = None
    try:
        from app.adapters.gemini_decision_client import evaluate_document_triage

        decision_triage = await evaluate_document_triage(
            data_bytes=data,
            mime_type="application/pdf",
            text_excerpt=extraction.text[:6000],
            doc_kind=doc_kind,
            filename=filename or "document.pdf",
        )
    except Exception as exc:
        logger.debug("Gemini Decision 2 PDF triage skipped (%s)", exc)

    if decision_triage:
        action_items = list(baseline.action_items)
        if decision_triage.get("is_cover_or_toc_only"):
            note = "Cover/TOC page detected by Decision 2; safe to exclude from training segments."
            if note not in action_items:
                action_items.insert(0, note)
        analysis = analysis.model_copy(
            update={
                "document_category": str(decision_triage.get("document_category") or baseline.document_category),
                "action_items": action_items,
                "confidence": max(baseline.confidence, float(decision_triage.get("category_confidence") or 0.85)),
                "evaluator": "gemini_decision_2",
                "decision_triage": decision_triage,
            }
        )

    if extraction.text.strip() and not extraction.is_scanned:
        try:
            subq_client = await get_subq_client(session=session, company_id=company_id)
            if subq_client is not None:
                ai_payload = await subq_client.analyze_pdf_document(
                    text=extraction.text,
                    filename=filename or "document.pdf",
                    doc_kind=doc_kind,
                    page_count=extraction.page_count,
                    context=context,
                )
                if isinstance(ai_payload, dict) and ai_payload.get("summary"):
                    raw_facts = ai_payload.get("key_facts") or []
                    parsed_facts: list[PdfKeyFact] = []
                    for item in raw_facts:
                        if isinstance(item, dict) and item.get("label") and item.get("value") is not None:
                            parsed_facts.append(
                                PdfKeyFact(label=str(item["label"])[:80], value=str(item["value"])[:240])
                            )
                    analysis = PdfDocumentAnalysis(
                        summary=str(ai_payload.get("summary") or baseline.summary)[:1200],
                        document_category=str(ai_payload.get("document_category") or analysis.document_category)[:60],
                        key_facts=parsed_facts or baseline.key_facts,
                        action_items=[str(x)[:240] for x in (ai_payload.get("action_items") or []) if str(x).strip()]
                        or analysis.action_items,
                        dates=[str(x)[:60] for x in (ai_payload.get("dates") or []) if str(x).strip()]
                        or baseline.dates,
                        amounts=[str(x)[:60] for x in (ai_payload.get("amounts") or []) if str(x).strip()]
                        or baseline.amounts,
                        reference_codes=[
                            str(x)[:60] for x in (ai_payload.get("reference_codes") or []) if str(x).strip()
                        ]
                        or baseline.reference_codes,
                        confidence=float(ai_payload.get("confidence", analysis.confidence)),
                        evaluator=str(ai_payload.get("evaluator") or "subq_savant"),
                        decision_triage=decision_triage,
                    )
        except Exception as exc:
            logger.warning("SubQ PDF analysis failed (%s); falling back to deterministic summary.", exc)

    status: Literal["ok", "scanned_needs_ocr", "encrypted"] = (
        "scanned_needs_ocr" if extraction.is_scanned else "ok"
    )
    return PdfIngestionResult(
        filename=filename or "document.pdf",
        doc_kind=doc_kind,
        title=resolved_title,
        size_bytes=len(data),
        status=status,
        extraction=extraction,
        analysis=analysis,
    )


__all__ = [
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MAX_PAGES",
    "PDF_MAGIC_SEARCH_WINDOW",
    "PdfCorruptError",
    "PdfDocumentAnalysis",
    "PdfEncryptedError",
    "PdfExtractionResult",
    "PdfIngestionResult",
    "PdfKeyFact",
    "PdfValidationError",
    "build_deterministic_pdf_analysis",
    "extract_pdf_document",
    "ingest_pdf_with_ai",
    "is_valid_pdf_bytes",
    "trim_pdf_prefix",
]
