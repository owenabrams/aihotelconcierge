import type { MapSourceId, MapTerrainId } from "../mapTypes";

export type ProviderHealth = "ready" | "unavailable" | "quota_limited" | "not_permitted" | "unknown";

/**
 * Browser-safe configuration supplied by the future case-scoped control plane.
 * Server credentials, secret references, case data and unrestricted URLs are deliberately absent.
 */
export type MapProviderConfig = {
  sourceId: MapSourceId;
  enabled: boolean;
  health: ProviderHealth;
  reason: string | null;
  browserCredential?: string;
  ionAssetId?: number;
  allowedTerrain: MapTerrainId[];
};

export type ImmersiveMapConfig = {
  revision: string;
  immersiveEnabled: boolean;
  sources: MapProviderConfig[];
  precedence: MapSourceId[];
};
