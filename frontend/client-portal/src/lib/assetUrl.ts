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

/**
 * Resolve a case-scoped media/asset URL for `<img>` / `<video>` tags:
 * 1) Applies subpath prefixing via `resolveClientPortalUrl` (e.g. `/aihotelconcierge`), and
 * 2) Appends `?t=<token>` when pointing at `/api/cases/...` without an existing query token.
 */
export function resolveAuthorizedMediaUrl(
  url: string | null | undefined,
  explicitToken?: string | null,
): string | null {
  if (!url) return null;
  const resolved = resolveClientPortalUrl(url);
  if (!/(?:^|\/)api\/cases\//.test(resolved) || /[?&](?:t|token)=/.test(resolved)) {
    return resolved;
  }

  let token = typeof explicitToken === "string" ? explicitToken.trim() : "";
  if (!token && typeof window !== "undefined") {
    try {
      const search = window.location?.search;
      if (search) {
        token = new URLSearchParams(search).get("t")?.trim() || "";
      }
    } catch {
      // ignore URL parse failure
    }
    if (!token) {
      try {
        token = window.localStorage?.getItem("safari_client_token")?.trim() || "";
      } catch {
        // ignore private-mode storage restrictions
      }
    }
  }
  if (!token) return resolved;
  return `${resolved}${resolved.includes("?") ? "&" : "?"}t=${encodeURIComponent(token)}`;
}
