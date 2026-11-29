/**
 * Untracked Airbnb-DLS preview config. Mirrors vite.config.ts (base /ops/,
 * /api -> :8000, wanderlust-tokens alias) and adds the preview scaffolding the
 * tracked config must not carry: bind 0.0.0.0, allow the proxied .vorflux.com
 * host, and listen on a free port (5180) so it does not collide with the
 * parallel session's 5174 ops-portal / 5175 admin-portal servers. Not committed.
 */
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  base: "/ops/",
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
    host: "0.0.0.0",
    port: 5180,
    strictPort: true,
    allowedHosts: true,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
