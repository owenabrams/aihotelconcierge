import { describe, expect, it } from "vitest";
import { EntityTelemetryBuffer, interpolateAngleDeg } from "../telemetry/telemetryInterpolator";
import { interpolateAngleDeg as angleUtil } from "../telemetry/telemetryInterpolator";

describe("interpolateAngleDeg", () => {
  it("interpolates across 0/360 wrap without spinning 350 degrees", () => {
    // From 350 deg to 10 deg, shortest delta is +20 deg clockwise
    const midpoint = interpolateAngleDeg(350, 10, 0.5);
    expect(midpoint).toBeCloseTo(0, 1);
  });

  it("interpolates normal angles directly", () => {
    const angle = interpolateAngleDeg(30, 90, 0.5);
    expect(angle).toBeCloseTo(60, 1);
  });
});

describe("EntityTelemetryBuffer", () => {
  it("buffers fixes and interpolates position 20s behind wall clock", () => {
    const buffer = new EntityTelemetryBuffer(20_000);
    const t0 = 1_000_000;

    buffer.addFix({
      timestampMs: t0,
      longitude: 35.0,
      latitude: -1.5,
      altitudeM: 1600,
      headingDeg: 90,
      speedKmh: 40,
    });

    buffer.addFix({
      timestampMs: t0 + 30_000,
      longitude: 35.1,
      latitude: -1.5,
      altitudeM: 1620,
      headingDeg: 90,
      speedKmh: 40,
    });

    // At t0 + 35_000, render time is (t0 + 35_000 - 20_000) = t0 + 15_000 (halfway between t0 and t0 + 30_000)
    const evaluated = buffer.evaluate(t0 + 35_000);
    expect(evaluated).not.toBeNull();
    expect(evaluated!.longitude).toBeCloseTo(35.05, 3);
    expect(evaluated!.latitude).toBeCloseTo(-1.5, 3);
    expect(evaluated!.altitudeM).toBeCloseTo(1610, 1);
    expect(evaluated!.isExtrapolated).toBe(false);
    expect(evaluated!.isStale).toBe(false);
  });

  it("dead reckons with velocity when feed is delayed", () => {
    const buffer = new EntityTelemetryBuffer(20_000);
    const t0 = 1_000_000;

    buffer.addFix({
      timestampMs: t0,
      longitude: 35.0,
      latitude: -1.5,
      altitudeM: 1600,
      headingDeg: 0, // Heading North
      speedKmh: 60,
    });

    // Evaluate 30 seconds after fix render time (extrapolation mode)
    const evaluated = buffer.evaluate(t0 + 20_000 + 10_000);
    expect(evaluated).not.toBeNull();
    expect(evaluated!.isExtrapolated).toBe(true);
    expect(evaluated!.latitude).toBeGreaterThan(-1.5); // Should have progressed north
  });

  it("marks contact as stale after 60s without fix", () => {
    const buffer = new EntityTelemetryBuffer(20_000);
    const t0 = 1_000_000;

    buffer.addFix({
      timestampMs: t0,
      longitude: 35.0,
      latitude: -1.5,
      altitudeM: 1600,
      headingDeg: 0,
    });

    const evaluated = buffer.evaluate(t0 + 20_000 + 70_000);
    expect(evaluated).not.toBeNull();
    expect(evaluated!.isStale).toBe(true);
    expect(evaluated!.isExtrapolated).toBe(false);
  });
});
