/**
 * Untracked preview-only Vite config (Tasks 21 + 22 packages & lodges preview).
 *
 * Self-contained copy of vite.config.ts that adds the preview scaffolding the
 * tracked config must not carry: bind 0.0.0.0, allow the proxied `.vorflux.com`
 * preview host, and proxy `/api` to the sandbox-local backend on :8001 (the
 * default :8000 is held by a stale process). Not committed — git status shows
 * it as untracked scaffolding, so the working tree stays clean for the task.
 */
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  base: "/admin/",
  resolve: {
    alias: {
      "@wanderlust-tokens": path.resolve(__dirname, "../shared/wanderlust-tokens.css"),
    },
  },
  server: {
    host: "0.0.0.0",
    port: 5175,
    allowedHosts: true,
    proxy: {
      "/api": "http://127.0.0.1:8001",
    },
  },
});
