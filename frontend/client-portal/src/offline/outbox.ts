/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Offline sighting outbox (plan §8 Task 10). Sightings captured in the field
 * are queued here and replayed one-at-a-time to `POST /api/cases/{id}/sightings`
 * via the `postSighting` api helper. A client-minted UUID (`crypto.randomUUID`)
 * is the idempotency key, so a retry after a lost response is a safe no-op —
 * the server dedupes on `{case_id}:{sighting_id}` and returns `deduplicated:
 * true` with the fresh payload.
 *
 * Data-loss contract (the cardinal sin of a field app):
 *   - an entry is deleted only on a 2xx (including a deduplicated replay);
 *   - a 4xx validation error quarantines the entry visibly (`failed` + reason,
 *     surfaced for manual `discardFailed`) without blocking later entries;
 *   - a network error or 5xx halts the flush so it can retry later, preserving
 *     order and never burying a transient failure as a "duplicate".
 *
 * A simple boolean mutex prevents concurrent flushes. Flush triggers (app
 * start, `window.online`, `visibilitychange` → visible, after an enqueue while
 * online, manual "Sync now") are wired by the caller (Task 11) — this module
 * only owns the queue and the replay logic.
 */

import { postSighting } from "../api";
import type { SightingDraft } from "../types";

import { saveSnapshot } from "./caseCache";
import { awaitRequest, outboxStore } from "./db";

export type OutboxEntry = SightingDraft & {
  /** Client-minted UUID — the idempotency key for sync replay. */
  id: string;
  /** ISO timestamp stamped at capture (enqueue) time. */
  captured_at: string;
  /** True once a 4xx quarantined this entry (manual discard only). */
  failed: boolean;
  /** Server detail from an unrecoverable client error, for UI display. */
  failReason: string | null;
  /** Number of transient send attempts; used for bounded exponential backoff. */
  retryCount: number;
  /** Earliest wall-clock time this retry may be sent. */
  nextRetryAt: string | null;
  /** Strictly-increasing enqueue timestamp used to preserve replay order. */
  enqueuedAt: string;
};

let flushInProgress = false;
let lastEnqueueMs = 0;

/** ISO timestamp that is strictly increasing within a session so `pending`
 *  returns entries in enqueue order even when several land in the same
 *  wall-clock millisecond. */
function monotonicNowIso(): string {
  const now = Date.now();
  const ms = now > lastEnqueueMs ? now : lastEnqueueMs + 1;
  lastEnqueueMs = ms;
  return new Date(ms).toISOString();
}

function reasonFromError(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (err && typeof err === "object" && "message" in err) {
    return String((err as { message: unknown }).message);
  }
  return String(err);
}

/** Pull the HTTP status off a thrown error (`HttpError` from `api.ts`, or any
 *  object carrying a numeric `status`). Returns `null` for a bare error with
 *  no status (treated as a network failure by the flush). */
function errorStatus(err: unknown): number | null {
  if (err && typeof err === "object" && "status" in err) {
    const status = (err as { status: unknown }).status;
    if (typeof status === "number") return status;
  }
  return null;
}

/** Network and conflict/rate-limit responses can succeed on a replay. */
function retryableStatus(status: number | null): boolean {
  return status === null || status === 0 || [408, 409, 425, 429].includes(status) || status >= 500;
}

function retryDelayMs(attempt: number): number {
  return Math.min(60_000, 1_000 * (2 ** Math.min(attempt, 6)));
}

async function putEntry(entry: OutboxEntry): Promise<void> {
  const store = await outboxStore("readwrite");
  await awaitRequest(store.put(entry));
}

async function deleteEntry(id: string): Promise<void> {
  const store = await outboxStore("readwrite");
  await awaitRequest(store.delete(id));
}

async function allEntries(): Promise<OutboxEntry[]> {
  const store = await outboxStore();
  const entries = (await awaitRequest(store.getAll())) as OutboxEntry[];
  return entries.sort((a, b) => a.enqueuedAt.localeCompare(b.enqueuedAt));
}

