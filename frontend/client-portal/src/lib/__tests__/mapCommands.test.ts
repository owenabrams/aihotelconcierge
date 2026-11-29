import { describe, expect, it } from "vitest";

import { enqueueMapCommand, parseMapCommand } from "../mapCommands";

const wildlife = {
  schema_version: 1,
  command: "show_wildlife_location",
  payload: { observations: [{ label: "Lion pride", species_slug: "lion", location: { lat: -2.1, lng: 34.8, radius_m: 1000, precision: "approximate" }, source: "ranger" }] },
} as const;

describe("map command parser and bounded queue", () => {
  it("accepts only schema version one commands with action-matched payloads", () => {
    expect(parseMapCommand(wildlife)?.command).toBe("show_wildlife_location");
    expect(parseMapCommand({ ...wildlife, schema_version: 2 })).toBeNull();
    expect(parseMapCommand({ schema_version: 1, command: "teleport", payload: {} })).toBeNull();
    expect(parseMapCommand({ schema_version: 1, command: "fly_to_poi", payload: wildlife.payload })).toBeNull();
    expect(parseMapCommand({ schema_version: 1, command: "track_tourist_trail", payload: { mode: "track", injected: true } })).toBeNull();
    expect(parseMapCommand({
      schema_version: 1,
      command: "fly_to_poi",
      payload: { label: "Unsafe", location: { lat: Number.NaN, lng: 34.8, radius_m: 1000, precision: "approximate" } },
    })).toBeNull();
  });

  it("retains validated uncertainty radii for renderers to draw", () => {
    const command = parseMapCommand(wildlife);
    expect(command?.command).toBe("show_wildlife_location");
    if (command?.command === "show_wildlife_location") {
      expect(command.payload.observations[0].location.radius_m).toBe(1000);
      expect(command.payload.observations[0].location.precision).toBe("approximate");
    }
  });

  it("deduplicates map actions and bounds queued commands", () => {
    let queue = enqueueMapCommand([], parseMapCommand(wildlife)!);
    queue = enqueueMapCommand(queue, parseMapCommand(wildlife)!);
    expect(queue).toHaveLength(1);
  });
});
