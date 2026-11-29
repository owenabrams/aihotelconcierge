/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Aggregates open escalations across all cases (client-side, from
 * `GET /api/cases`'s per-case `open_escalations`/`escalations` payloads —
 * there is no standalone escalations-list endpoint). Detail pane shows
 * case context and a resolve form; "approve" and "decline" both call the
 * same resolve endpoint with a note (per plan §2.9 there is no separate
 * approve/decline verb — resolution text carries the decision).
 */

import { useEffect, useState } from "react";

import { ApiError, listCases, resolveEscalation } from "../api";
import type { CasePayload, EscalationRecord } from "../types";
import { ALLOWED_TRANSITIONS } from "../types";
import { clientDisplayName, formatDuration, formatTimestamp, STEP_LABELS } from "../utils";

interface EscalationEntry {
  escalation: EscalationRecord;
  caseData: CasePayload;
}

const REFRESH_INTERVAL_MS = 30_000;

export function EscalationInbox({ onOpenCase }: { onOpenCase: (caseId: string) => void }) {
  const [cases, setCases] = useState<CasePayload[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"open" | "resolved">("open");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  async function refresh() {
    try {
      const resp = await listCases();
      setCases(resp.cases);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load escalations");
    }
  }

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, []);

  if (error) {
    return (
      <div className="content">
        <div className="error-banner">{error}</div>
      </div>
    );
  }

  if (cases === null) {
    return <div className="loading">Loading escalations…</div>;
  }

  const openEntries: EscalationEntry[] = cases
    .flatMap((c) => c.open_escalations.map((esc) => ({ escalation: esc, caseData: c })))
    .sort((a, b) => new Date(a.escalation.created_at).getTime() - new Date(b.escalation.created_at).getTime());

  const resolvedEntries: EscalationEntry[] = cases
    .flatMap((c) => c.escalations.filter((e) => e.status === "resolved").map((esc) => ({ escalation: esc, caseData: c })))
    .sort((a, b) => new Date(b.escalation.resolved_at ?? 0).getTime() - new Date(a.escalation.resolved_at ?? 0).getTime());

  const visibleEntries = tab === "open" ? openEntries : resolvedEntries;
  const selected = visibleEntries.find((e) => e.escalation.id === selectedId) ?? visibleEntries[0] ?? null;

  return (
    <div className="main" style={{ padding: 0 }}>
      <header className="topbar">
        <div>
          <h2>Escalations</h2>
          <div className="sub">Out-of-policy requests awaiting the concierge team · auto-refresh 30s</div>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={refresh} data-component-id="btn-refresh-escalations">
          Refresh
        </button>
      </header>

      <div className="split">
        <div className="queue" aria-label="Escalation queue">
          <div className="queue-tabs" role="tablist">
            <button
              className={`qtab${tab === "open" ? " on" : ""}`}
              role="tab"
              aria-selected={tab === "open"}
              onClick={() => setTab("open")}
              data-component-id="tab-open"
            >
              Open<span className="n">{openEntries.length}</span>
            </button>
            <button
              className={`qtab${tab === "resolved" ? " on" : ""}`}
              role="tab"
              aria-selected={tab === "resolved"}
              onClick={() => setTab("resolved")}
              data-component-id="tab-resolved"
            >
              Resolved<span className="n grey">{resolvedEntries.length}</span>
            </button>
          </div>
          <div className="qlist">
            {visibleEntries.length === 0 && <div className="empty" style={{ padding: 14 }}>Nothing here.</div>}
            {visibleEntries.map((entry) => (
              <QueueItem
                key={entry.escalation.id}
                entry={entry}
                selected={selected?.escalation.id === entry.escalation.id}
                onSelect={() => setSelectedId(entry.escalation.id)}
              />
            ))}
          </div>
        </div>

        <div className="detail" aria-label="Escalation detail">
          {selected ? (
            <EscalationDetail
              entry={selected}
              onOpenCase={onOpenCase}
              onResolved={() => {
                setSelectedId(null);
                refresh();
              }}
            />
          ) : (
            <div className="empty">Select an escalation from the queue.</div>
          )}
        </div>
      </div>
    </div>
  );
}

function QueueItem({
  entry,
  selected,
  onSelect,
}: {
  entry: EscalationEntry;
  selected: boolean;
  onSelect: () => void;
}) {
  const { escalation, caseData } = entry;
  const isResolved = escalation.status === "resolved";
  const ageSeconds = isResolved
    ? 0
    : (Date.now() - new Date(escalation.created_at).getTime()) / 1000;

  return (
    <button
      className={`qitem${selected ? " sel" : ""}${isResolved ? " resolved" : ""}`}
      onClick={onSelect}
      data-component-id={`esc-item-${escalation.id}`}
      aria-label={`Escalation ${escalation.id} ${escalation.reason}`}
    >
      <div className="qi-r1">
        {!isResolved && (
          <span className={`qi-age${ageSeconds > 3600 ? " hot" : ""}`}>{formatDuration(ageSeconds)}</span>
        )}
      </div>
      <div className="qi-title">{escalation.reason}</div>
      <div className="qi-sub">
        {clientDisplayName(caseData.client)} · {STEP_LABELS[caseData.current_step]}
      </div>
      <div className="qi-meta">
        {escalation.id.slice(0, 8)} · case {caseData.id.slice(0, 8)}
      </div>
      {isResolved && (
        <div className="qi-res">
          ✓ Resolved by {escalation.resolved_by} · {formatTimestamp(escalation.resolved_at)}
        </div>
      )}
    </button>
  );
}

