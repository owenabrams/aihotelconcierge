/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Universal auto-framing: any journey anywhere on Earth must frame itself from
 * geometry alone, with the active stop ahead of the camera (upper-center of
 * the viewport) and no region presets.
 */

import { describe, expect, it } from "vitest";
import {
  buildArcLengthPath,
  computeAutoBeatPose,
  computeCorridorAutoFraming,
  haversineMetersLngLat,
  normalizeRadians,
  radToDeg,
  type LngLat,
} from "../camera/journeyCameraMath";
import {
  createCraftMarkerSvg,
  createGliderChevronSvg,
  createTrailHeadPuckSvg,
} from "../trails/progressiveTrail";

function bearingDeg(from: LngLat, to: LngLat): number {
  const cosLat = Math.cos((from[1] * Math.PI) / 180);
  return radToDeg(normalizeRadians(Math.atan2((to[0] - from[0]) * cosLat, to[1] - from[1])));
}

function angleDiffDeg(a: number, b: number): number {
  const d = Math.abs(((a - b + 540) % 360) - 180);
  return d;
}

// Westbound mountain trek (Rwenzori-like), northbound river run (Jinja-like),
// an Arctic walk and a southern-hemisphere / western-hemisphere route.
const ROUTES: Record<string, LngLat[]> = {
  westboundTrek: [
    [30.02, 0.34],
    [29.98, 0.35],
    [29.94, 0.37],
    [29.9, 0.38],
    [29.87, 0.39],
  ],
  northboundRiver: [
    [33.2, 0.42],
    [33.19, 0.48],
    [33.18, 0.53],
    [33.16, 0.6],
  ],
  arcticWalk: [
    [15.6, 78.2],
    [15.7, 78.22],
    [15.85, 78.25],
  ],
  patagonia: [
    [-73.1, -50.95],
    [-73.05, -51.0],
    [-72.98, -51.05],
  ],
};

describe("computeCorridorAutoFraming", () => {
  it("centers on the bbox and scales height with span for every route", () => {
    for (const [name, coords] of Object.entries(ROUTES)) {
      const f = computeCorridorAutoFraming(coords);
      const lngs = coords.map((c) => c[0]);
      const lats = coords.map((c) => c[1]);
      expect(f.centerLng, name).toBeGreaterThanOrEqual(Math.min(...lngs));
      expect(f.centerLng, name).toBeLessThanOrEqual(Math.max(...lngs));
      expect(f.centerLat, name).toBeGreaterThanOrEqual(Math.min(...lats));
      expect(f.centerLat, name).toBeLessThanOrEqual(Math.max(...lats));
      expect(f.overviewHeightM, name).toBeGreaterThanOrEqual(3200);
      expect(f.overviewHeightM, name).toBeLessThanOrEqual(36_000);
      expect(f.pitchDeg, name).toBeLessThan(-14);
      expect(Number.isFinite(f.headingDeg), name).toBe(true);
    }
  });

  it("looks along the route axis (not a fixed 195 / 0 preset)", () => {
    const west = computeCorridorAutoFraming(ROUTES.westboundTrek);
    const north = computeCorridorAutoFraming(ROUTES.northboundRiver);
    const westAxis = bearingDeg(ROUTES.westboundTrek[0], ROUTES.westboundTrek[ROUTES.westboundTrek.length - 1]);
    const northAxis = bearingDeg(ROUTES.northboundRiver[0], ROUTES.northboundRiver[ROUTES.northboundRiver.length - 1]);
    expect(angleDiffDeg(west.headingDeg, westAxis)).toBeLessThan(25);
    expect(angleDiffDeg(north.headingDeg, northAxis)).toBeLessThan(25);
    expect(angleDiffDeg(west.headingDeg, north.headingDeg)).toBeGreaterThan(45);
  });

  it("falls back safely for empty and single-point journeys", () => {
    const empty = computeCorridorAutoFraming([]);
    expect(Number.isFinite(empty.centerLat)).toBe(true);
    const single = computeCorridorAutoFraming([[36.8, -1.3]]);
    expect(single.centerLng).toBeCloseTo(36.8, 6);
    expect(single.centerLat).toBeCloseTo(-1.3, 6);
    expect(single.overviewHeightM).toBeGreaterThan(0);
  });

  it("aligns closed-loop or out-and-back routes along outbound corridor instead of 16 deg North", () => {
    const outboundAndReturnLoop: LngLat[] = [
      [30.025, 0.3486],
      [29.965, 0.3595],
      [29.915, 0.375],
      [29.8719, 0.3855],
      [29.915, 0.375],
      [29.965, 0.3595],
      [30.025, 0.3486],
    ];
    const framing = computeCorridorAutoFraming(outboundAndReturnLoop);
    const outboundAxis = bearingDeg(outboundAndReturnLoop[0], outboundAndReturnLoop[3]);
    expect(angleDiffDeg(framing.headingDeg, outboundAxis)).toBeLessThan(25);
    expect(angleDiffDeg(framing.headingDeg, 16)).toBeGreaterThan(45);
  });
});

