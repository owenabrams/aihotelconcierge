import { createContext, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { getJourneyStory } from "../api";
import { deleteStorySnapshot, loadStorySnapshot, saveStorySnapshot } from "../offline/storyCache";
import type { JourneyStoryPage } from "../types";
import { journeyStoryItemsToReplayStops, type ReplayStop } from "./journeyReplayModel";

export type JourneyStoryState = {
  story: JourneyStoryPage | null;
  stops: ReplayStop[];
  loading: boolean;
  error: string | null;
  offlineSavedAt: string | null;
  refresh: () => void;
  clearSaved: () => void;
};

const JourneyStoryContext = createContext<JourneyStoryState | null>(null);

async function loadJourneyStory(caseId: string, proposalToken: string | null | undefined, signal: AbortSignal): Promise<JourneyStoryPage> {
  const firstPage = await getJourneyStory(caseId, { proposalToken, signal, limit: 200 });
  let page = firstPage;
  const items = [...firstPage.items];
  const segmentIds = new Set(firstPage.segments.map((segment) => segment.id));
  const segments = [...firstPage.segments];
  let pagesLoaded = 1;

  while (page.next_cursor && pagesLoaded < 20) {
    page = await getJourneyStory(caseId, { proposalToken, signal, cursor: page.next_cursor, limit: 200 });
    items.push(...page.items);
    for (const segment of page.segments) {
      if (!segmentIds.has(segment.id)) {
        segmentIds.add(segment.id);
        segments.push(segment);
      }
    }
    pagesLoaded += 1;
  }
  if (page.next_cursor) {
    throw new Error("This journey is too long to load safely in one view.");
  }

  return { ...firstPage, next_cursor: null, items, segments };
}

type Props = {
  caseId: string;
  proposalToken?: string | null;
  /** Re-fetch after an authoritative in-trip sighting update. */
  refreshKey?: string;
  children: ReactNode;
};

/** Fetches only the authorized read model and aborts it on case changes/unmount. */
export function JourneyStoryProvider({ caseId, proposalToken, refreshKey, children }: Props): ReactNode {
  const [requestVersion, setRequestVersion] = useState(0);
  const [story, setStory] = useState<JourneyStoryPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offlineSavedAt, setOfflineSavedAt] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setStory(null);
    setOfflineSavedAt(null);

    void loadJourneyStory(caseId, proposalToken, controller.signal)
      .then((page) => {
        if (!controller.signal.aborted) {
          setStory(page);
          void saveStorySnapshot(page).catch(() => undefined);
        }
      })
      .catch(async (caught: unknown) => {
        if (controller.signal.aborted) return;
        try {
          const saved = await loadStorySnapshot(caseId);
          if (!controller.signal.aborted && saved) {
            setStory(saved.payload);
            setOfflineSavedAt(saved.savedAt);
            return;
          }
        } catch {
          // IndexedDB is a best-effort cache only.
        }
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "Your journey story could not be loaded.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [caseId, proposalToken, refreshKey, requestVersion]);

  const value = useMemo<JourneyStoryState>(() => ({
    story,
    stops: story ? journeyStoryItemsToReplayStops(story) : [],
    loading,
    error,
    offlineSavedAt,
    refresh: () => setRequestVersion((version) => version + 1),
    clearSaved: () => {
      setOfflineSavedAt(null);
      void deleteStorySnapshot(caseId).catch(() => undefined);
    },
  }), [caseId, error, loading, offlineSavedAt, story]);

  return <JourneyStoryContext.Provider value={value}>{children}</JourneyStoryContext.Provider>;
}

export function useJourneyStory(): JourneyStoryState {
  const value = useContext(JourneyStoryContext);
  if (!value) throw new Error("useJourneyStory must be used inside JourneyStoryProvider");
  return value;
}
