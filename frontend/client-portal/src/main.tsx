/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import React from "react";
import ReactDOM from "react-dom/client";

import App from "./App";
import { PWAUpdateToast } from "./components/PWAUpdateToast";
import "@wanderlust-tokens";
import "./styles.css";
import "./styles/tripHub.css";

// Auto-heal from stale dynamic chunk imports on new deployments
if (typeof window !== "undefined") {
  window.addEventListener("vite:preloadError", (event) => {
    console.warn("Vite dynamic chunk preload failed (new deploy detected). Reloading page...", event);
    window.location.reload();
  });

  window.addEventListener("unhandledrejection", (event) => {
    const msg = String(event.reason?.message || event.reason || "");
    if (
      msg.includes("Failed to fetch dynamically imported module") ||
      msg.includes("error loading dynamically imported module") ||
      msg.includes("Loading chunk")
    ) {
      console.warn("Dynamic chunk failed to load; refreshing to synchronize client bundles...", event.reason);
      const reloadKey = "chunk_error_reload_" + window.location.pathname;
      const lastReload = sessionStorage.getItem(reloadKey);
      const now = Date.now();
      if (!lastReload || now - Number(lastReload) > 10_000) {
        sessionStorage.setItem(reloadKey, String(now));
        window.location.reload();
      }
    }
  });
}

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("#root element not found");
}

ReactDOM.createRoot(rootElement).render(
  <React.StrictMode>
    <App />
    <PWAUpdateToast />
  </React.StrictMode>,
);
