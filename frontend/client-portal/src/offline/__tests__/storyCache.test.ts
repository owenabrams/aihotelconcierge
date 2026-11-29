import { afterEach, describe, expect, it } from "vitest";

import type { JourneyStoryPage } from "../../types";
import { resetDB } from "../db";
import { deleteStorySnapshot, loadStorySnapshot, saveStorySnapshot } from "../storyCache";

const page: JourneyStoryPage = {
  schema_version: "journey_story.v1",
  case_id: "case-story",
  revision: "v1",
  generated_at: "2026-09-24T00:00:00Z",
  trip: { travel_date: null, duration_days: null, trip_ended_at: null, day_basis: "utc" },
  items: [],
  segments: [],
  sources: [],
  next_cursor: null,
};

afterEach(async () => resetDB());

describe("story snapshots", () => {
  it("keeps a case-scoped authorized story with revision metadata", async () => {
    await saveStorySnapshot(page);
    const loaded = await loadStorySnapshot("case-story");
    expect(loaded?.revision).toBe("v1");
    expect(loaded?.payload.case_id).toBe("case-story");
    expect(loaded?.savedAt).toBeTruthy();
  });

  it("can clear a manually removed saved story", async () => {
    await saveStorySnapshot(page);
    await deleteStorySnapshot("case-story");
    await expect(loadStorySnapshot("case-story")).resolves.toBeNull();
  });
});
