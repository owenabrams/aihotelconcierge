/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure date-window filter for points-of-interest map pins — mirrors the
 * server-side filter in `GET /api/cases/{case_id}/points-of-interest`
 * (`app/fast_api_app.py::get_case_points_of_interest`): a POI is
 * "currently relevant" when it has no `starts_at`/`ends_at` (a permanent
 * landmark like a ranger post or viewpoint) OR the current time falls
 * within `[starts_at, ends_at]` (a dated event like a migration or
 * festival), with either side of the window open-ended.
 *
 * The backend already applies this filter, so `TravelMap.tsx` renders
 * every pin it receives. This module exists as a defensive client-side
 * re-check (applied in `TravelMap.tsx` before rendering) so a future
 * regression in the backend filter — or a client-portal consumer that
 * calls a less-filtered endpoint — cannot surface an expired or
 * not-yet-started event pin on the map. It is intentionally a pure
 * function with no DOM/Leaflet dependency so it can be unit-tested
 * under Vitest's `node` environment (see `__tests__/poiFilter.test.ts`).
 */

export interface PoiDateWindow {
  starts_at: string | null;
  ends_at: string | null;
}

/**
 * Returns true when `poi` should be shown on the map at `now`.
 *
 * - No `starts_at` and no `ends_at` → permanent POI → always relevant.
 * - `starts_at` set, `now` before it → not yet started → not relevant.
 * - `ends_at` set, `now` after it → already ended → not relevant.
 * - Otherwise → within the (possibly one-sided) window → relevant.
 *
 * `now` defaults to `new Date()` but is accepted as a parameter so tests
 * can pin it to a fixed instant instead of depending on wall-clock time.
 */
export function isPoiCurrentlyRelevant(
  poi: PoiDateWindow,
  now: Date = new Date(),
): boolean {
  const nowMs = now.getTime();

  if (poi.starts_at) {
    const startsMs = new Date(poi.starts_at).getTime();
    if (!Number.isNaN(startsMs) && nowMs < startsMs) {
      return false;
    }
  }

  if (poi.ends_at) {
    const endsMs = new Date(poi.ends_at).getTime();
    if (!Number.isNaN(endsMs) && nowMs > endsMs) {
      return false;
    }
  }

  return true;
}

/** Filters a list of POI-shaped pins down to the currently-relevant ones. */
export function filterCurrentlyRelevantPois<T extends PoiDateWindow>(
  pois: T[],
  now: Date = new Date(),
): T[] {
  return pois.filter((poi) => isPoiCurrentlyRelevant(poi, now));
}
