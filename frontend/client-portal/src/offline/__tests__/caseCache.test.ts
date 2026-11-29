/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * caseCache.ts — snapshot save/load round-trip (including the new `sightings`
 * field), null for an unknown case, and overwrite semantics for `savedAt`.
 */
import { describe, it, expect } from "vitest";

import { loadSnapshot, saveSnapshot } from "../caseCache";
import type { CaseEnvelope, SafariCase, SightingRecord } from "../../types";

function fakeEnvelope(caseId: string, sightings: SightingRecord[] = []): CaseEnvelope {
  return {
    case: {
      id: caseId,
      current_step: "IN_TRIP",
      sightings,
      trip_started_at: "2026-08-18T10:00:00.000Z",
    } as unknown as SafariCase,
  };
}

describe("caseCache snapshot", () => {
  it("round-trips a case envelope (with sightings) and a savedAt timestamp", async () => {
    const sighting: SightingRecord = {
      id: "s-1",
      captured_at: "2026-08-18T09:00:00.000Z",
      note: "leopard in a tree",
      lat: -2.1,
      lng: 34.9,
      accuracy_m: 8,
      heading_deg: 90,
      photo: { has_photo: true, url: "/api/cases/case-1/sightings/s-1/photo" },
      location_source: "client_gps",
      location_discrepancy: false,
      recorded_by: "client",
      synced_at: "2026-08-18T09:00:05.000Z",
    };
    const envelope = fakeEnvelope("case-1", [sighting]);

    await saveSnapshot(envelope);

    const loaded = await loadSnapshot("case-1");
    expect(loaded).not.toBeNull();
    expect(loaded!.payload).toEqual(envelope);
    expect(loaded!.payload.case.sightings).toHaveLength(1);
    expect(loaded!.payload.case.sightings[0]!.id).toBe("s-1");
    expect(loaded!.payload.case.trip_started_at).toBe("2026-08-18T10:00:00.000Z");
    expect(loaded!.savedAt).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("returns null for a case with no cached snapshot", async () => {
    expect(await loadSnapshot("never-seen")).toBeNull();
  });

  it("overwrites the snapshot and advances savedAt on a second save", async () => {
    await saveSnapshot(fakeEnvelope("case-1"));
    const first = await loadSnapshot("case-1");
    // wait past the ISO millisecond so the next savedAt differs
    await new Promise((resolve) => setTimeout(resolve, 5));
    await saveSnapshot(fakeEnvelope("case-1"));
    const second = await loadSnapshot("case-1");
    expect(second).not.toBeNull();
    expect(first).not.toBeNull();
    expect(second!.savedAt).not.toBe(first!.savedAt);
  });
});
