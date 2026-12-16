/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * OpenGeoWorld 3D Lodge & Micro-Terrain Registry.
 *
 * Maps East African safari lodges and arrival hubs to OpenGeoWorld-compatible
 * 3D Tiles 1.1 (`tileset.json`), `.glb` exports, EGM96 vertical offsets,
 * animated shoreline elevations, and honest multi-layer provenance metadata
 * ("Measured Terrain", "Mapped Trails", "Estimated Buildings", "Generated Canopy & Water").
 */

export type OpenGeoWorldProvenanceKey =
  | "measured_terrain"
  | "mapped_paths"
  | "estimated_buildings"
  | "generated_canopy_water";

export type OpenGeoWorldBiome =
  | "cloud_forest"
  | "crater_lake"
  | "savannah_channel"
  | "lakeside_hotel";

export interface LodgeStructureFootprint {
  id: string;
  label: string;
  kind: "main_lodge" | "cottage" | "deck" | "jetties";
  x: number;
  z: number;
  width: number;
  depth: number;
  height: number;
  rotationY?: number;
}

export interface OpenGeoWorldLodgeScene {
  id: string;
  lodgeName: string;
  parkName: string;
  country: string;
  latitude: number;
  longitude: number;
  elevationM: number;
  radiusM: number;
  biome: OpenGeoWorldBiome;
  glbUrl?: string;
  tilesetUrl?: string;
  geoidOffsetM?: number;
  waterLevelY?: number | null;
  description: string;
  provenance: Record<OpenGeoWorldProvenanceKey, string>;
  structures: LodgeStructureFootprint[];
}

export const OPENGEOWORLD_PROVENANCE_META: Array<{
  key: OpenGeoWorldProvenanceKey;
  label: string;
  badge: string;
}> = [
  { key: "measured_terrain", label: "Measured Terrain", badge: "DEM" },
  { key: "mapped_paths", label: "Mapped Trails & Roads", badge: "OSM" },
  { key: "estimated_buildings", label: "Estimated Structures", badge: "BLDG" },
  { key: "generated_canopy_water", label: "Generated Canopy & Water", badge: "GEN" },
];

