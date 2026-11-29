import { useCallback, useEffect, useMemo, useState } from "react";

import type { ReplayStop } from "./journeyReplayModel";
import { replayDays, type ReplayDay } from "./replayController";

export type JourneySelection = {
  selectedStopId: string | null;
  selectedDayId: string | null;
  selectedStop: ReplayStop | null;
  selectedDay: ReplayDay | null;
  days: ReplayDay[];
  selectStop: (stopId: string | null) => void;
  selectDay: (dayId: string | null) => void;
};

type StoredSelection = { stopId: string | null; dayId: string | null };

function storageKey(caseId: string): string {
  return `safari:journey-selection:${caseId}`;
}

function readStoredSelection(caseId: string): StoredSelection | null {
  try {
    const raw = window.localStorage.getItem(storageKey(caseId));
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<StoredSelection>;
    return {
      stopId: typeof value.stopId === "string" ? value.stopId : null,
      dayId: typeof value.dayId === "string" ? value.dayId : null,
    };
  } catch {
    return null;
  }
}

function writeStoredSelection(caseId: string, selection: StoredSelection): void {
  try {
    window.localStorage.setItem(storageKey(caseId), JSON.stringify(selection));
  } catch {
    // Selection restoration is an enhancement only.
  }
}

/** Owns case-scoped, opaque replay selection and reconciles stale IDs safely. */
export function useJourneySelection(caseId: string, stops: readonly ReplayStop[]): JourneySelection {
  const days = useMemo(() => replayDays(stops), [stops]);
  const [selection, setSelection] = useState<StoredSelection>(() =>
    typeof window === "undefined" ? { stopId: null, dayId: null } : readStoredSelection(caseId) ?? { stopId: null, dayId: null },
  );

  useEffect(() => {
    const stored = readStoredSelection(caseId) ?? { stopId: null, dayId: null };
    setSelection(stored);
  }, [caseId]);

  const selectedStop = stops.find((stop) => stop.id === selection.stopId) ?? null;
  const selectedDay = days.find((day) => day.id === selection.dayId)
    ?? (selectedStop ? days.find((day) => day.stops.some((stop) => stop.id === selectedStop.id)) ?? null : null);

  useEffect(() => {
    const nextDay = selectedDay
      ?? (selectedStop ? days.find((day) => day.stops.some((stop) => stop.id === selectedStop.id)) ?? null : days[0] ?? null);
    const next = { stopId: selectedStop?.id ?? null, dayId: nextDay?.id ?? null };
    if (next.stopId !== selection.stopId || next.dayId !== selection.dayId) setSelection(next);
  }, [days, selectedDay, selectedStop, selection.dayId, selection.stopId]);

  useEffect(() => {
    writeStoredSelection(caseId, selection);
  }, [caseId, selection]);

  const selectStop = useCallback((stopId: string | null) => {
    const stop = stops.find((candidate) => candidate.id === stopId) ?? null;
    const day = stop ? days.find((candidate) => candidate.stops.some((item) => item.id === stop.id)) ?? null : null;
    setSelection({ stopId: stop?.id ?? null, dayId: day?.id ?? null });
  }, [days, stops]);

  const selectDay = useCallback((dayId: string | null) => {
    const day = days.find((candidate) => candidate.id === dayId) ?? null;
    setSelection({ stopId: day?.stops[0]?.id ?? null, dayId: day?.id ?? null });
  }, [days]);

  return { selectedStopId: selection.stopId, selectedDayId: selection.dayId, selectedStop, selectedDay, days, selectStop, selectDay };
}
