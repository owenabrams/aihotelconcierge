/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin post-trip "campfire" reflection-prompt definitions view. Renders the
 * company's DB-backed prompt schedule as a reorderable list — each row has a
 * free-form `schedule_kind` label, a `delay_hours` field (hours after trip
 * end when it fires), the prompt text sent to the guest, move up/down, edit
 * and delete. There is no fixed baseline set here (unlike checklist items):
 * every row is a plain DB definition, so admins can add, remove, or reorder
 * prompts freely — the original 2h/24h/3d/7d/30d schedule is only the
 * one-time seed value for a brand-new company. The "How this works" side
 * panel explains delay_hours/sort_order and the email fallback behaviour.
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  createCampfirePromptDef,
  deleteCampfirePromptDef,
  fetchCampfirePromptDefinitions,
  updateCampfirePromptDef,
  type CampfirePromptDef,
} from "../api";

interface DefForm {
  scheduleKind: string;
  delayHours: string; // kept as text while editing, parsed to number on save
  promptText: string;
}

function emptyDefForm(): DefForm {
  return { scheduleKind: "", delayHours: "", promptText: "" };
}

function defToForm(def: CampfirePromptDef): DefForm {
  return {
    scheduleKind: def.schedule_kind ?? "",
    delayHours: String(def.delay_hours ?? ""),
    promptText: def.prompt_text ?? "",
  };
}

function formatDelay(hours: number): string {
  if (hours < 24) return `${hours}h`;
  if (hours % 24 === 0) return `${hours / 24}d`;
  return `${(hours / 24).toFixed(1)}d`;
}

