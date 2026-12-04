/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { type FormEvent, useState } from "react";
import { ApiError, ingestAdminPdf, type PdfIngestionResult } from "../api";

const MAX_PDF_UPLOAD_BYTES = 10 * 1024 * 1024;

interface PdfIngestionPanelProps {
  companyId: string | null;
}

export function PdfIngestionPanel({ companyId }: PdfIngestionPanelProps) {
  const [file, setFile] = useState<File | null>(null);
  const [docKind, setDocKind] = useState<string>("brochure");
  const [title, setTitle] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PdfIngestionResult | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!file) {
      setError("Please select a PDF file to analyze.");
      return;
    }
    if (file.size > MAX_PDF_UPLOAD_BYTES) {
      setError("PDF exceeds 10 MB limit (recommended under 4.5 MB). Please compress and retry.");
      return;
    }
    setBusy(true);
    try {
      const data = await ingestAdminPdf(file, {
        docKind,
        title: title.trim(),
        companyId,
      });
      setResult(data);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : "Failed to analyze PDF.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="settings-card"
      style={{ marginTop: 18 }}
      data-component-id="settings-pdf-ingestion"
    >
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">pdf</div>
        <div>
          <h3>AI PDF Document Ingestion</h3>
          <p className="settings-card-sub">
            Extract structured summaries, key dates, tariffs, and action items from brochures,
            rate sheets, SOPs, and supplier contracts using SubQ Savant.
          </p>
        </div>
        <span className="settings-card-tag">SubQ Savant</span>
      </div>
      <div className="settings-card-body">
        <form onSubmit={(e) => void handleSubmit(e)}>
          <div style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
            <div className="settings-field">
              <label htmlFor="admin-pdf-kind">Document Category</label>
              <select
                id="admin-pdf-kind"
                className="admin-form-input"
                value={docKind}
                onChange={(e) => setDocKind(e.target.value)}
                data-component-id="select-admin-pdf-kind"
              >
                <option value="brochure">Safari Brochure / Itinerary</option>
                <option value="rate_sheet">Rate Sheet / Tariff</option>
                <option value="hotel_sop">Hotel SOP / Policy</option>
                <option value="contract">Partner / Lodge Contract</option>
                <option value="general">General Document</option>
              </select>
            </div>
            <div className="settings-field">
              <label htmlFor="admin-pdf-title">Optional Title Override</label>
              <input
                id="admin-pdf-title"
                className="admin-form-input"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. 2026 Serengeti Green Season Tariff"
                data-component-id="input-admin-pdf-title"
              />
            </div>
          </div>

          <div className="settings-field" style={{ marginTop: 12 }}>
            <label htmlFor="admin-pdf-file">
              PDF File{" "}
              <span className="settings-field-hint">(unlocked .pdf, recommended under 4.5 MB)</span>
            </label>
            <input
              id="admin-pdf-file"
              type="file"
              accept="application/pdf,.pdf"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setError(null);
              }}
              data-component-id="input-admin-pdf-file"
            />
          </div>

          {error && (
            <div className="error-banner" style={{ marginTop: 12 }} role="alert">
              {error}
            </div>
          )}

          <div style={{ marginTop: 14, display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="submit"
              className="admin-btn-primary"
              disabled={busy || !file}
              data-component-id="btn-analyze-admin-pdf"
            >
              {busy ? "Analyzing PDF..." : "Analyze PDF"}
            </button>
            {file && (
              <span className="admin-form-hint">
                Selected: {file.name} ({Math.max(1, Math.round(file.size / 1024))} KB)
              </span>
            )}
          </div>
        </form>

        {result && (
          <div
            style={{
              marginTop: 18,
              padding: 16,
              borderRadius: 12,
              background: "#fafaf8",
              border: "1px solid #e5e7eb",
            }}
            data-component-id="admin-pdf-ingestion-result"
          >
            <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
              <strong style={{ fontSize: 14 }}>{result.title}</strong>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, fontSize: 12 }}>
                <span className="settings-card-tag">{result.extraction.page_count} page(s)</span>
                <span className="settings-card-tag">{result.extraction.engine}</span>
                <span className="settings-card-tag">
                  {result.analysis.evaluator.includes("subq") ? "SubQ Savant" : "Deterministic"}
                </span>
                <span className="settings-card-tag">
                  {result.status === "scanned_needs_ocr" ? "Scanned (OCR Recommended)" : "Extracted"}
                </span>
              </div>
            </div>

            {result.extraction.warnings.length > 0 && (
              <ul style={{ margin: "10px 0 0", paddingLeft: 18, color: "#92400e", fontSize: 13 }}>
                {result.extraction.warnings.map((w, idx) => (
                  <li key={idx}>{w}</li>
                ))}
              </ul>
            )}

            <p style={{ margin: "10px 0", fontSize: 13.5, lineHeight: 1.5 }}>{result.analysis.summary}</p>

            {result.analysis.key_facts.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "#6b7280", marginBottom: 4 }}>
                  Extracted Key Facts
                </div>
                <div style={{ display: "grid", gap: 6 }}>
                  {result.analysis.key_facts.map((fact, idx) => (
                    <div
                      key={idx}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        gap: 12,
                        fontSize: 13,
                        borderBottom: "1px solid #e5e7eb",
                        paddingBottom: 4,
                      }}
                    >
                      <span style={{ color: "#6b7280", fontWeight: 600 }}>{fact.label}</span>
                      <span style={{ fontWeight: 600, textAlign: "right" }}>{fact.value}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {result.analysis.action_items.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "#6b7280", marginBottom: 4 }}>
                  Recommended Follow-Up
                </div>
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                  {result.analysis.action_items.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
