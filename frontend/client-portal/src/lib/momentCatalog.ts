/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Single source of truth for biome-aware, multi-kind journey moments
 * (fauna, flora, person_met, milestone, culture_audio).
 */

import type { SafariCase } from "../types";

export type MomentKind =
  | "fauna"
  | "flora"
  | "person_met"
  | "milestone"
  | "culture_audio";

export type VisibilityScope = "private" | "guide" | "trail_pulse";

export type PersonRole =
  | "guide"
  | "porter"
  | "fellow_traveler"
  | "ranger"
  | "local_host";

export type SafariBiome =
  | "alpine"
  | "river_adventure"
  | "rainforest_primate"
  | "savannah";

export type BiomeChip = {
  slug: string;
  label: string;
  protected?: boolean;
};

export const MOMENT_KIND_ORDER: MomentKind[] = [
  "fauna",
  "flora",
  "person_met",
  "milestone",
  "culture_audio",
];

export const MOMENT_KIND_META: Record<
  MomentKind,
  {
    label: string;
    shortLabel: string;
    color: string;
    tintBg: string;
    borderColor: string;
    pinPrefix: string;
    placeholder: string;
  }
> = {
  fauna: {
    label: "Wildlife",
    shortLabel: "Wildlife",
    color: "#C45C2E",
    tintBg: "rgba(196, 92, 46, 0.12)",
    borderColor: "rgba(196, 92, 46, 0.35)",
    pinPrefix: "WILDLIFE",
    placeholder: "What did you spot? Behaviour, herd movement, calls, or lighting...",
  },
  flora: {
    label: "Flora & Plants",
    shortLabel: "Flora",
    color: "#2E7D4B",
    tintBg: "rgba(46, 125, 75, 0.12)",
    borderColor: "rgba(46, 125, 75, 0.35)",
    pinPrefix: "FLORA",
    placeholder: "Describe the plant, moss, canopy, flower colour, or soil zone...",
  },
  person_met: {
    label: "Person Met",
    shortLabel: "Met",
    color: "#4F46E5",
    tintBg: "rgba(79, 70, 229, 0.11)",
    borderColor: "rgba(79, 70, 229, 0.32)",
    pinPrefix: "MET",
    placeholder: "What story did they share, or where did your paths cross on the trail?",
  },
  milestone: {
    label: "Milestone",
    shortLabel: "Milestone",
    color: "#B7811F",
    tintBg: "rgba(183, 129, 31, 0.13)",
    borderColor: "rgba(183, 129, 31, 0.38)",
    pinPrefix: "PEAK",
    placeholder: "Camp arrival, summit pass, river launch, or personal trail milestone...",
  },
  culture_audio: {
    label: "Culture & Note",
    shortLabel: "Culture",
    color: "#B45309",
    tintBg: "rgba(180, 83, 9, 0.12)",
    borderColor: "rgba(180, 83, 9, 0.35)",
    pinPrefix: "NOTE",
    placeholder: "Songs around camp, local legends, sounds of the landscape, or field reflections...",
  },
};

export const PERSON_ROLE_OPTIONS: Array<{ value: PersonRole; label: string }> = [
  { value: "guide", label: "Guide" },
  { value: "porter", label: "Porter" },
  { value: "fellow_traveler", label: "Fellow Traveler" },
  { value: "ranger", label: "Ranger" },
  { value: "local_host", label: "Local Host" },
];

export const SENSITIVE_SPECIES_SLUGS = new Set([
  "rhino",
  "black_rhino",
  "white_rhino",
  "pangolin",
  "mountain_gorilla",
  "gorilla",
]);

export function isProtectedSpecies(
  speciesSlugs: string[],
  note?: string | null,
): boolean {
  for (const slug of speciesSlugs) {
    if (SENSITIVE_SPECIES_SLUGS.has(slug.trim().toLowerCase())) {
      return true;
    }
  }
  const lowered = (note ?? "").toLowerCase();
  return /\b(rhino|black rhino|white rhino|pangolin|gorilla|mountain gorilla)\b/.test(
    lowered,
  );
}

