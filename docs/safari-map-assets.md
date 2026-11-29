# Safari map assets — rights, provenance and validation

Status: 2026-09-24 (plan §8 Task 13). This document is the contract for the
safari entity assets (person/foot, safari vehicle, bicycle, boat, balloon),
their 2D icon fallbacks, and the validation gate every asset must pass before
publication.

## What ships today

| Slot | Entity type | 3D GLB | 2D icon variant |
|---|---|---|---|
| `person-foot` | person | **unavailable** | `public/models/safari/icons/person-foot.svg` |
| `safari-vehicle` | safari_vehicle | **unavailable** | `icons/safari-vehicle.svg` |
| `bicycle` | bicycle | **unavailable** | `icons/bicycle.svg` |
| `boat` | boat | **unavailable** | `icons/boat.svg` |
| `balloon` | balloon | **unavailable** | `icons/balloon.svg` |

- The 2D icon variants are **original project artwork** created for this
  repository (Apache-2.0 project license). No third-party media, no fabricated
  "licensed" models, and no placeholder files pretending to be licensed
  content are shipped.
- Every 3D GLB slot is explicitly `status: "unavailable"` with an honest
  reason in `public/models/safari/manifest.json` and in
  `src/maps/entities/modelRegistry.ts`. Renderers always fall back to the 2D
  icon variant; no renderer requires a GLB.

## Why the 3D slots are unavailable

The plan requires rights-verified, commissioned representations. No asset has
yet been licensed, so publishing a model would fabricate rights evidence.
Commissioning is in scope but requires explicit approval before any purchase
or paid generation. Until then the slots stay unavailable-with-reason and the
2D icons carry the presentation.

## Publication checklist for a 3D GLB (all items required)

1. **Rights evidence** — creator, license URL/evidence, and recorded rights:
   commercial use, derivative works, redistribution/delivery to browsers, and
   attribution requirements. License omissions block publication.
2. **Format** — glTF 2.0 GLB with embedded buffers/textures only. External
   URIs are rejected; arbitrary external fetches never happen.
3. **Extensions** — only `KHR_draco_mesh_compression`, `EXT_meshopt_compression`
   and `KHR_texture_basisu`, and only where each engine's decoder supports
   them. Decoders are pinned locally; unknown extensions block publication.
4. **Budgets** — ≤150,000 triangles and ≤8 MiB of textures across the model,
   with low/medium/high LOD variants.
5. **Orientation/anchors** — Y-up, meters, origin at the ground contact center,
   recorded contact anchor offsets, dimensions, animation names (e.g.
   `idle`, `walk`) and a content SHA-256 hash.
6. **Registry record** — the asset is recorded in the `map_asset_registry`
   control-plane table (`app/story_models.py::MapAssetRegistryORM`) with
   status approved through the admin map-models API.

## Validation harness

```bash
node scripts/prepare_safari_models.mjs
```

The harness is fail-closed: manifest/hash mismatches, oversized assets,
scripts or external references in icons, GLBs without complete license
evidence, and unavailable slots that reference files all exit non-zero and
block publication. Run it in CI before shipping any change under
`public/models/safari/`.

## Placement and provenance rules

- **Context selects the model, never speed.** The entity type comes from the
  traveler-selected activity, declared transport/operator metadata, or an
  authorized measured source. A fast walker is never turned into a vehicle.
- **No identity inference.** No ethnicity/gender inference or real-person
  likeness from location; travelers use the approved neutral representation.
- **Honest liveness.** Only consented telemetry (`own_gps`, `operator_feed`,
  `community_presence`) presents as live. Itinerary projections and authorized
  replays are labeled planned/estimated. Stale live entities halt and say so
  after 60 s; they are never dead-reckoned.
- **Placement** (`src/maps/entities/placement.ts`): ground entities use
  transient renderer clamping where supported; boats sit on the approved water
  datum or float disclosed; balloons use measured altitude with a datum or an
  explicitly authored altitude, never a ground clamp presented as measured
  flight. No underground interpolation.
- **Trails** (`src/maps/trails/`): recorded, estimated-join and planned
  segments use distinct dash patterns *and* text labels, never color alone.
  Consent-off intervals and gaps beyond 30 s break recorded geometry; the gap
  becomes an estimated join between its two boundary points only. No factual
  continuous trail is ever synthesized across a GPS gap.
- **Display-only surface alignment.** Terrain/tile-surface clamping is
  presentation only. Google photogrammetry is not survey-grade: no
  measurements, no derived elevation export, no persisted mesh sampling, no
  route reconstruction. `exportSurfaceElevation()` and
  `exportElevationProfile()` exist as guards and always throw.

## Layer toggles

`src/maps/entities/layers.ts` defines the traveler-facing toggles: own
journal, own recorded trail, estimated joins, optional planned forward route,
itinerary/lodges, approved POIs/wildlife context, weather/notices and eligible
live contacts. Unavailable layers explain the cause (no consent, no data,
feature not available) and never request consent automatically.
