/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Offline case-payload snapshot cache (plan §8 Task 10). Every successful
 * `getCase` / mutation response is mirrored here via `saveSnapshot` so the
 * portal can render the last-known authoritative case while offline — the
 * "Offline — showing data from {savedAt}" banner. This is a cache, never the
 * source of truth: the server payload is always rendered when reachable, and
 * the snapshot is clearly labeled when it is the only thing available.
 *
 * `getCaseWithFallback` (in `api.ts`) consumes `loadSnapshot` on a fetch
 * failure; the UI renders `fromSnapshot: true` with the banner.
 */

import type { CaseEnvelope } from "../types";
import { awaitRequest, snapshotsStore } from "./db";

export type SnapshotRecord = {
  caseId: string;
  payload: CaseEnvelope;
  savedAt: string;
};

export type SnapshotView = { payload: CaseEnvelope; savedAt: string };

/** Store (or overwrite) the latest authoritative case envelope for offline use. */
export async function saveSnapshot(envelope: CaseEnvelope): Promise<void> {
  const record: SnapshotRecord = {
    caseId: envelope.case.id,
    payload: envelope,
    savedAt: new Date().toISOString(),
  };
  const store = await snapshotsStore("readwrite");
  await awaitRequest(store.put(record));
}

/** Load the cached snapshot for a case, or `null` when none has been saved. */
export async function loadSnapshot(caseId: string): Promise<SnapshotView | null> {
  const store = await snapshotsStore();
  const record = (await awaitRequest(store.get(caseId))) as SnapshotRecord | undefined;
  if (!record) return null;
  return { payload: record.payload, savedAt: record.savedAt };
}
