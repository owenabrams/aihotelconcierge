import type { ReactElement } from "react";

import type { SightingRecord } from "../types";
import type { OutboxEntry } from "../offline/outbox";
import type { JourneyStoryPage } from "../types";

export type InTripBundle = "my_day" | "wildlife" | "essentials";

type Props = {
  bundle: InTripBundle;
  sightings: SightingRecord[];
  pendingEntries: OutboxEntry[];
  plannedStay: string | null;
  sources: JourneyStoryPage["sources"];
  selectedSightingId: string | null;
  onSelectSighting: (id: string) => void;
};

export type TodaysStoryModel = {
  syncedCount: number;
  pendingCount: number;
  pendingLabel: string | null;
  sourceSummary: string | null;
};

/** Facts-only summary: device drafts stay separate from acknowledged entries. */
export function buildTodaysStoryModel(
  sightings: SightingRecord[],
  pendingEntries: OutboxEntry[],
  sources: JourneyStoryPage["sources"],
): TodaysStoryModel {
  const pendingCount = pendingEntries.filter((entry) => !entry.failed).length;
  const journalSource = sources.find((source) => source.id === "sightings");
  const sourceSummary = journalSource?.observed_at
    ? `Journal source updated ${formatSourceTime(journalSource.observed_at)}`
    : journalSource?.status === "unavailable"
      ? "Journal source is currently unavailable"
      : null;
  return {
    syncedCount: sightings.length,
    pendingCount,
    pendingLabel: pendingCount ? `${pendingCount} local ${pendingCount === 1 ? "draft is" : "drafts are"} waiting to sync` : null,
    sourceSummary,
  };
}

export function TodaysStory({
  bundle,
  sightings,
  pendingEntries,
  plannedStay,
  sources,
  selectedSightingId,
  onSelectSighting,
}: Props): ReactElement {
  const model = buildTodaysStoryModel(sightings, pendingEntries, sources);
  const selected = sightings.find((sighting) => sighting.id === selectedSightingId) ?? null;
  const selectedDraft = pendingEntries.find((entry) => entry.id === selectedSightingId) ?? null;

  return (
    <section className="today-story" aria-label="Today’s Story" data-component-id="todays-story">
      <p className="journey-eyebrow">Today’s Story</p>
      {bundle === "my_day" && (
        <>
          <h2>{plannedStay ? `Today near ${plannedStay}` : "Your day on safari"}</h2>
          <p>
            {model.syncedCount} {model.syncedCount === 1 ? "journal entry is" : "journal entries are"} saved to your safari journal.
            {model.pendingLabel ? ` ${model.pendingLabel}.` : ""}
          </p>
        </>
      )}
      {bundle === "wildlife" && (
        <>
          <h2>Wildlife & places</h2>
          <p>Published context can help you explore this area. It never promises a sighting or replaces your guide’s advice.</p>
        </>
      )}
      {bundle === "essentials" && (
        <>
          <h2>Travel essentials</h2>
          <p>{plannedStay ? `Your planned stay is ${plannedStay}. ` : "Your accepted itinerary remains available below. "}Check dated notices and offline preparation in map details.</p>
        </>
      )}

      {model.sourceSummary && <p className="today-story-source">{model.sourceSummary}</p>}
      {model.pendingLabel && <p className="today-story-pending" role="status">{model.pendingLabel}. They are not part of a recorded route until sync is acknowledged.</p>}

      {(selected || selectedDraft) && (
        <article className="today-story-selected" aria-live="polite" data-component-id="selected-sighting-card">
          <p className="journey-eyebrow">Selected memory</p>
          <h3>{selected?.note || selectedDraft?.note || "Untitled sighting"}</h3>
          <p>{selectedDraft ? "On this device · waiting to sync" : "Saved to your safari journal"}</p>
          <button type="button" onClick={() => onSelectSighting(selected?.id ?? selectedDraft!.id)}>
            Keep selected
          </button>
        </article>
      )}
    </section>
  );
}

function formatSourceTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "at an unknown time" : date.toLocaleString();
}
