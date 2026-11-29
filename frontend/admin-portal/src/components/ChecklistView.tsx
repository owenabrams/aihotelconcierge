/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin checklist definitions view. Renders the six baseline pre-departure
 * items (always present in the guest checklist, shown read-only with a gold
 * "Baseline" badge) plus the company's DB-backed custom definitions as a
 * reorderable list — each with a required toggle, applies-to-package chips,
 * move up/down, edit and delete. The "How definitions work" side panel
 * explains the baseline -> DB override -> package extras merge. Add/edit use
 * an inline form with a multi-select package chip picker built from
 * `/api/admin/packages`. Reorder is simple move-up/move-down (no drag lib).
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  createChecklistDef,
  deleteChecklistDef,
  fetchChecklistDefinitions,
  fetchPackages,
  updateChecklistDef,
  type ChecklistDef,
  type PackageItem,
} from "../api";

/** The six baseline (key, label) pairs mirrored from
 *  `app.checklist.DEFAULT_CHECKLIST_ITEMS`. They are always present in the
 *  guest checklist; a DB definition whose `key` matches one of these
 *  overrides its label/required. Shown read-only with a Baseline badge. */
const BASELINE_ITEMS: { key: string; label: string }[] = [
  { key: "visa", label: "Confirm visa / entry requirements for your destination" },
  { key: "vaccinations", label: "Confirm required vaccinations and any health prep" },
  { key: "travel_insurance", label: "Purchase travel insurance covering your trip dates" },
  { key: "flight_details", label: "Share your international flight details with us" },
  { key: "packing", label: "Review the packing list for your safari" },
  { key: "emergency_contact", label: "Provide an emergency contact for your trip" },
];

interface DefForm {
  key: string;
  label: string;
  required: boolean;
  appliesTo: string[]; // selected package ids; empty = all packages
}

function emptyDefForm(): DefForm {
  return { key: "", label: "", required: true, appliesTo: [] };
}

function defToForm(def: ChecklistDef): DefForm {
  return {
    key: def.key ?? "",
    label: def.label ?? "",
    required: def.required ?? true,
    appliesTo: def.applies_to_package_ids ?? [],
  };
}

