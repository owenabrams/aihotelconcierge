/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { ChatDrawer } from "../ChatDrawer";
import { PaymentPanel } from "../PaymentPanel";
import { PreDepartureView } from "../PreDepartureView";
import { ProposalView } from "../ProposalView";
import { SafariModeView } from "../SafariModeView";
import { StartView } from "../StartView";
import { StartWithZuriSheet } from "../../landing/StartWithZuriSheet";
import type { SafariCase } from "../../types";

const sampleCase: SafariCase = {
  id: "case-ug-proposal-1",
  session_id: "sess-1",
  user_id: "user-1",
  current_step: "PROPOSAL_SENT",
  client: {
    name: "Amina K.",
    email: "amina@example.com",
    phone: "+256 772 111 222",
    country: "UG",
  },
  preferences: {
    party_size: 2,
    budget_usd: 9000,
    travel_month: "jul",
    interests: ["Mountain gorillas"],
    duration_days: 5,
  },
  proposals: [
    {
      version: 1,
      package_id: "ug-bwindi-gorilla-classic-5d",
      price_usd: 4200,
      html_artifact_id: "proposal-v1",
      token: "tok-1",
      created_at: "2026-07-01T10:00:00Z",
      hero_image_url: "/client/landing/rwenzori-boardwalk-800.webp",
      booking_snapshot: {
        package_name: "Bwindi Gorilla Classic",
        duration_days: 5,
      },
    },
  ],
  latest_proposal: {
    version: 1,
    package_id: "ug-bwindi-gorilla-classic-5d",
    price_usd: 4200,
    html_artifact_id: "proposal-v1",
    token: "tok-1",
    created_at: "2026-07-01T10:00:00Z",
    hero_image_url: "/client/landing/rwenzori-boardwalk-800.webp",
    booking_snapshot: {
      package_name: "Bwindi Gorilla Classic",
      duration_days: 5,
    },
  },
  latest_proposal_url: "/api/proposals/case-ug-proposal-1/1?t=tok-1",
  escalations: [],
  open_escalations: [],
  escalation_blocked: false,
  payment: null,
  checklist: [],
  trip_brief: null,
  travel_date: "2026-07-20",
  sightings: [],
  wishlist: ["Gorilla permits"],
  latest_matches: [
    {
      package_id: "ug-bwindi-gorilla-classic-5d",
      name: "Bwindi Gorilla Classic",
      tier: "classic",
      duration_days: 5,
      lodges_count: 2,
      parks: ["Bwindi Impenetrable"],
      best_for: "Primate trekking",
      price_usd: 4200,
      country: "Uganda",
      score: 96,
      reasons: ["Matches Mountain gorillas"],
    },
    {
      package_id: "ke-masai-mara-luxury-4d",
      name: "Masai Mara Big Cats",
      tier: "luxury",
      duration_days: 4,
      lodges_count: 1,
      parks: ["Masai Mara"],
      best_for: "Big Five",
      price_usd: 5400,
      country: "Kenya",
      score: 84,
      reasons: ["Classic savannah wildlife"],
    },
  ],
  trip_started_at: null,
  pending_signals: [],
  step_entered_at: "2026-07-01T10:00:00Z",
  time_in_state_seconds: 60,
  created_at: "2026-07-01T10:00:00Z",
  updated_at: "2026-07-01T10:00:00Z",
  redacted_for_client: true,
};

