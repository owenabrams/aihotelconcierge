/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Interactive Safari Folio & Multi-Installment Ledger card shared across
 * PRE_DEPARTURE, IN_TRIP, and POST_TRIP client stages.
 *
 * Honest-UI contract:
 * - Never marks installments confirmed on the client side.
 * - Card payments request a server-validated Stripe/Sandbox link via
 *   `GET /api/cases/{id}/payment-link?kind=...&amount_usd=...`.
 * - Non-card rails (Mobile Money, Bank Transfer, Cash) submit an audited
 *   notice via `POST /api/cases/{id}/payment-submission` for Ops verification.
 */

import { useState } from "react";
import type { FormEvent, ReactElement } from "react";

import {
  folioStatementUrl,
  getPaymentLink,
  submitPaymentNotice,
} from "../api";
import type { PaymentSubmissionMethod, PaymentSubmissionResponse } from "../api";
import {
  extraCategoryLabel,
  folioStatusMeta,
  formatUsdFromCents,
  paymentKindLabel,
  paymentMethodLabel,
  resolveFolioFallback,
  validateInstallmentAmountUsd,
} from "../lib/folioHelpers";
import type { CaseEnvelope, PaymentKind, SafariCase } from "../types";

export type FolioRailOption = "card" | PaymentSubmissionMethod;

type SafariFolioCardProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  compact?: boolean;
  onRefresh?: () => Promise<void> | void;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
};

const RAIL_OPTIONS: Array<{
  id: FolioRailOption;
  label: string;
  subtitle: string;
}> = [
  { id: "card", label: "Card", subtitle: "Visa, Mastercard, Apple Pay" },
  { id: "mobile_money", label: "Mobile Money", subtitle: "MTN MoMo or Airtel" },
  { id: "bank_transfer", label: "Bank Wire", subtitle: "SWIFT / EFT Transfer" },
  { id: "cash", label: "Cash / Desk", subtitle: "Office or Lodge Settlement" },
];

function RailGlyph({ rail }: { rail: FolioRailOption }): ReactElement {
  if (rail === "mobile_money") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="6" y="2" width="12" height="20" rx="2.5" />
        <path d="M10 18h4" strokeLinecap="round" />
      </svg>
    );
  }
  if (rail === "bank_transfer") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M3 10h18M5 10v8M10 10v8M14 10v8M19 10v8M2 18h20M12 3 2 8h20z" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  if (rail === "cash") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="2" y="6" width="20" height="12" rx="2" />
        <circle cx="12" cy="12" r="3" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <rect x="2" y="5" width="20" height="14" rx="2.5" />
      <path d="M2 10h20" />
    </svg>
  );
}