export function ChecklistView() {
  const [definitions, setDefinitions] = useState<ChecklistDef[]>([]);
  const [packages, setPackages] = useState<PackageItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // undefined = editor closed; null = creating; string = editing that def.
  const [editingId, setEditingId] = useState<string | null | undefined>(undefined);
  const [form, setForm] = useState<DefForm>(emptyDefForm);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [defs, pkgs] = await Promise.all([
        fetchChecklistDefinitions(),
        fetchPackages(false),
      ]);
      setDefinitions(defs);
      setPackages(pkgs);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load checklist definitions",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const requiredCount = useMemo(
    () => definitions.filter((d) => d.required).length,
    [definitions],
  );

  const packageName = useCallback(
    (id: string) => packages.find((p) => p.id === id)?.name ?? "Unknown package",
    [packages],
  );

  function handleAdd() {
    setForm(emptyDefForm());
    setEditingId(null);
  }

  function handleEdit(def: ChecklistDef) {
    setForm(defToForm(def));
    setEditingId(def.id);
  }

  function handleCancel() {
    setEditingId(undefined);
  }

  function togglePackage(id: string) {
    setForm((f) => ({
      ...f,
      appliesTo: f.appliesTo.includes(id)
        ? f.appliesTo.filter((x) => x !== id)
        : [...f.appliesTo, id],
    }));
  }

  async function handleSave() {
    if (editingId === undefined) return; // editor closed — nothing to save
    if (!form.key.trim() || !form.label.trim()) {
      setError("Key and label are required.");
      return;
    }
    setSaving(true);
    setError(null);
    // Empty selection -> null (applies to all packages), per the merge logic.
    const appliesTo = form.appliesTo.length > 0 ? form.appliesTo : null;
    const body: Record<string, unknown> = {
      key: form.key.trim(),
      label: form.label.trim(),
      required: form.required,
      applies_to_package_ids: appliesTo,
    };
    try {
      if (editingId === null) {
        // New item goes to the end of the list.
        body.sort_order = definitions.length;
        await createChecklistDef(body);
      } else {
        await updateChecklistDef(editingId, body);
      }
      setEditingId(undefined);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save checklist item");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleRequired(def: ChecklistDef) {
    setError(null);
    try {
      await updateChecklistDef(def.id, { required: !def.required });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update item");
    }
  }

  async function handleDelete(id: string) {
    if (
      !window.confirm(
        "Delete this checklist item? It will be removed from every active package immediately.",
      )
    )
      return;
    try {
      await deleteChecklistDef(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete item");
    }
  }

  async function handleMove(index: number, dir: -1 | 1) {
    const target = index + dir;
    if (target < 0 || target >= definitions.length) return;
    const a = definitions[index];
    const b = definitions[target];
    setError(null);
    try {
      // Swap the two items' sort_order values, then reload to re-sort.
      await Promise.all([
        updateChecklistDef(a.id, { sort_order: b.sort_order }),
        updateChecklistDef(b.id, { sort_order: a.sort_order }),
      ]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reorder items");
    }
  }

  function renderApplies(def: ChecklistDef) {
    const ids = def.applies_to_package_ids;
    if (!ids || ids.length === 0) {
      return (
        <div className="checklist-applies">
          <span className="checklist-applies-label">Applies to</span>
          <span className="applies-chip all">All packages</span>
        </div>
      );
    }
    return (
      <div className="checklist-applies">
        <span className="checklist-applies-label">Applies to</span>
        {ids.map((id) => (
          <span key={id} className="applies-chip">
            {packageName(id)}
          </span>
        ))}
      </div>
    );
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {BASELINE_ITEMS.length + definitions.length} items
          </span>
          <span className="section-count">{requiredCount} required</span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-checklist-item"
        >
          + Add Item
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading checklist definitions…</div>
      ) : (
        <div className="checklist-layout">
          <div>
            <div className="checklist-list-hint">
              Use the arrows to reorder — items run top to bottom in the guest checklist.
            </div>
            <div className="checklist-list" data-component-id="checklist-list">
              {BASELINE_ITEMS.map((item) => (
                <div
                  key={item.key}
                  className="checklist-item baseline"
                  data-component-id={`chk-baseline-${item.key}`}
                >
                  <div className="checklist-grip" aria-hidden="true">
                    <span className="checklist-order">—</span>
                  </div>
                  <div className="checklist-body">
                    <div className="checklist-head">
                      <div>
                        <div className="checklist-title">{item.label}</div>
                        <div className="checklist-key">key: {item.key}</div>
                      </div>
                      <div className="checklist-actions">
                        <span className="baseline-badge">Baseline</span>
                      </div>
                    </div>
                    <div className="checklist-applies">
                      <span className="checklist-applies-label">Applies to</span>
                      <span className="applies-chip all">All packages</span>
                    </div>
                  </div>
                </div>
              ))}

              {definitions.length === 0 && (
                <div className="admin-empty wanderlust-card">
                  <p>
                    No custom definitions yet. Baseline items above are always shown to guests;
                    add a custom item to extend or override the checklist.
                  </p>
                </div>
              )}

              {definitions.map((def, index) =>
                editingId === def.id ? (
                  <DefEditor
                    key={def.id}
                    form={form}
                    packages={packages}
                    saving={saving}
                    isNew={false}
                    onCancel={handleCancel}
                    onSave={handleSave}
                    onTogglePackage={togglePackage}
                    onKey={(v) => setForm((f) => ({ ...f, key: v }))}
                    onLabel={(v) => setForm((f) => ({ ...f, label: v }))}
                    onRequired={(v) => setForm((f) => ({ ...f, required: v }))}
                  />
                ) : (
                  <div
                    key={def.id}
                    className="checklist-item"
                    data-component-id={`chk-def-${def.id}`}
                  >
                    <div className="checklist-grip">
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, -1)}
                        disabled={index === 0}
                        aria-label="Move up"
                        data-component-id={`chk-up-${def.id}`}
                      >
                        ▲
                      </button>
                      <span className="checklist-order">{index + 1}</span>
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, 1)}
                        disabled={index === definitions.length - 1}
                        aria-label="Move down"
                        data-component-id={`chk-down-${def.id}`}
                      >
                        ▼
                      </button>
                    </div>
                    <div className="checklist-body">
                      <div className="checklist-head">
                        <div>
                          <div className="checklist-title">{def.label}</div>
                          <div className="checklist-key">key: {def.key}</div>
                        </div>
                        <div className="checklist-actions">
                          <div className="req-toggle">
                            <span className={`req-toggle-label${def.required ? " on" : ""}`}>
                              {def.required ? "Required" : "Optional"}
                            </span>
                            <button
                              className={`toggle-switch${def.required ? " on" : ""}`}
                              onClick={() => handleToggleRequired(def)}
                              aria-pressed={def.required}
                              aria-label="Toggle required"
                              data-component-id={`chk-required-${def.id}`}
                            />
                          </div>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleEdit(def)}
                            aria-label="Edit item"
                            data-component-id={`chk-edit-${def.id}`}
                          >
                            ✎
                          </button>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleDelete(def.id)}
                            aria-label="Delete item"
                            data-component-id={`chk-delete-${def.id}`}
                          >
                            🗑
                          </button>
                        </div>
                      </div>
                      {renderApplies(def)}
                    </div>
                  </div>
                ),
              )}

              {editingId === null && (
                <DefEditor
                  form={form}
                  packages={packages}
                  saving={saving}
                  isNew
                  onCancel={handleCancel}
                  onSave={handleSave}
                  onTogglePackage={togglePackage}
                  onKey={(v) => setForm((f) => ({ ...f, key: v }))}
                  onLabel={(v) => setForm((f) => ({ ...f, label: v }))}
                  onRequired={(v) => setForm((f) => ({ ...f, required: v }))}
                />
              )}
            </div>
          </div>

          <aside className="checklist-legend" aria-label="How definitions work">
            <div className="info-panel">
              <h3>How definitions work</h3>
              <p className="info-panel-sub">These rules shape the guest pre-departure view.</p>
              <ul>
                <li>
                  <span className="li-ic">✓</span>
                  <div>
                    <b>Required</b>{" "}
                    <span>blocks the readiness meter — a guest cannot start their trip with it outstanding.</span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">▣</span>
                  <div>
                    <b>Applies to</b>{" "}
                    <span>chooses which packages surface the item. “All packages” covers everything you sell.</span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">↕</span>
                  <div>
                    <b>Reorder</b>{" "}
                    <span>sets priority — the top item appears first in the guest checklist.</span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">★</span>
                  <div>
                    <b>Baseline</b>{" "}
                    <span>items are always present. A custom item with the same key overrides its label and required flag; a new key is appended.</span>
                  </div>
                </li>
              </ul>
            </div>
            <div className="info-panel">
              <div className="mini-stat">
                <span className="k">Items shown to guests</span>
                <span className="v">{BASELINE_ITEMS.length + definitions.length}</span>
              </div>
              <div className="tribal-mini" />
              <div className="mini-stat">
                <span className="k">Blocking readiness</span>
                <span className="v">{requiredCount}</span>
              </div>
            </div>
          </aside>
        </div>
      )}
    </>
  );
}

