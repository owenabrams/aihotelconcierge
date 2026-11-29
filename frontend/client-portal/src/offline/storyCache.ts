import type { JourneyStoryPage } from "../types";
import { awaitRequest, storySnapshotsStore } from "./db";

export type StorySnapshotRecord = {
  caseId: string;
  schemaVersion: JourneyStoryPage["schema_version"];
  revision: string;
  savedAt: string;
  payload: JourneyStoryPage;
};

export type StorySnapshotView = Pick<StorySnapshotRecord, "revision" | "savedAt" | "payload">;

/** Store the bounded, case-authorized read model only; never credentials or media bytes. */
export async function saveStorySnapshot(page: JourneyStoryPage): Promise<void> {
  const store = await storySnapshotsStore("readwrite");
  await awaitRequest(store.put({
    caseId: page.case_id,
    schemaVersion: page.schema_version,
    revision: page.revision,
    savedAt: new Date().toISOString(),
    payload: page,
  } satisfies StorySnapshotRecord));
}

export async function loadStorySnapshot(caseId: string): Promise<StorySnapshotView | null> {
  const store = await storySnapshotsStore();
  const record = (await awaitRequest(store.get(caseId))) as StorySnapshotRecord | undefined;
  if (!record || record.schemaVersion !== "journey_story.v1") return null;
  return { revision: record.revision, savedAt: record.savedAt, payload: record.payload };
}

export async function deleteStorySnapshot(caseId: string): Promise<void> {
  const store = await storySnapshotsStore("readwrite");
  await awaitRequest(store.delete(caseId));
}
