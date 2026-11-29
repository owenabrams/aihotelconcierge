/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for the dedicated GPS outbox (Task 14): idempotent enqueue,
 * two-hour local expiry, bounded cap (oldest dropped first), ack cleanup and
 * consent-withdrawal purge. Runs against fake-indexeddb via the shared
 * offline test setup.
 */

import { beforeEach, describe, expect, it } from "vitest";

import {
  acknowledgeGpsSamples,
  countQueuedGpsSamples,
  enqueueGpsSample,
  isExpiredGpsSample,
  listQueuedGpsSamples,
  MAX_QUEUED_GPS_SAMPLES,
  purgeGpsOutbox,
  type QueuedGpsSample,
} from "../gpsOutbox";

function sample(overrides: Partial<QueuedGpsSample> = {}): QueuedGpsSample {
  return {
    sampleId: `sample-${Math.random().toString(16).slice(2)}`,
    caseId: "case-1",
    lat: 0.1,
    lng: 32.0,
    accuracy_m: 12,
    capturedAt: new Date().toISOString(),
    queuedAt: new Date().toISOString(),
    ...overrides,
  };
}

beforeEach(async () => {
  await purgeGpsOutbox();
});

describe("gpsOutbox", () => {
  it("queues samples oldest-capture-first", async () => {
    const now = Date.now();
    await enqueueGpsSample(sample({ sampleId: "a", capturedAt: new Date(now - 60_000).toISOString() }));
    await enqueueGpsSample(sample({ sampleId: "b", capturedAt: new Date(now - 120_000).toISOString() }));
    const queued = await listQueuedGpsSamples("case-1");
    expect(queued.map((s) => s.sampleId)).toEqual(["b", "a"]);
  });

  it("drops expired samples on read and never replays them", async () => {
    await enqueueGpsSample(sample({ sampleId: "stale", capturedAt: new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString() }));
    await enqueueGpsSample(sample({ sampleId: "fresh" }));
    const queued = await listQueuedGpsSamples("case-1");
    expect(queued.map((s) => s.sampleId)).toEqual(["fresh"]);
    expect(await countQueuedGpsSamples("case-1")).toBe(1);
  });

  it("treats unparseable capture times as expired", () => {
    expect(isExpiredGpsSample({ capturedAt: "not-a-date" })).toBe(true);
  });

  it("acknowledged samples are removed; re-ack is a no-op", async () => {
    await enqueueGpsSample(sample({ sampleId: "a" }));
    await enqueueGpsSample(sample({ sampleId: "b" }));
    await acknowledgeGpsSamples(["a"]);
    expect((await listQueuedGpsSamples("case-1")).map((s) => s.sampleId)).toEqual(["b"]);
    await acknowledgeGpsSamples(["a"]);
    expect(await countQueuedGpsSamples("case-1")).toBe(1);
  });

  it("enforces the bounded cap by dropping the oldest, never the newest", async () => {
    const base = Date.now() - MAX_QUEUED_GPS_SAMPLES * 1000;
    for (let i = 0; i < MAX_QUEUED_GPS_SAMPLES + 5; i++) {
      await enqueueGpsSample(
        sample({
          sampleId: `s-${i}`,
          capturedAt: new Date(base + i * 1000).toISOString(),
          queuedAt: new Date(base + i * 1000).toISOString(),
        })
      );
    }
    const queued = await listQueuedGpsSamples("case-1");
    expect(queued).toHaveLength(MAX_QUEUED_GPS_SAMPLES);
    expect(queued.some((s) => s.sampleId === `s-${MAX_QUEUED_GPS_SAMPLES + 4}`)).toBe(true);
    expect(queued.some((s) => s.sampleId === "s-0")).toBe(false);
  });

  it("purges a single case or everything on consent withdrawal", async () => {
    await enqueueGpsSample(sample({ sampleId: "a", caseId: "case-1" }));
    await enqueueGpsSample(sample({ sampleId: "b", caseId: "case-2" }));
    await purgeGpsOutbox("case-1");
    expect(await countQueuedGpsSamples("case-1")).toBe(0);
    expect(await countQueuedGpsSamples("case-2")).toBe(1);
    await purgeGpsOutbox();
    expect(await countQueuedGpsSamples("case-2")).toBe(0);
  });
});
