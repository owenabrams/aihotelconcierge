/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin FAQ / knowledge-base view. Renders the company's DB-backed
 * question/answer rows as a reorderable list — each row has a `question`,
 * an `answer`, an active toggle, move up/down, edit and delete. Every row
 * is a plain DB definition (mirrors CampfirePrompts.tsx), so admins can
 * add, remove, or reorder FAQ entries freely; the seeded starter list is
 * only the one-time default for a brand-new company, and two of its
 * answers are intentionally left as "[EDIT ME]" placeholders for the
 * outfitter to personalize (flagged inline below).
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  createCompanyFaq,
  deleteCompanyFaq,
  fetchCompanyFaqs,
  updateCompanyFaq,
  type CompanyFaq,
} from "../api";

interface FaqForm {
  question: string;
  answer: string;
}

function emptyFaqForm(): FaqForm {
  return { question: "", answer: "" };
}

function faqToForm(faq: CompanyFaq): FaqForm {
  return {
    question: faq.question ?? "",
    answer: faq.answer ?? "",
  };
}

/** Placeholder answers seeded for genuinely outfitter-specific content
 *  (pricing, differentiation) are marked with this literal marker so staff
 *  can spot and replace them at a glance. */
function isPlaceholderAnswer(answer: string): boolean {
  return answer.includes("[EDIT ME]");
}

