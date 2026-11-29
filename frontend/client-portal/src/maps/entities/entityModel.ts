/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Renderer-neutral safari entity model (plan §8 Task 13).
 *
 * A unified entity carries a stable opaque ID, a type, a provenance source,
 * the observed time/accuracy of its latest authorized sample, vertical
 * datum/altitude status, declared context, an optional model-registry ID and a
 * visibility policy. No engine or provider SDK types belong here.
 *
 * Provenance rules enforced by this module:
 *  - Transport type is chosen from the traveler-selected activity, declared
 *    transport/operator metadata or an authorized measured source only.
 *    Speed is deliberately NOT an input: a slow vehicle is still a vehicle and
 *    a fast walker is still on foot.
 *  - Only consented telemetry sources can ever present as "live". Itinerary
 *    projections and authorized replays are labeled planned/estimated, never
 *    live.
 *  - No identity/ethnicity/gender inference or real-person likeness is derived
 *    from location. Travelers choose an approved neutral representation.
 */

export type EntityType = "person" | "safari_vehicle" | "bicycle" | "boat" | "balloon";

export type EntitySource =
  | "own_gps"
  | "operator_feed"
  | "community_presence"
  | "authorized_replay"
  | "itinerary_projection";

/** Vertical datum/altitude status for placement (see `placement.ts`). */
export type AltitudeBasis = "measured_msl" | "measured_agl" | "authored" | "unknown";

export type EntityVisibility = "self" | "consented_contact" | "operator_published" | "planned_projection";

export type EntityPosition = {
  latitude: number;
  longitude: number;
  /** Meters. Null when the source reported none. */
  altitudeM: number | null;
  altitudeBasis: AltitudeBasis;
};

/** Declared context only — never inferred from measured speed. */
export type EntityContext = {
  /** Traveler-selected activity, e.g. "walk", "game drive", "boat cruise". */
  activity?: string | null;
  /** Declared transport from operator metadata, e.g. "safari_vehicle". */
  transport?: EntityType | string | null;
  /** Neutral approved label, e.g. "You", "Your guide" — never a real likeness. */
  label?: string | null;
  /** Opaque mutual-consent encounter reference for 'We Met Here' logging. */
  encounterRef?: string | null;
  canMeetHere?: boolean;
  elevationM?: number | null;
  sameCircuit?: boolean;
};

export type MapEntity = {
  /** Stable opaque ID. Never a name, phone number or other identity signal. */
  id: string;
  type: EntityType;
  source: EntitySource;
  position: EntityPosition;
  /** Time the sample was observed by its source (ISO 8601), not fetch time. */
  observedAt: string | null;
  /** Horizontal accuracy in meters; null when unknown. */
  accuracyM: number | null;
  /** Last known course over ground in degrees (0-360), null when unknown. */
  headingDeg: number | null;
  context: EntityContext;
  /** Model-registry asset ID when an approved 3D asset exists; null otherwise. */
  modelId: string | null;
  visibility: EntityVisibility;
};

export const ENTITY_SOURCE_PRESENTATION: Record<EntitySource, { label: string; live: boolean }> = {
  own_gps: { label: "Your live location", live: true },
  operator_feed: { label: "Operator-reported position", live: true },
  community_presence: { label: "Consented live contact", live: true },
  authorized_replay: { label: "Recorded replay", live: false },
  itinerary_projection: { label: "Planned itinerary (estimated)", live: false },
};

export const ENTITY_TYPE_LABELS: Record<EntityType, string> = {
  person: "Traveler on foot",
  safari_vehicle: "Safari vehicle",
  bicycle: "Bicycle",
  boat: "Boat",
  balloon: "Hot-air balloon",
};

/** A live entity older than this is halted and labeled stale, not extrapolated. */
export const STALE_AFTER_MS = 60_000;

/**
 * Resolve the entity transport type from declared context only. Measured speed
 * is intentionally absent from the signature — guessing transport from speed is
 * prohibited (plan §8 "Entities and trails").
 */
export function resolveEntityType(context: EntityContext, fallback: EntityType = "person"): EntityType {
  const declared = [context.transport, context.activity]
    .filter((value): value is string => typeof value === "string" && value.trim().length > 0)
    .join(" ")
    .toLowerCase()
    .replace(/[_-]+/g, " ");
  if (!declared) return fallback;
  if (/\b(balloon|hot[- ]?air)\b/.test(declared)) return "balloon";
  if (/\b(boat|mokoro|canoe|cruise|ferry)\b/.test(declared)) return "boat";
  if (/\b(bicycle|bike|cycling|cycle)\b/.test(declared)) return "bicycle";
  if (/\b(vehicle|4x4|game drive|land cruiser|truck|safari drive)\b/.test(declared)) return "safari_vehicle";
  if (/\b(foot|walk|walking|hike|hiking|trek)\b/.test(declared)) return "person";
  return fallback;
}

export function isLiveSource(source: EntitySource): boolean {
  return ENTITY_SOURCE_PRESENTATION[source].live;
}

/** Null when freshness cannot be judged (no observed time) — callers must say so. */
export function isStale(entity: MapEntity, nowMs: number, staleAfterMs: number = STALE_AFTER_MS): boolean | null {
  if (!entity.observedAt) return null;
  const observed = Date.parse(entity.observedAt);
  if (Number.isNaN(observed)) return null;
  return nowMs - observed > staleAfterMs;
}

export function describeAccuracy(accuracyM: number | null): string | null {
  if (accuracyM === null || !Number.isFinite(accuracyM) || accuracyM < 0) return null;
  return `accuracy ±${Math.round(accuracyM)} m`;
}

/**
 * Human-readable, honest entity description used for markers, popups and
 * screen-reader labels: provenance, source time, accuracy and staleness.
 */
export function entityAccessibilityLabel(entity: MapEntity, nowMs: number): string {
  const parts: string[] = [ENTITY_TYPE_LABELS[entity.type]];
  const presentation = ENTITY_SOURCE_PRESENTATION[entity.source];
  parts.push(presentation.live ? presentation.label : `${presentation.label} — not a live position`);
  if (entity.context.label) parts.push(entity.context.label);
  const accuracy = describeAccuracy(entity.accuracyM);
  if (accuracy) parts.push(accuracy);
  if (entity.observedAt && presentation.live) {
    const stale = isStale(entity, nowMs);
    if (stale === true) parts.push("position is stale — updates stopped");
    else if (stale === false) parts.push("recently updated");
    else parts.push("update time unavailable");
  } else if (presentation.live) {
    parts.push("update time unavailable");
  }
  return parts.join(" · ");
}
