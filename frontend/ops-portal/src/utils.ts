/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import type { JourneyStep } from "./types";

export const STEP_LABELS: Record<JourneyStep, string> = {
  INQUIRY_RECEIVED: "Inquiry received",
  QUALIFYING: "Qualifying",
  PROPOSAL_SENT: "Proposal sent",
  NEGOTIATING: "Negotiating",
  DEPOSIT_PAID: "Deposit paid",
  PRE_DEPARTURE: "Pre-departure",
  IN_TRIP: "In trip",
  POST_TRIP: "Post-trip",
};

// Airbnb DLS: step differentiation is carried by muted uppercase labels, not
// saturated state colours. STEP_COLOR now resolves to Airbnb gray variants
// (#222222 / #484848 / #6A6A6A / #717171 / #B0B0B0) so downstream consumers
// (metrics bars, case-detail state pills) render muted instead of coloured.
export const STEP_COLOR: Record<JourneyStep, string> = {
  INQUIRY_RECEIVED: "#B0B0B0",
  QUALIFYING: "#717171",
  PROPOSAL_SENT: "#6A6A6A",
  NEGOTIATING: "#484848",
  DEPOSIT_PAID: "#717171",
  PRE_DEPARTURE: "#6A6A6A",
  IN_TRIP: "#222222",
  POST_TRIP: "#484848",
};

export const STEP_BG: Record<JourneyStep, string> = {
  INQUIRY_RECEIVED: "var(--state-inquiry-bg)",
  QUALIFYING: "var(--state-qualify-bg)",
  PROPOSAL_SENT: "var(--state-proposal-bg)",
  NEGOTIATING: "var(--state-negot-bg)",
  DEPOSIT_PAID: "var(--state-deposit-bg)",
  PRE_DEPARTURE: "var(--state-predep-bg)",
  IN_TRIP: "var(--state-intrip-bg)",
  POST_TRIP: "var(--state-posttrip-bg)",
};

// SLA per plan §2.13: highlight time-in-state > 48h in PROPOSAL_SENT.
export const SLA_SECONDS_BY_STEP: Partial<Record<JourneyStep, number>> = {
  PROPOSAL_SENT: 48 * 3600,
};

export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m`;
  return `${seconds}s`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

export function isOverdue(step: JourneyStep, timeInStateSeconds: number): boolean {
  const sla = SLA_SECONDS_BY_STEP[step];
  return sla !== undefined && timeInStateSeconds > sla;
}

export function clientDisplayName(client: { name: string | null; email: string | null }): string {
  return client.name || client.email || "Unnamed client";
}

// Days from now to `travel_date` (ISO date), per the mockup's "✈ 43d" pill.
// Returns null when unset — callers must hide the pill rather than show a
// fabricated value.
export function daysToDeparture(travelDate: string | null): number | null {
  if (!travelDate) return null;
  const target = new Date(`${travelDate}T00:00:00Z`);
  if (Number.isNaN(target.getTime())) return null;
  const now = new Date();
  const startOfToday = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  const diffMs = target.getTime() - startOfToday.getTime();
  return Math.round(diffMs / 86_400_000);
}

// (done, total) from `case.checklist`, mirroring `app/checklist.py::checklist_progress`.
export function checklistProgress(
  checklist: Array<{ status: "pending" | "done" }>,
): { done: number; total: number } {
  const done = checklist.filter((item) => item.status === "done").length;
  return { done, total: checklist.length };
}

// Days elapsed since `travel_date` while IN_TRIP (0 on the departure day),
// else null — mirrors the `trip_day` derivation in the internal status route
// (`app/fast_api_app.py`: `(_utcnow().date() - travel_date).days`).
export function tripDay(travelDate: string | null, currentStep: JourneyStep): number | null {
  if (currentStep !== "IN_TRIP" || !travelDate) return null;
  const start = new Date(`${travelDate}T00:00:00Z`);
  if (Number.isNaN(start.getTime())) return null;
  const now = new Date();
  const startOfToday = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  return Math.floor((startOfToday.getTime() - start.getTime()) / 86_400_000);
}

// ISO timestamp of the latest sighting by `captured_at`, or null when there
// are none — mirrors `app/fast_api_app.py::_last_sighting_at`. ISO strings
// compare lexicographically in chronological order.
export function lastSightingAt(sightings: Array<{ captured_at: string }>): string | null {
  if (sightings.length === 0) return null;
  let max = sightings[0].captured_at;
  for (const s of sightings) if (s.captured_at > max) max = s.captured_at;
  return max;
}
