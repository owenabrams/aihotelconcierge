/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * outbox.ts — enqueue/retrieve, photo Blob round-trip, caseId isolation, and
 * the flush replay contract: 2xx (incl. deduplicated) deletes + caches the
 * snapshot, 4xx quarantines without blocking later entries, 5xx/network halts
 * and preserves order, and a mutex serializes concurrent flushes.
 *
 * `postSighting` is mocked (the real helper talks to `fetch`); `caseCache` /
 * `db` run for real against `fake-indexeddb`, so flush's `saveSnapshot` side
 * effect is verified by loading the snapshot back.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { postSighting } from "../../api";
import { loadSnapshot } from "../caseCache";
import { discardFailed, enqueue, flush, hasPending, pending } from "../outbox";
import type { OutboxEntry } from "../outbox";
import type { CaseEnvelope, SafariCase, SightingDraft } from "../../types";

vi.mock("../../api", () => ({
  postSighting: vi.fn(),
}));

function draft(caseId: string, overrides: Partial<SightingDraft> = {}): SightingDraft {
  return {
    caseId,
    note: "lion near the lodge",
    lat: -2.333,
    lng: -34.833,
    accuracy_m: 12,
    heading_deg: 180,
    photo: null,
    ...overrides,
  };
}

function fakeCase(caseId: string): SafariCase {
  return { id: caseId, current_step: "IN_TRIP" } as unknown as SafariCase;
}

/** A thrown error carrying a numeric `status`, matching `HttpError`'s shape
 *  so the outbox's duck-typed `errorStatus` classifies it. */
function httpError(status: number, message: string): Error {
  return Object.assign(new Error(message), { status });
}

