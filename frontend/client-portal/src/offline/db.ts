/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Minimal typed promise wrapper over IndexedDB for the client portal's
 * offline layer (plan §8 Task 10). Object stores:
 *
 *   - `outbox`        (keyPath "id")     queued sighting drafts awaiting sync
 *   - `snapshots`     (keyPath "caseId") last-known authoritative case payload
 *   - `offlineGuides` (keyPath "caseId") Phase 6 downloadable offline guide
 *     (outfitter FAQs + case itinerary) — added in the v2 upgrade. Kept as
 *     its own store rather than reusing `snapshots`, because `snapshots` is
 *     typed specifically to the full `CaseEnvelope` shape (see
 *     `caseCache.ts`) while the offline-guide payload from
 *     `GET /api/cases/{id}/offline-guide` is a different, smaller shape
 *     (`{case_id, client_name, travel_date, itinerary, faqs, generated_at}`).
 *     This still counts as reusing "the existing IndexedDB case-snapshot
 *     mechanism" per the task spec: it is the same database, the same
 *     `getDB`/`awaitRequest` primitives, and the same per-case keyPath
 *     convention as `snapshots` — not a second storage mechanism (no new
 *     IndexedDB database, no Cache API, no localStorage).
 *
 *   - `storySnapshots` (keyPath "caseId") bounded authorized JourneyStory
 *     replay reads, separate from full case snapshots and never credentials
 *     or media artifacts.
 *
 *   - v3 keeps the same stores but marks the booking-snapshot cutover. Readers
 *     tolerate partial v1/v2 records, so cached legacy guides remain usable.
 *
 * No runtime dependencies beyond the browser IndexedDB; tests swap in
 * `fake-indexeddb` (see `__tests__/setup.ts`). The portal has no TanStack
 * Query / state library by design — `src/offline/` is a set of standalone
 * typed modules imported only where needed.
 *
 * IndexedDB has no built-in promise primitive, so `awaitRequest` wraps a
 * single `IDBRequest`. The `outboxStore` / `snapshotsStore` / `offlineGuidesStore`
 * helpers open a transaction and hand back the store; callers must issue
 * their request on it in the same microtask (no intervening non-IDB `await`)
 * so the transaction does not auto-commit before the request is queued.
 */

const DB_NAME = "bigtensafaris-offline";
const DB_VERSION = 5;
export const OUTBOX_STORE = "outbox";
export const SNAPSHOTS_STORE = "snapshots";
export const OFFLINE_GUIDES_STORE = "offlineGuides";
export const STORY_SNAPSHOTS_STORE = "storySnapshots";
export const GPS_OUTBOX_STORE = "gpsOutbox";

let dbPromise: Promise<IDBDatabase> | null = null;

/** Open (and upgrade on first run) the offline DB, cached as a singleton. */
export function getDB(): Promise<IDBDatabase> {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise<IDBDatabase>((resolve, reject) => {
    const openRequest = indexedDB.open(DB_NAME, DB_VERSION);
    openRequest.onupgradeneeded = () => {
      const db = openRequest.result;
      if (!db.objectStoreNames.contains(OUTBOX_STORE)) {
        db.createObjectStore(OUTBOX_STORE, { keyPath: "id" });
      }
      if (!db.objectStoreNames.contains(SNAPSHOTS_STORE)) {
        db.createObjectStore(SNAPSHOTS_STORE, { keyPath: "caseId" });
      }
      if (!db.objectStoreNames.contains(OFFLINE_GUIDES_STORE)) {
        db.createObjectStore(OFFLINE_GUIDES_STORE, { keyPath: "caseId" });
      }
      if (!db.objectStoreNames.contains(STORY_SNAPSHOTS_STORE)) {
        db.createObjectStore(STORY_SNAPSHOTS_STORE, { keyPath: "caseId" });
      }
      // v5 (Task 14): dedicated GPS outbox. Unsent own-GPS samples awaiting a
      // batched flush to the telemetry endpoints. Separate from the sighting
      // outbox on purpose: different retention (two-hour window), different
      // sync semantics (idempotent batch ack per sample id), and a purge on
      // consent withdrawal — never reuse sighting records for positions.
      if (!db.objectStoreNames.contains(GPS_OUTBOX_STORE)) {
        db.createObjectStore(GPS_OUTBOX_STORE, { keyPath: "sampleId" });
      }
    };
    openRequest.onsuccess = () => resolve(openRequest.result);
    openRequest.onerror = () => reject(openRequest.error);
  });
  return dbPromise;
}

/** Resolve a single `IDBRequest` into a promise — the primitive IDB lacks. */
export function awaitRequest<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/** Open a transaction on the `outbox` store and return the object store. */
export async function outboxStore(mode: IDBTransactionMode = "readonly"): Promise<IDBObjectStore> {
  const db = await getDB();
  return db.transaction(OUTBOX_STORE, mode).objectStore(OUTBOX_STORE);
}

/** Open a transaction on the `snapshots` store and return the object store. */
export async function snapshotsStore(mode: IDBTransactionMode = "readonly"): Promise<IDBObjectStore> {
  const db = await getDB();
  return db.transaction(SNAPSHOTS_STORE, mode).objectStore(SNAPSHOTS_STORE);
}

/** Open a transaction on the `offlineGuides` store and return the object store. */
export async function offlineGuidesStore(
  mode: IDBTransactionMode = "readonly"
): Promise<IDBObjectStore> {
  const db = await getDB();
  return db.transaction(OFFLINE_GUIDES_STORE, mode).objectStore(OFFLINE_GUIDES_STORE);
}

/** Open a transaction on the authorized journey-story snapshot store. */
export async function storySnapshotsStore(
  mode: IDBTransactionMode = "readonly"
): Promise<IDBObjectStore> {
  const db = await getDB();
  return db.transaction(STORY_SNAPSHOTS_STORE, mode).objectStore(STORY_SNAPSHOTS_STORE);
}

/** Open a transaction on the dedicated GPS outbox store (Task 14). */
export async function gpsOutboxStore(
  mode: IDBTransactionMode = "readonly"
): Promise<IDBObjectStore> {
  const db = await getDB();
  return db.transaction(GPS_OUTBOX_STORE, mode).objectStore(GPS_OUTBOX_STORE);
}

/**
 * Close the cached DB connection and delete the database. Used between tests
 * to guarantee isolation (fake-indexeddb is otherwise process-persistent);
 * safe to call in production too (e.g. to recover from a wedged connection).
 */
export async function resetDB(): Promise<void> {
  if (dbPromise) {
    try {
      const db = await dbPromise;
      db.close();
    } catch {
      // best-effort close before delete
    }
    dbPromise = null;
  }
  await new Promise<void>((resolve, reject) => {
    const deleteRequest = indexedDB.deleteDatabase(DB_NAME);
    deleteRequest.onsuccess = () => resolve();
    deleteRequest.onerror = () => reject(deleteRequest.error);
    deleteRequest.onblocked = () => resolve();
  });
}
