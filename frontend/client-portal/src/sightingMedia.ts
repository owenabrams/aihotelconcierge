import type { SightingRecord, SightingSurfaceMedia } from "./types";

/**
 * Choose a configured story/card base, retaining legacy one-photo sightings.
 * UI scrims and gradient fallbacks remain in their respective components.
 */
export function sightingSurfaceUrl(
  sighting: SightingRecord,
  usage: SightingSurfaceMedia["usage"],
): string | null {
  const selected = sighting.media?.find((asset) => asset.usage === usage)?.storage_url;
  return selected ?? (sighting.photo.has_photo ? sighting.photo.url : null);
}