export function CompanyFaqView() {
  const [faqs, setFaqs] = useState<CompanyFaq[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // undefined = editor closed; null = creating; string = editing that faq.
  const [editingId, setEditingId] = useState<string | null | undefined>(undefined);
  const [form, setForm] = useState<FaqForm>(emptyFaqForm);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rows = await fetchCompanyFaqs();
      setFaqs(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load FAQ entries");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const activeCount = useMemo(() => faqs.filter((f) => f.is_active).length, [faqs]);
  const placeholderCount = useMemo(
    () => faqs.filter((f) => isPlaceholderAnswer(f.answer)).length,
    [faqs],
  );

  function handleAdd() {
    setForm(emptyFaqForm());
    setEditingId(null);
  }

  function handleEdit(faq: CompanyFaq) {
    setForm(faqToForm(faq));
    setEditingId(faq.id);
  }

  function handleCancel() {
    setEditingId(undefined);
  }

  async function handleSave() {
    if (editingId === undefined) return; // editor closed — nothing to save
    if (!form.question.trim() || !form.answer.trim()) {
      setError("Question and answer are required.");
      return;
    }
    setSaving(true);
    setError(null);
    const body: Record<string, unknown> = {
      question: form.question.trim(),
      answer: form.answer.trim(),
    };
    try {
      if (editingId === null) {
        // New item goes to the end of the list.
        body.sort_order = faqs.length;
        body.source = "admin";
        await createCompanyFaq(body);
      } else {
        await updateCompanyFaq(editingId, body);
      }
      setEditingId(undefined);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save FAQ entry");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleActive(faq: CompanyFaq) {
    setError(null);
    try {
      await updateCompanyFaq(faq.id, { is_active: !faq.is_active });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update FAQ entry");
    }
  }

  async function handleDelete(id: string) {
    if (
      !window.confirm(
        "Delete this FAQ entry? Zuri and the concierge team will no longer be able to draw on it when answering questions.",
      )
    )
      return;
    try {
      await deleteCompanyFaq(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete FAQ entry");
    }
  }

  async function handleMove(index: number, dir: -1 | 1) {
    const target = index + dir;
    if (target < 0 || target >= faqs.length) return;
    const a = faqs[index];
    const b = faqs[target];
    setError(null);
    try {
      // Swap the two items' sort_order values, then reload to re-sort.
      await Promise.all([
        updateCompanyFaq(a.id, { sort_order: b.sort_order }),
        updateCompanyFaq(b.id, { sort_order: a.sort_order }),
      ]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reorder FAQ entries");
    }
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">{faqs.length} FAQs</span>
          <span className="section-count">{activeCount} active</span>
          {placeholderCount > 0 && (
            <span className="section-count" data-component-id="faq-placeholder-count">
              {placeholderCount} need edits
            </span>
          )}
        </div>
        <button
          className="admin-btn-primary"
          onClick={handleAdd}
          data-component-id="btn-add-faq"
        >
          + Add FAQ
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading FAQ entries…</div>
      ) : (
        <div className="checklist-layout">
          <div>
            <div className="checklist-list-hint">
              Use the arrows to reorder — this is the order Zuri and the concierge team use for these questions. Answers containing{" "}
              <code>[EDIT ME]</code> are seeded placeholders for outfitter-specific content
              (pricing, what makes you different) — edit them before going live.
            </div>
            <div className="checklist-list" data-component-id="faq-list">
              {faqs.length === 0 && editingId === undefined && (
                <div className="admin-empty wanderlust-card">
                  <p>
                    No FAQ entries defined yet. Clients asking common questions won&apos;t get
                    an outfitter-specific answer until at least one is added.
                  </p>
                </div>
              )}

              {faqs.map((faq, index) =>
                editingId === faq.id ? (
                  <FaqEditor
                    key={faq.id}
                    form={form}
                    saving={saving}
                    isNew={false}
                    onCancel={handleCancel}
                    onSave={handleSave}
                    onQuestion={(v) => setForm((f) => ({ ...f, question: v }))}
                    onAnswer={(v) => setForm((f) => ({ ...f, answer: v }))}
                  />
                ) : (
                  <div
                    key={faq.id}
                    className="checklist-item"
                    data-component-id={`faq-def-${faq.id}`}
                  >
                    <div className="checklist-grip">
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, -1)}
                        disabled={index === 0}
                        aria-label="Move up"
                        data-component-id={`faq-up-${faq.id}`}
                      >
                        ▲
                      </button>
                      <span className="checklist-order">{index + 1}</span>
                      <button
                        className="checklist-move"
                        onClick={() => handleMove(index, 1)}
                        disabled={index === faqs.length - 1}
                        aria-label="Move down"
                        data-component-id={`faq-down-${faq.id}`}
                      >
                        ▼
                      </button>
                    </div>
                    <div className="checklist-body">
                      <div className="checklist-head">
                        <div>
                          <div className="checklist-title">{faq.question}</div>
                          {isPlaceholderAnswer(faq.answer) && (
                            <div className="checklist-key" data-component-id={`faq-placeholder-${faq.id}`}>
                              contains an [EDIT ME] placeholder answer
                            </div>
                          )}
                        </div>
                        <div className="checklist-actions">
                          <div className="req-toggle">
                            <span className={`req-toggle-label${faq.is_active ? " on" : ""}`}>
                              {faq.is_active ? "Active" : "Inactive"}
                            </span>
                            <button
                              className={`toggle-switch${faq.is_active ? " on" : ""}`}
                              onClick={() => handleToggleActive(faq)}
                              aria-pressed={faq.is_active}
                              aria-label="Toggle active"
                              data-component-id={`faq-active-${faq.id}`}
                            />
                          </div>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleEdit(faq)}
                            aria-label="Edit FAQ"
                            data-component-id={`faq-edit-${faq.id}`}
                          >
                            ✎
                          </button>
                          <button
                            className="icon-btn-danger"
                            onClick={() => handleDelete(faq.id)}
                            aria-label="Delete FAQ"
                            data-component-id={`faq-delete-${faq.id}`}
                          >
                            🗑
                          </button>
                        </div>
                      </div>
                      <p className="checklist-field-note" style={{ marginTop: 6 }}>
                        {faq.answer}
                      </p>
                    </div>
                  </div>
                ),
              )}

              {editingId === null && (
                <FaqEditor
                  form={form}
                  saving={saving}
                  isNew
                  onCancel={handleCancel}
                  onSave={handleSave}
                  onQuestion={(v) => setForm((f) => ({ ...f, question: v }))}
                  onAnswer={(v) => setForm((f) => ({ ...f, answer: v }))}
                />
              )}
            </div>
          </div>

          <aside className="checklist-legend" aria-label="How this works">
            <div className="info-panel">
              <h3>How this works</h3>
              <p className="info-panel-sub">
                FAQ entries are the knowledge base Zuri and the concierge team
                draw on to answer common questions honestly.
              </p>
              <ul>
                <li>
                  <span className="li-ic">❓</span>
                  <div>
                    <b>Question</b>{" "}
                    <span>
                      is matched loosely against what the client asks — keep it close to how a
                      client would actually phrase it.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">↕</span>
                  <div>
                    <b>Reorder</b>{" "}
                    <span>
                      sets the order the concierge uses entries when there is no strong match and
                      falls back to the full list.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">✎</span>
                  <div>
                    <b>[EDIT ME]</b>{" "}
                    <span>
                      marks seeded placeholder answers for outfitter-specific content (pricing,
                      what makes you different) — replace these before going live.
                    </span>
                  </div>
                </li>
                <li>
                  <span className="li-ic">★</span>
                  <div>
                    <b>Testimonials</b>{" "}
                    <span>
                      for &quot;what do previous clients say&quot;-style questions, the concierge
                      also pulls in a few recent high-rated, redacted client reviews
                      automatically — no admin action needed.
                    </span>
                  </div>
                </li>
              </ul>
            </div>
            <div className="info-panel">
              <div className="mini-stat">
                <span className="k">FAQs defined</span>
                <span className="v">{faqs.length}</span>
              </div>
              <div className="tribal-mini" />
              <div className="mini-stat">
                <span className="k">Currently active</span>
                <span className="v">{activeCount}</span>
              </div>
              <div className="tribal-mini" />
              <div className="mini-stat">
                <span className="k">Need edits</span>
                <span className="v">{placeholderCount}</span>
              </div>
            </div>
          </aside>
        </div>
      )}
    </>
  );
}

