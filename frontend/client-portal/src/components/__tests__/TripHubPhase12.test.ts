/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { ExpandableItineraryTimeline, buildItineraryDays } from "../ExpandableItineraryTimeline";
import { InstagramExport } from "../InstagramExport";
import { PostTripView } from "../PostTripView";
import { PreDepartureView } from "../PreDepartureView";
import { QuickMemorySheet } from "../QuickMemorySheet";
import { DynamicIslandToast, HeroShareButton, TripHubBar } from "../TripHubBar";
import { TripPhotosGallery, buildTripPhotoItems, filterTripPhotoItems } from "../TripPhotosGallery";
import { sortSightingsWithFavorites } from "../../lib/photoFavorites";
import type { LodgePOI } from "../../api";
import type { JourneyStoryPage, SafariCase } from "../../types";

const sampleCase: SafariCase = {
  id: "case-ug-phase12",
  session_id: "sess-p12",
  user_id: "user-p12",
  current_step: "IN_TRIP",
  client: { name: "Grace", email: "grace@example.com", phone: null, country: "UG" },
  preferences: {
    party_size: 2,
    budget_usd: 8200,
    travel_month: "jul",
    interests: ["Bwindi", "Queen Elizabeth"],
    duration_days: 4,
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
    { key: "permit", label: "Gorilla Permit", status: "pending", required: true, note: null, updated_at: null, updated_by: null },
  ],
  trip_brief: null,
  travel_date: "2026-07-18",
  sightings: [
    {
      id: "sight-bwindi-1",
      captured_at: "2026-07-18T10:00:00Z",
      note: "Silverback gorilla in Bwindi canopy",
      lat: -1.04,
      lng: 29.62,
      accuracy_m: 12,
      heading_deg: 90,
      photo: { has_photo: true, url: "/media/bwindi-1.jpg" },
      location_source: "client_gps",
      location_discrepancy: false,
      recorded_by: "client",
      synced_at: "2026-07-18T10:01:00Z",
      tags: ["Bwindi"],
      species_slugs: ["mountain-gorilla"],
    },
    {
      id: "sight-qenp-2",
      captured_at: "2026-07-19T16:30:00Z",
      note: "Tree-climbing lion at Queen Elizabeth",
      lat: -0.25,
      lng: 29.95,
      accuracy_m: 15,
      heading_deg: 45,
      photo: { has_photo: true, url: "/media/qenp-2.jpg" },
      location_source: "client_gps",
      location_discrepancy: false,
      recorded_by: "client",
      synced_at: "2026-07-19T16:32:00Z",
      tags: ["Queen Elizabeth"],
      species_slugs: ["lion"],
    },
  ],
  trip_started_at: "2026-07-18T06:00:00Z",
  pending_signals: [],
  step_entered_at: "2026-07-18T06:00:00Z",
  time_in_state_seconds: 120,
  created_at: "2026-06-01T10:00:00Z",
  updated_at: "2026-07-19T16:32:00Z",
  redacted_for_client: false,
  booking: {
    package_id: "ug-bwindi-gorilla-classic-5d",
    package_name: "Bwindi & Savannah Circuit",
    duration_days: 4,
  },
};

const sampleLodges: LodgePOI[] = [
  { id: "l1", name: "Buhoma Lodge", park: "Bwindi", nights: 2, lat: -0.98, lng: 29.61 },
  { id: "l2", name: "Mweya Safari Lodge", park: "Queen Elizabeth", nights: 2, lat: -0.19, lng: 29.89 },
];

