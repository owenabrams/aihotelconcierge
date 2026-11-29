import { describe, expect, it } from "vitest";
import { safariLayerCatalog, visibleLayers, type SafariLayerContext } from "../entities/layers";

const fullyAvailable: SafariLayerContext = {
  ownTrailConsentOn: true,
  hasRecordedTrail: true,
  hasEstimatedJoins: true,
  hasPlannedItinerary: true,
  hasLodges: true,
  hasApprovedPois: true,
  weatherConfigured: true,
  liveCommunityEnabled: true,
  hasEligibleLiveContacts: true,
};

describe("safariLayerCatalog", () => {
  it("covers all eight traveler toggles", () => {
    const ids = safariLayerCatalog(fullyAvailable).map((layer) => layer.id);
    expect(ids).toEqual([
      "own-journal",
      "own-recorded-trail",
      "estimated-joins",
      "planned-forward-route",
      "itinerary-lodges",
      "approved-pois",
      "weather-notices",
      "eligible-live-contacts",
    ]);
  });

  it("explains unavailability honestly instead of hiding toggles", () => {
    const empty = safariLayerCatalog({});
    for (const layer of empty) {
      if (!layer.available) expect(layer.unavailableReason?.length ?? 0).toBeGreaterThan(10);
      else expect(layer.unavailableReason).toBeNull();
    }
    const trail = empty.find((layer) => layer.id === "own-recorded-trail");
    expect(trail?.unavailableReason).toContain("off");
    expect(trail?.unavailableReason).toContain("nothing is requested from this toggle");
  });

  it("keeps planned forward route and live contacts off by default", () => {
    const catalog = safariLayerCatalog(fullyAvailable);
    expect(catalog.find((layer) => layer.id === "planned-forward-route")?.defaultVisible).toBe(false);
    expect(catalog.find((layer) => layer.id === "eligible-live-contacts")?.defaultVisible).toBe(false);
  });

  it("fails closed on live contacts without tenant/reserve enablement or consented adults", () => {
    expect(safariLayerCatalog({ hasEligibleLiveContacts: true }).find((layer) => layer.id === "eligible-live-contacts")?.available).toBe(false);
    expect(
      safariLayerCatalog({ liveCommunityEnabled: true }).find((layer) => layer.id === "eligible-live-contacts")?.unavailableReason,
    ).toContain("opted in");
    // Live contacts never request consent through the layer toggle.
    const reason = safariLayerCatalog({ liveCommunityEnabled: true }).find((layer) => layer.id === "eligible-live-contacts")?.unavailableReason ?? "";
    expect(reason).toContain("never asks on anyone's behalf");
  });

  it("lists only available defaults as visible", () => {
    const nothing = visibleLayers(safariLayerCatalog({}));
    expect(nothing).toEqual(["own-journal"]);
    const everything = visibleLayers(safariLayerCatalog(fullyAvailable));
    expect(everything).toContain("own-recorded-trail");
    expect(everything).not.toContain("eligible-live-contacts");
    expect(everything).not.toContain("planned-forward-route");
  });
});
