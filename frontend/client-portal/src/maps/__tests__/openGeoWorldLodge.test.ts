import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  OPENGEOWORLD_LODGE_SCENES,
  OPENGEOWORLD_PROVENANCE_META,
  findNearestOpenGeoWorldScene,
} from "../streetLevel/openGeoWorldRegistry";
import { mountOpenGeoWorldTileset } from "../streetLevel/openGeoWorldTileset";
import { OpenGeoWorldLodgeViewer } from "../streetLevel/OpenGeoWorldLodgeViewer";
import { StreetLevelPanel } from "../streetLevel/StreetLevelPanel";

describe("OpenGeoWorld 3D Lodge Loader & Registry", () => {
  it("matches flagship Ugandan lodges by proximity and location hint", () => {
    const bwindi = findNearestOpenGeoWorldScene(-1.02, 29.67);
    expect(bwindi.id).toBe("bwindi-gorilla-safari-lodge");
    expect(bwindi.elevationM).toBeGreaterThan(2000);

    const bunyonyi = findNearestOpenGeoWorldScene(-1.29, 29.99);
    expect(bunyonyi.id).toBe("birdnest-resort-bunyonyi");
    expect(bunyonyi.waterLevelY).not.toBeNull();

    const byHint = findNearestOpenGeoWorldScene(0, 0, "KHotels Entebbe");
    expect(byHint.id).toBe("khotels-entebbe");
  });

  it("renders OpenGeoWorldLodgeViewer safely in SSR with Drone/Walk toggle and provenance layers", () => {
    const html = renderToStaticMarkup(
      createElement(OpenGeoWorldLodgeViewer, {
        currentLat: -1.033,
        currentLng: 29.68,
        locationHint: "Bwindi Gorilla Safari Lodge",
      }),
    );

    expect(html).toContain("OpenGeoWorld 3D Lodge Viewer");
    expect(html).toContain("Drone");
    expect(html).toContain("Walk");
    expect(html).toContain("Load .glb");
    for (const layer of OPENGEOWORLD_PROVENANCE_META) {
      expect(html.replace(/&amp;/g, "&")).toContain(layer.label);
    }
  });

  it("renders StreetLevelPanel with Trail Photos and 3D Lodge Walk mode tabs", () => {
    const html = renderToStaticMarkup(
      createElement(StreetLevelPanel, {
        currentLat: -1.033,
        currentLng: 29.68,
        isOpen: true,
        onClose: vi.fn(),
      }),
    );
    expect(html).toContain("Trail Photos");
    expect(html).toContain("3D Lodge Walk");
  });

  it("mounts and cleanly unmounts Cesium 3D Tiles 1.1 tilesets with geoid offset", async () => {
    const mockPrimitives = {
      add: vi.fn(),
      remove: vi.fn(() => true),
    };
    const mockViewer = { scene: { primitives: mockPrimitives } };
    const mockTileset = { modelMatrix: null as unknown };
    const mockCesium = {
      Cartesian3: {
        fromDegrees: vi.fn(() => ({ x: 1, y: 0, z: 0 })),
        normalize: vi.fn((c) => c),
        multiplyByScalar: vi.fn((c, s) => ({ ...c, s })),
      },
      Matrix4: {
        fromTranslation: vi.fn((vec) => ({ translated: vec })),
      },
      Cesium3DTileset: {
        fromUrl: vi.fn(async () => mockTileset),
      },
    };

    const scene = {
      ...OPENGEOWORLD_LODGE_SCENES[0],
      tilesetUrl: "https://cdn.example.com/bwindi/tileset.json",
    };

    const mounted = await mountOpenGeoWorldTileset(mockCesium, mockViewer, scene);
    expect(mounted).not.toBeNull();
    expect(mockCesium.Cesium3DTileset.fromUrl).toHaveBeenCalledWith(
      "https://cdn.example.com/bwindi/tileset.json",
      expect.any(Object),
    );
    expect(mockPrimitives.add).toHaveBeenCalledWith(mockTileset);
    expect(mounted?.appliedOffsetM).toBe(scene.geoidOffsetM);

    mounted?.unmount();
    expect(mockPrimitives.remove).toHaveBeenCalledWith(mockTileset);
  });
});
