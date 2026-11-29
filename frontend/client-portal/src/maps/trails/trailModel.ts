/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Trail model with provenance (plan §8 Task 13).
 *
 * Recorded past, estimated gap joins and optional planned forward itinerary
 * use distinct pattern AND text labels — never color alone. Consent-off
 * intervals and long GPS gaps break recorded geometry; a gap becomes an
 * estimated join between its two boundary points only, and no factual
 * continuous trail is ever synthesized across it. Interpolation between
 * validated samples stays bounded (see `trailGeometry`); community trails are
 * context and never the traveler's own path.
 */

export type TrailKind = "recorded" | "estimated" | "planned";

export type TrailPoint = {
  latitude: number;
  longitude: number;
  /** ISO 8601 observation time; null for itinerary/planned points. */
  at: string | null;
  accuracyM: number | null;
  /** Consent state at capture time; omitted consent is treated as off for recorded trails. */
  consentOn: boolean;
};

export type TrailSegment = {
  id: string;
  kind: TrailKind;
  points: TrailPoint[];
  /** True for estimated joins and planned projections, false for recorded GPS. */
  estimated: boolean;
  /** Non-color text label always rendered with the line (tooltip/legend/aria). */
  label: string;
  evidence: "gps" | "gap_join" | "itinerary";
  startedAt: string | null;
  endedAt: string | null;
};

/** Gaps longer than this end a recorded segment and start an estimated join. */
export const MAX_RECORDED_GAP_MS = 30_000;

/**
 * Non-color provenance styling. `dashArray` is a renderer-neutral polyline
 * dash pattern (solid for recorded, dashed for estimated, dotted for planned);
 * `label` carries the textual cue that must accompany every rendering.
 */
export const TRAIL_STYLES: Record<TrailKind, { dashArray: number[] | null; label: string; ariaLabel: string }> = {
  recorded: { dashArray: null, label: "Recorded path", ariaLabel: "Recorded path from your own GPS" },
  estimated: { dashArray: [1.5, 4], label: "Estimated join — gap in signal", ariaLabel: "Estimated join across a gap in recorded signal" },
  planned: { dashArray: [0.5, 4], label: "Planned route — not yet traveled", ariaLabel: "Planned forward route, not yet traveled" },
};

function pointFromInput(input: {
  latitude: number;
  longitude: number;
  at?: string | null;
  accuracyM?: number | null;
  consentOn?: boolean;
}): TrailPoint {
  return {
    latitude: input.latitude,
    longitude: input.longitude,
    at: input.at ?? null,
    accuracyM: input.accuracyM ?? null,
    // Fail closed: a recorded trail needs explicit consent evidence.
    consentOn: input.consentOn === true,
  };
}

export type BuildTrailOptions = {
  /** Called with the case/segment prefix to derive stable segment IDs. */
  idPrefix?: string;
  maxRecordedGapMs?: number;
};

/**
 * Build provenance-true segments from consented recorded samples, ordered by
 * time. Consent-off intervals and gaps beyond `maxRecordedGapMs` break the
 * recorded geometry; each break produces an estimated join containing only the
 * two boundary samples (no invented interior points, no interpolation).
 */
export function buildTrailSegments(
  samples: Array<{
    latitude: number;
    longitude: number;
    at: string | null;
    accuracyM?: number | null;
    consentOn?: boolean;
  }>,
  options: BuildTrailOptions = {},
): TrailSegment[] {
  const idPrefix = options.idPrefix ?? "trail";
  const maxGapMs = options.maxRecordedGapMs ?? MAX_RECORDED_GAP_MS;
  const ordered = samples
    .map(pointFromInput)
    .filter((point) => Number.isFinite(point.latitude) && Number.isFinite(point.longitude))
    .sort((a, b) => {
      const aMs = a.at ? Date.parse(a.at) : Number.NaN;
      const bMs = b.at ? Date.parse(b.at) : Number.NaN;
      if (Number.isFinite(aMs) && Number.isFinite(bMs)) return aMs - bMs;
      return Number.isFinite(aMs) ? -1 : Number.isFinite(bMs) ? 1 : 0;
    });

  const segments: TrailSegment[] = [];
  let current: TrailPoint[] = [];
  let previous: TrailPoint | null = null;
  let joinIndex = 0;
  let recordedIndex = 0;

  const flushRecorded = () => {
    if (current.length < 2) {
      current = [];
      return;
    }
    recordedIndex += 1;
    const style = TRAIL_STYLES.recorded;
    segments.push({
      id: `${idPrefix}-recorded-${recordedIndex}`,
      kind: "recorded",
      points: current,
      estimated: false,
      label: style.label,
      evidence: "gps",
      startedAt: current[0].at,
      endedAt: current[current.length - 1].at,
    });
    current = [];
  };

  for (const point of ordered) {
    // Consent-off intervals break recorded geometry outright.
    if (!point.consentOn) {
      flushRecorded();
      previous = null;
      continue;
    }
    if (previous) {
      const gapMs = point.at && previous.at ? Date.parse(point.at) - Date.parse(previous.at) : Number.NaN;
      if (Number.isFinite(gapMs) && gapMs > maxGapMs) {
        flushRecorded();
        joinIndex += 1;
        const style = TRAIL_STYLES.estimated;
        segments.push({
          id: `${idPrefix}-estimated-${joinIndex}`,
          kind: "estimated",
          points: [previous, point],
          estimated: true,
          label: style.label,
          evidence: "gap_join",
          startedAt: previous.at,
          endedAt: point.at,
        });
      }
    }
    current.push(point);
    previous = point;
  }
  flushRecorded();
  return segments;
}

/**
 * Build the optional planned forward route from the traveler's own booked
 * itinerary. Planned geometry is always labeled as not-yet-traveled, is off by
 * default in the layer toggles, and never includes another person's itinerary.
 */
export function buildPlannedSegment(
  itineraryPoints: Array<{ latitude: number; longitude: number }>,
  options: BuildTrailOptions = {},
): TrailSegment | null {
  const points = itineraryPoints
    .filter((point) => Number.isFinite(point.latitude) && Number.isFinite(point.longitude))
    .map((point) => pointFromInput({ ...point, at: null, consentOn: false }));
  if (points.length < 2) return null;
  const style = TRAIL_STYLES.planned;
  return {
    id: `${options.idPrefix ?? "trail"}-planned-1`,
    kind: "planned",
    points,
    estimated: true,
    label: style.label,
    evidence: "itinerary",
    startedAt: null,
    endedAt: null,
  };
}

/** Convert the server's JourneyStory v1 segments (types.ts) to trail segments. */
export function segmentFromJourneyStory(
  segment: { id: string; kind: TrailKind; coordinates: Array<[number, number]>; started_at: string | null; ended_at: string | null },
): TrailSegment {
  const points: TrailPoint[] = segment.coordinates
    .filter(([longitude, latitude]) => Number.isFinite(latitude) && Number.isFinite(longitude))
    .map(([longitude, latitude]) => ({ latitude, longitude, at: null, accuracyM: null, consentOn: segment.kind === "recorded" }));
  const style = TRAIL_STYLES[segment.kind];
  return {
    id: segment.id,
    kind: segment.kind,
    points,
    estimated: segment.kind !== "recorded",
    label: style.label,
    evidence: segment.kind === "recorded" ? "gps" : segment.kind === "planned" ? "itinerary" : "gap_join",
    startedAt: segment.started_at,
    endedAt: segment.ended_at,
  };
}
