/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Plain unit tests for `decideMainRoute`, the pure top-level view decision
 * extracted out of `App.tsx`'s render gate. No DOM, no React, consistent
 * with this repo's `vitest.config.ts` scope.
 */
import { describe, expect, it } from "vitest";

import type { CompanyBranding } from "../../api";
import { decideMainRoute } from "../landingGate";

function branding(slug: string): CompanyBranding {
  return { slug } as CompanyBranding;
}

describe("decideMainRoute", () => {
  it("routes to the case views whenever a safari case exists, regardless of branding", () => {
    expect(
      decideMainRoute({ hasSafariCase: true, companyBranding: null, showClassicStart: false }),
    ).toBe("case");
    expect(
      decideMainRoute({
        hasSafariCase: true,
        companyBranding: branding("bigtensafaris"),
        showClassicStart: true,
      }),
    ).toBe("case");
  });

  it("routes to the picker when no case and no outfitter chosen yet", () => {
    expect(
      decideMainRoute({ hasSafariCase: false, companyBranding: null, showClassicStart: false }),
    ).toBe("picker");
  });

  it("routes to the cinematic landing page for a landing outfitter that hasn't opted out", () => {
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: branding("bigtensafaris"),
        showClassicStart: false,
      }),
    ).toBe("landing");
  });

  it("routes to the classic start view once the visitor asks to skip the landing page", () => {
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: branding("bigtensafaris"),
        showClassicStart: true,
      }),
    ).toBe("start");
  });

  it("routes to the classic start view for an outfitter without a cinematic landing page", () => {
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: branding("some-other-outfitter"),
        showClassicStart: false,
      }),
    ).toBe("start");
  });

  it("respects the per-company landing_enabled flag when present", () => {
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: { slug: "some-other-outfitter", landing_enabled: true } as CompanyBranding,
        showClassicStart: false,
      }),
    ).toBe("landing");

    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: { slug: "some-other-outfitter", landing_enabled: false } as CompanyBranding,
        showClassicStart: false,
      }),
    ).toBe("start");
  });

  it("keeps the legacy slug fallback active during the transition", () => {
    // `landing_enabled: false` on a slug that is still in the static list does
    // not opt it out yet — the transition fallback keeps rendering the landing
    // for bigtensafaris until the flag is authoritative and the list is removed.
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: { slug: "bigtensafaris", landing_enabled: false } as CompanyBranding,
        showClassicStart: false,
      }),
    ).toBe("landing");
  });

  it("still falls back to the static slug list while the flag is absent", () => {
    expect(
      decideMainRoute({
        hasSafariCase: false,
        companyBranding: branding("bigtensafaris"),
        showClassicStart: false,
      }),
    ).toBe("landing");
  });
});
