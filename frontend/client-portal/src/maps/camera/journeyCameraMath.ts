/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure arc-length path geometry and smooth camera kinematics ported from
 * bilawalsidhu/gods-eye-view cameraMotion / cockpitMath / cockpitLook patterns.
 *
 * Zero Cesium dependency so kinematics and trajectory math can be verified cleanly
 * in Vitest unit suites and shared across Story Playback and Trail Cruise.
 */

const EARTH_RADIUS_M = 6_371_000;
const TWO_PI = Math.PI * 2;
const DEG_TO_RAD = Math.PI / 180;
const RAD_TO_DEG = 180 / Math.PI;
const METERS_PER_LAT_DEG = 111_320;
const MIN_ARC_VERTEX_SEPARATION_M = 0.5;

export type LngLat = [number, number];

export type ArcLengthPath = {
  coords: LngLat[];
  cumulativeM: number[];
  totalLengthM: number;
};

export type CameraPoseRad = {
  lng: number;
  lat: number;
  altM: number;
  headingRad: number;
  pitchRad: number;
  rollRad?: number;
};

export type ArcLengthSample = {
  coord: LngLat;
  distanceM: number;
  progress: number;
  segmentIndex: number;
  fraction: number;
};

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

/** WGS84 Haversine distance in meters between two [lng, lat] points. */
export function haversineMetersLngLat(a: LngLat, b: LngLat): number {
  const dLat = (b[1] - a[1]) * DEG_TO_RAD;
  const dLng = (b[0] - a[0]) * DEG_TO_RAD;
  const lat1 = a[1] * DEG_TO_RAD;
  const lat2 = b[1] * DEG_TO_RAD;
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(Math.max(0, h))));
}

/**
 * Deduplicate sub-0.5m polyline jitter and build cumulative arc-length table
 * so camera flights move in real-world meters/sec rather than vertex-index rate.
 */
export function buildArcLengthPath(rawCoords: LngLat[]): ArcLengthPath {
  if (rawCoords.length === 0) {
    return { coords: [], cumulativeM: [], totalLengthM: 0 };
  }
  if (rawCoords.length === 1) {
    return { coords: [rawCoords[0]], cumulativeM: [0], totalLengthM: 0 };
  }

  const coords: LngLat[] = [rawCoords[0]];
  const cumulativeM: number[] = [0];

  for (let i = 1; i < rawCoords.length - 1; i += 1) {
    const pt = rawCoords[i];
    const prev = coords[coords.length - 1];
    const dist = haversineMetersLngLat(prev, pt);
    if (dist >= MIN_ARC_VERTEX_SEPARATION_M) {
      coords.push(pt);
      cumulativeM.push(cumulativeM[cumulativeM.length - 1] + dist);
    }
  }

  const lastRaw = rawCoords[rawCoords.length - 1];
  const prevKept = coords[coords.length - 1];
  const lastDist = haversineMetersLngLat(prevKept, lastRaw);
  if (lastDist >= MIN_ARC_VERTEX_SEPARATION_M) {
    coords.push(lastRaw);
    cumulativeM.push(cumulativeM[cumulativeM.length - 1] + lastDist);
  } else if (coords.length >= 2) {
    // Preserve exact terminal coordinate without introducing a degenerate tiny segment
    const prior = coords[coords.length - 2];
    const priorCum = cumulativeM[cumulativeM.length - 2];
    coords[coords.length - 1] = lastRaw;
    cumulativeM[cumulativeM.length - 1] = priorCum + haversineMetersLngLat(prior, lastRaw);
  }

  return {
    coords,
    cumulativeM,
    totalLengthM: cumulativeM[cumulativeM.length - 1] ?? 0,
  };
}

