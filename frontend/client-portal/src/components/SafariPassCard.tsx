/**
 * SafariPassCard — Perforated "SAFARI PASS" ticket card modeled on the Masai Mara
 * graphic with integrated real Travel Documents Vault (gorilla permits, e-visas,
 * passports, flight passes, insurance) that travelers can upload, inspect in a
 * native top-layer `<dialog>`, or manage cleanly.
 */

import { useEffect, useRef, useState } from "react";
import type { FormEvent, MouseEvent, ReactElement } from "react";

import { caseMediaUrl, deleteTravelDocument, travelDocumentDownloadUrl, travelDocumentViewUrl, uploadTravelDocument } from "../api";
import type { CaseEnvelope, SafariCase, TravelDocumentRecord, TravelDocumentType } from "../types";

type SafariPassCardProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  compact?: boolean;
};

const DOC_TYPE_LABELS: Record<TravelDocumentType, string> = {
  permit: "Park / Gorilla Permit",
  visa: "Travel Visa / ETA",
  vaccination: "Vaccination / Yellow Fever",
  passport: "Passport Copy",
  flight: "Flight Ticket",
  insurance: "Travel Insurance",
  other: "Travel Document",
};

function cleanPackageTitle(safariCase: SafariCase): string {
  return (
    safariCase.booking?.package_name ||
    safariCase.latest_proposal?.booking_snapshot?.package_name ||
    safariCase.latest_matches?.[0]?.name ||
    "Bespoke Safari Journey"
  );
}

function cleanDurationLabel(safariCase: SafariCase): string {
  const days =
    safariCase.booking?.duration_days ??
    safariCase.latest_proposal?.booking_snapshot?.duration_days ??
    safariCase.preferences?.duration_days ??
    safariCase.latest_matches?.[0]?.duration_days;
  return days ? `${days} Days` : "Custom Days";
}

function cleanDestinationSubtitle(safariCase: SafariCase, title: string): string {
  const lodgePark = safariCase.booking?.lodges?.[0]?.park;
  if (lodgePark) return lodgePark;
  const matchParks = safariCase.latest_matches?.[0]?.parks;
  if (matchParks && matchParks.length > 0) return matchParks.slice(0, 2).join(" · ");
  const lower = title.toLowerCase();
  if (lower.includes("bwindi") || lower.includes("uganda")) return "Uganda Highlands";
  if (lower.includes("mara") || lower.includes("kenya")) return "Kenya";
  if (lower.includes("serengeti") || lower.includes("tanzania")) return "Tanzania";
  if (lower.includes("volcanoes") || lower.includes("rwanda")) return "Rwanda";
  return "East Africa";
}

