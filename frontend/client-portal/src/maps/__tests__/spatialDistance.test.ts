import { describe, expect, it } from "vitest";
import {
  calculateHaversineDistanceKm,
  calculateBearingDeg,
  getCompassDirection,
  formatDistance,
} from "../hud/spatialDistance";
import { getEyeLevelOffsetM } from "../camera/cockpitController";

describe("spatialDistance", () => {
  it("calculates great-circle distance accurately", () => {
    // Nairobi (-1.2921, 36.8219) to Maasai Mara (-1.482, 35.122) ~ 190 km
    const dist = calculateHaversineDistanceKm(-1.2921, 36.8219, -1.482, 35.122);
    expect(dist).toBeGreaterThan(180);
    expect(dist).toBeLessThan(200);
  });

  it("calculates compass bearing and cardinal direction", () => {
    // Due North
    const bearingNorth = calculateBearingDeg(0, 36, 1, 36);
    expect(bearingNorth).toBeCloseTo(0, 1);
    expect(getCompassDirection(bearingNorth)).toBe("N");

    // Due East
    const bearingEast = calculateBearingDeg(0, 36, 0, 37);
    expect(bearingEast).toBeCloseTo(90, 1);
    expect(getCompassDirection(bearingEast)).toBe("E");
  });

  it("formats distance strings gracefully", () => {
    expect(formatDistance(0.45)).toBe("450 m");
    expect(formatDistance(14.23)).toBe("14.2 km");
  });
});

describe("cockpitController", () => {
  it("resolves correct human eye level vs vehicle offsets", () => {
    expect(getEyeLevelOffsetM("person")).toBe(1.8);
    expect(getEyeLevelOffsetM("safari_vehicle")).toBe(2.4);
    expect(getEyeLevelOffsetM("balloon")).toBe(50.0);
    expect(getEyeLevelOffsetM("bicycle")).toBe(1.6);
  });
});
