/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Tiny WebGL availability check, isolated in its own module so it can be
 * imported by the renderer-selection logic in `InTripView` WITHOUT pulling
 * the heavy `mapbox-gl` dependency into the main bundle. That lets
 * `PolarstepsMap` (which imports `mapbox-gl`) be code-split via `React.lazy`,
 * keeping the initial download small and both chunks under Workbox's
 * service-worker precache size limit.
 *
 * Defensive against non-browser / blocked contexts (SSR, sandboxed iframes).
 */
let cachedWebGLSupport: boolean | null = null;

export function supportsWebGL(): boolean {
  if (typeof window === "undefined") return false;
  if (cachedWebGLSupport !== null) return cachedWebGLSupport;
  try {
    const canvas = document.createElement("canvas");
    const gl = (canvas.getContext("webgl2") ||
      canvas.getContext("webgl") ||
      canvas.getContext("experimental-webgl")) as WebGLRenderingContext | null;
    if (!gl) {
      return false;
    }
    try {
      const ext = gl.getExtension?.("WEBGL_lose_context");
      ext?.loseContext();
    } catch {
      // ignore extension errors in test mocks
    }
    cachedWebGLSupport = true;
    return true;
  } catch {
    return false;
  }
}