/** Sample coordinate along an ArcLengthPath at a given distance in meters. */
export function sampleArcLengthPath(path: ArcLengthPath, distanceM: number): ArcLengthSample {
  const count = path.coords.length;
  if (count === 0) {
    return { coord: [0, 0], distanceM: 0, progress: 0, segmentIndex: 0, fraction: 0 };
  }
  if (count === 1 || path.totalLengthM <= 0) {
    return { coord: path.coords[0], distanceM: 0, progress: 0, segmentIndex: 0, fraction: 0 };
  }

  const d = clamp(distanceM, 0, path.totalLengthM);
  if (d <= 0) {
    return { coord: path.coords[0], distanceM: 0, progress: 0, segmentIndex: 0, fraction: 0 };
  }
  if (d >= path.totalLengthM) {
    const lastSeg = count - 2;
    return {
      coord: path.coords[count - 1],
      distanceM: path.totalLengthM,
      progress: 1,
      segmentIndex: lastSeg,
      fraction: 1,
    };
  }

  // Binary search for segmentIndex such that cumulativeM[idx] <= d <= cumulativeM[idx + 1]
  let low = 0;
  let high = count - 2;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (path.cumulativeM[mid] <= d) {
      low = mid;
    } else {
      high = mid - 1;
    }
  }

  const segStart = path.cumulativeM[low];
  const segEnd = path.cumulativeM[low + 1];
  const segLen = segEnd - segStart;
  const fraction = segLen > 1e-6 ? clamp((d - segStart) / segLen, 0, 1) : 0;
  const p0 = path.coords[low];
  const p1 = path.coords[low + 1];

  return {
    coord: [p0[0] + (p1[0] - p0[0]) * fraction, p0[1] + (p1[1] - p0[1]) * fraction],
    distanceM: d,
    progress: d / path.totalLengthM,
    segmentIndex: low,
    fraction,
  };
}

/**
 * Sample smoothed compass bearing (radians, [0, 2*PI), 0 = North, PI/2 = East)
 * looking ahead `lookAheadM` meters along the arc-length path.
 */
export function sampleLookAheadBearingRad(
  path: ArcLengthPath,
  distanceM: number,
  lookAheadM = 550,
): number | null {
  if (path.coords.length < 2 || path.totalLengthM <= 0) return null;

  const d = clamp(distanceM, 0, path.totalLengthM);
  const aheadDist = Math.min(path.totalLengthM, d + Math.max(10, lookAheadM));

  let fromCoord: LngLat;
  let toCoord: LngLat;
  if (aheadDist - d >= 1) {
    fromCoord = sampleArcLengthPath(path, d).coord;
    toCoord = sampleArcLengthPath(path, aheadDist).coord;
  } else {
    const backDist = Math.max(0, d - Math.max(10, lookAheadM));
    fromCoord = sampleArcLengthPath(path, backDist).coord;
    toCoord = sampleArcLengthPath(path, d).coord;
  }

  const cosLat = Math.max(0.2, Math.cos(fromCoord[1] * DEG_TO_RAD));
  const dLng = (toCoord[0] - fromCoord[0]) * cosLat;
  const dLat = toCoord[1] - fromCoord[1];
  if (Math.hypot(dLng, dLat) <= 1e-9) {
    return null;
  }
  return normalizeRadians(Math.atan2(dLng, dLat));
}

/**
 * Locate the nearest distance along `path` at or after `minDistanceM`
 * so story progression stays monotonic forward. Falls back to global nearest
 * if no forward candidates exist.
 */
export function findNearestArcDistanceM(
  path: ArcLengthPath,
  target: LngLat,
  minDistanceM = 0,
): number {
  if (path.coords.length === 0) return 0;

  let bestDistSq = Infinity;
  let bestArcM = -1;
  const cosLat = Math.max(0.2, Math.cos(target[1] * DEG_TO_RAD));

  for (let i = 0; i < path.coords.length; i += 1) {
    if (path.cumulativeM[i] < minDistanceM) continue;
    const pt = path.coords[i];
    const dLng = (pt[0] - target[0]) * cosLat;
    const dLat = pt[1] - target[1];
    const dSq = dLng * dLng + dLat * dLat;
    if (dSq < bestDistSq) {
      bestDistSq = dSq;
      bestArcM = path.cumulativeM[i];
    }
  }

  if (bestArcM >= 0) {
    return bestArcM;
  }

  // Fallback global search when minDistanceM exceeds path.totalLengthM
  let globalBestSq = Infinity;
  let globalArcM = 0;
  for (let i = 0; i < path.coords.length; i += 1) {
    const pt = path.coords[i];
    const dLng = (pt[0] - target[0]) * cosLat;
    const dLat = pt[1] - target[1];
    const dSq = dLng * dLng + dLat * dLat;
    if (dSq < globalBestSq) {
      globalBestSq = dSq;
      globalArcM = path.cumulativeM[i];
    }
  }
  return globalArcM;
}

/** Normalize an angle in radians to [0, 2*PI). */
export function normalizeRadians(rad: number): number {
  const mod = rad % TWO_PI;
  return mod < 0 ? mod + TWO_PI : mod;
}

