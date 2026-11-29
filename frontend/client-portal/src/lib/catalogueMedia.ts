/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure helper for selecting a displayable image URL from a catalogue media
 * item attached to a points-of-interest map pin.
 *
 * The backend's `safe_media_metadata()` (app/catalogue_service.py) does NOT
 * put a top-level `url` on a media item — it nests one or more renditions,
 * each carrying its own same-origin `GET /api/catalogue/media/renditions/{id}`
 * `url`. POI popups only need a single image, so this helper picks the most
 * appropriate rendition URL (preferring a smaller variant for the compact
 * popup, falling back to the first retrievable rendition) and returns null
 * when there is nothing to show, so the caller can skip the <img> entirely
 * instead of rendering a broken image.
 *
 * Intentionally a pure function with no DOM/Leaflet dependency so it can be
 * unit-tested under Vitest's `node` environment (see
 * `__tests__/catalogueMedia.test.ts`), mirroring `lib/poiFilter.ts`.
 */
import type { CatalogueMediaItem } from "../api";

/** Rendition `kind` values preferred for the compact popup, most-desired
 *  first. The backend currently emits only an "original" rendition, which the
 *  fallback after this list handles. */
const PREFERRED_RENDITION_KINDS = [
  "thumbnail",
  "web",
  "small",
  "preview",
  "medium",
  "large",
] as const;

/**
 * Returns the best-available rendition URL for `item`, or null when the item
 * has no renditions (e.g. a legacy non-catalogue POI with no approved media).
 */
export function pickRenditionUrl(item?: CatalogueMediaItem | null): string | null {
  const renditions = item?.renditions;
  if (!renditions || renditions.length === 0) return null;
  for (const kind of PREFERRED_RENDITION_KINDS) {
    const found = renditions.find((r) => r.kind === kind && r.url);
    if (found?.url) return found.url;
  }
  return renditions.find((r) => r.url)?.url ?? null;
}