/** Inline editor for a single checklist definition (create or edit). Rendered
 *  in place of the item row, or at the end of the list for a new item. */
interface DefEditorProps {
  form: DefForm;
  packages: PackageItem[];
  saving: boolean;
  isNew?: boolean;
  onCancel: () => void;
  onSave: () => void;
  onTogglePackage: (id: string) => void;
  onKey: (v: string) => void;
  onLabel: (v: string) => void;
  onRequired: (v: boolean) => void;
}

function DefEditor({
  form,
  packages,
  saving,
  isNew,
  onCancel,
  onSave,
  onTogglePackage,
  onKey,
  onLabel,
  onRequired,
}: DefEditorProps) {
  return (
    <div className="checklist-item editing" data-component-id="chk-editor">
      <div className="checklist-grip" aria-hidden="true">
        <span className="checklist-order">{isNew ? "+" : "✎"}</span>
      </div>
      <div className="checklist-body">
        <div className="checklist-head" style={{ marginBottom: 13 }}>
          <span className="checklist-edit-tag">
            {isNew ? "Adding item" : "Editing item"}
          </span>
          <div className="req-toggle">
            <span className={`req-toggle-label${form.required ? " on" : ""}`}>
              {form.required ? "Required" : "Optional"}
            </span>
            <button
              className={`toggle-switch${form.required ? " on" : ""}`}
              onClick={() => onRequired(!form.required)}
              aria-pressed={form.required}
              aria-label="Toggle required"
              data-component-id="chk-editor-required"
            />
          </div>
        </div>

        <div className="checklist-field">
          <label htmlFor="chk-key">Key</label>
          <input
            id="chk-key"
            className="admin-form-input"
            type="text"
            value={form.key}
            onChange={(e) => onKey(e.target.value)}
            placeholder="e.g. gorilla_permit"
            disabled={!isNew}
          />
        </div>
        <div className="checklist-field">
          <label htmlFor="chk-label">Item label</label>
          <input
            id="chk-label"
            className="admin-form-input"
            type="text"
            value={form.label}
            onChange={(e) => onLabel(e.target.value)}
            placeholder="e.g. Confirm gorilla permit is issued"
          />
        </div>
        <div className="checklist-field">
          <label>Applies to packages</label>
          {packages.length === 0 ? (
            <p className="checklist-field-empty">No packages available — leave empty for all packages.</p>
          ) : (
            <div className="pick-row" data-component-id="chk-pkg-picker">
              {packages.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className={`pick-chip${form.appliesTo.includes(p.id) ? " sel" : ""}`}
                  onClick={() => onTogglePackage(p.id)}
                  data-component-id={`chk-pkg-${p.id}`}
                >
                  {form.appliesTo.includes(p.id) ? "✓ " : ""}
                  {p.name}
                </button>
              ))}
            </div>
          )}
          <p className="checklist-field-note">
            Leave all unselected to apply to every package.
          </p>
        </div>

        <div className="checklist-edit-actions">
          <button
            className="admin-btn-ghost"
            onClick={onCancel}
            disabled={saving}
            data-component-id="btn-chk-cancel"
          >
            Cancel
          </button>
          <button
            className="admin-btn-primary"
            onClick={onSave}
            disabled={saving}
            data-component-id="btn-chk-save"
          >
            {saving ? "Saving…" : "Save item"}
          </button>
        </div>
      </div>
    </div>
  );
}
