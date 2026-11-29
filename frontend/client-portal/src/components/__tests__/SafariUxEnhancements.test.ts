/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { CampfireChat } from "../CampfireChat";
import { LiveJourneyCompanionBar } from "../LiveJourneyCompanionBar";
import { Orb } from "../Orb";
import { PackageCompare } from "../PackageCompare";
import { PostTripView } from "../PostTripView";
import { PreDepartureView } from "../PreDepartureView";
import { Sage2ChipInspector } from "../Sage2ChipInspector";
import { WishListPanel } from "../WishListPanel";
import type { SafariCase } from "../../types";

const baseCase: SafariCase = {
  id: "case-ug-1",
  session_id: "sess-1",
  user_id: "user-1",
  current_step: "QUALIFYING",
  client: { name: "Nadia Okello", email: "nadia@example.com", phone: null, country: "UG" },
  preferences: {
    party_size: 2,
    budget_usd: 9500,
    travel_month: "jul",
    interests: ["Mountain gorillas", "Bwindi"],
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
  trip_brief: null,
  travel_date: "2026-07-12",
  sightings: [],
  wishlist: ["Mountain gorillas"],
  latest_matches: [
    {
      package_id: "ug-bwindi-gorilla-classic-5d",
      name: "Bwindi Gorilla Classic",
      tier: "classic",
      duration_days: 5,
      lodges_count: 2,
      parks: ["Bwindi Impenetrable Forest"],
      best_for: "Primate trekking",
      price_usd: 4200,
      country: "Uganda",
      score: 95,
      reasons: ["Matches Uganda Mountain Gorillas"],
    },
  ],
  trip_started_at: null,
  pending_signals: [],
  step_entered_at: "2026-05-01T10:00:00Z",
  time_in_state_seconds: 120,
  created_at: "2026-05-01T10:00:00Z",
  updated_at: "2026-05-01T10:00:00Z",
  redacted_for_client: false,
};

describe("Safari UX enhancements", () => {
  it("keeps Sage2ChipInspector and WishListPanel collapsed by default to preserve chat height", () => {
    const inspectorHtml = renderToStaticMarkup(
      createElement(Sage2ChipInspector, {
        safariCase: baseCase,
        extraction: null,
        persona: "zuri",
      }),
    );
    expect(inspectorHtml).toContain('aria-expanded="false"');
    expect(inspectorHtml).not.toContain('id="sage2-inspector-body"');

    const wishHtml = renderToStaticMarkup(
      createElement(WishListPanel, { items: ["Mountain gorillas"] }),
    );
    expect(wishHtml).toContain('aria-expanded="false"');
    expect(wishHtml).not.toContain('id="wishlist-items"');
  });

  it("renders PackageCompare anchor and disables buttons while streaming", () => {
    const html = renderToStaticMarkup(
      createElement(PackageCompare, {
        matches: baseCase.latest_matches!,
        onPick: vi.fn(),
        disabled: true,
        selectedPackageId: "ug-bwindi-gorilla-classic-5d",
      }),
    );
    expect(html).toContain('id="pkgcompare-section"');
    expect(html).toContain("Zuri is replying");
    expect(html).toContain("Building");
    expect(html).toContain("disabled");
  });

  it("names Zaabu in POST_TRIP Orb aria-label and Zuri in earlier steps", () => {
    const zuriOrb = renderToStaticMarkup(
      createElement(Orb, {
        mode: "idle",
        currentStep: "QUALIFYING",
        unread: false,
        open: false,
        onToggle: vi.fn(),
      }),
    );
    expect(zuriOrb).toContain("Open Zuri, your safari concierge");

    const zaabuOrb = renderToStaticMarkup(
      createElement(Orb, {
        mode: "idle",
        currentStep: "POST_TRIP",
        unread: false,
        open: false,
        onToggle: vi.fn(),
      }),
    );
    expect(zaabuOrb).toContain("Open Zaabu, your campfire companion");
  });

  it("renders semantic button classes in CampfireChat and non-shifted section anchors in PostTripView", () => {
    const postTripCase: SafariCase = {
      ...baseCase,
      current_step: "POST_TRIP",
      booking: {
        package_id: "ug-bwindi-gorilla-classic-5d",
        package_name: "Bwindi Gorilla Classic",
      },
      campfire_prompts: [
        {
          id: "cp-1",
          prompt_text: "What stood out most on the forest trail?",
          delivery_channel: "in_app_chat",
          delivered_at: "2026-07-20T10:00:00Z",
          schedule_kind: "2h",
          created_at: "2026-07-20T10:00:00Z",
        },
      ],
    };

    const cfHtml = renderToStaticMarkup(createElement(CampfireChat, { caseData: postTripCase }));
    expect(cfHtml).toContain("cf-prompt-chip");
    expect(cfHtml).toContain("cf-save-btn");
    // Only the camera attach button uses cf-attach-btn (prompt chip must not).
    expect(cfHtml).not.toContain('class="cf-attach-btn"[^>]*>What stood out');

    const ptHtml = renderToStaticMarkup(
      createElement(PostTripView, {
        case: postTripCase,
        events: [],
        onRefresh: vi.fn(),
      }),
    );
    expect(ptHtml).toContain("Bwindi Gorilla Classic expedition");
    expect(ptHtml).not.toContain("Serengeti and Mara");
    expect(ptHtml).toMatch(/id="journal-timeline"[\s\S]*id="campfire"[\s\S]*CampfireChat|id="campfire"[\s\S]*Gather round the campfire with Zaabu/);
    expect(ptHtml).toMatch(/id="rating"[\s\S]*How was your safari\?/);
    expect(ptHtml).toContain('id="instagram-export"');
  });

  it("includes sharing privacy preview in PreDepartureView and closedby=any on LiveJourneyCompanionBar dialog", () => {
    const preDepCase: SafariCase = {
      ...baseCase,
      current_step: "PRE_DEPARTURE",
      booking: {
        package_id: "ug-bwindi-gorilla-classic-5d",
        package_name: "Bwindi Gorilla Classic",
      },
    };
    const preHtml = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: preDepCase,
        onRefresh: vi.fn(),
        onOpenChat: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );
    expect(preHtml).toContain("Bwindi Gorilla Classic");
    expect(preHtml).toContain("card-predep-sharing-preview");

    const barHtml = renderToStaticMarkup(
      createElement(LiveJourneyCompanionBar, {
        safariCase: { ...preDepCase, current_step: "IN_TRIP" },
        gpsActive: false,
        gpsSampleCount: 0,
        gpsStatusText: "Waiting for GPS",
        onUpdateSharing: vi.fn(),
        onOpen3DMap: vi.fn(),
        onFocusSightingForm: vi.fn(),
      }),
    );
    expect(barHtml).toContain('closedby="any"');
    expect(barHtml).toContain("Waiting for GPS");
  });
});
