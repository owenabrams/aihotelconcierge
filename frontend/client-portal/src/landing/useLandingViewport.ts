/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Small viewport/media-query hooks shared by `LandingPage.tsx` (and, for
 * `prefersReducedMotion`, mirrored inline in `LandingScene.tsx` since that
 * module deliberately has no React dependency on this file to keep its
 * lazy-loaded chunk self-contained).
 */

import { useEffect, useState } from "react";

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );
  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const mql = window.matchMedia("(prefers-reduced-motion: reduce)");
    const handler = (): void => setReduced(mql.matches);
    mql.addEventListener("change", handler);
    return () => mql.removeEventListener("change", handler);
  }, []);
  return reduced;
}

/** True under a 640px viewport width -- used to pick the portrait hero video
 *  and poster instead of the desktop-wide pair. */
export function useIsNarrowViewport(): boolean {
  const breakpoint = 640;
  const [narrow, setNarrow] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth < breakpoint : false,
  );
  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const onResize = (): void => setNarrow(window.innerWidth < breakpoint);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return narrow;
}