export const OPENGEOWORLD_LODGE_SCENES: OpenGeoWorldLodgeScene[] = [
  {
    id: "bwindi-gorilla-safari-lodge",
    lodgeName: "Bwindi Gorilla Safari Lodge",
    parkName: "Bwindi Impenetrable Forest",
    country: "Uganda",
    latitude: -1.033,
    longitude: 29.68,
    elevationM: 2180,
    radiusM: 280,
    biome: "cloud_forest",
    waterLevelY: null,
    geoidOffsetM: -14.2,
    description:
      "Mist-draped montane timber chalets perched overlooking the Rushaga emerald ridge canopy.",
    provenance: {
      measured_terrain: "SRTM 30m DEM ridge contour around Buhoma-Rushaga saddle (2,180m MSL).",
      mapped_paths: "OpenStreetMap trailhead footpaths linking main dining deck to upper chalets.",
      estimated_buildings: "Extruded lodge main pavilion + 5 sloped timber cottages with viewing verandas.",
      generated_canopy_water: "Procedural Afromontane tree-fern canopy density matched to biome envelope.",
    },
    structures: [
      { id: "main-pavilion", label: "Main Forest Pavilion", kind: "main_lodge", x: 0, z: -6, width: 12, depth: 8, height: 4.5, rotationY: 0.15 },
      { id: "vista-deck", label: "Gorilla Mist Deck", kind: "deck", x: 0, z: 3, width: 10, depth: 5, height: 1.2 },
      { id: "chalet-e1", label: "Chalet I (Canopy)", kind: "cottage", x: -16, z: -12, width: 5.5, depth: 5.5, height: 3.4, rotationY: 0.4 },
      { id: "chalet-e2", label: "Chalet II (Ridge)", kind: "cottage", x: 17, z: -10, width: 5.5, depth: 5.5, height: 3.4, rotationY: -0.35 },
      { id: "chalet-e3", label: "Chalet III (Valley)", kind: "cottage", x: -18, z: 8, width: 5.5, depth: 5.5, height: 3.4, rotationY: 0.25 },
      { id: "chalet-e4", label: "Chalet IV (Moss)", kind: "cottage", x: 18, z: 9, width: 5.5, depth: 5.5, height: 3.4, rotationY: -0.2 },
    ],
  },
  {
    id: "birdnest-resort-bunyonyi",
    lodgeName: "Birdnest Resort Lake Bunyonyi",
    parkName: "Lake Bunyonyi Highlands",
    country: "Uganda",
    latitude: -1.285,
    longitude: 29.985,
    elevationM: 1962,
    radiusM: 320,
    biome: "crater_lake",
    waterLevelY: -2.2,
    geoidOffsetM: -13.8,
    description:
      "Lakeside stone cottages and boat jetty overlooking the terraced islets of Lake Bunyonyi.",
    provenance: {
      measured_terrain: "SRTM 30m crater basin slope descending to 1,962m shoreline.",
      mapped_paths: "Mapped lakeside boardwalk, kayak pier, and terrace winding steps.",
      estimated_buildings: "Waterfront clubhouse + 4 terracotta lakeside suites + canoe pier.",
      generated_canopy_water: "Animated high-altitude freshwater ripples + terraced eucalyptus stand.",
    },
    structures: [
      { id: "waterfront-club", label: "Waterfront Lodge House", kind: "main_lodge", x: -4, z: -14, width: 13, depth: 7, height: 4.2 },
      { id: "canoe-jetty", label: "Dugout Canoe Jetty", kind: "jetties", x: 2, z: 12, width: 3.2, depth: 15, height: 0.7 },
      { id: "suite-a", label: "Lakefront Suite A", kind: "cottage", x: -18, z: -8, width: 5.2, depth: 5.0, height: 3.2, rotationY: 0.3 },
      { id: "suite-b", label: "Lakefront Suite B", kind: "cottage", x: 15, z: -9, width: 5.2, depth: 5.0, height: 3.2, rotationY: -0.25 },
      { id: "sun-deck", label: "Overwater Terrace", kind: "deck", x: 8, z: 4, width: 8, depth: 6, height: 1.0 },
    ],
  },
  {
    id: "mweya-safari-lodge",
    lodgeName: "Mweya Safari Lodge",
    parkName: "Queen Elizabeth National Park",
    country: "Uganda",
    latitude: -0.25,
    longitude: 29.92,
    elevationM: 940,
    radiusM: 350,
    biome: "savannah_channel",
    waterLevelY: -2.6,
    geoidOffsetM: -15.4,
    description:
      "Elevated peninsula bluff above the Kazinga Channel looking toward the Rwenzori range.",
    provenance: {
      measured_terrain: "Escarpment ridge dropping to the Kazinga Channel waterline.",
      mapped_paths: "Game-drive loop and Kazinga launch boat pier footpath.",
      estimated_buildings: "Peninsula lodge wing + observation deck + channel boat dock.",
      generated_canopy_water: "Animated channel current shader + euphorbia candelabrum scrub.",
    },
    structures: [
      { id: "mweya-wing", label: "Peninsula Main Wing", kind: "main_lodge", x: 0, z: -12, width: 16, depth: 7, height: 4.6 },
      { id: "channel-deck", label: "Kazinga Sunset Deck", kind: "deck", x: 0, z: -2, width: 12, depth: 5, height: 1.3 },
      { id: "launch-pier", label: "Channel Boat Jetty", kind: "jetties", x: -5, z: 14, width: 4, depth: 14, height: 0.8 },
      { id: "tented-1", label: "River Suite East", kind: "cottage", x: 17, z: -6, width: 5.8, depth: 5.2, height: 3.2, rotationY: -0.2 },
      { id: "tented-2", label: "River Suite West", kind: "cottage", x: -17, z: -6, width: 5.8, depth: 5.2, height: 3.2, rotationY: 0.2 },
    ],
  },
  {
    id: "mihingo-lodge",
    lodgeName: "Mihingo Lodge",
    parkName: "Lake Mburo National Park",
    country: "Uganda",
    latitude: -0.62,
    longitude: 30.945,
    elevationM: 1290,
    radiusM: 280,
    biome: "savannah_channel",
    waterLevelY: null,
    geoidOffsetM: -15.1,
    description:
      "Granite kopje infinity-deck sanctuary surrounded by acacia savannah and Burchell's zebra herds.",
    provenance: {
      measured_terrain: "Precambrian granite kopje outcrop rising above savannah floor.",
      mapped_paths: "Kopje rock-stairway path linking lodge reception to cliffside suites.",
      estimated_buildings: "Open-beam dining pavilion + swimming ledge + kopje suites.",
      generated_canopy_water: "Procedural flat-top acacia woodland canopy clusters.",
    },
    structures: [
      { id: "kopje-dining", label: "Kopje Dining Pavilion", kind: "main_lodge", x: 0, z: -8, width: 12, depth: 7, height: 4.0 },
      { id: "granite-pool-deck", label: "Cliffside Viewing Deck", kind: "deck", x: 6, z: 2, width: 9, depth: 5, height: 1.1 },
      { id: "kopje-cottage-1", label: "Hyrax Rock Suite", kind: "cottage", x: -16, z: -4, width: 5.2, depth: 5.2, height: 3.3, rotationY: 0.35 },
      { id: "kopje-cottage-2", label: "Acacia Ridge Tent", kind: "cottage", x: 16, z: -5, width: 5.2, depth: 5.2, height: 3.3, rotationY: -0.3 },
    ],
  },
  {
    id: "khotels-entebbe",
    lodgeName: "KHotels Entebbe",
    parkName: "Lake Victoria Arrival Hub",
    country: "Uganda",
    latitude: 0.056,
    longitude: 32.463,
    elevationM: 1145,
    radiusM: 250,
    biome: "lakeside_hotel",
    waterLevelY: -2.4,
    geoidOffsetM: -15.8,
    description:
      "Lake Victoria shoreline boutique arrival hotel minutes from Entebbe International Airport.",
    provenance: {
      measured_terrain: "Entebbe peninsula coastal terrace above Lake Victoria shoreline.",
      mapped_paths: "Hotel courtyard driveway, poolside promenade, and lake overlook path.",
      estimated_buildings: "Contemporary boutique hotel block + rooftop sky lounge + pool veranda.",
      generated_canopy_water: "Animated Lake Victoria wave surface + tropical palm promenade.",
    },
    structures: [
      { id: "khotels-main", label: "KHotels Main Building", kind: "main_lodge", x: 0, z: -12, width: 18, depth: 9, height: 7.2 },
      { id: "khotels-pool-deck", label: "Courtyard Pool Deck", kind: "deck", x: 0, z: 1, width: 12, depth: 7, height: 0.8 },
      { id: "khotels-jetty", label: "Victoria Promenade Pier", kind: "jetties", x: 0, z: 15, width: 3.6, depth: 12, height: 0.7 },
    ],
  },
];

