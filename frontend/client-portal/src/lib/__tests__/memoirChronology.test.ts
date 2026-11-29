import { describe, expect, it } from "vitest";

import { locationCue, memoirDayCount, memoirStops } from "../memoirChronology";

const photo = { has_photo: true, url: null };

describe("memoir chronology", () => {
  it("sorts observed memories by their actual timestamps and keeps planned lodges separate", () => {
    const stops = memoirStops([
      { id: "late", captured_at: "2026-07-03T10:00:00Z", note: "Late", lat: null, lng: null, accuracy_m: null, heading_deg: null, photo, location_source: "none", location_discrepancy: false, recorded_by: "client", synced_at: "2026-07-03T10:00:00Z" },
      { id: "early", captured_at: "2026-07-01T09:00:00Z", note: "Early", lat: null, lng: null, accuracy_m: null, heading_deg: null, photo, location_source: "none", location_discrepancy: false, recorded_by: "client", synced_at: "2026-07-01T09:00:00Z" },
    ], [{ id: "stay", name: "Camp", park: "Park", lat: null, lng: null, nights: 2 }], "2026-07-01");
    expect(stops.map((stop) => stop.id)).toEqual(["sighting:early", "lodge:stay", "sighting:late"]);
    expect(stops.find((stop) => stop.id === "lodge:stay")?.kind).toBe("lodge");
  });

  it("uses honest location cues and preserves unknown day groups", () => {
    const stops = memoirStops([{ id: "unknown", captured_at: "not-a-date", note: null, lat: null, lng: null, accuracy_m: null, heading_deg: null, photo, location_source: "none", location_discrepancy: false, recorded_by: "client", synced_at: "" }], [], "2026-07-01");
    expect(stops[0].day).toBeNull();
    expect(locationCue(stops[0])).toBe("Location hidden or not recorded");
    expect(memoirDayCount(null, stops)).toBe(1);
  });
});
