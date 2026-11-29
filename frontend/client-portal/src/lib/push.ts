/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Phase 4 (map/memoir rollout) — client-side helpers for the Web Push
 * opt-in flow. Wraps `Notification.requestPermission()` +
 * `PushManager.subscribe()` and posts the resulting subscription to
 * `POST /api/cases/{id}/push-subscription` (see `src/api.ts`).
 *
 * Kept dependency-free and defensive: browsers without Push API support
 * (e.g. desktop Safari, some in-app webviews) must degrade to "unsupported"
 * rather than throwing, since this flow is a nice-to-have, not core to the
 * trip.
 */

import {
  getVapidPublicKey,
  registerPushSubscription,
  unregisterPushSubscription,
} from "../api";

/** Whether this browser can support Web Push notifications at all. */
export function isPushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

/** Convert a base64url-encoded VAPID public key (as returned by
 *  `GET /api/push/vapid-public-key`) into the `Uint8Array` shape
 *  `PushManager.subscribe({ applicationServerKey })` expects. */
function urlBase64ToUint8Array(base64Url: string): Uint8Array {
  const padding = "=".repeat((4 - (base64Url.length % 4)) % 4);
  const base64 = (base64Url + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export type PushOptInResult =
  | { ok: true }
  | { ok: false; reason: "unsupported" | "denied" | "error"; message?: string };

/** Ask the browser for notification permission, subscribe to Web Push via
 *  the registered service worker, and register the subscription with the
 *  server for this case. Idempotent — re-running with an existing
 *  subscription re-registers the same endpoint (server-side upsert). */
export async function optInToPush(caseId: string): Promise<PushOptInResult> {
  if (!isPushSupported()) {
    return { ok: false, reason: "unsupported" };
  }

  try {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      return { ok: false, reason: "denied" };
    }

    const registration = await navigator.serviceWorker.ready;
    const { public_key } = await getVapidPublicKey();

    let subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(public_key) as BufferSource,
      });
    }

    const json = subscription.toJSON() as {
      endpoint?: string;
      keys?: { p256dh?: string; auth?: string };
    };
    if (!json.endpoint || !json.keys?.p256dh || !json.keys?.auth) {
      return { ok: false, reason: "error", message: "Malformed subscription" };
    }

    await registerPushSubscription(caseId, {
      endpoint: json.endpoint,
      keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
    });
    return { ok: true };
  } catch (err) {
    return {
      ok: false,
      reason: "error",
      message: err instanceof Error ? err.message : "Failed to subscribe",
    };
  }
}

/** Opt out: unsubscribe the browser's push subscription and remove it from
 *  the server. Best-effort — safe to call even if never subscribed. */
export async function optOutOfPush(caseId: string): Promise<void> {
  if (!isPushSupported()) return;
  try {
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    if (!subscription) return;
    const endpoint = subscription.endpoint;
    await subscription.unsubscribe();
    await unregisterPushSubscription(caseId, endpoint);
  } catch {
    // best-effort — nothing actionable if this fails.
  }
}

/** Whether the browser currently reports an active push subscription for
 *  the SW registration (used to render the opt-in toggle's initial state). */
export async function hasActivePushSubscription(): Promise<boolean> {
  if (!isPushSupported()) return false;
  try {
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    return subscription != null;
  } catch {
    return false;
  }
}
