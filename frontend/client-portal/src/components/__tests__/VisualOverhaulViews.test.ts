/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { ChatDrawer } from "../ChatDrawer";
import { PostTripView } from "../PostTripView";
import { SafariModeView } from "../SafariModeView";
import { SafariPassCard } from "../SafariPassCard";
import { SofiaPortraitHero } from "../SofiaPortraitHero";
import type { SafariCase } from "../../types";

const baseCase: SafariCase = {
  id: "case-ug-visual-1",
  session_id: "sess-vis-1",
  user_id: "user-vis-1",
  current_step: "PROPOSAL_SENT",
  client: {
    name: "Amina K.",
    email: "amina@example.com",
    phone: null,
    country: "UG",
    avatar_artifact_id: "avatar-123",
    avatar_url: "/api/cases/case-ug-visual-1/avatar?v=avatar-123",
  },
  preferences: {
    party_size: 2,
    budget_usd: 11000,
    travel_month: "jul",
    interests: ["Mountain gorillas", "Bwindi"],
    duration_days: 5,
  },
  proposals: [
    {
      version: 1,
      package_id: "ug-bwindi-gorilla-classic-5d",
      price_usd: 13440,
      html_artifact_id: "prop-1",
      token: "tok-prop-1",
      created_at: "2026-06-01T10:00:00Z",
      assigned_specialist: "Sarah M.",
      booking_snapshot: {
        package_name: "Bwindi Gorilla Trek Classic",
        duration_days: 5,
      },
    },
  ],
  latest_proposal: {
    version: 1,
    package_id: "ug-bwindi-gorilla-classic-5d",
    price_usd: 13440,
    html_artifact_id: "prop-1",
    token: "tok-prop-1",
    created_at: "2026-06-01T10:00:00Z",
    assigned_specialist: "Sarah M.",
    booking_snapshot: {
      package_name: "Bwindi Gorilla Trek Classic",
      duration_days: 5,
    },
  },
  latest_proposal_url: "/api/proposals/case-ug-visual-1/1?t=tok-prop-1",
  escalations: [],
  open_escalations: [],
  escalation_blocked: false,
  payment: null,
  checklist: [],
  trip_brief: null,
  travel_date: "2026-07-12",
  sightings: [],
  wishlist: ["Mountain gorilla permit"],
  travel_documents: [
    {
      id: "doc-1",
      doc_type: "permit",
      title: "UWA Bwindi Permit",
      filename: "permit.jpg",
      content_type: "image/jpeg",
      size_bytes: 2048,
      artifact_id: "doc-art-1",
      uploaded_at: "2026-06-02T10:00:00Z",
      url: "/api/cases/case-ug-visual-1/documents/doc-1",
    },
  ],
  latest_matches: [
    {
      package_id: "ug-bwindi-gorilla-classic-5d",
      name: "Bwindi Gorilla Trek Classic",
      tier: "classic",
      duration_days: 5,
      lodges_count: 2,
      parks: ["Bwindi Impenetrable Park"],
      best_for: "Primate trekking",
      price_usd: 6720,
      country: "Uganda",
      score: 96,
      reasons: ["Uganda Bwindi matches your request"],
    },
  ],
  trip_started_at: null,
  pending_signals: [],
  step_entered_at: "2026-06-01T10:00:00Z",
  time_in_state_seconds: 120,
  created_at: "2026-06-01T10:00:00Z",
  updated_at: "2026-06-01T10:00:00Z",
  redacted_for_client: false,
};

