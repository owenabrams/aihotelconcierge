/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Node-only tests for the Website editors' pure helpers (`move`, `newId`, and
 * the empty factories). The helpers live in the admin portal's
 * `websiteForm.ts` (which is dependency-free apart from the shared schema), so
 * this shared-suite test imports them directly — no React/DOM needed.
 */

import { describe, expect, it } from "vitest";

import {
  LIMITS,
  emptyCard,
  emptyChapter,
  emptyChip,
  emptyGuide,
  emptyReview,
  emptyStat,
  move,
  newId,
} from "../../../admin-portal/src/components/website/websiteForm";

describe("websiteForm.move", () => {
  it("reorders without mutating the source", () => {
    const source = ["a", "b", "c", "d"];
    expect(move(source, 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(source).toEqual(["a", "b", "c", "d"]);
  });

  it("moves downward", () => {
    expect(move(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
  });

  it("is a no-op for out-of-range or equal indices", () => {
    expect(move(["a", "b"], 0, 0)).toEqual(["a", "b"]);
    expect(move(["a", "b"], -1, 0)).toEqual(["a", "b"]);
    expect(move(["a", "b"], 5, 0)).toEqual(["a", "b"]);
  });
});

describe("websiteForm.newId", () => {
  it("always produces ids matching the schema id pattern", () => {
    for (let i = 0; i < 50; i += 1) {
      expect(newId("card")).toMatch(LIMITS.idPattern);
    }
  });
});

describe("websiteForm.empty factories", () => {
  it("builds a valid-id card with a required chip (non-empty placeholders)", () => {
    const card = emptyCard();
    expect(card.id).toMatch(LIMITS.idPattern);
    expect(card.title.length).toBeGreaterThan(0);
    expect(card.body.length).toBeGreaterThan(0);
    expect(card.chip).toEqual({ label: "New prompt", message: "New prompt message" });
  });

  it("builds a chapter with a two-digit number and one seed card", () => {
    const chapter = emptyChapter(undefined, "07");
    expect(chapter.number).toBe("07");
    expect(chapter.navLabel.length).toBeGreaterThan(0);
    expect(chapter.title.length).toBeGreaterThan(0);
    expect(chapter.cards).toHaveLength(1);
    expect(chapter.cards[0].id).toMatch(LIMITS.idPattern);
  });

  it("builds the remaining list entries with required fields present", () => {
    expect(emptyChip().label.length).toBeGreaterThan(0);
    expect(emptyChip().message.length).toBeGreaterThan(0);
    expect(emptyGuide().name.length).toBeGreaterThan(0);
    expect(emptyGuide().initials).toMatch(LIMITS.initialsPattern);
    expect(emptyGuide().quote.length).toBeGreaterThan(0);
    expect(emptyReview().rating).toBe(5);
    expect(emptyReview().quote.length).toBeGreaterThan(0);
    expect(emptyStat()).toEqual({ value: "0", label: "New stat" });
  });
});
