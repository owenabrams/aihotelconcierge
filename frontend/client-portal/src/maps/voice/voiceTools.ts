/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Thirty Tools Across Four Jobs:
 * 1. Direct It   - Drone-operator camera verbs
 * 2. Annotate It - Real whiteboard boundary polygons and measurements
 * 3. Interrogate - Analyst queries against live telemetry & layers
 * 4. Operate It  - Hands-free sensor, layer, and radio controls
 */

export type VoiceToolDefinition = {
  type: "function";
  name: string;
  description: string;
  parameters: {
    type: "object";
    properties: Record<string, unknown>;
    required?: string[];
  };
};

export const VOICE_TOOLS_PLAYBOOK: VoiceToolDefinition[] = [
  // --- 1. Direct It ---
  {
    type: "function",
    name: "fly_to_location",
    description: "Fly camera smoothly to a named safari park, lodge, kopje, or coordinates.",
    parameters: {
      type: "object",
      properties: {
        location_name: { type: "string", description: "Name of the location e.g. Mara River, Seronera, Keekorok" },
        altitude_m: { type: "number", description: "Target camera altitude in meters" },
        pitch_deg: { type: "number", description: "Camera pitch in degrees (-90 to 0)" },
      },
      required: ["location_name"],
    },
  },
  {
    type: "function",
    name: "orbit_poi",
    description: "Execute a slow, cinematic 360-degree orbit around the current camera target or POI.",
    parameters: {
      type: "object",
      properties: {
        speed_deg_per_sec: { type: "number", description: "Orbit speed in degrees per second" },
      },
    },
  },
  {
    type: "function",
    name: "zoom_to_globe",
    description: "Pull camera back to wide orbital planet view.",
    parameters: { type: "object", properties: {} },
  },
  {
    type: "function",
    name: "enter_cockpit_view",
    description: "Drop camera into 1.8m AGL human eye-level view, riding a selected vehicle or tourist contact.",
    parameters: {
      type: "object",
      properties: {
        contact_id: { type: "string", description: "Optional entity ID to ride" },
      },
    },
  },
  {
    type: "function",
    name: "frame_entities_overhead",
    description: "Pull camera back and angle it downward to frame active wildlife herds or vehicle convoys.",
    parameters: {
      type: "object",
      properties: {
        category: { type: "string", enum: ["wildlife", "vehicles", "all"] },
      },
    },
  },

  // --- 2. Annotate It ---
  {
    type: "function",
    name: "outline_boundary",
    description: "Draw the real enclosing polygon boundary around a national park, conservancy, or sector.",
    parameters: {
      type: "object",
      properties: {
        region_name: { type: "string", description: "Name of the reserve e.g. Mara Triangle, Ol Pejeta" },
        color_hex: { type: "string", description: "Line color hex code" },
      },
      required: ["region_name"],
    },
  },
  {
    type: "function",
    name: "draw_connector_arrow",
    description: "Draw a 3D distance connector line between two points and calculate ground distance.",
    parameters: {
      type: "object",
      properties: {
        from_location: { type: "string" },
        to_location: { type: "string" },
      },
      required: ["from_location", "to_location"],
    },
  },
  {
    type: "function",
    name: "clear_whiteboard",
    description: "Clear all user-drawn annotations, arrows, and whiteboard boundaries from the globe.",
    parameters: { type: "object", properties: {} },
  },

  // --- 3. Interrogate It ---
  {
    type: "function",
    name: "count_active_entities",
    description: "Count how many safari vehicles, tourists on foot, or collared animals are currently in view.",
    parameters: {
      type: "object",
      properties: {
        filter_type: { type: "string", enum: ["all", "vehicles", "tourists", "wildlife"] },
      },
    },
  },
  {
    type: "function",
    name: "get_entity_telemetry",
    description: "Retrieve real-time speed, heading, altitude, and status of a selected animal or vehicle.",
    parameters: {
      type: "object",
      properties: {
        entity_id: { type: "string" },
      },
    },
  },
  {
    type: "function",
    name: "query_weather_radar",
    description: "Check RainViewer Doppler radar and precipitation activity at current viewport coordinates.",
    parameters: { type: "object", properties: {} },
  },

  // --- 4. Operate It ---
  {
    type: "function",
    name: "set_visual_preset",
    description: "Switch visual sensor preset between natural, NVG (Night Vision), FLIR (Thermal), CRT, and Noir.",
    parameters: {
      type: "object",
      properties: {
        preset: { type: "string", enum: ["natural", "nvg", "flir", "crt", "noir", "snow", "contrast"] },
      },
      required: ["preset"],
    },
  },
  {
    type: "function",
    name: "toggle_map_layer",
    description: "Turn map layers on or off (recorded-route, radar, migration-corridors, cameras).",
    parameters: {
      type: "object",
      properties: {
        layer_id: { type: "string" },
        enabled: { type: "boolean" },
      },
      required: ["layer_id", "enabled"],
    },
  },
  {
    type: "function",
    name: "set_replay_speed",
    description: "Set playback speed multiplier for the cinematic safari journey replay.",
    parameters: {
      type: "object",
      properties: {
        multiplier: { type: "number", enum: [0.5, 1, 2, 5, 10] },
      },
      required: ["multiplier"],
    },
  },
];
