/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for Sage2ChipInspector slot derivation & authority resolution.
 */

import { describe, expect, it } from "vitest";
import { deriveSage2AuthorityLabel, deriveSage2Slots } from "../Sage2ChipInspector";
import type { SafariCase, Sage2ExtractionFrame } from "../../types";

const mockCase: SafariCase = {
  id: "case-123",
  session_id: null,
  user_id: "usr-456",
  current_step: "QUALIFYING",
  client: { name: "Amara Patel", email: "amara@example.com", phone: null, country: "UK" },
  preferences: {
    party_size: 4,
    budget_usd: 15000,
    travel_month: "jul",
    interests: ["Gorillas", "Serengeti"],
    duration_days: 9,
  },
  proposals: [],
  latest_proposal: null,
  latest_proposal_url: null,
  escalations: [],
  open_escalations: [],
  escalation_blocked: false,
  payment: null,
  checklist: [],
  trip_brief: null,
  travel_date: "2026-07-15",
  sightings: [],
  wishlist: ["Hot air balloon over Mara", "Tree climbing lions"],
  pending_signals: [],
  step_entered_at: "2026-05-01T10:00:00Z",
  time_in_state_seconds: 3600,
  created_at: "2026-05-01T10:00:00Z",
  updated_at: "2026-05-01T10:00:00Z",
  redacted_for_client: false,
  trip_started_at: null,
};

describe("Sage2ChipInspector", () => {
  it("derives initial slots from SafariCase when no stream extraction is present (Zuri)", () => {
    const slots = deriveSage2Slots(mockCase, null, "zuri");
    expect(slots["Party Size"]).toBe("4 travelers");
    expect(slots["Target Month"]).toBe("JUL");
    expect(slots["Est. Budget"]).toBe("$15,000 USD");
    expect(slots["Duration"]).toBe("9 Days");
    expect(slots["Interests"]).toBe("Gorillas, Serengeti");
    expect(slots["Wishlist Dreams"]).toBe("Hot air balloon over Mara, Tree climbing lions");
  });

  it("prioritizes streamed Sage2 extraction slots over case defaults", () => {
    const liveExtraction: Sage2ExtractionFrame = {
      type: "sage2_extraction",
      persona: "zuri",
      latency_ms: 110,
      slots: {
        "Party Size": "6 travelers",
        "Target Month": "OCTOBER",
        "Lodge Tier": "Ultra Luxury",
      },
      requires_approval: true,
      authority_label: "Custom Operator Review Required",
    };

    const slots = deriveSage2Slots(mockCase, liveExtraction, "zuri");
    expect(slots["Party Size"]).toBe("6 travelers");
    expect(slots["Target Month"]).toBe("OCTOBER");
    expect(slots["Lodge Tier"]).toBe("Ultra Luxury");
    // Should NOT have overwritten with old case data
    expect(slots["Est. Budget"]).toBeUndefined();
  });

  it("derives reflection slots for Zaabu in POST_TRIP", () => {
    const postTripCase: SafariCase = {
      ...mockCase,
      current_step: "POST_TRIP",
      memoir_version: 2,
      sightings: [
        {
          id: "sight-1",
          captured_at: "2026-07-16T15:00:00Z",
          note: "Magnificent silverback family resting near bamboo ridge",
          lat: -1.28,
          lng: 29.68,
          accuracy_m: 5,
          heading_deg: null,
          photo: { has_photo: true, url: null },
          location_source: "client_gps",
          location_discrepancy: false,
          recorded_by: "client",
          synced_at: "2026-07-16T15:00:00Z",
        },
      ],
    };

    const slots = deriveSage2Slots(postTripCase, null, "zaabu");
    expect(slots["Field Sightings"]).toBe("1 Logged");
    expect(slots["Latest Sighting"]).toBe("Magnificent silverback family ");
    expect(slots["Memoir Edition"]).toBe("v2 Published");
  });

  it("resolves authority labels correctly for standard vs escalation", () => {
    expect(deriveSage2AuthorityLabel(null, false, false)).toBe("Direct Outfitter Match: Instant Confirmation");
    expect(deriveSage2AuthorityLabel(null, false, true)).toBe("Bespoke VIP Charter: Specialist Review Required");
    expect(deriveSage2AuthorityLabel(null, true, false)).toBe("Keepsake Story Engine: Instant Sync");

    const customFrame: Sage2ExtractionFrame = {
      type: "sage2_extraction",
      persona: "zuri",
      latency_ms: 120,
      slots: {},
      authority_label: "Private Charter: 15m Turnaround SLA",
    };
    expect(deriveSage2AuthorityLabel(customFrame, false, true)).toBe("Private Charter: 15m Turnaround SLA");
  });
});
