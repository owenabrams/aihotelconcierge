/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it } from "vitest";
import {
  extraCategoryLabel,
  folioStatusMeta,
  formatUsdFromCents,
  paymentKindLabel,
  paymentMethodLabel,
  resolveFolioFallback,
  validateInstallmentAmountUsd,
} from "../folioHelpers";
import type { SafariCase } from "../../types";

function makeBaseCase(overrides: Partial<SafariCase> = {}): SafariCase {
  return {
    id: "case-test-1",
    session_id: null,
    user_id: "user-1",
    current_step: "PRE_DEPARTURE",
    client: { name: "Noah", email: "noah@example.com", phone: null, country: "US" },
    preferences: null,
    proposals: [],
    latest_proposal: {
      version: 1,
      package_id: "ug-bwindi-gorilla-classic-5d",
      price_usd: 10000,
      html_artifact_id: "prop-v1",
      token: "tok",
      created_at: "2026-06-01T10:00:00Z",
    },
    latest_proposal_url: null,
    escalations: [],
    open_escalations: [],
    escalation_blocked: false,
    payment: {
      checkout_session_id: "cs_dep",
      amount: 300000,
      currency: "USD",
      paid_at: "2026-06-02T10:00:00Z",
      event_id: "evt_1",
      kind: "deposit",
    },
    checklist: [],
    trip_brief: null,
    travel_date: "2026-09-01",
    sightings: [],
    trip_started_at: null,
    pending_signals: [],
    step_entered_at: "2026-06-02T10:00:00Z",
    time_in_state_seconds: 10,
    created_at: "2026-06-01T10:00:00Z",
    updated_at: "2026-06-02T10:00:00Z",
    redacted_for_client: true,
    ...overrides,
  };
}

describe("folioHelpers", () => {
  it("formats USD cents cleanly without unnecessary decimals on whole dollars", () => {
    expect(formatUsdFromCents(300000)).toBe("$3,000");
    expect(formatUsdFromCents(48550)).toBe("$485.50");
    expect(formatUsdFromCents(0)).toBe("$0");
  });

  it("maps folio statuses, kinds, categories, and methods with zero emojis", () => {
    const emojiPattern = /\p{Extended_Pictographic}/u;
    const statuses = ["unpaid", "deposit_paid", "partially_paid", "paid_in_full", "balance_due_extras"] as const;
    for (const s of statuses) {
      const meta = folioStatusMeta(s);
      expect(meta.label.length).toBeGreaterThan(2);
      expect(emojiPattern.test(meta.label)).toBe(false);
    }
    expect(paymentKindLabel("deposit")).toBe("30% Deposit");
    expect(paymentKindLabel("balance")).toBe("Balance Installment");
    expect(paymentKindLabel("extra_settlement")).toBe("Extra Costs Settlement");
    expect(extraCategoryLabel("gear_porter")).toBe("Gear & Porters");
    expect(paymentMethodLabel("mobile_money", "manual")).toBe("Mobile Money");
  });

  it("derives deposit_paid, balance_due_extras, and paid_in_full accurately when fallback needed", () => {
    const depCase = makeBaseCase();
    const depFolio = resolveFolioFallback(depCase);
    expect(depFolio?.status).toBe("deposit_paid");
    expect(depFolio?.balance_due_cents).toBe(700000);

    const extrasDueCase = makeBaseCase({
      payments: [
        { checkout_session_id: "cs_1", amount: 300000, currency: "USD", paid_at: "2026-06-01T10:00:00Z", event_id: "e1", kind: "deposit" },
        { checkout_session_id: "cs_2", amount: 700000, currency: "USD", paid_at: "2026-07-01T10:00:00Z", event_id: "e2", kind: "balance" },
      ],
      extra_charges: [
        {
          id: "chg_1",
          category: "gear_porter",
          title: "Emergency High-Altitude Porter",
          amount_cents: 28000,
          currency: "USD",
          incurred_at: "2026-08-01T10:00:00Z",
          stage: "IN_TRIP",
          added_by: "ops@example.com",
          status: "open",
        },
      ],
    });
    const extrasFolio = resolveFolioFallback(extrasDueCase);
    expect(extrasFolio?.status).toBe("balance_due_extras");
    expect(extrasFolio?.balance_due_cents).toBe(28000);

    const settledCase = makeBaseCase({
      payments: [
        { checkout_session_id: "cs_1", amount: 300000, currency: "USD", paid_at: "2026-06-01T10:00:00Z", event_id: "e1", kind: "deposit" },
        { checkout_session_id: "cs_2", amount: 700000, currency: "USD", paid_at: "2026-07-01T10:00:00Z", event_id: "e2", kind: "balance" },
        { checkout_session_id: "cs_3", amount: 28000, currency: "USD", paid_at: "2026-08-02T10:00:00Z", event_id: "e3", kind: "extra_settlement" },
      ],
      extra_charges: extrasDueCase.extra_charges,
    });
    const paidFolio = resolveFolioFallback(settledCase);
    expect(paidFolio?.status).toBe("paid_in_full");
    expect(paidFolio?.balance_due_cents).toBe(0);
  });

  it("validates partial and full installment inputs against remaining balance", () => {
    expect(validateInstallmentAmountUsd("500", 700000)).toEqual({
      valid: true,
      amountUsd: 500,
      error: null,
    });
    expect(validateInstallmentAmountUsd("7001", 700000).valid).toBe(false);
    expect(validateInstallmentAmountUsd("0", 700000).valid).toBe(false);
    expect(validateInstallmentAmountUsd("abc", 700000).valid).toBe(false);
    expect(validateInstallmentAmountUsd("100", 0).valid).toBe(false);
  });
});
