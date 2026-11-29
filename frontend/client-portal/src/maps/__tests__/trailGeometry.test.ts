import { describe, expect, it } from "vitest";
import {
  bearingDeg,
  clampTrailForDisplay,
  exportElevationProfile,
  haversineMeters,
  interpolateOverGap,
  segmentLengthMeters,
  simplifyForDisplay,
} from "../trails/trailGeometry";

const A = { latitude: -1.4, longitude: 31.1, at: "2026-09-24T08:00:00Z" };
const B = { latitude: -1.5, longitude: 31.2, at: "2026-09-24T08:00:20Z" };

describe("geometry primitives", () => {
  it("measures plausible distances and bearings", () => {
    const meters = haversineMeters(A, B);
    expect(meters).toBeGreaterThan(14_000);
    expect(meters).toBeLessThan(16_000);
    // Southbound + eastbound → southeast course.
    expect(bearingDeg(A, B)).toBeGreaterThan(110);
    expect(bearingDeg(A, B)).toBeLessThan(160);
    expect(bearingDeg(A, A)).toBe(0);
    expect(segmentLengthMeters([A, B, A])).toBeCloseTo(meters * 2, 0);
  });
});

describe("bounded interpolation", () => {
  it("interpolates only within short validated gaps", () => {
    const mid = interpolateOverGap(A, B, Date.parse("2026-09-24T08:00:10Z"));
    expect(mid?.estimated).toBe(true);
    expect(mid?.latitude).toBeCloseTo(-1.45, 6);
  });

  it("refuses long gaps, out-of-order and missing timestamps", () => {
    const longA = { ...A, at: "2026-09-24T08:00:00Z" };
    const longB = { ...B, at: "2026-09-24T09:00:00Z" };
    expect(interpolateOverGap(longA, longB, Date.parse("2026-09-24T08:30:00Z"))).toBeNull();
    expect(interpolateOverGap(B, A, Date.parse("2026-09-24T08:00:30Z"))).toBeNull();
    expect(interpolateOverGap({ latitude: 1, longitude: 2, at: null }, B, Date.parse("2026-09-24T08:00:30Z"))).toBeNull();
    expect(interpolateOverGap(A, B, Date.parse("2026-09-24T09:00:00Z"))).toBeNull();
  });
});

describe("display-only geometry", () => {
  it("simplifies for display without altering recorded positions' order or endpoints", () => {
    const dense = [0, 1, 2, 3, 4, 5].map((step) => ({ latitude: -1.4, longitude: 31.1 + step / 1_000_000, at: null }));
    const simplified = simplifyForDisplay(dense, 50);
    expect(simplified.length).toBeLessThan(dense.length);
    expect(simplified[0]).toEqual(dense[0]);
    expect(simplified[simplified.length - 1]).toEqual(dense[dense.length - 1]);
  });

  it("tessellates display-only heights and never touches recorded positions", () => {
    const sampler = (lat: number) => 1_000 + (lat + 1.5) * 10_000;
    const clamped = clampTrailForDisplay([A, B], sampler);
    expect(clamped).toHaveLength(2);
    expect(clamped[0].displayHeightM).not.toBeNull();
    expect(clamped[0].latitude).toBe(A.latitude); // recorded positions unchanged
    // Renderer-native clamping passes no sampler at all: no heights computed.
    expect(clampTrailForDisplay([A, B], null).every((point) => point.displayHeightM === null)).toBe(true);
  });

  it("keeps mesh gaps honest: a failing sampler yields null, not an invented height", () => {
    const holey = () => null;
    expect(clampTrailForDisplay([A], holey)[0].displayHeightM).toBeNull();
  });

  it("never persists or exports sampled elevation as measured route data", () => {
    expect(() => exportElevationProfile()).toThrow(/never persisted, exported/);
  });
});
