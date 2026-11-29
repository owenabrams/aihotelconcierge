/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * `friendlySightingUploadError` — maps a raw `HttpError` message (as thrown
 * by `api.ts::sendMultipart` and stored on a quarantined `OutboxEntry`) to
 * the plain-language message shown on a failed journal card.
 */
import { describe, expect, it } from "vitest";

import { friendlySightingUploadError } from "../sightingUploadError";

describe("friendlySightingUploadError", () => {
  it("maps 415 (undecodable photo) to a plain-language message naming supported formats", () => {
    const msg = friendlySightingUploadError(
      "415 Unsupported Media Type — photo is not a decodable image",
    );
    expect(msg).toBe("That file isn't a photo we can read. Try a JPG, PNG, HEIC or WebP.");
  });

  it("maps 413 (payload too large) to a plain-language message about file size", () => {
    const msg = friendlySightingUploadError("413 Payload Too Large — file exceeds 8MB limit");
    expect(msg).toBe("That photo is too large. Try a smaller image.");
  });

  it("maps any other non-OK status to the generic retry message", () => {
    expect(friendlySightingUploadError("422 Unprocessable Entity — note exceeds 2000 characters")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
    expect(friendlySightingUploadError("500 Internal Server Error")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
    expect(friendlySightingUploadError("403 Forbidden")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
  });

  it("falls back to the generic message for a network failure with no status", () => {
    expect(friendlySightingUploadError("network error")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
  });

  it("falls back to the generic message for null/undefined/empty input", () => {
    expect(friendlySightingUploadError(null)).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
    expect(friendlySightingUploadError(undefined)).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
    expect(friendlySightingUploadError("")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
  });

  it("does not mistake an unrelated leading number for an HTTP status", () => {
    // e.g. a message that happens to start with digits but isn't a 3-digit
    // status code shouldn't be misclassified as 415/413.
    expect(friendlySightingUploadError("4150 some other detail")).toBe(
      "We couldn't save that sighting. Check your connection and try again.",
    );
  });
});
