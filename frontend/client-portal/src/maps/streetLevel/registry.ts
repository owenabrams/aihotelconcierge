/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Mapillary & Bush Trail Street-Level Photogrammetry Registry.
 *
 * Provides panoramic trail imagery, Mapillary API integration via client token,
 * and local high-res curated safari trail nodes with bearing sync.
 */

import { resolveClientPortalUrl } from "../../lib/assetUrl";

export type TrailImageNode = {
  id: string;
  locationName: string;
  latitude: number;
  longitude: number;
  compassAngle: number;
  imageUrl: string;
  capturedAt: string;
  caption: string;
  tags: string[];
  caseId: string;
  expeditionId: string;
  beatTitle: string;
  dayNum: number;
};

/**
 * Curated bush trail panoramic nodes along the Greater Mara & Serengeti ecosystem.
 * Used when Mapillary coverage is sparse or offline.
 */
export const BUNDLED_SAFARI_TRAIL_NODES: TrailImageNode[] = [
  // --- Tanzania Northern Circuit ---
  {
    id: "trail-mara-crossing-01",
    locationName: "Mara River Hippo Pools · Northern Serengeti",
    latitude: -1.5832,
    longitude: 35.0315,
    compassAngle: 215,
    imageUrl: "https://images.unsplash.com/photo-1547471080-7cc2caa01a7e?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-08-14T08:15:00Z",
    caption: "Steep river embankment with wildebeest staging grounds and basking hippos along the Mara shelf.",
    tags: ["river-crossing", "migration", "wildlife"],
    caseId: "case_tz_migration_2026",
    expeditionId: "mission-02-migration-crossing",
    beatTitle: "The Great Mara River Plunge (Crossing #4)",
    dayNum: 8,
  },
  {
    id: "trail-seronera-acacia-02",
    locationName: "Central Serengeti Seronera Valley",
    latitude: -2.3325,
    longitude: 34.8329,
    compassAngle: 90,
    imageUrl: "https://images.unsplash.com/photo-1516426122078-c23e76319801?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-08-15T10:45:00Z",
    caption: "Yellow fever tree acacia woodlands with giraffe browsing near the seasonal stream.",
    tags: ["savannah", "acacia", "game-drive"],
    caseId: "case_tz_migration_2026",
    expeditionId: "mission-04-serengeti-balloon",
    beatTitle: "Serengeti Balloon Float at Dawn",
    dayNum: 7,
  },
  {
    id: "trail-ngorongoro-crater-03",
    locationName: "Ngorongoro Crater Rim Descent Track",
    latitude: -3.2421,
    longitude: 35.4851,
    compassAngle: 340,
    imageUrl: "https://images.unsplash.com/photo-1534177616072-ef7dc120449d?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-08-16T07:20:00Z",
    caption: "600-meter volcanic caldera rim view descending onto the mineral lake floor.",
    tags: ["caldera", "scenic", "crater"],
    caseId: "case_tz_migration_2026",
    expeditionId: "mission-06-ngorongoro-descent",
    beatTitle: "Ngorongoro Caldera Dawn & Black Rhino",
    dayNum: 4,
  },
  {
    id: "trail-keekorok-runway-04",
    locationName: "Keekorok Bush Airstrip Approach",
    latitude: -1.5866,
    longitude: 35.2533,
    compassAngle: 95,
    imageUrl: "https://images.unsplash.com/photo-1575550959106-5a7defe28b56?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-08-17T11:00:00Z",
    caption: "Compacted murram bush strip ready for Cessna Caravan touchdown.",
    tags: ["aviation", "bush-strip", "arrival"],
    caseId: "case_tz_migration_2026",
    expeditionId: "mission-02-migration-crossing",
    beatTitle: "Northern Serengeti Bush Landing",
    dayNum: 8,
  },
  {
    id: "trail-moru-kopjes-05",
    locationName: "Moru Kopjes Granite Outcrops",
    latitude: -2.712,
    longitude: 34.781,
    compassAngle: 180,
    imageUrl: "https://images.unsplash.com/photo-1534567153574-2b12153a87f0?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-08-18T16:30:00Z",
    caption: "Massive Precambrian granite inselbergs where resident lion prides rest in the shade.",
    tags: ["kopje", "predator", "granite"],
    caseId: "case_tz_migration_2026",
    expeditionId: "mission-07-moru-kopjes",
    beatTitle: "Sunset on Moru Kopjes",
    dayNum: 5,
  },

  // --- Uganda Gorilla & Savannah Circuit ---
  {
    id: "trail-bwindi-buhoma-06",
    locationName: "Bwindi Impenetrable Mist Trekking Trail",
    latitude: -0.9850,
    longitude: 29.6150,
    compassAngle: 165,
    imageUrl: "https://images.unsplash.com/photo-1578328819058-b69f3a3b0f6b?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-10-21T08:30:00Z",
    caption: "Dense montane rainforest canopy trail at 2,200m elevation approaching habituated gorilla nests.",
    tags: ["gorilla", "trekking", "cloud-forest", "bwindi"],
    caseId: "a69ca2b5583943ad8591446b23c439bf",
    expeditionId: "mission-03-bwindi-gorilla-canopy",
    beatTitle: "The Silverback Encounter in Rushaga",
    dayNum: 5,
  },
  {
    id: "trail-kazinga-waterfront-07",
    locationName: "Kazinga Channel Boat Launch & Banks",
    latitude: -0.1980,
    longitude: 29.9880,
    compassAngle: 245,
    imageUrl: "https://images.unsplash.com/photo-1516426122078-c23e76319801?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-10-20T16:15:00Z",
    caption: "Natural waterway linking Lake George and Lake Edward with resting hippos and shoreline buffalo herds.",
    tags: ["waterway", "kazinga", "hippo", "queen-elizabeth"],
    caseId: "a69ca2b5583943ad8591446b23c439bf",
    expeditionId: "mission-05-kazinga-waterway",
    beatTitle: "Kazinga Channel Water Safari",
    dayNum: 2,
  },
  {
    id: "trail-ishasha-figtrees-08",
    locationName: "Ishasha Riverine Fig Tree Plains",
    latitude: -0.5840,
    longitude: 29.7420,
    compassAngle: 190,
    imageUrl: "https://images.unsplash.com/photo-1534567153574-2b12153a87f0?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-10-19T14:20:00Z",
    caption: "Ancient sycamore fig trees overlooking open savannas where tree-climbing lions seek afternoon breezes.",
    tags: ["tree-lion", "savannah", "ishasha"],
    caseId: "a69ca2b5583943ad8591446b23c439bf",
    expeditionId: "mission-08-ishasha-fig-trees",
    beatTitle: "The Tree-Climbing Lions of Ishasha",
    dayNum: 4,
  },
  {
    id: "trail-mburo-kopje-09",
    locationName: "Mihingo Rock Kopje Trail · Lake Mburo",
    latitude: -0.6200,
    longitude: 30.9450,
    compassAngle: 120,
    imageUrl: "https://images.unsplash.com/photo-1547471080-7cc2caa01a7e?auto=format&fit=crop&w=1200&q=80",
    capturedAt: "2026-10-18T07:10:00Z",
    caption: "Granite kopje viewpoint overlooking acacia woodland valleys with grazing zebra and eland.",
    tags: ["kopje", "mburo", "zebra", "scenic"],
    caseId: "a69ca2b5583943ad8591446b23c439bf",
    expeditionId: "mission-10-nocturnal-walk",
    beatTitle: "Golden Hour at Mihingo Rock",
    dayNum: 1,
  },

  // --- Nile River Explorers: Grade 5 Rafting (Raft Africa) ---
  {
    id: "trail-jinja-overtime-10",
    locationName: "Overtime (Grade 5 Stepped Drop) - Victoria Nile",
    latitude: 0.5450,
    longitude: 33.0880,
    compassAngle: 345,
    imageUrl: resolveClientPortalUrl("/client/landing/nile-overtime-drop-grade5.webp"),
    capturedAt: "2026-10-15T10:45:00Z",
    caption: "High-volume Grade 5 standing crest and 4-meter stepped waterfall drop with explosive hydraulic cushions.",
    tags: ["jinja", "nile", "rafting", "overtime", "whitewater", "raftafrica"],
    caseId: "case_jinja_nile_rafting_extreme",
    expeditionId: "mission-01-jinja-nile-overtime",
    beatTitle: "Overtime Rapid: 4-Meter Stepped Waterfall Drop (Grade 5)",
    dayNum: 1,
  },
  {
    id: "trail-jinja-the-bad-place-11",
    locationName: "The Bad Place (Grade 5 Monster Hole) - Victoria Nile",
    latitude: 0.5750,
    longitude: 33.0645,
    compassAngle: 330,
    imageUrl: resolveClientPortalUrl("/client/landing/nile-the-bad-place-itanda.webp"),
    capturedAt: "2026-10-15T14:00:00Z",
    caption: "Africa's most notorious churning hydraulic keeper hole delivering weightless flips and adrenaline rushes.",
    tags: ["jinja", "nile", "bad-place", "whitewater", "extreme", "raftafrica"],
    caseId: "case_jinja_nile_rafting_extreme",
    expeditionId: "mission-01-jinja-nile-overtime",
    beatTitle: "Itanda Falls & The Bad Place: Africa's Largest Hydraulic Wave (Grade 5)",
    dayNum: 1,
  },
  {
    id: "trail-jinja-itanda-falls-12",
    locationName: "Itanda Falls ('The Butcher' Grade 5+) - Sacred Cataracts",
    latitude: 0.6002,
    longitude: 33.0577,
    compassAngle: 25,
    imageUrl: resolveClientPortalUrl("/client/landing/nile-the-bad-place-itanda.webp"),
    capturedAt: "2026-10-15T14:30:00Z",
    caption: "Roaring Grade 5+ cataracts and sacred basalt ledges where the Nile thunders through prehistoric fissures.",
    tags: ["itanda", "falls", "nile", "cataracts", "sacred", "raftafrica"],
    caseId: "case_jinja_nile_rafting_extreme",
    expeditionId: "mission-09-jinja-itanda-cataracts",
    beatTitle: "Itanda Falls ('The Butcher' Grade 5+ Roaring Cataracts)",
    dayNum: 1,
  },
];

