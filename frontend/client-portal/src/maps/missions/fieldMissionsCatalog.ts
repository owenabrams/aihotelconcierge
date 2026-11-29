/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Curated Luxury Safari & Himalayan God's Eye Expeditions Catalog.
 */

import type { MapPresetId } from "../mapTypes";

export type FieldMission = {
  id: string;
  number: number;
  title: string;
  subtitle: string;
  regionLabel?: string;
  difficulty: "SCOUT" | "RANGER" | "COMMANDER";
  durationMinutes: number;
  preset: MapPresetId;
  timeOfDay: string;
  briefing: string;
  objectives: string[];
  camera: {
    latitude: number;
    longitude: number;
    height: number;
    heading: number;
    pitch: number;
  };
  recommendedPreset: MapPresetId;
  layerIds: string[];
};

export const SAFARI_FIELD_MISSIONS: FieldMission[] = [
  {
    id: "mission-01-jinja-nile-overtime",
    number: 1,
    title: "Victoria Nile: Overtime & The Bad Place (Grade 5)",
    subtitle: "Nile River Explorers · Grade 5 Rafting Expedition",
    regionLabel: "JINJA · VICTORIA NILE",
    difficulty: "COMMANDER",
    durationMinutes: 14,
    preset: "natural",
    timeOfDay: "10:30 EAT",
    briefing:
      "Tackle the world-famous Grade 5 rapids of the Victoria Nile with Nile River Explorers (Raft Africa). Launch from Explorers River Camp at Bujagali, warm up on the flat pool with extensive safety drills, then plunge through the 4-meter drop of Overtime and the monumental hydraulic flip hole at The Bad Place.",
    objectives: [
      "Stage 09:00 AM breakfast and safety equipment fitting at Explorers River Camp (0.4841°N, 33.1636°E)",
      "Run the steep 4-meter stepped waterfall drop at Overtime (0.5450°N, 33.0880°E)",
      "Scout and punch through the churning hydraulic keeper hole at The Bad Place (0.5750°N, 33.0645°E)",
    ],
    camera: {
      latitude: 0.5750,
      longitude: 33.0645,
      height: 1450,
      heading: 345,
      pitch: -28,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-02-migration-crossing",
    number: 2,
    title: "Great Migration: Mara River Crossing",
    subtitle: "Kogatende & Lamai Wedge Corridor",
    regionLabel: "NORTHERN SERENGETI",
    difficulty: "SCOUT",
    durationMinutes: 8,
    preset: "natural",
    timeOfDay: "11:30 EAT",
    briefing:
      "Over 1.5 million wildebeest and Burchell's zebra gather along the terraced banks of the Mara River near Sayari Camp. Glide above Crossing #4 and explore geolocated witness sightings along the granite river shelf.",
    objectives: [
      "Glide over the Mara River Crossing #4 staging banks",
      "Compare Optical Satellite vs. Topographic Relief with the Imagery Split Slider",
      "Open geolocated field observations from the northern migration trail",
    ],
    camera: {
      latitude: -1.55,
      longitude: 35.05,
      height: 1850,
      heading: 210,
      pitch: -36,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-03-bwindi-gorilla-canopy",
    number: 3,
    title: "Bwindi Mist Canopy: Mountain Gorillas",
    subtitle: "Albertine Rift & Impenetrable Forest Ridge",
    regionLabel: "BWINDI · UGANDA",
    difficulty: "RANGER",
    durationMinutes: 10,
    preset: "natural",
    timeOfDay: "08:15 EAT",
    briefing:
      "Ascend from the savannah plains of Ishasha into the 2,300m montane cloud forest of Bwindi Impenetrable National Park, tracing the Rushaga trekking ridge where silverback families forage in the mist.",
    objectives: [
      "Trace the terrain-clamped trekking path from Buhoma to Rushaga",
      "Orbit the steep volcanic ridges of the Albertine Rift in 3D relief",
      "Inspect silverback troop witness media along the forest trailhead",
    ],
    camera: {
      latitude: -1.033,
      longitude: 29.667,
      height: 2800,
      heading: 155,
      pitch: -30,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-04-dawn-balloon-drift",
    number: 4,
    title: "Hot Air Balloon Sunrise Drift",
    subtitle: "380m AGL Golden Hour over Seronera",
    regionLabel: "CENTRAL SERENGETI",
    difficulty: "SCOUT",
    durationMinutes: 9,
    preset: "contrast",
    timeOfDay: "06:15 EAT",
    briefing:
      "Drift silently with the morning katabatic breeze at 380m above the Seronera River Valley. Watch long golden-hour shadows stretch across umbrella acacias and hippo pools.",
    objectives: [
      "Float at 380m AGL balloon altitude above Retima Hippo Pool",
      "Follow the easterly dawn wind vector across the open plains",
      "Drop into 1.8m eye-level basket perspective via the Contacts drawer",
    ],
    camera: {
      latitude: -2.45,
      longitude: 34.9,
      height: 1950,
      heading: 115,
      pitch: -20,
    },
    recommendedPreset: "contrast",
    layerIds: ["recorded-route", "entities"],
  },
  {
    id: "mission-05-kazinga-channel-glide",
    number: 5,
    title: "Kazinga Channel Waterway Launch",
    subtitle: "Mweya Peninsula to Lake Edward",
    regionLabel: "QUEEN ELIZABETH · UGANDA",
    difficulty: "SCOUT",
    durationMinutes: 7,
    preset: "calm",
    timeOfDay: "16:30 EAT",
    briefing:
      "Cruise the natural 32 km Kazinga Channel linking Lake George and Lake Edward, home to one of the world's densest concentrations of hippos, Nile crocodiles, and pied kingfishers.",
    objectives: [
      "Follow the low-altitude waterway glide along Mweya Peninsula",
      "Inspect shoreline elephant and buffalo herds gathering at dusk",
      "Review verified GPS boat-launch waypoints",
    ],
    camera: {
      latitude: -0.198,
      longitude: 29.988,
      height: 1650,
      heading: 235,
      pitch: -26,
    },
    recommendedPreset: "calm",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-06-ngorongoro-caldera",
    number: 6,
    title: "Ngorongoro Crater Rim to Caldera Floor",
    subtitle: "600m Volcanic Caldera Descent",
    regionLabel: "NGORONGORO · TANZANIA",
    difficulty: "COMMANDER",
    durationMinutes: 11,
    preset: "natural",
    timeOfDay: "07:30 EAT",
    briefing:
      "Descend from the 2,400m misty crater rim down the Seneto track onto the 260 sq km caldera floor to observe rare Eastern black rhinos grazing near Lake Magadi.",
    objectives: [
      "Experience the 600m 3D topographic drop from the Crater Rim",
      "Locate the black rhino sanctuary on the open caldera floor",
      "Compare crater rim elevation contours with the Imagery Split Slider",
    ],
    camera: {
      latitude: -3.216,
      longitude: 35.534,
      height: 3100,
      heading: 160,
      pitch: -38,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-07-moru-kopjes-lions",
    number: 7,
    title: "Moru Kopjes Granite Inselbergs",
    subtitle: "Golden Hour Lion Pride Sanctuary",
    regionLabel: "CENTRAL SERENGETI",
    difficulty: "RANGER",
    durationMinutes: 6,
    preset: "contrast",
    timeOfDay: "17:30 EAT",
    briefing:
      "Ancient weathered granite domes rise like islands from the Serengeti grass sea, offering prime vantage points for resident lion prides warming in the late-afternoon sun.",
    objectives: [
      "Orbit the Moru granite outcrops at low oblique angle",
      "Inspect the resident lion pride sighting pin and field photography",
      "Trace the game-drive track connecting Simba and Moru Kopjes",
    ],
    camera: {
      latitude: -2.55,
      longitude: 34.85,
      height: 1900,
      heading: 180,
      pitch: -28,
    },
    recommendedPreset: "contrast",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-08-ishasha-tree-lions",
    number: 8,
    title: "Ishasha Sycamore Fig Tree Lions",
    subtitle: "Southern Queen Elizabeth Wilderness",
    regionLabel: "ISHASHA · UGANDA",
    difficulty: "SCOUT",
    durationMinutes: 6,
    preset: "natural",
    timeOfDay: "14:00 EAT",
    briefing:
      "Explore the remote southern Ishasha plains where lions famously lounge high in the twisted limbs of ancient sycamore fig trees to catch the afternoon breeze and scan Uganda kob herds.",
    objectives: [
      "Fly to the Ntungwe River gallery forest and fig tree groves",
      "Open the verified Tree-Climbing Lion sighting card",
      "Follow the savanna corridor south toward Bwindi",
    ],
    camera: {
      latitude: -0.584,
      longitude: 29.742,
      height: 1750,
      heading: 190,
      pitch: -28,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-09-jinja-itanda-cataracts",
    number: 9,
    title: "Itanda Falls & Explorers Camp Sunset Wrap",
    subtitle: "Sacred Roaring Cataracts · Cold Beers & Fresh Wraps",
    regionLabel: "JINJA · VICTORIA NILE",
    difficulty: "RANGER",
    durationMinutes: 10,
    preset: "natural",
    timeOfDay: "14:00 EAT",
    briefing:
      "Scout Uganda's sacred roaring cataract at Itanda Falls ('The Butcher'), navigate the fast-flowing wave trains of Vengeance, celebrate with cold Nile Special beers and fresh chicken wraps at the take-out point, and return to Explorers River Camp for sunset on the Nile.",
    objectives: [
      "Fly over the monumental Class 5+ cataracts at Itanda Falls (0.6002°N, 33.0577°E)",
      "Celebrate at the take-out point with cold beers, sodas, and fresh chicken wraps (0.6170°N, 33.0505°E)",
      "Watch the golden African sunset over the Nile from Explorers River Camp deck (0.4841°N, 33.1636°E)",
    ],
    camera: {
      latitude: 0.6002,
      longitude: 33.0577,
      height: 1350,
      heading: 330,
      pitch: -30,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-10-starlight-savannah",
    number: 10,
    title: "Nocturnal Starlight Savannah Walk",
    subtitle: "Acoustic & Astral Wilderness Immersion",
    regionLabel: "LAKE MBURO · UGANDA",
    difficulty: "SCOUT",
    durationMinutes: 8,
    preset: "nvg",
    timeOfDay: "21:15 EAT",
    briefing:
      "Experience the quiet magic of the East African bush after sunset around Mihingo rock waterhole, where zebras, eland, and nocturnal bushbabies gather under equatorial starlight.",
    objectives: [
      "Switch to Night Starlight lighting over Lake Mburo escarpment",
      "Inspect the Mihingo Lodge waterhole wildlife gathering",
      "Step into 1.8m ground-level perspective along the granite kopje",
    ],
    camera: {
      latitude: -0.62,
      longitude: 30.945,
      height: 1680,
      heading: 145,
      pitch: -28,
    },
    recommendedPreset: "nvg",
    layerIds: ["recorded-route", "sightings"],
  },
  {
    id: "mission-11-rwenzori-margherita-ascent",
    number: 11,
    title: "Rwenzori Summit Push: Margherita Peak (5,109m)",
    subtitle: "Mountains of the Moon · Alpine Glacial Ascent",
    regionLabel: "RWENZORI · UGANDA",
    difficulty: "COMMANDER",
    durationMinutes: 14,
    preset: "natural",
    timeOfDay: "06:30 EAT",
    briefing:
      "Ascend from Nyakalengija Base (1,615m) through dense bamboo jungle, giant heather, Lower Bigo Bog boardwalks, and Lake Bujuku up into the glaciated alpine realm of Mount Stanley and Margherita Peak (5,109m). Zero reversals, continuous forward and upward progression.",
    objectives: [
      "Follow the authentic central circuit trail ascending from 1,615m to 5,109m",
      "Inspect the Lower Bigo Bog boardwalks and endemic giant Senecio lobelias",
      "Glide over Lake Bujuku cirque and scale the glaciated ridge to Margherita Peak",
    ],
    camera: {
      latitude: 0.3855,
      longitude: 29.8719,
      height: 5350,
      heading: 275,
      pitch: -30,
    },
    recommendedPreset: "natural",
    layerIds: ["recorded-route", "sightings"],
  },
];
