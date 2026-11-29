/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Telemetry interpolator: smooth motion from choppy live data (15-30s intervals).
 *
 * Implements "render one interval behind real time":
 * Buffers fixes and renders at (now - BUFFER_DELAY_MS), interpolating between
 * known fixes with shortest-arc heading interpolation.
 * If updates stall, dead-reckoning projects along velocity with exponential decay.
 */

export type TelemetryFix = {
  timestampMs: number;
  longitude: number;
  latitude: number;
  altitudeM: number | null;
  headingDeg: number | null;
  speedKmh?: number | null;
};

export type InterpolatedState = {
  longitude: number;
  latitude: number;
  altitudeM: number | null;
  headingDeg: number | null;
  isExtrapolated: boolean;
  isStale: boolean;
};

const DEFAULT_BUFFER_DELAY_MS = 20_000;
const MAX_EXTRAPOLATION_MS = 60_000;
const VELOCITY_DECAY_RATE = 0.05; // per second

/** Shortest-arc angular interpolation between two degree angles (0-360). */
export function interpolateAngleDeg(a: number, b: number, t: number): number {
  let diff = ((b - a + 180) % 360) - 180;
  if (diff < -180) diff += 360;
  return (a + diff * t + 360) % 360;
}

export class EntityTelemetryBuffer {
  private fixes: TelemetryFix[] = [];
  private readonly bufferDelayMs: number;

  constructor(bufferDelayMs: number = DEFAULT_BUFFER_DELAY_MS) {
    this.bufferDelayMs = bufferDelayMs;
  }

  /** Ingest a new telemetry fix. Keeps sorted by timestamp. */
  addFix(fix: TelemetryFix): void {
    // Deduplicate identical timestamps
    if (this.fixes.some((f) => f.timestampMs === fix.timestampMs)) return;

    this.fixes.push(fix);
    this.fixes.sort((a, b) => a.timestampMs - b.timestampMs);

    // Evict fixes older than 5 minutes
    const cutoff = fix.timestampMs - 300_000;
    this.fixes = this.fixes.filter((f) => f.timestampMs >= cutoff);
  }

  /**
   * Evaluate the interpolated state at a given wall clock time.
   */
  evaluate(nowMs: number = Date.now()): InterpolatedState | null {
    if (this.fixes.length === 0) return null;

    const renderTime = nowMs - this.bufferDelayMs;
    const latestFix = this.fixes[this.fixes.length - 1];
    const earliestFix = this.fixes[0];

    // If render time is before earliest fix, clamp to earliest fix
    if (renderTime <= earliestFix.timestampMs) {
      return {
        longitude: earliestFix.longitude,
        latitude: earliestFix.latitude,
        altitudeM: earliestFix.altitudeM,
        headingDeg: earliestFix.headingDeg,
        isExtrapolated: false,
        isStale: false,
      };
    }

    // Normal interpolation: find the bounding bracket [prev, next]
    for (let i = 0; i < this.fixes.length - 1; i++) {
      const prev = this.fixes[i];
      const next = this.fixes[i + 1];

      if (renderTime >= prev.timestampMs && renderTime <= next.timestampMs) {
        const span = next.timestampMs - prev.timestampMs;
        const t = span > 0 ? (renderTime - prev.timestampMs) / span : 0;

        const lng = prev.longitude + (next.longitude - prev.longitude) * t;
        const lat = prev.latitude + (next.latitude - prev.latitude) * t;
        const alt =
          prev.altitudeM != null && next.altitudeM != null
            ? prev.altitudeM + (next.altitudeM - prev.altitudeM) * t
            : (next.altitudeM ?? prev.altitudeM);

        const heading =
          prev.headingDeg != null && next.headingDeg != null
            ? interpolateAngleDeg(prev.headingDeg, next.headingDeg, t)
            : (next.headingDeg ?? prev.headingDeg);

        return {
          longitude: lng,
          latitude: lat,
          altitudeM: alt,
          headingDeg: heading,
          isExtrapolated: false,
          isStale: false,
        };
      }
    }

    // Render time is past the latest fix: apply dead reckoning with velocity decay
    const deltaMs = renderTime - latestFix.timestampMs;
    if (deltaMs > MAX_EXTRAPOLATION_MS) {
      return {
        longitude: latestFix.longitude,
        latitude: latestFix.latitude,
        altitudeM: latestFix.altitudeM,
        headingDeg: latestFix.headingDeg,
        isExtrapolated: false,
        isStale: true,
      };
    }

    // Dead reckon using speed and heading if available
    const speedMs = ((latestFix.speedKmh ?? 0) * 1000) / 3600;
    const headingRad = latestFix.headingDeg != null ? (latestFix.headingDeg * Math.PI) / 180 : null;

    if (speedMs > 0.5 && headingRad != null) {
      const deltaSec = deltaMs / 1000;
      // Integrated distance with exponential speed decay: integral of v0 * e^(-k*t) = (v0/k) * (1 - e^(-k*t))
      const distanceM = (speedMs / VELOCITY_DECAY_RATE) * (1 - Math.exp(-VELOCITY_DECAY_RATE * deltaSec));
      
      // Distance to lat/lng delta (WGS84 spherical approximation)
      const latDelta = (distanceM * Math.cos(headingRad)) / 111_320;
      const cosLat = Math.cos((latestFix.latitude * Math.PI) / 180);
      const lngDelta = cosLat !== 0 ? (distanceM * Math.sin(headingRad)) / (111_320 * cosLat) : 0;

      return {
        longitude: latestFix.longitude + lngDelta,
        latitude: latestFix.latitude + latDelta,
        altitudeM: latestFix.altitudeM,
        headingDeg: latestFix.headingDeg,
        isExtrapolated: true,
        isStale: false,
      };
    }

    // Stationary contact past latest fix
    return {
      longitude: latestFix.longitude,
      latitude: latestFix.latitude,
      altitudeM: latestFix.altitudeM,
      headingDeg: latestFix.headingDeg,
      isExtrapolated: false,
      isStale: false,
    };
  }
}
