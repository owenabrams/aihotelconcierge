/** Copyright 2026 Safari Client Onboarding — SPDX-License-Identifier: Apache-2.0 */

import { describe, expect, it } from "vitest";

import {
  GORILLA_FRAME_COUNT,
  GORILLA_IDLE_AFTER_MS,
  idleSweepFrame,
  isIdle,
  pointerToFrame,
} from "../creatures/gorillaMath";

describe("gorillaMath", () => {
  it("maps the full creature bounds to all fifty frames", () => {
    expect(GORILLA_FRAME_COUNT).toBe(50);
    expect(pointerToFrame(100, 100, 500)).toBe(0);
    expect(pointerToFrame(500, 100, 500)).toBe(49);
    expect(pointerToFrame(300, 100, 500)).toBe(25);
  });

  it("clamps pointer positions outside the creature bounds", () => {
    expect(pointerToFrame(-100, 100, 500)).toBe(0);
    expect(pointerToFrame(900, 100, 500)).toBe(49);
  });

  it("waits nine seconds from page input initialization", () => {
    expect(isIdle(1_000, 1_000 + GORILLA_IDLE_AFTER_MS - 1)).toBe(false);
    expect(isIdle(1_000, 1_000 + GORILLA_IDLE_AFTER_MS)).toBe(true);
  });

  it("sweeps across the full bank and returns without a loop jump", () => {
    expect(idleSweepFrame(0)).toBe(0);
    expect(idleSweepFrame(3_500)).toBe(25);
    expect(idleSweepFrame(7_000)).toBe(49);
    expect(idleSweepFrame(14_000)).toBe(0);
  });
});
