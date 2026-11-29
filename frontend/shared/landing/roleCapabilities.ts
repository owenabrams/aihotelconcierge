/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Client-side mirror of the server's `website:*` permission vocabulary and
 * role bundles (`app/tenant_permissions.py`). This is UI gating only — the
 * server remains authoritative for enforcement (Firebase custom claims).
 *
 * Pure TS, no DOM, node-testable.
 */

export type WebsitePermission =
  | "website:view"
  | "website:edit"
  | "website:edit_people"
  | "website:publish"
  | "website:manage_media"
  | "website:upload_video"
  | "staff:manage";

export type WebsiteRole = "Administrator" | "Editor" | "Contributor" | "Viewer";

export const ALL_WEBSITE_PERMISSIONS: WebsitePermission[] = [
  "website:view",
  "website:edit",
  "website:edit_people",
  "website:publish",
  "website:manage_media",
  "website:upload_video",
  "staff:manage",
];

/**
 * Role → capability bundle. Mirrors the server's `WEBSITE_ROLE_BUNDLES`.
 * Order is highest-privilege first so capability matrices render sanely.
 */
export const WEBSITE_ROLES: WebsiteRole[] = ["Administrator", "Editor", "Contributor", "Viewer"];

export const ROLE_CAPABILITIES: Record<WebsiteRole, WebsitePermission[]> = {
  Administrator: [...ALL_WEBSITE_PERMISSIONS],
  Editor: [
    "website:view",
    "website:edit",
    "website:edit_people",
    "website:manage_media",
    "website:upload_video",
  ],
  Contributor: ["website:view", "website:edit_people"],
  Viewer: ["website:view"],
};

export function hasPermission(
  permissions: readonly string[] | undefined | null,
  permission: WebsitePermission,
): boolean {
  if (!permissions) return false;
  return permissions.includes(permission);
}
