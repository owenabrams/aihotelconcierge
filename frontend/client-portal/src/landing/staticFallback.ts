/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Compiles the hardcoded `landingContent.ts` constants into a single
 * `STATIC_LANDING_CONTENT: LandingContent`. This is the frame-one fallback the
 * landing page renders before (and instead of, on 404/error) fetching the
 * published JSON — so the hero + Three.js scene never wait on the network.
 *
 * `landingContent.ts` stays the single source of those constants (re-exported
 * here, never duplicated).
 */

import {
  normaliseLandingContent,
  type LandingContent,
} from "@wanderlust/landing/schema";
import {
  CHAPTERS,
  COMPANY_STATS,
  GUIDE_STORIES,
  REVIEWS,
  ZURI_EXPLAINER,
  ZURI_SUGGESTED_QUESTIONS,
} from "./landingContent";

/** Day-one brand media paths, mirroring the backend seed (`website_landing_seed.json`). */
const STATIC_BRAND = {
  logoUrl: "/client/landing/bigten-logo.png",
  heroVideoWideUrl: "/client/landing/hero-balloon-wide.mp4",
  heroVideoPortraitUrl: "/client/landing/hero-balloon-portrait.mp4",
  posterUrlWide: "/client/landing/hero-balloon-poster-wide.jpg",
  posterUrlPortrait: "/client/landing/hero-balloon-poster.jpg",
};

/**
 * Normalised once at module load; the normaliser doubles as a compile-time
 * invariant that the static fallback always satisfies the shared limits.
 */
export const STATIC_LANDING_CONTENT: LandingContent = normaliseLandingContent({
  brand: STATIC_BRAND,
  chapters: CHAPTERS,
  guideStories: GUIDE_STORIES,
  reviews: REVIEWS,
  stats: COMPANY_STATS,
  zuriSuggestedQuestions: ZURI_SUGGESTED_QUESTIONS,
  zuriExplainer: ZURI_EXPLAINER,
  google: null,
});
