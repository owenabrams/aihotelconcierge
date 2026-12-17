/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { describe, expect, it } from "vitest";

import {
  buildArcLengthPath,
  computeAdaptiveLookAheadM,
  computeAutoBeatPose,
  computeStoryCorridorCameraPose,
  degToRad,
  haversineMetersLngLat,
  sampleArcLengthPath,
  sampleLookAheadBearingRad,
} from "../camera/journeyCameraMath";

describe("True trail-following corridor flight across curved routes and biomes", () => {
  it("hugs a curved 90-degree trail corner instead of cutting across empty wilderness", () => {
    // 90-degree L-shaped trail (~11km East then ~11km North)
    const path = buildArcLengthPath([
      [35.0, -2.0],
      [35.1, -2.0],
      [35.1, -1.9],
    ]);
    const fromPose = computeAutoBeatPose({
      path,
      stopDistM: 0,
      stopLng: 35.0,
      stopLat: -2.0,
      groundM: 1450,
      nextLegDistM: path.totalLengthM,
      terrainProfile: { archetype: "savannah_plains" },
    });
    const toPose = computeAutoBeatPose({
      path,
      stopDistM: path.totalLengthM,
      stopLng: 35.1,
      stopLat: -1.9,
      groundM: 1460,
      nextLegDistM: path.totalLengthM,
      terrainProfile: { archetype: "savannah_plains" },
    });

    const midDistM = path.totalLengthM * 0.5;
    const midTrail = sampleArcLengthPath(path, midDistM);
    const midHeadingRad = sampleLookAheadBearingRad(path, midDistM, 800) ?? 0;

    const midCameraPose = computeStoryCorridorCameraPose({
      fromPose,
      toPose,
      craftGroundM: 1455,
      rawT: 0.5,
      legDistanceM: path.totalLengthM,
      craftLng: midTrail.coord[0],
      craftLat: midTrail.coord[1],
      craftHeadingRad: midHeadingRad,
      terrainProfile: { archetype: "savannah_plains" },
    });

    // Camera should hover near the L-bend corner (~35.1, -2.0) rather than
    // chord-midpoint (35.05, -1.95) which is >5km off the trail!
    const distFromCornerM = haversineMetersLngLat(
      [midCameraPose.lng, midCameraPose.lat],
      midTrail.coord,
    );
    const distFromChordMidM = haversineMetersLngLat(
      [midCameraPose.lng, midCameraPose.lat],
      [35.05, -1.95],
    );
    expect(distFromCornerM).toBeLessThan(2600);
    expect(distFromCornerM).toBeLessThan(distFromChordMidM);
  });

  it("adapts hover height, look-ahead, and beat pose to river_gorge vs alpine vs Gemini beat directives", () => {
    const path = buildArcLengthPath([
      [33.195, 0.422],
      [33.1636, 0.4841],
      [33.0645, 0.575],
    ]);

    expect(computeAdaptiveLookAheadM({ archetype: "river_gorge" }, 12_000)).toBeLessThanOrEqual(620);
    expect(computeAdaptiveLookAheadM({ archetype: "alpine" }, 12_000, { look_ahead_m: 480 })).toBe(480);

    const riverPose = computeAutoBeatPose({
      path,
      stopDistM: 0,
      stopLng: 33.195,
      stopLat: 0.422,
      groundM: 1135,
      nextLegDistM: 8000,
      terrainProfile: { archetype: "river_gorge", recommended_beat_agl_m: 360, recommended_pitch_deg: -25 },
      beatPlan: { beat_agl_m: 320, pitch_deg: -27, look_ahead_m: 350 },
    });

    expect(riverPose.altM).toBeCloseTo(1135 + 320, 1);
    expect(riverPose.pitchRad).toBeCloseTo(degToRad(-27), 4);
  });
});