describe("outbox enqueue + retrieve", () => {
  beforeEach(() => {
    vi.mocked(postSighting).mockReset();
  });

  it("mints a UUID, stamps captured_at, and retrieves the entry by caseId", async () => {
    const id = await enqueue(draft("case-a", { note: "elephant" }));
    expect(typeof id).toBe("string");
    expect(id.length).toBeGreaterThan(0);

    const entries = await pending("case-a");
    expect(entries).toHaveLength(1);
    const entry = entries[0] as OutboxEntry;
    expect(entry.id).toBe(id);
    expect(entry.caseId).toBe("case-a");
    expect(entry.note).toBe("elephant");
    expect(entry.lat).toBe(-2.333);
    expect(entry.lng).toBe(-34.833);
    expect(entry.failed).toBe(false);
    expect(entry.failReason).toBeNull();
    expect(entry.captured_at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    expect(entry.enqueuedAt).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("round-trips a photo Blob through the outbox", async () => {
    const bytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4]);
    const photo = new Blob([bytes], { type: "image/jpeg" });
    const id = await enqueue(draft("case-a", { photo }));

    const entries = await pending("case-a");
    const entry = entries[0] as OutboxEntry;
    expect(entry.id).toBe(id);
    expect(entry.photo).toBeInstanceOf(Blob);
    expect((entry.photo as Blob).type).toBe("image/jpeg");
    const roundTripped = new Uint8Array(await (entry.photo as Blob).arrayBuffer());
    expect(roundTripped).toEqual(bytes);
  });

  it("isolates entries by caseId", async () => {
    await enqueue(draft("case-a", { note: "a1" }));
    await enqueue(draft("case-b", { note: "b1" }));
    await enqueue(draft("case-a", { note: "a2" }));

    expect((await pending("case-a")).map((e) => e.note)).toEqual(["a1", "a2"]);
    expect((await pending("case-b")).map((e) => e.note)).toEqual(["b1"]);

    expect(await hasPending("case-a")).toBe(true);
    expect(await hasPending("case-b")).toBe(true);
    expect(await hasPending("case-c")).toBe(false);
  });
});

describe("outbox flush", () => {
  beforeEach(() => {
    vi.mocked(postSighting).mockReset();
  });

  it("posts multipart with the stable UUID and clears the entry on 2xx", async () => {
    const id = await enqueue(draft("case-a", { note: "sighting" }));
    const calls: { caseId: string; entryId: string }[] = [];
    vi.mocked(postSighting).mockImplementation(async (caseId, entry) => {
      calls.push({ caseId, entryId: entry.id });
      return { case: fakeCase("case-a") };
    });

    await flush("case-a");

    expect(calls).toEqual([{ caseId: "case-a", entryId: id }]);
    expect(await pending("case-a")).toHaveLength(0);
    expect(await hasPending("case-a")).toBe(false);
    // the returned envelope was cached as the fresh snapshot
    const snap = await loadSnapshot("case-a");
    expect(snap).not.toBeNull();
    expect(snap!.payload.case.id).toBe("case-a");
  });

  it("stops on a 5xx and preserves enqueue order", async () => {
    const id1 = await enqueue(draft("case-a", { note: "first" }));
    const id2 = await enqueue(draft("case-a", { note: "second" }));
    const id3 = await enqueue(draft("case-a", { note: "third" }));

    const posted: string[] = [];
    vi.mocked(postSighting).mockImplementation(async (_caseId, entry) => {
      posted.push(entry.id);
      if (entry.id === id2) throw httpError(503, "503 Service Unavailable");
      return { case: fakeCase("case-a") };
    });

    await flush("case-a");

    // first succeeded, second 503'd and halted the flush, third never attempted
    expect(posted).toEqual([id1, id2]);
    const remaining = await pending("case-a");
    expect(remaining.map((e) => e.id)).toEqual([id2, id3]);
    expect(remaining.every((e) => !e.failed)).toBe(true);
    expect(await hasPending("case-a")).toBe(true);
  });

  it("quarantines a 4xx entry without blocking later entries", async () => {
    const id1 = await enqueue(draft("case-a", { note: "x".repeat(3000) }));
    const id2 = await enqueue(draft("case-a", { note: "ok" }));

    const posted: string[] = [];
    vi.mocked(postSighting).mockImplementation(async (_caseId, entry) => {
      posted.push(entry.id);
      if (entry.id === id1) {
        throw httpError(422, "422 Unprocessable Entity — note exceeds 2000 characters");
      }
      return { case: fakeCase("case-a") };
    });

    await flush("case-a");

    // id2 was still attempted after id1 was quarantined
    expect(posted).toEqual([id1, id2]);
    const remaining = await pending("case-a");
    expect(remaining.map((e) => e.id)).toEqual([id1]);
    const failed = remaining[0] as OutboxEntry;
    expect(failed.failed).toBe(true);
    expect(failed.failReason).toContain("note exceeds 2000 characters");
    // a failed (quarantined) entry does not count as "pending sync"
    expect(await hasPending("case-a")).toBe(false);
  });

  it("treats a deduplicated replay as success and clears the entry", async () => {
    await enqueue(draft("case-a", { note: "sighting" }));
    vi.mocked(postSighting).mockResolvedValue({ case: fakeCase("case-a"), deduplicated: true });

    await flush("case-a");

    expect(await pending("case-a")).toHaveLength(0);
    expect(await hasPending("case-a")).toBe(false);
    const snap = await loadSnapshot("case-a");
    expect(snap).not.toBeNull();
  });

  it("halts on a network error (status 0) and retries nothing further", async () => {
    const id1 = await enqueue(draft("case-a", { note: "first" }));
    const id2 = await enqueue(draft("case-a", { note: "second" }));

    vi.mocked(postSighting).mockImplementation(async (_caseId, entry) => {
      if (entry.id === id1) throw httpError(0, "network error");
      return { case: fakeCase("case-a") };
    });

    await flush("case-a");

    // first failed offline → flush halted, second left untouched and unfailed
    const remaining = await pending("case-a");
    expect(remaining.map((e) => e.id)).toEqual([id1, id2]);
    expect(remaining.every((e) => !e.failed)).toBe(true);
  });

  it("serializes concurrent flushes via a mutex (no double-post)", async () => {
    await enqueue(draft("case-a", { note: "only" }));
    vi.mocked(postSighting).mockImplementation(async () => {
      // slow post so the second flush overlaps the in-flight first one
      await new Promise((resolve) => setTimeout(resolve, 5));
      return { case: fakeCase("case-a") };
    });

    await Promise.all([flush("case-a"), flush("case-a")]);

    expect(vi.mocked(postSighting)).toHaveBeenCalledTimes(1);
    expect(await pending("case-a")).toHaveLength(0);
  });

  it("discards a quarantined entry by id", async () => {
    const id1 = await enqueue(draft("case-a", { note: "bad" }));
    vi.mocked(postSighting).mockImplementation(async () => {
      throw httpError(422, "422 bad");
    });
    await flush("case-a");
    expect(await pending("case-a")).toHaveLength(1);

    await discardFailed(id1);
    expect(await pending("case-a")).toHaveLength(0);
  });
});
