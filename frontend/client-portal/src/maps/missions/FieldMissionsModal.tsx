/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Ten Gamified Safari Field Missions Modal.
 *
 * Lets tourists and rangers select and launch curated field scenarios:
 * Great Migration tracking, bush strip approaches, nocturnal anti-poaching sweeps,
 * dead-reckoning search & rescue, and sunrise balloon drifts.
 */

import { useState } from "react";
import type { ReactElement } from "react";
import type { FieldMission } from "./fieldMissionsCatalog";
import { SAFARI_FIELD_MISSIONS } from "./fieldMissionsCatalog";

type Props = {
  isOpen: boolean;
  onClose: () => void;
  onLaunchMission: (mission: FieldMission) => void;
  currentLat?: number;
  currentLng?: number;
};

export function FieldMissionsModal({
  isOpen,
  onClose,
  onLaunchMission,
  currentLat,
  currentLng,
}: Props): ReactElement | null {
  const currentCaseId =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("case_id") || "a69ca2b5583943ad8591446b23c439bf"
      : "a69ca2b5583943ad8591446b23c439bf";

  const initialRegion = currentCaseId.includes("jinja")
    ? "JINJA"
    : currentCaseId.includes("tz") || (currentLng && currentLng > 33)
    ? "TANZANIA"
    : "UGANDA";

  const [selectedRegion, setSelectedRegion] = useState<string>("ALL");
  const [activeMissionId, setActiveMissionId] = useState<string>(
    SAFARI_FIELD_MISSIONS[0]?.id ?? "",
  );

  if (!isOpen) return null;

  const getMissionCaseId = (m: FieldMission): string => {
    const reg = (m.regionLabel || "").toUpperCase();
    if (reg.includes("RWENZORI")) return "case_rwenzori_margherita_summit";
    if (reg.includes("JINJA") || reg.includes("NILE") || reg.includes("RAFTING")) return "case_jinja_nile_rafting_extreme";
    if (reg.includes("UGANDA") || reg.includes("BWINDI") || reg.includes("ISHASHA") || reg.includes("MBURO") || reg.includes("KAZINGA")) return "a69ca2b5583943ad8591446b23c439bf";
    return "case_tz_migration_2026";
  };

  const filteredMissions = SAFARI_FIELD_MISSIONS.filter((m) => {
    if (selectedRegion === "ALL") return true;
    const cid = getMissionCaseId(m);
    if (selectedRegion === "UGANDA") return cid === "a69ca2b5583943ad8591446b23c439bf";
    if (selectedRegion === "TANZANIA") return cid === "case_tz_migration_2026";
    if (selectedRegion === "JINJA") return cid === "case_jinja_nile_rafting_extreme";
    if (selectedRegion === "RWENZORI") return cid === "case_rwenzori_margherita_summit";
    return true;
  });

  const selectedMission =
    filteredMissions.find((m) => m.id === activeMissionId) ??
    filteredMissions[0] ??
    SAFARI_FIELD_MISSIONS[0];

  const missionCaseId = selectedMission ? getMissionCaseId(selectedMission) : currentCaseId;
  const isCurrentTrip = missionCaseId === currentCaseId;

  const caseTokens: Record<string, string> = {
    "a69ca2b5583943ad8591446b23c439bf": "6bce66a92a85eb25e767a2627e5fe131",
    "case_tz_migration_2026": "7d8f303869a52bdb10c2147e1ad0902c",
    "case_jinja_nile_rafting_extreme": "jinja_rafting_token_2026",
    "case_rwenzori_margherita_summit": "rwenzori_summit_token_2026",
  };

  return (
    <div
      className="field-missions-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Safari Field Operations Missions"
    >
      <div className="field-missions-modal">
        {/* Header */}
        <div className="missions-header">
          <div className="missions-header-title">
            <span className="missions-badge">CURATED EXPEDITIONS</span>
            <h2>Safari Expedition Highlights</h2>
            <p>Select an expedition trail to fly across photorealistic 3D terrain and witness wildlife routes.</p>
          </div>
          <button
            type="button"
            className="missions-close-btn"
            onClick={onClose}
            aria-label="Close expeditions modal"
          >
            ✕
          </button>
        </div>

        {/* Filter bar */}
        <div className="missions-filter-bar">
          {[
            { id: "ALL", label: "ALL DESTINATIONS" },
            { id: "UGANDA", label: "UGANDA GORILLAS" },
            { id: "TANZANIA", label: "TANZANIA SERENGETI" },
            { id: "JINJA", label: "JINJA NILE RAFTING" },
            { id: "RWENZORI", label: "RWENZORI ASCENT" },
          ].map((reg) => (
            <button
              key={reg.id}
              type="button"
              className={`filter-pill ${selectedRegion === reg.id ? "active" : ""}`}
              onClick={() => setSelectedRegion(reg.id)}
            >
              {reg.label}
            </button>
          ))}
        </div>

        {/* Two-column layout: List and Details */}
        <div className="missions-content-layout">
          {/* Expedition List */}
          <div className="missions-scroll-list">
            {filteredMissions.map((mission) => {
              const isSelected = mission.id === activeMissionId;
              const isItemCurrentTrip = getMissionCaseId(mission) === currentCaseId;
              return (
                <button
                  key={mission.id}
                  type="button"
                  className={`mission-item-card ${isSelected ? "selected" : ""}`}
                  onClick={() => setActiveMissionId(mission.id)}
                >
                  <div className="mission-item-number">
                    #{String(mission.number).padStart(2, "0")}
                  </div>
                  <div className="mission-item-info">
                    <h4>{mission.title}</h4>
                    <span className="mission-item-sub">{mission.subtitle}</span>
                    <div className="mission-tags-row">
                      <span className="time-pill">{mission.timeOfDay}</span>
                      <span className="sensor-pill">{mission.durationMinutes} MIN</span>
                      {isItemCurrentTrip && (
                        <span style={{ color: "#4ade80", fontSize: "10px", fontWeight: "700" }}>● Current Route</span>
                      )}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Expedition Details Panel */}
          {selectedMission && (
            <div className="mission-details-panel">
              <div className="mission-detail-top">
                <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "6px" }}>
                  <span className="detail-number">
                    EXPEDITION #{String(selectedMission.number).padStart(2, "0")} · {selectedMission.timeOfDay}
                  </span>
                  {isCurrentTrip ? (
                    <span style={{ fontSize: "10px", fontWeight: "700", color: "#4ade80", background: "rgba(34, 197, 94, 0.15)", border: "1px solid rgba(34, 197, 94, 0.4)", padding: "2px 8px", borderRadius: "999px" }}>
                      ● ACTIVE ON YOUR CURRENT ROUTE
                    </span>
                  ) : (
                    <span style={{ fontSize: "10px", fontWeight: "700", color: "#e0a96d", background: "rgba(224, 169, 109, 0.15)", border: "1px solid rgba(224, 169, 109, 0.4)", padding: "2px 8px", borderRadius: "999px" }}>
                      ◈ SIGNATURE JOURNEY
                    </span>
                  )}
                </div>
                <h3>{selectedMission.title}</h3>
                <span className="detail-sub">{selectedMission.subtitle}</span>
              </div>

              <div className="mission-briefing-box">
                <h5>EXPEDITION OVERVIEW</h5>
                <p>{selectedMission.briefing}</p>
              </div>

              <div className="mission-objectives-box">
                <h5>EXPEDITION HIGHLIGHTS</h5>
                <ul>
                  {selectedMission.objectives.map((obj, idx) => (
                    <li key={idx}>
                      <span className="obj-check">✦</span> {obj}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="mission-telemetry-grid">
                <div className="tel-cell">
                  <span className="tel-lbl">REGION</span>
                  <span className="tel-val">{selectedMission.regionLabel || "EAST AFRICA"}</span>
                </div>
                <div className="tel-cell">
                  <span className="tel-lbl">EST. DURATION</span>
                  <span className="tel-val">{selectedMission.durationMinutes} MIN</span>
                </div>
                <div className="tel-cell">
                  <span className="tel-lbl">BEST TIMING</span>
                  <span className="tel-val">{selectedMission.timeOfDay}</span>
                </div>
                <div className="tel-cell">
                  <span className="tel-lbl">VIEWPOINT</span>
                  <span className="tel-val">{selectedMission.camera.height.toLocaleString()} M</span>
                </div>
              </div>

              <div className="mission-actions-bar" style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <button
                  type="button"
                  className="btn-launch-mission"
                  onClick={() => {
                    onLaunchMission(selectedMission);
                    onClose();
                  }}
                >
                  {isCurrentTrip ? "EXPLORE EXPEDITION TRAIL ON GLOBE" : "PREVIEW 3D EXPEDITION FLYOVER"}
                </button>
                {!isCurrentTrip && (
                  <button
                    type="button"
                    style={{
                      width: "100%",
                      padding: "12px 18px",
                      background: "rgba(212, 163, 115, 0.18)",
                      border: "1px solid #d4a373",
                      borderRadius: "999px",
                      color: "#f7f4ed",
                      fontSize: "13px",
                      fontWeight: "700",
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      gap: "6px",
                      transition: "all 0.2s ease",
                    }}
                    onClick={() => {
                      const t = caseTokens[missionCaseId] || "";
                      window.location.search = `?case_id=${missionCaseId}&t=${t}`;
                    }}
                  >
                    SWITCH TO THIS COMPLETE JOURNEY &amp; TIMELINE
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