function EscalationDetail({
  entry,
  onOpenCase,
  onResolved,
}: {
  entry: EscalationEntry;
  onOpenCase: (caseId: string) => void;
  onResolved: () => void;
}) {
  const { escalation, caseData } = entry;
  const [note, setNote] = useState("");
  const [overrideStep, setOverrideStep] = useState("");
  const [busy, setBusy] = useState<"approve" | "decline" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const allowedNext = ALLOWED_TRANSITIONS[caseData.current_step] ?? [];
  const isResolved = escalation.status === "resolved";
  const waitingSeconds = isResolved
    ? null
    : (Date.now() - new Date(escalation.created_at).getTime()) / 1000;

  async function submit(kind: "approve" | "decline") {
    if (!note.trim()) {
      setError("A resolution note is required.");
      return;
    }
    setBusy(kind);
    setError(null);
    try {
      const prefix = kind === "approve" ? "Approved: " : "Declined: ";
      await resolveEscalation(caseData.id, escalation.id, `${prefix}${note.trim()}`, overrideStep || undefined);
      setNote("");
      setOverrideStep("");
      onResolved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resolve");
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <div className="d-head">
        <div>
          <h3>{escalation.reason}</h3>
          <div className="id">
            {escalation.id} · case {caseData.id} · raised by {escalation.created_by} ·{" "}
            {formatTimestamp(escalation.created_at)}
          </div>
        </div>
        {waitingSeconds !== null && (
          <div className="sla">
            <div className="t">Waiting</div>
            <div className="v">{formatDuration(waitingSeconds)}</div>
          </div>
        )}
      </div>

      <div className="two-col">
        <section className="panel" aria-label="Client context">
          <h4>Client context</h4>
          <div className="body">
            <div className="kv">
              <span className="k">Client</span>
              <span className="v">{clientDisplayName(caseData.client)}</span>
              <span className="k">Case</span>
              <span className="v">
                {caseData.id.slice(0, 8)} · {STEP_LABELS[caseData.current_step]}
              </span>
              <span className="k">Contact</span>
              <span className="v">{caseData.client.email || "—"}</span>
              <span className="k">Latest quote</span>
              <span className="v">
                {caseData.latest_proposal ? `$${caseData.latest_proposal.price_usd.toLocaleString()}` : "—"}
              </span>
            </div>
            <button className="link" onClick={() => onOpenCase(caseData.id)} data-component-id="btn-open-case-from-esc">
              Open full case detail ↗
            </button>
          </div>
        </section>

        <section className="panel" aria-label="Escalation status">
          <h4>Status</h4>
          <div className="body">
            <div className="kv">
              <span className="k">State</span>
              <span className="v">{isResolved ? "Resolved" : "Open — thread blocked"}</span>
              <span className="k">Resolved by</span>
              <span className="v">{escalation.resolved_by || "—"}</span>
              <span className="k">Resolved at</span>
              <span className="v">{formatTimestamp(escalation.resolved_at)}</span>
            </div>
            {escalation.notes && <div className="quote" style={{ marginTop: 10 }}>{escalation.notes}</div>}
          </div>
        </section>
      </div>

      {!isResolved && (
        <section className="panel" aria-label="Resolve escalation">
          <h4>Resolve escalation</h4>
          <div className="body">
            <form className="resolve-form" data-component-id="escalation-resolve-form">
              <label htmlFor="esc-note">Resolution note (required, sent to audit trail)</label>
              <textarea
                id="esc-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={4}
                data-component-id="input-escalation-note"
              />
              <label htmlFor="esc-override">Override transition (optional)</label>
              <select
                id="esc-override"
                value={overrideStep}
                onChange={(e) => setOverrideStep(e.target.value)}
                data-component-id="select-escalation-override"
              >
                <option value="">No override</option>
                {allowedNext.map((step) => (
                  <option key={step} value={step}>
                    {STEP_LABELS[step]}
                  </option>
                ))}
              </select>
              {error && <div className="login-error">{error}</div>}
              <div className="actions">
                <button
                  className="btn primary"
                  type="button"
                  onClick={() => submit("approve")}
                  disabled={busy !== null}
                  data-component-id="btn-approve-resolve"
                >
                  {busy === "approve" ? "Approving…" : "Approve & resolve"}
                </button>
                <button
                  className="btn danger"
                  type="button"
                  onClick={() => submit("decline")}
                  disabled={busy !== null}
                  data-component-id="btn-decline-resolve"
                >
                  {busy === "decline" ? "Declining…" : "Decline & resolve"}
                </button>
                <div className="hint" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  Resolving lets the concierge continue this case.
                </div>
              </div>
            </form>
          </div>
        </section>
      )}
    </>
  );
}