/** Signed shortest angular difference (toRad - fromRad) in [-PI, PI]. */
export function shortestAngleDeltaRad(fromRad: number, toRad: number): number {
  let delta = (toRad - fromRad) % TWO_PI;
  if (delta > Math.PI) delta -= TWO_PI;
  if (delta < -Math.PI) delta += TWO_PI;
  return delta;
}

/**
 * Rate-limited shortest-arc turn step (ported from gods-eye-view slewHeading).
 * Eliminates road-kink twitching and 0/360 wraparound spins.
 */
export function slewAngleRad(currentRad: number, targetRad: number, maxStepRad: number): number {
  const delta = shortestAngleDeltaRad(currentRad, targetRad);
  const stepCap = Math.max(0, Math.min(Math.PI, maxStepRad));
  if (Math.abs(delta) <= stepCap) {
    return normalizeRadians(targetRad);
  }
  return normalizeRadians(currentRad + Math.sign(delta) * stepCap);
}

/** Frame-rate independent exponential smoothing toward `target`. */
export function smoothExp(current: number, target: number, ratePerSec: number, dtSec: number): number {
  const alpha = 1 - Math.exp(-Math.max(0, ratePerSec) * Math.max(0, dtSec));
  return current + (target - current) * alpha;
}

/** Cubic ease-in-out curve for clamped t in [0, 1]. */
export function easeInOutCubic(t: number): number {
  const u = clamp(t, 0, 1);
  return u < 0.5 ? 4 * u * u * u : 1 - ((-2 * u + 2) ** 3) / 2;
}

/** Quintic C2 smootherstep (zero velocity and zero acceleration at endpoints). */
export function smootherstep(t: number): number {
  const u = clamp(t, 0, 1);
  return u * u * u * (u * (u * 6 - 15) + 10);
}

/**
 * Ported from gods-eye-view `easeCockpitLift`:
 * Smoothly eases toward desired clearance over terrain while enforcing the hard
 * safety clearance floor immediately so rising ridges are never clipped and
 * coarse DEM/3D-tile LOD swaps never cause vertical camera pops.
 */
export function easeAltitudeLift(
  currentAltM: number | null,
  groundFloorM: number,
  targetClearanceM: number,
  minSafetyClearanceM: number,
  maxRateMps: number,
  dtSec: number,
): number {
  const targetAlt = groundFloorM + targetClearanceM;
  const hardFloor = groundFloorM + minSafetyClearanceM;

  if (currentAltM == null || !Number.isFinite(currentAltM)) {
    return Math.max(targetAlt, hardFloor);
  }

  const maxStep = Math.max(0.5, maxRateMps * Math.max(0, dtSec));
  const diff = targetAlt - currentAltM;
  const stepped =
    Math.abs(diff) <= maxStep ? targetAlt : currentAltM + Math.sign(diff) * maxStep;

  return Math.max(stepped, hardFloor);
}

/**
 * Exponential smoothing for cockpit relative look-around (yaw/pitch degrees).
 * Ported from gods-eye-view `easeLook` (default tau = 60ms).
 */
export function easeLookAngles(
  current: { yawDeg: number; pitchDeg: number },
  target: { yawDeg: number; pitchDeg: number },
  dtMs: number,
  tauMs = 60,
): { yawDeg: number; pitchDeg: number } {
  const effectiveTau = Math.max(1, tauMs);
  const alpha = 1 - Math.exp(-Math.max(0, dtMs) / effectiveTau);
  return {
    yawDeg: current.yawDeg + (target.yawDeg - current.yawDeg) * alpha,
    pitchDeg: current.pitchDeg + (target.pitchDeg - current.pitchDeg) * alpha,
  };
}

/**
 * Distance-calibrated story flight duration so safari transfers glide naturally
 * rather than racing 40km in 2 seconds.
 */
export function computeBeatFlightDurationSec(legDistanceM: number, playbackSpeed: number): number {
  const speed = Math.max(0.25, playbackSpeed);
  const km = Math.max(0, legDistanceM) / 1000;
  const baseSec = km < 2 ? 3.8 : Math.min(10.5, 3.8 + Math.sqrt(km) * 1.15);
  return clamp(baseSec / speed, 2.0, 16.0);
}

