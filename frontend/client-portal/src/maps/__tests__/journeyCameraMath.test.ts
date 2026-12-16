/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it } from "vitest";
import {
  buildArcLengthPath,
  computeAutoBeatPose,
  computeBeatFlightDurationSec,
  computeCorridorAutoFraming,
  computeCruiseFlightEnvelope,
  computeCruiseSpeedMps,
  computeFirstPersonCockpitPose,
  computeMilestoneSpeedFactor,
  computeStoryCorridorCameraPose,
  computeThirdPersonChasePose,
  degToRad,
  easeAltitudeLift,
  easeLookAngles,
  findNearestArcDistanceM,
  haversineMetersLngLat,
  radToDeg,
  sampleArcLengthPath,
  sampleLookAheadBearingRad,
  shortestAngleDeltaRad,
  slewAngleRad,
  type CameraPoseRad,
  type LngLat,
} from "../camera/journeyCameraMath";
import { createCraftMarkerSvg, sliceTrailByDistance } from "../trails/progressiveTrail";

describe("journeyCameraMath", () => {
  it("deduplicates sub-0.5m jitter and samples constant distance along uneven vertex density", () => {
    // Cluster 6 points tightly in the first ~10m, then one huge sparse segment ~11.1 km East
    const raw: LngLat[] = [
      [34.8, -2.3],
      [34.800001, -2.3], // ~0.11m duplicate (<0.5m) -> dropped
      [34.800015, -2.3], // ~1.6m -> kept
      [34.800016, -2.3], // ~0.11m duplicate (<0.5m) -> dropped
      [34.80005, -2.3], // ~3.9m -> kept
      [34.9, -2.3], // ~11.1 km East
    ];

    const path = buildArcLengthPath(raw);
    expect(path.coords.length).toBe(4);
    expect(path.totalLengthM).toBeGreaterThan(10_500);

    // Sampling at 25%, 50%, 75% moves linearly in real-world meters despite clustered vertices
    const s25 = sampleArcLengthPath(path, path.totalLengthM * 0.25);
    const s50 = sampleArcLengthPath(path, path.totalLengthM * 0.5);
    const s75 = sampleArcLengthPath(path, path.totalLengthM * 0.75);

    const leg1M = haversineMetersLngLat(path.coords[0], s25.coord);
    const leg2M = haversineMetersLngLat(s25.coord, s50.coord);
    const leg3M = haversineMetersLngLat(s50.coord, s75.coord);

    expect(leg1M).toBeCloseTo(path.totalLengthM * 0.25, -1);
    expect(leg2M).toBeCloseTo(path.totalLengthM * 0.25, -1);
    expect(leg3M).toBeCloseTo(path.totalLengthM * 0.25, -1);

    const bearing = sampleLookAheadBearingRad(path, path.totalLengthM * 0.5, 400);
    expect(bearing).not.toBeNull();
    // Moving East along equator => bearing ~ 90 deg (PI/2)
    expect(bearing!).toBeCloseTo(Math.PI / 2, 1);
  });

  it("computes shortest-arc heading delta and rate-limited slew across 350deg -> 10deg", () => {
    const from = degToRad(350);
    const to = degToRad(10);
    const delta = shortestAngleDeltaRad(from, to);
    expect(delta).toBeCloseTo(degToRad(20), 6);

    const slewed = slewAngleRad(from, to, degToRad(5));
    expect(slewed).toBeCloseTo(degToRad(355), 6);

    const arrived = slewAngleRad(degToRad(355), to, degToRad(20));
    expect(arrived).toBeCloseTo(to, 6);
  });

  it("enforces hard minimum ground clearance immediately while rate-limiting gentle vertical glides", () => {
    // Smooth descent/ascent when safely above hard floor is bounded by maxRateMps * dt
    const steppedUp = easeAltitudeLift(1500, 1400, 180, 85, 40, 0.5); // target 1580, max step 20
    expect(steppedUp).toBeCloseTo(1520, 6);

    // Sudden mountain cliff spike pushes groundFloor + minSafety above 1520 => immediately snaps to safe floor
    const cliffSafe = easeAltitudeLift(1520, 1500, 180, 85, 40, 0.5); // hardFloor = 1585
    expect(cliffSafe).toBe(1585);
  });

  it("calibrates beat flight duration and self-calibrating mountain/river/plains cruise envelopes", () => {
    const shortSec = computeBeatFlightDurationSec(1000, 1);
    const longSec = computeBeatFlightDurationSec(36_000, 1);
    const halfSpeedLongSec = computeBeatFlightDurationSec(36_000, 0.5);

    expect(shortSec).toBeCloseTo(3.8, 2);
    expect(longSec).toBeGreaterThan(8.0);
    expect(longSec).toBeLessThanOrEqual(10.5);
    expect(halfSpeedLongSec).toBeCloseTo(16.0, 2);

    // Scenic bush-plane speed calibrated <= 125 m/s at 1.0x so Google 3D Tiles remain crisp
    expect(computeCruiseSpeedMps(28_000, 1)).toBeCloseTo(28_000 / 280, 1);
    expect(computeCruiseSpeedMps(600_000, 1)).toBe(115);

    const riverEnv = computeCruiseFlightEnvelope(30, "chase", {
      archetype: "river_gorge",
      recommended_cruise_agl_m: 190,
    });
    const alpineEnv = computeCruiseFlightEnvelope(52, "chase", {
      archetype: "alpine",
      recommended_cruise_agl_m: 280,
    });
    expect(riverEnv.craftAglM).toBeLessThan(alpineEnv.craftAglM);
    expect(riverEnv.standoffDistM).toBeLessThan(alpineEnv.standoffDistM);

    const cockpitEnv = computeCruiseFlightEnvelope(70, "cockpit", {
      archetype: "savannah_plains",
      recommended_cruise_agl_m: 300,
    });
    expect(cockpitEnv.craftAglM).toBeGreaterThanOrEqual(120);
    expect(cockpitEnv.standoffDistM).toBe(0);

    expect(computeMilestoneSpeedFactor(null, 1.5, 0)).toBe(0);
    expect(computeMilestoneSpeedFactor(1000, 0, 2.0)).toBeCloseTo(1.0, 3);
    expect(computeMilestoneSpeedFactor(100, 0, 2.0)).toBeLessThan(0.6);
  });

  it("computes third-person chase behind craft with banking roll and smooth cockpit look", () => {
    // Craft flying due North (heading = 0) at lat -2, lng 35, alt 2000m
    const chase = computeThirdPersonChasePose({
      craftLng: 35.0,
      craftLat: -2.0,
      craftAltM: 2000,
      headingRad: 0,
      turnRateRadPerSec: 0.25,
      standoffDistM: 640,
      heightAboveCraftM: 250,
      pitchDeg: -21,
    });

    // Standoff behind craft flying North => camera sits South (lat < -2.0) and higher
    expect(chase.lat).toBeLessThan(-2.0);
    expect(chase.lng).toBeCloseTo(35.0, 5);
    expect(chase.altM).toBe(2250);
    expect(chase.rollRad).toBeLessThan(0);
    expect(Math.abs(chase.rollRad!)).toBeLessThanOrEqual(0.12);

    const cockpit = computeFirstPersonCockpitPose({
      craftLng: 35.0,
      craftLat: -2.0,
      craftAltM: 2000,
      headingRad: 0,
      lookYawDeg: 30,
      lookPitchDeg: -5,
    });
    expect(cockpit.lat).toBeGreaterThan(-2.0);
    expect(cockpit.headingRad).toBeCloseTo(degToRad(30), 5);
    expect(cockpit.rollRad).toBe(0);

    const smoothedLook = easeLookAngles({ yawDeg: 0, pitchDeg: 0 }, { yawDeg: 20, pitchDeg: -10 }, 60, 60);
    expect(smoothedLook.yawDeg).toBeCloseTo(20 * (1 - Math.exp(-1)), 4);
  });

  it("glides monotonically with gentle zenith arc and outer-space clamping in computeStoryCorridorCameraPose", () => {
    const fromPose: CameraPoseRad = {
      lng: 34.8,
      lat: -2.35,
      altM: 4200,
      headingRad: degToRad(20),
      pitchRad: degToRad(-42),
      rollRad: 0,
    };
    const toPose: CameraPoseRad = {
      lng: 35.05,
      lat: -1.55,
      altM: 2400,
      headingRad: degToRad(195),
      pitchRad: degToRad(-28),
      rollRad: 0,
    };

    const atStart = computeStoryCorridorCameraPose({
      fromPose,
      toPose,
      craftGroundM: 1400,
      rawT: 0,
      legDistanceM: 40_000,
    });
    expect(atStart).toEqual(fromPose);

    const atMid = computeStoryCorridorCameraPose({
      fromPose,
      toPose,
      craftGroundM: 1450,
      rawT: 0.5,
      legDistanceM: 120_000,
    });
    // Lifts gently to panoramic zenith over a 120km leg while staying crisp for 3D tiles
    expect(atMid.altM).toBeGreaterThan(5_000);
    expect(atMid.altM).toBeLessThanOrEqual(16_000);
    expect(atMid.pitchRad).toBeLessThanOrEqual(degToRad(-14));
    expect(atMid.rollRad).toBe(0);

    // Outer-space high altitude & skyward pitch on entry are clamped cleanly
    const spaceGuard = computeStoryCorridorCameraPose({
      fromPose: { lng: 33.1, lat: 0.5, altM: 450_000, headingRad: 0, pitchRad: degToRad(15), rollRad: 0.5 },
      toPose,
      craftGroundM: 1200,
      rawT: 0,
      legDistanceM: 10_000,
    });
    expect(spaceGuard.altM).toBeLessThanOrEqual(42_000);
    expect(spaceGuard.pitchRad).toBeLessThanOrEqual(degToRad(-14));
    expect(spaceGuard.rollRad).toBe(0);

    const atEnd = computeStoryCorridorCameraPose({
      fromPose,
      toPose,
      craftGroundM: 1430,
      rawT: 1,
      legDistanceM: 40_000,
    });
    expect(atEnd).toEqual(toPose);
  });

  it("maintains zero 360-degree spins across multi-beat transitions on alpine, river-gorge, and new guest loop routes", () => {
    const rwenzoriAscent: LngLat[] = [
      [30.025, 0.3486],
      [29.988, 0.354],
      [29.965, 0.3595],
      [29.915, 0.375],
      [29.892, 0.38],
      [29.878, 0.384],
      [29.8745, 0.385],
      [29.8719, 0.3855],
    ];
    // Includes 0/360 boundary crossing & tight meanders
    const hairpinRiverGorge: LngLat[] = [
      [33.1636, 0.4841],
      [33.14, 0.51],
      [33.088, 0.545],
      [33.095, 0.562],
      [33.0645, 0.575],
      [33.0505, 0.617],
    ];
    // New guest closed-loop safari across North/West/South/East legs (0/360 wrap test)
    const guestLoopExpedition: LngLat[] = [
      [34.82, -2.44],
      [34.83, -2.25],
      [34.78, -2.18],
      [34.74, -2.31],
      [34.82, -2.44],
    ];

    for (const [label, coords] of [
      ["rwenzori", rwenzoriAscent],
      ["riverGorge", hairpinRiverGorge],
      ["guestLoop", guestLoopExpedition],
    ] as const) {
      const path = buildArcLengthPath(coords);
      const framing = computeCorridorAutoFraming(coords);
      let prevPose: CameraPoseRad = {
        lng: framing.centerLng,
        lat: framing.centerLat,
        altM: 2200 + framing.overviewHeightM,
        headingRad: degToRad(framing.headingDeg),
        pitchRad: degToRad(framing.pitchDeg),
        rollRad: 0,
      };

      for (let i = 0; i < coords.length; i += 1) {
        const stop = coords[i];
        const stopDistM = findNearestArcDistanceM(path, stop, i === coords.length - 1 ? path.totalLengthM * 0.5 : 0);
        const nextStop = coords[Math.min(coords.length - 1, i + 1)];
        const nextDistM = findNearestArcDistanceM(path, nextStop, stopDistM);
        const nextLegDistM = Math.max(400, nextDistM - stopDistM);
        const targetPose = computeAutoBeatPose({
          path,
          stopDistM,
          stopLng: stop[0],
          stopLat: stop[1],
          groundM: 1800,
          nextLegDistM,
          fallbackHeadingDeg: radToDeg(prevPose.headingRad),
        });

        let totalAbsSweepDeg = 0;
        let maxStepDeg = 0;
        let prevHeadingRad = prevPose.headingRad;
        const steps = 60;
        for (let s = 1; s <= steps; s += 1) {
          const pose = computeStoryCorridorCameraPose({
            fromPose: prevPose,
            toPose: targetPose,
            craftGroundM: 1800,
            rawT: s / steps,
            legDistanceM: nextLegDistM,
          });
          const stepDeg = Math.abs(radToDeg(shortestAngleDeltaRad(prevHeadingRad, pose.headingRad)));
          totalAbsSweepDeg += stepDeg;
          if (stepDeg > maxStepDeg) maxStepDeg = stepDeg;
          prevHeadingRad = pose.headingRad;
        }

        expect(totalAbsSweepDeg, `${label} leg ${i}`).toBeLessThan(180);
        expect(maxStepDeg, `${label} leg ${i}`).toBeLessThan(5);
        prevPose = targetPose;
      }
    }
  });
});

