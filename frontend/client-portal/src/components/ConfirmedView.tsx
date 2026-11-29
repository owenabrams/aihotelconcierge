/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * DEPOSIT_PAID confirmation view: renders only when `case.current_step ===
 * "DEPOSIT_PAID"`, sourced strictly from `case.payment` (the verified
 * PaymentRecord set only by the Stripe/sandbox webhook path).
 */

import type { ReactElement } from "react";

import type { SafariCase } from "../types";

type ConfirmedViewProps = {
  safariCase: SafariCase;
};

function formatDate(ts: string): string {
  try {
    return new Date(ts).toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return ts;
  }
}

export function ConfirmedView({ safariCase }: ConfirmedViewProps): ReactElement {
  const payment = safariCase.payment;
  const latestProposal = safariCase.latest_proposal;
  const total = latestProposal?.price_usd ?? null;
  const deposit = payment ? payment.amount / 100 : null;
  const balance = total != null && deposit != null ? Math.max(0, total - deposit) : null;

  return (
    <div className="phone confirmedpage">
      <header className="herocelebrate">
        <div className="sealwrap" aria-hidden="true">
          <svg width="38" height="38" viewBox="0 0 24 24" fill="none">
            <path d="m5 12.5 4.5 4.5L19 7.5" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
        <h1 className="serif">Your safari is locked in!</h1>
        <p className="sub">
          Deposit received and confirmed by our payment partner
          {safariCase.client.name ? `, ${safariCase.client.name}` : ""}.
        </p>
        <div className="refcard">
          <div className="l">Booking reference</div>
          <div className="r" data-component-id="text-booking-reference">
            {safariCase.id.slice(0, 8).toUpperCase()}
          </div>
        </div>
        {payment && <div className="lockrow">Confirmed {formatDate(payment.paid_at)}</div>}
      </header>

      <section>
        <h2 className="sec serif">Payment record</h2>
        <div className="record" aria-label="Payment record">
          <div className="rrow">
            <span className="k">Deposit paid</span>
            <span className="v paid">{deposit != null ? `$${deposit.toFixed(2)} \u2713` : "\u2713"}</span>
          </div>
          {balance != null && (
            <div className="rrow">
              <span className="k">Balance remaining</span>
              <span className="v">${balance.toFixed(2)}</span>
            </div>
          )}
          {total != null && (
            <div className="rrow">
              <span className="k">Trip total</span>
              <span className="v">${total.toFixed(2)}</span>
            </div>
          )}
        </div>
      </section>

      <section>
        <h2 className="sec serif">What happens next</h2>
        <div className="steps" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div className="stepcard">
            <div>
              <div className="t">Confirmation pack — on its way</div>
              <p>Full itinerary and invoices will arrive in your inbox shortly.</p>
            </div>
          </div>
          <div className="stepcard">
            <div>
              <div className="t">We're one message away</div>
              <p>Reply any time in your chat if you have questions before departure.</p>
            </div>
          </div>
          <div className="stepcard teaser">
            <div>
              <div className="t">
                Pre-departure checklist
              </div>
              <p>Passports, visas, vaccinations and packing lists — opening here as your trip approaches.</p>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
