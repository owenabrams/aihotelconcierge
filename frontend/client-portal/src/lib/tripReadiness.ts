import type { SafariCase } from "../types";

export function daysUntilTravelDate(travelDateIso: string): number {
  const [year, month, day] = travelDateIso.split("-").map(Number);
  const travelUtc = Date.UTC(year, month - 1, day);
  const now = new Date();
  const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return Math.round((travelUtc - todayUtc) / 86_400_000);
}

export function canStartSafariTrip(safariCase: SafariCase | null | undefined): boolean {
  if (!safariCase || safariCase.current_step !== "PRE_DEPARTURE") return false;
  if (safariCase.pending_signals?.includes("travel_date_reached")) return true;
  if (safariCase.travel_date) {
    return daysUntilTravelDate(safariCase.travel_date) <= 0;
  }
  return false;
}
