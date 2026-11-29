/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Plain-language mapping for sighting-upload failures.
 *
 * `outbox.ts`'s `flush()` quarantines a non-retryable sighting-sync failure
 * with `entry.failReason` set to the raw `HttpError` message — e.g.
 * `"415 Unsupported Media Type — photo is not a decodable image"` (see
 * `api.ts::sendMultipart`, which builds `${status} ${statusText}${detail}`).
 * That string is technically accurate but meaningless to a traveller in the
 * field, and `JournalTimeline.tsx` used to render it verbatim on the failed
 * card ("415 — photo is not a decodable image"). This module turns that raw
 * message into a plain-language explanation the traveller can act on, while
 * `entry.failReason` itself is left untouched (still logged, still available
 * for support/debugging) so this is purely a display-layer concern.
 *
 * Pure function, no DOM dependency, so it runs directly under Vitest's
 * `node` environment (see `__tests__/sightingUploadError.test.ts`). Logging
 * the technical detail (`console.warn`) is the caller's job, done once at the
 * point the failure is recorded (`outbox.ts::flush`) rather than here, so a
 * component re-rendering the friendly message repeatedly doesn't re-log it.
 */

/** Pull the leading 3-digit HTTP status off an `HttpError` message. Returns
 *  `null` for a network failure (`"network error"`, status 0) or any string
 *  that doesn't start with a status code, so the caller falls back to the
 *  generic message rather than guessing. */
function leadingHttpStatus(rawMessage: string): number | null {
  const match = /^(\d{3})\b/.exec(rawMessage.trim());
  if (!match) return null;
  const status = Number(match[1]);
  return status >= 100 && status < 600 ? status : null;
}

const UNREADABLE_PHOTO_MESSAGE =
  "That file isn't a photo we can read. Try a JPG, PNG, HEIC or WebP.";
const PHOTO_TOO_LARGE_MESSAGE = "That photo is too large. Try a smaller image.";
const GENERIC_SAVE_FAILED_MESSAGE =
  "We couldn't save that sighting. Check your connection and try again.";

/**
 * Map a sighting-upload failure to a plain-language message for the
 * traveller-facing UI. `rawMessage` is the technical detail (an
 * `HttpError.message`, or any other caught error's `message`) — never shown
 * to the client; log it with `console.warn` at the call site instead (see
 * `outbox.ts::flush`) so the detail stays observable for debugging.
 */
export function friendlySightingUploadError(rawMessage: string | null | undefined): string {
  const status = leadingHttpStatus(rawMessage ?? "");
  if (status === 415) return UNREADABLE_PHOTO_MESSAGE;
  if (status === 413) return PHOTO_TOO_LARGE_MESSAGE;
  return GENERIC_SAVE_FAILED_MESSAGE;
}
