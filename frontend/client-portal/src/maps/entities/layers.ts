/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Traveler layer-toggle catalog for the safari map (plan §8 Task 13).
 *
 * Layer toggles include own journal, own recorded trail, estimated joins,
 * optional planned forward route, itinerary/lodges, approved POIs/wildlife
 * context, weather/notices and eligible live contacts. Unavailable layers
 * explain the cause and never request consent automatically — availability is
 * computed from already-authorized state only.
 */

export type SafariLayerId =
  | "own-journal"
  | "own-recorded-trail"
  | "estimated-joins"
  | "planned-forward-route"
  | "itinerary-lodges"
  | "approved-pois"
  | "weather-notices"
  | "eligible-live-contacts";

export type SafariLayerAvailability = {
  id: SafariLayerId;
  label: string;
  description: string;
  /** Default visibility. Planned forward route and live contacts stay off. */
  defaultVisible: boolean;
  available: boolean;
  /** Required honest cause when `available` is false; null otherwise. */
  unavailableReason: string | null;
};

export type SafariLayerContext = {
  /** Traveler has consented to recording their own GPS trail. */
  ownTrailConsentOn?: boolean;
  /** Authorized story/story segments exist for this case. */
  hasRecordedTrail?: boolean;
  hasEstimatedJoins?: boolean;
  hasPlannedItinerary?: boolean;
  hasLodges?: boolean;
  hasApprovedPois?: boolean;
  /** Weather/notices source is configured server-side. */
  weatherConfigured?: boolean;
  /** Exact live-community feature is enabled for the tenant AND this reserve. */
  liveCommunityEnabled?: boolean;
  /** At least one eligible contact has separately consented. */
  hasEligibleLiveContacts?: boolean;
};

export function safariLayerCatalog(context: SafariLayerContext = {}): SafariLayerAvailability[] {
  const ownTrailConsentOn = context.ownTrailConsentOn === true;
  const liveCommunityEnabled = context.liveCommunityEnabled === true;
  return [
    {
      id: "own-journal",
      label: "My journal",
      description: "Your own photos and notes plotted on the map.",
      defaultVisible: true,
      available: true,
      unavailableReason: null,
    },
    {
      id: "own-recorded-trail",
      label: "My recorded trail",
      description: "Path recorded from your own GPS while sharing was on.",
      defaultVisible: true,
      available: ownTrailConsentOn && context.hasRecordedTrail === true,
      unavailableReason: ownTrailConsentOn
        ? "No trail has been recorded for this trip yet."
        : "Location sharing for your recorded trail is off. Turn it on in location settings when you want it — nothing is requested from this toggle.",
    },
    {
      id: "estimated-joins",
      label: "Estimated joins",
      description: "Dashed links across gaps where your signal dropped.",
      defaultVisible: true,
      available: context.hasEstimatedJoins === true,
      unavailableReason: "No recorded gaps need estimating — your trail is continuous where it exists.",
    },
    {
      id: "planned-forward-route",
      label: "Planned forward route",
      description: "The rest of your booked itinerary, clearly marked as not yet traveled.",
      defaultVisible: false,
      available: context.hasPlannedItinerary === true,
      unavailableReason: "No remaining booked itinerary is available to project.",
    },
    {
      id: "itinerary-lodges",
      label: "Itinerary & lodges",
      description: "Your booked stops and stays.",
      defaultVisible: true,
      available: context.hasLodges === true,
      unavailableReason: "No booked itinerary is loaded for this case.",
    },
    {
      id: "approved-pois",
      label: "Wildlife & places",
      description: "Operator-approved places and context — never a sighting guarantee.",
      defaultVisible: true,
      available: context.hasApprovedPois === true,
      unavailableReason: "No approved places have been published for this area.",
    },
    {
      id: "weather-notices",
      label: "Weather & notices",
      description: "Dated forecasts and operator notices, with their freshness shown.",
      defaultVisible: true,
      available: context.weatherConfigured === true,
      unavailableReason: "Weather and operator notices are not configured for this trip.",
    },
    {
      id: "eligible-live-contacts",
      label: "Travel companions (live)",
      description: "Exact live positions of adults who separately opted in, refreshed briefly and never stored as trails.",
      defaultVisible: false,
      available: liveCommunityEnabled && context.hasEligibleLiveContacts === true,
      unavailableReason: liveCommunityEnabled
        ? "No one has opted in to share live location for this trip. Invitations are separate — this toggle never asks on anyone's behalf."
        : "Live companion sharing is not available for this trip or reserve.",
    },
  ];
}

/** Filter a catalog down to entries safe to render as visible toggles. */
export function visibleLayers(catalog: SafariLayerAvailability[]): SafariLayerId[] {
  return catalog.filter((layer) => layer.defaultVisible && layer.available).map((layer) => layer.id);
}