export type BeatDirectorDirective = {
  stop_id?: string;
  hover_agl_m?: number;
  beat_agl_m?: number;
  pitch_deg?: number;
  look_ahead_m?: number;
  dwell_ms?: number;
  pace_multiplier?: number;
  camera_cue?: string;
};

export type TerrainFlightProfile = {
  archetype?: "alpine" | "river_gorge" | "savannah_plains" | "coastal_lake";
  min_elev_m?: number;
  max_elev_m?: number;
  relief_m?: number;
  recommended_overview_agl_m?: number;
  recommended_beat_agl_m?: number;
  recommended_cruise_agl_m?: number;
  recommended_cruise_speed_mps?: number;
  recommended_pitch_deg?: number;
  flight_director?: {
    source?: string;
    director_summary?: string;
    beats?: BeatDirectorDirective[];
  } | null;
};

export function computeAdaptiveLookAheadM(
  terrainProfile: TerrainFlightProfile | null | undefined,
  legSpanM: number,
  beatPlan?: BeatDirectorDirective | null,
): number {
  if (typeof beatPlan?.look_ahead_m === "number" && Number.isFinite(beatPlan.look_ahead_m)) {
    return clamp(beatPlan.look_ahead_m, 200, 1800);
  }
  const arch = terrainProfile?.archetype;
  if (arch === "river_gorge") return clamp(Math.max(260, legSpanM * 0.06), 240, 620);
  if (arch === "alpine") return clamp(Math.max(420, legSpanM * 0.09), 380, 950);
  return clamp(Math.max(580, legSpanM * 0.05), 520, 1600);
}

/**
 * Constant real-world meters/sec bush-plane cruise speed calibrated to keep
 * ground flow buttery smooth and imagery tiles crisp (capped <= 125 m/s at 1.0x).
 */
export function computeCruiseSpeedMps(
  totalLengthM: number,
  playbackSpeed: number,
  terrainProfile?: TerrainFlightProfile | null,
): number {
  const profiled = terrainProfile?.recommended_cruise_speed_mps;
  const baseMps =
    typeof profiled === "number" && Number.isFinite(profiled) && profiled > 0
      ? clamp(profiled, 22, 125)
      : clamp(totalLengthM / 280, 32, 115);
  return baseMps * Math.max(0.1, playbackSpeed);
}

/**
 * Dynamically scale flight altitude and 3rd-person standoff with ground speed
 * and terrain archetype so rivers stay intimate, mountains clear ridges, and plains glide smoothly.
 */
export function computeCruiseFlightEnvelope(
  speedMps: number,
  perspective: "chase" | "cockpit",
  terrainProfile?: TerrainFlightProfile | null,
): {
  craftAglM: number;
  minSafetyAglM: number;
  standoffDistM: number;
  heightAboveCraftM: number;
  pitchDeg: number;
} {
  const speedFactor = clamp((speedMps - 28) / 90, 0, 1);
  const arch = terrainProfile?.archetype;
  const profiledAgl = terrainProfile?.recommended_cruise_agl_m;
  const baseCruiseAgl =
    typeof profiledAgl === "number" && Number.isFinite(profiledAgl) && profiledAgl > 0
      ? clamp(profiledAgl, 120, 480)
      : arch === "river_gorge"
        ? 185
        : arch === "alpine"
          ? 275
          : 260;

  if (perspective === "cockpit") {
    return {
      craftAglM: Math.round(Math.max(120, baseCruiseAgl * 0.65 + speedFactor * 95)),
      minSafetyAglM: arch === "alpine" ? 110 : 85,
      standoffDistM: 0,
      heightAboveCraftM: 0,
      pitchDeg: -9,
    };
  }
  const basePitch =
    typeof terrainProfile?.recommended_pitch_deg === "number"
      ? clamp(terrainProfile.recommended_pitch_deg, -34, -18)
      : arch === "river_gorge"
        ? -24
        : arch === "alpine"
          ? -27
          : -22;
  return {
    craftAglM: Math.round(baseCruiseAgl + speedFactor * 110),
    minSafetyAglM: arch === "alpine" ? 150 : 100,
    standoffDistM: Math.round((arch === "river_gorge" ? 360 : 480) + speedFactor * 260),
    heightAboveCraftM: Math.round((arch === "river_gorge" ? 140 : 185) + speedFactor * 110),
    pitchDeg: basePitch,
  };
}

/**
 * Smooth milestone velocity shaping: decelerates before an unvisited stop,
 * holds during witness dwell, and smoothly accelerates back to cruise speed.
 */