export function CampfirePrompts() {
  const [definitions, setDefinitions] = useState<CampfirePromptDef[]>([]);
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
      const defs = await fetchCampfirePromptDefinitions();
      setDefinitions(defs);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load campfire prompt definitions",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const activeCount = useMemo(
    () => definitions.filter((d) => d.is_active).length,
    [definitions],
  );

  function handleAdd() {
    setForm(emptyDefForm());
    setEditingId(null);
  }

  function handleEdit(def: CampfirePromptDef) {
    setForm(defToForm(def));
    setEditingId(def.id);
  }

  function handleCancel() {
    setEditingId(undefined);
  }

  async function handleSave() {
    if (editingId === undefined) return; // editor closed — nothing to save
    if (!form.scheduleKind.trim() || !form.promptText.trim()) {
      setError("Label and prompt text are required.");
      return;
    }
    const delayHours = Number.parseFloat(form.delayHours);
    if (!Number.isFinite(delayHours) || delayHours < 0) {
      setError("Delay (hours) must be a non-negative number.");
      return;
    }
    setSaving(true);
    setError(null);
    const body: Record<string, unknown> = {
      schedule_kind: form.scheduleKind.trim(),
      delay_hours: delayHours,
      prompt_text: form.promptText.trim(),
    };
    try {
      if (editingId === null) {
        // New item goes to the end of the list.
        body.sort_order = definitions.length;
        await createCampfirePromptDef(body);
      } else {
        await updateCampfirePromptDef(editingId, body);
      }
      setEditingId(undefined);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save campfire prompt");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleActive(def: CampfirePromptDef) {
    setError(null);
    try {
      await updateCampfirePromptDef(def.id, { is_active: !def.is_active });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update prompt");
    }
  }

  async function handleDelete(id: string) {
    if (
      !window.confirm(
        "Delete this campfire prompt? Any already-scheduled (but not yet delivered) prompt of this kind will fall back to a default 2h delay instead of being cancelled.",
      )
    )
      return;
    try {
      await deleteCampfirePromptDef(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete prompt");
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
        updateCampfirePromptDef(a.id, { sort_order: b.sort_order }),
        updateCampfirePromptDef(b.id, { sort_order: a.sort_order }),
      ]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reorder prompts");
    }
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">{definitions.length} prompts</span>
          <span className="section-count">{activeCount} active</span>
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-campfire-prompt"
        >
          + Add Prompt
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading campfire prompt definitions…</div>
      ) : (
        <div className="checklist-layout">
          <div>
            <div className="checklist-list-hint">
              Use the arrows to reorder — a delivered prompt schedules the next one down the
              list, regardless of label.
            </div>
            <div className="checklist-list" data-component-id="campfire-prompt-list">
              {definitions.length === 0 && editingId === undefined && (
                <div className="admin-empty wanderlust-card">
                  <p>
                    No campfire prompts defined yet. Guests who finish a trip won&apos;t receive
                    any post-trip reflection prompts until at least one is added.
                  </p>
                </div>
              )}

              {definitions.map((def, index) =>
                editingId === def.id ? (
                  <CampfireDefEditor
                    key={def.id}
                    form={form}
                    saving={saving}
                    isNew={false}
                    onCancel={handleCancel}
                    onSave={handleSave}
                    onScheduleKind={(v) => setForm((f) => ({ ...f, scheduleKind: v }))}
                    onDelayHours={(v) => setForm((f) => ({ ...f, delayHours: v }))}
                    onPromptText={(v) => setForm((f) => ({ ...f, promptText: v }))}
                  />
                ) : (
                  <div
                    key={def.id}
                    className="checklist-item"
                    data-component-id={`campfire-def-${def.id}`}
                  >
                    <div className="checklist-grip">
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, -1)}
                        disabled={index === 0}
                        aria-label="Move up"
                        data-component-id={`campfire-up-${def.id}`}
                      >
                        ▲
                      </button>
                      <span className="checklist-order">{index + 1}</span>
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, 1)}
                        disabled={index === definitions.length - 1}
                        aria-label="Move down"
                        data-component-id={`campfire-down-${def.id}`}
                      >
                        ▼
                      </button>
                    </div>
                    <div className="checklist-body">
                      <div className="checklist-head">
                        <div>
                          <div className="checklist-title">{def.schedule_kind}</div>
                          <div className="checklist-key">
                            fires {formatDelay(def.delay_hours)} after trip ends
                          </div>
                        </div>
                        <div className="checklist-actions">
                          <div className="req-toggle">
                            <span className={`req-toggle-label${def.is_active ? " on" : ""}`}>
                              {def.is_active ? "Active" : "Inactive"}
                            </span>
                            <button
                              className={`toggle-switch${def.is_active ? " on" : ""}`}
                              onClick={() => handleToggleActive(def)}
                              aria-pressed={def.is_active}
                              aria-label="Toggle active"
                              data-component-id={`campfire-active-${def.id}`}
                            />
                          </div>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleEdit(def)}
                            aria-label="Edit prompt"
                            data-component-id={`campfire-edit-${def.id}`}
                          >
                            ✎
                          </button>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleDelete(def.id)}
                            aria-label="Delete prompt"
                            data-component-id={`campfire-delete-${def.id}`}
                          >
                            🗑
                          </button>
                        </div>
                      </div>
                      <p className="checklist-field-note" style={{ marginTop: 6 }}>
                        {def.prompt_text}
                      </p>
                    </div>
                  </div>
                ),
              )}

              {editingId === null && (
                <CampfireDefEditor
                  form={form}
                  saving={saving}
                  isNew
                  onCancel={handleCancel}
                  onSave={handleSave}
                  onScheduleKind={(v) => setForm((f) => ({ ...f, scheduleKind: v }))}
                  onDelayHours={(v) => setForm((f) => ({ ...f, delayHours: v }))}
                  onPromptText={(v) => setForm((f) => ({ ...f, promptText: v }))}
                />
              )}
            </div>
          </div>

          <aside className="checklist-legend" aria-label="How this works">
            <div className="info-panel">
              <h3>How this works</h3>
              <p className="info-panel-sub">
                Post-trip reflection prompts are sent to guests after their trip ends.
              </p>
              <ul>
                <li>
                  <span className="li-ic">⏱</span>
                  <div>
                    <b>Delay (hours)</b>{" "}
                    <span>
                      is how long after the trip&apos;s end the prompt becomes due — set any
                      value, not limited to the original 2h/24h/3d/7d/30d schedule.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">↕</span>
                  <div>
                    <b>Reorder</b>{" "}
                    <span>
                      sets the chain — once a prompt is delivered, the next prompt in this list
                      is scheduled next, whatever its label.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">✉</span>
                  <div>
                    <b>Delivery</b>{" "}
                    <span>
                      is always visible in-app; if the guest has an email on file it is also
                      sent by email as a best-effort fallback.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">★</span>
                  <div>
                    <b>Label</b>{" "}
                    <span>
                      (e.g. &quot;2h&quot;, &quot;week-1&quot;) is just a display name — it does
                      not control timing.
                    </span>
                  </div>
                </li>
              </ul>
            </div>
            <div className="info-panel">
              <div className="mini-stat">
                <span className="k">Prompts in schedule</span>
                <span className="v">{definitions.length}</span>
              </div>
              <div className="tribal-mini" />
              <div className="mini-stat">
                <span className="k">Currently active</span>
                <span className="v">{activeCount}</span>
              </div>
            </div>
          </aside>
        </div>
      )}
    </>
  );
}

