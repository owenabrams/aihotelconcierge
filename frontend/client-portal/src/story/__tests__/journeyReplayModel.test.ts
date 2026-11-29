import { describe, expect, it } from "vitest";

import type { JourneyStoryPage } from "../../types";
import { journeyStoryItemsToReplayStops, reconcileSelectedStop } from "../journeyReplayModel";

const page: JourneyStoryPage = {
  schema_version: "journey_story.v1",
  case_id: "case-1",
  revision: "revision-1",
  generated_at: "2026-09-24T00:00:00Z",
  trip: { travel_date: null, duration_days: null, trip_ended_at: null, day_basis: "utc" },
  items: [
    {
      id: "sighting:unlocated",
      kind: "sighting",
      occurred_at: "2026-09-24T08:00:00Z",
      day_number: null,
      title: "A remembered sound",
      description: null,
      location_label: null,
      location: null,
      media: [],
    },
  ],
  segments: [],
  sources: [],
  next_cursor: null,
};

describe("journey replay model", () => {
  it("keeps unlocated memories reachable", () => {
    const stops = journeyStoryItemsToReplayStops(page);
    expect(stops).toHaveLength(1);
    expect(stops[0].plotted).toBe(false);
    expect(reconcileSelectedStop(stops, "missing")).toBe("sighting:unlocated");
  });
});
