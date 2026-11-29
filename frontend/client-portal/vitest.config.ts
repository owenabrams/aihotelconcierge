/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Vitest config for the client portal's non-component modules (plan §8 Task
 * 10, extended for the points-of-interest date-window filter). Scope is
 * intentionally capped — no component tests, no jsdom — every covered
 * module is pure TypeScript: `src/offline/` is exercised against
 * `fake-indexeddb` (installed as the global IndexedDB in
 * `offline/__tests__/setup.ts`), and `src/lib/poiFilter.ts` has no DOM
 * dependency at all so it runs directly under the `node` environment.
 *
 * This is a standalone config so `vite build` (which reads `vite.config.ts`)
 * and Task 9's PWA wiring are untouched; `vitest run` prefers this file.
 */
import { defineConfig } from "vitest/config";
import path from "node:path";

export default defineConfig({
  resolve: {
    alias: {
      "@wanderlust/landing": path.resolve(__dirname, "../shared/landing"),
    },
  },
  test: {
    include: [
      "src/offline/__tests__/**/*.test.ts",
      "src/tracking/__tests__/**/*.test.ts",
      "src/lib/__tests__/**/*.test.ts",
      "src/story/__tests__/**/*.test.ts",
      "src/maps/__tests__/**/*.test.ts",
      "src/landing/__tests__/**/*.test.ts",
      "src/components/__tests__/**/*.test.ts",
      "../shared/landing/__tests__/**/*.test.ts",
    ],
    setupFiles: ["src/offline/__tests__/setup.ts"],
    environment: "node",
    globals: false,
  },
});
