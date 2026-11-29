/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Offline-guide payload cache (Phase 6 of the map/memoir rollout plan).
 * Mirrors `caseCache.ts`'s save/load shape exactly, but against the
 * `offlineGuides` IndexedDB store (see `db.ts`'s module docstring for why
 * this is a separate store rather than a literal reuse of
 * `saveSnapshot`/`loadSnapshot`, which are typed to `CaseEnvelope`).
 *
 * `getOfflineGuideWithFallback` (in `api.ts`) consumes `loadOfflineGuide` on
 * a fetch failure, exactly like `getCaseWithFallback` does for `loadSnapshot`.
 */

import { awaitRequest, offlineGuidesStore } from "./db";

export interface OfflineGuideItineraryEntry {
  id: string;
  name: string;
  park: string;
  country: string | null;
  nights: number;
}

export interface OfflineGuideFaq {
  id: string;
  company_id: string;
  question: string;
  answer: string;
  sort_order: number;
  is_active: boolean;
  source: string | null;
}

/** The payload shape returned by `GET /api/cases/{id}/offline-guide`. */
export interface OfflineGuidePayload {
  case_id: string;
  client_name: string | null;
  travel_date: string | null;
  itinerary: OfflineGuideItineraryEntry[];
  faqs: OfflineGuideFaq[];
  generated_at: string;
}

export type OfflineGuideRecord = {
  caseId: string;
  payload: OfflineGuidePayload;
  savedAt?: string;
};

export type OfflineGuideView = { payload: OfflineGuidePayload; savedAt: string };

/** Store (or overwrite) the latest offline-guide payload for offline use. */
export async function saveOfflineGuide(payload: OfflineGuidePayload): Promise<void> {
  const record: OfflineGuideRecord = {
    caseId: payload.case_id,
    payload,
    savedAt: new Date().toISOString(),
  };
  const store = await offlineGuidesStore("readwrite");
  await awaitRequest(store.put(record));
}

/** Load the cached offline guide for a case, or `null` when none has been saved. */
export async function loadOfflineGuide(caseId: string): Promise<OfflineGuideView | null> {
  const store = await offlineGuidesStore();
  const record = (await awaitRequest(store.get(caseId))) as OfflineGuideRecord | undefined;
  if (!record || !record.payload || typeof record.payload !== "object") return null;
  // v1/v2 cache rows can lack newly additive booking fields. Preserve the
  // operator-authored data that is present rather than failing offline mode.
  const payload = record.payload as OfflineGuidePayload;
  if (!Array.isArray(payload.itinerary) || !Array.isArray(payload.faqs)) return null;
  return { payload, savedAt: record.savedAt || "" };
}

/** Delete the cached offline guide for a case (used by "clear all" in OfflineContentPanel). */
export async function deleteOfflineGuide(caseId: string): Promise<void> {
  const store = await offlineGuidesStore("readwrite");
  await awaitRequest(store.delete(caseId));
}
