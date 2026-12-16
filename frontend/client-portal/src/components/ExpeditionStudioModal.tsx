/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Visual Expedition Studio & 3D Trail Director.
 * Industry Standard Airbnb DLS UI.
 *
 * Lets tourists and ops admins visually engineer new expeditions with:
 * - Topological GIS road & trail snapping
 * - Reversal elimination (monotonic forward movement)
 * - Topographic altitude baseline clamping (+240m AGL)
 * - Automated 3D camera overview & scene shot director
 * - Milestone dwell holds and smooth fly trail cruise flight
 */

import { useState, useEffect } from "react";
import type { ReactElement } from "react";
import { createPortal } from "react-dom";
import { createStudioExpedition, type StudioWaypointInput } from "../api";
import { resolveClientPortalUrl } from "../lib/assetUrl";
import "./ExpeditionStudioModal.css";

type Props = {
  isOpen: boolean;
  onClose: () => void;
  currentLat?: number;
  currentLng?: number;
};

const PHOTO_OPTIONS = [
  { label: "Sunlit Mountain Trail", url: "/client/landing/rwenzori-trail-sun.webp" },
  { label: "Volcanic Crater Lake", url: "/client/landing/crater-lake.webp" },
  { label: "Alpine Bog Boardwalks", url: "/client/landing/rwenzori-boardwalk.webp" },
  { label: "Glacial Ice Fields", url: "/client/landing/rwenzori-glacier.webp" },
  { label: "Alpine Cirque Lake", url: "/client/landing/rwenzori-lake.webp" },
  { label: "Summit Cloud Sea", url: "/client/landing/summit-clouds.webp" },
  { label: "Summit Victory Group", url: "/client/landing/summit-group.webp" },
  { label: "Savannah Migration Crossing", url: "/client/landing/migration-crossing.webp" },
  { label: "Cheetah Family", url: "/client/landing/cheetah-family.webp" },
  { label: "Lake Bunyonyi Terraces", url: "/client/landing/lake-bunyonyi.webp" },
];

