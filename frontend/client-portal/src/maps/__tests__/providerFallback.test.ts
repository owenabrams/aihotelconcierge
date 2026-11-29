import { describe, expect, it } from "vitest";
import { effectiveProvider } from "../providers/fallback";
import type { ImmersiveMapConfig } from "../providers/config";

const config: ImmersiveMapConfig = {
  revision: "one", immersiveEnabled: true,
  precedence: ["google-photoreal-direct", "mapbox-satellite", "osm-standard"],
  sources: [
    { sourceId: "google-photoreal-direct", enabled: true, health: "quota_limited", reason: "Daily budget reached", allowedTerrain: ["ellipsoid"] },
    { sourceId: "mapbox-satellite", enabled: true, health: "ready", reason: null, allowedTerrain: ["mapbox-dem", "ellipsoid"] },
    { sourceId: "osm-standard", enabled: true, health: "ready", reason: null, allowedTerrain: ["ellipsoid"] },
  ],
};

describe("effectiveProvider", () => {
  it("does not bypass a quota-limited Google source and falls back once", () => {
    expect(effectiveProvider(config, "google-photoreal-direct")?.sourceId).toBe("mapbox-satellite");
  });
  it("honors a usable requested source", () => {
    expect(effectiveProvider(config, "osm-standard")?.sourceId).toBe("osm-standard");
  });
});
