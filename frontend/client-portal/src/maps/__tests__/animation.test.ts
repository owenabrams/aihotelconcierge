import { describe, expect, it } from "vitest";
import { deriveMotionStep, interpolatePosition, MAX_INTERPOLATION_GAP_MS, smoothHeading, unwrapHeading } from "../entities/animation";
import type { MapEntity } from "../entities/entityModel";

function entityAt(observedAt: string, overrides: Partial<MapEntity> = {}): MapEntity {
  return {
    id: "entity-1",
    type: "safari_vehicle",
    source: "own_gps",
    position: { latitude: -1.4, longitude: 31.1, altitudeM: null, altitudeBasis: "unknown" },
    observedAt,
    accuracyM: 8,
    headingDeg: 350,
    context: { transport: "safari_vehicle" },
    modelId: null,
    visibility: "self",
    ...overrides,
  };
}

const NOW = Date.parse("2026-09-24T12:00:00Z");

describe("heading presentation", () => {
  it("unwraps across the 0/360 boundary without spinning the long way", () => {
    expect(unwrapHeading(350, 10)).toBe(370);
    expect(unwrapHeading(10, 350)).toBe(-10);
    // Exactly-antipodal delta stays within ±180 (270° and -90° are equivalent).
    expect(Math.abs(unwrapHeading(90, 270) - 90)).toBeLessThanOrEqual(180);
  });

  it("smooths heading changes with a bounded rate", () => {
    expect(smoothHeading(0, 90, 0.25)).toBe(30); // 120°/s * 0.25s
    expect(smoothHeading(0, 20, 1)).toBe(20);
    expect(smoothHeading(350, 10, 0.25)).toBe(370); // shortest arc, unwrapped target
  });
});

describe("motion state", () => {
  it("halts stale live entities instead of dead-reckoning", () => {
    const stale = deriveMotionStep(null, entityAt("2026-09-24T11:57:00Z"), NOW);
    expect(stale.state).toBe("halted_stale");
    expect(stale.interpolated).toBe(false);
    expect(stale.label).toContain("Updates stopped");
  });

  it("animates only between validated samples inside the bounded gap", () => {
    const moving = deriveMotionStep(entityAt("2026-09-24T11:59:50Z"), entityAt("2026-09-24T12:00:05Z"), NOW);
    expect(moving.state).toBe("moving");
    const afterGap = deriveMotionStep(entityAt("2026-09-24T11:00:00Z"), entityAt("2026-09-24T12:00:00Z"), NOW);
    expect(afterGap.state).toBe("idle");
    expect(afterGap.label).toContain("long gap");
  });

  it("derives course over ground from the sample pair when heading is absent", () => {
    const from = entityAt("2026-09-24T11:59:50Z", { headingDeg: null, position: { latitude: -1.4, longitude: 31.1, altitudeM: null, altitudeBasis: "unknown" } });
    const to = entityAt("2026-09-24T12:00:05Z", { headingDeg: null, position: { latitude: -1.4, longitude: 31.2, altitudeM: null, altitudeBasis: "unknown" } });
    const step = deriveMotionStep(from, to, NOW);
    expect(step.headingDeg).not.toBeNull();
    expect(step.headingDeg).toBeGreaterThan(60);
    expect(step.headingDeg).toBeLessThan(120);
  });
});

describe("bounded interpolation", () => {
  it("interpolates inside the bounded gap and marks the result estimated", () => {
    const from = entityAt("2026-09-24T11:59:50Z", { position: { latitude: -1.4, longitude: 31.1, altitudeM: null, altitudeBasis: "unknown" } });
    const to = entityAt("2026-09-24T12:00:10Z", { position: { latitude: -1.5, longitude: 31.2, altitudeM: null, altitudeBasis: "unknown" } });
    const half = interpolatePosition(from, to, Date.parse("2026-09-24T12:00:00Z"));
    expect(half).not.toBeNull();
    expect(half?.estimated).toBe(true);
    expect(half?.latitude).toBeCloseTo(-1.45, 6);
  });

  it("refuses to interpolate across long gaps or invalid timestamps", () => {
    const from = entityAt("2026-09-24T11:00:00Z");
    const to = entityAt("2026-09-24T12:00:00Z");
    expect(Date.parse(to.observedAt as string) - Date.parse(from.observedAt as string)).toBeGreaterThan(MAX_INTERPOLATION_GAP_MS);
    expect(interpolatePosition(from, to, NOW)).toBeNull();
    expect(interpolatePosition(entityAt(null as unknown as string), entityAt("2026-09-24T12:00:00Z"), NOW)).toBeNull();
    const reversed = entityAt("2026-09-24T11:59:00Z");
    expect(interpolatePosition(entityAt("2026-09-24T12:00:00Z"), reversed, Date.parse("2026-09-24T11:59:30Z"))).toBeNull();
  });
});
