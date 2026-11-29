/** Copyright 2026 Safari Client Onboarding — SPDX-License-Identifier: Apache-2.0 */

export const GORILLA_FRAME_COUNT = 50;
export const GORILLA_IDLE_AFTER_MS = 9_000;
export const GORILLA_IDLE_PERIOD_MS = 14_000;

export function clamp(value: number, min: number, max: number): number {
  return value < min ? min : value > max ? max : value;
}

export function pointerToFrame(pointerX: number, left: number, right: number): number {
  if (right <= left) return Math.floor(GORILLA_FRAME_COUNT / 2);
  const progress = clamp((pointerX - left) / (right - left), 0, 1);
  return Math.round(progress * (GORILLA_FRAME_COUNT - 1));
}

export function isIdle(lastInputMs: number, nowMs: number): boolean {
  return nowMs - lastInputMs >= GORILLA_IDLE_AFTER_MS;
}

export function idleSweepFrame(elapsedMs: number): number {
  const phase = (elapsedMs % GORILLA_IDLE_PERIOD_MS) / GORILLA_IDLE_PERIOD_MS;
  const progress = (Math.sin(phase * Math.PI * 2 - Math.PI / 2) + 1) / 2;
  return Math.round(progress * (GORILLA_FRAME_COUNT - 1));
}
