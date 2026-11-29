/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Proposal view: iframe of the tokenized proposal artifact URL
 * (`case.latest_proposal_url` / `case.proposals[n]`), a version dropdown,
 * Accept & Reserve (fires `proposal_accepted` then refetches the case) and
 * Request changes (fires `revision_requested` then routes to chat).
 */

import { useMemo, useState } from "react";
import type { ReactElement } from "react";

import { getCase, postClientAction } from "../api";
import type { CaseEnvelope, SafariCase } from "../types";
import { Stepper } from "./Stepper";

type ProposalViewProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onCaseUpdate: (envelope: CaseEnvelope) => void;
  onRequestChanges: () => void;
  /** Navigates to PaymentPanel once the case is NEGOTIATING (proposal
   *  accepted, deposit not yet paid). Optional so ProposalView keeps
   *  working if a caller doesn't wire it up. */
  onGoToPayment?: () => void;
  companyName?: string;
};

function proposalArtifactUrl(safariCase: SafariCase, version: number, fallbackToken?: string | null): string | null {
  const proposal = safariCase.proposals.find((p) => p.version === version);
  if (!proposal) return null;
  // The token lives on the ProposalRecord itself; fallback to passed-in proposalToken or access_token.
  const token = proposal.token || fallbackToken || safariCase.access_token || "";
  return `/api/proposals/${encodeURIComponent(safariCase.id)}/${version}?t=${encodeURIComponent(token)}`;
}

function proposalPdfUrl(safariCase: SafariCase, version: number, fallbackToken?: string | null): string | null {
  const proposal = safariCase.proposals.find((p) => p.version === version);
  if (!proposal) return null;
  const token = proposal.token || fallbackToken || safariCase.access_token || "";
  const qs = token ? `?t=${encodeURIComponent(token)}` : "";
  return `/api/proposals/${encodeURIComponent(safariCase.id)}/${version}/pdf${qs}`;
}

