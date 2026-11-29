/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Node-only tests for the role → capability mirror.
 */
import { describe, expect, it } from "vitest";

import { ROLE_CAPABILITIES, WEBSITE_ROLES, hasPermission } from "../roleCapabilities";

describe("ROLE_CAPABILITIES", () => {
  it("grants Administrator every website permission", () => {
    expect(ROLE_CAPABILITIES.Administrator).toEqual(
      expect.arrayContaining([
        "website:view",
        "website:edit",
        "website:edit_people",
        "website:publish",
        "website:manage_media",
        "website:upload_video",
        "staff:manage",
      ]),
    );
  });

  it("Editor can edit and request publish but not publish", () => {
    const perms = ROLE_CAPABILITIES.Editor;
    expect(hasPermission(perms, "website:edit")).toBe(true);
    expect(hasPermission(perms, "website:edit_people")).toBe(true);
    expect(hasPermission(perms, "website:manage_media")).toBe(true);
    expect(hasPermission(perms, "website:upload_video")).toBe(true);
    expect(hasPermission(perms, "website:publish")).toBe(false);
  });

  it("Contributor can only view and edit people", () => {
    expect(ROLE_CAPABILITIES.Contributor).toEqual(["website:view", "website:edit_people"]);
  });

  it("Viewer is read-only", () => {
    expect(ROLE_CAPABILITIES.Viewer).toEqual(["website:view"]);
  });

  it("hasPermission handles missing/null permissions", () => {
    expect(hasPermission(undefined, "website:view")).toBe(false);
    expect(hasPermission(null, "website:view")).toBe(false);
    expect(hasPermission([], "website:view")).toBe(false);
  });

  it("WEBSITE_ROLES is highest-privilege first", () => {
    expect(WEBSITE_ROLES).toEqual(["Administrator", "Editor", "Contributor", "Viewer"]);
  });
});
