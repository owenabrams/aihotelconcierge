/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Super-admin outfitter (company) roster. Lists every outfitter on the
 * platform from `/api/admin/companies` as cards with a gradient placeholder
 * thumb (mirrors {@link LodgeList}/{@link PointOfInterestList}), the brand
 * colour swatch, support email, and an active/inactive status dot. The "Add
 * Outfitter" action and a card click open {@link OutfitterEdit}.
 *
 * This screen is only reachable by a super-admin (`Sidebar` hides the nav
 * item otherwise, and the backend 403s the underlying routes for anyone
 * else), so there is no company-scoping here — it always shows every
 * outfitter regardless of the sidebar's company-scope selector.
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import { fetchAllCompanies, type AdminCompany } from "../api";
import { OutfitterEdit } from "./OutfitterEdit";

// Deterministic gradient per outfitter so placeholder thumbs vary visually
// without a logo. Same palette family as LodgeList/PointOfInterestList.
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

export function OutfitterList() {
  const [companies, setCompanies] = useState<AdminCompany[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive">("all");
  const [editing, setEditing] = useState<AdminCompany | null>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCompanies(await fetchAllCompanies(false));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load outfitters");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const visible = useMemo(
    () =>
      companies.filter(
        (c) =>
          statusFilter === "all" ||
          (statusFilter === "active" ? c.is_active : !c.is_active),
      ),
    [companies, statusFilter],
  );

  function handleAdd() {
    setCreating(true);
  }

  function handleEdit(company: AdminCompany) {
    setEditing(company);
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
            {companies.length} {companies.length === 1 ? "outfitter" : "outfitters"}
          </span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-outfitter"
        >
          + Add Outfitter
        </button>
      </div>

      <div className="filter-chips" data-component-id="outfitter-status-chips">
        <button
          className={`filter-chip${statusFilter === "all" ? " active" : ""}`}
          onClick={() => setStatusFilter("all")}
          data-component-id="chip-outfitter-status-all"
        >
          All
        </button>
        <button
          className={`filter-chip${statusFilter === "active" ? " active" : ""}`}
          onClick={() => setStatusFilter("active")}
          data-component-id="chip-outfitter-status-active"
        >
          Active
        </button>
        <button
          className={`filter-chip${statusFilter === "inactive" ? " active" : ""}`}
          onClick={() => setStatusFilter("inactive")}
          data-component-id="chip-outfitter-status-inactive"
        >
          Inactive
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading outfitters…</div>
      ) : visible.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>No outfitters found. Add one to onboard a new safari operator.</p>
        </div>
      ) : (
        <div className="lodge-grid" data-component-id="outfitter-grid">
          {visible.map((company) => (
            <div
              key={company.id}
              className={`lodge-card${company.is_active ? "" : " inactive"}`}
              data-component-id={`outfitter-card-${company.id}`}
            >
              <div
                className="lodge-thumb"
                style={
                  company.logo_url
                    ? {
                        backgroundImage: `url(${company.logo_url})`,
                        backgroundSize: "contain",
                        backgroundPosition: "center",
                        backgroundColor: company.brand_color || "#1A1A2E",
                        backgroundRepeat: "no-repeat",
                      }
                    : { background: company.brand_color || gradientFor(company.id) }
                }
              >
                <span className="lodge-park-tag">{company.slug}</span>
                <button
                  className="lodge-thumb-edit"
                  onClick={() => handleEdit(company)}
                  aria-label={`Edit ${company.name}`}
                  data-component-id={`outfitter-edit-${company.id}`}
                >
                  ✎
                </button>
                {!company.logo_url && (
                  <div className="lodge-thumb-label">
                    {(company.name[0] || "?").toUpperCase()}
                  </div>
                )}
              </div>
              <div className="lodge-card-body">
                <h3 className="lodge-card-name">{company.name}</h3>
                <div className="lodge-card-loc">{company.support_email || "No support email"}</div>
                <div className="lodge-card-meta">
                  <div className="lodge-meta-block">
                    <div className="lodge-meta-label">Brand colour</div>
                    <div className="lodge-meta-val">{company.brand_color || "Default"}</div>
                  </div>
                  <div className="lodge-meta-block right">
                    <div className="lodge-meta-label">Video calls</div>
                    <div className="lodge-meta-val">
                      {company.jitsi_enabled ? "Enabled" : "Disabled"}
                    </div>
                  </div>
                </div>
                <div className="lodge-card-foot">
                  <button
                    className="link-edit"
                    onClick={() => handleEdit(company)}
                    data-component-id={`outfitter-edit-link-${company.id}`}
                  >
                    ✎ Edit
                  </button>
                  <div className="lodge-card-foot-right">
                    <span
                      className={`status-dot ${company.is_active ? "active" : "archived"}`}
                      title={company.is_active ? "Active" : "Inactive"}
                    />
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {(editing || creating) && (
        <OutfitterEdit company={editing} onClose={handleClose} onSaved={handleSaved} />
      )}
    </>
  );
}
