/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { JournalTimeline } from "../../components/JournalTimeline";
import { SightingForm } from "../../components/SightingForm";
import type { SafariCase } from "../../types";
import { detectSafariBiome, getBiomeChips, isProtectedSpecies } from "../momentCatalog";

function makeCase(packageId: string, packageName: string, parks: string[]): SafariCase {
  return {
    id: `case-${packageId}`,
    session_id: null,
    user_id: "user-1",
    current_step: "IN_TRIP",
    client: { name: "Clara Lindqvist", email: "clara@example.com", phone: null, country: "Sweden" },
    preferences: { party_size: 1, budget_usd: 9000, travel_month: "jul", interests: parks, duration_days: 8 },
    proposals: [],
    latest_proposal: null,
    latest_proposal_url: null,
    escalations: [],
    open_escalations: [],
    escalation_blocked: false,
    payment: null,
    booking: {
      package_id: packageId,
      package_name: packageName,
      lodges: parks.map((park, i) => ({ id: `l-${i}`, name: `${park} Hut`, park, nights: 1 })),
    },
    checklist: [],
    trip_brief: null,
    travel_date: "2026-11-16",
    sightings: [],
    trip_started_at: "2026-11-16T08:00:00Z",
    pending_signals: [],
    step_entered_at: "2026-11-16T08:00:00Z",
    time_in_state_seconds: 120,
    created_at: "2026-11-10T08:00:00Z",
    updated_at: "2026-11-16T08:00:00Z",
    redacted_for_client: false,
  };
}

describe("Phase 2 biome-aware multi-kind moments", () => {
  it("classifies packages into accurate ecosystem biomes", () => {
    expect(detectSafariBiome(makeCase("ug-rwenzori-margherita-summit-8d", "Rwenzori Peak", ["Rwenzori Mountains"])).biome).toBe("alpine");
    expect(detectSafariBiome(makeCase("ug-jinja-nile-rafting-2d", "Nile Explorers", ["Upper Victoria Nile Reserve"])).biome).toBe("river_adventure");
    expect(detectSafariBiome(makeCase("ug-bwindi-gorilla-classic-5d", "Bwindi Gorilla Trek", ["Bwindi Impenetrable Forest"])).biome).toBe("rainforest_primate");
    expect(detectSafariBiome(makeCase("tz-northern-circuit-luxury-9d", "Serengeti Safari", ["Serengeti"])).biome).toBe("savannah");
  });

  it("provides biome-specific chips across alpine flora, fauna, and river milestones", () => {
    const alpineFlora = getBiomeChips("alpine", "flora").map((c) => c.slug);
    expect(alpineFlora).toContain("giant_lobelia");
    expect(alpineFlora).toContain("giant_groundsel");

    const alpineFauna = getBiomeChips("alpine", "fauna").map((c) => c.slug);
    expect(alpineFauna).toContain("ruwenzori_turaco");

    const riverMilestones = getBiomeChips("river_adventure", "milestone").map((c) => c.slug);
    expect(riverMilestones).toContain("grade_5_rapid");
  });

  it("flags protected conservation species consistently", () => {
    expect(isProtectedSpecies(["mountain_gorilla"])).toBe(true);
    expect(isProtectedSpecies([], "Spotted black rhino near caldera")).toBe(true);
    expect(isProtectedSpecies(["ruwenzori_turaco"])).toBe(false);
  });

  it("renders SightingForm with biome presets and disables Trail Pulse when person_met is prefilled", () => {
    const rwCase = makeCase("ug-rwenzori-margherita-summit-8d", "Rwenzori Mountains", ["Rwenzori Mountains"]);
    const html = renderToStaticMarkup(
      createElement(SightingForm, {
        safariCase: rwCase,
        online: true,
        onSaved: vi.fn(),
        onCancel: vi.fn(),
        prefill: {
          moment_kind: "person_met",
          person_name: "Guide Samuel",
          person_role: "guide",
          visibility_scope: "trail_pulse",
        },
      }),
    );
    expect(html).toContain("Alpine &amp; Highland");
    expect(html).toContain('data-component-id="panel-person-met"');
    expect(html).toContain("People you meet stay private");
  });

  it("renders multi-kind badges, person_met banners, and filter tabs in JournalTimeline", () => {
    const html = renderToStaticMarkup(
      createElement(JournalTimeline, {
        sightings: [
          {
            id: "s-flora",
            captured_at: "2026-11-20T10:00:00Z",
            note: "Giant Lobelia grove at Irene Lakes",
            lat: 0.3822,
            lng: 29.9035,
            accuracy_m: 3,
            heading_deg: null,
            photo: { has_photo: false, url: null },
            location_source: "client_gps",
            location_discrepancy: false,
            recorded_by: "client",
            synced_at: "2026-11-20T10:01:00Z",
            moment_kind: "flora",
            visibility_scope: "trail_pulse",
            elevation_m: 3890,
          },
          {
            id: "s-person",
            captured_at: "2026-11-20T18:00:00Z",
            note: "Shared ginger tea by the Bujuku stove",
            lat: 0.3802,
            lng: 29.8920,
            accuracy_m: 3,
            heading_deg: null,
            photo: { has_photo: false, url: null },
            location_source: "client_gps",
            location_discrepancy: false,
            recorded_by: "client",
            synced_at: "2026-11-20T18:01:00Z",
            moment_kind: "person_met",
            visibility_scope: "private",
            person_name: "Dr. Alistair & Elena",
            person_role: "fellow_traveler",
            elevation_m: 3920,
          },
        ],
        pendingEntries: [],
        events: [],
        travelDate: "2026-11-16",
        onDiscardFailed: vi.fn(),
      }),
    );
    expect(html).toContain("Flora &amp; Plants");
    expect(html).toContain("Met Dr. Alistair &amp; Elena");
    expect(html).toContain("3,890 m");
    expect(html).toContain('data-component-id="tl-filter-flora"');
  });
});