const TEMPLATES: Record<string, {
  title: string;
  country: string;
  region: string;
  durationDays: number;
  tier: string;
  waypoints: StudioWaypointInput[];
}> = {
  elgon: {
    title: "Mount Elgon Caldera & Sipi Falls Trek",
    country: "Uganda",
    region: "uganda",
    durationDays: 5,
    tier: "luxury",
    waypoints: [
      {
        name: "Mbale Gateway Base",
        day: 1,
        lat: 1.0784,
        lng: 34.1755,
        altitude_m: 1140,
        note: "Expedition briefing in the lush Mbale foothills.",
        photo_url: "/client/landing/rwenzori-trail-sun.webp",
        mode: "road",
      },
      {
        name: "Sipi Falls Triple Cascade",
        day: 2,
        lat: 1.3412,
        lng: 34.3644,
        altitude_m: 1775,
        note: "Spectacular 100m cascade over volcanic basalt cliffs.",
        photo_url: "/client/landing/crater-lake.webp",
        mode: "trail",
      },
      {
        name: "Kapkwai Forest Exploration Center",
        day: 3,
        lat: 1.3050,
        lng: 34.4120,
        altitude_m: 2050,
        note: "Entering primary Podocarpus forest belt with black-and-white colobus monkeys.",
        photo_url: "/client/landing/rwenzori-boardwalk.webp",
        mode: "trail",
      },
      {
        name: "Mude Cave Alpine Camp",
        day: 4,
        lat: 1.1820,
        lng: 34.5120,
        altitude_m: 3500,
        note: "Afro-alpine moorland camp surrounded by giant lobelias and groundsels.",
        photo_url: "/client/landing/rwenzori-lake.webp",
        mode: "trail",
      },
      {
        name: "Wagagai Peak: Mount Elgon Caldera Rim",
        day: 5,
        lat: 1.1210,
        lng: 34.5420,
        altitude_m: 4321,
        note: "Standing atop Wagagai Peak (4,321m) overlooking the largest intact volcanic caldera in the world.",
        photo_url: "/client/landing/summit-group.webp",
        mode: "trail",
      },
    ],
  },
  kilimanjaro: {
    title: "Mount Kilimanjaro Machame Glacier Ascent",
    country: "Tanzania",
    region: "tanzania",
    durationDays: 7,
    tier: "luxury",
    waypoints: [
      {
        name: "Machame Gate Trailhead",
        day: 1,
        lat: -3.1728,
        lng: 37.2403,
        altitude_m: 1800,
        note: "Registration at the Machame gate rainforest trailhead.",
        photo_url: "/client/landing/rwenzori-trail-sun.webp",
        mode: "trail",
      },
      {
        name: "Machame Camp (Cloud Forest)",
        day: 2,
        lat: -3.1412,
        lng: 37.2615,
        altitude_m: 3000,
        note: "First high camp above the montane cloud forest canopy.",
        photo_url: "/client/landing/rwenzori-boardwalk.webp",
        mode: "trail",
      },
      {
        name: "Shira Plateau Volcanic Moorland",
        day: 3,
        lat: -3.0850,
        lng: 37.2910,
        altitude_m: 3840,
        note: "Crossing ancient collapsed volcanic caldera plateau toward Lava Tower.",
        photo_url: "/client/landing/rwenzori-lake.webp",
        mode: "trail",
      },
      {
        name: "Barranco Wall Scramble",
        day: 4,
        lat: -3.0780,
        lng: 37.3310,
        altitude_m: 3950,
        note: "Scrambling the famous non-technical Barranco Wall under Heim Glacier.",
        photo_url: "/client/landing/summit-clouds.webp",
        mode: "trail",
      },
      {
        name: "Karanga Alpine Valley",
        day: 5,
        lat: -3.0720,
        lng: 37.3610,
        altitude_m: 3995,
        note: "Acclimatisation rest day before pushing to Barafu ridge base camp.",
        photo_url: "/client/landing/rwenzori-glacier.webp",
        mode: "trail",
      },
      {
        name: "Barafu Summit Ridge Camp",
        day: 6,
        lat: -3.0650,
        lng: 37.3820,
        altitude_m: 4673,
        note: "Exposed rocky ridge staging ground for the midnight summit push.",
        photo_url: "/client/landing/summit-group.webp",
        mode: "trail",
      },
      {
        name: "Uhuru Peak: Roof of Africa",
        day: 7,
        lat: -3.0758,
        lng: 37.3533,
        altitude_m: 5895,
        note: "Uhuru Peak summit (5,895m) sunrise over the Rebmann glacier fields.",
        photo_url: "/client/landing/summit-group.webp",
        mode: "trail",
      },
    ],
  },
  grumeti: {
    title: "Serengeti Western Corridor & Grumeti River Migration",
    country: "Tanzania",
    region: "tanzania",
    durationDays: 4,
    tier: "signature",
    waypoints: [
      {
        name: "Seronera Central Valley Airstrip",
        day: 1,
        lat: -2.3300,
        lng: 34.8200,
        altitude_m: 1500,
        note: "Scenic bush plane arrival and acacia savannah drive.",
        photo_url: "/client/landing/lake-bunyonyi.webp",
        mode: "flight",
      },
      {
        name: "Kirawira Western Migration Plains",
        day: 2,
        lat: -2.2500,
        lng: 34.3500,
        altitude_m: 1380,
        note: "Tracking massive wildebeest and zebra mega-herds.",
        photo_url: "/client/landing/migration-crossing.webp",
        mode: "road",
      },
      {
        name: "Grumeti River Crocodile Crossing Ford",
        day: 3,
        lat: -2.1800,
        lng: 34.1800,
        altitude_m: 1350,
        note: "Historic river crossing known for colossal Nile crocodiles and gallery forests.",
        photo_url: "/client/landing/crater-lake.webp",
        mode: "road",
      },
      {
        name: "Singita Grumeti Private Reserve",
        day: 4,
        lat: -2.1200,
        lng: 34.0500,
        altitude_m: 1320,
        note: "Exclusive nocturnal game drive spotting leopards and bushbabies.",
        photo_url: "/client/landing/rwenzori-trail-sun.webp",
        mode: "road",
      },
    ],
  },
  jinja: {
    title: "Nile River Explorers: Grade 5 Two-Day Expedition",
    country: "Uganda",
    region: "jinja_nile",
    durationDays: 2,
    tier: "signature",
    waypoints: [
      {
        name: "Explorers River Camp (Bujagali)",
        day: 1,
        lat: 0.4841,
        lng: 33.1636,
        altitude_m: 1150,
        note: "Breakfast overlooking the Nile, lifejacket/helmet fitting, and guide briefing.",
        photo_url: "/client/landing/jinja-bujagali-camp-800.webp",
        mode: "trail",
      },
      {
        name: "Overtime (Grade 5 Stepped Drop)",
        day: 1,
        lat: 0.5450,
        lng: 33.0880,
        altitude_m: 1105,
        note: "Steep 4-meter stepped drop creating exploding hydraulic pillows and air time.",
        photo_url: "/client/landing/nile-rafting-800.webp",
        mode: "trail",
      },
      {
        name: "Itanda Falls & The Bad Place (Grade 5)",
        day: 1,
        lat: 0.5750,
        lng: 33.0645,
        altitude_m: 1060,
        note: "Africa's largest hydraulic hole delivering adrenaline flips under safety kayaker escort.",
        photo_url: "/client/landing/jinja-itanda-falls-800.webp",
        mode: "trail",
      },
      {
        name: "Bujagali Cliff Sunset & Campfire",
        day: 1,
        lat: 0.6170,
        lng: 33.0505,
        altitude_m: 1042,
        note: "Riverbank sunset wraps, drumming, and GoPro highlight reel above the Nile gorge.",
        photo_url: "/client/landing/dancer-800.webp",
        mode: "trail",
      },
      {
        name: "Nile High Gorge Platform",
        day: 2,
        lat: 0.4910,
        lng: 33.1520,
        altitude_m: 1185,
        note: "Morning cliffside vantage above the turquoise Nile rapids before downstream kayaking.",
        photo_url: "/client/landing/jinja-bungee-gorge-800.webp",
        mode: "trail",
      },
      {
        name: "Source of the Nile Boat Cruise",
        day: 2,
        lat: 0.4220,
        lng: 33.1950,
        altitude_m: 1134,
        note: "Calm timber launch gliding past Lake Victoria papyrus islands and cormorants.",
        photo_url: "/client/landing/jinja-source-nile-boat-800.webp",
        mode: "trail",
      },
    ],
  },
};

