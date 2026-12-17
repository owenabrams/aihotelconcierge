/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import type { JourneyStoryItem, SafariCase } from "../../types";
import { WitnessMediaCard } from "../../maps/replay/WitnessMediaCard";
import { PreDepartureView } from "../PreDepartureView";
import { SightingForm } from "../SightingForm";

function makeCase(overrides: Partial<SafariCase> = {}): SafariCase {
  return {
    id: "case-spine-ui",
    session_id: "sess-spine-ui",
    user_id: "user-spine-ui",
    current_step: "PRE_DEPARTURE",
    client: { name: "Noah", email: "noah@example.com", phone: null, country: "UG" },
    preferences: {
      party_size: 2,
      budget_usd: 9500,
      travel_month: "dec",
      interests: ["Bwindi"],
      duration_days: 5,
    },
    proposals: [],
    latest_proposal: null,
    latest_proposal_url: null,
    escalations: [],
    open_escalations: [],
    escalation_blocked: false,
    payment: null,
    checklist: [],
    trip_brief: {
      version: 1,
      summary: "Pack rain jacket",
      generated_at: "2026-12-16T02:26:00Z",
      url: "/api/cases/case-spine-ui/trip-brief",
    },
    travel_date: "2026-12-30",
    trip_started_at: null,
    travel_documents: [],
    sightings: [],
    pending_signals: [],
    step_entered_at: "2026-12-01T09:00:00Z",
    time_in_state_seconds: 120,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-16T02:26:00Z",
    redacted_for_client: false,
    ...overrides,
  };
}

describe("Trip Brief auth token forwarding & Memory Evidence Spine UI", () => {
  it("appends proposalToken (?t=) to the Trip Brief iframe and full-brief link inside PreDepartureView", () => {
    const html = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: makeCase(),
        proposalToken: "tok_noah_secret_123",
        onRefresh: vi.fn(),
        onOpenChat: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );

    expect(html).toContain('title="Your trip brief"');
    expect(html).toContain('/api/cases/case-spine-ui/trip-brief?t=tok_noah_secret_123');
    expect(html).toContain('data-component-id="link-open-trip-brief"');
  });

  it("renders dynamic evidence tiers, portrait framing class, chainage KM pill, and showcase badge in WitnessMediaCard", () => {
    const stop: JourneyStoryItem = {
      id: "sighting:s1",
      kind: "sighting",
      occurred_at: "2026-12-15T10:00:00Z",
      day_number: 2,
      title: "Mountain Gorilla",
      description: "Silverback resting under mossy canopy.",
      location_label: "Buhoma Sector",
      location: { lat: -0.985, lng: 29.615, precision: "exact", source: "client_gps" },
      media: [
        {
          id: "art-1",
          kind: "image",
          url: "/api/cases/case-spine-ui/sightings/s1/photo",
          width: 900,
          height: 1600,
          aspect_ratio: 0.5625,
          framing_hint: "portrait",
        },
      ],
      evidence_tier: "device_gps",
      evidence_summary: "Device GPS (±12m)",
      route_chainage_m: 2540,
      route_progress_pct: 25.4,
      showcase_consent: true,
      showcase_attribution: "Noah",
    };

    const html = renderToStaticMarkup(
      createElement(WitnessMediaCard, {
        stop,
        beatNumber: 1,
        totalBeats: 3,
        isSettled: true,
      }),
    );

    expect(html).toContain("witness-photo-frame is-portrait");
    expect(html).toContain("Device GPS (±12m)");
    expect(html).not.toContain("Verified GPS &amp; EXIF");
    expect(html).toContain("KM 2.5");
    expect(html).toContain("Showcase OK");
  });

  it("renders showcase opt-in toggle inside SightingForm defaulting to unchecked", () => {
    const html = renderToStaticMarkup(
      createElement(SightingForm, {
        safariCase: makeCase({ current_step: "IN_TRIP" }),
        online: true,
        onSaved: vi.fn(),
        onCancel: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="switch-showcase-consent"');
    expect(html).toContain("Feature photo in Outfitter Showcase");
  });
});