describe("computeAutoBeatPose", () => {
  it("places the camera behind the stop, looking forward along the route", () => {
    for (const [name, coords] of Object.entries(ROUTES)) {
      const path = buildArcLengthPath(coords);
      const stopIdx = 1;
      const stop = coords[stopIdx];
      const stopDistM = path.cumulativeM[stopIdx];
      const pose = computeAutoBeatPose({
        path,
        stopDistM,
        stopLng: stop[0],
        stopLat: stop[1],
        groundM: 1500,
        nextLegDistM: path.cumulativeM[stopIdx + 1] - stopDistM,
      });
      const routeBearing = bearingDeg(stop, coords[stopIdx + 1]);
      const headingDeg = radToDeg(pose.headingRad);
      // Heading follows the route (with a gentle oblique offset), never sideways/backwards.
      expect(angleDiffDeg(headingDeg, routeBearing), name).toBeLessThan(40);
      // Camera sits behind the stop: the stop is ahead of the camera along its heading.
      const camToStop = bearingDeg([pose.lng, pose.lat], stop);
      expect(angleDiffDeg(camToStop, headingDeg), name).toBeLessThan(5);
      expect(pose.altM, name).toBeGreaterThan(1500 + 400);
      expect(pose.pitchRad, name).toBeLessThan(0);
      // Generous standoff so the stop projects in the upper-middle of the frame.
      const groundDistM = haversineMetersLngLat([pose.lng, pose.lat], stop);
      const aglM = pose.altM - 1500;
      expect(groundDistM / (aglM / Math.tan(Math.abs(pose.pitchRad))), name).toBeGreaterThan(1.1);
    }
  });

  it("gives consecutive beats a monotonic, non-spinning heading on a steady route", () => {
    const coords = ROUTES.westboundTrek;
    const path = buildArcLengthPath(coords);
    const headings: number[] = [];
    for (let i = 0; i < coords.length - 1; i += 1) {
      const pose = computeAutoBeatPose({
        path,
        stopDistM: path.cumulativeM[i],
        stopLng: coords[i][0],
        stopLat: coords[i][1],
        groundM: 3000,
        nextLegDistM: path.cumulativeM[i + 1] - path.cumulativeM[i],
      });
      headings.push(radToDeg(pose.headingRad));
    }
    for (let i = 1; i < headings.length; i += 1) {
      expect(angleDiffDeg(headings[i], headings[i - 1])).toBeLessThan(45);
    }
  });

  it("uses the fallback heading when no path is available", () => {
    const pose = computeAutoBeatPose({
      path: null,
      stopDistM: 0,
      stopLng: 36.8,
      stopLat: -1.3,
      groundM: 1600,
      nextLegDistM: 0,
      fallbackHeadingDeg: 90,
    });
    expect(angleDiffDeg(radToDeg(pose.headingRad), 104)).toBeLessThan(1);
    expect(Number.isFinite(pose.lng) && Number.isFinite(pose.lat)).toBe(true);
  });
});

describe("trail head markers", () => {
  const decode = (uri: string) => decodeURIComponent(uri.replace(/^data:image\/svg\+xml[^,]*,/, ""));

  it("renders a beacon puck and a chevron as SVG data URIs with no airplane or emoji", () => {
    for (const uri of [createTrailHeadPuckSvg(), createGliderChevronSvg()]) {
      expect(uri.startsWith("data:image/svg+xml")).toBe(true);
      const svg = decode(uri);
      expect(svg).toContain("<svg");
      expect(svg.toLowerCase()).not.toContain("plane");
      expect(/\p{Extended_Pictographic}/u.test(svg)).toBe(false);
    }
  });

  it("maps craft variants onto the new markers", () => {
    expect(createCraftMarkerSvg("vehicle")).toBe(createTrailHeadPuckSvg());
    expect(createCraftMarkerSvg("plane")).toBe(createGliderChevronSvg());
  });
});
