import type { LodgePOI } from "../api";
import type { SightingRecord } from "../types";

export type MemoirStop = {
  id: string;
  kind: "photo" | "memory" | "lodge";
  day: number | null;
  timestamp: number | null;
  title: string;
  sighting?: SightingRecord;
  lodge?: LodgePOI;
};

function timestamp(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function tripDay(travelDate: string | null, capturedAt: string): number | null {
  if (!travelDate) return null;
  const start = Date.parse(`${travelDate}T00:00:00Z`);
  const captured = timestamp(capturedAt);
  if (!Number.isFinite(start) || captured == null) return null;
  const day = Math.floor((captured - start) / 86_400_000) + 1;
  return day > 0 ? day : null;
}

/** Creates a stable, chronological journal without inventing capture times. */
export function memoirStops(
  sightings: readonly SightingRecord[],
  lodges: readonly LodgePOI[],
  travelDate: string | null,
): MemoirStop[] {
  const observed = sightings.map((sighting) => ({
    id: `sighting:${sighting.id}`,
    kind: sighting.photo.has_photo ? "photo" as const : "memory" as const,
    day: tripDay(travelDate, sighting.captured_at),
    timestamp: timestamp(sighting.captured_at),
    title: sighting.note?.trim() || (sighting.photo.has_photo ? "Trip photo" : "Journal memory"),
    sighting,
  }));

  let nextDay = 1;
  const stays = lodges.map((lodge) => {
    const result: MemoirStop = {
      id: `lodge:${lodge.id}`,
      kind: "lodge",
      day: nextDay,
      timestamp: null,
      title: lodge.name || "Itinerary lodge",
      lodge,
    };
    nextDay += Math.max(1, lodge.nights || 1);
    return result;
  });

  return [...observed, ...stays].sort((a, b) => {
    const dayA = a.day ?? Number.MAX_SAFE_INTEGER;
    const dayB = b.day ?? Number.MAX_SAFE_INTEGER;
    if (dayA !== dayB) return dayA - dayB;
    if (a.timestamp != null && b.timestamp != null && a.timestamp !== b.timestamp) return a.timestamp - b.timestamp;
    if (a.timestamp != null) return -1;
    if (b.timestamp != null) return 1;
    return a.id.localeCompare(b.id);
  });
}

export function memoirDayCount(durationDays: number | null | undefined, stops: readonly MemoirStop[]): number {
  const observed = Math.max(0, ...stops.map((stop) => stop.day ?? 0));
  return Math.max(1, durationDays ?? 0, observed);
}

export function locationCue(stop: MemoirStop): string {
  if (stop.kind === "lodge") return "Itinerary stay · not a confirmed visit";
  const sighting = stop.sighting;
  if (!sighting || sighting.lat == null || sighting.lng == null) return "Location hidden or not recorded";
  if (sighting.location_source === "exif") return sighting.accuracy_m != null ? `Photo location · ±${Math.round(sighting.accuracy_m)} m` : "Photo location";
  if (sighting.location_source === "client_gps") return sighting.accuracy_m != null ? `Device location · ±${Math.round(sighting.accuracy_m)} m` : "Device location";
  return "Location not verified";
}
