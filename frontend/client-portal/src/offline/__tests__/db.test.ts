/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * db.ts — verifies v5 keeps all object stores (including the Task 14 GPS
 * outbox), upgrades populated v2 databases without data loss, and reuses one
 * singleton connection.
 */
import { describe, it, expect } from "vitest";

import {
  awaitRequest,
  getDB,
  GPS_OUTBOX_STORE,
  OFFLINE_GUIDES_STORE,
  OUTBOX_STORE,
  SNAPSHOTS_STORE,
  STORY_SNAPSHOTS_STORE,
} from "../db";

function openVersion(version: number, upgrade?: (db: IDBDatabase) => void): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("bigtensafaris-offline", version);
    request.onupgradeneeded = () => upgrade?.(request.result);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

describe("offline db", () => {
  it("opens bigtensafaris-offline v5 with story and GPS stores", async () => {
    const db = await getDB();
    expect(db.name).toBe("bigtensafaris-offline");
    expect(db.version).toBe(5);
    expect(db.objectStoreNames.contains(OUTBOX_STORE)).toBe(true);
    expect(db.objectStoreNames.contains(SNAPSHOTS_STORE)).toBe(true);
    expect(db.objectStoreNames.contains(OFFLINE_GUIDES_STORE)).toBe(true);
    expect(db.objectStoreNames.contains(STORY_SNAPSHOTS_STORE)).toBe(true);
    expect(db.objectStoreNames.contains(GPS_OUTBOX_STORE)).toBe(true);
    db.close();
  });

  it("upgrades a populated v2 database to v5 without dropping cached rows", async () => {
    const legacy = await openVersion(2, (db) => {
      db.createObjectStore(OUTBOX_STORE, { keyPath: "id" });
      db.createObjectStore(SNAPSHOTS_STORE, { keyPath: "caseId" });
      db.createObjectStore(OFFLINE_GUIDES_STORE, { keyPath: "caseId" });
    });
    const tx = legacy.transaction(
      [OUTBOX_STORE, SNAPSHOTS_STORE, OFFLINE_GUIDES_STORE],
      "readwrite",
    );
    await Promise.all([
      awaitRequest(tx.objectStore(OUTBOX_STORE).put({ id: "draft-1", caseId: "case-1" })),
      awaitRequest(tx.objectStore(SNAPSHOTS_STORE).put({ caseId: "case-1", payload: { case: {} } })),
      awaitRequest(
        tx.objectStore(OFFLINE_GUIDES_STORE).put({
          caseId: "case-1",
          payload: { case_id: "case-1", itinerary: [], faqs: [] },
        }),
      ),
    ]);
    legacy.close();

    const upgraded = await getDB();
    expect(upgraded.version).toBe(5);
    expect(upgraded.objectStoreNames.contains(STORY_SNAPSHOTS_STORE)).toBe(true);
    expect(upgraded.objectStoreNames.contains(GPS_OUTBOX_STORE)).toBe(true);
    expect(
      await awaitRequest(upgraded.transaction(OUTBOX_STORE).objectStore(OUTBOX_STORE).get("draft-1")),
    ).toMatchObject({ id: "draft-1" });
    expect(
      await awaitRequest(
        upgraded.transaction(SNAPSHOTS_STORE).objectStore(SNAPSHOTS_STORE).get("case-1"),
      ),
    ).toMatchObject({ caseId: "case-1" });
    expect(
      await awaitRequest(
        upgraded.transaction(OFFLINE_GUIDES_STORE).objectStore(OFFLINE_GUIDES_STORE).get("case-1"),
      ),
    ).toMatchObject({ caseId: "case-1" });
    upgraded.close();
  });

  it("returns the same connection on a second getDB call", async () => {
    const first = await getDB();
    const second = await getDB();
    expect(second).toBe(first);
    second.close();
  });
});