function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLng = (lng2 - lng1) * rad;
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

export function findNearbyOpenGeoWorldScene(
  latitude: number,
  longitude: number,
  maxDistanceKm = 35,
  nameHint?: string | null,
): OpenGeoWorldLodgeScene | null {
  const hint = (nameHint || "").trim().toLowerCase();
  if (hint) {
    const byHint = OPENGEOWORLD_LODGE_SCENES.find(
      (s) =>
        s.id.toLowerCase().includes(hint) ||
        s.lodgeName.toLowerCase().includes(hint) ||
        s.parkName.toLowerCase().includes(hint) ||
        hint.includes(s.lodgeName.toLowerCase()) ||
        hint.includes(s.parkName.toLowerCase()),
    );
    if (byHint) return byHint;
  }

  let best: OpenGeoWorldLodgeScene | null = null;
  let bestDist = Number.POSITIVE_INFINITY;
  for (const candidate of OPENGEOWORLD_LODGE_SCENES) {
    const d = haversineKm(latitude, longitude, candidate.latitude, candidate.longitude);
    if (d <= maxDistanceKm && d < bestDist) {
      bestDist = d;
      best = candidate;
    }
  }
  return best;
}

export function findNearestOpenGeoWorldScene(
  latitude: number,
  longitude: number,
  nameHint?: string | null,
): OpenGeoWorldLodgeScene {
  const hint = (nameHint || "").trim().toLowerCase();
  if (hint) {
    const byHint = OPENGEOWORLD_LODGE_SCENES.find(
      (s) =>
        s.id.toLowerCase().includes(hint) ||
        s.lodgeName.toLowerCase().includes(hint) ||
        s.parkName.toLowerCase().includes(hint) ||
        hint.includes(s.lodgeName.toLowerCase()),
    );
    if (byHint) return byHint;
  }

  let best = OPENGEOWORLD_LODGE_SCENES[0];
  let bestDist = Number.POSITIVE_INFINITY;
  for (const candidate of OPENGEOWORLD_LODGE_SCENES) {
    const d = haversineKm(latitude, longitude, candidate.latitude, candidate.longitude);
    if (d < bestDist) {
      bestDist = d;
      best = candidate;
    }
  }
  return best;
}