export function computeMilestoneSpeedFactor(
  distToNextMilestoneM: number | null,
  dwellRemainingSec: number,
  postDwellElapsedSec: number,
): number {
  if (dwellRemainingSec > 0) {
    return 0;
  }

  const rampOut = 0.18 + 0.82 * smootherstep(clamp(postDwellElapsedSec / 1.2, 0, 1));
  if (distToNextMilestoneM == null || !Number.isFinite(distToNextMilestoneM)) {
    return rampOut;
  }

  const approachZoneM = 450;
  if (distToNextMilestoneM >= approachZoneM) {
    return rampOut;
  }

  const rampIn = 0.25 + 0.75 * smootherstep(clamp(distToNextMilestoneM / approachZoneM, 0, 1));
  return Math.min(rampOut, rampIn);
}

/** Offset a [lng, lat] coordinate by east/north meters in the local ENU tangent plane. */
export function offsetLngLatMeters(
  lng: number,
  lat: number,
  eastM: number,
  northM: number,
): LngLat {
  const cosLat = Math.max(0.2, Math.cos(lat * DEG_TO_RAD));
  return [lng + eastM / (METERS_PER_LAT_DEG * cosLat), lat + northM / METERS_PER_LAT_DEG];
}

/**
 * Third-person chase camera trailing behind and above the flying craft
 * with subtle aerodynamic roll banking into turns.
 */
export function computeThirdPersonChasePose(params: {
  craftLng: number;
  craftLat: number;
  craftAltM: number;
  headingRad: number;
  turnRateRadPerSec: number;
  standoffDistM?: number;
  heightAboveCraftM?: number;
  pitchDeg?: number;
}): CameraPoseRad {
  const {
    craftLng,
    craftLat,
    craftAltM,
    headingRad,
    turnRateRadPerSec,
    standoffDistM = 680,
    heightAboveCraftM = 280,
    pitchDeg = -22,
  } = params;

  const eastM = -Math.sin(headingRad) * standoffDistM;
  const northM = -Math.cos(headingRad) * standoffDistM;
  const [lng, lat] = offsetLngLatMeters(craftLng, craftLat, eastM, northM);

  return {
    lng,
    lat,
    altM: craftAltM + heightAboveCraftM,
    headingRad: normalizeRadians(headingRad),
    pitchRad: pitchDeg * DEG_TO_RAD,
    rollRad: clamp(-turnRateRadPerSec * 0.24, -0.12, 0.12),
  };
}

/**
 * Stabilized first-person cockpit pose mounted just ahead of the craft origin
 * with optional relative yaw/pitch look-around angles.
 */
export function computeFirstPersonCockpitPose(params: {
  craftLng: number;
  craftLat: number;
  craftAltM: number;
  headingRad: number;
  lookYawDeg?: number;
  lookPitchDeg?: number;
  forwardOffsetM?: number;
  basePitchDeg?: number;
}): CameraPoseRad {
  const {
    craftLng,
    craftLat,
    craftAltM,
    headingRad,
    lookYawDeg = 0,
    lookPitchDeg = 0,
    forwardOffsetM = 8,
    basePitchDeg = -7,
  } = params;

  const eastM = Math.sin(headingRad) * forwardOffsetM;
  const northM = Math.cos(headingRad) * forwardOffsetM;
  const [lng, lat] = offsetLngLatMeters(craftLng, craftLat, eastM, northM);

  const clampedPitchDeg = clamp(basePitchDeg + lookPitchDeg, -45, 25);

  return {
    lng,
    lat,
    altM: craftAltM,
    headingRad: normalizeRadians(headingRad + lookYawDeg * DEG_TO_RAD),
    pitchRad: clampedPitchDeg * DEG_TO_RAD,
    rollRad: 0,
  };
}

/**
 * True trail-following camera hover glide from `fromPose` -> curved corridor -> `toPose`.
 * When `craftLng`, `craftLat`, and `craftHeadingRad` are provided along the route
 * spline, the camera hovers behind the terrain-clamped trail point and slews cleanly
 * through bends so every biome (river gorge, alpine ridge, or 150km savannah)
 * stays right over the trail like the Rwenzori summit flight.
 */
