import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { calibrateJourneyFlight, getImmersiveMapConfig, getReplayShots, getTrailCompanions } from "../api";
import type {
  AuthoredReplayShot,
  JourneyStoryItem,
  JourneyStorySegment,
  TrailCompanionItem,
} from "../types";
import { MapExperience } from "../maps/MapExperience";
import type { ImmersiveMapConfig } from "../maps/providers/config";
import type { MapEntity } from "../maps/entities/entityModel";
import { segmentFromJourneyStory } from "../maps/trails/trailModel";
import { globeSupport } from "./globeSupport";

type Props = {
  caseId: string;
  proposalToken?: string | null;
  clientName?: string | null;
  selectedStop: JourneyStoryItem | null;
  /** Authorized story segments, converted to provenance-true trails. */
  segments?: JourneyStorySegment[];
  /** Full list of journey story items (days, lodges, sightings). */
  storyItems?: JourneyStoryItem[];
  terrainProfile?: import("../types").TerrainProfile | null;
  trailCompanions?: TrailCompanionItem[];
  autoLoad?: boolean;
  onSelectStop?: (stopId: string) => void;
  onLogEncounter?: (entity: MapEntity) => void;
  onClose?: () => void;
};

/** Opt-in gateway. It does not load an engine, credential, or provider until the traveler requests it. */
export function JourneyReplay3D({
  caseId,
  proposalToken,
  clientName,
  selectedStop,
  segments = [],
  storyItems = [],
  terrainProfile = null,
  trailCompanions: trailCompanionsProp,
  autoLoad = false,
  onSelectStop,
  onLogEncounter,
  onClose,
}: Props): ReactElement {
  const support = globeSupport();
  const [config, setConfig] = useState<ImmersiveMapConfig | null>(null);
  const [replayShots, setReplayShots] = useState<AuthoredReplayShot[]>([]);
  const [fetchedCompanions, setFetchedCompanions] = useState<TrailCompanionItem[]>([]);
  const [calibratedProfile, setCalibratedProfile] = useState<import("../types").TerrainProfile | null>(null);
  const [calibratedItems, setCalibratedItems] = useState<JourneyStoryItem[] | null>(null);
  const [calibratedSegments, setCalibratedSegments] = useState<JourneyStorySegment[] | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const effectiveCompanions = trailCompanionsProp ?? fetchedCompanions;
  const effectiveTerrainProfile = calibratedProfile ?? terrainProfile;
  const effectiveStoryItems = calibratedItems ?? storyItems;
  const effectiveSegments = calibratedSegments ?? segments;

  const load = async () => {
    if (!support.supported || loading) return;
    setLoading(true);
    setStatus(null);
    try {
      const next = await getImmersiveMapConfig(caseId, proposalToken);
      if (!next.immersiveEnabled) throw new Error("Immersive maps are not enabled for this journey.");
      setConfig(next);

      if (trailCompanionsProp === undefined) {
        getTrailCompanions(caseId, proposalToken)
          .then((res) => setFetchedCompanions(res.companions || []))
          .catch(() => {});
      }

      try {
        const shotsRes = await getReplayShots(caseId, proposalToken);
        if (shotsRes?.shots && shotsRes.shots.length > 0) {
          setReplayShots(shotsRes.shots);
        } else {
          setReplayShots(buildDefaultShots(selectedStop, storyItems));
        }
      } catch {
        setReplayShots(buildDefaultShots(selectedStop, storyItems));
      }
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Immersive maps are unavailable right now.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (autoLoad && !config && !loading && !status && support.supported) {
      void load();
    }
  }, [autoLoad, support.supported]);

  const entities = useMemo(
    () => buildDefaultEntities(selectedStop, effectiveStoryItems, effectiveSegments, clientName, effectiveCompanions),
    [selectedStop, effectiveStoryItems, effectiveSegments, clientName, effectiveCompanions],
  );
  const effectiveReplayShots = useMemo(() => {
    const locatedSightings = effectiveStoryItems.filter((item) => item.kind === "sighting" && item.location != null);
    const targetItems =
      locatedSightings.length > 0
        ? locatedSightings
        : effectiveStoryItems.filter((item) => item.location != null);

    if (targetItems.length > 0) {
      // Deduplicate co-located stops (identical coordinates) so playback advances
      // monotonically along distinct journey milestones without hovering back and forth.
      const uniqueStops: JourneyStoryItem[] = [];
      for (const item of targetItems) {
        const prev = uniqueStops[uniqueStops.length - 1];
        if (
          prev?.location &&
          item.location &&
          Math.hypot(item.location.lng - prev.location.lng, item.location.lat - prev.location.lat) < 0.0008
        ) {
          if (item.kind === "sighting" && prev.kind !== "sighting") {
            uniqueStops[uniqueStops.length - 1] = item;
          }
          continue;
        }
        uniqueStops.push(item);
      }
      return buildDefaultShots(selectedStop, uniqueStops);
    }

    if (replayShots.length > 0) {
      return replayShots;
    }
    return buildDefaultShots(selectedStop, effectiveStoryItems);
  }, [replayShots, selectedStop, effectiveStoryItems]);

  async function handleCalibrateFlight() {
    const res = await calibrateJourneyFlight(caseId, proposalToken, true);
    if (res?.story) {
      if (res.story.terrain_profile) setCalibratedProfile(res.story.terrain_profile);
      if (Array.isArray(res.story.items) && res.story.items.length > 0) setCalibratedItems(res.story.items);
      if (Array.isArray(res.story.segments) && res.story.segments.length > 0) setCalibratedSegments(res.story.segments);
    }
    return res?.flight_director ?? null;
  }

  if (config) {
    return (
      <MapExperience
        caseId={caseId}
        config={config}
        selectedStop={selectedStop}
        trailSegments={effectiveSegments.map(segmentFromJourneyStory)}
        replayShots={effectiveReplayShots}
        storyItems={effectiveStoryItems}
        terrainProfile={effectiveTerrainProfile}
        entities={entities}
        onSelectStop={onSelectStop}
        onLogEncounter={onLogEncounter}
        onCalibrateFlight={handleCalibrateFlight}
        onClose={() => {
          setConfig(null);
          onClose?.();
        }}
      />
    );
  }

  return (
    <section className="journey-3d-entry" aria-label="Optional immersive journey map">
      <div>
        <p className="journey-eyebrow">Optional map view</p>
        <h2>See your journey in 3D</h2>
        <p>Load a supported map source on this device. Explore the 3D globe, track contacts, and replay your journey.</p>
      </div>
      {support.supported ? (
        <button type="button" onClick={() => void load()} disabled={loading} data-component-id="journey-3d-load">
          {loading ? "Checking map availability…" : "Load immersive map"}
        </button>
      ) : (
        <p role="status">{support.reason}</p>
      )}
      {status ? <p className="journey-3d-status" role="status">{status} Continue with the complete 2D journey below.</p> : null}
    </section>
  );
}

