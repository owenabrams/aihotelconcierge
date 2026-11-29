/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * A pre-departure view of the accepted itinerary. This is deliberately a
 * presentation-only companion to the preparation hub: it never changes the
 * safari step, requests location, or treats planned stops as travelled.
 */

import { useState } from "react";
import type { ReactElement } from "react";

import type { JourneyStoryItem, JourneyStoryPage } from "../types";
import "./ExpeditionPreview.css";

type ExpeditionPreviewProps = {
  story: JourneyStoryPage | null;
  onGetReadyOffline: () => void;
  onAskConcierge: () => void;
};

export type ExpeditionPreviewModel = {
  days: Array<{
    id: string;
    label: string;
    title: string;
    locationLabel: string | null;
  }>;
  firstStay: {
    title: string;
    dayNumber: number | null;
    locationLabel: string | null;
  } | null;
  plannedConnections: number;
  durationDays: number | null;
};

function previewDay(item: JourneyStoryItem): ExpeditionPreviewModel["days"][number] {
  return {
    id: item.id,
    label: item.day_number != null ? `Day ${item.day_number}` : "Planned day",
    title: item.title,
    locationLabel: item.location_label,
  };
}

/**
 * Derive only itinerary-backed language for the anticipation surface. A
 * missing accepted-itinerary source means the caller keeps the legacy hub.
 */
export function buildExpeditionPreviewModel(story: JourneyStoryPage | null): ExpeditionPreviewModel | null {
  const acceptedItinerary = story?.sources.find((source) => source.id === "booking");
  if (!story || acceptedItinerary?.status !== "available") return null;

  const days = story.items.filter((item) => item.kind === "day").map(previewDay);
  const firstLodge = story.items.find((item) => item.kind === "lodge");

  return {
    days,
    firstStay: firstLodge
      ? {
          title: firstLodge.title,
          dayNumber: firstLodge.day_number,
          locationLabel: firstLodge.location_label,
        }
      : null,
    plannedConnections: story.segments.filter((segment) => segment.kind === "planned").length,
    durationDays: story.trip.duration_days,
  };
}

export function ExpeditionPreview({
  story,
  onGetReadyOffline,
  onAskConcierge,
}: ExpeditionPreviewProps): ReactElement | null {
  const [expanded, setExpanded] = useState(false);
  const model = buildExpeditionPreviewModel(story);
  if (!model) return null;

  const firstStayDescription = model.firstStay
    ? `${model.firstStay.title}${model.firstStay.locationLabel ? ` in ${model.firstStay.locationLabel}` : ""}`
    : null;

  return (
    <section className="expedition-preview" aria-labelledby="expedition-preview-heading">
      <div className="expedition-preview-heading">
        <div>
          <p className="expedition-preview-eyebrow">Accepted itinerary</p>
          <h2 id="expedition-preview-heading" className="serif">Your expedition, ahead</h2>
        </div>
        <span className="expedition-preview-status">Planned, not travelled</span>
      </div>

      <p className="expedition-preview-summary">
        {model.durationDays != null
          ? `${model.durationDays} planned day${model.durationDays === 1 ? "" : "s"} ahead.`
          : "Your planned days are taking shape."}
        {model.plannedConnections > 0
          ? ` ${model.plannedConnections} planned route connection${model.plannedConnections === 1 ? "" : "s"} shown below.`
          : " Route details will appear here when they are available."}
      </p>

      {firstStayDescription && (
        <p className="expedition-preview-first-stay">
          <strong>First planned stay:</strong> {firstStayDescription}
          {model.firstStay?.dayNumber != null ? ` · Day ${model.firstStay.dayNumber}` : ""}
        </p>
      )}

      {expanded && (
        <div className="expedition-preview-details" id="expedition-preview-details">
          {model.days.length > 0 ? (
            <ol className="expedition-preview-days" aria-label="Planned itinerary days">
              {model.days.map((day) => (
                <li key={day.id}>
                  <span>{day.label}</span>
                  <strong>{day.title}</strong>
                  {day.locationLabel && <small>{day.locationLabel}</small>}
                </li>
              ))}
            </ol>
          ) : (
            <p className="expedition-preview-empty">Your accepted itinerary does not list day-by-day stops yet.</p>
          )}
          <p className="expedition-preview-route-note">
            Planned routes are estimates from your accepted itinerary, not a record of travel. Wildlife sightings are never guaranteed.
          </p>
          <p className="expedition-preview-keepsake">
            During safari, a note or photo you choose to save can become part of a keepsake you review later.
          </p>
        </div>
      )}

      <div className="expedition-preview-actions">
        <button
          type="button"
          className="expedition-preview-primary"
          data-component-id="expedition-preview"
          aria-expanded={expanded}
          aria-controls="expedition-preview-details"
          onClick={() => setExpanded((isExpanded) => !isExpanded)}
        >
          {expanded ? "Hide expedition preview" : "Explore my expedition"}
        </button>
        <button
          type="button"
          className="expedition-preview-secondary"
          data-component-id="btn-get-ready-offline"
          onClick={onGetReadyOffline}
        >
          Get ready offline
        </button>
        <button
          type="button"
          className="expedition-preview-link"
          data-component-id="btn-ask-concierge-expedition"
          onClick={onAskConcierge}
        >
          Ask concierge
        </button>
      </div>
    </section>
  );
}