export function SafariFolioCard({
  safariCase,
  proposalToken,
  compact = false,
  onRefresh,
  onCaseUpdated,
}: SafariFolioCardProps): ReactElement | null {
  const folio = resolveFolioFallback(safariCase);

  const [payOpen, setPayOpen] = useState(false);
  const [amountMode, setAmountMode] = useState<"full" | "custom">("full");
  const [customUsd, setCustomUsd] = useState("");
  const [selectedRail, setSelectedRail] = useState<FolioRailOption>("card");
  const [momoNetwork, setMomoNetwork] = useState<"MTN Mobile Money" | "Airtel Money">("MTN Mobile Money");
  const [momoPhone, setMomoPhone] = useState(safariCase.client.phone ?? "");
  const [reference, setReference] = useState("");
  const [preferredDate, setPreferredDate] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checkoutUrl, setCheckoutUrl] = useState<string | null>(null);
  const [checkoutAmountUsd, setCheckoutAmountUsd] = useState<number | null>(null);
  const [submittedNotice, setSubmittedNotice] = useState<PaymentSubmissionResponse["submission"] | null>(null);

  if (!folio) return null;

  const statusMeta = folioStatusMeta(folio.status);
  const bookingRef = `SAFARI-${safariCase.id.slice(0, 8).toUpperCase()}`;
  const remainingFullUsd = Math.max(1, Math.ceil(folio.balance_due_cents / 100));
  const defaultKind: Extract<PaymentKind, "balance" | "extra_settlement"> =
    folio.status === "balance_due_extras" ? "extra_settlement" : "balance";

  function resolvePayAmountUsd(): { ok: boolean; amountUsd: number | null; err: string | null } {
    if (amountMode === "full") {
      return { ok: true, amountUsd: remainingFullUsd, err: null };
    }
    const v = validateInstallmentAmountUsd(customUsd, folio!.balance_due_cents);
    return { ok: v.valid, amountUsd: v.amountUsd, err: v.error };
  }

  async function handlePrepareCardLink(): Promise<void> {
    const resolved = resolvePayAmountUsd();
    if (!resolved.ok || resolved.amountUsd == null) {
      setError(resolved.err ?? "Enter a valid amount.");
      return;
    }
    setBusy(true);
    setError(null);
    setCheckoutUrl(null);
    try {
      const resp = await getPaymentLink(safariCase.id, proposalToken, {
        kind: defaultKind,
        amountUsd: resolved.amountUsd,
      });
      setCheckoutUrl(resp.checkout_url);
      setCheckoutAmountUsd(resp.amount_usd);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not prepare payment link.";
      setError(msg);
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmitNotice(e: FormEvent, method: PaymentSubmissionMethod): Promise<void> {
    e.preventDefault();
    const resolved = resolvePayAmountUsd();
    if (!resolved.ok || resolved.amountUsd == null) {
      setError(resolved.err ?? "Enter a valid amount.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const providerLabel =
        method === "mobile_money"
          ? momoNetwork
          : method === "bank_transfer"
            ? "Bank Transfer (Wire / EFT)"
            : "Cash at Office / Lodge";
      const resp = await submitPaymentNotice(
        safariCase.id,
        {
          method,
          kind: defaultKind,
          amount_usd: resolved.amountUsd,
          provider_label: providerLabel,
          phone_number: method === "mobile_money" ? momoPhone.trim() || undefined : undefined,
          reference: reference.trim() || bookingRef,
          preferred_date: preferredDate.trim() || undefined,
          notes: notes.trim() || undefined,
        },
        proposalToken,
      );
      setSubmittedNotice(resp.submission);
      onCaseUpdated?.({ case: resp.case });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not send payment notice.";
      setError(msg);
    } finally {
      setBusy(false);
    }
  }

  const ctaLabel =
    folio.status === "balance_due_extras"
      ? "Settle Open Extra Costs"
      : "Pay Remaining Balance";

  return (
    <article
      className={`folio-card${compact ? " is-compact" : ""}`}
      data-component-id="card-safari-folio"
      aria-label="Trip folio and payments"
    >
      <div className="folio-card-head">
        <div>
          <span className="folio-kicker">Verified Ledger · {bookingRef}</span>
          <h3 className="folio-title serif">Trip Folio &amp; Installments</h3>
        </div>
        <div className="folio-head-right">
          <span className={`folio-status-pill tone-${statusMeta.tone}`} data-component-id="badge-folio-status">
            {statusMeta.label}
          </span>
        </div>
      </div>

      <div className="folio-kpi-grid">
        <div className="folio-kpi-tile">
          <span className="folio-kpi-label">Package Total</span>
          <strong className="folio-kpi-value">{formatUsdFromCents(folio.package_total_cents, folio.currency)}</strong>
        </div>
        <div className="folio-kpi-tile">
          <span className="folio-kpi-label">Extra Costs</span>
          <strong className="folio-kpi-value">{formatUsdFromCents(folio.extras_total_cents, folio.currency)}</strong>
        </div>
        <div className="folio-kpi-tile">
          <span className="folio-kpi-label">Paid to Date</span>
          <strong className="folio-kpi-value is-paid">{formatUsdFromCents(folio.paid_total_cents, folio.currency)}</strong>
        </div>
        <div className={`folio-kpi-tile${folio.balance_due_cents > 0 ? " is-due" : " is-clear"}`}>
          <span className="folio-kpi-label">Balance Due</span>
          <strong className="folio-kpi-value" data-component-id="folio-balance-due">
            {formatUsdFromCents(folio.balance_due_cents, folio.currency)}
          </strong>
        </div>
      </div>

      {folio.balance_due_date && folio.balance_due_cents > 0 && (
        <div className="folio-due-banner">
          Recommended final package balance target date: <strong>{folio.balance_due_date}</strong>
        </div>
      )}

      {folio.extra_charges.length > 0 && (
        <div className="folio-section">
          <div className="folio-section-head">
            <span>Extra Costs &amp; Add-Ons</span>
            <span>{folio.extra_charges.length} item{folio.extra_charges.length === 1 ? "" : "s"}</span>
          </div>
          <div className="folio-ledger-list">
            {folio.extra_charges.map((charge) => (
              <div
                key={charge.id}
                className={`folio-ledger-row${charge.status === "voided" ? " is-voided" : ""}`}
                data-component-id={`folio-charge-${charge.id}`}
              >
                <div className="folio-row-main">
                  <div className="folio-row-top">
                    <span className="folio-cat-chip">{extraCategoryLabel(charge.category)}</span>
                    <strong>{charge.title}</strong>
                  </div>
                  {charge.description && <p className="folio-row-desc">{charge.description}</p>}
                  {charge.status === "voided" && charge.void_reason && (
                    <p className="folio-row-desc">Voided: {charge.void_reason}</p>
                  )}
                </div>
                <div className="folio-row-right">
                  <span className="folio-row-amount">{formatUsdFromCents(charge.amount_cents, charge.currency)}</span>
                  <span className={`folio-mini-pill st-${charge.status}`}>{charge.status}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="folio-section">
        <div className="folio-section-head">
          <span>Verified Payments</span>
          <span>{folio.installment_count} installment{folio.installment_count === 1 ? "" : "s"}</span>
        </div>
        {folio.payments.length > 0 ? (
          <div className="folio-ledger-list">
            {folio.payments.map((pay, idx) => (
              <div key={pay.id ?? pay.event_id ?? idx} className="folio-ledger-row">
                <div className="folio-row-main">
                  <div className="folio-row-top">
                    <strong>{paymentKindLabel(pay.kind)}</strong>
                    <span className="folio-cat-chip">{paymentMethodLabel(pay.payment_method, pay.provider)}</span>
                  </div>
                  <p className="folio-row-desc">
                    {pay.paid_at ? pay.paid_at.slice(0, 10) : "Recorded"}
                    {pay.reference ? ` · Ref ${pay.reference}` : ""}
                  </p>
                </div>
                <div className="folio-row-right">
                  <span className="folio-row-amount is-paid">{formatUsdFromCents(pay.amount, pay.currency)}</span>
                  <span className="folio-mini-pill st-settled">{pay.status || "confirmed"}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="folio-empty-note">No verified installments recorded yet.</p>
        )}
      </div>

      <div className="folio-actions-bar">
        <a
          className="folio-doc-link"
          href={folioStatementUrl(safariCase.id, "html", proposalToken)}
          target="_blank"
          rel="noopener noreferrer"
          data-component-id="link-folio-statement-html"
        >
          View Statement
        </a>
        <a
          className="folio-doc-link"
          href={folioStatementUrl(safariCase.id, "pdf", proposalToken)}
          download
          data-component-id="link-folio-statement-pdf"
        >
          Download PDF Receipt
        </a>
        {folio.balance_due_cents > 0 && (
          <button
            type="button"
            className="folio-pay-toggle"
            onClick={() => {
              setPayOpen((prev) => !prev);
              setError(null);
            }}
            data-component-id="btn-folio-toggle-pay"
          >
            {payOpen ? "Hide Payment Options" : ctaLabel}
          </button>
        )}
      </div>

      {folio.balance_due_cents > 0 && payOpen && (
        <div className="folio-pay-drawer" data-component-id="folio-pay-drawer">
          <div className="folio-amount-selector">
            <label className={`folio-amt-opt${amountMode === "full" ? " is-active" : ""}`}>
              <input
                type="radio"
                name={`folio-amt-${safariCase.id}`}
                checked={amountMode === "full"}
                onChange={() => {
                  setAmountMode("full");
                  setError(null);
                }}
              />
              <span>Full Balance (${remainingFullUsd.toLocaleString()} USD)</span>
            </label>
            <label className={`folio-amt-opt${amountMode === "custom" ? " is-active" : ""}`}>
              <input
                type="radio"
                name={`folio-amt-${safariCase.id}`}
                checked={amountMode === "custom"}
                onChange={() => {
                  setAmountMode("custom");
                  setError(null);
                }}
              />
              <span>Custom Installment</span>
            </label>
          </div>

          {amountMode === "custom" && (
            <div className="folio-custom-amt-row">
              <label htmlFor={`custom-usd-${safariCase.id}`}>Installment Amount (USD)</label>
              <input
                id={`custom-usd-${safariCase.id}`}
                type="number"
                min="1"
                max={remainingFullUsd}
                step="1"
                placeholder={`Up to ${remainingFullUsd}`}
                value={customUsd}
                onChange={(e) => setCustomUsd(e.target.value)}
                data-component-id="input-folio-custom-usd"
              />
            </div>
          )}

          <div className="folio-rail-pills" role="radiogroup" aria-label="Payment method">
            {RAIL_OPTIONS.map((rail) => {
              const active = selectedRail === rail.id;
              return (
                <button
                  key={rail.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className={`folio-rail-btn${active ? " is-active" : ""}`}
                  onClick={() => {
                    setSelectedRail(rail.id);
                    setError(null);
                  }}
                  data-component-id={`btn-folio-rail-${rail.id}`}
                >
                  <RailGlyph rail={rail.id} />
                  <span>{rail.label}</span>
                </button>
              );
            })}
          </div>

          {selectedRail === "card" && (
            <div className="folio-rail-body" data-component-id="folio-panel-card">
              <p className="folio-rail-hint">
                Generate a secure online checkout link for your selected installment.
              </p>
              <div className="folio-rail-actions">
                <button
                  type="button"
                  className="folio-submit-btn"
                  disabled={busy}
                  onClick={() => void handlePrepareCardLink()}
                  data-component-id="btn-folio-prepare-card"
                >
                  {busy ? "Preparing..." : "Generate Checkout Link"}
                </button>
                {onRefresh && checkoutUrl && (
                  <button
                    type="button"
                    className="folio-doc-link"
                    onClick={() => void onRefresh()}
                  >
                    Refresh Balance
                  </button>
                )}
              </div>
              {checkoutUrl && (
                <div className="folio-checkout-ready">
                  <span>
                    Checkout ready for <strong>${(checkoutAmountUsd ?? remainingFullUsd).toLocaleString()} USD</strong>:
                  </span>
                  <a
                    href={checkoutUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="folio-checkout-link"
                    data-component-id="link-folio-checkout-url"
                  >
                    Open Card Checkout
                  </a>
                </div>
              )}
            </div>
          )}

          {selectedRail !== "card" && (
            <form
              className="folio-notice-form"
              onSubmit={(e) => void handleSubmitNotice(e, selectedRail)}
              data-component-id={`folio-form-${selectedRail}`}
            >
              {selectedRail === "mobile_money" && (
                <div className="folio-notice-row">
                  <div>
                    <label>Mobile Network</label>
                    <select
                      value={momoNetwork}
                      onChange={(e) => setMomoNetwork(e.target.value as "MTN Mobile Money" | "Airtel Money")}
                    >
                      <option value="MTN Mobile Money">MTN Mobile Money</option>
                      <option value="Airtel Money">Airtel Money</option>
                    </select>
                  </div>
                  <div>
                    <label>Wallet Phone Number</label>
                    <input
                      type="tel"
                      placeholder="+256 772 000 000"
                      value={momoPhone}
                      onChange={(e) => setMomoPhone(e.target.value)}
                    />
                  </div>
                </div>
              )}

              <div className="folio-notice-row">
                <div>
                  <label>{selectedRail === "cash" ? "Preferred Settlement Date" : "Transfer / Transaction Reference"}</label>
                  {selectedRail === "cash" ? (
                    <input
                      type="text"
                      placeholder="e.g. Arrival briefing at lodge"
                      value={preferredDate}
                      onChange={(e) => setPreferredDate(e.target.value)}
                    />
                  ) : (
                    <input
                      type="text"
                      placeholder={`Reference (e.g. ${bookingRef})`}
                      value={reference}
                      onChange={(e) => setReference(e.target.value)}
                    />
                  )}
                </div>
                <div>
                  <label>Notes for Finance Team (optional)</label>
                  <input
                    type="text"
                    placeholder="Sender name or desk location"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                  />
                </div>
              </div>

              <button
                type="submit"
                className="folio-submit-btn"
                disabled={busy}
                data-component-id="btn-folio-submit-notice"
              >
                {busy ? "Sending Notice..." : "Send Payment Notice to Safari Ops"}
              </button>
            </form>
          )}

          {error && (
            <div className="folio-error-msg" role="alert">
              {error}
            </div>
          )}

          {submittedNotice && (
            <div className="folio-notice-success" role="status" data-component-id="banner-folio-notice-sent">
              Payment notice recorded for <strong>${(submittedNotice.amount_usd ?? submittedNotice.deposit_usd).toLocaleString()} USD</strong> ({submittedNotice.provider_label}).
              Your ledger will update as soon as our finance team confirms receipt.
            </div>
          )}
        </div>
      )}
    </article>
  );
}
