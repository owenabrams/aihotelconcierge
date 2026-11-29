import { describe, expect, it } from "vitest";
import { clampAboveSurface, exportSurfaceElevation, resolvePlacement, type SurfaceContext } from "../entities/placement";
import type { MapEntity } from "../entities/entityModel";

function entity(type: MapEntity["type"], overrides: Partial<MapEntity> = {}): MapEntity {
  return {
    id: "entity-1",
    type,
    source: "own_gps",
    position: { latitude: -1.4, longitude: 31.1, altitudeM: null, altitudeBasis: "unknown" },
    observedAt: "2026-09-24T10:00:00Z",
    accuracyM: 10,
    headingDeg: null,
    context: {},
    modelId: null,
    visibility: "self",
    ...overrides,
  };
}

const groundSupport: SurfaceContext = { rendererSupportsGroundClamp: true, waterLevelM: null, photorealProvider: false };

describe("resolvePlacement", () => {
  it("clamps ground entities where the renderer supports it", () => {
    for (const type of ["person", "safari_vehicle", "bicycle"] as const) {
      const placement = resolvePlacement(entity(type), groundSupport);
      expect(placement.mode).toBe("terrain_clamped");
      expect(placement.displayOnly).toBe(true);
    }
  });

  it("labels photoreal alignment display-only", () => {
    const placement = resolvePlacement(entity("person"), { ...groundSupport, photorealProvider: true });
    expect(placement.mode).toBe("terrain_clamped");
    expect(placement.disclosure).toContain("display only");
  });

  it("floats ground entities over mesh gaps and unsupported terrain, never underground", () => {
    const gappy = resolvePlacement(entity("person"), { ...groundSupport, surfaceUnreliable: true });
    expect(gappy.mode).toBe("floating_disclosed");
    expect(gappy.disclosure).toContain("not underground");
    expect(resolvePlacement(entity("person"), { ...groundSupport, rendererSupportsGroundClamp: false }).mode).toBe("floating_disclosed");
  });

  it("places boats on the approved water datum or floats them disclosed — never the land mesh", () => {
    expect(resolvePlacement(entity("boat"), groundSupport).mode).toBe("floating_disclosed");
    const water = resolvePlacement(entity("boat"), { ...groundSupport, waterLevelM: 1000, waterApproximate: true });
    expect(water.mode).toBe("water_surface");
    expect(water.heightM).toBe(1000);
    expect(water.disclosure).toContain("Approximate water surface");
  });

  it("never clamps balloons to the ground: measured, authored, or disclosed", () => {
    const measured = resolvePlacement(entity("balloon", { position: { latitude: -1.4, longitude: 31.1, altitudeM: 850, altitudeBasis: "measured_msl" } }), groundSupport);
    expect(measured.mode).toBe("measured_altitude");
    expect(measured.heightM).toBe(850);
    const authored = resolvePlacement(entity("balloon", { position: { latitude: -1.4, longitude: 31.1, altitudeM: 800, altitudeBasis: "authored" } }), groundSupport);
    expect(authored.mode).toBe("authored_altitude");
    expect(authored.disclosure).toContain("not a measured flight");
    const unknown = resolvePlacement(entity("balloon"), groundSupport);
    expect(unknown.mode).toBe("floating_disclosed");
    for (const decision of [measured, authored, unknown]) {
      expect(decision.mode).not.toBe("terrain_clamped");
    }
  });

  it("never returns an underground height", () => {
    expect(clampAboveSurface(-5, 900)).toBe(900);
    expect(clampAboveSurface(950, 900)).toBe(950);
    expect(clampAboveSurface(950, null)).toBe(950);
  });
});

describe("elevation export guard", () => {
  it("refuses to persist or export sampled surface elevation", () => {
    expect(() => exportSurfaceElevation()).toThrow(/never persisted, exported/);
  });
});