/** Determine ecosystem biome from package, lodges, and preferences text. */
export function detectSafariBiome(
  safariCase?: Partial<SafariCase> | null,
): { biome: SafariBiome; label: string } {
  if (!safariCase) {
    return { biome: "savannah", label: "Savannah & Plains" };
  }
  const parts: string[] = [];
  if (safariCase.booking?.package_id) parts.push(safariCase.booking.package_id);
  if (safariCase.booking?.package_name) parts.push(safariCase.booking.package_name);
  for (const lodge of safariCase.booking?.lodges ?? []) {
    if (lodge.name) parts.push(lodge.name);
    if (lodge.park) parts.push(lodge.park);
  }
  for (const interest of safariCase.preferences?.interests ?? []) {
    if (interest) parts.push(interest);
  }
  const haystack = parts.join(" ").toLowerCase();

  if (/\b(rwenzori|margherita|elgon|sipi|summit|glacier|mountaineering|alpine|highland|caldera)\b/.test(haystack)) {
    return { biome: "alpine", label: "Alpine & Highland" };
  }
  if (/\b(jinja|nile|raft|rapid|kayak|bungee|bujagali|itanda)\b/.test(haystack)) {
    return { biome: "river_adventure", label: "River & Rapids" };
  }
  if (/\b(bwindi|gorilla|kibale|volcanoes|virunga|chimp|primate|rainforest|impenetrable)\b/.test(haystack)) {
    return { biome: "rainforest_primate", label: "Rainforest & Primate" };
  }
  return { biome: "savannah", label: "Savannah & Plains" };
}

