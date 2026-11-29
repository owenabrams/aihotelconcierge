/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
import { defineConfig } from "vite";
import path from "node:path";
import { cpSync, existsSync } from "node:fs";
import type { Plugin } from "vite";

/** Cesium SDK assets stay outside Vite's import graph and Workbox precache. */
function copyCesiumAssets(): Plugin {
  return {
    name: "copy-cesium-assets-after-precache",
    apply: "build",
    closeBundle() {
      const source = path.resolve(__dirname, "node_modules/cesium/Build/Cesium");
      const target = path.resolve(__dirname, "../../app/static/client-portal/cesium");
      if (existsSync(source)) cpSync(source, target, { recursive: true, force: true });
    },
  };
}

const basePrefix = (process.env.VITE_BASE_PATH || "").replace(/\/+$/, "");

export default defineConfig({
  plugins: [
    react(),
    copyCesiumAssets(),
    // PWA shell (plan §8 Task 9): precaches the built app shell via Workbox
    // `generateSW` with `registerType: "autoUpdate"`. CRITICAL contract: the
    // service worker has NO runtime caching rules — `runtimeCaching: []` — so
    // `/api/*` responses are never SW-cached. Offline case data instead comes
    // from an app-managed IndexedDB snapshot (Task 10), keeping auth headers
    // and staleness under app control and the honest-UI story explicit.
    VitePWA({
      registerType: "autoUpdate",
      base: `${basePrefix}/client/`,
      // Manual registration via `virtual:pwa-register` in
      // src/components/PWAUpdateToast.tsx (so we can show the update toast) —
      // disable the plugin's auto-injected registration script to avoid a
      // double register.
      injectRegister: false,
      // The theme-color <meta> is added explicitly in index.html (the plugin's
      // auto-inject is inconsistent across versions); disable it to avoid a
      // duplicate tag.
      injectThemeColor: false,
      workbox: {
        skipWaiting: true,
        clientsClaim: true,
        globPatterns: ["**/*.{js,css,html,ico,png,svg,woff2}"],
        // Cesium is an explicit opt-in. Its dynamic chunks and SDK assets must
        // never arrive in the initial application precache.
        globIgnores: [
          "**/cesium-engine-*.js", "**/CesiumRenderer-*.js", "cesium/**",
          // Renderer fallbacks are also loaded on demand, never as part of
          // the shell's offline download.
          "**/mapbox-gl-*.js", "**/MapboxRenderer-*.js", "**/LeafletRenderer-*.js",
        ],
        // Mapbox GL is intentionally code-split; keep Workbox's limit explicit
        // so a future bundle growth is a visible build decision, not a warning.
        maximumFileSizeToCacheInBytes: 4 * 1024 * 1024,
        // NO runtime caching — explicitly exclude /api/* (and everything else
        // dynamic). Only the static shell above is precached.
        runtimeCaching: [],
        // Phase 4 (map/memoir rollout): layer Web Push `push`/
        // `notificationclick` handlers onto the generated service worker.
        // `public/push-sw-extra.js` is copied verbatim to the build output
        // root by Vite, so it sits alongside the generated `sw.js` and this
        // relative import resolves correctly under both dev and the
        // `/client/` base path.
        importScripts: ["push-sw-extra.js"],
      },
      manifest: {
        name: "Big Ten Safaris",
        short_name: "Big Ten",
        start_url: `${basePrefix}/client/`,
        display: "standalone",
        background_color: "#2E4229",
        theme_color: "#C08A2D",
        icons: [
          { src: `${basePrefix}/client/icon-192.png`, sizes: "192x192", type: "image/png" },
          { src: `${basePrefix}/client/icon-512.png`, sizes: "512x512", type: "image/png" },
          { src: `${basePrefix}/client/icon-512.png`, sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
    }),
  ],
  base: `${basePrefix}/client/`,
  resolve: {
    alias: {
      "@wanderlust-tokens": path.resolve(__dirname, "../shared/wanderlust-tokens.css"),
      "@wanderlust/landing": path.resolve(__dirname, "../shared/landing"),
    },
  },
  build: {
    outDir: "../../app/static/client-portal",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          return id.includes("/node_modules/cesium/") ? "cesium-engine" : undefined;
        },
      },
    },
  },
  server: {
    host: "0.0.0.0",
    // Allow any host (including the ephemeral *.vorflux.com preview proxy
    // hostname) to reach this dev server. Generic/permissive — no specific
    // hostname is baked in, so this is safe to keep committed.
    allowedHosts: true,
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