/** Inline editor for a single campfire prompt definition (create or edit).
 *  Rendered in place of the item row, or at the end of the list for a new
 *  item. */
interface CampfireDefEditorProps {
  form: DefForm;
  saving: boolean;
  isNew?: boolean;
  onCancel: () => void;
  onSave: () => void;
  onScheduleKind: (v: string) => void;
  onDelayHours: (v: string) => void;
  onPromptText: (v: string) => void;
}

function CampfireDefEditor({
  form,
  saving,
  isNew,
  onCancel,
  onSave,
  onScheduleKind,
  onDelayHours,
  onPromptText,
}: CampfireDefEditorProps) {
  return (
    <div className="checklist-item editing" data-component-id="campfire-editor">
      <div className="checklist-grip" aria-hidden="true">
        <span className="checklist-order">{isNew ? "+" : "✎"}</span>
      </div>
      <div className="checklist-body">
        <div className="checklist-head" style={{ marginBottom: 13 }}>
          <span className="checklist-edit-tag">{isNew ? "Adding prompt" : "Editing prompt"}</span>
        </div>

        <div className="checklist-field">
          <label htmlFor="campfire-kind">Label</label>
          <input
            id="campfire-kind"
            className="admin-form-input"
            type="text"
            value={form.scheduleKind}
            onChange={(e) => onScheduleKind(e.target.value)}
            placeholder="e.g. week-1 or 24h"
          />
        </div>
        <div className="checklist-field">
          <label htmlFor="campfire-delay">Delay (hours after trip ends)</label>
          <input
            id="campfire-delay"
            className="admin-form-input"
            type="number"
            min="0"
            step="0.5"
            value={form.delayHours}
            onChange={(e) => onDelayHours(e.target.value)}
            placeholder="e.g. 24"
          />
        </div>
        <div className="checklist-field">
          <label htmlFor="campfire-text">Prompt text</label>
          <textarea
            id="campfire-text"
            className="admin-form-input"
            rows={3}
            value={form.promptText}
            onChange={(e) => onPromptText(e.target.value)}
            placeholder="What's the first moment that comes to mind from your journey?"
          />
        </div>

        <div className="checklist-edit-actions">
          <button
            className="admin-btn-ghost"
            onClick={onCancel}
            disabled={saving}
            data-component-id="btn-campfire-cancel"
          >
            Cancel
          </button>
          <button
            className="admin-btn-primary"
            onClick={onSave}
            disabled={saving}
            data-component-id="btn-campfire-save"
          >
            {saving ? "Saving…" : "Save prompt"}
          </button>
        </div>
      </div>
    </div>
  );
}