function buildDefaultShots(
  selectedStop: JourneyStoryItem | null,
  storyItems: JourneyStoryItem[] = [],
): AuthoredReplayShot[] {
  const located = storyItems.filter((item) => item.location != null);
  if (located.length > 0) {
    const shots: AuthoredReplayShot[] = [];
    located.forEach((item, idx) => {
      shots.push({
        ordinal: idx,
        kind: "hold",
        stop_id: item.id,
        camera_intent: { mode: "follow", transition: "orbit", altitude_basis: "authored" },
        source_refs: [item.id],
        duration_ms: 6500,
      });
    });
    return shots;
  }

  return [
    {
      ordinal: 1,
      kind: "overview",
      stop_id: selectedStop?.id ?? "contact-you",
      camera_intent: { mode: "global", transition: "fade", altitude_basis: "authored" },
      source_refs: ["itinerary"],
      duration_ms: 3800,
    },
    {
      ordinal: 2,
      kind: "travel",
      stop_id: selectedStop?.id ?? "contact-safari-cruiser",
      camera_intent: { mode: "follow", transition: "orbit", altitude_basis: "ground_clamp" },
      source_refs: ["gps_breadcrumbs"],
      duration_ms: 3200,
    },
    {
      ordinal: 3,
      kind: "settle",
      stop_id: selectedStop?.id ?? "contact-lion-pride",
      camera_intent: { mode: "top-down", transition: "tilt", altitude_basis: "ground_clamp" },
      source_refs: ["sightings"],
      duration_ms: 4500,
    },
    {
      ordinal: 4,
      kind: "hold",
      stop_id: selectedStop?.id ?? "contact-balloon-dawn",
      camera_intent: { mode: "tilt", transition: "tilt", altitude_basis: "authored" },
      source_refs: ["memoir"],
      duration_ms: 5000,
    },
  ];
}

