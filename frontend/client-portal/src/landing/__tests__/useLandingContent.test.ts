/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Node-only tests for the pure `decideLandingState` reducer that backs
 * `useLandingContent`. No DOM, no React, no fetch.
 */
import { describe, expect, it } from "vitest";

import type { LandingContent } from "@wanderlust/landing/schema";
import { decideLandingState } from "../useLandingContent";
import { STATIC_LANDING_CONTENT } from "../staticFallback";

const fallback: LandingContent = STATIC_LANDING_CONTENT;

const livePayload = {
  brand: {},
  chapters: [
    {
      id: "uganda-primates",
      number: "02",
      navLabel: "Gorilla Land",
      title: "Uganda",
      kicker: "Chapter 02",
      intro: "",
      cards: [
        { id: "bwindi", kicker: "Bwindi", title: "Gorillas", body: "One hour.", chip: { label: "Ask", message: "More" } },
      ],
    },
  ],
  guideStories: [],
  reviews: [],
  stats: [],
  zuriSuggestedQuestions: [],
  zuriExplainer: "Explainer.",
  google: null,
};

describe("decideLandingState", () => {
  it("returns the static fallback for a missing result", () => {
    const state = decideLandingState(fallback, null);
    expect(state.status).toBe("static");
    expect(state.content).toBe(fallback);
  });

  it("returns the static fallback when normalisation fails", () => {
    const state = decideLandingState(fallback, "not-an-object");
    expect(state.status).toBe("static");
    expect(state.content).toBe(fallback);
  });

  it("swaps to live content for a valid published payload", () => {
    const state = decideLandingState(fallback, livePayload);
    expect(state.status).toBe("live");
    expect(state.content.chapters[0].title).toBe("Uganda");
  });

  it("reports live-google when a Google snapshot is populated", () => {
    const state = decideLandingState(fallback, {
      ...livePayload,
      google: { rating: 4.9, review_count: 120 },
    });
    expect(state.status).toBe("live-google");
  });

  it("trims a malformed field but stays live when it is recoverable", () => {
    const state = decideLandingState(fallback, {
      ...livePayload,
      extra: "strip me",
      reviews: [{ id: "r1", name: "Laura", trip: "Bwindi", rating: 99, quote: "Great" }],
    });
    expect(state.status).toBe("live");
    expect(state.content.reviews[0].rating).toBe(5);
  });
});