export function computeStoryCorridorCameraPose(params: {
  fromPose: CameraPoseRad;
  toPose: CameraPoseRad;
  craftGroundM: number;
  rawT: number;
  legDistanceM: number;
  craftLng?: number;
  craftLat?: number;
  craftHeadingRad?: number;
  terrainProfile?: TerrainFlightProfile | null;
  beatPlan?: BeatDirectorDirective | null;
}): CameraPoseRad {
  const {
    fromPose,
    toPose,
    craftGroundM,
    rawT,
    legDistanceM,
    craftLng,
    craftLat,
    craftHeadingRad,
    terrainProfile = null,
    beatPlan = null,
  } = params;

  const sanitizedFrom: CameraPoseRad = {
    lng: fromPose.lng,
    lat: fromPose.lat,
    altM: clamp(fromPose.altM, Math.max(180, craftGroundM + 180), 42_000),
    headingRad: normalizeRadians(fromPose.headingRad),
    pitchRad: clamp(fromPose.pitchRad, -85 * DEG_TO_RAD, -14 * DEG_TO_RAD),
    rollRad: 0,
  };

  const t = clamp(rawT, 0, 1);
  if (t <= 0) {
    return sanitizedFrom;
  }
  if (t >= 1) {
    return {
      ...toPose,
      headingRad: normalizeRadians(toPose.headingRad),
      pitchRad: clamp(toPose.pitchRad, -85 * DEG_TO_RAD, -14 * DEG_TO_RAD),
      rollRad: 0,
    };
  }

  // Trail-following hover mode: keep the camera anchored behind & above the active trail point.
  if (
    typeof craftLng === "number" &&
    Number.isFinite(craftLng) &&
    typeof craftLat === "number" &&
    Number.isFinite(craftLat) &&
    typeof craftHeadingRad === "number" &&
    Number.isFinite(craftHeadingRad)
  ) {
    const arch = terrainProfile?.archetype;
    const baseHoverAgl =
      typeof beatPlan?.hover_agl_m === "number" && Number.isFinite(beatPlan.hover_agl_m)
        ? clamp(beatPlan.hover_agl_m, 180, 1400)
        : arch === "river_gorge"
          ? 270
          : arch === "coastal_lake"
            ? 340
            : arch === "alpine"
              ? 520
              : 580;

    const hoverPitchDeg =
      typeof beatPlan?.pitch_deg === "number" && Number.isFinite(beatPlan.pitch_deg)
        ? clamp(beatPlan.pitch_deg, -36, -18)
        : typeof terrainProfile?.recommended_pitch_deg === "number"
          ? clamp(terrainProfile.recommended_pitch_deg, -36, -18)
          : arch === "alpine"
            ? -29
            : arch === "river_gorge"
              ? -25
              : -26;

    const w = smootherstep(t);
    const gentleLiftM = Math.min(340, Math.max(0, legDistanceM) * 0.008) * Math.sin(Math.PI * w);
    const hoverAglM = baseHoverAgl + gentleLiftM;
    const hoverPitchRad = hoverPitchDeg * DEG_TO_RAD;
    const absPitchRad = clamp(Math.abs(hoverPitchRad), 0.28, 1.2);
    const hoverStandoffM = (hoverAglM / Math.tan(absPitchRad)) * 1.06;

    const [hoverLng, hoverLat] = offsetLngLatMeters(
      craftLng,
      craftLat,
      -Math.sin(craftHeadingRad) * hoverStandoffM,
      -Math.cos(craftHeadingRad) * hoverStandoffM,
    );
    const trailHoverPose: CameraPoseRad = {
      lng: hoverLng,
      lat: hoverLat,
      altM: Math.max(240, craftGroundM + hoverAglM),
      headingRad: normalizeRadians(craftHeadingRad),
      pitchRad: hoverPitchRad,
      rollRad: 0,
    };

    const blendIn = smootherstep(clamp(t / 0.18, 0, 1));
    const blendOut = smootherstep(clamp((t - 0.80) / 0.20, 0, 1));

    const lerpPose = (a: CameraPoseRad, b: CameraPoseRad, k: number): CameraPoseRad => {
      const hDelta = shortestAngleDeltaRad(a.headingRad, b.headingRad);
      return {
        lng: a.lng + (b.lng - a.lng) * k,
        lat: a.lat + (b.lat - a.lat) * k,
        altM: a.altM + (b.altM - a.altM) * k,
        headingRad: normalizeRadians(a.headingRad + hDelta * k),
        pitchRad: a.pitchRad + (b.pitchRad - a.pitchRad) * k,
        rollRad: 0,
      };
    };

    const entered = lerpPose(sanitizedFrom, trailHoverPose, blendIn);
    const finalTarget: CameraPoseRad = {
      ...toPose,
      headingRad: normalizeRadians(toPose.headingRad),
      pitchRad: clamp(toPose.pitchRad, -85 * DEG_TO_RAD, -14 * DEG_TO_RAD),
      rollRad: 0,
    };
    const pose = lerpPose(entered, finalTarget, blendOut);
    return {
      ...pose,
      altM: clamp(pose.altM, Math.max(200, craftGroundM + 170), 42_000),
      pitchRad: clamp(pose.pitchRad, -82 * DEG_TO_RAD, -14 * DEG_TO_RAD),
    };
  }

  const w = smootherstep(t);
  const headingDelta = shortestAngleDeltaRad(sanitizedFrom.headingRad, toPose.headingRad);
  const targetPitch = clamp(toPose.pitchRad, -85 * DEG_TO_RAD, -14 * DEG_TO_RAD);

  const arcLiftM = clamp(Math.max(0, legDistanceM) * 0.08, 220, 3200) * Math.sin(Math.PI * w);
  const baseAltM = sanitizedFrom.altM + (toPose.altM - sanitizedFrom.altM) * w;
  const altM = clamp(baseAltM + arcLiftM, Math.max(320, craftGroundM + 260), 16_000);

  const linearPitchRad = sanitizedFrom.pitchRad + (targetPitch - sanitizedFrom.pitchRad) * w;
  const apexPitchRad = -38 * DEG_TO_RAD;
  const apexWeight = 0.35 * Math.sin(Math.PI * w);
  const pitchRad = clamp(
    linearPitchRad + (apexPitchRad - linearPitchRad) * apexWeight,
    -82 * DEG_TO_RAD,
    -14 * DEG_TO_RAD,
  );

  return {
    lng: sanitizedFrom.lng + (toPose.lng - sanitizedFrom.lng) * w,
    lat: sanitizedFrom.lat + (toPose.lat - sanitizedFrom.lat) * w,
    altM,
    headingRad: normalizeRadians(sanitizedFrom.headingRad + headingDelta * w),
    pitchRad,
    rollRad: 0,
  };
}

