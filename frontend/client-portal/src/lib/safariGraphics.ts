/**
 * Curated East African safari and lodge imagery fallbacks mirroring
 * `app/tools/safari_media.py`. Ensures package comparison cards, Safari Mode
 * experience strips, and payment summary cards always show real photography.
 */

export const CURATED_SAFARI_IMAGES = {
  rwenzori_sun: "/client/landing/rwenzori-trail-sun-800.webp",
  rwenzori_boardwalk: "/client/landing/rwenzori-boardwalk-800.webp",
  bunyonyi: "/client/landing/lake-bunyonyi.webp",
  crater_lake: "/client/landing/crater-lake-800.webp",
  summit: "/client/landing/summit-clouds-800.webp",
  migration: "/client/landing/migration-crossing.webp",
  cheetah: "/client/landing/cheetah-family-800.webp",
  zebra: "/client/landing/zebra-plains-800.webp",
  elephants: "/client/landing/desert-elephants-800.webp",
  balloon_sky: "/client/landing/balloon-sky-800.webp",
  balloon_canopy: "/client/landing/balloon-canopy-800.webp",
  zanzibar: "/client/landing/zanzibar-beach-800.webp",
  nile: "/client/landing/nile-rafting-800.webp",
} as const;

const FALLBACK_POOL = [
  CURATED_SAFARI_IMAGES.migration,
  CURATED_SAFARI_IMAGES.rwenzori_boardwalk,
  CURATED_SAFARI_IMAGES.cheetah,
  CURATED_SAFARI_IMAGES.elephants,
  CURATED_SAFARI_IMAGES.bunyonyi,
  CURATED_SAFARI_IMAGES.balloon_sky,
  CURATED_SAFARI_IMAGES.zanzibar,
] as const;

function stableHashIndex(seed: string, length: number): number {
  let acc = 0;
  for (let i = 0; i < seed.length; i += 1) {
    acc = (acc * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return acc % Math.max(length, 1);
}

export type SafariGraphicsSubject = {
  package_id?: string | null;
  name?: string | null;
  country?: string | null;
  best_for?: string | null;
  parks?: string[] | null;
};

export function curatedPackagePhoto(subject?: SafariGraphicsSubject | null): string {
  const pid = subject?.package_id ?? "";
  const name = subject?.name ?? "";
  const country = subject?.country ?? "";
  const bestFor = subject?.best_for ?? "";
  const parks = (subject?.parks ?? []).join(" ");
  const haystack = `${pid} ${name} ${parks} ${country} ${bestFor}`.toLowerCase();

  if (/zanzibar|pemba|mafia|beach|coast|diani|mombasa/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.zanzibar;
  }
  if (/rwenzori|kilimanjaro|kenya mountain|summit|peaks|alpine/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.summit;
  }
  if (/nile|jinja|raft|murchison|falls/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.nile;
  }
  if (/bwindi|mgahinga|gorilla|volcanoes|virunga/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.rwenzori_boardwalk;
  }
  if (/bunyonyi|kigezi/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.bunyonyi;
  }
  if (/queen elizabeth|kibale|chimpanzee|chimp|crater/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.crater_lake;
  }
  if (/mara|masai|maasai/.test(haystack)) {
    return haystack.includes("balloon")
      ? CURATED_SAFARI_IMAGES.balloon_sky
      : CURATED_SAFARI_IMAGES.cheetah;
  }
  if (/serengeti|migration|ndutu|grumeti/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.migration;
  }
  if (/ngorongoro|tarangire|amboseli|tsavo|samburu|elephant/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.elephants;
  }
  if (/uganda|rwanda/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.rwenzori_sun;
  }
  if (/kenya|tanzania/.test(haystack)) {
    return CURATED_SAFARI_IMAGES.zebra;
  }

  return FALLBACK_POOL[stableHashIndex(haystack || "safari", FALLBACK_POOL.length)];
}

export function resolveCardImageUrl(
  url: string | null | undefined,
  subject?: SafariGraphicsSubject | null,
): string {
  const trimmed = (url ?? "").trim();
  if (trimmed) return trimmed;
  return curatedPackagePhoto(subject);
}
