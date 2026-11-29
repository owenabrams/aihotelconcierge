import { describe, expect, it } from "vitest";

import type { ReplayStop } from "../journeyReplayModel";
import { nextReplayIndex, previousReplayIndex, replayDays, replayDelay } from "../replayController";

const stops: ReplayStop[] = [
  {
    id: "day:1", kind: "day", occurred_at: null, day_number: 1, title: "Day one", description: null,
    location_label: null, location: null, media: [], sequence: 0, plotted: false,
  },
  {
    id: "sighting:1", kind: "sighting", occurred_at: null, day_number: 1, title: "Elephant memory", description: null,
    location_label: "River bend", location: { lat: 1, lng: 2, precision: "area", source: "client_gps" }, media: [], sequence: 1, plotted: true,
  },
  {
    id: "sighting:undated", kind: "sighting", occurred_at: null, day_number: null, title: "Unlocated note", description: null,
    location_label: null, location: null, media: [], sequence: 2, plotted: false,
  },
];

describe("journey replay controller", () => {
  it("keeps day and undated chapters in a stable textual chronology", () => {
    expect(replayDays(stops)).toMatchObject([
      { id: "day:1", label: "Day 1", stops: [{ id: "day:1" }, { id: "sighting:1" }] },
      { id: "undated", label: "Undated memories", stops: [{ id: "sighting:undated" }] },
    ]);
  });

  it("does not loop after the terminal memory", () => {
    expect(nextReplayIndex(0, 3)).toBe(1);
    expect(nextReplayIndex(1, 3)).toBe(2);
    expect(nextReplayIndex(2, 3)).toBeNull();
    expect(nextReplayIndex(0, 0)).toBeNull();
  });

  it("steps backward within replay bounds", () => {
    expect(previousReplayIndex(0, 3)).toBeNull();
    expect(previousReplayIndex(2, 3)).toBe(1);
    expect(previousReplayIndex(0, 0)).toBeNull();
  });

  it("uses a bounded speed-derived delay", () => {
    expect(replayDelay(1)).toBe(2600);
    expect(replayDelay(2)).toBe(1300);
  });
});
