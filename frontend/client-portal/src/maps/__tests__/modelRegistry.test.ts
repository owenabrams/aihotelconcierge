import { describe, expect, it } from "vitest";
import {
  ALLOWED_MODEL_EXTENSIONS,
  canPublish,
  iconForEntityType,
  resolveRepresentation,
  SAFARI_MODEL_SLOTS,
  validateGltfJson,
  validateModelAsset,
  type ModelAsset,
} from "../entities/modelRegistry";

const validAsset: ModelAsset = {
  id: "vehicle-glb-v1",
  entityType: "safari_vehicle",
  format: "glb",
  uri: "/client/models/safari/models/safari-vehicle.glb",
  sha256: "a".repeat(64),
  creator: "Licensed Studio",
  rights: {
    commercial: true,
    derivative: true,
    redistribution: true,
    attributionRequired: true,
    licenseUrl: "https://example.com/license",
  },
  revision: "r1",
  dimensionsM: { x: 4.8, y: 2.1, z: 2.0 },
  orientation: "y_up_meters",
  originAnchor: "ground_contact_center",
  contactOffsetM: { x: 0, y: 0, z: 0 },
  animationNames: ["idle", "drive"],
  lods: [
    { level: "low", uri: "/client/models/safari/models/safari-vehicle-lod0.glb", maxTriangles: 5_000, maxTextureBytes: 1_000_000 },
    { level: "high", uri: "/client/models/safari/models/safari-vehicle.glb", maxTriangles: 120_000, maxTextureBytes: 6_000_000 },
  ],
  extensions: ["KHR_draco_mesh_compression"],
  triangleCount: 118_000,
  textureBytes: 5_000_000,
  allowedTenantUse: "all",
};

describe("model slots", () => {
  it("ships all five slots unavailable with an honest reason", () => {
    const types = ["person", "safari_vehicle", "bicycle", "boat", "balloon"];
    expect(SAFARI_MODEL_SLOTS.map((slot) => slot.entityType)).toEqual(types);
    for (const slot of SAFARI_MODEL_SLOTS) {
      expect(slot.status).toBe("unavailable");
      expect(slot.asset).toBeNull();
      expect(slot.unavailableReason).toContain("licensed 3D asset");
    }
  });

  it("always resolves the 2D icon fallback with the unavailability reason", () => {
    for (const slot of SAFARI_MODEL_SLOTS) {
      const resolved = resolveRepresentation(slot.entityType);
      expect(resolved.kind).toBe("icon");
      if (resolved.kind === "icon") {
        expect(resolved.uri).toBe(slot.fallback2dIcon);
        expect(resolved.reason).toContain("licensed");
      }
    }
    expect(iconForEntityType("balloon")).toMatch(/balloon\.svg$/);
  });

  it("does not resolve a model from a fabricated registry ID", () => {
    const resolved = resolveRepresentation("person", "not-a-real-asset");
    expect(resolved.kind).toBe("icon");
  });
});

describe("publication gate", () => {
  it("accepts a fully evidenced asset", () => {
    expect(canPublish(validAsset)).toEqual({ ok: true, reasons: [] });
  });

  it("blocks license omissions", () => {
    expect(validateModelAsset({ ...validAsset, creator: null }).some((reason) => reason.includes("creator"))).toBe(true);
    expect(validateModelAsset({ ...validAsset, rights: { ...validAsset.rights, licenseUrl: null } }).some((reason) => reason.includes("license evidence"))).toBe(true);
    expect(validateModelAsset({ ...validAsset, rights: { ...validAsset.rights, commercial: false } }).some((reason) => reason.includes("Commercial use is not permitted"))).toBe(true);
    expect(validateModelAsset({ ...validAsset, rights: { ...validAsset.rights, redistribution: false } }).some((reason) => reason.includes("Redistribution/delivery to browsers is not permitted"))).toBe(true);
    expect(canPublish({ ...validAsset, sha256: null }).ok).toBe(false);
  });

  it("blocks external resource URLs", () => {
    const reasons = validateModelAsset({ ...validAsset, uri: "https://cdn.example.com/model.glb" });
    expect(reasons.some((reason) => reason.includes("same-origin"))).toBe(true);
    const lodReasons = validateModelAsset({ ...validAsset, lods: [{ level: "low", uri: "//evil.example/x.glb", maxTriangles: 1, maxTextureBytes: 1 }] });
    expect(lodReasons.some((reason) => reason.includes("same-origin"))).toBe(true);
  });

  it("blocks oversized geometry and unsupported extensions", () => {
    expect(validateModelAsset({ ...validAsset, triangleCount: 400_000 }).some((reason) => reason.includes("triangle budget"))).toBe(true);
    expect(validateModelAsset({ ...validAsset, textureBytes: 20_000_000 }).some((reason) => reason.includes("texture size budget"))).toBe(true);
    expect(validateModelAsset({ ...validAsset, extensions: ["EXT_Unknown_Feature"] })).toContain("Unsupported glTF extension: EXT_Unknown_Feature.");
  });

  it("records the orientation, anchors, scale and animation contract for placement", () => {
    expect(validAsset.orientation).toBe("y_up_meters");
    expect(validAsset.originAnchor).toBe("ground_contact_center");
    expect(validAsset.contactOffsetM).toEqual({ x: 0, y: 0, z: 0 });
    expect(validAsset.animationNames).toContain("idle");
    expect(validAsset.dimensionsM).toEqual({ x: 4.8, y: 2.1, z: 2.0 });
    expect(validAsset.lods.map((lod) => lod.level)).toEqual(expect.arrayContaining(["low", "high"]));
  });

  it("allows exactly the pinned decoder extensions", () => {
    expect(ALLOWED_MODEL_EXTENSIONS).toEqual(["KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"]);
  });
});

describe("glTF JSON structural checks", () => {
  it("accepts embedded, extension-clean geometry", () => {
    const reasons = validateGltfJson({
      extensionsUsed: ["KHR_draco_mesh_compression"],
      buffers: [{ byteLength: 100 }],
      images: [{ bufferView: 0, mimeType: "image/ktx2" }],
      meshes: [{ primitives: [{ mode: 4, indices: 0 }] }],
      accessors: [{ count: 300 }],
    });
    expect(reasons).toEqual([]);
  });

  it("rejects malicious external references and unknown extensions", () => {
    const external = validateGltfJson({ buffers: [{ uri: "https://evil.example/track.bin" }], images: [{ uri: "http://evil.example/t.png" }] });
    expect(external.some((reason) => reason.includes("External buffer URI"))).toBe(true);
    expect(external.some((reason) => reason.includes("External texture URI"))).toBe(true);
    expect(validateGltfJson({ extensionsUsed: ["CUSTOM_SCRIPT_EXT"] }).some((reason) => reason.includes("Unsupported glTF extension"))).toBe(true);
  });

  it("rejects oversized triangle counts", () => {
    const reasons = validateGltfJson({ meshes: [{ primitives: [{ mode: 4, indices: 0 }] }], accessors: [{ count: 900_000 }] });
    expect(reasons.some((reason) => reason.includes("triangle budget"))).toBe(true);
  });
});
