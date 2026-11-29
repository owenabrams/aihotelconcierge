/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * 250 km Proximity Contacts Roster Drawer.
 *
 * Surfaces all active contacts (tourists, vehicles, ranger units, collared wildlife)
 * within 250 km of the current view center. Allows 1-click jump into any contact's
 * 1.8m AGL eye-level "cockpit" view.
 */

import { useMemo, useState } from "react";
import type { ReactElement } from "react";
import type { MapEntity, EntityType } from "../entities/entityModel";
import { ENTITY_TYPE_LABELS } from "../entities/entityModel";
import {
  calculateHaversineDistanceKm,
  calculateBearingDeg,
  getCompassDirection,
  formatDistance,
} from "./spatialDistance";

type Props = {
  entities: MapEntity[];
  centerPosition: { latitude: number; longitude: number } | null;
  activeCockpitEntityId?: string | null;
  onSelectCockpit: (entity: MapEntity) => void;
  onFlyTo: (entity: MapEntity) => void;
  onLogEncounter?: (entity: MapEntity) => void;
};

const MAX_PROXIMITY_KM = 250.0;

export function ContactsDrawer({
  entities,
  centerPosition,
  activeCockpitEntityId,
  onSelectCockpit,
  onFlyTo,
  onLogEncounter,
}: Props): ReactElement {
  const [isOpen, setIsOpen] = useState(false);
  const [typeFilter, setTypeFilter] = useState<EntityType | "all">("all");

  const contactsInRoster = useMemo(() => {
    if (!centerPosition) {
      return entities.map((entity) => ({
        entity,
        distKm: 0,
        bearing: 0,
        cardinal: "N",
      }));
    }

    return entities
      .map((entity) => {
        const distKm = calculateHaversineDistanceKm(
          centerPosition.latitude,
          centerPosition.longitude,
          entity.position.latitude,
          entity.position.longitude,
        );
        const bearing = calculateBearingDeg(
          centerPosition.latitude,
          centerPosition.longitude,
          entity.position.latitude,
          entity.position.longitude,
        );
        return {
          entity,
          distKm,
          bearing,
          cardinal: getCompassDirection(bearing),
        };
      })
      .sort((a, b) => a.distKm - b.distKm);
  }, [entities, centerPosition]);

  const filteredContacts = useMemo(() => {
    if (typeFilter === "all") return contactsInRoster;
    return contactsInRoster.filter((item) => item.entity.type === typeFilter);
  }, [contactsInRoster, typeFilter]);

  return (
    <div className={`contacts-drawer-wrapper ${isOpen ? "is-open" : ""}`}>
      <button
        type="button"
        className="contacts-toggle-btn"
        onClick={() => setIsOpen((prev) => !prev)}
        aria-expanded={isOpen}
        aria-label="Toggle team contacts roster"
      >
        <span className="contacts-radar-dot" aria-hidden="true" />
        <strong>Contacts</strong>
        <span className="contacts-count-badge">{contactsInRoster.length}</span>
        <span className="contacts-radius-hint">Fleet</span>
      </button>

      {isOpen && (
        <aside className="contacts-drawer-panel" aria-label="Team contacts roster">
          <div className="contacts-drawer-header">
            <div>
              <h4>Expedition Team &amp; Fleet Roster</h4>
              <p>Step through active contacts and drop into their 1.8m eye-level view.</p>
            </div>
            <button
              type="button"
              className="contacts-close-btn"
              onClick={() => setIsOpen(false)}
              aria-label="Close roster"
            >
              ✕
            </button>
          </div>

          <div
            className="contacts-stepper-bar"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "8px",
              padding: "8px 12px",
              background: "rgba(192, 138, 45, 0.08)",
              borderRadius: "10px",
              margin: "0 14px 10px",
              border: "1px solid rgba(192, 138, 45, 0.2)",
            }}
          >
            <button
              type="button"
              className="stepper-nav-btn"
              disabled={filteredContacts.length === 0}
              onClick={() => {
                const curIdx = filteredContacts.findIndex((c) => c.entity.id === activeCockpitEntityId);
                const prevIdx = curIdx > 0 ? curIdx - 1 : filteredContacts.length - 1;
                const prev = filteredContacts[prevIdx];
                if (prev) onSelectCockpit(prev.entity);
              }}
              style={{
                border: "1px solid rgba(0,0,0,0.15)",
                background: "#fff",
                borderRadius: "6px",
                padding: "4px 9px",
                fontSize: "11px",
                fontWeight: 600,
                cursor: "pointer",
              }}
              title="Step to previous contact"
            >
              ❮ Prev
            </button>
            <div
              className="stepper-indicator"
              style={{ fontSize: "11px", color: "var(--ink, #1c1917)", textAlign: "center", flex: 1 }}
            >
              {activeCockpitEntityId ? (
                <span>
                  Eye-Level:{" "}
                  <strong>
                    {filteredContacts.find((c) => c.entity.id === activeCockpitEntityId)?.entity.context.label || "Active"}
                  </strong>
                </span>
              ) : (
                <span style={{ color: "#78716c" }}>Click Next to step through views</span>
              )}
            </div>
            <button
              type="button"
              className="stepper-nav-btn"
              disabled={filteredContacts.length === 0}
              onClick={() => {
                const curIdx = filteredContacts.findIndex((c) => c.entity.id === activeCockpitEntityId);
                const nextIdx = curIdx >= 0 && curIdx < filteredContacts.length - 1 ? curIdx + 1 : 0;
                const next = filteredContacts[nextIdx];
                if (next) onSelectCockpit(next.entity);
              }}
              style={{
                border: "1px solid rgba(0,0,0,0.15)",
                background: "var(--brand-terracotta, #b45309)",
                color: "#fff",
                borderRadius: "6px",
                padding: "4px 9px",
                fontSize: "11px",
                fontWeight: 600,
                cursor: "pointer",
              }}
              title="Step to next contact"
            >
              Next ❯
            </button>
          </div>

          <div className="contacts-filter-bar">
            <button
              type="button"
              className={`filter-pill ${typeFilter === "all" ? "active" : ""}`}
              onClick={() => setTypeFilter("all")}
            >
              All ({contactsInRoster.length})
            </button>
            <button
              type="button"
              className={`filter-pill ${typeFilter === "safari_vehicle" ? "active" : ""}`}
              onClick={() => setTypeFilter("safari_vehicle")}
            >
              Vehicles
            </button>
            <button
              type="button"
              className={`filter-pill ${typeFilter === "person" ? "active" : ""}`}
              onClick={() => setTypeFilter("person")}
            >
              On Foot
            </button>
            <button
              type="button"
              className={`filter-pill ${typeFilter === "balloon" ? "active" : ""}`}
              onClick={() => setTypeFilter("balloon")}
            >
              Balloons
            </button>
          </div>

          <div className="contacts-list">
            {filteredContacts.length === 0 ? (
              <p className="contacts-empty-hint">No contacts currently within 250 km.</p>
            ) : (
              filteredContacts.map(({ entity, distKm, bearing, cardinal }) => {
                const isCockpitActive = activeCockpitEntityId === entity.id;
                const label = entity.context.label || ENTITY_TYPE_LABELS[entity.type] || entity.id;

                return (
                  <div
                    key={entity.id}
                    className={`contact-card ${isCockpitActive ? "is-cockpit-active" : ""}`}
                  >
                    <div className="contact-card-info">
                      <div className="contact-card-title">
                        <strong>{label}</strong>
                        <span className="contact-type-tag">{entity.type.replace("_", " ")}</span>
                      </div>
                      <div className="contact-telemetry">
                        <span className="contact-dist">{formatDistance(distKm)}</span>
                        <span className="contact-bearing">
                          {Math.round(bearing)}° {cardinal}
                        </span>
                        {entity.headingDeg != null && (
                          <span className="contact-heading">Hdg: {Math.round(entity.headingDeg)}°</span>
                        )}
                      </div>
                    </div>

                    <div className="contact-actions">
                      <button
                        type="button"
                        className="btn-track"
                        onClick={() => onFlyTo(entity)}
                        title="Fly camera to 850m overhead bird's-eye orbit above this contact"
                      >
                        Orbit
                      </button>
                      <button
                        type="button"
                        className={`btn-cockpit ${isCockpitActive ? "active" : ""}`}
                        onClick={() => onSelectCockpit(entity)}
                        title="Drop camera to 1.8m human eye-level standing perspective at this contact"
                      >
                        {isCockpitActive ? "Exit Ground" : "Ground (1.8m)"}
                      </button>
                      {onLogEncounter &&
                        (entity.context.canMeetHere ||
                          (entity.type === "person" && entity.visibility !== "self")) && (
                          <button
                            type="button"
                            className="btn-track"
                            style={{ background: "#4f46e5", color: "#fff", borderColor: "#4f46e5" }}
                            onClick={() => onLogEncounter(entity)}
                            title="Record a mutual-consent 'We Met Here' moment in your journal"
                          >
                            We Met Here
                          </button>
                        )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
