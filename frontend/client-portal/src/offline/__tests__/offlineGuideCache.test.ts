/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * offlineGuideCache.ts — save/load round-trip, null for an unknown case,
 * overwrite semantics, and delete. Mirrors `caseCache.test.ts`'s shape for
 * the Phase 6 `offlineGuides` IndexedDB store.
 */
import { describe, it, expect } from "vitest";

import { awaitRequest, offlineGuidesStore } from "../db";
import {
  deleteOfflineGuide,
  loadOfflineGuide,
  saveOfflineGuide,
  type OfflineGuidePayload,
} from "../offlineGuideCache";

function fakeGuide(caseId: string): OfflineGuidePayload {
  return {
    case_id: caseId,
    client_name: "Amara Okafor",
    travel_date: "2026-09-10",
    itinerary: [
      { id: "lodge-1", name: "Serengeti Camp", park: "Serengeti", country: "Tanzania", nights: 3 },
    ],
    faqs: [
      {
        id: "faq-1",
        company_id: "co-1",
        question: "What should I pack?",
        answer: "Neutral-colored lightweight clothing and a warm layer for game drives.",
        sort_order: 0,
        is_active: true,
        source: "manual",
      },
    ],
    generated_at: "2026-08-20T12:00:00.000Z",
  };
}

describe("offlineGuideCache", () => {
  it("round-trips a guide payload and a savedAt timestamp", async () => {
    const payload = fakeGuide("case-1");
    await saveOfflineGuide(payload);

    const loaded = await loadOfflineGuide("case-1");
    expect(loaded).not.toBeNull();
    expect(loaded!.payload).toEqual(payload);
    expect(loaded!.payload.itinerary).toHaveLength(1);
    expect(loaded!.payload.faqs[0]!.question).toBe("What should I pack?");
    expect(loaded!.savedAt).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("returns null for a case with no cached guide", async () => {
    expect(await loadOfflineGuide("never-seen")).toBeNull();
  });

  it("reads a partial v2 guide row without requiring newly additive fields", async () => {
    const legacyPayload = {
      case_id: "legacy-case",
      itinerary: [{ id: "old-lodge", name: "Old Camp", park: "Serengeti", nights: 2 }],
      faqs: [],
    };
    const store = await offlineGuidesStore("readwrite");
    await awaitRequest(store.put({ caseId: "legacy-case", payload: legacyPayload }));

    const loaded = await loadOfflineGuide("legacy-case");
    expect(loaded).not.toBeNull();
    expect(loaded!.payload).toEqual(legacyPayload);
    expect(loaded!.savedAt).toBe("");
  });

  it("overwrites the guide and advances savedAt on a second save", async () => {
    await saveOfflineGuide(fakeGuide("case-1"));
    const first = await loadOfflineGuide("case-1");
    await new Promise((resolve) => setTimeout(resolve, 5));
    await saveOfflineGuide(fakeGuide("case-1"));
    const second = await loadOfflineGuide("case-1");
    expect(first).not.toBeNull();
    expect(second).not.toBeNull();
    expect(second!.savedAt).not.toBe(first!.savedAt);
  });

  it("deletes a cached guide", async () => {
    await saveOfflineGuide(fakeGuide("case-1"));
    expect(await loadOfflineGuide("case-1")).not.toBeNull();
    await deleteOfflineGuide("case-1");
    expect(await loadOfflineGuide("case-1")).toBeNull();
  });

  it("keeps separate cases isolated from each other", async () => {
    await saveOfflineGuide(fakeGuide("case-1"));
    await saveOfflineGuide(fakeGuide("case-2"));
    const one = await loadOfflineGuide("case-1");
    const two = await loadOfflineGuide("case-2");
    expect(one!.payload.case_id).toBe("case-1");
    expect(two!.payload.case_id).toBe("case-2");
  });
});
