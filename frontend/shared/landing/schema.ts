/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Canonical payload for the per-company landing page, shared verbatim between
 * the client-portal renderer, the admin-portal editors, and the FastAPI
 * backend (`app/website_schema.py`). Field names mirror the backend exactly —
 * do not rename keys without a matching backend change.
 *
 * This module is pure TypeScript with no DOM/React dependency so it can be
 * imported from either portal and unit-tested under the client-portal's
 * node-only Vitest.
 *
 * There is deliberately no zod dependency (none of the portal package.json
 * files include it): `normaliseLandingContent` is a hand-written guard that
 * strips unknown keys, coerces/clamps values, fills defaults, and throws a
 * `TypeError` with a dotted path when required structure is unusable.
 */

export interface LandingImage {
  src800: string;
  src1600: string;
  /** Required, non-empty after trim (backend rejects empty alt). */
  alt: string;
}

export interface LandingChip {
  label: string;
  message: string;
}

export interface LandingCard {
  id: string;
  kicker: string;
  title: string;
  body: string;
  image?: LandingImage;
  gallery?: LandingImage[];
  chip: LandingChip;
}

export interface LandingChapter {
  id: string;
  /** Two-digit chapter number, e.g. "02". */
  number: string;
  navLabel: string;
  title: string;
  kicker: string;
  intro: string;
  cards: LandingCard[];
}

export interface LandingGuideStory {
  id: string;
  name: string;
  initials: string;
  role: string;
  years: string;
  quote: string;
}

export interface LandingReview {
  id: string;
  name: string;
  trip: string;
  /** Integer 1–5. */
  rating: number;
  quote: string;
}

export interface LandingStat {
  value: string;
  label: string;
}

export interface LandingBrand {
  logoUrl?: string;
  heroVideoWideUrl?: string;
  heroVideoPortraitUrl?: string;
  posterUrlWide?: string;
  posterUrlPortrait?: string;
  faviconUrl?: string;
}

export interface GoogleReviewEntry {
  author_name: string;
  rating: number;
  text: string;
  relative_time?: string;
}

export interface GoogleReviewsSnapshot {
  place_id?: string;
  rating?: number;
  review_count?: number;
  latest?: GoogleReviewEntry[];
}

export interface LandingContent {
  brand: LandingBrand;
  chapters: LandingChapter[];
  guideStories: LandingGuideStory[];
  reviews: LandingReview[];
  stats: LandingStat[];
  zuriSuggestedQuestions: LandingChip[];
  zuriExplainer: string;
  google: GoogleReviewsSnapshot | null;
}

/**
 * Mirror of the backend `Field(...)` constraints in `app/website_schema.py`.
 * Editors share these for character counters and focus-boundary validation;
 * the normaliser clamps/truncates to the same bounds.
 */
export const LIMITS = {
  /** image/logo URL-ish refs */
  refMax: 2048,
  altMax: 512,

  chipLabelMax: 120,
  chipMessageMax: 1000,

  cardKickerMax: 160,
  cardTitleMax: 200,
  cardBodyMax: 4000,
  galleryMax: 12,

  idPattern: /^[a-z0-9][a-z0-9-]{0,99}$/,
  numberPattern: /^\d{2}$/,

  chapterNavLabelMax: 80,
  chapterTitleMax: 200,
  chapterKickerMax: 160,
  chapterIntroMax: 4000,
  cardsMax: 20,
  chaptersMax: 20,

  guideNameMax: 160,
  initialsPattern: /^\w{1,4}$/,
  guideRoleMax: 120,
  guideYearsMax: 80,
  guideQuoteMax: 1000,

  reviewNameMax: 160,
  reviewTripMax: 200,
  reviewRatingMin: 1,
  reviewRatingMax: 5,
  reviewQuoteMax: 2000,

  statValueMax: 80,
  statLabelMax: 200,

  guideStoriesMax: 50,
  reviewsMax: 50,
  statsMax: 20,
  zuriSuggestedQuestionsMax: 20,
  zuriExplainerMax: 4000,
  googleLatestMax: 5,
} as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function fail(path: string, why: string): never {
  throw new TypeError(`LandingContent.${path}: ${why}`);
}

/** Required non-empty (post-trim) string, truncated to `max` characters. */
function reqString(value: unknown, path: string, max: number): string {
  if (typeof value !== "string" || value.trim().length === 0) {
    fail(path, "expected a non-empty string");
  }
  return value.length > max ? value.slice(0, max) : value;
}

