/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Subpath-safe URL resolver for client-portal static assets (`/client/cesium/`,
 * `/client/landing/`, `/client/models/safari/`) under both direct root mounts
 * (`/client/...`) and reverse-proxy subpath mounts (`/aihotelconcierge/client/...`).
 */

const KNOWN_SUBPATH_PREFIXES = ["/aihotelconcierge"];

export function detectAppBasePrefix(): string {
  if (typeof window !== "undefined") {
    const win = window as typeof window & { __APP_BASE_PATH__?: string };
    const injected = typeof win.__APP_BASE_PATH__ === "string" ? win.__APP_BASE_PATH__.trim() : "";
    if (injected && injected !== "/") {
      return "/" + injected.replace(/^\/+|\/+$/g, "");
    }
    const pathname = window.location?.pathname || "";
    for (const prefix of KNOWN_SUBPATH_PREFIXES) {
      if (pathname === prefix || pathname.startsWith(`${prefix}/`)) {
        return prefix;
      }
    }
  }

  const viteBase =
    (import.meta as unknown as { env?: { BASE_URL?: string } }).env?.BASE_URL || "";
  if (viteBase && viteBase !== "/" && viteBase !== "/client/" && viteBase.endsWith("/client/")) {
    return "/" + viteBase.slice(0, -"/client/".length).replace(/^\/+|\/+$/g, "");
  }

  return "";
}

/**
 * Prefix an internal `/client/...` (or `/api/...`) path with the active
 * reverse-proxy base path when mounted under a subpath like `/aihotelconcierge`.
 */
export function resolveClientPortalUrl(path: string): string {
  if (!path) return path;
  if (/^(https?:)?\/\//i.test(path) || path.startsWith("data:") || path.startsWith("blob:")) {
    return path;
  }
  const prefix = detectAppBasePrefix();
  if (!prefix) return path;
  if (path === prefix || path.startsWith(`${prefix}/`)) {
    return path;
  }
  if (path.startsWith("/")) {
    return `${prefix}${path}`;
  }
  return path;
}
