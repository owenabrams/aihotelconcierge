/** Safe, bounded imperative map commands received from the chat SSE stream. */

export type ApproximateMapLocation = {
  lat: number;
  lng: number;
  radius_m: number;
  precision: "approximate" | "area";
};

type WildlifeObservation = {
  label: string;
  species_slug: string;
  location: ApproximateMapLocation;
  observed_at?: string | null;
  source: "operator" | "ranger" | "your_journal" | "community";
};

export type MapCommand =
  | { schema_version: 1; command: "show_wildlife_location"; payload: { observations: WildlifeObservation[] } }
  | { schema_version: 1; command: "fly_to_poi"; payload: { label: string; location: ApproximateMapLocation } }
  | { schema_version: 1; command: "track_tourist_trail"; payload: { mode: "track" } };

export const MAX_MAP_COMMAND_QUEUE = 20;

const ownKeysOnly = (value: object, allowed: readonly string[]): boolean =>
  Object.keys(value).every((key) => allowed.includes(key));

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isBoundedString(value: unknown, maxLength: number): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= maxLength;
}

function parseLocation(value: unknown): ApproximateMapLocation | null {
  if (!isRecord(value) || !ownKeysOnly(value, ["lat", "lng", "radius_m", "precision"])) return null;
  const { lat, lng, radius_m: radius, precision } = value;
  if (
    !isFiniteNumber(lat) || lat < -90 || lat > 90
    || !isFiniteNumber(lng) || lng < -180 || lng > 180
    || !isFiniteNumber(radius) || radius < 100 || radius > 20_000
    || (precision !== "approximate" && precision !== "area")
  ) return null;
  return { lat, lng, radius_m: radius, precision };
}

function parseWildlifeObservation(value: unknown): WildlifeObservation | null {
  if (!isRecord(value) || !ownKeysOnly(value, ["label", "species_slug", "location", "observed_at", "source"])) return null;
  const location = parseLocation(value.location);
  const sources: WildlifeObservation["source"][] = ["operator", "ranger", "your_journal", "community"];
  if (
    !isBoundedString(value.label, 120)
    || !isBoundedString(value.species_slug, 80)
    || !location
    || (value.observed_at !== undefined && value.observed_at !== null && typeof value.observed_at !== "string")
    || !sources.includes(value.source as WildlifeObservation["source"])
  ) return null;
  return {
    label: value.label,
    species_slug: value.species_slug,
    location,
    observed_at: value.observed_at as string | null | undefined,
    source: value.source as WildlifeObservation["source"],
  };
}

export function parseMapCommand(value: unknown): MapCommand | null {
  if (!isRecord(value) || !ownKeysOnly(value, ["type", "schema_version", "command", "payload"])) return null;
  if (value.type !== undefined && value.type !== "map_command") return null;
  if (value.schema_version !== 1 || !isRecord(value.payload)) return null;

  if (value.command === "track_tourist_trail") {
    return ownKeysOnly(value.payload, ["mode"]) && value.payload.mode === "track"
      ? { schema_version: 1, command: value.command, payload: { mode: "track" } }
      : null;
  }
  if (value.command === "fly_to_poi") {
    const location = parseLocation(value.payload.location);
    if (!ownKeysOnly(value.payload, ["label", "location"]) || !isBoundedString(value.payload.label, 120) || !location) return null;
    return { schema_version: 1, command: value.command, payload: { label: value.payload.label, location } };
  }
  if (value.command === "show_wildlife_location") {
    if (!ownKeysOnly(value.payload, ["observations"]) || !Array.isArray(value.payload.observations)) return null;
    if (value.payload.observations.length < 1 || value.payload.observations.length > 20) return null;
    const observations = value.payload.observations.map(parseWildlifeObservation);
    if (observations.some((item) => item === null)) return null;
    return {
      schema_version: 1,
      command: value.command,
      payload: { observations: observations as WildlifeObservation[] },
    };
  }
  return null;
}

export function mapCommandKey(command: MapCommand): string {
  if (command.command === "track_tourist_trail") return command.command;
  if (command.command === "fly_to_poi") return `${command.command}:${command.payload.label}`;
  return `${command.command}:${command.payload.observations.map((item) => `${item.species_slug}:${item.label}`).join("|")}`;
}

export function enqueueMapCommand(queue: MapCommand[], command: MapCommand): MapCommand[] {
  const key = mapCommandKey(command);
  const withoutDuplicate = queue.filter((item) => mapCommandKey(item) !== key);
  return [...withoutDuplicate, command].slice(-MAX_MAP_COMMAND_QUEUE);
}