/**
 * Compute universal overview framing for ANY corridor anywhere on Earth
 * (km-scale walk, 35km mountain trek, or 400km overland circuit).
 */
export function computeCorridorAutoFraming(
  coords: LngLat[],
  terrainProfile?: TerrainFlightProfile | null,
): {
  centerLng: number;
  centerLat: number;
  spanM: number;
  overviewHeightM: number;
  headingDeg: number;
  pitchDeg: number;
} {
  if (coords.length === 0) {
    return {
      centerLng: 34.83,
      centerLat: -2.33,
      spanM: 12_000,
      overviewHeightM: 4_500,
      headingDeg: 16,
      pitchDeg: -38,
    };
  }

  let minLng = Infinity;
  let maxLng = -Infinity;
  let minLat = Infinity;
  let maxLat = -Infinity;
  for (const [lng, lat] of coords) {
    if (lng < minLng) minLng = lng;
    if (lng > maxLng) maxLng = lng;
    if (lat < minLat) minLat = lat;
    if (lat > maxLat) maxLat = lat;
  }

  const centerLng = (minLng + maxLng) / 2;
  const centerLat = (minLat + maxLat) / 2;
  const spanM =
    coords.length >= 2 ? haversineMetersLngLat([minLng, minLat], [maxLng, maxLat]) : 0;

  let axisDeg = 0;
  if (coords.length >= 2) {
    const first = coords[0];
    const last = coords[coords.length - 1];
    const cosLat = Math.max(0.2, Math.cos(centerLat * DEG_TO_RAD));
    let dLng = (last[0] - first[0]) * cosLat;
    let dLat = last[1] - first[1];
    if (Math.hypot(dLng, dLat) <= 1e-4) {
      // Closed-loop or out-and-back route: align overview camera toward the farthest vertex
      let bestDistSq = 0;
      for (let i = 1; i < coords.length; i += 1) {
        const candDLng = (coords[i][0] - first[0]) * cosLat;
        const candDLat = coords[i][1] - first[1];
        const distSq = candDLng * candDLng + candDLat * candDLat;
        if (distSq > bestDistSq) {
          bestDistSq = distSq;
          dLng = candDLng;
          dLat = candDLat;
        }
      }
    }
    if (Math.hypot(dLng, dLat) > 1e-6) {
      axisDeg = radToDeg(normalizeRadians(Math.atan2(dLng, dLat)));
    }
  }

  const headingDeg = (axisDeg + 16) % 360;
  const profiledOverview = terrainProfile?.recommended_overview_agl_m;
  const arch = terrainProfile?.archetype;
  const maxOverviewCap = arch === "river_gorge" ? 3_800 : arch === "alpine" ? 5_800 : 8_800;
  const rawOverview =
    typeof profiledOverview === "number" && Number.isFinite(profiledOverview) && profiledOverview > 0
      ? profiledOverview
      : coords.length >= 2 && spanM > 50
        ? spanM * 0.42
        : 3_600;
  const overviewHeightM = clamp(rawOverview, 1_600, maxOverviewCap);

  return {
    centerLng,
    centerLat,
    spanM,
    overviewHeightM,
    headingDeg,
    pitchDeg: arch === "river_gorge" ? -32 : -38,
  };
}

