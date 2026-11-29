import { describe, expect, it } from "vitest";

import type { OutboxEntry } from "../../offline/outbox";
import type { SightingRecord } from "../../types";
import { buildTodaysStoryModel } from "../TodaysStory";

const sighting: SightingRecord = {
  id: "sighting-1",
  captured_at: "2026-09-24T08:00:00Z",
  note: "A leopard resting in shade",
  lat: null,
  lng: null,
  accuracy_m: null,
  heading_deg: null,
  photo: { has_photo: false, url: null },
  location_source: "none",
  location_discrepancy: false,
  recorded_by: "traveler",
  synced_at: "2026-09-24T08:01:00Z",
};

function draft(id: string, failed = false): OutboxEntry {
  return {
    id,
    caseId: "case-1",
    captured_at: "2026-09-24T08:30:00Z",
    enqueuedAt: "2026-09-24T08:30:00Z",
    note: "A note saved offline",
    lat: null,
    lng: null,
    accuracy_m: null,
    heading_deg: null,
    photo: null,
    failed,
    failReason: failed ? "validation" : null,
    retryCount: 0,
    nextRetryAt: null,
  };
}

describe("Today’s Story model", () => {
  it("keeps acknowledged journal entries and pending local drafts distinct", () => {
    const model = buildTodaysStoryModel([sighting], [draft("local-1"), draft("local-failed", true)], [
      { id: "sightings", status: "available", source_label: "Saved safari journal", observed_at: "2026-09-24T08:01:00Z", fetched_at: null, expires_at: null },
    ]);

    expect(model.syncedCount).toBe(1);
    expect(model.pendingCount).toBe(1);
    expect(model.pendingLabel).toContain("local draft");
    expect(model.sourceSummary).toContain("Journal source updated");
  });

  it("does not invent freshness when the journal source is unavailable", () => {
    const model = buildTodaysStoryModel([], [], [
      { id: "sightings", status: "unavailable", source_label: "Saved safari journal", observed_at: null, fetched_at: null, expires_at: null },
    ]);

    expect(model.syncedCount).toBe(0);
    expect(model.pendingLabel).toBeNull();
    expect(model.sourceSummary).toBe("Journal source is currently unavailable");
  });
});