export function ProposalView({
  safariCase,
  proposalToken,
  onCaseUpdate,
  onRequestChanges,
  onGoToPayment,
  companyName = "Big Ten Safaris",
}: ProposalViewProps): ReactElement {
  const latestVersion = safariCase.proposals.length
    ? safariCase.proposals[safariCase.proposals.length - 1].version
    : null;
  const [selectedVersion, setSelectedVersion] = useState<number | null>(latestVersion);
  const [busy, setBusy] = useState<"accept" | "changes" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const iframeUrl = useMemo(() => {
    const ver = selectedVersion ?? latestVersion;
    if (ver != null) {
      const rel = proposalArtifactUrl(safariCase, ver, proposalToken);
      if (rel) return rel;
    }
    return safariCase.latest_proposal_url;
  }, [safariCase, selectedVersion, latestVersion, proposalToken]);

  const pdfUrl = useMemo(() => {
    const ver = selectedVersion ?? latestVersion;
    if (ver != null) {
      return proposalPdfUrl(safariCase, ver, proposalToken);
    }
    return null;
  }, [safariCase, selectedVersion, latestVersion, proposalToken]);

  const canAct = safariCase.current_step === "PROPOSAL_SENT";

  async function refetch(): Promise<void> {
    const envelope = await getCase(safariCase.id, proposalToken);
    onCaseUpdate(envelope);
  }

  async function handleAccept(): Promise<void> {
    setBusy("accept");
    setError(null);
    try {
      const envelope = await postClientAction(safariCase.id, "proposal_accepted");
      onCaseUpdate(envelope);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record your acceptance.");
      await refetch().catch(() => undefined);
    } finally {
      setBusy(null);
    }
  }

  async function handleRequestChanges(): Promise<void> {
    setBusy("changes");
    setError(null);
    try {
      const envelope = await postClientAction(safariCase.id, "revision_requested");
      onCaseUpdate(envelope);
      onRequestChanges();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send your request.");
      await refetch().catch(() => undefined);
    } finally {
      setBusy(null);
    }
  }

  const latestProposal = safariCase.latest_proposal;
  const matchedPkgName = latestProposal
    ? safariCase.booking?.package_name ||
      latestProposal.booking_snapshot?.package_name ||
      safariCase.latest_matches?.find((m) => m.package_id === latestProposal.package_id)?.name ||
      latestProposal.package_id
    : null;

  return (
    <div className="phone proposalpage">
      <div className="magic">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 2 3 7v6c0 5 4 8 9 9 5-1 9-4 9-9V7l-9-5Z" stroke="#96691C" strokeWidth="2" />
        </svg>
        Secure link{safariCase.client.name ? ` for ${safariCase.client.name}` : ""} — no password needed
      </div>

      <Stepper currentStep={safariCase.current_step} />

      <header className="proposal-compact-head">
        <div className="proposal-compact-brandrow">
          <span className="proposal-compact-company">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 2L14.6 9.4L22 12L14.6 14.6L12 22L9.4 14.6L2 12L9.4 9.4Z" stroke="#8F6215" strokeWidth="2" />
            </svg>
            {companyName}
          </span>
          {latestProposal && (
            <span className="proposal-compact-ver" data-component-id="chip-proposal-version">
              Proposal v{latestProposal.version}
            </span>
          )}
        </div>
        <div className="proposal-compact-main">
          <div>
            <h1 className="serif">{matchedPkgName || "Your safari proposal"}</h1>
            {latestProposal && (
              <p className="proposal-compact-meta">
                ${latestProposal.price_usd.toLocaleString()} USD total · Prepared for {safariCase.client.name ?? "you"}
              </p>
            )}
          </div>
          {safariCase.proposals.length > 1 && (
            <div className="proposal-compact-verselect">
              <label htmlFor="proposal-version">Version</label>
              <select
                id="proposal-version"
                data-component-id="select-proposal-version"
                value={selectedVersion ?? ""}
                onChange={(e) => setSelectedVersion(Number(e.target.value))}
              >
                {safariCase.proposals.map((p) => (
                  <option key={p.version} value={p.version}>
                    v{p.version} — ${p.price_usd.toLocaleString()}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </header>

      <section className="proposal-frame-wrap">
        {iframeUrl ? (
          <>
            <iframe className="proposalframe" title="Your safari proposal" src={iframeUrl} />
            <div className="proposal-frame-actions">
              {pdfUrl && (
                <a
                  href={pdfUrl}
                  download
                  className="proposal-open-tab"
                  data-component-id="link-download-proposal-pdf"
                >
                  Download PDF
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                    <path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
                  </svg>
                </a>
              )}
              <a
                href={iframeUrl}
                target="_blank"
                rel="noreferrer"
                className="proposal-open-tab"
                data-component-id="link-open-proposal-tab"
              >
                Open full screen
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M7 17 17 7M7 7h10v10" />
                </svg>
              </a>
            </div>
          </>
        ) : (
          <p>No proposal is available yet — check back soon, or ask Zuri in chat.</p>
        )}
      </section>

      {error && (
        <section>
          <div className="error">{error}</div>
        </section>
      )}

      <div className="ctabar">
        {canAct ? (
          <>
            <button
              className="btn-primary"
              data-component-id="btn-reserve-safari"
              onClick={() => void handleAccept()}
              disabled={busy !== null}
            >
              {busy === "accept" ? "Confirming…" : "Accept & Reserve"}
            </button>
            <button
              className="btn-secondary"
              data-component-id="btn-request-changes"
              onClick={() => void handleRequestChanges()}
              disabled={busy !== null}
            >
              {busy === "changes" ? "Sending…" : "Request changes"}
            </button>
          </>
        ) : safariCase.current_step === "NEGOTIATING" && onGoToPayment ? (
          // Proposal already accepted — the only forward action left is the
          // deposit checkout (PaymentPanel). Honest-UI: this never marks the
          // deposit paid itself, it only navigates; PaymentPanel is the one
          // place that talks to the payment-link/checkout flow.
          <button
            className="btn-primary"
            data-component-id="btn-continue-to-payment"
            onClick={onGoToPayment}
          >
            Continue to payment
          </button>
        ) : null}
        <div className="honest">
          {canAct
            ? "Nothing is booked or charged until you confirm."
            : `Your proposal is now in "${safariCase.current_step}" — continue in chat.`}
        </div>
      </div>
    </div>
  );
}
