/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * KPI strip — Airbnb Minimalist + Aura Design Language (.agents/AGENTS.md).
 * Five metric cards, each styled per one of the three signature variants,
 * assigned by *semantic* meaning rather than position:
 *   - Neutral slate  -- plain counts with no risk/health connotation
 *     (active cases, total cases, median time).
 *   - Rausch Red     -- risk/attention-needed (open escalations > 0).
 *   - Emerald green  -- healthy/on-track status (deposits collected, and
 *     escalations when the count is exactly 0 — "protected" reads as a
 *     status, not a count).
 */

import type { ReactNode } from "react";

import type { CasePayload, ConversionMetrics } from "../types";
import { formatDuration } from "../utils";

interface KpiStripProps {
  cases: CasePayload[];
  metrics: ConversionMetrics | null;
}

type KpiVariant = "neutral" | "alert" | "status";

interface KpiCardProps {
  componentId: string;
  variant: KpiVariant;
  label: string;
  icon: string;
  value: ReactNode;
  subtitle: ReactNode;
  /** Emerald "status" cards show a pulsing dot + short status word instead
   *  of a raw number (Variant 3 of the spec). */
  statusMode?: boolean;
}

function KpiCard({ componentId, variant, label, icon, value, subtitle, statusMode }: KpiCardProps) {
  const variantClass = variant === "alert" ? " kpi--alert" : variant === "status" ? " kpi--status" : "";
  return (
    <div className={`kpi${variantClass}`} data-component-id={componentId}>
      <div className="kpi-top">
        <span className="label">{label}</span>
        <span className="kpi-badge" aria-hidden="true">
          {icon}
        </span>
      </div>
      {statusMode ? (
        <div className="kpi-status-row">
          <span className="kpi-status-dot" aria-hidden="true" />
          <span className="value">{value}</span>
        </div>
      ) : (
        <div className="value">{value}</div>
      )}
      <div className="delta">{subtitle}</div>
    </div>
  );
}

export function KpiStrip({ cases, metrics }: KpiStripProps) {
  const activeCases = cases.length;
  const openEscalations = cases.filter((c) => c.escalation_blocked).length;
  const oldestEscalationWaitSeconds = Math.max(
    0,
    ...cases
      .flatMap((c) => c.open_escalations)
      .map((e) => (Date.now() - new Date(e.created_at).getTime()) / 1000),
    0,
  );
  const depositPaidCases = cases.filter((c) => c.current_step === "DEPOSIT_PAID");
  const depositTotalUsd = depositPaidCases.reduce((sum, c) => sum + (c.payment?.amount ?? 0) / 100, 0);
  const proposalSentMedian = metrics?.median_time_in_state_seconds["PROPOSAL_SENT"];

  return (
    <section className="kpis" aria-label="Pipeline key metrics">
      <KpiCard
        componentId="kpi-active-cases"
        variant="neutral"
        label="Active cases"
        icon="☷"
        value={activeCases}
        subtitle="across all active states"
      />
      <KpiCard
        componentId="kpi-total-cases"
        variant="neutral"
        label="Total cases (all-time)"
        icon="≡"
        value={metrics?.total_cases ?? "—"}
        subtitle="from /api/metrics/conversion"
      />
      {openEscalations > 0 ? (
        <KpiCard
          componentId="kpi-escalations"
          variant="alert"
          label="Escalations open"
          icon="⊘"
          value={openEscalations}
          subtitle={
            <>
              oldest waiting <strong>{formatDuration(oldestEscalationWaitSeconds)}</strong>
            </>
          }
        />
      ) : (
        <KpiCard
          componentId="kpi-escalations"
          variant="status"
          statusMode
          label="Escalations open"
          icon="✓"
          value="CLEAR"
          subtitle="none open"
        />
      )}
      <KpiCard
        componentId="kpi-deposits"
        variant="status"
        label="Deposits collected"
        icon="$"
        value={`$${depositTotalUsd.toLocaleString()}`}
        subtitle={`${depositPaidCases.length} deposit(s) paid`}
      />
      <KpiCard
        componentId="kpi-median-proposal-sent"
        variant="neutral"
        label="Median time in Proposal sent"
        icon="⏱"
        value={proposalSentMedian !== undefined ? formatDuration(proposalSentMedian) : "—"}
        subtitle="SLA: escalate over 48h"
      />
    </section>
  );
}