describe("progressiveTrail", () => {
  it("slices visited ribbon & trailing comet cleanly and generates emoji-free craft SVG", () => {
    const path = buildArcLengthPath([
      [34.8, -2.3],
      [34.82, -2.3],
      [34.85, -2.3],
      [34.9, -2.3],
    ]);

    const atZero = sliceTrailByDistance(path, 0, 800);
    expect(atZero.revealDistM).toBe(0);
    expect(atZero.progress).toBe(0);
    expect(atZero.visitedCoords.length).toBe(1);
    expect(atZero.cometCoords.length).toBe(1);

    const midDist = path.totalLengthM * 0.6;
    const atMid = sliceTrailByDistance(path, midDist, 1200);
    expect(atMid.visitedCoords.length).toBeGreaterThanOrEqual(2);
    expect(atMid.cometCoords.length).toBeGreaterThanOrEqual(2);
    const cometSpan = haversineMetersLngLat(
      atMid.cometCoords[0],
      atMid.cometCoords[atMid.cometCoords.length - 1],
    );
    expect(cometSpan).toBeCloseTo(1200, -1);
    expect(atMid.headHeadingRad).toBeCloseTo(Math.PI / 2, 1);

    const planeUri = createCraftMarkerSvg("plane");
    const vehicleUri = createCraftMarkerSvg("vehicle");
    expect(planeUri.startsWith("data:image/svg+xml;charset=UTF-8,")).toBe(true);
    expect(vehicleUri.startsWith("data:image/svg+xml;charset=UTF-8,")).toBe(true);
    expect(planeUri).not.toEqual(vehicleUri);
  });
});
