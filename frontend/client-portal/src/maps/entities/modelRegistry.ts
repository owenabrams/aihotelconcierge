/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * GLB/glTF 2.0 model registry and 2D icon fallback (plan §8 Task 13).
 *
 * The registry records creator/license evidence, rights, revision/hash,
 * dimensions, orientation/origin and contact anchors, animation names, LODs
 * and safe texture/model budgets, and allowed tenant use. Every 3D slot is
 * `unavailable` until a licensed asset is commissioned, rights-verified and
 * approved — this module must never fabricate or assume model availability.
 * The 2D icon variants are original project artwork and always available.
 *
 * Malicious assets and license omissions block publication: `canPublish`
 * fails closed on missing rights evidence, external resource URLs, unknown
 * glTF extensions or oversized geometry/textures. Draco/Meshopt/KTX2 are the
 * only allowed compression extensions, and only where each engine's decoder
 * supports them (decoders are pinned locally; arbitrary external URIs are
 * never fetched).
 */

import type { EntityType } from "./entityModel";
import { resolveClientPortalUrl } from "../../lib/assetUrl";

/** Same-origin, versioned asset base (portal is served under /client/). */
export const SAFARI_ASSET_BASE = "/client/models/safari/";

export type ModelLodLevel = "low" | "medium" | "high";

export type ModelLod = {
  level: ModelLodLevel;
  uri: string;
  maxTriangles: number;
  maxTextureBytes: number;
};

export type ModelRights = {
  commercial: boolean;
  derivative: boolean;
  redistribution: boolean;
  attributionRequired: boolean;
  /** Evidence URL or license text reference; required for publication. */
  licenseUrl: string | null;
};

export type ModelAsset = {
  id: string;
  entityType: EntityType;
  format: "glb";
  uri: string;
  sha256: string | null;
  creator: string | null;
  rights: ModelRights;
  revision: string;
  /** Bounding size in meters (x, y, z), model units resolved to meters. */
  dimensionsM: { x: number; y: number; z: number } | null;
  /** Orientation/origin contract: Y-up, meters, origin at ground contact center. */
  orientation: "y_up_meters";
  originAnchor: "ground_contact_center";
  /** Contact anchor offset in meters from origin to the ground contact point. */
  contactOffsetM: { x: number; y: number; z: number };
  animationNames: string[];
  lods: ModelLod[];
  /** glTF extensions used, e.g. KHR_draco_mesh_compression. */
  extensions: string[];
  triangleCount: number | null;
  textureBytes: number | null;
  /** Allowed tenant use scope recorded at approval time. */
  allowedTenantUse: "all" | string | null;
};

/** The only glTF extensions accepted, matching locally pinned engine decoders. */
export const ALLOWED_MODEL_EXTENSIONS = [
  "KHR_draco_mesh_compression",
  "EXT_meshopt_compression",
  "KHR_texture_basisu",
] as const;

export const MAX_MODEL_TRIANGLES = 150_000;
export const MAX_MODEL_TEXTURE_BYTES = 8 * 1024 * 1024;
export const MAX_ICON_BYTES = 30_000;

export type SafariModelSlot = {
  slotId: string;
  entityType: EntityType;
  label: string;
  /** Approved GLB asset, when one has been commissioned and rights-verified. */
  asset: ModelAsset | null;
  status: "unavailable" | "approved";
  /** Honest reason shown wherever a 3D representation is missing. */
  unavailableReason: string | null;
  /** Always-available 2D icon variant used by every renderer as the fallback. */
  fallback2dIcon: string;
};

const iconUri = (file: string): string => `${SAFARI_ASSET_BASE}icons/${file}`;

/**
 * The five commissioned representation slots (person/foot, safari vehicle,
 * bicycle, boat, balloon). All 3D slots ship `unavailable` with a reason until
 * licensed assets are approved — see docs/safari-map-assets.md.
 */
