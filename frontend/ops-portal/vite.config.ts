/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import path from "node:path";

const basePrefix = (process.env.VITE_BASE_PATH || "").replace(/\/+$/, "");

export default defineConfig({
  plugins: [react()],
  base: `${basePrefix}/ops/`,
  resolve: {
    alias: {
      "@wanderlust-tokens": path.resolve(__dirname, "../shared/wanderlust-tokens.css"),
    },
  },
  build: {
    outDir: "../../app/static/ops-portal",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
