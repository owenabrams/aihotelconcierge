/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure data-shape checks for the landing page content module -- no DOM, no
 * React, consistent with this repo's `vitest.config.ts` scope ("no
 * component tests, no jsdom"; see that file's header comment).
 */
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  CHAPTERS,
  COMPANY_STATS,
  GUIDE_STORIES,
  LANDING_OUTFITTER_SLUGS,
  REVIEWS,
  ZURI_EXPLAINER,
  ZURI_SUGGESTED_QUESTIONS,
} from "../landingContent";

// `/client/` is the Vite `base` this app is served under (see
// `vite.config.ts`); the underlying files live in `public/` at the repo
// root, so `/client/landing/x.webp` on disk is `public/landing/x.webp`.
const PUBLIC_DIR = fileURLToPath(new URL("../../../public/", import.meta.url));

function isWellFormedImagePath(path: string): boolean {
  if (!path.startsWith("/client/landing/") || !path.endsWith(".webp")) return false;
  return existsSync(`${PUBLIC_DIR}${path.slice("/client/".length)}`);
}

describe("landingContent", () => {
  it("covers chapters 2-6 with at least one chapter each", () => {
    const numbers = CHAPTERS.map((c) => c.number);
    expect(numbers).toEqual(["02", "03", "04", "05", "06"]);
  });

  it("gives every card a non-empty title, body, and Ask Zuri chip", () => {
    for (const chapter of CHAPTERS) {
      for (const card of chapter.cards) {
        expect(card.title.length).toBeGreaterThan(0);
        expect(card.body.length).toBeGreaterThan(0);
        expect(card.chip.label.length).toBeGreaterThan(0);
        expect(card.chip.message.length).toBeGreaterThan(0);
      }
    }
  });

  it("uses well-formed /client/landing/*.webp paths that exist on disk for every image and gallery plate", () => {
    for (const chapter of CHAPTERS) {
      for (const card of chapter.cards) {
        if (card.image) {
          expect(isWellFormedImagePath(card.image.src800)).toBe(true);
          expect(isWellFormedImagePath(card.image.src1600)).toBe(true);
          expect(card.image.alt.length).toBeGreaterThan(0);
        }
        for (const extra of card.gallery ?? []) {
          expect(isWellFormedImagePath(extra.src800)).toBe(true);
          expect(isWellFormedImagePath(extra.src1600)).toBe(true);
          expect(extra.alt.length).toBeGreaterThan(0);
        }
      }
    }
  });

  it("gives every guide story two-letter initials matching a non-empty quote", () => {
    for (const guide of GUIDE_STORIES) {
      expect(guide.initials).toHaveLength(2);
      expect(guide.quote.length).toBeGreaterThan(0);
    }
  });

  it("rates every review 1-5 with a non-empty quote", () => {
    for (const review of REVIEWS) {
      expect(review.rating).toBeGreaterThanOrEqual(1);
      expect(review.rating).toBeLessThanOrEqual(5);
      expect(review.quote.length).toBeGreaterThan(0);
    }
  });

  it("has company stats and Zuri chapter content", () => {
    expect(COMPANY_STATS.length).toBeGreaterThan(0);
    expect(ZURI_SUGGESTED_QUESTIONS.length).toBeGreaterThan(0);
    expect(ZURI_EXPLAINER.length).toBeGreaterThan(0);
  });

  it("lists bigtensafaris as a landing outfitter slug", () => {
    expect(LANDING_OUTFITTER_SLUGS).toContain("bigtensafaris");
  });
});