/** Inline editor for a single FAQ entry (create or edit). Rendered in place
 *  of the item row, or at the end of the list for a new item. */
interface FaqEditorProps {
  form: FaqForm;
  saving: boolean;
  isNew?: boolean;
  onCancel: () => void;
  onSave: () => void;
  onQuestion: (v: string) => void;
  onAnswer: (v: string) => void;
}

function FaqEditor({ form, saving, isNew, onCancel, onSave, onQuestion, onAnswer }: FaqEditorProps) {
  return (
    <div className="checklist-item editing" data-component-id="faq-editor">
      <div className="checklist-grip" aria-hidden="true">
        <span className="checklist-order">{isNew ? "+" : "✎"}</span>
      </div>
      <div className="checklist-body">
        <div className="checklist-head" style={{ marginBottom: 13 }}>
          <span className="checklist-edit-tag">{isNew ? "Adding FAQ" : "Editing FAQ"}</span>
        </div>

        <div className="checklist-field">
          <label htmlFor="faq-question">Question</label>
          <input
            id="faq-question"
            className="admin-form-input"
            type="text"
            value={form.question}
            onChange={(e) => onQuestion(e.target.value)}
            placeholder="e.g. What should I pack for a safari?"
          />
        </div>
        <div className="checklist-field">
          <label htmlFor="faq-answer">Answer</label>
          <textarea
            id="faq-answer"
            className="admin-form-input"
            rows={4}
            value={form.answer}
            onChange={(e) => onAnswer(e.target.value)}
            placeholder="Write the honest answer a client should see."
          />
        </div>

        <div className="checklist-edit-actions">
          <button
            className="admin-btn-ghost"
            onClick={onCancel}
            disabled={saving}
            data-component-id="btn-faq-cancel"
          >
            Cancel
          </button>
          <button
            className="admin-btn-primary"
            onClick={onSave}
            disabled={saving}
            data-component-id="btn-faq-save"
          >
            {saving ? "Saving…" : "Save FAQ"}
          </button>
        </div>
      </div>
    </div>
  );
}