export function SafariPassCard({
  safariCase,
  proposalToken,
  onCaseUpdated,
  compact = false,
}: SafariPassCardProps): ReactElement {
  const uploadDialogRef = useRef<HTMLDialogElement | null>(null);
  const viewerDialogRef = useRef<HTMLDialogElement | null>(null);

  const [docType, setDocType] = useState<TravelDocumentType>("permit");
  const [titleInput, setTitleInput] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeDoc, setActiveDoc] = useState<TravelDocumentRecord | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const title = cleanPackageTitle(safariCase);
  const countrySubtitle = cleanDestinationSubtitle(safariCase, title);
  const durationLabel = cleanDurationLabel(safariCase);
  const specialistName = safariCase.latest_proposal?.assigned_specialist || "Guide Included";
  const documents = safariCase.travel_documents ?? [];

  useEffect(() => {
    const dlg = viewerDialogRef.current;
    if (!dlg) return;
    if (activeDoc && !dlg.open) {
      dlg.showModal?.();
    } else if (!activeDoc && dlg.open) {
      dlg.close?.();
    }
  }, [activeDoc]);

  function openUploadModal(): void {
    setError(null);
    setSelectedFile(null);
    setTitleInput("");
    setDocType("permit");
    uploadDialogRef.current?.showModal?.();
  }

  function closeUploadModal(): void {
    uploadDialogRef.current?.close?.();
  }

  function onBackdropClick(e: MouseEvent<HTMLDialogElement>, closeFn: () => void): void {
    if ("closedBy" in HTMLDialogElement.prototype) return;
    if (e.target !== e.currentTarget) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const inside =
      e.clientX >= rect.left &&
      e.clientX <= rect.right &&
      e.clientY >= rect.top &&
      e.clientY <= rect.bottom;
    if (!inside) closeFn();
  }

  const MAX_TRAVEL_DOC_BYTES = 10 * 1024 * 1024;

  async function handleSubmitUpload(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!selectedFile) {
      setError("Please select an image (JPG/PNG/WebP) or PDF document.");
      return;
    }
    if (selectedFile.size > MAX_TRAVEL_DOC_BYTES) {
      setError("File exceeds 10 MB (try compressing PDFs under 4.5 MB before uploading).");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const effectiveTitle = titleInput.trim() || DOC_TYPE_LABELS[docType];
      const envelope = await uploadTravelDocument(
        safariCase.id,
        selectedFile,
        docType,
        effectiveTitle,
        proposalToken,
      );
      onCaseUpdated?.(envelope);
      closeUploadModal();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(docId: string): Promise<void> {
    setDeletingId(docId);
    try {
      const envelope = await deleteTravelDocument(safariCase.id, docId, proposalToken);
      onCaseUpdated?.(envelope);
      setActiveDoc(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove document");
    } finally {
      setDeletingId(null);
    }
  }

  const activeDocUrl = activeDoc ? caseMediaUrl(activeDoc.url, proposalToken) : null;

  return (
    <article
      className={`safari-pass-card${compact ? " compact" : ""}`}
      data-component-id="card-safari-pass"
      aria-label="Safari Pass and Permits"
    >
      <div className="safari-pass-ticket">
        <div className="safari-pass-main">
          <div className="safari-pass-eyebrow">SAFARI PASS</div>
          <h2 className="safari-pass-title serif">{title}</h2>
          <p className="safari-pass-sub">{countrySubtitle}</p>

          <div className="safari-pass-meta-row">
            <span className="safari-pass-meta-item">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <rect x="3" y="4" width="18" height="18" rx="2" />
                <line x1="16" y1="2" x2="16" y2="6" />
                <line x1="8" y1="2" x2="8" y2="6" />
                <line x1="3" y1="10" x2="21" y2="10" />
              </svg>
              <span>{durationLabel}</span>
            </span>
            <span className="safari-pass-meta-item">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              </svg>
              <span>{documents.length > 0 ? `${documents.length} Permit / Doc${documents.length === 1 ? "" : "s"}` : "Permits Ready"}</span>
            </span>
            <span className="safari-pass-meta-item">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                <circle cx="12" cy="7" r="4" />
              </svg>
              <span>{specialistName}</span>
            </span>
          </div>
        </div>

        <div className="safari-pass-stub" aria-hidden="true">
          <svg className="safari-pass-stub-art" viewBox="0 0 120 92" fill="none">
            <circle cx="90" cy="24" r="14" fill="rgba(255,255,255,0.28)" />
            <path d="M8 76 Q38 66 72 74 T118 72 L118 92 L0 92 Z" fill="rgba(76, 52, 16, 0.28)" />
            <line x1="58" y1="70" x2="58" y2="42" stroke="rgba(76, 52, 16, 0.55)" strokeWidth="3" />
            <ellipse cx="58" cy="40" rx="26" ry="9" fill="rgba(76, 52, 16, 0.45)" />
          </svg>
          <div className="safari-pass-barcode">
            <svg viewBox="0 0 96 22" width="84" height="20" fill="currentColor">
              <rect x="2" y="2" width="3" height="18" />
              <rect x="7" y="2" width="1.5" height="18" />
              <rect x="11" y="2" width="4" height="18" />
              <rect x="18" y="2" width="2" height="18" />
              <rect x="22" y="2" width="1.5" height="18" />
              <rect x="26" y="2" width="3.5" height="18" />
              <rect x="33" y="2" width="2" height="18" />
              <rect x="38" y="2" width="4" height="18" />
              <rect x="45" y="2" width="1.5" height="18" />
              <rect x="49" y="2" width="3" height="18" />
              <rect x="55" y="2" width="2" height="18" />
              <rect x="60" y="2" width="4" height="18" />
              <rect x="67" y="2" width="1.5" height="18" />
              <rect x="72" y="2" width="3" height="18" />
              <rect x="78" y="2" width="2" height="18" />
              <rect x="83" y="2" width="3.5" height="18" />
              <rect x="89" y="2" width="2" height="18" />
            </svg>
            <span className="safari-pass-code">{safariCase.id.slice(0, 8).toUpperCase()}</span>
          </div>
        </div>
      </div>

      {/* Permits & Visas Vault integrated into Safari Pass */}
      <div className="safari-pass-docs">
        <div className="safari-pass-docs-head">
          <span className="safari-pass-docs-label">Permits, Visas &amp; Passes</span>
          <button
            type="button"
            className="safari-pass-upload-btn"
            onClick={openUploadModal}
            data-component-id="btn-open-document-upload"
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
            <span>{documents.length > 0 ? "Add permit / visa" : "Upload permit or visa"}</span>
          </button>
        </div>

        {documents.length > 0 ? (
          <div className="safari-pass-doc-strip" role="list">
            {documents.map((doc) => {
              const docUrl = caseMediaUrl(doc.url, proposalToken);
              const isImg = doc.content_type.startsWith("image/");
              return (
                <button
                  key={doc.id}
                  type="button"
                  role="listitem"
                  className="safari-doc-chip"
                  onClick={() => setActiveDoc(doc)}
                  data-component-id={`btn-view-doc-${doc.doc_type}`}
                >
                  {isImg && docUrl ? (
                    <img src={docUrl} alt={doc.title} className="safari-doc-thumb" />
                  ) : (
                    <span className="safari-doc-pdf-badge" aria-hidden="true">PDF</span>
                  )}
                  <span className="safari-doc-chip-text">
                    <strong>{doc.title}</strong>
                    <small>{doc.doc_type}</small>
                  </span>
                </button>
              );
            })}
          </div>
        ) : (
          <p className="safari-pass-docs-empty">
            Keep your gorilla trekking permit, e-visa, vaccination certificate, or flight pass ready inside your Safari Pass.
          </p>
        )}
      </div>

      {/* Upload dialog (native top-layer modal) */}
      <dialog
        ref={uploadDialogRef}
        className="safari-doc-dialog"
        closedby="any"
        aria-labelledby={`doc-upload-title-${safariCase.id}`}
        onClick={(e) => onBackdropClick(e, closeUploadModal)}
      >
        <div className="safari-doc-dialog-head">
          <h3 id={`doc-upload-title-${safariCase.id}`} className="serif">
            Add Permit or Travel Document
          </h3>
          <button
            type="button"
            className="safari-doc-close-btn"
            onClick={closeUploadModal}
            aria-label="Close document upload dialog"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
              <path d="M6 6l12 12M18 6 6 18" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <form onSubmit={(e) => void handleSubmitUpload(e)} className="safari-doc-form">
          <label htmlFor={`doc-type-${safariCase.id}`}>Document type</label>
          <select
            id={`doc-type-${safariCase.id}`}
            value={docType}
            onChange={(e) => setDocType(e.target.value as TravelDocumentType)}
            data-component-id="select-travel-doc-type"
          >
            <option value="permit">Park or Gorilla Permit</option>
            <option value="visa">Travel Visa / ETA</option>
            <option value="vaccination">Vaccination / Yellow Fever Certificate</option>
            <option value="passport">Passport Bio Page</option>
            <option value="flight">Flight Boarding Pass / E-Ticket</option>
            <option value="insurance">Medical / Travel Insurance</option>
            <option value="other">Other Safari Document</option>
          </select>

          <label htmlFor={`doc-title-${safariCase.id}`}>Label (shown on your Safari Pass)</label>
          <input
            id={`doc-title-${safariCase.id}`}
            type="text"
            placeholder="e.g. UWA Bwindi Gorilla Permit"
            value={titleInput}
            onChange={(e) => setTitleInput(e.target.value)}
            data-component-id="input-travel-doc-title"
          />

          <label htmlFor={`doc-file-${safariCase.id}`}>Photo or PDF</label>
          <input
            id={`doc-file-${safariCase.id}`}
            type="file"
            accept="image/jpeg,image/png,image/webp,application/pdf"
            onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            data-component-id="input-travel-doc-file"
          />

          {error && <div className="error" role="alert">{error}</div>}

          <div className="safari-doc-dialog-actions">
            <button type="button" className="btn-secondary" onClick={closeUploadModal}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn-primary"
              disabled={busy}
              data-component-id="btn-submit-travel-doc"
            >
              {busy ? "Saving to pass…" : "Save to Safari Pass"}
            </button>
          </div>
        </form>
      </dialog>

      {/* Document viewer dialog */}
      <dialog
        ref={viewerDialogRef}
        className="safari-doc-viewer-dialog"
        closedby="any"
        aria-labelledby={`doc-view-title-${safariCase.id}`}
        onClose={() => setActiveDoc(null)}
        onClick={(e) => onBackdropClick(e, () => setActiveDoc(null))}
      >
        {activeDoc && (
          <div className="safari-doc-viewer-inner">
            <div className="safari-doc-dialog-head">
              <div>
                <h3 id={`doc-view-title-${safariCase.id}`} className="serif">
                  {activeDoc.title}
                </h3>
                <p className="safari-doc-viewer-meta">
                  {DOC_TYPE_LABELS[activeDoc.doc_type]}
                  {activeDoc.filename ? ` · ${activeDoc.filename}` : ""}
                </p>
              </div>
              <button
                type="button"
                className="safari-doc-close-btn"
                onClick={() => setActiveDoc(null)}
                aria-label="Close document preview"
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
                  <path d="M6 6l12 12M18 6 6 18" strokeLinecap="round" />
                </svg>
              </button>
            </div>
            <div className="safari-doc-preview-frame">
              {activeDoc.content_type.startsWith("image/") && activeDocUrl ? (
                <img src={activeDocUrl} alt={activeDoc.title} className="safari-doc-full-img" />
              ) : activeDocUrl ? (
                <div className="safari-doc-pdf-wrap">
                  <div className="safari-doc-pdf-banner" data-component-id="safari-doc-pdf-banner">
                    <div className="safari-doc-pdf-banner-copy">
                      <strong>
                        PDF Preview
                        {activeDoc.page_count ? ` (${activeDoc.page_count} page${activeDoc.page_count === 1 ? "" : "s"})` : ""}
                      </strong>
                      <span>
                        On iPhone / iPad Safari, inline preview may show page 1 only — open the full PDF for all pages.
                      </span>
                    </div>
                    <div className="safari-doc-pdf-banner-actions">
                      <a
                        className="btn-primary"
                        href={activeDocUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        Open full PDF
                      </a>
                      <a
                        className="btn-secondary"
                        href={travelDocumentDownloadUrl(safariCase.id, activeDoc.id, proposalToken)}
                        download={activeDoc.filename || undefined}
                      >
                        Download PDF
                      </a>
                    </div>
                  </div>
                  {(activeDoc.extracted_summary || activeDoc.is_scanned || activeDoc.is_encrypted) && (
                    <div className="safari-doc-ai-meta" data-component-id="safari-doc-ai-meta">
                      <span className="safari-doc-ai-badge">
                        {activeDoc.is_encrypted
                          ? "Password-Protected PDF"
                          : activeDoc.is_scanned
                            ? "Scanned PDF"
                            : "Extracted Summary"}
                      </span>
                      {activeDoc.extracted_summary && <p>{activeDoc.extracted_summary}</p>}
                    </div>
                  )}
                  <iframe src={activeDocUrl} title={activeDoc.title} className="safari-doc-full-pdf" />
                </div>
              ) : null}
            </div>
            <div className="safari-doc-dialog-actions">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handleDelete(activeDoc.id)}
                disabled={deletingId === activeDoc.id}
                data-component-id="btn-delete-travel-doc"
              >
                {deletingId === activeDoc.id ? "Removing…" : "Remove from pass"}
              </button>
              <a
                className="btn-secondary"
                href={travelDocumentViewUrl(safariCase.id, activeDoc.id, proposalToken)}
                target="_blank"
                rel="noopener noreferrer"
                data-component-id="link-travel-doc-view"
              >
                Viewer Page
              </a>
              <a
                className="btn-secondary"
                href={travelDocumentDownloadUrl(safariCase.id, activeDoc.id, proposalToken)}
                download={activeDoc.filename || undefined}
                data-component-id="link-travel-doc-download"
              >
                Download
              </a>
              {activeDocUrl && (
                <a className="btn-primary" href={activeDocUrl} target="_blank" rel="noopener noreferrer">
                  Open raw file
                </a>
              )}
            </div>
          </div>
        )}
      </dialog>
    </article>
  );
}
