/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { canStartSafariTrip } from "../../lib/tripReadiness";
import type { SafariCase } from "../../types";
import { ChatDrawer } from "../ChatDrawer";
import { PreDepartureView } from "../PreDepartureView";
import { SafariModeView } from "../SafariModeView";

function makePreDepartureCase(overrides: Partial<SafariCase> = {}): SafariCase {
  return {
    id: "case-predep-start",
    session_id: "sess-predep-start",
    user_id: "user-predep-start",
    current_step: "PRE_DEPARTURE",
    client: { name: "Noah", email: "noah@example.com", phone: null, country: "UG" },
    preferences: {
      party_size: 2,
      budget_usd: 9500,
      travel_month: "dec",
      interests: ["Bwindi", "Queen Elizabeth"],
      duration_days: 5,
    },
    proposals: [],
    latest_proposal: null,
    latest_proposal_url: null,
    escalations: [],
    open_escalations: [],
    escalation_blocked: false,
    payment: null,
    checklist: [
      { key: "passport", label: "Valid Passport", status: "done", required: true, note: null, updated_at: null, updated_by: "client" },
      { key: "emergency", label: "Emergency Contact", status: "done", required: true, note: null, updated_at: null, updated_by: "client" },
    ],
    trip_brief: null,
    travel_date: "2020-01-15",
    trip_started_at: null,
    travel_documents: [],
    sightings: [],
    pending_signals: ["travel_date_reached"],
    step_entered_at: "2026-12-01T09:00:00Z",
    time_in_state_seconds: 120,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-09T08:00:00Z",
    redacted_for_client: false,
    booking: {
      package_id: "ug-gorilla-5d",
      package_name: "Bwindi Gorilla & Plains",
      duration_days: 5,
      price_usd: 9500,
    },
    ...overrides,
  };
}

describe("Start my trip readiness & cross-surface discovery", () => {
  it("enables canStartSafariTrip only when PRE_DEPARTURE has travel_date_reached or travel_date <= today", () => {
    expect(canStartSafariTrip(makePreDepartureCase())).toBe(true);
    expect(
      canStartSafariTrip(
        makePreDepartureCase({
          pending_signals: [],
          travel_date: "2020-01-01",
        }),
      ),
    ).toBe(true);
    expect(
      canStartSafariTrip(
        makePreDepartureCase({
          pending_signals: [],
          travel_date: "2099-12-31",
        }),
      ),
    ).toBe(false);
    expect(
      canStartSafariTrip(
        makePreDepartureCase({
          current_step: "IN_TRIP",
        }),
      ),
    ).toBe(false);
  });

  it("renders Start my trip in both the top celebrate banner and bottom CTA inside PreDepartureView", () => {
    const html = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: makePreDepartureCase(),
        onRefresh: vi.fn(),
        onOpenChat: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="btn-predep-banner-start-trip"');
    expect(html).toContain('data-component-id="btn-start-my-trip"');
    expect(html).toContain("Start my trip");
  });

  it("omits Start my trip buttons inside PreDepartureView when the travel date is still in the future", () => {
    const html = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: makePreDepartureCase({ pending_signals: [], travel_date: "2099-12-31" }),
        onRefresh: vi.fn(),
        onOpenChat: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );

    expect(html).not.toContain('data-component-id="btn-predep-banner-start-trip"');
    expect(html).not.toContain('data-component-id="btn-start-my-trip"');
  });

  it("surfaces Start my trip inside SafariModeView when ready without exiting Safari Mode", () => {
    const html = renderToStaticMarkup(
      createElement(SafariModeView, {
        safariCase: makePreDepartureCase(),
        orbMode: "idle",
        unread: false,
        onOpenChat: vi.fn(),
        onSendChatText: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenGlobe: vi.fn(),
        onExitSafariMode: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="btn-sm-start-trip"');
    expect(html).toContain('data-component-id="btn-sm-req-start-trip"');
    expect(html).toContain("Start my trip");
  });

  it("exposes Start my trip in ChatDrawer stage CTA on travel day and 3D Safari Globe before travel day", () => {
    const readyDrawerHtml = renderToStaticMarkup(
      createElement(ChatDrawer, {
        open: true,
        onClose: vi.fn(),
        safariCase: makePreDepartureCase(),
        mode: "idle",
        contextLabel: "Pre-Departure Prep",
        messages: [],
        matchHint: null,
        lastError: null,
        streaming: false,
        input: "",
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        onSendText: vi.fn(),
        onNavigateAction: vi.fn(),
      }),
    );

    expect(readyDrawerHtml).toContain('data-component-id="btn-drawer-stage-start_trip"');
    expect(readyDrawerHtml).toContain("Stage 6 of 8 · Travel Day Reached");
    expect(readyDrawerHtml).toContain("Start my trip");

    const futureDrawerHtml = renderToStaticMarkup(
      createElement(ChatDrawer, {
        open: true,
        onClose: vi.fn(),
        safariCase: makePreDepartureCase({ pending_signals: [], travel_date: "2099-12-31" }),
        mode: "idle",
        contextLabel: "Pre-Departure Prep",
        messages: [],
        matchHint: null,
        lastError: null,
        streaming: false,
        input: "",
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        onSendText: vi.fn(),
        onNavigateAction: vi.fn(),
      }),
    );

    expect(futureDrawerHtml).toContain('data-component-id="btn-drawer-stage-map"');
    expect(futureDrawerHtml).not.toContain('data-component-id="btn-drawer-stage-start_trip"');
  });
});