export function ExpeditionStudioModal({
  isOpen,
  onClose,
  currentLat,
  currentLng,
}: Props): ReactElement | null {
  const [activeTemplate, setActiveTemplate] = useState<string>("elgon");
  const [title, setTitle] = useState("Mount Elgon Caldera & Sipi Falls Trek");
  const [country, setCountry] = useState("Uganda");
  const [durationDays, setDurationDays] = useState(5);
  const [tier, setTier] = useState("luxury");
  const [waypoints, setWaypoints] = useState<StudioWaypointInput[]>(
    TEMPLATES.elgon.waypoints,
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [createdResult, setCreatedResult] = useState<{
    case_id: string;
    token: string;
    url: string;
    total_distance_km: number;
    trail_points_count: number;
  } | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = originalOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleApplyTemplate = (key: string) => {
    const tpl = TEMPLATES[key];
    if (tpl) {
      setActiveTemplate(key);
      setTitle(tpl.title);
      setCountry(tpl.country);
      setDurationDays(tpl.durationDays);
      setTier(tpl.tier);
      setWaypoints(tpl.waypoints);
      setCreatedResult(null);
      setErrorMsg(null);
    }
  };

  const handleAddWaypoint = () => {
    const nextDay = Math.min(durationDays, waypoints.length + 1);
    const lastWp = waypoints[waypoints.length - 1];
    const newWp: StudioWaypointInput = {
      name: `Waypoint ${waypoints.length + 1}`,
      day: nextDay,
      lat: currentLat ?? (lastWp ? parseFloat((lastWp.lat + 0.05).toFixed(4)) : 0.3500),
      lng: currentLng ?? (lastWp ? parseFloat((lastWp.lng - 0.05).toFixed(4)) : 30.0000),
      altitude_m: lastWp?.altitude_m ? lastWp.altitude_m + 300 : 2000,
      note: "Scenic trail waypoint with geolocated observation card.",
      photo_url: resolveClientPortalUrl(PHOTO_OPTIONS[waypoints.length % PHOTO_OPTIONS.length].url),
      mode: "trail",
    };
    setWaypoints([...waypoints, newWp]);
  };

  const handleUpdateWaypoint = (idx: number, patch: Partial<StudioWaypointInput>) => {
    setWaypoints((prev) =>
      prev.map((wp, i) => (i === idx ? { ...wp, ...patch } : wp)),
    );
  };

  const handleRemoveWaypoint = (idx: number) => {
    if (waypoints.length <= 2) {
      setErrorMsg("An expedition requires at least 2 waypoints.");
      return;
    }
    setWaypoints((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleMoveWaypoint = (idx: number, dir: -1 | 1) => {
    const targetIdx = idx + dir;
    if (targetIdx < 0 || targetIdx >= waypoints.length) return;
    setWaypoints((prev) => {
      const copy = [...prev];
      const temp = copy[idx];
      copy[idx] = copy[targetIdx];
      copy[targetIdx] = temp;
      return copy;
    });
  };

  const handleBuildExpedition = async () => {
    if (!title.trim()) {
      setErrorMsg("Please enter a journey title.");
      return;
    }
    if (waypoints.length < 2) {
      setErrorMsg("Please include at least 2 waypoints.");
      return;
    }
    for (let i = 0; i < waypoints.length; i += 1) {
      const wp = waypoints[i];
      if (!wp.name || !wp.name.trim()) {
        setErrorMsg(`Waypoint #${i + 1} requires a stop name.`);
        return;
      }
      if (!Number.isFinite(wp.lat) || !Number.isFinite(wp.lng) || wp.lat < -90 || wp.lat > 90 || wp.lng < -180 || wp.lng > 180) {
        setErrorMsg(`Waypoint "${wp.name}" has invalid WGS84 coordinates (lat -90..90, lng -180..180).`);
        return;
      }
      if (Math.abs(wp.lat) < 0.0001 && Math.abs(wp.lng) < 0.0001) {
        setErrorMsg(`Waypoint "${wp.name}" cannot sit at (0, 0). Please enter real GPS coordinates.`);
        return;
      }
    }
    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await createStudioExpedition({
        title,
        country,
        region: "auto",
        duration_days: durationDays,
        tier,
        client_name: "Safari Expedition Explorer",
        waypoints,
      });
      setCreatedResult(res);
      // Auto-navigate after brief celebratory hold
      setTimeout(() => {
        window.location.search = `?case_id=${res.case_id}&t=${res.token}&mode=3d`;
      }, 1200);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to build expedition.");
      setIsSubmitting(false);
    }
  };

  return createPortal(
    <div className="studio-backdrop" role="dialog" aria-modal="true" aria-label="Expedition Studio">
      <div className="studio-modal">
        {/* Header (Airbnb DLS style) */}
        <div className="studio-header">
          <div className="studio-header-titles">
            <div className="studio-badge-row">
              <span className="studio-badge">Expedition Studio</span>
              <span className="studio-subbadge">Automated 3D Geospatial Engine</span>
            </div>
            <h2>Interactive 3D Trail &amp; Story Studio</h2>
            <p>
              Design an expedition with automated road/trail snapping, zero-reversal forward flight, and 3D terrain clamping.
            </p>
          </div>
          <button type="button" className="studio-close-btn" onClick={onClose} aria-label="Close Studio" title="Close">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        {/* Quick Template Toolbar (Airbnb Category Filter Pill Bar) */}
        <div className="studio-template-bar">
          <span className="tpl-label">Quick Templates:</span>
          <button
            type="button"
            className={`tpl-btn ${activeTemplate === "elgon" ? "active" : ""}`}
            onClick={() => handleApplyTemplate("elgon")}
          >
            Mount Elgon Caldera (5D)
          </button>
          <button
            type="button"
            className={`tpl-btn ${activeTemplate === "kilimanjaro" ? "active" : ""}`}
            onClick={() => handleApplyTemplate("kilimanjaro")}
          >
            Kilimanjaro Machame (6D)
          </button>
          <button
            type="button"
            className={`tpl-btn ${activeTemplate === "grumeti" ? "active" : ""}`}
            onClick={() => handleApplyTemplate("grumeti")}
          >
            Serengeti Grumeti (4D)
          </button>
          <button
            type="button"
            className={`tpl-btn ${activeTemplate === "jinja" ? "active" : ""}`}
            onClick={() => handleApplyTemplate("jinja")}
          >
            Jinja Nile Rafting (3D)
          </button>
        </div>

        {/* Studio Scrollable Body */}
        <div className="studio-body-scroll">
          <div className="studio-grid">
            {/* Left Column: Attributes & Waypoint Sequencer */}
            <div className="studio-left-col">
              <div className="studio-card">
                <div className="studio-card-header">
                  <h3>Expedition Attributes</h3>
                  <span className="studio-card-sub">Core travel metadata</span>
                </div>
                <div className="studio-form-row">
                  <div className="studio-field" style={{ flex: 2 }}>
                    <label>Expedition Title</label>
                    <input
                      type="text"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder="e.g. Mount Elgon Caldera & Sipi Falls Trek"
                    />
                  </div>
                  <div className="studio-field">
                    <label>Country</label>
                    <select value={country} onChange={(e) => setCountry(e.target.value)}>
                      <option value="Uganda">Uganda</option>
                      <option value="Tanzania">Tanzania</option>
                      <option value="Kenya">Kenya</option>
                      <option value="Rwanda">Rwanda</option>
                    </select>
                  </div>
                  <div className="studio-field">
                    <label>Duration (Days)</label>
                    <input
                      type="number"
                      min="2"
                      max="30"
                      value={durationDays}
                      onChange={(e) => setDurationDays(parseInt(e.target.value, 10) || 5)}
                    />
                  </div>
                </div>
              </div>

              {/* Waypoint Sequencer */}
              <div className="studio-card">
                <div className="studio-card-header">
                  <div>
                    <h3>Trail Waypoints &amp; Huts ({waypoints.length})</h3>
                    <span className="studio-card-sub">Numbered route stops, huts, and photo landmarks</span>
                  </div>
                  <button type="button" className="studio-btn-add" onClick={handleAddWaypoint}>
                    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                      <line x1="12" y1="5" x2="12" y2="19" />
                      <line x1="5" y1="12" x2="19" y2="12" />
                    </svg>
                    Add Waypoint
                  </button>
                </div>

                <div className="waypoint-list">
                  {waypoints.map((wp, idx) => (
                    <div key={idx} className="waypoint-card">
                      <div className="wp-header">
                        <div className="wp-seq-badge">
                          <span className="wp-num">{idx + 1}</span>
                          <span className="wp-day">Day {wp.day}</span>
                        </div>
                        <input
                          type="text"
                          className="wp-name-input"
                          value={wp.name}
                          onChange={(e) => handleUpdateWaypoint(idx, { name: e.target.value })}
                          placeholder="Waypoint or Lodge Name"
                        />
                        <div className="wp-reorder-btns">
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => handleMoveWaypoint(idx, -1)}
                            title="Move earlier"
                            aria-label="Move earlier"
                          >
                            ▲
                          </button>
                          <button
                            type="button"
                            disabled={idx === waypoints.length - 1}
                            onClick={() => handleMoveWaypoint(idx, 1)}
                            title="Move later"
                            aria-label="Move later"
                          >
                            ▼
                          </button>
                          <button
                            type="button"
                            className="wp-delete-btn"
                            onClick={() => handleRemoveWaypoint(idx)}
                            title="Remove waypoint"
                            aria-label="Remove waypoint"
                          >
                            ✕
                          </button>
                        </div>
                      </div>

                      <div className="wp-body-grid">
                        <div className="wp-field">
                          <label>Latitude</label>
                          <input
                            type="number"
                            step="0.0001"
                            value={wp.lat}
                            onChange={(e) =>
                              handleUpdateWaypoint(idx, { lat: parseFloat(e.target.value) || 0 })
                            }
                          />
                        </div>
                        <div className="wp-field">
                          <label>Longitude</label>
                          <input
                            type="number"
                            step="0.0001"
                            value={wp.lng}
                            onChange={(e) =>
                              handleUpdateWaypoint(idx, { lng: parseFloat(e.target.value) || 0 })
                            }
                          />
                        </div>
                        <div className="wp-field">
                          <label>Transit Mode</label>
                          <select
                            value={wp.mode}
                            onChange={(e) =>
                              handleUpdateWaypoint(idx, {
                                mode: e.target.value as "trail" | "road" | "flight",
                              })
                            }
                          >
                            <option value="trail">Mountain Footpath</option>
                            <option value="road">Safari Road / Track</option>
                            <option value="flight">Scenic Flight</option>
                          </select>
                        </div>
                        <div className="wp-field">
                          <label>Card Photo</label>
                          <select
                            value={wp.photo_url ?? ""}
                            onChange={(e) => handleUpdateWaypoint(idx, { photo_url: e.target.value })}
                          >
                            {PHOTO_OPTIONS.map((opt) => (
                              <option key={opt.url} value={opt.url}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="wp-field" style={{ marginTop: "10px" }}>
                        <label>Observation / Field Narrative</label>
                        <input
                          type="text"
                          value={wp.note ?? ""}
                          onChange={(e) => handleUpdateWaypoint(idx, { note: e.target.value })}
                          placeholder="Key wildlife, terrain, or landmark observation note"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Right Column: Automated Engineering Health Radar */}
            <div className="studio-right-col">
              <div className="studio-card engineering-radar-card">
                <div className="radar-header">
                  <span className="radar-pulse-dot" />
                  <div>
                    <h3>Automated Radar</h3>
                    <span className="radar-subtitle">Active GIS &amp; 3D flight calibration</span>
                  </div>
                </div>

                <div className="radar-checks-list">
                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Road &amp; Trail GIS Snapping</strong>
                      <p>Snaps to authentic highways, park tracks, and mountain paths.</p>
                    </div>
                  </div>

                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Zero-Reversal Pruning</strong>
                      <p>Deflections &gt;90° automatically smoothed into forward progression.</p>
                    </div>
                  </div>

                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Altitude Clamping (+240m AGL)</strong>
                      <p>Hugs ground elevation without clipping into bedrock.</p>
                    </div>
                  </div>

                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Dynamic 3D Camera Overview</strong>
                      <p>Calculates bounding box, heading, and orbital height.</p>
                    </div>
                  </div>

                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Voice Assistant Lexicon</strong>
                      <p>Registers all {waypoints.length} waypoint names automatically.</p>
                    </div>
                  </div>

                  <div className="radar-check-item">
                    <div className="check-icon">✓</div>
                    <div>
                      <strong>Milestone Dwell Holds</strong>
                      <p>Auto-calibrates 2.5s photo/video dwell holds at each stop.</p>
                    </div>
                  </div>
                </div>

                {createdResult ? (
                  <div className="studio-success-box">
                    <h4>Expedition Engineered!</h4>
                    <p>
                      {createdResult.trail_points_count} continuous GPS coordinates snapped with 0 reversals over{" "}
                      {createdResult.total_distance_km} km.
                    </p>
                    <p className="redirect-note">Launching 3D drone cruise...</p>
                  </div>
                ) : null}

                {errorMsg && <div className="studio-error-box">{errorMsg}</div>}
              </div>
            </div>
          </div>
        </div>

        {/* Sticky Bottom Action Bar (Airbnb DLS Checkout Bar - Never Cut Off) */}
        <div className="studio-bottom-bar">
          <div className="bottom-bar-left">
            <span className="summary-pill">
              <strong>{waypoints.length}</strong> Waypoints
            </span>
            <span className="summary-divider">·</span>
            <span className="summary-pill">
              <strong>{durationDays}</strong> Days
            </span>
            <span className="summary-divider">·</span>
            <span className="summary-status">
              <span className="status-indicator-dot" />
              Snapping &amp; Altitude Clamping Ready
            </span>
          </div>

          <div className="bottom-bar-right">
            <button type="button" className="studio-btn-cancel" onClick={onClose} disabled={isSubmitting}>
              Cancel
            </button>
            <button
              type="button"
              className="studio-btn-primary"
              disabled={isSubmitting}
              onClick={handleBuildExpedition}
            >
              {isSubmitting ? (
                <>
                  <span className="spinner-mini" />
                  Engineering 3D Trajectory...
                </>
              ) : (
                <>
                  <span>Build &amp; Launch 3D Expedition</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
