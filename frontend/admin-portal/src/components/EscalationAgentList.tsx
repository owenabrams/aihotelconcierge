/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Team / escalation agents view. Lists the escalation recipients for the
 * caller's company (or, for a super-admin, the currently-selected outfitter
 * — see `companyId` prop) from `/api/admin/escalation-agents`, with an
 * inline add form and a remove action per row. There is no edit route on
 * the backend — agents are added or removed, not renamed, so this is
 * simpler than the list+modal pattern used elsewhere (no {@link
 * PointOfInterestEdit}-style modal).
 */

import { useCallback, useEffect, useState } from "react";

import {
  createEscalationAgent,
  deleteEscalationAgent,
  fetchEscalationAgents,
  type EscalationAgent,
} from "../api";

interface DraftState {
  name: string;
  email: string;
  user_id: string;
}

function emptyDraft(): DraftState {
  return { name: "", email: "", user_id: "" };
}

interface EscalationAgentListProps {
  /** For a super-admin viewing a specific outfitter's scope (the sidebar
   *  company selector). Company-scoped staff always see their own company
   *  regardless of this prop — the backend ignores it for them. */
  companyId?: string | null;
}

export function EscalationAgentList({ companyId }: EscalationAgentListProps) {
  const [agents, setAgents] = useState<EscalationAgent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<DraftState>(emptyDraft());
  const [saving, setSaving] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setAgents(await fetchEscalationAgents(companyId ?? undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load escalation recipients");
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    load();
  }, [load]);

  function update<K extends keyof DraftState>(key: K, value: DraftState[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function handleAdd() {
    if (!draft.name.trim() || !draft.email.trim() || !draft.user_id.trim()) {
      setError("Name, email, and user id are all required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await createEscalationAgent({
        name: draft.name.trim(),
        email: draft.email.trim(),
        user_id: draft.user_id.trim(),
        company_id: companyId ?? undefined,
      });
      setDraft(emptyDraft());
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add escalation recipient");
    } finally {
      setSaving(false);
    }
  }

  async function handleRemove(agent: EscalationAgent) {
    if (
      !window.confirm(
        `Remove ${agent.name} from the escalation list? They will stop receiving escalation notifications.`,
      )
    )
      return;
    setRemovingId(agent.id);
    setError(null);
    try {
      await deleteEscalationAgent(agent.id);
      setAgents((rows) => rows.filter((r) => r.id !== agent.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove escalation recipient");
    } finally {
      setRemovingId(null);
    }
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {agents.length} {agents.length === 1 ? "escalation recipient" : "escalation recipients"}
          </span>
        </div>
      </div>

      <p className="admin-form-hint" style={{ marginBottom: 16 }}>
        Escalation recipients are notified whenever a case in this outfitter's queue is escalated.
        Every active recipient below receives escalation emails.
      </p>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading escalation recipients…</div>
      ) : agents.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>No escalation recipients yet. Add one below so escalated cases have a team member to notify.</p>
        </div>
      ) : (
        <div className="discounts-table-wrap" data-component-id="team-agent-list">
          <table className="discounts-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {agents.map((agent) => (
                <tr key={agent.id} data-component-id={`team-agent-row-${agent.id}`}>
                  <td>{agent.name}</td>
                  <td>{agent.email}</td>
                  <td>
                    <span
                      className={`status-dot ${agent.is_active ? "active" : "archived"}`}
                      title={agent.is_active ? "Active" : "Inactive"}
                    />{" "}
                    {agent.is_active ? "Active" : "Inactive"}
                  </td>
                  <td>
                    <button
                      className="icon-btn-danger"
                      onClick={() => handleRemove(agent)}
                      disabled={removingId === agent.id}
                      aria-label={`Remove ${agent.name}`}
                      data-component-id={`team-agent-remove-${agent.id}`}
                    >
                      {removingId === agent.id ? "…" : "🗑"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <section className="admin-form-card" style={{ marginTop: 16 }}>
        <h3 className="admin-form-card-title">Add escalation recipient</h3>
        <div className="admin-form-row">
          <div className="admin-form-group">
            <label>Name</label>
            <input
              className="admin-form-input"
              type="text"
              value={draft.name}
              onChange={(e) => update("name", e.target.value)}
              data-component-id="inp-team-agent-name"
            />
          </div>
          <div className="admin-form-group">
            <label>Email</label>
            <input
              className="admin-form-input"
              type="email"
              value={draft.email}
              onChange={(e) => update("email", e.target.value)}
              placeholder="team@example.travel"
              data-component-id="inp-team-agent-email"
            />
          </div>
        </div>
        <div className="admin-form-row">
          <div className="admin-form-group">
            <label>User id</label>
            <input
              className="admin-form-input"
              type="text"
              value={draft.user_id}
              onChange={(e) => update("user_id", e.target.value)}
              placeholder="Firebase Identity Platform UID"
              data-component-id="inp-team-agent-user-id"
            />
          </div>
        </div>
        <div className="modal-actions" style={{ marginTop: 8 }}>
          <button
            className="admin-btn-primary"
            onClick={handleAdd}
            disabled={saving || !draft.name.trim() || !draft.email.trim() || !draft.user_id.trim()}
            data-component-id="btn-team-agent-add"
          >
            {saving ? "Adding…" : "+ Add escalation recipient"}
          </button>
        </div>
      </section>
    </>
  );
}
