/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Node-only tests for the landing normaliser (round-trip, unknown-key
 * stripping, rating bounds, optionals/defaults, empty lists). No DOM, no React.
 */
import { describe, expect, it } from "vitest";

import type { LandingContent } from "../schema";
import { normaliseLandingContent } from "../schema";

const valid = {
  brand: {
    logoUrl: "/client/landing/bigten-logo.png",
    heroVideoWideUrl: "/client/landing/hero-balloon-wide.mp4",
  },
  chapters: [
    {
      id: "uganda-primates",
      number: "02",
      navLabel: "Gorilla Land",
      title: "Uganda — Gorilla Land",
      kicker: "Chapter 02",
      intro: "Intro.",
      cards: [
        {
          id: "bwindi-gorillas",
          kicker: "Bwindi Impenetrable Forest",
          title: "An hour with a gorilla family",
          body: "One hour, full stop.",
          image: { src800: "x-800.webp", src1600: "x.webp", alt: "A gorilla" },
          chip: { label: "Ask Zuri", message: "Tell me more" },
        },
      ],
    },
  ],
  guideStories: [
    { id: "guide-1", name: "Moses", initials: "MO", role: "Lead guide", years: "12", quote: "Quote." },
  ],
  reviews: [
    { id: "review-1", name: "Laura", trip: "Bwindi", rating: 5, quote: "Great trip." },
  ],
  stats: [{ value: "2009", label: "Guiding since" }],
  zuriSuggestedQuestions: [{ label: "When to go?", message: "Best time for trekking?" }],
  zuriExplainer: "Zuri explains.",
  google: null,
} as const;

describe("normaliseLandingContent", () => {
  it("round-trips a valid payload", () => {
    expect(normaliseLandingContent(valid)).toEqual(valid);
  });

  it("strips unknown top-level and nested keys", () => {
    const dirty = {
      ...valid,
      extraTopLevel: "drop me",
      chapters: [
        {
          ...valid.chapters[0],
          bannerImage: "drop me",
          cards: [
            {
              ...valid.chapters[0].cards[0],
              votes: 12,
              image: { ...valid.chapters[0].cards[0].image, caption: "drop" },
            },
          ],
        },
      ],
    };
    const out = normaliseLandingContent(dirty) as unknown as Record<string, unknown>;
    expect(out).not.toHaveProperty("extraTopLevel");
    expect(out.chapters).toHaveLength(1);
    const chapter = out.chapters[0] as Record<string, unknown>;
    expect(chapter).not.toHaveProperty("bannerImage");
    const cardOut = (chapter.cards as Record<string, unknown>[])[0];
    expect(cardOut).not.toHaveProperty("votes");
    expect(cardOut.image).not.toHaveProperty("caption");
  });

  it("clamps ratings into 1–5 (low, high, and NaN default)", () => {
    const low = normaliseLandingContent({ ...valid, reviews: [{ ...valid.reviews[0], rating: 0 }] });
    const high = normaliseLandingContent({ ...valid, reviews: [{ ...valid.reviews[0], rating: 9 }] });
    const missing = normaliseLandingContent({ ...valid, reviews: [{ ...valid.reviews[0], rating: "nope" }] });
    expect(low.reviews[0].rating).toBe(1);
    expect(high.reviews[0].rating).toBe(5);
    expect(missing.reviews[0].rating).toBe(5);
  });

  it("drops an image/gallery entry with empty alt (alt is required)", () => {
    const out = normaliseLandingContent({
      ...valid,
      chapters: [
        {
          ...valid.chapters[0],
          cards: [
            {
              ...valid.chapters[0].cards[0],
              image: { src800: "x-800.webp", src1600: "x.webp", alt: "   " },
              gallery: [{ src800: "g-800.webp", src1600: "g.webp", alt: "" }],
            },
          ],
        },
      ],
    });
    expect(out.chapters[0].cards[0].image).toBeUndefined();
    expect(out.chapters[0].cards[0].gallery).toBeUndefined();
  });

  it("defaults missing optionals and empty lists to safe shapes", () => {
    const out = normaliseLandingContent({ chapters: [], zuriExplainer: "x" });
    expect(out.brand).toEqual({});
    expect(out.chapters).toEqual([]);
    expect(out.guideStories).toEqual([]);
    expect(out.reviews).toEqual([]);
    expect(out.stats).toEqual([]);
    expect(out.zuriSuggestedQuestions).toEqual([]);
    expect(out.google).toBeNull();
  });

  it("throws a TypeError for a non-object payload", () => {
    expect(() => normaliseLandingContent(null)).toThrow(TypeError);
    expect(() => normaliseLandingContent("nope")).toThrow(TypeError);
    expect(() => normaliseLandingContent([1, 2, 3])).toThrow(TypeError);
  });

  it("throws for a chapter with a malformed id", () => {
    expect(() =>
      normaliseLandingContent({ ...valid, chapters: [{ ...valid.chapters[0], id: "Not Valid!" }] }),
    ).toThrow(/id/);
  });

  it("preserves editor-controlled array order (no re-sorting)", () => {
    const reversed = {
      ...valid,
      chapters: [valid.chapters[0], { ...valid.chapters[0], id: "uganda-beyond", number: "03" }].reverse(),
    };
    const out = normaliseLandingContent(reversed) as LandingContent;
    expect(out.chapters.map((c) => c.id)).toEqual(["uganda-beyond", "uganda-primates"]);
  });
});
