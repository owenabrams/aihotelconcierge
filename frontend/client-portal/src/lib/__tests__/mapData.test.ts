import { describe, expect, it } from "vitest";

import { filterMappableRecords, mapLabel } from "../mapData";

describe("map projection guards", () => {
  it("keeps only finite WGS84 coordinates", () => {
    expect(filterMappableRecords([
      { id: "valid", lat: -2.1, lng: 34.8 },
      { id: "null", lat: null, lng: 34.8 },
      { id: "bad-lat", lat: 100, lng: 34.8 },
      { id: "bad-lng", lat: -2.1, lng: Number.POSITIVE_INFINITY },
    ]).map(({ id }) => id)).toEqual(["valid"]);
  });

  it("supplies safe labels for nullable catalogue fields", () => {
    expect(mapLabel(null, "Safety notice")).toBe("Safety notice");
    expect(mapLabel("  ", "Lodge")).toBe("Lodge");
    expect(mapLabel("Ranger post")).toBe("Ranger post");
  });
});