function buildDefaultEntities(
  selectedStop: JourneyStoryItem | null,
  storyItems: JourneyStoryItem[] = [],
  segments: JourneyStorySegment[] = [],
  clientName?: string | null,
  trailCompanions: TrailCompanionItem[] = [],
): MapEntity[] {
  const locatedStops = storyItems.filter((s) => s.location != null).map((s) => s.location!);
  const segCoords = segments.flatMap((s) =>
    s.coordinates.map(([lng, lat]) => ({ lat, lng })),
  );
  const pool = locatedStops.length >= 2 ? locatedStops : segCoords;

  const firstLocated =
    selectedStop?.location ??
    pool[0] ??
    null;

  const anyNepal =
    storyItems.some((s) => s.location && s.location.lat > 20 && s.location.lng > 75) ||
    segments.some((s) => s.coordinates.some(([cLng, cLat]) => cLat > 20 && cLng > 75));
  const anyUganda =
    storyItems.some((s) => s.location && Math.abs(s.location.lat) < 2.5 && s.location.lng > 29 && s.location.lng < 34) ||
    segments.some((s) => s.coordinates.some(([cLng, cLat]) => Math.abs(cLat) < 2.5 && cLng > 29 && cLng < 34));

  const fallbackLat = anyNepal ? 28.2784 : anyUganda ? -0.198 : -1.85;
  const fallbackLng = anyNepal ? 85.3792 : anyUganda ? 30.082 : 35.15;

  const lat = firstLocated?.lat ?? fallbackLat;
  const lng = firstLocated?.lng ?? fallbackLng;
  const isNepal = anyNepal || (lat > 20 && lng > 75);

  const pointAt = (fraction: number, dLat: number, dLng: number) => {
    if (pool.length >= 2) {
      const idx = Math.min(pool.length - 1, Math.max(0, Math.round(fraction * (pool.length - 1))));
      return {
        lat: pool[idx].lat + dLat * 0.04,
        lng: pool[idx].lng + dLng * 0.04,
      };
    }
    return { lat: lat + dLat * 0.04, lng: lng + dLng * 0.04 };
  };

  const p0 = pointAt(0.0, 0, 0);
  const p1 = pointAt(0.18, 0.008, -0.006);
  const p2 = pointAt(0.36, -0.012, 0.009);
  const p3 = pointAt(0.55, -0.025, -0.018);
  const p4 = pointAt(0.75, 0.015, 0.022);
  const p5 = pointAt(0.92, 0.035, -0.025);

  const isJinja =
    !isNepal && p0.lat > 0.3 && p0.lat < 0.8 && p0.lng > 32.8 && p0.lng < 33.5;
  const isRwenzori =
    !isNepal && p0.lat >= 0.25 && p0.lat <= 0.5 && p0.lng >= 29.75 && p0.lng <= 30.15;
  const isUganda =
    !isNepal &&
    !isJinja &&
    !isRwenzori &&
    (p0.lng < 33.8 && p0.lat > -1.6);

  const contact0Label = clientName?.trim()
    ? `You (${clientName.trim()})`
    : isNepal
    ? "Lead Field Hydrologist & Survey Team"
    : isJinja
    ? "Nile River Explorers Raft Team"
    : isRwenzori
    ? "Alpine Expedition Team"
    : isUganda
    ? "You (Sarah & David Jenkins)"
    : "You (Tariq & Yasmin Mansoor)";

  const contact1Label = isNepal
    ? "Trishuli 4x4 Field Support Truck"
    : isJinja
    ? "Safety Kayaker Ivan (Lead)"
    : isRwenzori
    ? "Lead Mountain Guide Kato"
    : isUganda
    ? "Guide Moses (Land Cruiser #04)"
    : "Guide Juma (Extended Land Cruiser)";

  const contact2Label = isNepal
    ? "Timure Gorge Observation Scout"
    : isJinja
    ? "Bujagali River Guide"
    : isRwenzori
    ? "UWA Rwenzori Alpine Rescue"
    : isUganda
    ? "UWA Chief Ranger Kabagambe"
    : "Serengeti TANAPA Field Ranger";

  const contact3Label = isNepal
    ? "Syafrubesi Hydrology Station"
    : isJinja
    ? "Itanda Falls Spotter"
    : isRwenzori
    ? "Nyabitaba Ridge Camp"
    : isUganda
    ? "Mubare Mountain Gorilla Troop"
    : "Moru Kopjes Lion Pride";

  const contact4Label = isNepal
    ? "Langtang Confluence Raft Unit"
    : isJinja
    ? "Nile Hydro-Rescue Boat"
    : isRwenzori
    ? "Margherita Glacier Base"
    : isUganda
    ? "Kazinga Channel Explorer Boat"
    : "Mara River Hippo Pod";

  const contact5Label = isNepal
    ? "Himalayan Drone Reconnaissance"
    : isJinja
    ? "Source of the Nile Aerial Patrol"
    : isRwenzori
    ? "Rwenzori High-Altitude Recon"
    : isUganda
    ? "Mburo Conservation Patrol Aircraft"
    : "Serengeti Dawn Balloon (Capt. David)";

  const companionEntities: MapEntity[] = trailCompanions.map((comp) => ({
    id: `companion-${comp.encounter_ref}`,
    type: "person",
    source: "community_presence",
    position: {
      latitude: comp.lat,
      longitude: comp.lng,
      altitudeM: 1.8,
      altitudeBasis: "measured_agl",
    },
    headingDeg: null,
    accuracyM: 110.0,
    observedAt: comp.last_seen_at,
    modelId: null,
    visibility: "consented_contact",
    context: {
      activity: comp.activity_label,
      transport: "person",
      label: comp.display_label,
      encounterRef: comp.encounter_ref,
      canMeetHere: comp.can_meet_here,
      elevationM: comp.elevation_m ?? null,
      sameCircuit: comp.same_circuit,
    },
  }));

  return [
    ...companionEntities,
    {
      id: "contact-you",
      type: "person",
      source: "own_gps",
      position: { latitude: p0.lat, longitude: p0.lng, altitudeM: 1.8, altitudeBasis: "measured_agl" },
      headingDeg: isNepal ? 195 : 135,
      accuracyM: 4.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "self",
      context: {
        activity: isNepal ? "hydrological survey" : "wildlife tracking",
        transport: "person",
        label: contact0Label,
      },
    },
    {
      id: "contact-safari-cruiser",
      type: "safari_vehicle",
      source: "operator_feed",
      position: { latitude: p1.lat, longitude: p1.lng, altitudeM: 2.4, altitudeBasis: "measured_agl" },
      headingDeg: 210,
      accuracyM: 5.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "operator_published",
      context: {
        activity: isNepal ? "corridor survey" : "game drive",
        transport: "safari_vehicle",
        label: contact1Label,
      },
    },
    {
      id: "contact-ranger-patrol",
      type: "person",
      source: "operator_feed",
      position: { latitude: p2.lat, longitude: p2.lng, altitudeM: 1.8, altitudeBasis: "measured_agl" },
      headingDeg: 340,
      accuracyM: 6.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "consented_contact",
      context: {
        activity: isNepal ? "bridge inspection" : "foot patrol & protection",
        transport: "person",
        label: contact2Label,
      },
    },
    {
      id: "contact-lion-pride",
      type: isUganda ? "person" : isNepal ? "safari_vehicle" : "safari_vehicle",
      source: "community_presence",
      position: { latitude: p3.lat, longitude: p3.lng, altitudeM: isUganda ? 1.5 : 1.5, altitudeBasis: "measured_agl" },
      headingDeg: 90,
      accuracyM: 15.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "operator_published",
      context: {
        activity: isNepal ? "hydrology station" : isUganda ? "foraging in mist canopy" : "resting on granite boulders",
        label: contact3Label,
      },
    },
    {
      id: "contact-hippo-pod",
      type: "boat",
      source: "community_presence",
      position: { latitude: p4.lat, longitude: p4.lng, altitudeM: isUganda ? 1.5 : 0.0, altitudeBasis: "measured_agl" },
      headingDeg: 180,
      accuracyM: 8.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "operator_published",
      context: {
        activity: isUganda ? "guided water safari" : "river channel observation",
        label: contact4Label,
      },
    },
    {
      id: "contact-balloon-dawn",
      type: "balloon",
      source: "operator_feed",
      position: { latitude: p5.lat, longitude: p5.lng, altitudeM: isUganda ? 350.0 : 380.0, altitudeBasis: "measured_agl" },
      headingDeg: 110,
      accuracyM: 5.0,
      observedAt: new Date().toISOString(),
      modelId: null,
      visibility: "operator_published",
      context: {
        activity: isUganda ? "aerial wildlife count" : isNepal ? "aerial survey" : "sunrise scenic flight",
        transport: "balloon",
        label: contact5Label,
      },
    },
  ];
}
