import { describe, expect, it } from "vitest";
import { applyCameraIntent, DEFAULT_CAMERA } from "../camera/cameraController";

describe("applyCameraIntent", () => {
  it("preserves position when resetting north", () => {
    expect(applyCameraIntent({ ...DEFAULT_CAMERA, heading: 73 }, "north")).toMatchObject({ heading: 0, longitude: DEFAULT_CAMERA.longitude });
  });
  it("uses an explicit selected-stop target for the global view", () => {
    expect(applyCameraIntent(null, "global", { longitude: 30, latitude: -2 })).toMatchObject({ longitude: 30, latitude: -2, pitch: -45 });
  });
});