export const SAFARI_MODEL_SLOTS: SafariModelSlot[] = [
  {
    slotId: "person-foot",
    entityType: "person",
    label: "Traveler on foot",
    asset: null,
    status: "unavailable",
    unavailableReason: "Awaiting licensed 3D asset approval — no rights-cleared foot/idle/walk model yet.",
    fallback2dIcon: iconUri("person-foot.svg"),
  },
  {
    slotId: "safari-vehicle",
    entityType: "safari_vehicle",
    label: "Safari vehicle",
    asset: null,
    status: "unavailable",
    unavailableReason: "Awaiting licensed 3D asset approval — no rights-cleared vehicle model yet.",
    fallback2dIcon: iconUri("safari-vehicle.svg"),
  },
  {
    slotId: "bicycle",
    entityType: "bicycle",
    label: "Bicycle",
    asset: null,
    status: "unavailable",
    unavailableReason: "Awaiting licensed 3D asset approval — no rights-cleared bicycle model yet.",
    fallback2dIcon: iconUri("bicycle.svg"),
  },
  {
    slotId: "boat",
    entityType: "boat",
    label: "Boat",
    asset: null,
    status: "unavailable",
    unavailableReason: "Awaiting licensed 3D asset approval — no rights-cleared boat model yet.",
    fallback2dIcon: iconUri("boat.svg"),
  },
  {
    slotId: "balloon",
    entityType: "balloon",
    label: "Hot-air balloon",
    asset: null,
    status: "unavailable",
    unavailableReason: "Awaiting licensed 3D asset approval — no rights-cleared balloon model yet.",
    fallback2dIcon: iconUri("balloon.svg"),
  },
];

export function slotForEntityType(entityType: EntityType): SafariModelSlot {
  return SAFARI_MODEL_SLOTS.find((slot) => slot.entityType === entityType) ?? SAFARI_MODEL_SLOTS[0];
}

/** 2D icon variant URL — original project artwork, always available offline. */
export function iconForEntityType(entityType: EntityType): string {
  return resolveClientPortalUrl(slotForEntityType(entityType).fallback2dIcon);
}

export type ResolvedRepresentation =
  | { kind: "model"; asset: ModelAsset }
  | { kind: "icon"; uri: string; reason: string };

/**
 * Resolve the presentation for an entity's registry ID (or type). Today every
 * slot resolves to the 2D icon with its honest unavailability reason; a
 * licensed model resolves only after `canPublish` passes and the slot is
 * recorded as approved.
 */
export function resolveRepresentation(entityType: EntityType, modelId: string | null = null): ResolvedRepresentation {
  const slot = slotForEntityType(entityType);
  if (modelId && slot.asset && slot.asset.id === modelId && canPublish(slot.asset).ok) {
    return {
      kind: "model",
      asset: {
        ...slot.asset,
        uri: resolveClientPortalUrl(slot.asset.uri),
      },
    };
  }
  return {
    kind: "icon",
    uri: resolveClientPortalUrl(slot.fallback2dIcon),
    reason: slot.unavailableReason ?? "3D representation unavailable — using the 2D icon.",
  };
}

function isExternalUri(uri: string): boolean {
  // Anything absolute, protocol-relative, or pointing outside the versioned
  // same-origin asset base is treated as an external fetch and rejected.
  return /^(https?:)?\/\//i.test(uri) || !uri.startsWith(SAFARI_ASSET_BASE);
}

