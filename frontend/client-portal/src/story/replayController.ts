import type { ReplayStop } from "./journeyReplayModel";

export type ReplayDay = {
  id: string;
  dayNumber: number | null;
  label: string;
  stops: ReplayStop[];
};

export function replayDays(stops: readonly ReplayStop[]): ReplayDay[] {
  const days = new Map<number, ReplayStop[]>();
  const undated: ReplayStop[] = [];

  for (const stop of stops) {
    if (stop.day_number == null) {
      undated.push(stop);
      continue;
    }
    const current = days.get(stop.day_number) ?? [];
    current.push(stop);
    days.set(stop.day_number, current);
  }

  return [
    ...[...days.entries()].sort(([a], [b]) => a - b).map(([dayNumber, dayStops]) => ({
      id: `day:${dayNumber}`,
      dayNumber,
      label: `Day ${dayNumber}`,
      stops: dayStops,
    })),
    ...(undated.length ? [{
      id: "undated",
      dayNumber: null,
      label: "Undated memories",
      stops: undated,
    }] : []),
  ];
}

export function nextReplayIndex(currentIndex: number, total: number): number | null {
  if (total === 0 || currentIndex >= total - 1) return null;
  return Math.max(0, currentIndex + 1);
}

export function previousReplayIndex(currentIndex: number, total: number): number | null {
  if (total === 0 || currentIndex <= 0) return null;
  return Math.min(total - 1, currentIndex - 1);
}

export function replayDelay(speed: number): number {
  return Math.round(2600 / speed);
}