const BIOME_CHIP_TABLE: Record<SafariBiome, Record<MomentKind, BiomeChip[]>> = {
  alpine: {
    fauna: [
      { slug: "ruwenzori_turaco", label: "Ruwenzori Turaco" },
      { slug: "three_horned_chameleon", label: "Three-horned Chameleon" },
      { slug: "blue_monkey", label: "Blue Monkey" },
      { slug: "rock_hyrax", label: "Rock Hyrax" },
      { slug: "malachite_sunbird", label: "Malachite Sunbird" },
      { slug: "lammergeyer", label: "Bearded Vulture" },
    ],
    flora: [
      { slug: "giant_lobelia", label: "Giant Lobelia" },
      { slug: "giant_groundsel", label: "Giant Groundsel" },
      { slug: "bamboo_zone", label: "Bamboo Zone" },
      { slug: "usnea_lichen", label: "Usnea Lichen" },
      { slug: "heather_moss", label: "Heather & Moss" },
      { slug: "everlasting_flower", label: "Helichrysum Bloom" },
    ],
    person_met: [
      { slug: "mountain_guide", label: "Mountain Guide" },
      { slug: "porter_team", label: "Porter Team" },
      { slug: "fellow_climber", label: "Fellow Climber" },
      { slug: "hut_warden", label: "Hut Warden" },
      { slug: "botanist", label: "Visiting Botanist" },
    ],
    milestone: [
      { slug: "summit_push", label: "Summit Push" },
      { slug: "glacial_tarn", label: "Glacial Tarn" },
      { slug: "hut_arrival", label: "Hut Arrival" },
      { slug: "crampon_point", label: "Crampon Briefing" },
      { slug: "bog_boardwalk", label: "Bigo Bog Crossing" },
    ],
    culture_audio: [
      { slug: "bakonzo_trail_song", label: "Bakonzo Trail Song" },
      { slug: "glacier_wind", label: "Glacier Wind" },
      { slug: "hearth_briefing", label: "Hearth Story" },
      { slug: "rain_on_tin", label: "High-Camp Storm" },
    ],
  },
  river_adventure: {
    fauna: [
      { slug: "pied_kingfisher", label: "Pied Kingfisher" },
      { slug: "african_fish_eagle", label: "African Fish Eagle" },
      { slug: "spotted_necked_otter", label: "River Otter" },
      { slug: "vervet_monkey", label: "Vervet Monkey" },
      { slug: "monitor_lizard", label: "Nile Monitor" },
      { slug: "weaver_colony", label: "Weaver Colony" },
    ],
    flora: [
      { slug: "papyrus_island", label: "Papyrus Island" },
      { slug: "fig_canopy", label: "Riverside Fig" },
      { slug: "water_hyacinth", label: "Nile Shoals Reed" },
      { slug: "mango_orchard", label: "Bank Mango Grove" },
      { slug: "bamboo_clump", label: "Riparian Bamboo" },
    ],
    person_met: [
      { slug: "river_guide", label: "River Guide" },
      { slug: "safety_kayaker", label: "Safety Kayaker" },
      { slug: "raft_crew", label: "Raft Crew" },
      { slug: "village_fisherman", label: "Nile Fisherman" },
    ],
    milestone: [
      { slug: "grade_5_rapid", label: "Grade 5 Rapid" },
      { slug: "source_of_nile", label: "Source of the Nile" },
      { slug: "bungee_jump", label: "Gorge Leap" },
      { slug: "calm_sunset_drift", label: "Calm Sunset Drift" },
    ],
    culture_audio: [
      { slug: "roaring_rapids", label: "Itanda Roar" },
      { slug: "riverside_drumming", label: "Campfire Drumming" },
      { slug: "nile_sunrise", label: "Dawn River Chant" },
    ],
  },
  rainforest_primate: {
    fauna: [
      { slug: "mountain_gorilla", label: "Mountain Gorilla", protected: true },
      { slug: "chimpanzee", label: "Chimpanzee" },
      { slug: "golden_monkey", label: "Golden Monkey" },
      { slug: "lhoest_monkey", label: "L'Hoest's Monkey" },
      { slug: "great_blue_turaco", label: "Great Blue Turaco" },
      { slug: "forest_elephant", label: "Forest Elephant" },
    ],
    flora: [
      { slug: "wild_orchid", label: "Wild Orchid" },
      { slug: "tree_fern", label: "Tree Fern" },
      { slug: "mahogany_buttress", label: "Mahogany Buttress" },
      { slug: "bamboo_thicket", label: "Montane Bamboo" },
      { slug: "strangler_fig", label: "Strangler Fig" },
    ],
    person_met: [
      { slug: "uwa_ranger", label: "UWA Ranger" },
      { slug: "senior_tracker", label: "Lead Tracker" },
      { slug: "community_craftsperson", label: "Community Artisan" },
      { slug: "fellow_trekker", label: "Trek Companion" },
    ],
    milestone: [
      { slug: "first_contact_hour", label: "First Contact" },
      { slug: "canopy_walk", label: "Canopy Ridge" },
      { slug: "waterfall_swim", label: "Forest Waterfall" },
      { slug: "crater_overlook", label: "Volcanoes Overlook" },
    ],
    culture_audio: [
      { slug: "batwa_heritage", label: "Batwa Heritage" },
      { slug: "silverback_chestbeat", label: "Forest Canopy Audio" },
      { slug: "coffee_roast", label: "Cooperative Coffee" },
    ],
  },
  savannah: {
    fauna: [
      { slug: "lion", label: "Lion" },
      { slug: "leopard", label: "Leopard" },
      { slug: "elephant", label: "Elephant" },
      { slug: "cheetah", label: "Cheetah" },
      { slug: "wildebeest", label: "Wildebeest" },
      { slug: "giraffe", label: "Giraffe" },
      { slug: "rhino", label: "Black Rhino", protected: true },
      { slug: "birdlife", label: "Raptor & Birdlife" },
    ],
    flora: [
      { slug: "baobab", label: "Ancient Baobab" },
      { slug: "umbrella_acacia", label: "Umbrella Acacia" },
      { slug: "sausage_tree", label: "Sausage Tree" },
      { slug: "whistling_thorn", label: "Whistling Thorn" },
      { slug: "fever_tree", label: "Yellow Fever Tree" },
    ],
    person_met: [
      { slug: "safari_guide", label: "Safari Guide" },
      { slug: "maasai_spotter", label: "Maasai Spotter" },
      { slug: "camp_host", label: "Camp Host" },
      { slug: "balloon_captain", label: "Balloon Captain" },
      { slug: "fellow_guest", label: "Fellow Guest" },
    ],
    milestone: [
      { slug: "river_crossing", label: "River Crossing" },
      { slug: "balloon_dawn", label: "Dawn Balloon" },
      { slug: "sundowner_kopje", label: "Kopje Sundowner" },
      { slug: "bush_breakfast", label: "Bush Breakfast" },
    ],
    culture_audio: [
      { slug: "campfire_stories", label: "Campfire Story" },
      { slug: "dawn_chorus", label: "Savannah Dawn" },
      { slug: "night_calls", label: "Night Hyena & Lion Calls" },
    ],
  },
};

export function getBiomeChips(biome: SafariBiome, kind: MomentKind): BiomeChip[] {
  return BIOME_CHIP_TABLE[biome]?.[kind] ?? BIOME_CHIP_TABLE.savannah[kind] ?? [];
}

export function formatPersonRole(role?: string | null): string {
  if (!role) return "Trail Companion";
  return role
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
