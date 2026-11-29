/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Debounced autosave for the Website draft. `schedule(content)` records the
 * latest local draft and (re)arms an ≈800ms debounce timer; `flush()` commits
 * immediately (used on unmount/publish so nothing is lost). Each commit PUTs
 * the full `LandingContent` with the current `If-Match` ETag and reports
 * success/conflict/error to the owner via callbacks so `Website.tsx` can update
 * the ETag or open the concurrent-edit recovery modal.
 *
 * Conflict semantics mirror the backend contract:
 * - 412 → another editor's newer draft won; `onConflict` fires.
 * - 428 → No `If-Match`/draft row (first save); treated as the same
 *   "someone-else/recover" path so the owner can reload the draft and retry.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, autosaveWebsiteDraft } from "../../api";
import type { LandingContent } from "@wanderlust/landing/schema";

const AUTOSAVE_DEBOUNCE_MS = 800;

export type AutosaveState = "idle" | "dirty" | "saving" | "saved" | "error";

export interface AutosaveApi {
  /** Record the latest local draft and debounce a save. */
  schedule: (content: LandingContent) => void;
  /** Commit immediately (flushes any pending debounce). */
  flush: () => Promise<void>;
  /** Drop any pending draft + timer (used when the owner "reloads latest"). */
  cancel: () => void;
  state: AutosaveState;
  /** Present when the last save failed (conflict/428 handled via callback). */
  error: string | null;
}

interface UseAutosaveOptions {
  /** Current ETag to send as `If-Match` (read at commit time via this getter). */
  getEtag: () => string | null;
  /** Notified with the server's new ETag after a successful save. */
  onSaved: (etag: string | null) => void;
  /** Notified on 412/428 — owner opens the recovery modal. */
  onConflict: () => void;
  /** Notified with a human-readable message for any other failure. */
  onError: (message: string) => void;
}

export function useAutosave(options: UseAutosaveOptions): AutosaveApi {
  const [state, setState] = useState<AutosaveState>("idle");
  const [error, setError] = useState<string | null>(null);

  const optionsRef = useRef(options);
  optionsRef.current = options;

  const latestRef = useRef<LandingContent | null>(null);
  const timerRef = useRef<number | null>(null);

  const commit = useCallback(async (): Promise<void> => {
    const content = latestRef.current;
    if (!content) return;

    setState("saving");
    setError(null);
    try {
      const { etag } = await autosaveWebsiteDraft(content, optionsRef.current.getEtag());
      optionsRef.current.onSaved(etag);
      setState("saved");
    } catch (err) {
      if (err instanceof ApiError && (err.status === 412 || err.status === 428)) {
        optionsRef.current.onConflict();
      } else {
        const message = err instanceof Error ? err.message : "Autosave failed";
        setError(message);
        optionsRef.current.onError(message);
      }
      setState("error");
    }
  }, []);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const schedule = useCallback((content: LandingContent) => {
    latestRef.current = content;
    setState("dirty");
    setError(null);
    clearTimer();
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      void commit();
    }, AUTOSAVE_DEBOUNCE_MS);
  }, [clearTimer, commit]);

  const flush = useCallback(async () => {
    clearTimer();
    await commit();
  }, [clearTimer, commit]);

  const cancel = useCallback(() => {
    clearTimer();
    latestRef.current = null;
    setState("idle");
    setError(null);
  }, [clearTimer]);

  // Flush any pending draft on unmount so edits are never silently dropped.
  useEffect(() => {
    return () => {
      clearTimer();
      if (latestRef.current) void commit();
    };
  }, [clearTimer, commit]);

  return { schedule, flush, cancel, state, error };
}
