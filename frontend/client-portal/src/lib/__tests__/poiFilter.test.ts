/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for the points-of-interest date-window filter (`lib/poiFilter.ts`).
 * Mirrors the fixture pattern used by the backend's
 * `tests/integration/test_points_of_interest.py::test_client_map_sees_permanent_and_current_event_pois_only`
 * so the client-side defensive re-check and the server-side filter are
 * exercised against the same four POI shapes: permanent, currently active,
 * expired, and not-yet-started.
 */
import { describe, expect, it } from "vitest";

import { filterCurrentlyRelevantPois, isPoiCurrentlyRelevant } from "../poiFilter";

const NOW = new Date("2026-08-19T16:00:00Z");

describe("isPoiCurrentlyRelevant", () => {
  it("treats a POI with no starts_at/ends_at as always relevant (permanent landmark)", () => {
    expect(
      isPoiCurrentlyRelevant({ starts_at: null, ends_at: null }, NOW),
    ).toBe(true);
  });

  it("treats a POI whose window includes now as relevant (currently active event)", () => {
    expect(
      isPoiCurrentlyRelevant(
        { starts_at: "2026-07-20T16:01:52Z", ends_at: "2026-08-29T16:01:52Z" },
        NOW,
      ),
    ).toBe(true);
  });

  it("treats a POI whose window ended before now as not relevant (expired event)", () => {
    expect(
      isPoiCurrentlyRelevant(
        { starts_at: "2026-06-20T16:01:52Z", ends_at: "2026-07-20T16:01:52Z" },
        NOW,
      ),
    ).toBe(false);
  });

  it("treats a POI whose window starts after now as not relevant (future event)", () => {
    expect(
      isPoiCurrentlyRelevant(
        { starts_at: "2026-10-18T16:01:52Z", ends_at: "2026-11-17T16:01:52Z" },
        NOW,
      ),
    ).toBe(false);
  });

  it("treats an open-ended starts_at-only window as relevant once started", () => {
    expect(
      isPoiCurrentlyRelevant({ starts_at: "2026-08-01T00:00:00Z", ends_at: null }, NOW),
    ).toBe(true);
  });

  it("treats an open-ended starts_at-only window as not relevant before it starts", () => {
    expect(
      isPoiCurrentlyRelevant({ starts_at: "2026-09-01T00:00:00Z", ends_at: null }, NOW),
    ).toBe(false);
  });

  it("treats an open-ended ends_at-only window as relevant before it ends", () => {
    expect(
      isPoiCurrentlyRelevant({ starts_at: null, ends_at: "2026-09-01T00:00:00Z" }, NOW),
    ).toBe(true);
  });

  it("treats an open-ended ends_at-only window as not relevant after it ends", () => {
    expect(
      isPoiCurrentlyRelevant({ starts_at: null, ends_at: "2026-08-01T00:00:00Z" }, NOW),
    ).toBe(false);
  });

  it("defaults `now` to the current wall-clock time when omitted", () => {
    // A window that started 1 day ago and ends in 1 day is relevant "right now"
    // regardless of when the test suite happens to run.
    const oneDayMs = 24 * 60 * 60 * 1000;
    const starts = new Date(Date.now() - oneDayMs).toISOString();
    const ends = new Date(Date.now() + oneDayMs).toISOString();
    expect(isPoiCurrentlyRelevant({ starts_at: starts, ends_at: ends })).toBe(true);
  });
});

describe("filterCurrentlyRelevantPois", () => {
  it("mirrors the backend's fixture: keeps permanent + current event, drops expired + future", () => {
    const pois = [
      {
        id: "ranger-post",
        name: "Ishasha Ranger Post",
        starts_at: null,
        ends_at: null,
      },
      {
        id: "migration-current",
        name: "Wildebeest Migration Crossing",
        starts_at: "2026-07-20T16:01:52Z",
        ends_at: "2026-08-29T16:01:52Z",
      },
      {
        id: "festival-expired",
        name: "Last Month's Cultural Festival",
        starts_at: "2026-06-20T16:01:52Z",
        ends_at: "2026-07-20T16:01:52Z",
      },
      {
        id: "migration-future",
        name: "Next Season's Great Migration",
        starts_at: "2026-10-18T16:01:52Z",
        ends_at: "2026-11-17T16:01:52Z",
      },
    ];

    const result = filterCurrentlyRelevantPois(pois, NOW);

    expect(result.map((p) => p.id)).toEqual(["ranger-post", "migration-current"]);
  });

  it("returns an empty array when given no POIs", () => {
    expect(filterCurrentlyRelevantPois([], NOW)).toEqual([]);
  });

  it("keeps all POIs when every window is permanent or currently active", () => {
    const pois = [
      { id: "a", starts_at: null, ends_at: null },
      { id: "b", starts_at: "2026-08-01T00:00:00Z", ends_at: "2026-09-01T00:00:00Z" },
    ];
    expect(filterCurrentlyRelevantPois(pois, NOW).map((p) => p.id)).toEqual(["a", "b"]);
  });
});
