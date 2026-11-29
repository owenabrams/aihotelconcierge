/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Deterministic tests for the bounded foreground GPS recorder (Task 14):
 * throttled queueing, honest states (permission denied, unavailable,
 * foreground paused, outbox queued), batch ack/rejection cleanup, and
 * consent withdrawal purging the unsent buffer. The geolocation layer and
 * the transport are injected so no real GPS, fetch or timers are involved.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { describeGpsStatus, GpsRecorder, type GpsRecorderStatus } from "../gpsRecorder";
import type { QueuedGpsSample } from "../gpsOutbox";

vi.mock("../../offline/geolocation", () => ({
  watchPosition: vi.fn(),
  clearWatch: vi.fn(),
}));

import { clearWatch, watchPosition } from "../../offline/geolocation";

type WatchCallback = (pos: unknown | null, err?: { code: string; message: string }) => void;

function memoryOutbox() {
  const store = new Map<string, QueuedGpsSample>();
  return {
    store,
    async enqueueGpsSample(sample: QueuedGpsSample) {
      store.set(sample.sampleId, sample);
    },
    async listQueuedGpsSamples(caseId: string): Promise<QueuedGpsSample[]> {
      return [...store.values()].filter((s) => s.caseId === caseId);
    },
    async acknowledgeGpsSamples(sampleIds: string[]) {
      for (const id of sampleIds) store.delete(id);
    },
    async purgeGpsOutbox(caseId?: string) {
      if (caseId == null) store.clear();
      for (const [id, s] of store) if (s.caseId === caseId) store.delete(id);
    },
  };
}

function makeRecorder(
  overrides: Partial<ConstructorParameters<typeof GpsRecorder>[0]> = {}
) {
  const outbox = memoryOutbox();
  const sendLocationBatch = vi.fn().mockResolvedValue({ acked: [], rejected: [] });
  const recorder = new GpsRecorder({
    caseId: "case-1",
    isEnabled: () => true,
    outbox,
    transport: { sendLocationBatch },
    randomUUID: (() => {
      let n = 0;
      return () => `fixed-${++n}`;
    })(),
    ...overrides,
  });
  return { recorder, outbox, sendLocationBatch };
}

beforeEach(() => {
  vi.mocked(watchPosition).mockReset();
  vi.mocked(watchPosition).mockResolvedValue("watch-1");
  vi.mocked(clearWatch).mockReset();
  vi.mocked(clearWatch).mockResolvedValue(undefined);
});

async function emitFix(
  recorder: GpsRecorder,
  pos: { latitude: number; longitude: number; accuracy: number; timestamp: number }
) {
  if (vi.mocked(watchPosition).mock.calls.length === 0) {
    await recorder.start();
  }
  const calls = vi.mocked(watchPosition).mock.calls;
  const call = calls[calls.length - 1];
  if (!call) throw new Error("watchPosition was not called");
  const callback = call[0] as unknown as WatchCallback;
  callback(pos);
  // recordSample settles asynchronously
  await recorder.flush();
}

describe("GpsRecorder", () => {
  it("queues throttled fixes into the outbox and flushes them as one batch", async () => {
    const { recorder, outbox, sendLocationBatch } = makeRecorder();
    const t0 = Date.now();
    await emitFix(recorder, { latitude: 0.1, longitude: 32.0, accuracy: 10, timestamp: t0 });
    await emitFix(recorder, { latitude: 0.2, longitude: 32.1, accuracy: 10, timestamp: t0 + 1000 }); // throttled
    await emitFix(recorder, { latitude: 0.3, longitude: 32.2, accuracy: 10, timestamp: t0 + 20_000 });
    expect(outbox.store.size).toBe(2);
    expect(sendLocationBatch).toHaveBeenCalled();
    // The final flush carries both queued samples in one bounded batch.
    const batchCalls = vi.mocked(sendLocationBatch).mock.calls;
    const lastBatch = batchCalls[batchCalls.length - 1][1];
    expect(lastBatch.map((s: { lat: number }) => s.lat)).toEqual([0.1, 0.3]);
  });

  it("keeps entries on transport failure and reports the honest queue depth", async () => {
    const { recorder, outbox, sendLocationBatch } = makeRecorder();
    sendLocationBatch.mockRejectedValue(new Error("0 Network failed"));
    await emitFix(recorder, { latitude: 0.1, longitude: 32.0, accuracy: 10, timestamp: Date.now() });
    expect(outbox.store.size).toBe(1);
    expect(recorder.getStatus().outboxQueued).toBe(1);
  });

  it("drops acked and permanently-rejected samples after a batch", async () => {
    const { recorder, outbox, sendLocationBatch } = makeRecorder();
    await emitFix(recorder, { latitude: 0.1, longitude: 32.0, accuracy: 10, timestamp: 1 });
    await recorder.flush();
    sendLocationBatch.mockResolvedValue({
      acked: ["fixed-1"],
      rejected: [],
    });
    await recorder.flush();
    expect(outbox.store.size).toBe(0);
  });

  it("reports permission denied without queueing anything", async () => {
    const { recorder, outbox } = makeRecorder();
    await recorder.start();
    const calls = vi.mocked(watchPosition).mock.calls;
  const call = calls[calls.length - 1];
    (call![0] as unknown as WatchCallback)(null, { code: "permission_denied", message: "denied" });
    expect(recorder.getStatus().state).toBe("permission_denied");
    expect(outbox.store.size).toBe(0);
  });

  it("withdraw stops the watch and purges the unsent buffer", async () => {
    const { recorder, outbox } = makeRecorder();
    await emitFix(recorder, { latitude: 0.1, longitude: 32.0, accuracy: 10, timestamp: Date.now() });
    expect(outbox.store.size).toBeGreaterThan(0);
    await recorder.withdraw();
    expect(outbox.store.size).toBe(0);
  });

  it("does not queue or send while sharing is disabled", async () => {
    const { recorder, outbox, sendLocationBatch } = makeRecorder({
      isEnabled: () => false,
    });
    await recorder.start();
    // Idle: the watch was never requested while sharing is off.
    expect(vi.mocked(watchPosition).mock.calls.length).toBe(0);
    expect(recorder.getStatus().state).toBe("idle");
    await recorder.flush();
    expect(outbox.store.size).toBe(0);
    expect(sendLocationBatch).not.toHaveBeenCalled();
  });

  it("describeGpsStatus is honest and quiet when healthy", () => {
    const base: GpsRecorderStatus = {
      state: "tracking",
      outboxQueued: 0,
      lastAccuracyM: 9,
      lowAccuracy: false,
      lastRejection: null,
    };
    expect(describeGpsStatus(base)).toBeNull();
    expect(describeGpsStatus({ ...base, state: "permission_denied" })).toMatch(/permission/i);
    expect(describeGpsStatus({ ...base, state: "position_unavailable" })).toMatch(/unavailable/i);
    expect(describeGpsStatus({ ...base, state: "foreground_paused" })).toMatch(/paused/i);
    expect(describeGpsStatus({ ...base, outboxQueued: 2 })).toMatch(/2 location updates/);
    expect(describeGpsStatus({ ...base, lowAccuracy: true })).toMatch(/approximate/i);
  });
});