const sampleStory: JourneyStoryPage = {
  schema_version: "journey_story.v1",
  case_id: "case-ug-phase12",
  revision: "rev-1",
  generated_at: "2026-07-18T08:00:00Z",
  trip: { travel_date: "2026-07-18", duration_days: 4, trip_ended_at: null, day_basis: "utc" },
  items: [
    {
      id: "day-1",
      kind: "day",
      occurred_at: "2026-07-18T09:00:00Z",
      day_number: 1,
      title: "Arrival in Bwindi Forest",
      description: "Fly from Entebbe and settle into Buhoma Lodge.",
      location_label: "Bwindi",
      location: { lat: -0.98, lng: 29.61, precision: "planned", source: "booking" },
      media: [{ id: "m1", kind: "image", url: "/media/bwindi-stop.jpg" }],
    },
    {
      id: "day-2",
      kind: "day",
      occurred_at: "2026-07-19T09:00:00Z",
      day_number: 2,
      title: "Ishasha Sector Game Drive",
      description: "Track tree-climbing lions across the savannah.",
      location_label: "Queen Elizabeth",
      location: { lat: -0.19, lng: 29.89, precision: "planned", source: "booking" },
      media: [],
    },
  ],
  segments: [],
  sources: [],
  next_cursor: null,
};

