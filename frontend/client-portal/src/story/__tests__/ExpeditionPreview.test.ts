import { describe, expect, it } from "vitest";

import { buildExpeditionPreviewModel } from "../ExpeditionPreview";
import type { JourneyStoryPage } from "../../types";

const acceptedItinerary: JourneyStoryPage = {
  schema_version: "journey_story.v1",
  case_id: "case-1",
  revision: "revision-1",
  generated_at: "2026-09-24T12:00:00Z",
  trip: { travel_date: "2026-10-08", duration_days: 3, trip_ended_at: null, day_basis: "booking" },
  items: [
    {
      id: "day:1",
      kind: "day",
      occurred_at: "2026-10-08",
      day_number: 1,
      title: "Arrival and settle in",
      description: null,
      location_label: "Entebbe",
      location: null,
      media: [],
    },
    {
      id: "lodge:1:first",
      kind: "lodge",
      occurred_at: "2026-10-08",
      day_number: 1,
      title: "Lake View Camp",
      description: null,
      location_label: "Entebbe",
      location: null,
      media: [],
    },
  ],
  segments: [
    { id: "planned:1:2", kind: "planned", coordinates: [[32, 1], [33, 2]], started_at: null, ended_at: null },
  ],
  sources: [
    { id: "booking", status: "available", source_label: "Accepted itinerary", observed_at: null, fetched_at: null, expires_at: null },
    { id: "sightings", status: "empty", source_label: "Saved safari journal", observed_at: null, fetched_at: null, expires_at: null },
    { id: "recorded_route", status: "empty", source_label: "Consented recorded route", observed_at: null, fetched_at: null, expires_at: null },
  ],
  next_cursor: null,
};

describe("buildExpeditionPreviewModel", () => {
  it("uses only the accepted itinerary's planned days, first stay, and planned connections", () => {
    const preview = buildExpeditionPreviewModel(acceptedItinerary);

    expect(preview).toMatchObject({
      durationDays: 3,
      plannedConnections: 1,
      days: [{ id: "day:1", label: "Day 1", title: "Arrival and settle in", locationLabel: "Entebbe" }],
      firstStay: { title: "Lake View Camp", dayNumber: 1, locationLabel: "Entebbe" },
    });
  });

  it("fails closed when an accepted itinerary is unavailable", () => {
    expect(buildExpeditionPreviewModel(null)).toBeNull();
    expect(buildExpeditionPreviewModel({
      ...acceptedItinerary,
      sources: acceptedItinerary.sources.map((source) => source.id === "booking"
        ? { ...source, status: "empty" as const }
        : source),
    })).toBeNull();
  });
});
