/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * OpsLiveMap — a small live map in the ops CaseDetail view showing the
 * client's most recent GPS position and a 2-hour trail. Polls the staff-gated
 * `/api/cases/{id}/location-trail` endpoint every 10 seconds while the case
 * is IN_TRIP and location sharing is enabled.
 *
 * Task 14: the endpoint answers from the dedicated telemetry store (dual-read
 * with the legacy case payload during the compatibility window) and entries
 * are pruned to the same two-hour retention window server-side. Entries may
 * omit `heading_deg`/`speed_mps` (the dedicated store keeps position,
 * accuracy and capture time), so every read of those fields is optional
 * already. Specialist tracking stays opt-in: sharing OFF renders no trail.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

import { fetchClientLocation } from "../api";
import type { LocationTrailEntry, LocationTrailResponse } from "../api";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

type OpsLiveMapProps = {
  caseId: string;
  /** The case's current step — map only renders when IN_TRIP. */
  currentStep: string;
};

const POLL_INTERVAL_MS = 10_000;

// ---------------------------------------------------------------------------
// Leaflet icons
// ---------------------------------------------------------------------------

function clientDotIcon(): L.DivIcon {
  return L.divIcon({
    className: "ops-client-dot",
    html: `<div class="ops-position-pulse"></div>`,
    iconSize: [16, 16],
    iconAnchor: [8, 8],
  });
}

function trailDotIcon(): L.DivIcon {
  return L.divIcon({
    className: "ops-trail-dot",
    html: `<div class="ops-trail-point"></div>`,
    iconSize: [6, 6],
    iconAnchor: [3, 3],
  });
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function OpsLiveMap({ caseId, currentStep }: OpsLiveMapProps): ReactElement | null {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const clientMarkerRef = useRef<L.Marker | null>(null);
  const trailLayerRef = useRef<L.LayerGroup | null>(null);

  const [data, setData] = useState<LocationTrailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mapReady, setMapReady] = useState(false);

  // Only render when IN_TRIP
  if (currentStep !== "IN_TRIP") return null;

  // ------------------------------------------------------------------
  // Initialise Leaflet map
  // ------------------------------------------------------------------
  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return;

    const map = L.map(mapContainerRef.current, {
      center: [0.0, 32.0],
      zoom: 8,
      zoomControl: true,
      attributionControl: false,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OSM</a>',
      maxZoom: 19,
    }).addTo(map);

    const trailGroup = L.layerGroup().addTo(map);
    trailLayerRef.current = trailGroup;

    mapRef.current = map;
    setMapReady(true);

    return () => {
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, []);

  // ------------------------------------------------------------------
  // Poll endpoint every POLL_INTERVAL_MS
  // ------------------------------------------------------------------
  const poll = useCallback(async () => {
    try {
      const result = await fetchClientLocation(caseId);
      setData(result);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Location unavailable");
    }
  }, [caseId]);

  useEffect(() => {
    poll();
    const interval = setInterval(poll, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [poll]);

  // ------------------------------------------------------------------
  // Update map markers from trail data
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const trailGroup = trailLayerRef.current;
    if (!map || !trailGroup || !data) return;

    // Clear existing markers
    trailGroup.clearLayers();
    if (clientMarkerRef.current) {
      map.removeLayer(clientMarkerRef.current);
      clientMarkerRef.current = null;
    }

    const { trail, latest } = data;

    // Draw trail line
    if (trail.length >= 2) {
      const points: L.LatLngExpression[] = trail.map((e) => [e.lat, e.lng]);
      L.polyline(points, {
        // Leaflet's SVG renderer applies `color` via
        // `path.setAttribute('stroke', options.color)` (see
        // leaflet/dist/leaflet-src.js _updateStyle), which resolves var()
        // exactly like any other inline SVG presentation attribute
        // (confirmed empirically with headless Chrome).
        color: "var(--brand-terracotta)",
        weight: 3,
        opacity: 0.6,
      }).addTo(trailGroup);
    }

    // Draw trail dots
    for (const entry of trail) {
      L.marker([entry.lat, entry.lng], { icon: trailDotIcon() }).addTo(trailGroup);
    }

    // Current position (pulsing dot)
    if (latest) {
      const marker = L.marker([latest.lat, latest.lng], {
        icon: clientDotIcon(),
        zIndexOffset: 1000,
      }).addTo(map);

      marker.bindPopup(
        `Client position<br/>${new Date(latest.ts).toLocaleTimeString()}${
          latest.heading_deg != null
            ? `<br/>Heading: ${Math.round(latest.heading_deg)}°`
            : ""
        }${
          latest.speed_mps != null
            ? `<br/>Speed: ${(latest.speed_mps * 3.6).toFixed(0)} km/h`
            : ""
        }`,
      );

      clientMarkerRef.current = marker;

      // Pan to position on first fix
      map.setView([latest.lat, latest.lng], map.getZoom() < 13 ? 13 : map.getZoom());
    }
  }, [data]);

  // ------------------------------------------------------------------
  // Status text
  // ------------------------------------------------------------------
  const statusText = (() => {
    if (!data) return "Loading…";
    if (!data.sharing_enabled) return "Location sharing is OFF";
    if (!data.latest) return "Sharing enabled — waiting for GPS fix";
    const age = Math.round(
      (Date.now() - new Date(data.latest.ts).getTime()) / 1000,
    );
    if (age > 300) return `Last seen ${Math.round(age / 60)} min ago — client may be offline`;
    return `Live — updated ${age}s ago`;
  })();

  // ------------------------------------------------------------------
  // Render
  // ------------------------------------------------------------------
  return (
    <div className="ops-livemap-wrap">
      <div className="ops-livemap-header">
        <span className="ops-livemap-title">Live map</span>
        <span
          className={`ops-livemap-status ${
            data?.sharing_enabled && data?.latest ? "live" : "off"
          }`}
        >
          <span className="ops-status-dot" />
          {statusText}
        </span>
      </div>

      {error && <div className="ops-livemap-error">{error}</div>}

      <div ref={mapContainerRef} className="ops-livemap-container" />
    </div>
  );
}