/** Optional string: missing/non-string -> "", truncated to `max` characters. */
function optString(value: unknown, max: number): string {
  if (typeof value !== "string") return "";
  return value.length > max ? value.slice(0, max) : value;
}

function reqPattern(value: unknown, path: string, pattern: RegExp, description: string): string {
  const text = reqString(value, path, 4096);
  if (!pattern.test(text)) fail(path, `expected ${description}`);
  return text;
}

function reqId(value: unknown, path: string): string {
  return reqPattern(value, path, LIMITS.idPattern, "a lowercase id (a-z0-9, hyphen, max 100 chars)");
}

function optImage(value: unknown, path: string): LandingImage | undefined {
  if (!isRecord(value)) return undefined;
  try {
    const src800 = reqString(value.src800, `${path}.src800`, LIMITS.refMax);
    const src1600 = reqString(value.src1600, `${path}.src1600`, LIMITS.refMax);
    const alt = reqString(value.alt, `${path}.alt`, LIMITS.altMax);
    return { src800, src1600, alt };
  } catch {
    // Optional media: drop a malformed entry rather than rejecting the whole
    // payload (the editor blocks empty alt before this ever reaches us).
    return undefined;
  }
}

function chip(value: unknown, path: string): LandingChip {
  if (!isRecord(value)) fail(path, "expected a chip object");
  return {
    label: reqString(value.label, `${path}.label`, LIMITS.chipLabelMax),
    message: reqString(value.message, `${path}.message`, LIMITS.chipMessageMax),
  };
}

function card(value: unknown, path: string): LandingCard {
  if (!isRecord(value)) fail(path, "expected a card object");
  const out: LandingCard = {
    id: reqId(value.id, `${path}.id`),
    kicker: optString(value.kicker, LIMITS.cardKickerMax),
    title: reqString(value.title, `${path}.title`, LIMITS.cardTitleMax),
    body: reqString(value.body, `${path}.body`, LIMITS.cardBodyMax),
    chip: chip(value.chip, `${path}.chip`),
  };
  const image = optImage(value.image, `${path}.image`);
  if (image) out.image = image;
  if (Array.isArray(value.gallery)) {
    const gallery: LandingImage[] = [];
    for (let i = 0; i < value.gallery.length && i < LIMITS.galleryMax; i += 1) {
      const entry = optImage(value.gallery[i], `${path}.gallery[${i}]`);
      if (entry) gallery.push(entry);
    }
    if (gallery.length > 0) out.gallery = gallery;
  }
  return out;
}

function chapter(value: unknown, path: string): LandingChapter {
  if (!isRecord(value)) fail(path, "expected a chapter object");
  const cards: LandingCard[] = [];
  if (Array.isArray(value.cards)) {
    for (let i = 0; i < value.cards.length && i < LIMITS.cardsMax; i += 1) {
      cards.push(card(value.cards[i], `${path}.cards[${i}]`));
    }
  }
  return {
    id: reqId(value.id, `${path}.id`),
    number: reqPattern(value.number, `${path}.number`, LIMITS.numberPattern, 'a two-digit number like "02"'),
    navLabel: reqString(value.navLabel, `${path}.navLabel`, LIMITS.chapterNavLabelMax),
    title: reqString(value.title, `${path}.title`, LIMITS.chapterTitleMax),
    kicker: optString(value.kicker, LIMITS.chapterKickerMax),
    intro: optString(value.intro, LIMITS.chapterIntroMax),
    cards,
  };
}

function guide(value: unknown, path: string): LandingGuideStory {
  if (!isRecord(value)) fail(path, "expected a guide object");
  return {
    id: reqId(value.id, `${path}.id`),
    name: reqString(value.name, `${path}.name`, LIMITS.guideNameMax),
    initials: reqPattern(value.initials, `${path}.initials`, LIMITS.initialsPattern, "1-4 word characters"),
    role: optString(value.role, LIMITS.guideRoleMax),
    years: optString(value.years, LIMITS.guideYearsMax),
    quote: reqString(value.quote, `${path}.quote`, LIMITS.guideQuoteMax),
  };
}

function coerceRating(value: unknown): number {
  const number = Math.round(Number(value));
  if (Number.isNaN(number)) return LIMITS.reviewRatingMax;
  return Math.min(LIMITS.reviewRatingMax, Math.max(LIMITS.reviewRatingMin, number));
}

function review(value: unknown, path: string): LandingReview {
  if (!isRecord(value)) fail(path, "expected a review object");
  return {
    id: reqId(value.id, `${path}.id`),
    name: reqString(value.name, `${path}.name`, LIMITS.reviewNameMax),
    trip: optString(value.trip, LIMITS.reviewTripMax),
    rating: coerceRating(value.rating),
    quote: reqString(value.quote, `${path}.quote`, LIMITS.reviewQuoteMax),
  };
}

