/** Shared helpers for the client portal.  Extracted during the Phase B simplify
 *  pass to remove duplication between InTripView, JournalTimeline, and
 *  SightingForm.
 */

/** Render a `Date` (or ISO-string) as "HH:MM" in the local timezone.  Falls
 *  back to the raw value if parsing fails.
 */
export function formatTimeOfDay(ts: string | Date): string {
  try {
    return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return String(ts);
  }
}

/** Compute the 1-based trip day from `travel_date`.  Deterministic in UTC so
 *  it matches the backend `trip_day` computation exactly.
 */
export function tripDayFromTravel(travelDate: string | null | undefined): number | null {
  if (!travelDate) return null;
  try {
    const start = new Date(travelDate);
    const today = new Date();
    const utcStart = Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate());
    const utcToday = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
    const diffMs = utcToday - utcStart;
    if (diffMs < 0) return null; // trip hasn't started yet
    return Math.floor(diffMs / 86_400_000) + 1; // 1-based
  } catch {
    return null;
  }
}
