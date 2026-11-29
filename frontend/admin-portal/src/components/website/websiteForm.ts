/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Pure helpers for the Website editors: re-exported `LIMITS` (shared source of
 * truth with the normaliser + backend), valid-id generation, and default
 * "empty" factories that satisfy the schema's required fields so new list
 * entries always produce a valid `LandingContent` on autosave.
 */

import {
  LIMITS,
  type LandingCard,
  type LandingChapter,
  type LandingChip,
  type LandingGuideStory,
  type LandingReview,
  type LandingStat,
} from "@wanderlust/landing/schema";

export { LIMITS };

/** Generate a lowercase id matching `LIMITS.idPattern`
 *  (`[a-z0-9][a-z0-9-]{0,99}`). Suffix is a time- + random-derived 36-radix
 *  string so concurrent additions never collide. */
export function newId(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 8);
  const time = Date.now().toString(36);
  return `${prefix}-${time}-${rand}`;
}

/** New chip with placeholder (but valid, non-empty) label/message — both are
 *  required, so a freshly added prompt is always autosave-valid. */
export function emptyChip(): LandingChip {
  return { label: "New prompt", message: "New prompt message" };
}

/** New card: id + required title/body + required chip, with placeholder text so
 *  a just-added card is autosave-valid. `kicker` is optional; image/gallery are
 *  omitted until Phase 2. */
export function emptyCard(id = newId("card")): LandingCard {
  return { id, kicker: "", title: "New card", body: "New card body", chip: emptyChip() };
}

/** New chapter. Every chapter needs a two-digit `number`, non-empty
 *  `navLabel`/`title`, and at least one card (backend `cards` min 1), so it is
 *  seeded with placeholder copy plus one empty card. */
export function emptyChapter(id = newId("chapter"), number = "00"): LandingChapter {
  return {
    id,
    number,
    navLabel: "New chapter",
    title: "New chapter",
    kicker: "",
    intro: "",
    cards: [emptyCard()],
  };
}

/** New guide (Our People) story. Required non-empty: id, name, initials, quote. */
export function emptyGuide(id = newId("guide")): LandingGuideStory {
  return { id, name: "New guide", initials: "NG", role: "", years: "", quote: "New guide quote" };
}

/** New curated review. Required non-empty: id, name, rating, quote. */
export function emptyReview(id = newId("review")): LandingReview {
  return { id, name: "New guest", trip: "", rating: 5, quote: "New review" };
}

/** New stat — value + label are both required non-empty. */
export function emptyStat(): LandingStat {
  return { value: "0", label: "New stat" };
}

/** Non-mutating array reorder used by the chapter/card arrows + drag-and-drop. */
export function move<T>(items: readonly T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) {
    return items.slice();
  }
  const next = items.slice();
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}
