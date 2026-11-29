/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Transit-style progressive draped trail slicing & directional craft vector SVG.
 * Mirrors bilawalsidhu/gods-eye-view `contactTrailRenderer.js` two-lane draped
 * ribbon architecture without creating/destroying Cesium entities per frame.
 */

import {
  haversineMetersLngLat,
  sampleArcLengthPath,
  sampleLookAheadBearingRad,
  type ArcLengthPath,
  type LngLat,
} from "../camera/journeyCameraMath";

export type ProgressiveTrailSlice = {
  visitedCoords: LngLat[];
  cometCoords: LngLat[];
  headCoord: LngLat;
  headHeadingRad: number;
  revealDistM: number;
  progress: number;
};

/**
 * Slice an arc-length trail up to `revealDistM` meters for the transit backing/core
 * layers plus a glowing leading comet tail over the most recent traveled window.
 */
export function sliceTrailByDistance(
  path: ArcLengthPath,
  revealDistM: number,
  cometLengthM?: number,
): ProgressiveTrailSlice {
  if (path.coords.length === 0) {
    return {
      visitedCoords: [],
      cometCoords: [],
      headCoord: [0, 0],
      headHeadingRad: 0,
      revealDistM: 0,
      progress: 0,
    };
  }

  if (path.coords.length === 1 || path.totalLengthM <= 0) {
    return {
      visitedCoords: [path.coords[0]],
      cometCoords: [path.coords[0]],
      headCoord: path.coords[0],
      headHeadingRad: 0,
      revealDistM: 0,
      progress: 0,
    };
  }

  const clampedReveal = Math.max(0, Math.min(path.totalLengthM, revealDistM));
  const headSample = sampleArcLengthPath(path, clampedReveal);
  const headCoord = headSample.coord;

  const visitedCoords: LngLat[] = [];
  if (clampedReveal > 0) {
    for (let i = 0; i < path.coords.length; i += 1) {
      if (path.cumulativeM[i] < clampedReveal) {
        visitedCoords.push(path.coords[i]);
      } else {
        break;
      }
    }
    const lastVisited = visitedCoords[visitedCoords.length - 1];
    if (!lastVisited || haversineMetersLngLat(lastVisited, headCoord) >= 0.5) {
      visitedCoords.push(headCoord);
    }
  } else {
    visitedCoords.push(path.coords[0]);
  }

  const effectiveCometM =
    cometLengthM ?? Math.max(600, Math.min(12_000, path.totalLengthM * 0.14));
  const cometStartDistM = Math.max(0, clampedReveal - Math.max(0, effectiveCometM));
  const cometCoords: LngLat[] = [];

  if (clampedReveal > cometStartDistM + 0.5) {
    const startSample = sampleArcLengthPath(path, cometStartDistM);
    cometCoords.push(startSample.coord);

    for (let i = 0; i < path.coords.length; i += 1) {
      const cum = path.cumulativeM[i];
      if (cum > cometStartDistM && cum < clampedReveal) {
        const prev = cometCoords[cometCoords.length - 1];
        if (haversineMetersLngLat(prev, path.coords[i]) >= 0.5) {
          cometCoords.push(path.coords[i]);
        }
      }
    }

    const lastComet = cometCoords[cometCoords.length - 1];
    if (!lastComet || haversineMetersLngLat(lastComet, headCoord) >= 0.5) {
      cometCoords.push(headCoord);
    }
  } else {
    cometCoords.push(headCoord);
  }

  const lookAheadWindowM = Math.max(120, Math.min(600, path.totalLengthM * 0.03));
  const headHeadingRad =
    sampleLookAheadBearingRad(path, clampedReveal, lookAheadWindowM) ?? 0;

  return {
    visitedCoords,
    cometCoords,
    headCoord,
    headHeadingRad,
    revealDistM: clampedReveal,
    progress: clampedReveal / path.totalLengthM,
  };
}

/**
 * Apple Maps / Polarsteps live trail-head beacon puck (clean luminous coral core
 * + white ring + subtle soft outer glow halo). Zero emojis, zero airplanes.
 */
export function createTrailHeadPuckSvg(): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="48" height="48">
  <defs>
    <radialGradient id="puckGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#FF385C" stop-opacity="0.45"/>
      <stop offset="65%" stop-color="#FF385C" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#FF385C" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <circle cx="24" cy="24" r="22" fill="url(#puckGlow)"/>
  <circle cx="24" cy="24" r="10.5" fill="#ffffff" stroke="rgba(28,25,23,0.18)" stroke-width="1.5"/>
  <circle cx="24" cy="24" r="6.8" fill="#d41e42"/>
  <circle cx="24" cy="24" r="2.4" fill="#ffffff" fill-opacity="0.9"/>
</svg>`;
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
}

/**
 * Refined white-rimmed directional chevron pointer (pointing North = 0 rad)
 * used during active 3rd-Person Chase Trail Cruise flight.
 */
export function createGliderChevronSvg(): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="48" height="48">
  <circle cx="24" cy="24" r="20" fill="rgba(255,255,255,0.28)" stroke="rgba(255,255,255,0.8)" stroke-width="1.5"/>
  <path d="M24 8 L36 35 L24 29 L12 35 Z" fill="#d41e42" stroke="#ffffff" stroke-width="2.5" stroke-linejoin="round"/>
</svg>`;
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
}

/**
 * Backwards-compatible marker wrapper mapping "vehicle" to live beacon puck
 * and "plane" to refined directional glider chevron. Zero raw Unicode emojis.
 */
export function createCraftMarkerSvg(variant: "plane" | "vehicle" = "vehicle"): string {
  return variant === "plane" ? createGliderChevronSvg() : createTrailHeadPuckSvg();
}