export type TrailFilterContext = {
  caseId?: string | null;
  missionId?: string | null;
  activeBeatTitle?: string | null;
};

/**
 * Search for trail nodes filtered by active destination case, expedition, or beat.
 */
export async function fetchTrailNodes(
  lat: number,
  lng: number,
  mapillaryToken?: string | null,
  context?: TrailFilterContext | null,
): Promise<TrailImageNode[]> {
  if (mapillaryToken) {
    try {
      const bbox = `${lng - 0.05},${lat - 0.05},${lng + 0.05},${lat + 0.05}`;
      const url = `https://graph.mapillary.com/images?access_token=${encodeURIComponent(
        mapillaryToken,
      )}&fields=id,computed_geometry,thumb_1024_url,compass_angle,captured_at&bbox=${bbox}&limit=5`;
      const res = await fetch(url);
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data?.data) && data.data.length > 0) {
          return data.data.map((item: any) => ({
            id: String(item.id),
            locationName: "Mapillary Verified Track",
            latitude: item.computed_geometry.coordinates[1],
            longitude: item.computed_geometry.coordinates[0],
            compassAngle: item.compass_angle ?? 0,
            imageUrl: item.thumb_1024_url,
            capturedAt: item.captured_at,
            caption: "Street-level capture via Mapillary Open Photogrammetry.",
            tags: ["mapillary", "field-survey"],
            caseId: context?.caseId || "",
            expeditionId: context?.missionId || "",
            beatTitle: context?.activeBeatTitle || "Mapillary Track",
            dayNum: 1,
          }));
        }
      }
    } catch (e) {
      console.warn("Mapillary query failed, using bundled trail nodes:", e);
    }
  }

  // Filter bundled nodes by active destination case when provided
  let filtered = [...BUNDLED_SAFARI_TRAIL_NODES];
  if (context?.caseId) {
    const matched = filtered.filter((n) => n.caseId === context.caseId);
    if (matched.length > 0) filtered = matched;
  }

  // Sort nodes: highest priority to matching missionId or activeBeatTitle, then proximity
  return filtered.sort((a, b) => {
    const aMatchBeat = context?.activeBeatTitle && a.beatTitle.toLowerCase().includes(context.activeBeatTitle.toLowerCase()) ? -100 : 0;
    const bMatchBeat = context?.activeBeatTitle && b.beatTitle.toLowerCase().includes(context.activeBeatTitle.toLowerCase()) ? -100 : 0;
    const aMatchMission = context?.missionId && a.expeditionId === context.missionId ? -50 : 0;
    const bMatchMission = context?.missionId && b.expeditionId === context.missionId ? -50 : 0;

    const scoreA = aMatchBeat + aMatchMission;
    const scoreB = bMatchBeat + bMatchMission;
    if (scoreA !== scoreB) return scoreA - scoreB;

    const distA = Math.hypot(a.latitude - lat, a.longitude - lng);
    const distB = Math.hypot(b.latitude - lat, b.longitude - lng);
    return distA - distB;
  });
}
