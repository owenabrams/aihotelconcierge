import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  detectAppBasePrefix,
  resolveAuthorizedMediaUrl,
  resolveClientPortalUrl,
} from "../../lib/assetUrl";
import { iconForEntityType, SAFARI_ASSET_BASE } from "../entities/modelRegistry";
import { TacticalHud } from "../hud/TacticalHud";
import { MapExperience } from "../MapExperience";
import { DEFAULT_PROVIDER_PRECEDENCE } from "../providers/catalog";
import type { ImmersiveMapConfig } from "../providers/config";
import { findNearbyOpenGeoWorldScene } from "../streetLevel/openGeoWorldRegistry";
import { resolveInitialStreetTab, StreetLevelPanel } from "../streetLevel/StreetLevelPanel";
import { parseVoiceIntent } from "../voice/VoiceMicButton";

describe("3D Globe subpath asset resolution & overlay restoration", () => {
  afterEach(() => {
    const win = globalThis.window as (Window & { __APP_BASE_PATH__?: string }) | undefined;
    if (win) {
      delete win.__APP_BASE_PATH__;
    }
    vi.unstubAllGlobals();
  });

  it("preserves /client/... paths at root and prefixes under /aihotelconcierge", () => {
    expect(resolveClientPortalUrl("/client/cesium/")).toBe("/client/cesium/");
    expect(iconForEntityType("balloon")).toBe(`${SAFARI_ASSET_BASE}icons/balloon.svg`);

    vi.stubGlobal("window", {
      __APP_BASE_PATH__: "/aihotelconcierge",
      location: { pathname: "/aihotelconcierge/client/" },
    });
    expect(detectAppBasePrefix()).toBe("/aihotelconcierge");
    expect(resolveClientPortalUrl("/client/cesium/")).toBe("/aihotelconcierge/client/cesium/");
    expect(resolveClientPortalUrl("/aihotelconcierge/client/cesium/")).toBe("/aihotelconcierge/client/cesium/");
    expect(iconForEntityType("safari_vehicle")).toBe("/aihotelconcierge/client/models/safari/icons/safari-vehicle.svg");
  });

  it("prefixes and tokenizes /api/cases/... sighting media URLs without double-appending ?t=", () => {
    vi.stubGlobal("window", {
      __APP_BASE_PATH__: "/aihotelconcierge",
      location: {
        pathname: "/aihotelconcierge/client/",
        search: "?case_id=case_rwenzori_margherita_summit&t=url_tok_123",
      },
      localStorage: {
        getItem: () => "stored_tok_456",
      },
    });

    expect(
      resolveAuthorizedMediaUrl("/api/cases/case_rwenzori_margherita_summit/sightings/rw_s_02/photo"),
    ).toBe(
      "/aihotelconcierge/api/cases/case_rwenzori_margherita_summit/sightings/rw_s_02/photo?t=url_tok_123",
    );
    expect(
      resolveAuthorizedMediaUrl(
        "/api/cases/case_rwenzori_margherita_summit/sightings/rw_s_02/photo?t=already_here",
        "explicit_tok",
      ),
    ).toBe(
      "/aihotelconcierge/api/cases/case_rwenzori_margherita_summit/sightings/rw_s_02/photo?t=already_here",
    );
    expect(resolveAuthorizedMediaUrl("/client/landing/rwenzori-trail-sun.webp", "explicit_tok")).toBe(
      "/aihotelconcierge/client/landing/rwenzori-trail-sun.webp",
    );
    expect(resolveAuthorizedMediaUrl("https://cdn.example.com/photo.jpg", "explicit_tok")).toBe(
      "https://cdn.example.com/photo.jpg",
    );
  });

  it("renders Hallstatt toggle, Contacts, and Scenic Trail controls on MapExperience", () => {
    const config: ImmersiveMapConfig = {
      revision: "test-1",
      immersiveEnabled: true,
      precedence: ["osm-standard"],
      sources: [
        {
          sourceId: "osm-standard",
          enabled: true,
          health: "ready",
          reason: null,
          allowedTerrain: ["ellipsoid"],
        },
      ],
    };

    const html = renderToStaticMarkup(
      createElement(MapExperience, {
        caseId: "a69ca2b5583943ad8591446b23c439bf",
        config,
        selectedStop: null,
        trailSegments: [],
        storyItems: [
          {
            id: "stop-1",
            kind: "day",
            occurred_at: "2026-10-18T08:00:00Z",
            day_number: 1,
            title: "Entebbe Arrival",
            description: "Lake Victoria briefing",
            location_label: "Entebbe",
            location: { lat: 0.0512, lng: 32.4637, precision: "exact", source: "booking" },
            media: [],
          },
          {
            id: "stop-2",
            kind: "sighting",
            occurred_at: "2026-10-19T08:00:00Z",
            day_number: 2,
            title: "Bwindi Trailhead",
            description: "Cloud forest canopy",
            location_label: "Bwindi",
            location: { lat: -1.033, lng: 29.68, precision: "exact", source: "booking" },
            media: [],
          },
        ],
        entities: [
          {
            id: "contact-you",
            type: "person",
            source: "own_gps",
            position: { longitude: 29.68, latitude: -1.033, altitudeM: null, altitudeBasis: "authored" },
            observedAt: "2026-10-19T08:00:00Z",
            accuracyM: 5,
            headingDeg: 0,
            context: {
              label: "You (Elena & Daniel)",
              activity: "trekking",
            },
            modelId: null,
            visibility: "self",
          },
        ],
        onClose: vi.fn(),
      }),
    );

    expect(html).toContain("Style: Classic");
    expect(html).toContain("btn-toggle-map-chrome-3d");
    expect(html).toContain("Contacts");
    expect(html).toContain("Scenic Trail &amp; 3D Lodge");
  });

  it("parses pause cruise, rwenzori, elgon and beat voice commands accurately without emojis", () => {
    expect(parseVoiceIntent("pause cruise")?.toolName).toBe("pause_trail_cruise");
    expect(parseVoiceIntent("stop cruise")?.toolName).toBe("stop_trail_cruise");
    expect(parseVoiceIntent("fly to rwenzori")?.args.location_name).toBe("rwenzori");
    expect(parseVoiceIntent("fly to elgon")?.args.location_name).toBe("elgon");
    expect(parseVoiceIntent("next beat")?.toolName).toBe("next_beat");
    expect(parseVoiceIntent("play story")?.toolName).toBe("play_replay");
    expect(parseVoiceIntent("open 3d lodge walk")?.toolName).toBe("open_lodge_walk");
  });

  it("detects nearby OpenGeoWorld lodge scenes within 35km and defaults StreetLevelPanel to 3D Lodge Walk", () => {
    const bwindi = findNearbyOpenGeoWorldScene(-1.033, 29.68);
    expect(bwindi?.id).toBe("bwindi-gorilla-safari-lodge");
    const khotels = findNearbyOpenGeoWorldScene(0.056, 32.463);
    expect(khotels?.id).toBe("khotels-entebbe");
    const byHint = findNearbyOpenGeoWorldScene(-2.33, 34.83, 35, "Mihingo Lodge Sunrise");
    expect(byHint?.id).toBe("mihingo-lodge");
    expect(findNearbyOpenGeoWorldScene(-2.33, 34.83)).toBeNull();

    expect(resolveInitialStreetTab("lodge3d", -2.33, 34.83)).toBe("lodge3d");
    expect(resolveInitialStreetTab("auto", -1.033, 29.68)).toBe("lodge3d");
    expect(resolveInitialStreetTab("auto", -2.33, 34.83)).toBe("photos");
  });

  it("promotes 3D Lodge Walk as a 1-click HUD pill and opens directly on the 3D Lodge Walk tab", () => {
    const hudHtml = renderToStaticMarkup(
      createElement(TacticalHud, {
        camera: { longitude: 29.68, latitude: -1.033, height: 2200, heading: 180, pitch: -30 },
        preset: "natural",
        isCockpitMode: false,
        onOpenMissions: vi.fn(),
        onOpenStreetLevel: vi.fn(),
        onOpenLodgeWalk: vi.fn(),
      }),
    );
    expect(hudHtml).toContain("hud-open-3d-lodge-walk");
    expect(hudHtml).toContain("3D Lodge Walk");
    expect(hudHtml).toContain("is-nearby");
    expect(hudHtml).toContain("Walk Bwindi Gorilla Safari Lodge in 3D");

    const panelDirectHtml = renderToStaticMarkup(
      createElement(StreetLevelPanel, {
        currentLat: -2.33,
        currentLng: 34.83,
        isOpen: true,
        initialTab: "lodge3d",
        onClose: vi.fn(),
      }),
    );
    expect(panelDirectHtml).toContain("3D Lodge Walk");
    expect(panelDirectHtml).toContain('aria-selected="true"');

    const panelAutoNearbyHtml = renderToStaticMarkup(
      createElement(StreetLevelPanel, {
        currentLat: -1.033,
        currentLng: 29.68,
        isOpen: true,
        initialTab: "auto",
        onClose: vi.fn(),
      }),
    );
    expect(panelAutoNearbyHtml).toContain("Loading OpenGeoWorld 3D lodge viewer");
  });

  it("ranks esri-satellite ahead of google-photoreal-direct so rural parks show crisp 3D satellite instead of coarse green tiles", () => {
    expect(DEFAULT_PROVIDER_PRECEDENCE[0]).toBe("esri-satellite");
    expect(DEFAULT_PROVIDER_PRECEDENCE).toContain("google-photoreal-direct");
  });
});
