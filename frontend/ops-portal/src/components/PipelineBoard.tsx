/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Professional Operations Pipeline Board & Table View.
 * Grouped by `case.current_step`, with:
 * - Interactive stage filters and active case spotlights
 * - Table / List view toggle for high-density operations
 * - Smooth scroll navigation controls for all 8 stages
 * - Pre-departure, in-trip, and post-trip card highlights
 */

import { useEffect, useRef, useState } from "react";

import { getConversionMetrics, listCases } from "../api";
import type { CasePayload, ConversionMetrics, JourneyStep } from "../types";
import { ACTIVE_STEPS, COMING_SOON_STEPS } from "../types";
import {
  checklistProgress,
  clientDisplayName,
  daysToDeparture,
  formatDuration,
  isOverdue,
  STEP_LABELS,
  tripDay,
} from "../utils";
import { KpiStrip } from "./KpiStrip";
import { MetricsWidget } from "./MetricsWidget";

const REFRESH_INTERVAL_MS = 30_000;

interface PipelineBoardProps {
  onOpenCase: (caseId: string) => void;
  companyId?: string | null;
  companyName?: string | null;
}

type StageFilterKey = "ALL" | "ACTIVE_ONLY" | "PRE_IN_POST" | "LEAD_QUOTE";

export function PipelineBoard({ onOpenCase, companyId, companyName }: PipelineBoardProps) {
  const [cases, setCases] = useState<CasePayload[] | null>(null);
  const [metrics, setMetrics] = useState<ConversionMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastRefreshed, setLastRefreshed] = useState<Date | null>(null);
  const [viewMode, setViewMode] = useState<"board" | "table">("board");
  const [stageFilter, setStageFilter] = useState<StageFilterKey>("ALL");
  const boardRef = useRef<HTMLElement | null>(null);

  async function refresh() {
    try {
      const [casesResp, metricsResp] = await Promise.all([listCases(), getConversionMetrics()]);
      setCases(casesResp.cases);
      setMetrics(metricsResp);
      setLastRefreshed(new Date());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load pipeline");
    }
  }

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, []);

  const visibleCases = companyId ? (cases ?? []).filter((c) => c.company_id === companyId) : cases ?? [];

  const casesByStep: Record<string, CasePayload[]> = {};
  for (const step of ACTIVE_STEPS) casesByStep[step] = [];
  for (const c of visibleCases) {
    (casesByStep[c.current_step] ??= []).push(c);
  }

  const scrollBoard = (delta: number) => {
    if (boardRef.current) {
      boardRef.current.scrollBy({ left: delta, behavior: "smooth" });
    }
  };

  const scrollToStep = (step: string) => {
    const el = document.getElementById(`col-${step}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    }
  };

  // Determine filtered active steps based on stage filter
  const displayedSteps = ACTIVE_STEPS.filter((step) => {
    if (stageFilter === "ACTIVE_ONLY") {
      return (casesByStep[step]?.length ?? 0) > 0;
    }
    if (stageFilter === "PRE_IN_POST") {
      return step === "PRE_DEPARTURE" || step === "IN_TRIP" || step === "POST_TRIP";
    }
    if (stageFilter === "LEAD_QUOTE") {
      return (
        step === "INQUIRY_RECEIVED" ||
        step === "QUALIFYING" ||
        step === "PROPOSAL_SENT" ||
        step === "NEGOTIATING" ||
        step === "DEPOSIT_PAID"
      );
    }
    return true;
  });

  const activeTripsCount = (casesByStep["IN_TRIP"]?.length ?? 0) + (casesByStep["PRE_DEPARTURE"]?.length ?? 0) + (casesByStep["POST_TRIP"]?.length ?? 0);

  return (
    <div className="content">
      <div className="topbar" style={{ position: "static", border: 0, padding: 0, marginBottom: 12 }}>
        <div>
          <h2>Pipeline</h2>
          <div className="sub">
            {companyName
              ? `${companyName} · cases for this outfitter · `
              : "All active cases · state confirmed by backend · "}
            {lastRefreshed ? `updated ${lastRefreshed.toLocaleTimeString()}` : "loading…"} · auto-refresh 30s
          </div>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={refresh} data-component-id="btn-refresh-pipeline">
          Refresh now
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      <KpiStrip cases={visibleCases} metrics={metrics} />

      <MetricsWidget metrics={metrics} />

      {/* Professional Pipeline Controls Bar */}
      <div className="pipeline-toolbar">
        <div className="pipeline-stage-filters">
          <button
            type="button"
            className={`stage-filter-btn ${stageFilter === "ALL" ? "active" : ""}`}
            onClick={() => setStageFilter("ALL")}
          >
            All Stages ({ACTIVE_STEPS.length})
          </button>
          <button
            type="button"
            className={`stage-filter-btn ${stageFilter === "PRE_IN_POST" ? "active" : ""}`}
            onClick={() => setStageFilter("PRE_IN_POST")}
          >
            🌍 Pre-Departure, In-Trip &amp; Post-Trip
            {activeTripsCount > 0 && <span className="active-badge">{activeTripsCount} Active</span>}
          </button>
          <button
            type="button"
            className={`stage-filter-btn ${stageFilter === "LEAD_QUOTE" ? "active" : ""}`}
            onClick={() => setStageFilter("LEAD_QUOTE")}
          >
            📋 Leads, Proposals &amp; Booking
          </button>
          <button
            type="button"
            className={`stage-filter-btn ${stageFilter === "ACTIVE_ONLY" ? "active" : ""}`}
            onClick={() => setStageFilter("ACTIVE_ONLY")}
          >
            ⚡ Focus Active Stages Only
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          {viewMode === "board" && (
            <div className="board-scroll-controls">
              <button
                type="button"
                className="scroll-nav-btn"
                onClick={() => scrollBoard(-340)}
                title="Scroll Left"
                aria-label="Scroll Left"
              >
                ‹ Scroll
              </button>
              <button
                type="button"
                className="scroll-nav-btn"
                onClick={() => scrollBoard(340)}
                title="Scroll Right to In-Trip &amp; Post-Trip"
                aria-label="Scroll Right"
              >
                Scroll to In-Trip ›
              </button>
            </div>
          )}

          <div className="view-mode-toggle">
            <button
              type="button"
              className={`view-mode-btn ${viewMode === "board" ? "active" : ""}`}
              onClick={() => setViewMode("board")}
              title="Kanban Board View"
            >
              ▦ Kanban
            </button>
            <button
              type="button"
              className={`view-mode-btn ${viewMode === "table" ? "active" : ""}`}
              onClick={() => setViewMode("table")}
              title="Operations Table View"
            >
              ☰ Table ({visibleCases.length})
            </button>
          </div>
        </div>
      </div>

      {/* Quick Jump Bar for Board View */}
      {viewMode === "board" && stageFilter === "ALL" && (
        <div className="stage-jump-strip">
          <span className="jump-strip-label">Jump to Stage:</span>
          {ACTIVE_STEPS.map((s) => {
            const count = casesByStep[s]?.length ?? 0;
            const hasCases = count > 0;
            return (
              <button
                key={s}
                type="button"
                className={`jump-strip-pill ${hasCases ? "highlight" : ""}`}
                onClick={() => scrollToStep(s)}
              >
                {hasCases && <span className="jump-pulse-dot" />}
                {STEP_LABELS[s as JourneyStep]}
                <span className="jump-count">{count}</span>
              </button>
            );
          })}
        </div>
      )}

      {cases === null ? (
        <div className="loading">Loading pipeline…</div>
      ) : visibleCases.length === 0 && companyId ? (
        <div className="loading">No cases for {companyName ?? "this outfitter"}.</div>
      ) : viewMode === "table" ? (
        /* Operations Table View */
        <div className="ops-table-container">
          <table className="ops-table">
            <thead>
              <tr>
                <th>Client Name &amp; ID</th>
                <th>Current Stage</th>
                <th>Party &amp; Budget</th>
                <th>Trip Readiness / Activity</th>
                <th>Time in State</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {visibleCases.length === 0 ? (
                <tr>
                  <td colSpan={6} style={{ textAlign: "center", padding: "24px", color: "#717171" }}>
                    No cases match the current filter.
                  </td>
                </tr>
              ) : (
                visibleCases.map((c) => {
                  const step = c.current_step as JourneyStep;
                  const partySize = c.preferences?.party_size;
                  const budget = c.preferences?.budget_usd;
                  const days = step === "PRE_DEPARTURE" ? daysToDeparture(c.travel_date) : null;
                  const tday = tripDay(c.travel_date, step);
                  const sightingCount = c.sightings?.length ?? 0;
                  const overdue = isOverdue(step, c.time_in_state_seconds);
                  const isPreOrInTrip = step === "PRE_DEPARTURE" || step === "IN_TRIP";

                  return (
                    <tr key={c.id}>
                      <td>
                        <strong style={{ fontSize: "14px", color: "#222222", display: "block" }}>
                          {clientDisplayName(c.client)}
                        </strong>
                        <span style={{ fontSize: "11px", color: "#717171", fontFamily: "var(--mono)" }}>
                          {c.id.slice(0, 10)}…
                        </span>
                      </td>
                      <td>
                        <span
                          className={`table-step-badge ${isPreOrInTrip ? "live" : ""}`}
                        >
                          {isPreOrInTrip && <span className="table-pulse-dot" />}
                          {STEP_LABELS[step]}
                        </span>
                      </td>
                      <td>
                        <span style={{ fontWeight: 600 }}>{partySize ? `${partySize} pax` : "—"}</span>
                        {budget && <div style={{ fontSize: "12px", color: "#717171" }}>${budget.toLocaleString()}</div>}
                      </td>
                      <td>
                        {step === "PRE_DEPARTURE" && (
                          <span style={{ fontSize: "12px", color: "#008489", fontWeight: 600 }}>
                            ✈ Departs in {days ?? 0}d
                          </span>
                        )}
                        {step === "IN_TRIP" && (
                          <span style={{ fontSize: "12px", color: "#16a34a", fontWeight: 600 }}>
                            🟢 {tday !== null ? `Day ${tday + 1}` : "Active"} · {sightingCount} sightings
                          </span>
                        )}
                        {step === "POST_TRIP" && (
                          <span style={{ fontSize: "12px", color: "#717171" }}>
                            {c.memoir_artifact_id ? "Memoir Ready ✓" : "Memoir Pending"}
                          </span>
                        )}
                        {!["PRE_DEPARTURE", "IN_TRIP", "POST_TRIP"].includes(step) && (
                          <span style={{ fontSize: "12px", color: "#717171" }}>
                            {c.latest_proposal ? `Proposal v${c.latest_proposal.version}` : "Initial inquiry"}
                          </span>
                        )}
                      </td>
                      <td>
                        <span style={{ color: overdue ? "#b91c1c" : "#222222", fontWeight: overdue ? 700 : 500 }}>
                          {formatDuration(c.time_in_state_seconds)}
                          {overdue && " (overdue)"}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="ops-table-btn"
                          onClick={() => onOpenCase(c.id)}
                        >
                          Open Case →
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      ) : (
        /* Kanban Board View */
        <section className="board" ref={boardRef} aria-label="Pipeline board by state">
          {displayedSteps.map((step) => (
            <PipelineColumn
              key={step}
              step={step as JourneyStep}
              cases={casesByStep[step] ?? []}
              onOpenCase={onOpenCase}
            />
          ))}
          {stageFilter === "ALL" &&
            COMING_SOON_STEPS.map((step) => (
              <div className="col soon" key={step} aria-label={`${STEP_LABELS[step as JourneyStep]} — coming soon`}>
                <div className="col-head">
                  <span className="name">{STEP_LABELS[step as JourneyStep]}</span>
                </div>
                <div className="col-body">
                  <span className="soon-label">Coming soon</span>
                </div>
              </div>
            ))}
        </section>
      )}
    </div>
  );
}

function PipelineColumn({
  step,
  cases,
  onOpenCase,
}: {
  step: JourneyStep;
  cases: CasePayload[];
  onOpenCase: (caseId: string) => void;
}) {
  const memoirDone = cases.filter((c) => c.memoir_artifact_id).length;
  const hasCases = cases.length > 0;
  const isTripStage = step === "PRE_DEPARTURE" || step === "IN_TRIP" || step === "POST_TRIP";

  return (
    <div
      id={`col-${step}`}
      className={`col ${hasCases ? "has-cases" : ""} ${isTripStage && hasCases ? "trip-stage-active" : ""}`}
    >
      <div className="col-head">
        <span className="name">
          {hasCases && <span className="col-live-indicator" />}
          {step === "POST_TRIP" && (
            <span className="col-icon" aria-hidden="true" title="Post-trip memoir">
              ✨
            </span>
          )}
          {STEP_LABELS[step]}
        </span>
        <span className={`n ${hasCases ? "n-active" : ""}`}>{cases.length}</span>
        {step === "PRE_DEPARTURE" && (
          <span className="idle-gate" title="Auto-advanced from Deposit paid once payment clears">
            ⚙ auto-advance
          </span>
        )}
      </div>

      {step === "IN_TRIP" && cases.length > 0 && (
        <div className="col-stat in-trip-stat" title="Average time in the In trip state across these cases">
          🟢 <b>{cases.length} on safari</b> · avg {formatDuration(cases.reduce((sum, c) => sum + c.time_in_state_seconds, 0) / cases.length)}
        </div>
      )}
      {step === "PRE_DEPARTURE" && cases.length > 0 && (
        <div className="col-stat" title="Cases getting ready to depart">
          ✈ <b>{cases.length} departing soon</b>
        </div>
      )}
      {step === "POST_TRIP" && cases.length > 0 && (
        <div className="col-stat posttrip" title="Cases in this column with a generated memoir PDF">
          memoir <b>{memoirDone}/{cases.length}</b> generated
        </div>
      )}

      <div className="col-body">
        {cases.map((c) => (
          <CaseCard key={c.id} caseData={c} step={step} onOpenCase={onOpenCase} />
        ))}
        {step === "PRE_DEPARTURE" && cases.length > 0 && (
          <div className="auto-note">Cases land here automatically once the deposit clears</div>
        )}
        {step === "IN_TRIP" && cases.length > 0 && (
          <div className="trip-note">Sightings stream live from the client field companion</div>
        )}
        {step === "POST_TRIP" && cases.length > 0 && (
          <div className="posttrip-note">Trip complete — memoir and campfire prompts follow</div>
        )}
      </div>
    </div>
  );
}

function CaseCard({
  caseData,
  step,
  onOpenCase,
}: {
  caseData: CasePayload;
  step: JourneyStep;
  onOpenCase: (caseId: string) => void;
}) {
  const overdue = isOverdue(step, caseData.time_in_state_seconds);
  const partySize = caseData.preferences?.party_size;
  const budget = caseData.preferences?.budget_usd;
  const days = step === "PRE_DEPARTURE" ? daysToDeparture(caseData.travel_date) : null;
  const { done, total } = checklistProgress(caseData.checklist);
  const showChecklist = step === "PRE_DEPARTURE" && total > 0;
  const tday = tripDay(caseData.travel_date, step);
  const sightingCount = caseData.sightings?.length ?? 0;
  const safariDays = caseData.preferences?.duration_days ?? null;
  const showTripDay = step === "IN_TRIP";
  const showJournal = step === "IN_TRIP";
  const journalPct = safariDays ? Math.min(100, (sightingCount / safariDays) * 100) : 0;
  const showMemoir = step === "POST_TRIP";
  const hasMemoir = Boolean(caseData.memoir_artifact_id);

  return (
    <article
      className="card"
      tabIndex={0}
      role="button"
      onClick={() => onOpenCase(caseData.id)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") onOpenCase(caseData.id);
      }}
      data-component-id={`case-card-${caseData.id}`}
      aria-label={`Case ${caseData.id} ${clientDisplayName(caseData.client)}`}
    >
      <div className="row1">
        <div>
          <div className="cname">{clientDisplayName(caseData.client)}</div>
          <div className="cid">{caseData.id.slice(0, 8)}</div>
        </div>
        {days !== null && (
          <span className="dep-pill" title="Days to departure">
            ✈ {days}d
          </span>
        )}
        {showTripDay && (
          <span className="daypill" title="Current trip day (days since departure)">
            <span className="live-dot" />
            {tday !== null ? `Day ${tday + 1}` : "On safari"}
          </span>
        )}
        {caseData.escalation_blocked && (
          <span className="esc" title="Escalation open">
            ⚑ Escalated
          </span>
        )}
      </div>
      <div className="meta">
        {partySize && <span className="tag">{partySize} pax</span>}
        {budget && <span className="tag">${budget.toLocaleString()} budget</span>}
        {caseData.latest_proposal && (
          <span className="tag">proposal v{caseData.latest_proposal.version}</span>
        )}
      </div>
      {showChecklist && (
        <div className="ready">
          <div className="rrow">
            <span className="rk">Checklist</span>
            <span className="rv">
              {done}/{total} ready
            </span>
          </div>
          <div className="meter" role="img" aria-label={`Readiness ${done} of ${total}`}>
            <span className="fill" style={{ width: `${total > 0 ? (done / total) * 100 : 0}%` }} />
          </div>
        </div>
      )}
      {showJournal && (
        <div className="jmeter">
          <div className="r">
            <span className="rk">Journal</span>
            <span className="rv">
              {sightingCount}
              {safariDays ? `/${safariDays}` : ""} entries
            </span>
          </div>
          <div
            className="bar"
            role="img"
            aria-label={`${sightingCount}${safariDays ? ` of ${safariDays}` : ""} journal entries`}
          >
            <span className="fill" style={{ width: `${journalPct}%` }} />
          </div>
        </div>
      )}
      {showMemoir && (
        <div className="mmeter">
          <div className="r">
            <span className="rk">Memoir</span>
            <span className="rv" title={hasMemoir ? "Memoir PDF generated" : "Memoir not yet generated"}>
              {hasMemoir ? `✓ v${caseData.memoir_version ?? 1}` : "pending"}
            </span>
          </div>
        </div>
      )}
      <div className="times">
        <div className="r">
          <span className="k">In state</span>
          <span className={overdue ? "v overdue" : "v"}>
            {overdue ? (
              <span className="overdue-pill">{formatDuration(caseData.time_in_state_seconds)} · overdue</span>
            ) : (
              formatDuration(caseData.time_in_state_seconds)
            )}
          </span>
        </div>
      </div>
    </article>
  );
}
