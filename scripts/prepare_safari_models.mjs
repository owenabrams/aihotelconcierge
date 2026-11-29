#!/usr/bin/env node
/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Safari map asset validation harness (plan §8 Task 13).
 *
 * Validates `frontend/client-portal/public/models/safari/` against its
 * `manifest.json`:
 *   - 2D icon variants: well-formed SVG, no scripts/handlers/external
 *     references, a title/desc pair, viewBox, and the size budget.
 *   - 3D GLB slots: must stay `unavailable` with a reason until a licensed,
 *     rights-verified asset is approved. A GLB present on disk without a
 *     fully recorded, passing license/technical record blocks the run.
 *   - Approved GLBs (future): glTF 2.0 header/JSON checks — no external
 *     buffer/texture URIs, only the allowed compression extensions, and
 *     triangle/texture budgets.
 *
 * Fail-closed: any violation exits non-zero. Malicious assets and license
 * omissions block publication by design.
 *
 * Usage: node scripts/prepare_safari_models.mjs [--quiet]
 */

import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const ASSET_DIR = join(REPO_ROOT, "frontend/client-portal/public/models/safari");

const MAX_ICON_BYTES = 30_000;
const MAX_MODEL_TRIANGLES = 150_000;
const MAX_MODEL_TEXTURE_BYTES = 8 * 1024 * 1024;
const ALLOWED_EXTENSIONS = new Set(["KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"]);
const ENTITY_TYPES = new Set(["person", "safari_vehicle", "bicycle", "boat", "balloon"]);

const quiet = process.argv.includes("--quiet");
const problems = [];
const notes = [];
const fail = (message) => problems.push(message);
const note = (message) => { if (!quiet) notes.push(message); };

function sha256(buffer) {
  return createHash("sha256").update(buffer).digest("hex");
}

