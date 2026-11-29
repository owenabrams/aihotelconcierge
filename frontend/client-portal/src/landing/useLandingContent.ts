/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * `useLandingContent(slug)` — the client-portal hook that renders the static
 * compiled landing fallback immediately and swaps in published JSON in place
 * once it arrives. On 404/network/normalisation failure it stays on the static
 * fallback (no broken page).
 *
 * `decideLandingState` is the pure, node-testable reducer behind the hook.
 */

import { useEffect, useState } from "react";

import { getLandingContent } from "../api";
import { normaliseLandingContent, type LandingContent } from "@wanderlust/landing/schema";
import { STATIC_LANDING_CONTENT } from "./staticFallback";

export type LandingStateStatus = "static" | "live" | "live-google";

export type LandingContentState = {
  content: LandingContent;
  status: LandingStateStatus;
};

/**
 * Pure reducer: turns a raw fetch result into a renderable landing state.
 * - `raw` missing (or normalisation throws) → static fallback.
 * - valid published JSON → "live" (or "live-google" when a Google snapshot is
 *   actually populated).
 */
export function decideLandingState(
  fallback: LandingContent,
  raw: unknown,
): LandingContentState {
  if (raw === null || raw === undefined) {
    return { content: fallback, status: "static" };
  }
  try {
    const content = normaliseLandingContent(raw);
    const google = content.google;
    const hasGoogle =
      google != null &&
      (google.rating != null ||
        google.review_count != null ||
        (google.latest != null && google.latest.length > 0));
    return { content, status: hasGoogle ? "live-google" : "live" };
  } catch {
    return { content: fallback, status: "static" };
  }
}

export function useLandingContent(
  slug: string,
  opts: { revision?: string | null; enabled?: boolean } = {},
): LandingContentState {
  const enabled = opts.enabled !== false;
  const [state, setState] = useState<LandingContentState>(() =>
    decideLandingState(STATIC_LANDING_CONTENT, null),
  );

  useEffect(() => {
    if (!enabled || !slug) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const fetched = await getLandingContent(slug, opts);
        if (cancelled) return;
        setState(decideLandingState(STATIC_LANDING_CONTENT, fetched.content));
      } catch {
        if (!cancelled) {
          setState(decideLandingState(STATIC_LANDING_CONTENT, null));
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [enabled, slug, opts.revision]);

  return state;
}
