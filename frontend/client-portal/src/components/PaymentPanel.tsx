/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Reserve/deposit panel shown once a proposal is accepted (NEGOTIATING).
 * Supports four payment rails modeled on the hotel booking flow (without
 * folio split): Card (Stripe/Sandbox checkout), Mobile Money (MTN / Airtel),
 * Bank Transfer (EFT / Wire), and Cash at Office.
 *
 * Honest-UI contract: never sets DEPOSIT_PAID from client input. Non-card
 * rails submit an audit notice to Ops (`POST /api/cases/{id}/payment-submission`),
 * while Card opens the hosted payment link and waits for webhook verification.
 */

import { useState } from "react";
import type { FormEvent, ReactElement } from "react";

import { getPaymentLink, submitPaymentNotice } from "../api";
import type { PaymentSubmissionMethod, PaymentSubmissionResponse } from "../api";
import { resolveCardImageUrl } from "../lib/safariGraphics";
import type { CaseEnvelope, SafariCase } from "../types";
import { Stepper } from "./Stepper";

export type PaymentRailOption = "card" | PaymentSubmissionMethod;

type PaymentPanelProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onGoToChat: () => void;
  onCaseUpdate?: (envelope: CaseEnvelope) => void;
  companyName?: string;
};

const RAIL_OPTIONS: {
  id: PaymentRailOption;
  label: string;
  subtitle: string;
}[] = [
  { id: "card", label: "Card", subtitle: "Visa, Mastercard, Apple Pay" },
  { id: "mobile_money", label: "Mobile Money", subtitle: "MTN MoMo or Airtel Money" },
  { id: "bank_transfer", label: "Bank Transfer", subtitle: "Wire / SWIFT / EFT" },
  { id: "cash", label: "Cash / Office", subtitle: "In-person Kampala settlement" },
];

function RailIcon({ rail }: { rail: PaymentRailOption }): ReactElement {
  if (rail === "mobile_money") {
    return (
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="6" y="2" width="12" height="20" rx="2.5" />
        <path d="M10 18h4" strokeLinecap="round" />
      </svg>
    );
  }
  if (rail === "bank_transfer") {
    return (
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M3 10h18M5 10v8M10 10v8M14 10v8M19 10v8M2 18h20M12 3 2 8h20z" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  if (rail === "cash") {
    return (
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="2" y="6" width="20" height="12" rx="2" />
        <circle cx="12" cy="12" r="3" />
      </svg>
    );
  }
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <rect x="2" y="5" width="20" height="14" rx="2.5" />
      <path d="M2 10h20" />
    </svg>
  );
}

