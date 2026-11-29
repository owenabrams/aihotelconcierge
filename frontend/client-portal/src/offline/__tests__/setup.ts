/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Vitest setup for `src/offline/` — installs `fake-indexeddb` as the global
 * IndexedDB. (`fake-indexeddb/auto` ships no type declarations in its exports
 * map, so we import the typed main module and assign onto the DOM-lib globals
 * `indexedDB` / `IDBKeyRange`.) The offline DB is wiped between tests via
 * `resetDB` so each test starts from an empty `bigtensafaris-offline` database.
 *
 * Node 22 exposes the Web Crypto global (`crypto.randomUUID`), `Blob`, and
 * `FormData` natively, so no further polyfills are needed.
 */
import { indexedDB as fakeIndexedDB, IDBKeyRange as fakeIDBKeyRange } from "fake-indexeddb";
import { afterEach } from "vitest";

import { resetDB } from "../db";

globalThis.indexedDB = fakeIndexedDB;
globalThis.IDBKeyRange = fakeIDBKeyRange;

afterEach(async () => {
  await resetDB();
});
