/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin lodges grid. Lists lodges from `/api/admin/lodges` as cards with a
 * gradient placeholder thumb (no photos yet), park chip, capacity meter,
 * nightly rate, and an active/inactive dot. Park filter chips narrow the grid.
 * The "Add Lodge" action and a card click open {@link LodgeEdit}; editing an
 * existing lodge fetches its full detail first (LodgeEdit takes the detail
 * object, not just an id).
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  deleteLodge,
  fetchLodge,
  fetchLodges,
  type LodgeDetail,
  type LodgeItem,
} from "../api";
import { LodgeEdit } from "./LodgeEdit";

function formatRate(usd: number): string {
  return `$${usd.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

// Deterministic gradient per lodge so the placeholder thumbs vary visually
// without any image asset. Picked from the Wanderlust palette.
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

export function LodgeList() {
  const [lodges, setLodges] = useState<LodgeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [parkFilter, setParkFilter] = useState<string>("all");
  // The lodge currently being edited: a fetched detail (edit) or the "new"
  // sentinel (create). `null` would mean "no lodge" which conflicts with the
  // create sentinel, so use a separate boolean for the open/closed state.
  const [editing, setEditing] = useState<{ detail: LodgeDetail | null } | null>(null);
  const [pickingId, setPickingId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setLodges(await fetchLodges(false));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load lodges");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Build the park filter chips from the loaded lodges' parks.
  const parks = useMemo(() => {
    const set = new Set<string>();
    for (const l of lodges) if (l.park) set.add(l.park);
    return Array.from(set).sort();
  }, [lodges]);

  const visible = useMemo(
    () => (parkFilter === "all" ? lodges : lodges.filter((l) => l.park === parkFilter)),
    [lodges, parkFilter],
  );

  async function handleEdit(item: LodgeItem) {
    setPickingId(item.id);
    setError(null);
    try {
      const detail = await fetchLodge(item.id);
      setEditing({ detail });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load lodge");
    } finally {
      setPickingId(null);
    }
  }

  function handleAdd() {
    setCreating(true);
  }

  async function handleDelete(id: string) {
    if (!window.confirm("Deactivate this lodge? It will be hidden from new packages.")) return;
    try {
      await deleteLodge(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate lodge");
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
            {lodges.length} {lodges.length === 1 ? "lodge" : "lodges"}
          </span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-lodge"
        >
          + Add Lodge
        </button>
      </div>

      {parks.length > 0 && (
        <div className="filter-chips" data-component-id="lodge-filter-chips">
          <button
            className={`filter-chip${parkFilter === "all" ? " active" : ""}`}
            onClick={() => setParkFilter("all")}
            data-component-id="chip-park-all"
          >
            All
          </button>
          {parks.map((park) => (
            <button
              key={park}
              className={`filter-chip${parkFilter === park ? " active" : ""}`}
              onClick={() => setParkFilter(park)}
              data-component-id={`chip-park-${park.toLowerCase().replace(/\s+/g, "-")}`}
            >
              {park}
            </button>
          ))}
        </div>
      )}

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading lodges…</div>
      ) : visible.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>No lodges found. Add your first property to start building your network.</p>
        </div>
      ) : (
        <div className="lodge-grid">
          {visible.map((lodge) => (
            <div
              key={lodge.id}
              className={`lodge-card${lodge.is_active ? "" : " inactive"}`}
              data-component-id={`lodge-card-${lodge.id}`}
            >
              <div
                className="lodge-thumb"
                style={
                  lodge.hero_image_url
                    ? {
                        backgroundImage: `url(${lodge.hero_image_url})`,
                        backgroundSize: "cover",
                        backgroundPosition: "center",
                      }
                    : { background: gradientFor(lodge.id) }
                }
              >
                <span className="lodge-park-tag">{lodge.park}</span>
                <button
                  className="lodge-thumb-edit"
                  onClick={() => handleEdit(lodge)}
                  aria-label={`Edit ${lodge.name}`}
                  data-component-id={`lodge-edit-${lodge.id}`}
                >
                  {pickingId === lodge.id ? "…" : "✎"}
                </button>
                {!lodge.hero_image_url && (
                  <div className="lodge-thumb-label">Lodge photo</div>
                )}
              </div>
              <div className="lodge-card-body">
                <h3 className="lodge-card-name">{lodge.name}</h3>
                <div className="lodge-card-loc">{lodge.park}</div>
                <div className="lodge-card-meta">
                  <div className="lodge-meta-block">
                    <div className="lodge-meta-label">Capacity</div>
                    <div className="lodge-meta-val">{lodge.capacity} guests</div>
                    <div
                      className="capacity-bar"
                      aria-label={`capacity ${lodge.capacity}`}
                      title={`${lodge.capacity} guests`}
                    >
                      <div
                        className="capacity-fill"
                        style={{ width: `${Math.min(100, (lodge.capacity / 30) * 100)}%` }}
                      />
                    </div>
                  </div>
                  <div className="lodge-meta-block right">
                    <div className="lodge-meta-label">Nightly</div>
                    <div className="lodge-meta-val rate">
                      {formatRate(lodge.nightly_rate_usd)} <small>/ night</small>
                    </div>
                  </div>
                </div>
                <div className="lodge-card-foot">
                  <button
                    className="link-edit"
                    onClick={() => handleEdit(lodge)}
                    data-component-id={`lodge-edit-link-${lodge.id}`}
                  >
                    ✎ Edit
                  </button>
                  <div className="lodge-card-foot-right">
                    <span
                      className={`status-dot ${lodge.is_active ? "active" : "archived"}`}
                      title={lodge.is_active ? "Active" : "Inactive"}
                    />
                    <button
                      className="icon-btn-danger"
                      onClick={() => handleDelete(lodge.id)}
                      aria-label={`Deactivate ${lodge.name}`}
                      data-component-id={`lodge-delete-${lodge.id}`}
                    >
                      🗑
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {(editing || creating) && (
        <LodgeEdit
          lodge={editing?.detail ?? null}
          onClose={handleClose}
          onSaved={handleSaved}
        />
      )}
    </>
  );
}