/**
 * Route-aligned beat framing that places the active stop & upcoming corridor in
 * the open upper-center of the viewport, clear of slim bottom & left-edge HUD panes.
 */
export function computeAutoBeatPose(params: {
  path: ArcLengthPath | null;
  stopDistM: number;
  stopLng: number;
  stopLat: number;
  groundM: number;
  nextLegDistM: number;
  fallbackHeadingDeg?: number;
  pitchDeg?: number;
  standoffFactor?: number;
  terrainProfile?: TerrainFlightProfile | null;
  beatPlan?: BeatDirectorDirective | null;
}): CameraPoseRad {
  const {
    path,
    stopDistM,
    stopLng,
    stopLat,
    groundM,
    nextLegDistM,
    fallbackHeadingDeg = 0,
    pitchDeg = -28,
    standoffFactor = 1.16,
    terrainProfile = null,
    beatPlan = null,
  } = params;

  let baseHeadingRad = degToRad(fallbackHeadingDeg);
  if (path && path.totalLengthM > 0) {
    const lookAheadM = computeAdaptiveLookAheadM(terrainProfile, nextLegDistM, beatPlan);
    const bearing = sampleLookAheadBearingRad(path, stopDistM, lookAheadM);
    if (bearing !== null) {
      baseHeadingRad = bearing;
    }
  }

  const headingRad = normalizeRadians(baseHeadingRad + degToRad(14));
  const profiledBeat = terrainProfile?.recommended_beat_agl_m;
  const arch = terrainProfile?.archetype;
  const maxBeatAgl = arch === "river_gorge" ? 680 : arch === "alpine" ? 1450 : 1550;
  const beatOverride = beatPlan?.beat_agl_m;
  const aglM =
    typeof beatOverride === "number" && Number.isFinite(beatOverride) && beatOverride > 0
      ? clamp(beatOverride, 240, maxBeatAgl)
      : typeof profiledBeat === "number" && Number.isFinite(profiledBeat) && profiledBeat > 0
        ? clamp(
            nextLegDistM > 0 ? Math.max(profiledBeat * 0.8, Math.min(maxBeatAgl, nextLegDistM * 0.08)) : profiledBeat,
            320,
            maxBeatAgl,
          )
        : nextLegDistM > 0
          ? clamp(nextLegDistM * 0.08, 420, maxBeatAgl)
          : 820;
  const effectivePitch = beatPlan?.pitch_deg ?? terrainProfile?.recommended_pitch_deg ?? pitchDeg;
  const safePitchDeg = clamp(effectivePitch, -75, -18);
  const pitchRad = degToRad(safePitchDeg);
  const absPitchRad = clamp(Math.abs(pitchRad), 0.28, 1.3);
  const groundDistM = (aglM / Math.tan(absPitchRad)) * standoffFactor;

  const [camLng, camLat] = offsetLngLatMeters(
    stopLng,
    stopLat,
    -Math.sin(headingRad) * groundDistM,
    -Math.cos(headingRad) * groundDistM,
  );

  return {
    lng: camLng,
    lat: camLat,
    altM: groundM + aglM,
    headingRad,
    pitchRad,
    rollRad: 0,
  };
}

export function radToDeg(rad: number): number {
  return rad * RAD_TO_DEG;
}

export function degToRad(deg: number): number {
  return deg * DEG_TO_RAD;
}
