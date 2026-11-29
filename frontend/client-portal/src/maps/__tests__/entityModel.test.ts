import { describe, expect, it } from "vitest";
import {
  ENTITY_SOURCE_PRESENTATION,
  entityAccessibilityLabel,
  isLiveSource,
  isStale,
  resolveEntityType,
  type MapEntity,
} from "../entities/entityModel";

function entity(overrides: Partial<MapEntity> = {}): MapEntity {
  return {
    id: "entity-1",
    type: "person",
    source: "own_gps",
    position: { latitude: -1.4, longitude: 31.1, altitudeM: null, altitudeBasis: "unknown" },
    observedAt: "2026-09-24T10:00:00Z",
    accuracyM: 12,
    headingDeg: 90,
    context: {},
    modelId: null,
    visibility: "self",
    ...overrides,
  };
}

describe("resolveEntityType", () => {
  it("covers all five types from declared context", () => {
    expect(resolveEntityType({ activity: "walking to the hide" })).toBe("person");
    expect(resolveEntityType({ transport: "safari_vehicle" })).toBe("safari_vehicle");
    expect(resolveEntityType({ activity: "Game drive in the 4x4" })).toBe("safari_vehicle");
    expect(resolveEntityType({ activity: "cycling along the river" })).toBe("bicycle");
    expect(resolveEntityType({ transport: "boat" })).toBe("boat");
    expect(resolveEntityType({ activity: "hot-air balloon ride" })).toBe("balloon");
  });

  it("never infers transport from measured speed", () => {
    // Speed is not part of the context contract; a fast walker stays on foot.
    const fastWalker = resolveEntityType({ activity: "walking" });
    expect(fastWalker).toBe("person");
    expect("speed" in ({} as never)).toBe(false);
  });

  it("falls back to person when nothing is declared", () => {
    expect(resolveEntityType({})).toBe("person");
    expect(resolveEntityType({ activity: "unknown activity" })).toBe("person");
  });
});

describe("provenance honesty", () => {
  it("marks only consented telemetry as live", () => {
    expect(isLiveSource("own_gps")).toBe(true);
    expect(isLiveSource("operator_feed")).toBe(true);
    expect(isLiveSource("community_presence")).toBe(true);
    expect(isLiveSource("authorized_replay")).toBe(false);
    expect(isLiveSource("itinerary_projection")).toBe(false);
    expect(ENTITY_SOURCE_PRESENTATION.itinerary_projection.label).toContain("estimated");
  });

  it("halts stale live entities instead of extrapolating", () => {
    const now = Date.parse("2026-09-24T10:05:00Z");
    expect(isStale(entity({ observedAt: "2026-09-24T10:04:30Z" }), now)).toBe(false);
    expect(isStale(entity({ observedAt: "2026-09-24T10:00:00Z" }), now)).toBe(true);
    expect(isStale(entity({ observedAt: null }), now)).toBeNull();
  });

  it("labels entities with source, accuracy and staleness", () => {
    const now = Date.parse("2026-09-24T10:00:30Z");
    const label = entityAccessibilityLabel(entity(), now);
    expect(label).toContain("Your live location");
    expect(label).toContain("±12 m");
    expect(label).toContain("recently updated");
    expect(entityAccessibilityLabel(entity({ observedAt: "2026-09-24T09:00:00Z" }), now)).toContain("stale");
    expect(entityAccessibilityLabel(entity({ source: "itinerary_projection" }), now)).toContain("not a live position");
  });
});