export function PaymentPanel({
  safariCase,
  proposalToken,
  onGoToChat,
  onCaseUpdate,
  companyName = "Big Ten Safaris",
}: PaymentPanelProps): ReactElement {
  const [selectedRail, setSelectedRail] = useState<PaymentRailOption>("card");
  const [checkoutUrl, setCheckoutUrl] = useState<string | null>(null);
  const [amountUsd, setAmountUsd] = useState<number | null>(null);
  const [momoNetwork, setMomoNetwork] = useState<"MTN Mobile Money" | "Airtel Money">("MTN Mobile Money");
  const [momoPhone, setMomoPhone] = useState(safariCase.client.phone ?? "");
  const [reference, setReference] = useState("");
  const [preferredDate, setPreferredDate] = useState("");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedNotice, setSubmittedNotice] = useState<PaymentSubmissionResponse["submission"] | null>(null);

  const latestProposal = safariCase.latest_proposal;
  const matchedPkg = latestProposal
    ? safariCase.latest_matches?.find((m) => m.package_id === latestProposal.package_id)
    : undefined;
  const packageTitle = latestProposal
    ? safariCase.booking?.package_name ||
      latestProposal.booking_snapshot?.package_name ||
      matchedPkg?.name ||
      latestProposal.package_id
    : "Your safari";
  const summaryPhotoUrl = resolveCardImageUrl(latestProposal?.hero_image_url, {
    package_id: latestProposal?.package_id,
    name: packageTitle,
    country: matchedPkg?.country,
  });

  const expectedDepositUsd = latestProposal ? Math.round(latestProposal.price_usd * 0.3) : null;
  const displayDeposit = amountUsd ?? expectedDepositUsd;
  const depositLabel = displayDeposit != null ? `$${displayDeposit.toLocaleString()}` : "30%";
  const bookingReference = `SAFARI-${safariCase.id.slice(0, 8).toUpperCase()}`;

  async function handleGetLink(): Promise<void> {
    setLoading(true);
    setError(null);
    try {
      const body = await getPaymentLink(safariCase.id, proposalToken);
      setCheckoutUrl(body.checkout_url);
      setAmountUsd(body.amount_usd);
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      if (/failed to fetch|networkerror|load failed/i.test(raw)) {
        setError(
          "Unable to reach the payment server right now — check your connection or use Mobile Money / Bank Transfer below.",
        );
      } else {
        setError(raw || "Could not prepare your checkout link — try again.");
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmitNotice(e: FormEvent, method: PaymentSubmissionMethod): Promise<void> {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const providerLabel =
        method === "mobile_money"
          ? momoNetwork
          : method === "bank_transfer"
            ? "Bank Transfer (Wire / EFT)"
            : "Cash at Office";
      const resp = await submitPaymentNotice(
        safariCase.id,
        {
          method,
          provider_label: providerLabel,
          phone_number: method === "mobile_money" ? momoPhone.trim() || undefined : undefined,
          reference: reference.trim() || bookingReference,
          preferred_date: preferredDate.trim() || undefined,
          notes: notes.trim() || undefined,
        },
        proposalToken,
      );
      setSubmittedNotice(resp.submission);
      onCaseUpdate?.({ case: resp.case });
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      if (/failed to fetch|networkerror|load failed/i.test(raw)) {
        setError("Unable to reach the server right now. Check your connection and try submitting again.");
      } else {
        setError(raw || "Could not send your payment notice — try again.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="phone paypage">
      <header className="appbar">
        <button className="back" aria-label="Back to proposal" onClick={onGoToChat} data-component-id="btn-back-to-chat-from-payment">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M15 5 8 12l7 7" stroke="#F6EFDF" strokeWidth="2.5" strokeLinecap="round" />
          </svg>
        </button>
        <div>
          <h1 className="serif">Reserve your safari</h1>
          <div className="sub">Secure deposit · {companyName}</div>
        </div>
      </header>

      <Stepper currentStep={safariCase.current_step} />

      <section className="pay-section">
        <h2 className="sec serif">You&apos;re reserving</h2>
        <article className="summary">
          <div className="photo">
            <img src={summaryPhotoUrl} alt={packageTitle} className="pay-summary-img" />
          </div>
          <div className="body">
            <h3 className="serif">{packageTitle}</h3>
            <div className="facts">
              {safariCase.client.name ?? "You"} · {safariCase.preferences?.party_size ?? "?"} travellers
              <br />
              {latestProposal
                ? `$${latestProposal.price_usd.toLocaleString()} USD total${expectedDepositUsd != null ? ` · $${expectedDepositUsd.toLocaleString()} (30% deposit)` : ""}`
                : "Pricing pending"}
            </div>
          </div>
        </article>
      </section>

      <section className="pay-section">
        <h2 className="sec serif">Choose how to pay your deposit</h2>
        <div className="checkout">
          <fieldset className="pay-rail-fieldset">
            <legend className="pay-rail-legend">Payment method</legend>
            <div className="pay-rail-grid">
              {RAIL_OPTIONS.map((opt) => {
                const active = selectedRail === opt.id;
                return (
                  <label
                    key={opt.id}
                    className={`pay-rail-option${active ? " is-active" : ""}`}
                    data-component-id={`radio-payment-rail-${opt.id}`}
                  >
                    <input
                      type="radio"
                      name="payment_rail"
                      value={opt.id}
                      checked={active}
                      onChange={() => {
                        setSelectedRail(opt.id);
                        setError(null);
                      }}
                    />
                    <span className="pay-rail-icon">
                      <RailIcon rail={opt.id} />
                    </span>
                    <span className="pay-rail-text">
                      <strong>{opt.label}</strong>
                      <small>{opt.subtitle}</small>
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {selectedRail === "card" && (
            <div className="pay-rail-panel" data-component-id="panel-payment-card">
              <div className="payhead">
                <span className="locky" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                    <rect x="5" y="10" width="14" height="10" rx="2.5" stroke="#2E4229" strokeWidth="2" />
                    <path d="M8 10V7a4 4 0 0 1 8 0v3" stroke="#2E4229" strokeWidth="2" />
                  </svg>
                </span>
                <div>
                  <div className="t">Instant card checkout</div>
                  <div className="d">Finish payment on a secure hosted page — we never store your card details.</div>
                </div>
              </div>

              {!checkoutUrl ? (
                <button
                  type="button"
                  className="btn-pay"
                  onClick={() => void handleGetLink()}
                  disabled={loading}
                  data-component-id="btn-get-payment-link"
                >
                  {loading ? "Preparing checkout…" : `Pay ${depositLabel} Deposit by Card`}
                </button>
              ) : (
                <a
                  className="btn-pay"
                  href={checkoutUrl}
                  target="_blank"
                  rel="noreferrer"
                  data-component-id="link-continue-to-checkout"
                  style={{ display: "block", textAlign: "center", textDecoration: "none" }}
                >
                  Continue to secure payment{displayDeposit != null ? ` — $${displayDeposit.toLocaleString()}` : ""}
                </a>
              )}
            </div>
          )}

          {selectedRail === "mobile_money" && (
            <form
              className="pay-rail-panel pay-form"
              onSubmit={(e) => void handleSubmitNotice(e, "mobile_money")}
              data-component-id="panel-payment-mobile-money"
            >
              <fieldset className="pay-subradio-group">
                <legend>Select mobile wallet network</legend>
                <div className="pay-subradio-row">
                  {(["MTN Mobile Money", "Airtel Money"] as const).map((net) => (
                    <label key={net} className={`pay-subradio${momoNetwork === net ? " is-active" : ""}`}>
                      <input
                        type="radio"
                        name="momo_network"
                        value={net}
                        checked={momoNetwork === net}
                        onChange={() => setMomoNetwork(net)}
                      />
                      <span>{net}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              <div className="pay-field">
                <label htmlFor="momo-phone">Mobile Money number</label>
                <p className="field-hint">Include country code (e.g. +256 772 123 456). Keep WhatsApp notifications on this line if needed.</p>
                <input
                  id="momo-phone"
                  type="tel"
                  inputMode="tel"
                  autoComplete="tel"
                  value={momoPhone}
                  onChange={(e) => setMomoPhone(e.target.value)}
                  placeholder="+256 772 123 456"
                  required
                  data-component-id="input-momo-phone"
                />
              </div>

              <div className="pay-field">
                <label htmlFor="momo-ref">Transaction ID / reference (if already sent)</label>
                <input
                  id="momo-ref"
                  type="text"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  placeholder={`Optional — or use ${bookingReference}`}
                  data-component-id="input-momo-ref"
                />
              </div>

              <button
                type="submit"
                className="btn-pay"
                disabled={loading || !momoPhone.trim()}
                data-component-id="btn-submit-momo-payment"
              >
                {loading ? "Sending notice…" : `Submit ${momoNetwork} Notice — ${depositLabel}`}
              </button>
            </form>
          )}

          {selectedRail === "bank_transfer" && (
            <form
              className="pay-rail-panel pay-form"
              onSubmit={(e) => void handleSubmitNotice(e, "bank_transfer")}
              data-component-id="panel-payment-bank-transfer"
            >
              <div className="pay-bank-instructions">
                <div><strong>Beneficiary:</strong> {companyName} Reservations Trust</div>
                <div><strong>Reference to include:</strong> <code>{bookingReference}</code></div>
                <div><strong>Deposit amount:</strong> {depositLabel} USD</div>
                <p className="field-hint" style={{ marginTop: 6 }}>
                  Ask Zuri or our reservations desk on WhatsApp if your bank needs SWIFT / IBAN routing codes for USD or UGX settlement.
                </p>
              </div>

              <div className="pay-field">
                <label htmlFor="bank-ref">Transfer reference / SWIFT trace number</label>
                <input
                  id="bank-ref"
                  type="text"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  placeholder={bookingReference}
                  required
                  data-component-id="input-bank-ref"
                />
              </div>

              <div className="pay-field">
                <label htmlFor="bank-notes">Bank name or transfer note (optional)</label>
                <input
                  id="bank-notes"
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="e.g. Sent from Stanbic USD account"
                  data-component-id="input-bank-notes"
                />
              </div>

              <button
                type="submit"
                className="btn-pay"
                disabled={loading || !reference.trim()}
                data-component-id="btn-submit-bank-payment"
              >
                {loading ? "Notifying desk…" : `Notify Bank Transfer — ${depositLabel}`}
              </button>
            </form>
          )}

          {selectedRail === "cash" && (
            <form
              className="pay-rail-panel pay-form"
              onSubmit={(e) => void handleSubmitNotice(e, "cash")}
              data-component-id="panel-payment-cash"
            >
              <div className="pay-bank-instructions">
                <div><strong>In-person office settlement</strong></div>
                <p className="field-hint" style={{ marginTop: 4 }}>
                  Let our team know when you will visit the {companyName} desk (or settle with your driver-guide before briefing) so your permits are held safely.
                </p>
              </div>

              <div className="pay-field">
                <label htmlFor="cash-date">Preferred visit or arrival date</label>
                <input
                  id="cash-date"
                  type="date"
                  value={preferredDate}
                  onChange={(e) => setPreferredDate(e.target.value)}
                  required
                  data-component-id="input-cash-date"
                />
              </div>

              <div className="pay-field">
                <label htmlFor="cash-notes">Settlement notes (optional)</label>
                <input
                  id="cash-notes"
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="e.g. Paying USD cash at Kampala office at 10am"
                  data-component-id="input-cash-notes"
                />
              </div>

              <button
                type="submit"
                className="btn-pay"
                disabled={loading || !preferredDate}
                data-component-id="btn-submit-cash-payment"
              >
                {loading ? "Recording arrangement…" : `Arrange Cash Deposit — ${depositLabel}`}
              </button>
            </form>
          )}

          {error && <div className="error" style={{ marginTop: 10 }}>{error}</div>}

          {submittedNotice && (
            <div className="pay-pending-confirm" role="status" data-component-id="status-payment-submitted">
              <strong>Payment notice received ({submittedNotice.provider_label})</strong>
              <p>
                Expected deposit: ${submittedNotice.deposit_usd.toLocaleString()} USD
                {submittedNotice.reference ? ` · Ref: ${submittedNotice.reference}` : ""}
                {submittedNotice.phone_number ? ` · Wallet: ${submittedNotice.phone_number}` : ""}.
                Our reservations desk is verifying funds — your status updates to Confirmed automatically once verified.
              </p>
            </div>
          )}

          <div className="honest card">
            Your reservation is confirmed only after your payment is verified. We never show a paid state until
            the server confirms it — refresh any time to check.
          </div>
        </div>
      </section>
    </div>
  );
}
