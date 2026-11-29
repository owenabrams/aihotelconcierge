/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin points-of-interest grid. Lists POIs from `/api/admin/points-of-interest`
 * as cards with a gradient placeholder thumb (mirrors {@link LodgeList}), a
 * category badge, park chip, and — for dated events — a start/end date range
 * badge (permanent POIs with no `starts_at`/`ends_at` show no date badge).
 * Category + park filter chips narrow the grid. The "Add Point of Interest"
 * action and a card click open {@link PointOfInterestEdit}; editing an
 * existing POI fetches its full detail first.
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  deletePointOfInterest,
  fetchPointOfInterest,
  fetchPointsOfInterest,
  type PointOfInterestDetail,
  type PointOfInterestItem,
} from "../api";
import { PointOfInterestEdit } from "./PointOfInterestEdit";

// Deterministic gradient per POI so the placeholder thumbs vary visually
// without any image asset. Picked from the Wanderlust palette (same set as
// LodgeList's GRADIENTS, kept local since the two lists tune independently).
const GRADIENTS = [
  "linear-gradient(135deg,#3a1a47,#1A1A2E)",
  "linear-gradient(135deg,#4A235A,#6b3a52)",
  "linear-gradient(135deg,#C2653D,#4A235A)",
  "linear-gradient(135deg,#2a3a5a,#1A1A2E)",
  "linear-gradient(135deg,#5a2a3a,#4A235A)",
  "linear-gradient(135deg,#6b4a2a,#C2653D)",
];

function gradientFor(id: string): string {
  let sum = 0;
  for (let i = 0; i < id.length; i++) sum += id.charCodeAt(i);
  return GRADIENTS[sum % GRADIENTS.length];
}

