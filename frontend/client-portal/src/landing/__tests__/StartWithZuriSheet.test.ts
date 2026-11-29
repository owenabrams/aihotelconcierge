/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Plain unit test for `buildDreamTripMessage`, the pure "party size +
 * free-text message -> single forwarded string" helper behind the
 * "Start with Zuri" sheet's submit handler. No DOM, no React, consistent
 * with this repo's `vitest.config.ts` scope.
 */
import { describe, expect, it } from "vitest";

import { buildDreamTripMessage } from "../StartWithZuriSheet";

describe("buildDreamTripMessage", () => {
  it("combines a party size line with the free-text message", () => {
    expect(buildDreamTripMessage("4", "Gorilla trekking in Uganda")).toBe(
      "Party size: 4.\n\nGorilla trekking in Uganda",
    );
  });

  it("falls back to just the party-size line when the message is empty", () => {
    expect(buildDreamTripMessage("2", "")).toBe("Party size: 2.");
    expect(buildDreamTripMessage("2", "   ")).toBe("Party size: 2.");
  });

  it("falls back to just the trimmed message when party size is empty", () => {
    expect(buildDreamTripMessage("", "Two of us, next July")).toBe("Two of us, next July");
    expect(buildDreamTripMessage("   ", "Two of us, next July")).toBe("Two of us, next July");
  });

  it("returns an empty string when both are empty", () => {
    expect(buildDreamTripMessage("", "")).toBe("");
    expect(buildDreamTripMessage("  ", "  ")).toBe("");
  });

  it("trims surrounding whitespace from both inputs", () => {
    expect(buildDreamTripMessage("  3  ", "  Safari in July  ")).toBe(
      "Party size: 3.\n\nSafari in July",
    );
  });
});