describe("Proposal UX, Compact Rail, 4-Rail Payment & Round Safari Mode Orb", () => {
  it("renders the original round .orb (not curved square) in SafariModeView desktop & mobile slots", () => {
    const html = renderToStaticMarkup(
      createElement(SafariModeView, {
        safariCase: sampleCase,
        orbMode: "idle",
        unread: false,
        onOpenChat: vi.fn(),
        onSendChatText: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenGlobe: vi.fn(),
        onExitSafariMode: vi.fn(),
        onOpenProposal: vi.fn(),
      }),
    );
    expect(html).toContain("sm-docked-orb");
    expect(html).toContain("sm-docked-orb-mobile");
    expect(html).toContain('class="orb orb-idle sm-docked-orb"');
    expect(html).not.toContain("sm-orb-support-btn");
    expect(html).toContain("btn-proposal-ready-glow");
  });

  it("renders compact Tailored catalogue matches rail ABOVE Stage banner with card images & glowing View Proposal CTA", () => {
    const html = renderToStaticMarkup(
      createElement(ChatDrawer, {
        open: true,
        onClose: vi.fn(),
        safariCase: sampleCase,
        mode: "idle",
        contextLabel: "Proposal sent",
        messages: [{ id: "m1", from: "agent", text: "Your proposal is ready." }],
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

    const railIdx = html.indexOf('data-component-id="bar-drawer-matches-toggle"');
    const stageIdx = html.indexOf('data-component-id="banner-drawer-stage"');
    const chatIdx = html.indexOf('class="chat"');

    expect(railIdx).toBeGreaterThan(-1);
    expect(stageIdx).toBeGreaterThan(railIdx);
    expect(chatIdx).toBeGreaterThan(stageIdx);

    expect(html).toContain("is-compact-rail");
    expect(html).toContain("/client/landing/rwenzori-boardwalk-800.webp");
    expect(html).toContain("/client/landing/cheetah-family-800.webp");
    expect(html).toContain('data-component-id="btn-package-view-proposal-ug-bwindi-gorilla-classic-5d"');
    expect(html).toContain('data-component-id="btn-package-propose-ke-masai-mara-luxury-4d"');
    expect(html).toContain("btn-proposal-ready-glow");
  });

  it("renders compact ProposalView header with zero outer stretched hero image", () => {
    const html = renderToStaticMarkup(
      createElement(ProposalView, {
        safariCase: sampleCase,
        onCaseUpdate: vi.fn(),
        onRequestChanges: vi.fn(),
      }),
    );
    expect(html).toContain("proposal-compact-head");
    expect(html).not.toContain('class="hero"');
  });

  it("renders all 4 hotel-style payment rails in PaymentPanel with exact USD deposit on pay button", () => {
    const html = renderToStaticMarkup(
      createElement(PaymentPanel, {
        safariCase: { ...sampleCase, current_step: "NEGOTIATING" },
        onGoToChat: vi.fn(),
      }),
    );
    expect(html).toContain('value="card"');
    expect(html).toContain('value="mobile_money"');
    expect(html).toContain('value="bank_transfer"');
    expect(html).toContain('value="cash"');
    expect(html).toContain("Pay $1,260 Deposit by Card");
  });

  it("includes single-field WhatsApp / Phone input with autocomplete=tel on inquiry forms", () => {
    const sheetHtml = renderToStaticMarkup(
      createElement(StartWithZuriSheet, {
        open: true,
        initialMessage: "",
        onClose: vi.fn(),
        onCaseReady: vi.fn(),
        onResumeInstead: vi.fn(),
      }),
    );
    expect(sheetHtml).toContain('data-component-id="input-landing-phone"');
    expect(sheetHtml).toContain('type="tel"');
    expect(sheetHtml).toContain('autoComplete="tel"');

    const startHtml = renderToStaticMarkup(
      createElement(StartView, {
        company: null,
        onSwitchOutfitter: vi.fn(),
        onCaseReady: vi.fn(),
        onResume: vi.fn(),
      }),
    );
    expect(startHtml).toContain('data-component-id="input-inquiry-phone"');
    expect(startHtml).toContain('type="tel"');
    expect(startHtml).toContain('autoComplete="tel"');
  });

  it("renders unified PreDepartureView hub with Safari Pass, What to Wear guide, package extras, and inline proof upload", () => {
    const preDepCase: SafariCase = {
      ...sampleCase,
      current_step: "PRE_DEPARTURE",
      booking: {
        package_id: "ug-bwindi-gorilla-classic-5d",
        package_name: "Bwindi Gorilla Classic",
        price_usd: 4200,
        duration_days: 5,
      },
      travel_documents: [
        {
          id: "doc-visa-1",
          doc_type: "visa",
          title: "Uganda E-Visa",
          checklist_key: "visa",
          filename: "uganda_evisa.pdf",
          content_type: "application/pdf",
          size_bytes: 1200,
          artifact_id: "doc-visa-art-1",
          uploaded_at: "2026-07-02T10:00:00Z",
          url: "/api/cases/case-ug-proposal-1/documents/doc-visa-1",
        },
      ],
      checklist: [
        {
          key: "visa",
          label: "Passport & entry visa",
          status: "done",
          required: true,
          note: "Uploaded: Uganda E-Visa",
          updated_at: "2026-07-02T10:00:00Z",
          updated_by: "client",
        },
        {
          key: "vaccinations",
          label: "Vaccinations & health",
          status: "pending",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
        {
          key: "gorilla_permit",
          label: "Gorilla trekking permit confirmation",
          status: "pending",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
      ],
    };

    const html = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: preDepCase,
        proposalToken: "tok-1",
        onRefresh: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenChat: vi.fn(),
        onOpenSafariMode: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="card-safari-pass"');
    expect(html).toContain('data-component-id="card-predep-packing-guide"');
    expect(html).toContain("What to Wear");
    expect(html).toContain("Saved in Safari Pass:");
    expect(html).toContain("Uganda E-Visa");
    expect(html).toContain('data-component-id="btn-upload-checklist-vaccinations"');
    expect(html).toContain("Gorilla trekking permit confirmation");
    expect(html).toContain("Vaccination / Yellow Fever Certificate");
    expect(html).toContain("Explore your Safari Mode View");
    expect(html).toContain('data-component-id="btn-predep-open-safari-mode"');
  });

  it("renders Trip Requirements & Packing summary inside SafariModeView when checklist items exist", () => {
    const safariPreDepCase: SafariCase = {
      ...sampleCase,
      current_step: "PRE_DEPARTURE",
      checklist: [
        {
          key: "visa",
          label: "Passport & entry visa",
          status: "done",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
        {
          key: "gorilla_permit",
          label: "Gorilla trekking permit confirmation",
          status: "pending",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
      ],
    };

    const html = renderToStaticMarkup(
      createElement(SafariModeView, {
        safariCase: safariPreDepCase,
        proposalToken: "tok-1",
        companyName: "Savannah Journeys",
        orbMode: "idle",
        unread: false,
        onOpenChat: vi.fn(),
        onSendChatText: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenGlobe: vi.fn(),
        onExitSafariMode: vi.fn(),
        onOpenProposal: vi.fn(),
      }),
    );

    expect(html).toContain('data-component-id="card-sm-requirements"');
    expect(html).toContain('data-component-id="btn-sm-review-requirements"');
    expect(html).toContain("1/2 confirmed");
    expect(html).toContain("Gorilla trekking permit confirmation");
  });

  it("keeps Curated Safari Ideas images distinct and moves readiness items to categorized Pre-Departure Readiness cards", () => {
    const preDepWithFourItems: SafariCase = {
      ...sampleCase,
      current_step: "PRE_DEPARTURE",
      latest_matches: [],
      checklist: [
        {
          key: "visa",
          label: "Confirm visa / entry requirements for your destination",
          status: "done",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
        {
          key: "vaccinations",
          label: "Confirm required vaccinations and any health prep",
          status: "done",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
        {
          key: "insurance",
          label: "Purchase travel insurance covering your trip dates",
          status: "pending",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
        {
          key: "flight_details",
          label: "Share your international flight details with us",
          status: "pending",
          required: true,
          note: null,
          updated_at: null,
          updated_by: null,
        },
      ],
    };

    const html = renderToStaticMarkup(
      createElement(SafariModeView, {
        safariCase: preDepWithFourItems,
        proposalToken: "tok-1",
        companyName: "Big Ten Safaris",
        orbMode: "idle",
        unread: false,
        onOpenChat: vi.fn(),
        onSendChatText: vi.fn(),
        onCaseUpdated: vi.fn(),
        onOpenGlobe: vi.fn(),
        onExitSafariMode: vi.fn(),
        onOpenProposal: vi.fn(),
      }),
    );

    expect(html).toContain("Curated Safari Ideas");
    const stripSection = html.split('class="sm-strip-grid"')[1] ?? "";
    expect(stripSection).not.toContain("Confirm visa / entry requirements");
    expect(stripSection).not.toContain("Pending readiness item");

    const imgSrcMatches = Array.from(stripSection.matchAll(/<img src="([^"]+)"/g)).map((m) => m[1]);
    expect(imgSrcMatches.length).toBe(4);
    expect(new Set(imgSrcMatches).size).toBe(4);

    const reqSection = html.split('data-component-id="card-sm-requirements"')[1]?.split("</section>")[0] ?? "";
    expect(reqSection).toContain('data-req-category="visa"');
    expect(reqSection).toContain('data-req-category="health"');
    expect(reqSection).toContain('data-req-category="insurance"');
    expect(reqSection).toContain('data-req-category="flight"');
    expect(reqSection).toContain("Ready");
    expect(reqSection).toContain("Ask Zuri");
  });
});