function formatCategory(category: string): string {
  return category
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function dateRangeLabel(item: PointOfInterestItem): string | null {
  if (!item.starts_at && !item.ends_at) return null;
  if (item.starts_at && item.ends_at) {
    return `${formatDate(item.starts_at)} – ${formatDate(item.ends_at)}`;
  }
  if (item.starts_at) return `From ${formatDate(item.starts_at)}`;
  return `Until ${formatDate(item.ends_at as string)}`;
}

export function PointOfInterestList() {
  const [pois, setPois] = useState<PointOfInterestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [parkFilter, setParkFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  // The POI currently being edited: a fetched detail (edit) or the "new"
  // sentinel (create), mirroring LodgeList's `editing`/`creating` split.
  const [editing, setEditing] = useState<{ detail: PointOfInterestDetail | null } | null>(null);
  const [pickingId, setPickingId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setPois(await fetchPointsOfInterest(false));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load points of interest");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const parks = useMemo(() => {
    const set = new Set<string>();
    for (const p of pois) if (p.park) set.add(p.park);
    return Array.from(set).sort();
  }, [pois]);

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const p of pois) if (p.category) set.add(p.category);
    return Array.from(set).sort();
  }, [pois]);

  const visible = useMemo(
    () =>
      pois.filter(
        (p) =>
          (parkFilter === "all" || p.park === parkFilter) &&
          (categoryFilter === "all" || p.category === categoryFilter),
      ),
    [pois, parkFilter, categoryFilter],
  );

  async function handleEdit(item: PointOfInterestItem) {
    setPickingId(item.id);
    setError(null);
    try {
      const detail = await fetchPointOfInterest(item.id);
      setEditing({ detail });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load point of interest");
    } finally {
      setPickingId(null);
    }
  }

  function handleAdd() {
    setCreating(true);
  }

  async function handleDelete(id: string) {
    if (
      !window.confirm(
        "Deactivate this point of interest? It will be hidden from the client map.",
      )
    )
      return;
    try {
      await deletePointOfInterest(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate point of interest");
    }
  }

  function handleClose() {
    setEditing(null);
    setCreating(false);
  }

  function handleSaved() {
    handleClose();
    load();
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {pois.length} {pois.length === 1 ? "point of interest" : "points of interest"}
          </span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-poi"
        >
          + Add Point of Interest
        </button>
      </div>

      {(parks.length > 0 || categories.length > 0) && (
        <div className="filter-chips" data-component-id="poi-filter-chips">
          <button
            className={`filter-chip${parkFilter === "all" ? " active" : ""}`}
            onClick={() => setParkFilter("all")}
            data-component-id="chip-poi-park-all"
          >
            All parks
          </button>
          {parks.map((park) => (
            <button
              key={park}
              className={`filter-chip${parkFilter === park ? " active" : ""}`}
              onClick={() => setParkFilter(park)}
              data-component-id={`chip-poi-park-${park.toLowerCase().replace(/\s+/g, "-")}`}
            >
              {park}
            </button>
          ))}
        </div>
      )}

      {categories.length > 0 && (
        <div className="filter-chips" data-component-id="poi-category-chips">
          <button
            className={`filter-chip${categoryFilter === "all" ? " active" : ""}`}
            onClick={() => setCategoryFilter("all")}
            data-component-id="chip-poi-category-all"
          >
            All categories
          </button>
          {categories.map((category) => (
            <button
              key={category}
              className={`filter-chip${categoryFilter === category ? " active" : ""}`}
              onClick={() => setCategoryFilter(category)}
              data-component-id={`chip-poi-category-${category.toLowerCase().replace(/\s+/g, "-")}`}
            >
              {formatCategory(category)}
            </button>
          ))}
        </div>
      )}

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading points of interest…</div>
      ) : visible.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>
            No points of interest found. Add a landmark, ranger post, or dated event to show
            travellers on the trip map.
          </p>
        </div>
      ) : (
        <div className="lodge-grid" data-component-id="poi-grid">
          {visible.map((poi) => {
            const range = dateRangeLabel(poi);
            return (
              <div
                key={poi.id}
                className={`lodge-card${poi.is_active ? "" : " inactive"}`}
                data-component-id={`poi-card-${poi.id}`}
              >
                <div
                  className="lodge-thumb"
                  style={
                    poi.hero_image_url
                      ? {
                          backgroundImage: `url(${poi.hero_image_url})`,
                          backgroundSize: "cover",
                          backgroundPosition: "center",
                        }
                      : { background: gradientFor(poi.id) }
                  }
                >
                  <span className="lodge-park-tag">{poi.park}</span>
                  <button
                    className="lodge-thumb-edit"
                    onClick={() => handleEdit(poi)}
                    aria-label={`Edit ${poi.name}`}
                    data-component-id={`poi-edit-${poi.id}`}
                  >
                    {pickingId === poi.id ? "…" : "✎"}
                  </button>
                  <div className="lodge-thumb-label">{formatCategory(poi.category)}</div>
                </div>
                <div className="lodge-card-body">
                  <h3 className="lodge-card-name">{poi.name}</h3>
                  <div className="lodge-card-loc">{poi.park}</div>
                  <div className="lodge-card-meta">
                    <div className="lodge-meta-block">
                      <div className="lodge-meta-label">Category</div>
                      <div className="lodge-meta-val">{formatCategory(poi.category)}</div>
                    </div>
                    <div className="lodge-meta-block right">
                      <div className="lodge-meta-label">
                        {range ? "Dated event" : "Availability"}
                      </div>
                      <div className="lodge-meta-val">{range ?? "Permanent"}</div>
                    </div>
                  </div>
                  <div className="lodge-card-foot">
                    <button
                      className="link-edit"
                      onClick={() => handleEdit(poi)}
                      data-component-id={`poi-edit-link-${poi.id}`}
                    >
                      ✎ Edit
                    </button>
                    <div className="lodge-card-foot-right">
                      <span
                        className={`status-dot ${poi.is_active ? "active" : "archived"}`}
                        title={poi.is_active ? "Active" : "Inactive"}
                      />
                      <button
                        className="icon-btn-danger"
                        onClick={() => handleDelete(poi.id)}
                        aria-label={`Deactivate ${poi.name}`}
                        data-component-id={`poi-delete-${poi.id}`}
                      >
                        🗑
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {(editing || creating) && (
        <PointOfInterestEdit
          poi={editing?.detail ?? null}
          onClose={handleClose}
          onSaved={handleSaved}
        />
      )}
    </>
  );
}
