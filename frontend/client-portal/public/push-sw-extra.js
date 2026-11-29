/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Phase 4 (map/memoir rollout) — Web Push event handlers.
 *
 * This file is injected into the Workbox-generated service worker via
 * `vite.config.ts`'s `workbox.importScripts` so the same SW that handles
 * the PWA app-shell precache (see vite.config.ts's comment on
 * `runtimeCaching: []`) also reacts to `push` and `notificationclick`
 * events, without us hand-writing a full custom service worker.
 *
 * Runs in the service worker's global scope (`self`), NOT the page — no
 * access to React state, `window`, or the DOM. Keep this file dependency-
 * free and defensive: a malformed push payload must never throw and break
 * the SW.
 */

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch (_err) {
    // Non-JSON push payload (or none) — fall back to a generic notification
    // rather than letting the handler throw.
    payload = {};
  }

  const title = payload.title || "Big Ten Safaris";
  const body = payload.body || "You have a new update on your safari.";
  const url = payload.url || "/client/";

  const options = {
    body,
    icon: "/client/icon-192.png",
    badge: "/client/icon-192.png",
    data: { url },
    tag: payload.tag || "big-ten-safaris-notification",
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/client/";

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes(url) && "focus" in client) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(url);
      }
      return undefined;
    }),
  );
});