/** Technical/license validation for an asset the registry is asked to publish. */
export function validateModelAsset(asset: ModelAsset): string[] {
  const reasons: string[] = [];
  if (!asset.sha256) reasons.push("Missing content hash (sha256).");
  if (!asset.creator) reasons.push("Missing creator attribution.");
  if (!asset.rights.licenseUrl) reasons.push("Missing license evidence URL.");
  if (!asset.rights.commercial) reasons.push("Commercial use is not permitted by the recorded rights.");
  if (!asset.rights.redistribution) reasons.push("Redistribution/delivery to browsers is not permitted by the recorded rights.");
  if (asset.rights.attributionRequired && !asset.creator) {
    reasons.push("Attribution-required license without recorded attribution.");
  }
  if (isExternalUri(asset.uri)) reasons.push("Model URI is not a versioned same-origin asset.");
  for (const lod of asset.lods) {
    if (isExternalUri(lod.uri)) reasons.push(`LOD ${lod.level} URI is not a versioned same-origin asset.`);
    if (lod.maxTriangles > MAX_MODEL_TRIANGLES) reasons.push(`LOD ${lod.level} exceeds the triangle budget.`);
    if (lod.maxTextureBytes > MAX_MODEL_TEXTURE_BYTES) reasons.push(`LOD ${lod.level} exceeds the texture budget.`);
  }
  if (asset.triangleCount !== null && asset.triangleCount > MAX_MODEL_TRIANGLES) {
    reasons.push("Model exceeds the triangle budget.");
  }
  if (asset.textureBytes !== null && asset.textureBytes > MAX_MODEL_TEXTURE_BYTES) {
    reasons.push("Model exceeds the texture size budget.");
  }
  for (const extension of asset.extensions) {
    if (!(ALLOWED_MODEL_EXTENSIONS as readonly string[]).includes(extension)) {
      reasons.push(`Unsupported glTF extension: ${extension}.`);
    }
  }
  return reasons;
}

/** Fail-closed publication gate: license omissions and malicious assets block approval. */
export function canPublish(asset: ModelAsset): { ok: boolean; reasons: string[] } {
  const reasons = validateModelAsset(asset);
  return { ok: reasons.length === 0, reasons };
}

type MinimalGltf = {
  extensionsUsed?: unknown;
  buffers?: Array<{ uri?: unknown; byteLength?: unknown }>;
  images?: Array<{ uri?: unknown; bufferView?: unknown; mimeType?: unknown }>;
  meshes?: Array<{ primitives?: Array<{ mode?: unknown; indices?: unknown }> }>;
  accessors?: Array<{ count?: unknown }>;
};

/**
 * Structural check of a glTF JSON chunk before publication: unknown
 * extensions, external buffers/textures and oversized geometry all block
 * publication. Only data URIs (or no URI at all — GLB bin chunk) are accepted.
 */
export function validateGltfJson(gltf: MinimalGltf, triangleBudget: number = MAX_MODEL_TRIANGLES): string[] {
  const reasons: string[] = [];
  if (Array.isArray(gltf.extensionsUsed)) {
    for (const extension of gltf.extensionsUsed) {
      if (typeof extension !== "string" || !(ALLOWED_MODEL_EXTENSIONS as readonly string[]).includes(extension)) {
        reasons.push(`Unsupported glTF extension: ${String(extension)}.`);
      }
    }
  }
  for (const buffer of gltf.buffers ?? []) {
    const uri = buffer?.uri;
    if (typeof uri === "string" && !uri.startsWith("data:")) {
      reasons.push("External buffer URI — only embedded GLB buffers are allowed.");
    }
  }
  for (const image of gltf.images ?? []) {
    const uri = image?.uri;
    if (typeof uri === "string" && !uri.startsWith("data:")) {
      reasons.push("External texture URI — only embedded textures are allowed.");
    }
  }
  let triangles = 0;
  for (const mesh of gltf.meshes ?? []) {
    for (const primitive of mesh.primitives ?? []) {
      if (primitive.mode !== undefined && primitive.mode !== 4) continue; // count triangles only
      const index = primitive.indices;
      if (typeof index === "number" && Array.isArray(gltf.accessors) && gltf.accessors[index]) {
        const count = gltf.accessors[index].count;
        if (typeof count === "number") triangles += Math.floor(count / 3);
      }
    }
  }
  if (triangles > triangleBudget) reasons.push(`Geometry exceeds the triangle budget (${triangles} > ${triangleBudget}).`);
  return reasons;
}