describe("Visual Overhaul (Masai Mara / Bali / Sofia Lane / Permits)", () => {
  it("moves video call button to a minimalist header icon in ChatDrawer next to 'Online · replies in seconds'", () => {
    const html = renderToStaticMarkup(
      createElement(ChatDrawer, {
        open: true,
        onClose: vi.fn(),
        safariCase: baseCase,
        mode: "idle",
        contextLabel: "Viewing: Proposal",
        messages: [],
        matchHint: null,
        lastError: null,
        streaming: false,
        input: "",
        onInputChange: vi.fn(),
        onSend: vi.fn(),
        onSendText: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="btn-request-video-call"');
    expect(html).toContain("vc-head-icon-btn");
    expect(html).toContain("Online · replies in seconds");
    expect(html).not.toContain("vc-request-btn");
    expect(html).not.toContain(">Request a video call<");
    expect(html).toMatch(/Online · replies in seconds[\s\S]*vc-head-icon-btn/);
  });

  it("renders SafariModeView with Zuri Orb in Support slot, Sofia Lane portrait header, and Permits Safari Pass", () => {
    const html = renderToStaticMarkup(
      createElement(SafariModeView, {
        safariCase: baseCase,
        proposalToken: "tok-prop-1",
        orbMode: "idle",
        unread: false,
        onOpenChat: vi.fn(),
        onSendChatText: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenGlobe: vi.fn(),
        onExitSafariMode: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="view-safari-mode"');
    expect(html).toContain('data-component-id="sofia-portrait-hero-compact"');
    expect(html).toContain('data-component-id="btn-upload-explorer-photo"');
    expect(html).toContain('data-component-id="btn-safari-mode-orb"');
    expect(html).toContain('data-component-id="btn-safari-mode-orb-mobile"');
    expect(html).toContain('data-component-id="card-safari-pass"');
    expect(html).toContain("UWA Bwindi Permit");
    expect(html).toContain('data-component-id="btn-open-document-upload"');
    expect(html).toContain('data-component-id="card-sm-weather"');
    expect(html).toContain('data-component-id="btn-safari-mode-explore-map"');
  });

  it("renders PostTripView in Sofia Lane editorial style with Zaabu studio bar and Memoir anchors", () => {
    const postTripCase: SafariCase = {
      ...baseCase,
      current_step: "POST_TRIP",
      booking: {
        package_id: "ug-bwindi-gorilla-classic-5d",
        package_name: "Bwindi Gorilla Trek Classic",
        duration_days: 5,
      },
      memoir_artifact_id: "memoir-v1",
      memoir_version: 1,
    };

    const html = renderToStaticMarkup(
      createElement(PostTripView, {
        case: postTripCase,
        proposalToken: "tok-prop-1",
        events: [],
        onRefresh: vi.fn(),
        onOpenGlobe: vi.fn(),
        onOpenChat: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="sofia-posttrip-stage"');
    expect(html).toContain('data-component-id="sofia-portrait-hero-editorial"');
    expect(html).toContain('data-component-id="card-sofia-diaries"');
    expect(html).toContain('data-component-id="btn-posttrip-open-pass"');
    expect(html).toContain('data-component-id="bar-sofia-zaabu-studio"');
    expect(html).toContain("Welcome home, Amina K.");
    expect(html).toContain('id="journal-timeline"');
    expect(html).toContain('id="campfire"');
    expect(html).toContain('id="rating"');
    expect(html).toContain('id="instagram-export"');
    expect(html).not.toContain("Serengeti and Mara");
  });

  it("renders SofiaPortraitHero mask and SafariPassCard upload prompt even when fields are empty", () => {
    const bareCase: SafariCase = {
      ...baseCase,
      client: { name: "Nadia", email: "nadia@example.com", phone: null, country: null, avatar_url: null },
      travel_documents: [],
    };
    const portraitHtml = renderToStaticMarkup(
      createElement(SofiaPortraitHero, { safariCase: bareCase, variant: "editorial" }),
    );
    expect(portraitHtml).toContain("maskContentUnits=\"objectBoundingBox\"");
    expect(portraitHtml).toContain("Add photo");

    const passHtml = renderToStaticMarkup(
      createElement(SafariPassCard, { safariCase: bareCase }),
    );
    expect(passHtml).toContain("Upload permit or visa");
    expect(passHtml).toContain('closedby="any"');
  });
});
