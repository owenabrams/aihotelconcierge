/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Dedicated GPS outbox (plan Task 14). Unsent own-GPS samples queue here in
 * the `gpsOutbox` IndexedDB store and flush as one bounded batch to
 * `POST /api/cases/{id}/location/batch` via `trackingApi.sendLocationBatch`.
 *
 * Contracts this module owns:
 *  - Idempotency: every sample carries a client-minted UUID (`sampleId`);
 *    a batch retry re-sends the same ids and the server acks them without
 *    storing twice. Entries are dropped only on ack or a per-sample
 *    rejection — never on a transient network failure.
 *  - Bounded retention: samples older than the server's two-hour window are
 *    expired locally on read/purge, so the outbox never grows unbounded and
 *    never replays stale positions. The hard cap (MAX_QUEUED) drops the
 *    OLDEST samples first — never the newest.
 *  - Consent withdrawal: `purgeGpsOutbox` removes every queued sample for
 *    the case when sharing is switched off (mirroring the server-side
 *    purge). This store is separate from the sighting outbox on purpose:
 *    different retention, different sync semantics, positions only.
 *
 * Flush triggers are wired by `gpsRecorder.ts` — this module only owns the
 * queue.
 */

import { awaitRequest, gpsOutboxStore } from "../offline/db";

/** Keep bounded: beyond this, drop oldest samples first (never the newest). */
export const MAX_QUEUED_GPS_SAMPLES = 300;

/** Server admission window: samples older than this are expired locally. */
export const GPS_RETENTION_MS = 2 * 60 * 60 * 1000;

export interface QueuedGpsSample {
  /** Client-minted UUID — the idempotency key for batch acks. */
  sampleId: string;
  caseId: string;
  lat: number;
  lng: number;
  accuracy_m: number | null;
  /** Client clock at capture (ISO string). */
  capturedAt: string;
  /** Client clock at enqueue time (ISO string), for bounded draining. */
  queuedAt: string;
}

export function isExpiredGpsSample(
  sample: Pick<QueuedGpsSample, "capturedAt">,
  now: number = Date.now()
): boolean {
  const captured = Date.parse(sample.capturedAt);
  if (!Number.isFinite(captured)) return true; // unparseable — never replay
  return now - captured > GPS_RETENTION_MS;
}

/** Queue one sample. Enforces the bounded cap by dropping the oldest. */
export async function enqueueGpsSample(sample: QueuedGpsSample): Promise<void> {
  const store = await gpsOutboxStore("readwrite");
  await awaitRequest(store.put(sample));
  const count = await countQueuedGpsSamples(sample.caseId);
  if (count > MAX_QUEUED_GPS_SAMPLES) {
    const overflow = count - MAX_QUEUED_GPS_SAMPLES;
    const stalest = (await listAllQueued(sample.caseId))
      .sort((a, b) => a.queuedAt.localeCompare(b.queuedAt))
      .slice(0, overflow);
    await dropSampleIds(stalest.map((s) => s.sampleId));
  }
}

/** Queued (non-expired) samples for a case, oldest capture first.
 *  Expired samples are dropped as a side effect — they can never be
 *  delivered inside the server window, so replaying them would only
 *  manufacture rejections. */
export async function listQueuedGpsSamples(
  caseId: string,
  now: number = Date.now()
): Promise<QueuedGpsSample[]> {
  const all = await listAllQueued(caseId);
  const expired = all.filter((s) => isExpiredGpsSample(s, now));
  if (expired.length > 0) {
    await dropSampleIds(expired.map((s) => s.sampleId));
  }
  return all
    .filter((s) => !isExpiredGpsSample(s, now))
    .sort((a, b) => a.capturedAt.localeCompare(b.capturedAt));
}

/** Remove exactly the samples the server acked (or permanently rejected). */
export async function acknowledgeGpsSamples(sampleIds: string[]): Promise<void> {
  if (sampleIds.length === 0) return;
  await dropSampleIds(sampleIds);
}

/** Consent withdrawal / case switch: drop every queued sample for a case
 *  (or every case when `caseId` is omitted). */
export async function purgeGpsOutbox(caseId?: string): Promise<void> {
  if (caseId == null) {
    const store = await gpsOutboxStore("readwrite");
    await awaitRequest(store.clear());
    return;
  }
  const all = await listAllQueued(caseId);
  await dropSampleIds(all.map((s) => s.sampleId));
}

export async function countQueuedGpsSamples(caseId: string): Promise<number> {
  const all = await listAllQueued(caseId);
  return all.length;
}

async function listAllQueued(caseId: string): Promise<QueuedGpsSample[]> {
  const store = await gpsOutboxStore("readonly");
  const all: QueuedGpsSample[] = await awaitRequest(store.getAll());
  return all.filter((s) => s.caseId === caseId);
}

async function dropSampleIds(sampleIds: string[]): Promise<void> {
  const store = await gpsOutboxStore("readwrite");
  for (const sampleId of sampleIds) {
    store.delete(sampleId);
  }
}
