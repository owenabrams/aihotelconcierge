import type { MapSourceId } from "../mapTypes";
import { DEFAULT_PROVIDER_PRECEDENCE } from "./catalog";
import type { ImmersiveMapConfig, MapProviderConfig } from "./config";

export function providerIsUsable(provider: MapProviderConfig | undefined): boolean {
  return !!provider && provider.enabled && provider.health === "ready";
}

/** Selects one configured source only; it never probes every provider or bypasses quota. */
export function effectiveProvider(
  config: ImmersiveMapConfig,
  preferred: MapSourceId | null,
): MapProviderConfig | null {
  const ordered = [preferred, ...config.precedence, ...DEFAULT_PROVIDER_PRECEDENCE]
    .filter((id): id is MapSourceId => id != null)
    .filter((id, index, values) => values.indexOf(id) === index);
  return ordered.map((id) => config.sources.find((source) => source.sourceId === id)).find(providerIsUsable) ?? null;
}
