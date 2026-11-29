/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure helpers for formatting, validating, and summarizing the Safari
 * multi-installment & extra-costs folio ledger.
 */

import type {
  ExtraChargeCategory,
  PaymentKind,
  SafariCase,
  SafariFolioStatus,
  SafariFolioSummary,
} from "../types";

export function formatUsdFromCents(cents: number, _currency = "USD"): string {
  const safe = Number.isFinite(cents) ? cents : 0;
  const dollars = safe / 100;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: Number.isInteger(dollars) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(dollars);
}

export function folioStatusMeta(status: SafariFolioStatus): {
  label: string;
  tone: "ok" | "warn" | "info" | "muted";
} {
  switch (status) {
    case "paid_in_full":
      return { label: "Paid in Full", tone: "ok" };
    case "balance_due_extras":
      return { label: "Extra Costs Due", tone: "warn" };
    case "partially_paid":
      return { label: "Partially Paid", tone: "info" };
    case "deposit_paid":
      return { label: "Deposit Paid", tone: "info" };
    default:
      return { label: "Awaiting Deposit", tone: "muted" };
  }
}

export function paymentKindLabel(kind?: PaymentKind | string): string {
  switch (kind) {
    case "balance":
      return "Balance Installment";
    case "extra_settlement":
      return "Extra Costs Settlement";
    case "refund":
      return "Refund / Credit";
    default:
      return "30% Deposit";
  }
}

export function extraCategoryLabel(category: ExtraChargeCategory | string): string {
  switch (category) {
    case "upgrade":
      return "Upgrade";
    case "permit":
      return "Permit";
    case "activity":
      return "Excursion";
    case "lodge_incidentals":
      return "Lodge Desk";
    case "transport":
      return "Transport";
    case "gear_porter":
      return "Gear & Porters";
    default:
      return "Add-On";
  }
}

export function paymentMethodLabel(method?: string | null, provider?: string | null): string {
  if (method === "bank_transfer") return "Bank Transfer";
  if (method === "mobile_money") return "Mobile Money";
  if (method === "cash") return "Cash / Desk";
  if (method === "other") return "Verified Transfer";
  if (provider === "stripe") return "Card / Stripe";
  if (provider === "manual") return "Ops Verified";
  return "Card";
}

export function resolveFolioFallback(safariCase: SafariCase): SafariFolioSummary | null {
  if (safariCase.folio) return safariCase.folio;

  const pkgPriceUsd =
    safariCase.booking?.price_usd ?? safariCase.latest_proposal?.price_usd ?? 0;
  if (!pkgPriceUsd && !safariCase.payment && !(safariCase.payments?.length ?? 0)) {
    return null;
  }

  const payments =
    safariCase.payments && safariCase.payments.length > 0
      ? safariCase.payments
      : safariCase.payment
        ? [safariCase.payment]
        : [];
  const extraCharges = safariCase.extra_charges ?? [];

  const packageTotalCents = Math.round(pkgPriceUsd * 100);
  const depositExpectedCents = Math.round(pkgPriceUsd * 0.3) * 100;
  const nonVoided = extraCharges.filter((c) => c.status !== "voided");
  const extrasTotalCents = nonVoided.reduce((sum, c) => sum + c.amount_cents, 0);
  const extrasOpenCents = nonVoided
    .filter((c) => c.status === "open")
    .reduce((sum, c) => sum + c.amount_cents, 0);
  const extrasSettledCents = nonVoided
    .filter((c) => c.status === "settled")
    .reduce((sum, c) => sum + c.amount_cents, 0);
  const grandTotalCents = packageTotalCents + extrasTotalCents;

  const paidTotalCents = Math.max(
    0,
    payments.reduce((sum, p) => {
      if (p.status === "failed") return sum;
      return p.kind === "refund" ? sum - p.amount : sum + p.amount;
    }, 0),
  );
  const balanceDueCents = Math.max(0, grandTotalCents - paidTotalCents);
  const overpaidCreditCents = Math.max(0, paidTotalCents - grandTotalCents);
  const positiveCount = payments.filter(
    (p) => p.status !== "failed" && p.kind !== "refund",
  ).length;

  let status: SafariFolioStatus = "unpaid";
  if (grandTotalCents > 0 && paidTotalCents > 0) {
    if (balanceDueCents === 0) {
      status = "paid_in_full";
    } else if (paidTotalCents >= packageTotalCents && extrasOpenCents > 0) {
      status = "balance_due_extras";
    } else if (positiveCount === 1 && (payments[0]?.kind ?? "deposit") === "deposit") {
      status = "deposit_paid";
    } else {
      status = "partially_paid";
    }
  }

  return {
    currency: "USD",
    package_total_cents: packageTotalCents,
    deposit_expected_cents: depositExpectedCents,
    extras_total_cents: extrasTotalCents,
    extras_open_cents: extrasOpenCents,
    extras_settled_cents: extrasSettledCents,
    grand_total_cents: grandTotalCents,
    paid_total_cents: paidTotalCents,
    balance_due_cents: balanceDueCents,
    overpaid_credit_cents: overpaidCreditCents,
    balance_due_date: null,
    status,
    installment_count: positiveCount,
    payments,
    extra_charges: extraCharges,
  };
}

export function validateInstallmentAmountUsd(
  input: string,
  balanceDueCents: number,
): { valid: boolean; amountUsd: number | null; error: string | null } {
  const maxUsd = Math.max(0, Math.ceil(balanceDueCents / 100));
  if (maxUsd <= 0) {
    return { valid: false, amountUsd: null, error: "This folio has no remaining balance." };
  }
  const trimmed = input.trim();
  if (!trimmed) {
    return { valid: false, amountUsd: null, error: "Enter an installment amount in USD." };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return { valid: false, amountUsd: null, error: "Installment amount must be greater than $0." };
  }
  const rounded = Math.round(parsed);
  if (rounded < 1) {
    return { valid: false, amountUsd: null, error: "Minimum online installment is $1 USD." };
  }
  if (rounded > maxUsd) {
    return {
      valid: false,
      amountUsd: null,
      error: `Amount exceeds remaining balance ($${maxUsd.toLocaleString()} USD).`,
    };
  }
  return { valid: true, amountUsd: rounded, error: null };
}
