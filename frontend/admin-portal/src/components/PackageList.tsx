/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin packages catalogue grid. Lists every package (active + archived) from
 * `/api/admin/packages` as responsive cards — name, tier badge, duration +
 * parks, price, lodge count, and an active/archived status dot. The "Add
 * Package" action and a card click both open the {@link PackageEdit} modal
 * (create vs. edit is just `packageId === null`). Archive/delete are wired to
 * the soft-delete route so the grid refreshes from `onSaved`/reload.
 */

import { useCallback, useEffect, useState } from "react";

import { deletePackage, fetchPackages, type PackageItem } from "../api";
import { PackageEdit } from "./PackageEdit";

/** Map a tier string to its chip class: gold for luxury, terracotta for
 *  mid-range, purple for budget. Falls back to mid-range styling. */
function tierClass(tier: string): string {
  const t = tier.toLowerCase();
  if (t.includes("lux")) return "tier-luxury";
  if (t.includes("budget") || t.includes("value") || t.includes("econ")) return "tier-budget";
  return "tier-mid";
}

// Deterministic gradient per package so the placeholder thumbs vary
// visually when no hero photo has been uploaded yet. Mirrors LodgeList's
// GRADIENTS/gradientFor pattern so the "gradient by default, real photo once
// uploaded" treatment is consistent across every catalogue entity.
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

function formatPrice(usd: number): string {
  return `$${usd.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export function PackageList() {
  const [packages, setPackages] = useState<PackageItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // undefined = editor closed; null = create; string = edit existing package.
  const [editingId, setEditingId] = useState<string | null | undefined>(undefined);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // active_only=false so archived packages still render (with their dot).
      setPackages(await fetchPackages(false));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load packages");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function handleAdd() {
    setEditingId(null);
  }

  function handleEdit(id: string) {
    setEditingId(id);
  }

  async function handleDelete(id: string) {
    if (!window.confirm("Archive this package? It will be hidden from new sales.")) return;
    try {
      await deletePackage(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to archive package");
    }
  }

  function handleCloseEdit() {
    setEditingId(undefined);
  }

  function handleSaved() {
    setEditingId(undefined);
    load();
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {packages.length} {packages.length === 1 ? "package" : "packages"}
          </span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-package"
        >
          + Add Package
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading packages…</div>
      ) : packages.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>No packages yet. Create your first safari package to start your catalogue.</p>
        </div>
      ) : (
        <div className="admin-card-grid">
          {packages.map((pkg) => (
            <div
              key={pkg.id}
              className={`admin-card${pkg.is_active ? "" : " archived"}`}
              onClick={() => handleEdit(pkg.id)}
              data-component-id={`pkg-card-${pkg.id}`}
            >
              <div
                className="admin-card-thumb"
                style={
                  pkg.hero_image_url
                    ? {
                        backgroundImage: `url(${pkg.hero_image_url})`,
                        backgroundSize: "cover",
                        backgroundPosition: "center",
                      }
                    : { background: gradientFor(pkg.id) }
                }
              />
              <div className="admin-card-header">
                <h3 className="admin-card-title">{pkg.name}</h3>
                <span className={`tier-chip ${tierClass(pkg.tier)}`}>{pkg.tier}</span>
              </div>
              <div className="admin-card-body">
                <div className="admin-card-meta">
                  <span>
                    <strong>{pkg.duration_days}</strong> days
                  </span>
                  {pkg.parks.length > 0 && (
                    <span className="admin-card-parks">{pkg.parks.join(" · ")}</span>
                  )}
                  {pkg.country && (
                    <span className="admin-card-parks">{pkg.country}</span>
                  )}
                </div>
              </div>
              <div className="admin-card-footer">
                <span className="admin-card-price">
                  {formatPrice(pkg.price_usd)} <small>/ person</small>
                </span>
                <div className="admin-card-footer-right">
                  <span className="admin-card-chip">{pkg.lodges_count} lodges</span>
                  <span className={`itinerary-status ${pkg.itinerary_status}`}>
                    {pkg.itinerary_status === "needs_review" ? "Needs review" : pkg.itinerary_status}
                  </span>
                  <span
                    className={`status-dot ${pkg.is_active ? "active" : "archived"}`}
                    title={pkg.is_active ? "Active" : "Archived"}
                  />
                  <button
                    className="icon-btn-danger"
                    onClick={(e) => {
                      e.stopPropagation();
                      handleDelete(pkg.id);
                    }}
                    aria-label={`Archive ${pkg.name}`}
                    data-component-id={`pkg-delete-${pkg.id}`}
                  >
                    🗑
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {editingId !== undefined && (
        <PackageEdit
          packageId={editingId}
          onClose={handleCloseEdit}
          onSaved={handleSaved}
        />
      )}
    </>
  );
}