describe("Phase 1 + Phase 2 Safari Tour UX", () => {
  it("builds day-by-day itinerary entries from story or lodges fallback and expands Day 1 inline", () => {
    const storyDays = buildItineraryDays(sampleCase, sampleStory, sampleLodges);
    expect(storyDays).toHaveLength(2);
    expect(storyDays[0].title).toBe("Arrival in Bwindi Forest");
    expect(storyDays[0].tone).toBe("sage");
    expect(storyDays[1].tone).toBe("ochre");

    // Offline fallback with null story builds from lodges & nights
    const offlineDays = buildItineraryDays(sampleCase, null, sampleLodges);
    expect(offlineDays).toHaveLength(4);
    expect(offlineDays[0].subtitle).toBe("Bwindi");
    expect(offlineDays[2].subtitle).toBe("Queen Elizabeth");

    const html = renderToStaticMarkup(
      createElement(ExpandableItineraryTimeline, {
        safariCase: sampleCase,
        story: sampleStory,
        lodges: sampleLodges,
        currentDay: 1,
      }),
    );
    expect(html).toContain('data-component-id="expandable-itinerary"');
    expect(html).toContain("Trip Plan");
    expect(html).toContain("Arrival in Bwindi Forest");
    expect(html).toContain('aria-expanded="true"');
  });

  it("renders TripHubBar tabs, HeroShareButton, and DynamicIslandToast cleanly without emojis", () => {
    const barHtml = renderToStaticMarkup(
      createElement(TripHubBar, {
        activeTab: "photos",
        onSelect: vi.fn(),
        tabs: [
          { id: "map", label: "Map" },
          { id: "itinerary", label: "Itinerary", badge: 2 },
          { id: "journal", label: "Journal", badge: 4, dot: true },
          { id: "photos", label: "Photos", badge: 2 },
        ],
      }),
    );
    expect(barHtml).toContain('data-component-id="trip-hub-tab-photos"');
    expect(barHtml).toContain('aria-selected="true"');

    const shareHtml = renderToStaticMarkup(
      createElement(HeroShareButton, { onCopied: vi.fn() }),
    );
    expect(shareHtml).toContain('data-component-id="btn-hero-share-trip"');

    const toastHtml = renderToStaticMarkup(
      createElement(DynamicIslandToast, { message: "Trip link copied" }),
    );
    expect(toastHtml).toContain("Trip link copied");
  });

  it("filters TripPhotosGallery with spatial-preserving dimming, search, and favorite ordering", () => {
    const built = buildTripPhotoItems(sampleCase, [], sampleLodges, sampleStory);
    expect(built.isDestinationPreview).toBe(false);
    expect(built.items).toHaveLength(2);

    const filtered = filterTripPhotoItems(built.items, "Bwindi", "", ["sight-qenp-2"]);
    expect(filtered.matchedIds.has("sight-bwindi-1")).toBe(true);
    expect(filtered.matchedIds.has("sight-qenp-2")).toBe(false);
    expect(filtered.placeChips.map((c) => c.label)).toEqual(["Bwindi", "Queen Elizabeth"]);

    const searchFiltered = filterTripPhotoItems(built.items, "all", "lion", []);
    expect(searchFiltered.matchedIds.has("sight-qenp-2")).toBe(true);
    expect(searchFiltered.matchedIds.has("sight-bwindi-1")).toBe(false);

    const galleryHtml = renderToStaticMarkup(
      createElement(TripPhotosGallery, {
        safariCase: sampleCase,
        lodges: sampleLodges,
        story: sampleStory,
      }),
    );
    expect(galleryHtml).toContain('data-component-id="trip-photos-gallery"');
    expect(galleryHtml).toContain("2 photos from 2 places");
    expect(galleryHtml).toContain("Silverback gorilla in Bwindi canopy");

    // Pre-departure honest destination preview fallback when sightings are empty
    const preDepCase: SafariCase = { ...sampleCase, current_step: "PRE_DEPARTURE", sightings: [] };
    const previewBuilt = buildTripPhotoItems(preDepCase, [], sampleLodges, null);
    expect(previewBuilt.isDestinationPreview).toBe(true);
    expect(previewBuilt.items.length).toBe(2);

    // Favorites bubble first in InstagramExport
    const sorted = sortSightingsWithFavorites(sampleCase.sightings, ["sight-qenp-2"]);
    expect(sorted[0].id).toBe("sight-qenp-2");
    const igHtml = renderToStaticMarkup(
      createElement(InstagramExport, {
        sightings: sampleCase.sightings,
        caseData: sampleCase,
        favoriteIds: ["sight-qenp-2"],
      }),
    );
    expect(igHtml).toContain("Favorite");
    expect(igHtml.indexOf("sight-qenp-2")).toBeLessThan(igHtml.indexOf("sight-bwindi-1"));
  });

  it("renders QuickMemorySheet and keeps PreDepartureView and PostTripView anchors intact", () => {
    const sheetHtml = renderToStaticMarkup(
      createElement(QuickMemorySheet, {
        open: true,
        safariCase: sampleCase,
        lodges: sampleLodges,
        online: false,
        defaultLocationLabel: "Bwindi",
        onSaved: vi.fn(),
        onClose: vi.fn(),
        onOpenFullLogger: vi.fn(),
      }),
    );
    expect(sheetHtml).toContain('data-component-id="quick-memory-sheet"');
    expect(sheetHtml).toContain("Offline ready");
    expect(sheetHtml).toContain("Species tags, voice &amp; GPS options");

    const preDepHtml = renderToStaticMarkup(
      createElement(PreDepartureView, {
        case: { ...sampleCase, current_step: "PRE_DEPARTURE" },
        onRefresh: vi.fn(),
        onOpenChat: vi.fn(),
        onStartTrip: vi.fn(),
      }),
    );
    expect(preDepHtml).toContain('data-component-id="trip-hub-bar"');
    expect(preDepHtml).toContain('data-component-id="checklist-item-permit"');

    const postHtml = renderToStaticMarkup(
      createElement(PostTripView, {
        case: { ...sampleCase, current_step: "POST_TRIP" },
        events: [],
        onRefresh: vi.fn(),
      }),
    );
    expect(postHtml).toContain('data-component-id="trip-photos-gallery"');
    expect(postHtml).toContain('id="instagram-export"');

    // Ensure zero raw Unicode emojis anywhere in our new Phase 1 + Phase 2 components
    const barOut = renderToStaticMarkup(
      createElement(TripHubBar, {
        activeTab: "itinerary",
        onSelect: vi.fn(),
        tabs: [
          { id: "itinerary", label: "Itinerary" },
          { id: "photos", label: "Photos" },
        ],
      }),
    );
    const itinOut = renderToStaticMarkup(
      createElement(ExpandableItineraryTimeline, {
        safariCase: sampleCase,
        story: sampleStory,
        lodges: sampleLodges,
      }),
    );
    const photosOut = renderToStaticMarkup(
      createElement(TripPhotosGallery, {
        safariCase: sampleCase,
        lodges: sampleLodges,
        story: sampleStory,
      }),
    );
    const emojiRe = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;
    expect(emojiRe.test(barOut)).toBe(false);
    expect(emojiRe.test(itinOut)).toBe(false);
    expect(emojiRe.test(photosOut)).toBe(false);
    expect(emojiRe.test(sheetHtml)).toBe(false);
  });
});
