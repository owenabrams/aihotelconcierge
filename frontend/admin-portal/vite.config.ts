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
  base: `${basePrefix}/admin/`,
  resolve: {
    alias: {
      "@wanderlust-tokens": path.resolve(__dirname, "../shared/wanderlust-tokens.css"),
      "@wanderlust/landing": path.resolve(__dirname, "../shared/landing"),
    },
  },
  build: {
    outDir: "../../app/static/admin-portal",
    emptyOutDir: true,
  },
  server: {
    // Preview proxies use hashed subdomains; restrict development host checks
    // to Vorflux rather than disabling them for every host.
    allowedHosts: [".vorflux.com"],
    host: "0.0.0.0",
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
