/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure "which top-level view should App.tsx render once loading has
 * settled" decision, extracted out of the render gate in `App.tsx` so it
 * can be unit-tested without mounting the app or any DOM. Mirrors the exact
 * branching that was previously inlined at the top of `App.tsx`'s render
 * body (company picker -> cinematic LandingPage -> classic StartView, once
 * a case exists it's the case views instead) -- see `App.tsx` for how each
 * outcome maps to a rendered component.
 */
import type { CompanyBranding } from "../api";
import { LANDING_OUTFITTER_SLUGS } from "./landingContent";

export type MainRouteDecision = "case" | "picker" | "landing" | "start";

export type MainRouteInput = {
  /** Whether a resolved safari case exists -- once true, the case views
   *  (Journey/Proposal/PreDeparture/etc.) take over regardless of outfitter
   *  or `showClassicStart`. */
  hasSafariCase: boolean;
  /** Null until a company is chosen on the picker, restored from
   *  localStorage, or resolved from a shared `?outfitter=<slug>` link. */
  companyBranding: CompanyBranding | null;
  /** "Resume my journey" (header button or the sheet's resume link) flips
   *  this true to fall back to the classic StartView instead of the
   *  cinematic LandingPage, without touching case/token restore logic. */
  showClassicStart: boolean;
};

/** Decides the top-level view for a visitor with no case context yet (or
 *  one already resolved). Outcomes:
 *  - `"case"` -- a safari case exists; render the case-step views.
 *  - `"picker"` -- no case, no outfitter chosen yet; render `CompanyPicker`.
 *  - `"landing"` -- no case, outfitter opted into the cinematic landing page
 *    (per-company `landing_enabled`, falling back to the static
 *    `LANDING_OUTFITTER_SLUGS` list until the backend ships the flag), and
 *    the visitor hasn't asked to skip it.
 *  - `"start"` -- no case, and either the outfitter doesn't use the landing
 *    page or the visitor chose "Resume my journey"; render classic
 *    `StartView` + magic-link form. */
export function decideMainRoute({
  hasSafariCase,
  companyBranding,
  showClassicStart,
}: MainRouteInput): MainRouteDecision {
  if (hasSafariCase) return "case";
  if (!companyBranding) return "picker";
  const landingEnabled =
    companyBranding.landing_enabled === true ||
    LANDING_OUTFITTER_SLUGS.includes(companyBranding.slug);
  if (landingEnabled && !showClassicStart) return "landing";
  return "start";
}
