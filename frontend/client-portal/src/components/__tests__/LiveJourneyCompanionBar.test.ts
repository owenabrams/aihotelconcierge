/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it } from "vitest";
import {
  describeSharingMode,
  formatRelativeTrackerTime,
  isSensitiveSpeciesSelection,
} from "../LiveJourneyCompanionBar";

describe("LiveJourneyCompanionBar helpers", () => {
  it("describes private, guide, and trackers sharing scopes accurately", () => {
    const priv = describeSharingMode(false, "guide");
    expect(priv.effectiveScope).toBe("private");
    expect(priv.badge).toBe("Private");

    const guide = describeSharingMode(true, "guide");
    expect(guide.effectiveScope).toBe("guide");
    expect(guide.badge).toBe("Guide Live");

    const trackers = describeSharingMode(true, "trackers");
    expect(trackers.effectiveScope).toBe("trackers");
    expect(trackers.badge).toBe("Live Trackers");
  });

  it("detects protected wildlife species from slugs or note text", () => {
    expect(isSensitiveSpeciesSelection(["rhino"])).toBe(true);
    expect(isSensitiveSpeciesSelection(["lion"], "spotted a mountain gorilla")).toBe(true);
    expect(isSensitiveSpeciesSelection(["pangolin"])).toBe(true);
    expect(isSensitiveSpeciesSelection(["lion", "elephant"], "pride near river")).toBe(false);
  });

  it("formats relative timestamps across seconds, minutes, hours, days, and invalid dates", () => {
    const now = Date.UTC(2026, 10, 20, 12, 0, 0);
    expect(formatRelativeTrackerTime(new Date(now - 20_000).toISOString(), now)).toBe("Just now");
    expect(formatRelativeTrackerTime(new Date(now - 5 * 60_000).toISOString(), now)).toBe("5m ago");
    expect(formatRelativeTrackerTime(new Date(now - 3 * 3_600_000).toISOString(), now)).toBe("3h ago");
    expect(formatRelativeTrackerTime(new Date(now - 2 * 86_400_000).toISOString(), now)).toBe("2d ago");
    expect(formatRelativeTrackerTime("not-a-timestamp", now)).toBe("Recently");
  });
});
