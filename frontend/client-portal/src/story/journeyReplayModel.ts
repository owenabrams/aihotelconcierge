import type { JourneyStoryItem, JourneyStoryPage } from "../types";

export type ReplayStop = JourneyStoryItem & {
  sequence: number;
  plotted: boolean;
};

/** Build stable replay stops without inventing coordinates or dropping notes. */
export function journeyStoryItemsToReplayStops(page: JourneyStoryPage): ReplayStop[] {
  return page.items.map((item, sequence) => ({
    ...item,
    sequence,
    plotted: item.location != null,
  }));
}

export function reconcileSelectedStop(
  stops: ReplayStop[],
  selectedStopId: string | null,
): string | null {
  if (selectedStopId && stops.some((stop) => stop.id === selectedStopId)) {
    return selectedStopId;
  }
  return stops[0]?.id ?? null;
}