/**
 * Queue a sighting draft for later sync. Mints the idempotency UUID and stamps
 * `captured_at` at capture time, stores the entry to IndexedDB, and returns the
 * UUID. Capture NEVER blocks on the network — the caller may attempt an
 * immediate `flush` afterwards, but the entry is safe offline regardless.
 */
export async function enqueue(draft: SightingDraft): Promise<string> {
  const id = crypto.randomUUID();
  const entry: OutboxEntry = {
    ...draft,
    id,
    captured_at: draft.captured_at || new Date().toISOString(),
    failed: false,
    failReason: null,
    retryCount: 0,
    nextRetryAt: null,
    enqueuedAt: monotonicNowIso(),
  };
  await putEntry(entry);
  return id;
}

/** All outbox entries (including quarantined/failed ones) for this case, in
 *  enqueue order. The UI renders each with its own pending/failed state. */
export async function pending(caseId: string): Promise<OutboxEntry[]> {
  const entries = await allEntries();
  return entries.filter((entry) => entry.caseId === caseId);
}

/** True when there are non-failed entries for this case still awaiting sync. */
export async function hasPending(caseId: string): Promise<boolean> {
  const entries = await pending(caseId);
  return entries.some((entry) => !entry.failed);
}

/** Delete a quarantined (failed) entry by id — the only sanctioned removal for
 *  a 4xx'd entry; successful entries are removed by `flush` itself. */
export async function discardFailed(id: string): Promise<void> {
  await deleteEntry(id);
}

/**
 * Sequentially POST each non-failed outbox entry for `caseId` as multipart via
 * `postSighting`. On 2xx (including `deduplicated: true`) the entry is deleted
 * and the returned envelope is cached via `saveSnapshot`. On a 4xx the entry is
 * quarantined (`failed` + reason) and replay continues with later entries. On a
 * network error or 5xx the flush halts immediately so order is preserved and
 * the failure can be retried later. A boolean mutex skips concurrent calls.
 */
export async function flush(caseId: string): Promise<void> {
  if (flushInProgress) return;
  flushInProgress = true;
  try {
    const entries = await pending(caseId);
    for (const entry of entries) {
      if (entry.failed) continue;
      if (entry.nextRetryAt && Date.parse(entry.nextRetryAt) > Date.now()) continue;
      try {
        const response = await postSighting(entry.caseId, entry);
        // 2xx — a deduplicated replay is a clean success: drop the entry, then
        // refresh the cached snapshot from the returned authoritative payload.
        await deleteEntry(entry.id);
        try {
          await saveSnapshot({ case: response.case });
        } catch {
          // the snapshot is a best-effort cache; the entry is already synced
          // and deleted, so a cache write failure must not abort the flush.
        }
      } catch (err) {
        const status = errorStatus(err);
        if (retryableStatus(status)) {
          entry.retryCount = (entry.retryCount ?? 0) + 1;
          entry.failReason = reasonFromError(err);
          entry.nextRetryAt = new Date(Date.now() + retryDelayMs(entry.retryCount)).toISOString();
          await putEntry(entry);
          // Preserve temporal ordering while this entry waits for its retry.
          break;
        }
        // 4xx validation errors other than transient conflict/rate-limit
        // responses need a user correction, so quarantine them visibly.
        // `failReason` keeps the raw technical detail (support/debugging);
        // the UI (`JournalTimeline.tsx`) maps it to a plain-language message
        // via `friendlySightingUploadError` rather than showing it verbatim.
        // Log the technical detail once here, at the point it's recorded.
        entry.failed = true;
        entry.failReason = reasonFromError(err);
        entry.nextRetryAt = null;
        console.warn("[sightings] upload failed, quarantining entry:", entry.failReason);
        await putEntry(entry);
        continue;
      }
    }
  } finally {
    flushInProgress = false;
  }
}