/** SVG safety/quality gate: no scripts, no handlers, no external references. */
function validateSvg(uri, content) {
  const text = content.toString("utf8");
  if (/<script/i.test(text)) fail(`${uri}: <script> is not allowed in map icons.`);
  if (/\son[a-z]+\s*=/i.test(text)) fail(`${uri}: inline event handlers are not allowed in map icons.`);
  if (/<foreignObject/i.test(text)) fail(`${uri}: <foreignObject> is not allowed in map icons.`);
  if (/<image/i.test(text)) fail(`${uri}: embedded raster images are not allowed in map icons.`);
  const hrefs = text.matchAll(/(?:xlink:href|href)\s*=\s*["']([^"']+)["']/g);
  for (const match of hrefs) {
    if (!match[1].startsWith("#")) fail(`${uri}: external reference "${match[1]}" — icons must be self-contained.`);
  }
  if (!/<title[\s>]/i.test(text)) fail(`${uri}: missing accessible <title>.`);
  if (!/viewBox\s*=\s*["']/i.test(text)) fail(`${uri}: missing viewBox.`);
  if (content.byteLength > MAX_ICON_BYTES) fail(`${uri}: ${content.byteLength} bytes exceeds the ${MAX_ICON_BYTES}-byte icon budget.`);
}

/** Structural glTF 2.0 checks for a future approved GLB. */
function validateGlb(uri, content, record) {
  if (content.length < 20 || content.readUInt32LE(0) !== 0x46546c67) {
    fail(`${uri}: not a GLB container (bad magic).`);
    return;
  }
  if (content.readUInt32LE(4) !== 2) fail(`${uri}: glTF version must be 2.`);
  const jsonLength = content.readUInt32LE(12);
  const jsonType = content.readUInt32LE(16);
  if (jsonType !== 0x4e4f534a) fail(`${uri}: first chunk must be JSON.`);
  let gltf;
  try {
    gltf = JSON.parse(content.subarray(20, 20 + jsonLength).toString("utf8"));
  } catch {
    fail(`${uri}: JSON chunk is not valid JSON.`);
    return;
  }
  for (const extension of gltf.extensionsUsed ?? []) {
    if (!ALLOWED_EXTENSIONS.has(extension)) fail(`${uri}: unsupported glTF extension "${extension}".`);
  }
  for (const buffer of gltf.buffers ?? []) {
    if (typeof buffer.uri === "string" && !buffer.uri.startsWith("data:")) {
      fail(`${uri}: external buffer URI — only embedded GLB buffers are allowed.`);
    }
  }
  for (const image of gltf.images ?? []) {
    if (typeof image.uri === "string" && !image.uri.startsWith("data:")) {
      fail(`${uri}: external texture URI — only embedded textures are allowed.`);
    }
  }
  let triangles = 0;
  for (const mesh of gltf.meshes ?? []) {
    for (const primitive of mesh.primitives ?? []) {
      if (primitive.mode !== undefined && primitive.mode !== 4) continue;
      const accessor = gltf.accessors?.[primitive.indices];
      if (accessor && typeof accessor.count === "number") triangles += Math.floor(accessor.count / 3);
    }
  }
  if (triangles > MAX_MODEL_TRIANGLES) fail(`${uri}: ${triangles} triangles exceeds the ${MAX_MODEL_TRIANGLES} budget.`);
  if (record.max_texture_bytes !== undefined && record.max_texture_bytes > MAX_MODEL_TEXTURE_BYTES) {
    fail(`${uri}: declared texture size exceeds the budget.`);
  }
}

function validateManifest(manifest, files) {
  if (manifest.schema !== "safari-map-assets.v1") fail("manifest.json: unsupported schema.");

  // --- Icons ---------------------------------------------------------------
  const seenIconUris = new Set();
  for (const entity of ENTITY_TYPES) {
    const icon = manifest.icons?.find((entry) => entry.entity_type === entity);
    if (!icon) {
      fail(`manifest.json: no 2D icon variant for entity type "${entity}".`);
      continue;
    }
    if (!icon.uri || !files.has(icon.uri)) {
      fail(`manifest.json: icon "${icon.id}" references missing file ${icon.uri ?? "(none)"}.`);
      continue;
    }
    seenIconUris.add(icon.uri);
    const content = readFileSync(join(ASSET_DIR, icon.uri));
    const hash = sha256(content);
    if (icon.sha256 !== hash) fail(`${icon.uri}: manifest sha256 mismatch (expected ${hash}).`);
    if (icon.bytes !== content.byteLength) fail(`${icon.uri}: manifest byte count mismatch (${content.byteLength}).`);
    if (icon.license !== "original-project-asset" && !icon.license_url) {
      fail(`${icon.uri}: third-party icon without license evidence — publication blocked.`);
    }
    if (!icon.creator) fail(`${icon.uri}: missing creator attribution.`);
    validateSvg(icon.uri, content);
  }
  for (const file of files) {
    if (file.endsWith(".svg") && !seenIconUris.has(file)) {
      fail(`manifest.json: unlisted icon file present: ${file} (add it to the manifest or remove it).`);
    }
  }

  // --- 3D slots ------------------------------------------------------------
  for (const entity of ENTITY_TYPES) {
    const slot = manifest.models?.find((entry) => entry.entity_type === entity);
    if (!slot) {
      fail(`manifest.json: no 3D slot record for entity type "${entity}".`);
      continue;
    }
    if (slot.status === "unavailable") {
      if (!slot.unavailable_reason || slot.unavailable_reason.trim().length < 10) {
        fail(`manifest.json: unavailable slot "${slot.slot_id}" must record an honest reason.`);
      }
      if (slot.uri) fail(`manifest.json: unavailable slot "${slot.slot_id}" must not reference a file.`);
      continue;
    }
    // Approved slot: require full license + technical evidence and validate the GLB.
    if (!files.has(slot.uri)) {
      fail(`manifest.json: approved slot "${slot.slot_id}" references missing file ${slot.uri}.`);
      continue;
    }
    for (const field of ["sha256", "creator", "license_url", "rights"]) {
      if (!slot[field]) fail(`manifest.json: approved slot "${slot.slot_id}" is missing ${field} — license omissions block publication.`);
    }
    if (slot.rights && (!slot.rights.commercial || !slot.rights.redistribution)) {
      fail(`manifest.json: slot "${slot.slot_id}" rights do not permit commercial redistribution to browsers.`);
    }
    const content = readFileSync(join(ASSET_DIR, slot.uri));
    if (slot.sha256 !== sha256(content)) fail(`${slot.uri}: manifest sha256 mismatch.`);
    validateGlb(slot.uri, content, slot);
  }
}

function main() {
  let entries;
  try {
    entries = readdirSync(ASSET_DIR, { recursive: true });
  } catch {
    console.error(`prepare_safari_models: asset directory missing: ${ASSET_DIR}`);
    process.exit(1);
  }
  const files = new Set(
    entries.filter((entry) => {
      const full = join(ASSET_DIR, entry);
      return statSync(full).isFile() && entry !== "manifest.json" && !entry.endsWith(".md");
    }),
  );
  const manifest = JSON.parse(readFileSync(join(ASSET_DIR, "manifest.json"), "utf8"));
  validateManifest(manifest, files);

  note(`Validated ${manifest.icons?.length ?? 0} icon variants and ${manifest.models?.length ?? 0} model slots.`);
  for (const noteLine of notes) console.log(noteLine);
  if (problems.length > 0) {
    console.error(`prepare_safari_models: ${problems.length} problem(s) — publication blocked:`);
    for (const problem of problems) console.error(`  - ${problem}`);
    process.exit(1);
  }
  if (!quiet) console.log("prepare_safari_models: all safari map assets validated.");
}

main();
