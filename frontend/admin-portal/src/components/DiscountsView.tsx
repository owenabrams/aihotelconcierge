/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin discounts (promo codes) view. A simple table of the company's discount
 * codes — code, description, percentage (with % sign), an active toggle, and
 * edit/delete per row. "Add Discount" and "Edit" both open an inline row
 * editor (code, description, pct 0-100, is_active checkbox). A duplicate code
 * (409 from the API) surfaces as an inline error. Delete soft-deletes the row.
 */

import { useCallback, useEffect, useState } from "react";

import {
  createDiscount,
  deleteDiscount,
  fetchDiscounts,
  updateDiscount,
  type Discount,
} from "../api";

interface DiscountForm {
  code: string;
  description: string;
  pct: number;
  is_active: boolean;
}

function emptyForm(): DiscountForm {
  return { code: "", description: "", pct: 10, is_active: true };
}

function discountToForm(d: Discount): DiscountForm {
  return {
    code: d.code ?? "",
    description: d.description ?? "",
    pct: d.pct ?? 0,
    is_active: d.is_active,
  };
}

export function DiscountsView() {
  const [discounts, setDiscounts] = useState<Discount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // undefined = editor closed; null = creating; string = editing that discount.
  const [editingId, setEditingId] = useState<string | null | undefined>(undefined);
  const [form, setForm] = useState<DiscountForm>(emptyForm);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setDiscounts(await fetchDiscounts());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load discounts");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function handleAdd() {
    setForm(emptyForm());
    setEditingId(null);
  }

  function handleEdit(d: Discount) {
    setForm(discountToForm(d));
    setEditingId(d.id);
  }

  function handleCancel() {
    setEditingId(undefined);
  }

  async function handleSave() {
    if (editingId === undefined) return; // editor closed — nothing to save
    if (!form.code.trim()) {
      setError("Code is required.");
      return;
    }
    if (form.pct < 0 || form.pct > 100) {
      setError("Percentage must be between 0 and 100.");
      return;
    }
    setSaving(true);
    setError(null);
    const body: Record<string, unknown> = {
      code: form.code.trim(),
      description: form.description.trim() || null,
      pct: form.pct,
    };
    try {
      if (editingId === null) {
        body.is_active = form.is_active;
        await createDiscount(body);
      } else {
        // is_active is editable via the toggle outside the editor; send it too
        // so an edit while the row is inactive keeps its state.
        body.is_active = form.is_active;
        await updateDiscount(editingId, body);
      }
      setEditingId(undefined);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save discount");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleActive(d: Discount) {
    setError(null);
    try {
      await updateDiscount(d.id, { is_active: !d.is_active });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update discount");
    }
  }

  async function handleDelete(id: string) {
    if (!window.confirm("Delete this discount code? It will be deactivated.")) return;
    try {
      await deleteDiscount(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete discount");
    }
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {discounts.length} {discounts.length === 1 ? "discount" : "discounts"}
          </span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-discount"
        >
          + Add Discount
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}
      <div className="admin-empty wanderlust-card">
        <p>
          Promo codes are stored for future use. Zuri does not yet look up or apply these codes;
          proposal discounts use company policy and recorded staff approvals.
        </p>
      </div>

      {loading ? (
        <div className="loading">Loading discounts…</div>
      ) : discounts.length === 0 && editingId !== null ? (
        <div className="admin-empty wanderlust-card">
          <p>No discount codes yet. Add one to offer seasonal or promotional pricing.</p>
        </div>
      ) : (
        <div className="discounts-table-wrap">
          <table className="discounts-table" data-component-id="discounts-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Description</th>
                <th className="col-pct">Discount</th>
                <th className="col-status">Status</th>
                <th className="col-actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              {discounts.map((d) =>
                editingId === d.id ? (
                  <DiscountEditor
                    key={d.id}
                    form={form}
                    saving={saving}
                    onCancel={handleCancel}
                    onSave={handleSave}
                    onCode={(v) => setForm((f) => ({ ...f, code: v }))}
                    onDescription={(v) => setForm((f) => ({ ...f, description: v }))}
                    onPct={(v) => setForm((f) => ({ ...f, pct: v }))}
                    onActive={(v) => setForm((f) => ({ ...f, is_active: v }))}
                  />
                ) : (
                  <tr key={d.id} data-component-id={`discount-row-${d.id}`}>
                    <td>
                      <span className="discount-code">{d.code}</span>
                    </td>
                    <td className="discount-desc">{d.description || "—"}</td>
                    <td className="col-pct">
                      <span className="discount-pct">{d.pct}%</span>
                    </td>
                    <td className="col-status">
                      <div className="active-toggle">
                        <span
                          className={`active-toggle-label${d.is_active ? " on" : ""}`}
                        >
                          {d.is_active ? "Active" : "Inactive"}
                        </span>
                        <button
                          className={`toggle-switch${d.is_active ? " on" : ""}`}
                          onClick={() => handleToggleActive(d)}
                          aria-pressed={d.is_active}
                          aria-label={`Toggle ${d.code} active`}
                          data-component-id={`discount-active-${d.id}`}
                        />
                      </div>
                    </td>
                    <td className="col-actions">
                      <div className="discount-row-actions">
                        <button
                          className="icon-btn-danger"
                          onClick={() => handleEdit(d)}
                          aria-label="Edit discount"
                          data-component-id={`discount-edit-${d.id}`}
                        >
                          ✎
                        </button>
                        <button
                          className="icon-btn-danger"
                          onClick={() => handleDelete(d.id)}
                          aria-label="Delete discount"
                          data-component-id={`discount-delete-${d.id}`}
                        >
                          🗑
                        </button>
                      </div>
                    </td>
                  </tr>
                ),
              )}

              {editingId === null && (
                <DiscountEditor
                  form={form}
                  saving={saving}
                  isNew
                  onCancel={handleCancel}
                  onSave={handleSave}
                  onCode={(v) => setForm((f) => ({ ...f, code: v }))}
                  onDescription={(v) => setForm((f) => ({ ...f, description: v }))}
                  onPct={(v) => setForm((f) => ({ ...f, pct: v }))}
                  onActive={(v) => setForm((f) => ({ ...f, is_active: v }))}
                />
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

/** Inline row editor for a discount (create or edit). Renders as a single
 *  table row spanning all columns. */
interface DiscountEditorProps {
  form: DiscountForm;
  saving: boolean;
  isNew?: boolean;
  onCancel: () => void;
  onSave: () => void;
  onCode: (v: string) => void;
  onDescription: (v: string) => void;
  onPct: (v: number) => void;
  onActive: (v: boolean) => void;
}

function DiscountEditor({
  form,
  saving,
  isNew,
  onCancel,
  onSave,
  onCode,
  onDescription,
  onPct,
  onActive,
}: DiscountEditorProps) {
  return (
    <tr className="discount-editor-row" data-component-id="discount-editor">
      <td>
        <input
          className="admin-form-input"
          type="text"
          value={form.code}
          onChange={(e) => onCode(e.target.value)}
          placeholder="e.g. SUMMER10"
          aria-label="Discount code"
        />
      </td>
      <td>
        <input
          className="admin-form-input"
          type="text"
          value={form.description}
          onChange={(e) => onDescription(e.target.value)}
          placeholder="Optional description"
          aria-label="Description"
        />
      </td>
      <td className="col-pct">
        <div className="pct-input">
          <input
            className="admin-form-input"
            type="number"
            min={0}
            max={100}
            step={1}
            value={form.pct}
            onChange={(e) => onPct(Number(e.target.value))}
            aria-label="Percentage"
          />
          <span className="pct-suffix">%</span>
        </div>
      </td>
      <td className="col-status">
        <label className="extra-required">
          <input
            type="checkbox"
            checked={form.is_active}
            onChange={(e) => onActive(e.target.checked)}
          />
          Active
        </label>
      </td>
      <td className="col-actions">
        <div className="discount-row-actions">
          <button
            className="admin-btn-ghost"
            onClick={onCancel}
            disabled={saving}
            data-component-id="btn-discount-cancel"
          >
            Cancel
          </button>
          <button
            className="admin-btn-primary"
            onClick={onSave}
            disabled={saving}
            data-component-id="btn-discount-save"
          >
            {saving ? "Saving…" : isNew ? "Add" : "Save"}
          </button>
        </div>
      </td>
    </tr>
  );
}