function stat(value: unknown, path: string): LandingStat {
  if (!isRecord(value)) fail(path, "expected a stat object");
  return {
    value: reqString(value.value, `${path}.value`, LIMITS.statValueMax),
    label: reqString(value.label, `${path}.label`, LIMITS.statLabelMax),
  };
}

function brand(value: unknown): LandingBrand {
  if (!isRecord(value)) return {};
  return {
    logoUrl: optString(value.logoUrl, LIMITS.refMax) || undefined,
    heroVideoWideUrl: optString(value.heroVideoWideUrl, LIMITS.refMax) || undefined,
    heroVideoPortraitUrl: optString(value.heroVideoPortraitUrl, LIMITS.refMax) || undefined,
    posterUrlWide: optString(value.posterUrlWide, LIMITS.refMax) || undefined,
    posterUrlPortrait: optString(value.posterUrlPortrait, LIMITS.refMax) || undefined,
    faviconUrl: optString(value.faviconUrl, LIMITS.refMax) || undefined,
  };
}

function googleSnapshot(value: unknown): GoogleReviewsSnapshot | null {
  if (value === null || value === undefined) return null;
  if (!isRecord(value)) return null;
  const latest: GoogleReviewEntry[] = [];
  if (Array.isArray(value.latest)) {
    for (let i = 0; i < value.latest.length && i < LIMITS.googleLatestMax; i += 1) {
      const entry = value.latest[i];
      if (!isRecord(entry)) continue;
      latest.push({
        author_name: optString(entry.author_name, 160),
        rating: coerceRating(entry.rating),
        text: optString(entry.text, 2000),
        relative_time: optString(entry.relative_time, 80) || undefined,
      });
    }
  }
  return {
    place_id: typeof value.place_id === "string" ? value.place_id : undefined,
    rating: typeof value.rating === "number" ? value.rating : undefined,
    review_count: typeof value.review_count === "number" ? value.review_count : undefined,
    latest: latest.length > 0 ? latest : undefined,
  };
}

/**
 * Validate-and-normalise a raw landing payload into a canonical
 * `LandingContent`. Unknown keys are dropped (deep); optional media/arrays get
 * sensible defaults; ratings are clamped to 1–5; required structure raises a
 * `TypeError` naming the offending path.
 */
export function normaliseLandingContent(raw: unknown): LandingContent {
  if (!isRecord(raw)) fail("<root>", "expected a landing content object");

  const chapters: LandingChapter[] = [];
  if (Array.isArray(raw.chapters)) {
    for (let i = 0; i < raw.chapters.length && i < LIMITS.chaptersMax; i += 1) {
      chapters.push(chapter(raw.chapters[i], `chapters[${i}]`));
    }
  }

  const guideStories: LandingGuideStory[] = [];
  if (Array.isArray(raw.guideStories)) {
    for (let i = 0; i < raw.guideStories.length && i < LIMITS.guideStoriesMax; i += 1) {
      guideStories.push(guide(raw.guideStories[i], `guideStories[${i}]`));
    }
  }

  const reviews: LandingReview[] = [];
  if (Array.isArray(raw.reviews)) {
    for (let i = 0; i < raw.reviews.length && i < LIMITS.reviewsMax; i += 1) {
      reviews.push(review(raw.reviews[i], `reviews[${i}]`));
    }
  }

  const stats: LandingStat[] = [];
  if (Array.isArray(raw.stats)) {
    for (let i = 0; i < raw.stats.length && i < LIMITS.statsMax; i += 1) {
      stats.push(stat(raw.stats[i], `stats[${i}]`));
    }
  }

  const zuriSuggestedQuestions: LandingChip[] = [];
  if (Array.isArray(raw.zuriSuggestedQuestions)) {
    for (let i = 0; i < raw.zuriSuggestedQuestions.length && i < LIMITS.zuriSuggestedQuestionsMax; i += 1) {
      zuriSuggestedQuestions.push(chip(raw.zuriSuggestedQuestions[i], `zuriSuggestedQuestions[${i}]`));
    }
  }

  return {
    brand: brand(raw.brand),
    chapters,
    guideStories,
    reviews,
    stats,
    zuriSuggestedQuestions,
    zuriExplainer: optString(raw.zuriExplainer, LIMITS.zuriExplainerMax),
    google: googleSnapshot(raw.google),
  };
}
