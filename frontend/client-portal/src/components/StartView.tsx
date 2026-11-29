/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Start/inquiry view: new-inquiry form (POST /api/cases) or "resume my
 * journey" via case id + email (GET /api/cases/{id}, auth via magic link).
 */

import { useState } from "react";
import type { CSSProperties, ReactElement } from "react";

import { createCase, findCaseByEmail } from "../api";
import type { CompanyBranding } from "../api";
import type { CaseEnvelope } from "../types";

type StartViewProps = {
  /** Selected outfitter branding (plan §Task 18). Drives the header company
   *  name + brand color; null only transiently before the picker resolves. */
  company: CompanyBranding | null;
  /** Clears the stored outfitter choice and re-shows the CompanyPicker. */
  onSwitchOutfitter: () => void;
  onCaseReady: (envelope: CaseEnvelope, dreamTrip: string) => void;
  onResume: (caseId: string, email: string) => Promise<void>;
};

export function StartView({ company, onSwitchOutfitter, onCaseReady, onResume }: StartViewProps): ReactElement {
  const [mode, setMode] = useState<"new" | "resume">("new");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [partySize, setPartySize] = useState("2");
  const [dreamTrip, setDreamTrip] = useState("");
  const [resumeCaseId, setResumeCaseId] = useState("");
  const [resumeEmail, setResumeEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Item E: "I don't have my case ID or email link" recovery sub-flow, shown
  // inline within the "Resume my journey" tab. `findCaseStatus` renders the
  // same generic message regardless of whether a matching case was found —
  // mirrors the backend's intentionally non-committal response (see
  // `app/fast_api_app.py::find_case_by_email`).
  const [showFindCase, setShowFindCase] = useState(false);
  const [findCaseEmail, setFindCaseEmail] = useState("");
  const [findCaseSubmitting, setFindCaseSubmitting] = useState(false);
  const [findCaseStatus, setFindCaseStatus] = useState<string | null>(null);

  async function handleStartNew(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const envelope = await createCase({
        name,
        email,
        phone: phone.trim() || undefined,
        source: "website",
      });
      onCaseReady(envelope, dreamTrip);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResume(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await onResume(resumeCaseId.trim(), resumeEmail.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : "We could not find that journey.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleFindCase(): Promise<void> {
    setFindCaseSubmitting(true);
    try {
      await findCaseByEmail(findCaseEmail.trim());
    } catch {
      // Best-effort only -- the backend already collapses every outcome
      // (match, no match, send failure) into the same {status: "sent"}
      // response, so a thrown error here is almost certainly a network
      // problem, not "email not found". Show the identical generic message
      // either way rather than leaking a distinguishable error state.
    } finally {
      setFindCaseSubmitting(false);
      setFindCaseStatus("If we have a case on file for that email, we've sent you a link.");
    }
  }

  return (
    <div className="phone">
      <header
        className="appbar wanderlust-appbar"
        style={company?.brand_color ? ({ "--company-brand": company.brand_color } as CSSProperties) : undefined}
      >
        <div className="logo" aria-hidden="true">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
            <path d="M12 2 L14.4 9.6 L22 12 L14.4 14.4 L12 22 L9.6 14.4 L2 12 L9.6 9.6 Z" fill="currentColor" />
          </svg>
        </div>
        <div className="appbar-titles">
          <h1 className="serif">{company?.name ?? "Wanderlust"}</h1>
          <div className="sub">Your safari concierge</div>
        </div>
        <button
          type="button"
          className="switch-outfitter"
          onClick={onSwitchOutfitter}
          data-component-id="btn-switch-outfitter"
          aria-label="Switch to a different outfitter"
        >
          Switch outfitter
        </button>
      </header>

      <div className="startpage">
        <div>
          <h1 className="serif">Welcome!</h1>
          <p className="lede">Tell us a little about your dream African safari and we'll take it from there.</p>
        </div>

        <div className="tabs" role="tablist">
          <button
            type="button"
            className={`tab ${mode === "new" ? "active" : ""}`}
            onClick={() => setMode("new")}
            data-component-id="tab-start-new"
          >
            Start a new inquiry
          </button>
          <button
            type="button"
            className={`tab ${mode === "resume" ? "active" : ""}`}
            onClick={() => setMode("resume")}
            data-component-id="tab-resume-journey"
          >
            Resume my journey
          </button>
        </div>

        {error && <div className="error">{error}</div>}

        {mode === "new" ? (
          <form onSubmit={handleStartNew} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="field">
              <label htmlFor="name">Your name</label>
              <input
                id="name"
                data-component-id="input-inquiry-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                type="email"
                autoComplete="email"
                data-component-id="input-inquiry-email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="inquiry-phone">WhatsApp / Phone (optional)</label>
              <input
                id="inquiry-phone"
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                placeholder="+256 772 123 456"
                data-component-id="input-inquiry-phone"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
              <span className="field-hint">
                For fast itinerary, permit &amp; WhatsApp updates if email is delayed.
              </span>
            </div>
            <div className="field">
              <label htmlFor="party-size">Party size</label>
              <input
                id="party-size"
                type="number"
                min={1}
                data-component-id="input-inquiry-party-size"
                value={partySize}
                onChange={(e) => setPartySize(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="dream-trip">Tell us about your dream trip</label>
              <textarea
                id="dream-trip"
                data-component-id="input-inquiry-dream-trip"
                value={dreamTrip}
                onChange={(e) => setDreamTrip(e.target.value)}
                placeholder="e.g. Two of us, late July, Serengeti migration and gorilla trekking…"
              />
            </div>
            <button className="btn-primary" type="submit" disabled={submitting} data-component-id="btn-start-inquiry">
              {submitting ? "Starting…" : "Start my safari journey"}
            </button>
          </form>
        ) : (
          <form onSubmit={handleResume} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="field">
              <label htmlFor="resume-case-id">Case ID</label>
              <input
                id="resume-case-id"
                data-component-id="input-resume-case-id"
                value={resumeCaseId}
                onChange={(e) => setResumeCaseId(e.target.value)}
                placeholder="From your welcome email"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="resume-email">Email</label>
              <input
                id="resume-email"
                type="email"
                data-component-id="input-resume-email"
                value={resumeEmail}
                onChange={(e) => setResumeEmail(e.target.value)}
                required
              />
            </div>
            <button className="btn-primary" type="submit" disabled={submitting} data-component-id="btn-resume-journey">
              {submitting ? "Looking up…" : "Resume my journey"}
            </button>

            <button
              type="button"
              className="link-button"
              onClick={() => setShowFindCase((v) => !v)}
              data-component-id="btn-find-case-toggle"
              style={{ textAlign: "left", background: "none", border: "none", padding: 0, textDecoration: "underline", cursor: "pointer" }}
            >
              Don't have your case ID or email link? Click here
            </button>

            {showFindCase && (
              <div className="field" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <label htmlFor="find-case-email">Email you used when you inquired</label>
                <input
                  id="find-case-email"
                  type="email"
                  data-component-id="input-find-case-email"
                  value={findCaseEmail}
                  onChange={(e) => setFindCaseEmail(e.target.value)}
                  placeholder="you@example.com"
                />
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => void handleFindCase()}
                  disabled={findCaseSubmitting || !findCaseEmail.trim()}
                  data-component-id="btn-find-case-submit"
                >
                  {findCaseSubmitting ? "Sending…" : "Send me a link"}
                </button>
                {findCaseStatus && (
                  <div className="honest" data-component-id="find-case-status">
                    {findCaseStatus}
                  </div>
                )}
              </div>
            )}
          </form>
        )}
      </div>
    </div>
  );
}
