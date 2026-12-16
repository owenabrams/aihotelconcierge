import type { MapCamera, MapPresetId } from "../mapTypes";
import type { MapEntity } from "../entities/entityModel";
import type { TrailSegment } from "../trails/trailModel";
import type { MapProviderConfig } from "../providers/config";
import type { AuthoredReplayShot, JourneyStoryItem, TerrainProfile } from "../../types";

export type RendererProps = {
  caseId?: string;
  provider: MapProviderConfig;
  camera: MapCamera | null;
  preset: MapPresetId;
  onCameraChange: (camera: MapCamera) => void;
  onError: (message: string) => void;
  /** Authorized entities to present (2D icon fallbacks; no GLB required). */
  entities?: MapEntity[];
  /** Provenance-true trail segments (recorded / estimated / planned). */
  trailSegments?: TrailSegment[];
  /** Authored replay shots for Nepal-style timeline playback. */
  replayShots?: AuthoredReplayShot[];
  /** Full list of journey story items (days, lodges, sightings). */
  storyItems?: JourneyStoryItem[];
  /** Calibrated terrain & flight profile derived server-side for this journey. */
  terrainProfile?: TerrainProfile | null;
  /** Currently selected memory stop. */
  selectedStop?: JourneyStoryItem | null;
  /** Callback when user selects a stop. */
  onSelectStop?: (stopId: string) => void;
  /** Callback to change visual preset. */
  onSelectPreset?: (preset: MapPresetId) => void;
  /** Whether the renderer should operate in zen/clean mode (hiding overlays). */
  isZenMode?: boolean;
  /** Callback to toggle zen/clean mode. */
  onToggleZenMode?: () => void;
  /** In-map live trail & beat editing capability */
  isEditMode?: boolean;
  isSnappingEnabled?: boolean;
  onMoveStop?: (stopId: string, lat: number, lng: number) => Promise<void> | void;
  onAddStop?: (lat: number, lng: number) => Promise<void> | void;
  onSaveBeat?: (payload: {
    id: string;
    title: string;
    note: string;
    day: number;
    photo_url?: string | null;
    video_url?: string | null;
    clip_in_sec?: number | null;
    clip_out_sec?: number | null;
  }) => Promise<void> | void;
  /** Direct rope trail bending & deformation */
  onUpdateTrail?: (coordinates: Array<[number, number]>) => Promise<void> | void;
  onResetSnap?: () => Promise<void> | void;
  /** Open 'We Met Here' trail encounter logger for an opted-in companion. */
  onLogEncounter?: (entity: MapEntity) => void;
};
