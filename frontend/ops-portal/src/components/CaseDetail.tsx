/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Case detail: state timeline, client profile + preferences, proposal
 * versions (open tokenized URL in new tab), full event log with
 * actor/kind filters, open escalations with a resolve form (note +
 * optional override_step limited to ALLOWED_TRANSITIONS), and a manual
 * override-transition control (reason required).
 */

import { Fragment, useEffect, useRef, useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import { ApiError, addFolioCharge, caseFileUrl, deleteCase, fetchBlob, folioStatementUrl, generateMemoir, getCase, getCaseEvents, listActivePackages, markManualPayment, memoirDownloadUrl, overrideTransition, reconstructTrail, resolveEscalation, voidFolioCharge } from "../api";
import { OpsLiveMap } from "./OpsLiveMap";
import type { CaseEvent, CasePayload, ExtraChargeCategory, JourneyStep, OpsPackageOption, PaymentKind, PaymentRecord, SightingPhotoInfo, SightingRecord } from "../types";
import { ALLOWED_TRANSITIONS, JOURNEY_STEPS } from "../types";
import { checklistProgress, daysToDeparture, formatDuration, formatTimestamp, lastSightingAt, STEP_BG, STEP_COLOR, STEP_LABELS } from "../utils";

interface CaseDetailProps {
  caseId: string;
  onBack: () => void;
}

const ACTOR_FILTERS: Array<{ id: string; label: string; match: (e: CaseEvent) => boolean }> = [
  { id: "all", label: "All", match: () => true },
  { id: "agent", label: "Concierge", match: (e) => e.actor === "agent" },
  { id: "client", label: "Client", match: (e) => e.actor === "client" },
  { id: "ops", label: "Ops", match: (e) => e.actor === "ops" },
  { id: "webhook", label: "Webhook", match: (e) => e.actor === "webhook" },
  { id: "state", label: "State", match: (e) => e.kind === "state_transition" },
  { id: "escalation", label: "Escalation", match: (e) => e.kind.startsWith("escalation") },
];

// Human labels for the manual `payment_method` values (mirrors the `Literal`
// in `app/admin_schema.py::ManualPaymentRequest`). A Stripe checkout has no
// method, so `paymentProviderLabel` falls back to "Stripe".
const PAYMENT_METHOD_LABELS: Record<string, string> = {
  bank_transfer: "Bank transfer",
  cash: "Cash",
  mobile_money: "Mobile money",
  other: "Other",
};

// `amount` is in minor units (cents for USD) on both the Stripe and manual
// payment paths — divide by 100 to dollars, keeping up to 2 cents.
function formatPaymentAmount(payment: PaymentRecord): string {
  return (payment.amount / 100).toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
}

// Provider/method label for the payment section. Manual payments show the
// method the admin selected; Stripe (and any legacy record with no
// `provider`) shows "Stripe".
function paymentProviderLabel(payment: PaymentRecord): string | null {
  if (payment.provider === "manual") {
    return PAYMENT_METHOD_LABELS[payment.payment_method ?? "other"] ?? "Manual";
  }
  return "Stripe";
}

export function CaseDetail({ caseId, onBack }: CaseDetailProps) {
  const [caseData, setCaseData] = useState<CasePayload | null>(null);
  const [events, setEvents] = useState<CaseEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actorFilter, setActorFilter] = useState("all");
  // "Delete pipeline" (test/demo cleanup) -- confirmed inline before the
  // irreversible DELETE fires, since there is no undo. `deleting` disables
  // the button while the request is in flight so a slow network can't
  // double-fire it.
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function refresh() {
    try {
      const [caseResp, eventsResp] = await Promise.all([getCase(caseId), getCaseEvents(caseId)]);
      setCaseData(caseResp.case);
      setEvents(eventsResp.events);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load case");
    }
  }

  async function handleDeletePipeline() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteCase(caseId);
      onBack();
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "Failed to delete case");
      setConfirmingDelete(false);
    } finally {
      setDeleting(false);
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  if (error) {
    return (
      <div className="content">
        <button className="btn" onClick={onBack} data-component-id="btn-back-to-pipeline">
          ← Back to pipeline
        </button>
        <div className="error-banner" style={{ marginTop: 12 }}>
          {error}
        </div>
      </div>
    );
  }

  if (!caseData) {
    return <div className="loading">Loading case…</div>;
  }

  const activeFilter = ACTOR_FILTERS.find((f) => f.id === actorFilter) ?? ACTOR_FILTERS[0];
  const filteredEvents = events.filter(activeFilter.match);

  return (
    <div className="content">
      <header className="topbar" style={{ position: "static", padding: 0, border: 0, marginBottom: 14 }}>
        <div>
          <div className="crumb">
            <button onClick={onBack} data-component-id="crumb-pipeline">
              Pipeline
            </button>{" "}
            / {caseData.id.slice(0, 8)}
          </div>
          <h2>
            {caseData.client.name || caseData.client.email || "Unnamed client"}{" "}
            <span
              className="state-pill"
              style={{ background: STEP_BG[caseData.current_step], color: STEP_COLOR[caseData.current_step] }}
            >
              {STEP_LABELS[caseData.current_step]}
            </span>
            {caseData.escalation_blocked && <span className="esc-pill">⚑ Escalation open</span>}
          </h2>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={refresh} data-component-id="btn-refresh-case">
          Refresh
        </button>
        {!confirmingDelete ? (
          <button
            className="btn danger"
            onClick={() => setConfirmingDelete(true)}
            data-component-id="btn-delete-pipeline"
          >
            Delete pipeline
          </button>
        ) : (
          <span className="delete-confirm" style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Delete this pipeline permanently? This cannot be undone.</span>
            <button
              className="btn danger"
              onClick={() => void handleDeletePipeline()}
              disabled={deleting}
              data-component-id="btn-confirm-delete-pipeline"
            >
              {deleting ? "Deleting…" : "Yes, delete"}
            </button>
            <button
              className="btn"
              onClick={() => setConfirmingDelete(false)}
              disabled={deleting}
              data-component-id="btn-cancel-delete-pipeline"
            >
              Cancel
            </button>
          </span>
        )}
      </header>
      {deleteError && <div className="error-banner" style={{ marginBottom: 12 }}>{deleteError}</div>}

      <StateTimeline caseData={caseData} />

      <div className="grid">
        <div>
          <ProfilePanel caseData={caseData} />
          <OverridePanel caseData={caseData} onChanged={refresh} />
          <ManualPaymentPanel caseData={caseData} events={events} onChanged={refresh} />
        </div>

        <EventLogPanel
          events={filteredEvents}
          totalCount={events.length}
          actorFilter={actorFilter}
          onFilterChange={setActorFilter}
        />

        <div>
          <ProposalsPanel caseData={caseData} />
          {caseData.open_escalations.map((esc) => (
            <EscalationResolvePanel
              key={esc.id}
              caseId={caseData.id}
              escalation={esc}
              currentStep={caseData.current_step}
              onResolved={refresh}
            />
          ))}
          <PreDepartureReadinessPanel caseData={caseData} />
          <CaseFactsPanel caseData={caseData} />
        </div>
      </div>
      {caseData.current_step === "IN_TRIP" && (
        <OpsLiveMap caseId={caseData.id} currentStep={caseData.current_step} />
      )}
      {caseData.current_step === "POST_TRIP" && (
        <PostTripPanel caseData={caseData} events={events} onChanged={refresh} />
      )}
      {(caseData.current_step === "IN_TRIP" || (caseData.sightings?.length ?? 0) > 0) && (
        <TripJournalPanel caseData={caseData} events={events} onReconstructed={refresh} />
      )}
    </div>
  );
}

function StateTimeline({ caseData }: { caseData: CasePayload }) {
  const currentIndex = JOURNEY_STEPS.indexOf(caseData.current_step);
  return (
    <section className="timeline" aria-label="Case state timeline">
      <div className="tl-track">
        {JOURNEY_STEPS.map((step, idx) => {
          const done = idx < currentIndex;
          const now = idx === currentIndex;
          // All eight steps are real, reachable states as of Phase C (POST_TRIP
          // was the final inert placeholder). A future step is simply unreached
          // yet for this case — no "coming soon" gating remains.
          const cls = done ? "tl-step done" : now ? "tl-step now" : "tl-step";
          return (
            <div className={cls} key={step}>
              <div className="tl-node">{done ? "✓" : ""}</div>
              <div className="tl-name">{STEP_LABELS[step]}</div>
              <div className="tl-time">
                {now
                  ? `since ${formatTimestamp(caseData.step_entered_at)}`
                  : done
                    ? "" // we don't have per-step timestamps beyond step_entered_at; server is honest source
                    : "—"}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function ProfilePanel({ caseData }: { caseData: CasePayload }) {
  const prefs = caseData.preferences;
  const rawPhone = caseData.client.phone || "";
  const waDigits = rawPhone.replace(/[^0-9]/g, "");
  return (
    <section className="panel" aria-label="Client profile" style={{ marginBottom: 14 }}>
      <h3>Client profile</h3>
      <div className="body">
        <div className="prof-name">{caseData.client.name || "Unnamed"}</div>
        <div className="prof-sub">
          {caseData.id} · created {formatTimestamp(caseData.created_at)}
        </div>
        <div className="kv">
          <span className="k">Email</span>
          <span className="v">{caseData.client.email || "—"}</span>
          <span className="k">Phone</span>
          <span className="v">
            {rawPhone || "—"}
            {waDigits.length >= 7 && (
              <a
                href={`https://wa.me/${waDigits}?text=${encodeURIComponent(
                  `Hello ${caseData.client.name || "there"}, following up on your safari plan!`,
                )}`}
                target="_blank"
                rel="noreferrer"
                className="btn"
                style={{ marginLeft: 8, padding: "2px 8px", fontSize: 11.5 }}
                data-component-id="link-ops-whatsapp-client"
              >
                WhatsApp
              </a>
            )}
          </span>
          <span className="k">Country</span>
          <span className="v">{caseData.client.country || "—"}</span>
          <span className="k">Time in state</span>
          <span className="v">{formatDuration(caseData.time_in_state_seconds)}</span>
        </div>
        <div className="divider" />
        <div className="kv">
          <span className="k">Party size</span>
          <span className="v">{prefs?.party_size ?? "—"}</span>
          <span className="k">Budget</span>
          <span className="v">{prefs?.budget_usd ? `$${prefs.budget_usd.toLocaleString()}` : "—"}</span>
          <span className="k">Travel month</span>
          <span className="v">{prefs?.travel_month ?? "—"}</span>
          <span className="k">Duration</span>
          <span className="v">{prefs?.duration_days ? `${prefs.duration_days}d` : "—"}</span>
        </div>
        {prefs && prefs.interests.length > 0 && (
          <div className="pref-tags">
            {prefs.interests.map((interest) => (
              <span className="tag" key={interest}>
                {interest}
              </span>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

function ProposalsPanel({ caseData }: { caseData: CasePayload }) {
  return (
    <section className="panel" aria-label="Proposal versions" style={{ marginBottom: 14 }}>
      <h3>Proposal versions</h3>
      <div className="body">
        {caseData.proposals.length === 0 && <div className="empty">No proposals yet.</div>}
        {[...caseData.proposals].reverse().map((proposal) => {
          const isLatest = proposal.version === caseData.latest_proposal?.version;
          return (
            <div className="ver" key={proposal.version} data-component-id={`proposal-v${proposal.version}`}>
              <div className="r1">
                <span className="vname">v{proposal.version}</span>
                <span className={`badge ${isLatest ? "b-live" : "b-old"}`}>
                  {isLatest ? "Current" : "Superseded"}
                </span>
              </div>
              <div className="det">
                {proposal.booking_snapshot?.package_name
                  ? `${proposal.booking_snapshot.package_name} (${proposal.package_id})`
                  : proposal.package_id}{" "}
                · ${proposal.price_usd.toLocaleString()} · {formatTimestamp(proposal.created_at)}
              </div>
              <div className="links" style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
                <a
                  className="link"
                  href={`/api/proposals/${encodeURIComponent(caseData.id)}/${proposal.version}?t=${encodeURIComponent(proposal.token)}`}
                  target="_blank"
                  rel="noreferrer"
                  data-component-id={`link-open-proposal-v${proposal.version}`}
                >
                  Open Proposal v{proposal.version}
                </a>
                {proposal.premium_pdf_artifact_id && (
                  <a
                    className="link"
                    href={`/api/proposals/${encodeURIComponent(caseData.id)}/${proposal.version}/pdf?t=${encodeURIComponent(proposal.token)}`}
                    target="_blank"
                    rel="noreferrer"
                    download={`proposal-v${proposal.version}-${caseData.id.slice(0, 8)}.pdf`}
                    data-component-id={`link-pdf-proposal-v${proposal.version}`}
                  >
                    Download PDF
                  </a>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function CaseFactsPanel({ caseData }: { caseData: CasePayload }) {
  const folio = caseData.folio;
  return (
    <section className="panel" aria-label="Case facts">
      <h3>Case facts</h3>
      <div className="body">
        <div className="kv">
          <span className="k">Session ID</span>
          <span className="v mono">{caseData.session_id || "—"}</span>
          <span className="k">Payment</span>
          <span className="v">
            {folio && folio.paid_total_cents > 0 ? (
              <>
                ${(folio.paid_total_cents / 100).toLocaleString()} paid · Balance $
                {(folio.balance_due_cents / 100).toLocaleString()} ({folio.status.replace(/_/g, " ")})
              </>
            ) : caseData.payment ? (
              <>
                ${formatPaymentAmount(caseData.payment)} paid
                {paymentProviderLabel(caseData.payment) && (
                  <> · {paymentProviderLabel(caseData.payment)}</>
                )}
                {caseData.payment.reference && (
                  <> · ref {caseData.payment.reference}</>
                )}
              </>
            ) : (
              "Not yet paid"
            )}
          </span>
          <span className="k">Updated</span>
          <span className="v">{formatTimestamp(caseData.updated_at)}</span>
        </div>
      </div>
    </section>
  );
}

type OpsTravelDoc = NonNullable<CasePayload["travel_documents"]>[number];

function PreDepartureReadinessPanel({ caseData }: { caseData: CasePayload }) {
  const docs = caseData.travel_documents ?? [];
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [previewDoc, setPreviewDoc] = useState<OpsTravelDoc | null>(null);
  const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (previewDoc && !dlg.open) {
      dlg.showModal?.();
    } else if (!previewDoc && dlg.open) {
      dlg.close?.();
    }
  }, [previewDoc]);

  useEffect(() => {
    if (!previewDoc) {
      setPreviewBlobUrl(null);
      setPreviewLoading(false);
      setPreviewError(null);
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;
    setPreviewLoading(true);
    setPreviewError(null);
    setPreviewBlobUrl(null);
    fetchBlob(previewDoc.url)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setPreviewBlobUrl(objectUrl);
      })
      .catch((err) => {
        if (cancelled) return;
        setPreviewError(err instanceof Error ? err.message : "Could not load document preview");
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [previewDoc]);

  function handleDialogBackdropClick(e: ReactMouseEvent<HTMLDialogElement>): void {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if ("closedBy" in HTMLDialogElement.prototype) return;
    if (e.target !== dlg) return;
    const rect = dlg.getBoundingClientRect();
    const inside =
      e.clientX >= rect.left &&
      e.clientX <= rect.right &&
      e.clientY >= rect.top &&
      e.clientY <= rect.bottom;
    if (!inside) setPreviewDoc(null);
  }

  if (caseData.checklist.length === 0 && docs.length === 0) {
    return null;
  }

  const { done, total } = checklistProgress(caseData.checklist);
  const days = daysToDeparture(caseData.travel_date);

  return (
    <section className="panel" aria-label="Pre-departure readiness" style={{ marginBottom: 14 }}>
      <h3>
        Pre-departure readiness · {done}/{total} ready
      </h3>
      <div className="body">
        <div className="kv" style={{ marginBottom: 10 }}>
          <span className="k">Travel date</span>
          <span className="v">
            {caseData.travel_date ?? "Not set"}
            {days !== null && ` · ${days}d to go`}
          </span>
          <span className="k">Trip brief</span>
          <span className="v">
            {caseData.trip_brief ? (
              <>
                v{caseData.trip_brief.version} — {caseData.trip_brief.summary}{" "}
                <a
                  className="link"
                  href={caseFileUrl(caseData.trip_brief.url)}
                  target="_blank"
                  rel="noreferrer"
                  data-component-id="link-open-trip-brief"
                >
                  Open
                </a>
              </>
            ) : (
              "Not generated yet"
            )}
          </span>
        </div>
        {caseData.checklist.length > 0 && (
          <>
            <div className="divider" />
            <div className="checklist-list">
              {caseData.checklist.map((item) => (
                <div className="ci-row" key={item.key} data-component-id={`checklist-item-${item.key}`}>
                  <span className={`ci-badge ${item.status === "done" ? "ci-done" : "ci-pending"}`}>
                    {item.status === "done" ? "Done" : "Pending"}
                  </span>
                  <div className="ci-body">
                    <div className="ci-label">
                      {item.label}
                      {!item.required && <span className="ci-optional">optional</span>}
                    </div>
                    {item.note && <div className="ci-note">{item.note}</div>}
                    {item.updated_at && (
                      <div className="ci-meta">
                        updated by {item.updated_by ?? "unknown"} · {formatTimestamp(item.updated_at)}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
        {docs.length > 0 && (
          <>
            <div className="divider" />
            <div data-component-id="ops-travel-documents">
              <div style={{ fontWeight: 700, fontSize: 12, marginBottom: 8 }}>
                Uploaded Travel Documents ({docs.length})
              </div>
              <div className="checklist-list">
                {docs.map((doc) => {
                  const viewPageHref = caseFileUrl(`${doc.url}/view`);
                  const downloadHref = caseFileUrl(doc.url, { download: "1" });
                  return (
                    <div className="ci-row" key={doc.id} data-component-id={`ops-doc-${doc.id}`}>
                      <span className="ci-badge ci-done">{doc.doc_type}</span>
                      <div className="ci-body">
                        <div className="ci-label">
                          {doc.title}
                          {doc.checklist_key && (
                            <span className="ci-optional">requirement: {doc.checklist_key}</span>
                          )}
                        </div>
                        <div className="ci-meta ops-doc-actions-row">
                          <span>
                            {doc.filename || doc.content_type} · {formatTimestamp(doc.uploaded_at)}
                          </span>
                          <span className="ops-doc-links">
                            <button
                              type="button"
                              className="link ops-doc-preview-btn"
                              onClick={() => setPreviewDoc(doc)}
                              data-component-id={`btn-ops-doc-preview-${doc.id}`}
                            >
                              Preview
                            </button>
                            <a
                              className="link"
                              href={viewPageHref}
                              target="_blank"
                              rel="noreferrer"
                              data-component-id={`link-ops-doc-view-${doc.id}`}
                            >
                              View Page
                            </a>
                            <a
                              className="link"
                              href={downloadHref}
                              download={doc.filename || undefined}
                              data-component-id={`link-ops-doc-download-${doc.id}`}
                            >
                              Download
                            </a>
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </>
        )}
      </div>
      <dialog
        ref={dialogRef}
        className="ops-doc-dialog"
        closedby="any"
        aria-labelledby={`ops-doc-dlg-title-${caseData.id}`}
        onClose={() => setPreviewDoc(null)}
        onClick={handleDialogBackdropClick}
      >
        {previewDoc && (
          <div className="ops-doc-dialog-inner">
            <div className="ops-doc-dialog-head">
              <div>
                <div className="ci-badge ci-done" style={{ marginBottom: 4 }}>
                  {previewDoc.doc_type}
                </div>
                <h4 id={`ops-doc-dlg-title-${caseData.id}`} style={{ margin: 0, fontSize: 16 }}>
                  {previewDoc.title}
                </h4>
                <div className="ci-meta">
                  {previewDoc.filename || previewDoc.content_type} · {formatTimestamp(previewDoc.uploaded_at)}
                </div>
              </div>
              <button
                type="button"
                className="btn"
                onClick={() => setPreviewDoc(null)}
                aria-label="Close preview"
              >
                Close
              </button>
            </div>
            <div className="ops-doc-dialog-stage">
              {previewLoading && <div className="empty">Loading document…</div>}
              {previewError && <div className="login-error">{previewError}</div>}
              {!previewLoading && !previewError && previewBlobUrl && (
                previewDoc.content_type.startsWith("image/") ? (
                  <img src={previewBlobUrl} alt={previewDoc.title} className="ops-doc-dialog-img" />
                ) : (
                  <object
                    data={previewBlobUrl}
                    type="application/pdf"
                    aria-label={previewDoc.title}
                    className="ops-doc-dialog-pdf"
                  >
                    <iframe src={previewBlobUrl} title={previewDoc.title} className="ops-doc-dialog-pdf" />
                  </object>
                )
              )}
            </div>
            <div className="ops-doc-dialog-actions">
              <a
                className="btn"
                href={caseFileUrl(`${previewDoc.url}/view`)}
                target="_blank"
                rel="noreferrer"
              >
                Open Viewer Page
              </a>
              <a
                className="btn primary"
                href={caseFileUrl(previewDoc.url, { download: "1" })}
                download={previewDoc.filename || undefined}
              >
                Download File
              </a>
            </div>
          </div>
        )}
      </dialog>
    </section>
  );
}

function EventLogPanel({
  events,
  totalCount,
  actorFilter,
  onFilterChange,
}: {
  events: CaseEvent[];
  totalCount: number;
  actorFilter: string;
  onFilterChange: (filter: string) => void;
}) {
  return (
    <section className="panel" aria-label="Full event log">
      <div className="log-head">
        <h3>Event log · {totalCount} events</h3>
        <div className="log-filter" role="toolbar" aria-label="Filter events">
          {ACTOR_FILTERS.map((f) => (
            <button
              key={f.id}
              className={`chip${actorFilter === f.id ? " on" : ""}`}
              onClick={() => onFilterChange(f.id)}
              data-component-id={`log-filter-${f.id}`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>
      <div className="log">
        {events.length === 0 && <div className="empty">No events match this filter.</div>}
        {events.map((event) => <EventRow key={event.id} event={event} />)}
      </div>
    </section>
  );
}

function eventKindClass(event: CaseEvent): string {
  if (event.kind === "state_transition") return "k-state";
  if (event.kind.startsWith("escalation")) return "k-escal";
  if (event.actor === "webhook") return "k-webhook";
  if (event.actor === "ops") return "k-ops";
  if (event.actor === "agent") return "k-agent";
  return "k-system";
}

function EventRow({ event }: { event: CaseEvent }) {
  return (
    <div className="ev" data-component-id={`event-${event.id}`}>
      <span className="ev-time">{formatTimestamp(event.ts)}</span>
      <div className="ev-body">
        <div className="ev-title">
          {event.kind}
          <span className={`ev-kind ${eventKindClass(event)}`}>{event.actor}</span>
        </div>
        {event.detail && <div className="ev-sub">{event.detail}</div>}
      </div>
    </div>
  );
}

function EscalationResolvePanel({
  caseId,
  escalation,
  currentStep,
  onResolved,
}: {
  caseId: string;
  escalation: CasePayload["open_escalations"][number];
  currentStep: JourneyStep;
  onResolved: () => void;
}) {
  const [note, setNote] = useState("");
  const [overrideStep, setOverrideStep] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const allowedNext = ALLOWED_TRANSITIONS[currentStep] ?? [];

  async function handleResolve(e: React.FormEvent) {
    e.preventDefault();
    if (!note.trim()) {
      setError("A resolution note is required.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await resolveEscalation(caseId, escalation.id, note.trim(), overrideStep || undefined);
      setNote("");
      setOverrideStep("");
      onResolved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to resolve escalation");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" aria-label="Open escalation" style={{ marginBottom: 14 }}>
      <h3>Open escalation</h3>
      <div className="body">
        <div className="esc-box">
          <div className="t">⚑ {escalation.reason}</div>
          <div className="d">Raised by {escalation.created_by} at {formatTimestamp(escalation.created_at)}</div>
          <form className="resolve-form" onSubmit={handleResolve} data-component-id={`resolve-form-${escalation.id}`}>
            <label htmlFor={`note-${escalation.id}`}>Resolution note (required)</label>
            <textarea
              id={`note-${escalation.id}`}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              data-component-id={`input-resolution-note-${escalation.id}`}
            />
            <label htmlFor={`override-${escalation.id}`}>Override transition (optional)</label>
            <select
              id={`override-${escalation.id}`}
              value={overrideStep}
              onChange={(e) => setOverrideStep(e.target.value)}
              data-component-id={`select-override-step-${escalation.id}`}
            >
              <option value="">No override — just resolve</option>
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
                type="submit"
                disabled={busy}
                data-component-id={`btn-resolve-${escalation.id}`}
              >
                {busy ? "Resolving…" : "Resolve escalation"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </section>
  );
}

function OverridePanel({ caseData, onChanged }: { caseData: CasePayload; onChanged: () => void }) {
  const allowedNext = ALLOWED_TRANSITIONS[caseData.current_step] ?? [];
  const [toStep, setToStep] = useState<string>(allowedNext[0] ?? "");
  const [reason, setReason] = useState("");
  const [packages, setPackages] = useState<OpsPackageOption[]>([]);
  const topMatchedId =
    caseData.latest_matches?.find((m) => m.package_id)?.package_id ??
    caseData.latest_proposal?.package_id ??
    "";
  const [selectedPkgId, setSelectedPkgId] = useState<string>(topMatchedId);
  const [partySize, setPartySize] = useState<string>(
    caseData.preferences?.party_size ? String(caseData.preferences.party_size) : "2",
  );
  const [travelMonth, setTravelMonth] = useState<string>(
    caseData.preferences?.travel_month ?? "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setToStep(allowedNext[0] ?? "");
  }, [caseData.current_step]);

  useEffect(() => {
    setPartySize(caseData.preferences?.party_size ? String(caseData.preferences.party_size) : "2");
    setTravelMonth(caseData.preferences?.travel_month ?? "");
  }, [caseData.id, caseData.preferences?.party_size, caseData.preferences?.travel_month]);

  useEffect(() => {
    if (toStep !== "PROPOSAL_SENT") return;
    let cancelled = false;
    listActivePackages()
      .then((res) => {
        if (cancelled) return;
        const list = res.packages ?? [];
        setPackages(list);
        const preferred =
          (topMatchedId && list.find((p) => p.id === topMatchedId)?.id) ||
          list.find((p) => p.itinerary_status === "published")?.id ||
          list[0]?.id ||
          "";
        setSelectedPkgId((prev) => (prev && list.some((p) => p.id === prev) ? prev : preferred));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [toStep, topMatchedId]);

  async function handleOverride(e: React.FormEvent) {
    e.preventDefault();
    if (!toStep) {
      setError("Target step is required.");
      return;
    }
    const effectiveReason =
      reason.trim() || `Admin manual override to ${STEP_LABELS[toStep as JourneyStep] || toStep}`;
    setBusy(true);
    setError(null);
    try {
      const options =
        toStep === "PROPOSAL_SENT"
          ? {
              package_id: selectedPkgId || undefined,
              party_size: partySize ? Number(partySize) : undefined,
              month: travelMonth || undefined,
            }
          : undefined;
      await overrideTransition(caseData.id, toStep, effectiveReason, options);
      setReason("");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Override failed");
    } finally {
      setBusy(false);
    }
  }

  if (allowedNext.length === 0) {
    return null;
  }

  const matchedNames = (caseData.latest_matches ?? [])
    .map((m) => m.name || m.package_id)
    .filter(Boolean)
    .slice(0, 3);
  const wishlist = caseData.wishlist ?? [];

  return (
    <section className="panel" aria-label="Manual override" style={{ marginBottom: 14 }}>
      <h3>Manual override transition</h3>
      <div className="body">
        {(matchedNames.length > 0 || wishlist.length > 0 || (caseData.preferences?.interests?.length ?? 0) > 0) && (
          <div
            className="override-context-summary"
            style={{
              marginBottom: 12,
              padding: "10px 12px",
              borderRadius: 8,
              background: "#f8fafc",
              border: "1px solid #e2e8f0",
              fontSize: 12,
              lineHeight: 1.5,
            }}
            data-component-id="override-conversation-context"
          >
            <strong>Conversation context (auto-respected on override)</strong>
            {matchedNames.length > 0 && (
              <div>Top matches: {matchedNames.join(" · ")}</div>
            )}
            {(caseData.preferences?.interests?.length ?? 0) > 0 && (
              <div>Interests: {caseData.preferences!.interests.join(", ")}</div>
            )}
            {wishlist.length > 0 && (
              <div>Wish list: {wishlist.join("; ")}</div>
            )}
          </div>
        )}
        <form className="resolve-form" onSubmit={handleOverride} data-component-id="override-form">
          <label htmlFor="override-to-step">Force transition to</label>
          <select
            id="override-to-step"
            value={toStep}
            onChange={(e) => setToStep(e.target.value)}
            data-component-id="select-override-to-step"
          >
            {allowedNext.map((step) => (
              <option key={step} value={step}>
                {STEP_LABELS[step]}
              </option>
            ))}
          </select>

          {toStep === "PROPOSAL_SENT" && (
            <>
              <label htmlFor="override-package">Tailored package (matched to conversation)</label>
              <select
                id="override-package"
                value={selectedPkgId}
                onChange={(e) => setSelectedPkgId(e.target.value)}
                data-component-id="select-override-package"
              >
                {packages.length === 0 && (
                  <option value={topMatchedId}>
                    {topMatchedId ? `${topMatchedId} (conversation match)` : "Auto-resolve from conversation"}
                  </option>
                )}
                {packages.map((pkg) => (
                  <option key={pkg.id} value={pkg.id}>
                    {pkg.name} ({pkg.country || "East Africa"} · ${pkg.price_usd.toLocaleString()}/pp · {pkg.itinerary_status ?? "needs_review"})
                  </option>
                ))}
              </select>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <div>
                  <label htmlFor="override-party-size">Party size</label>
                  <input
                    id="override-party-size"
                    type="number"
                    min={1}
                    max={20}
                    value={partySize}
                    onChange={(e) => setPartySize(e.target.value)}
                    data-component-id="input-override-party-size"
                  />
                </div>
                <div>
                  <label htmlFor="override-month">Travel month (e.g. jul)</label>
                  <input
                    id="override-month"
                    type="text"
                    placeholder="jul"
                    value={travelMonth}
                    onChange={(e) => setTravelMonth(e.target.value)}
                    data-component-id="input-override-month"
                  />
                </div>
              </div>
            </>
          )}

          {toStep === "DEPOSIT_PAID" && !caseData.payment && (
            <div
              className="override-payment-hint"
              style={{
                padding: "8px 10px",
                borderRadius: 6,
                background: "#fff7ed",
                border: "1px solid #fed7aa",
                color: "#9a3412",
                fontSize: 12,
                lineHeight: 1.45,
                marginBottom: 8,
              }}
              data-component-id="override-payment-gate-hint"
            >
              Deposit requires a verified payment record. Use the Mark payment received panel below to confirm bank transfer, cash, or mobile money and advance to Pre-Departure.
            </div>
          )}

          <label htmlFor="override-reason">Reason (optional, audited)</label>
          <textarea
            id="override-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            placeholder="e.g. Guest approved by phone, manual bank wire received, expedited demo"
            data-component-id="input-override-reason"
          />
          {error && <div className="login-error">{error}</div>}
          <div className="actions">
            <button className="btn danger" type="submit" disabled={busy} data-component-id="btn-submit-override">
              {busy ? "Applying…" : "Apply override"}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}

const PAYMENT_KIND_LABELS: Record<string, string> = {
  deposit: "30% Deposit",
  balance: "Balance Installment",
  extra_settlement: "Extra Costs Settlement",
  refund: "Refund / Credit",
};

const CHARGE_CATEGORY_LABELS: Record<string, string> = {
  upgrade: "Upgrade",
  permit: "Permit",
  activity: "Excursion / Activity",
  lodge_incidentals: "Lodge Incidentals",
  transport: "Transport / Charter",
  gear_porter: "Gear & Porters",
  other: "Other",
};

function ManualPaymentPanel({
  caseData,
  events = [],
  onChanged,
}: {
  caseData: CasePayload;
  events?: CaseEvent[];
  onChanged: () => void;
}) {
  const [amount, setAmount] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("bank_transfer");
  const [paymentKind, setPaymentKind] = useState<PaymentKind>(() => {
    if (caseData.folio?.status === "balance_due_extras") return "extra_settlement";
    if (caseData.folio && caseData.folio.paid_total_cents > 0) return "balance";
    return "deposit";
  });
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [chargeCategory, setChargeCategory] = useState<ExtraChargeCategory>("lodge_incidentals");
  const [chargeTitle, setChargeTitle] = useState("");
  const [chargeDesc, setChargeDesc] = useState("");
  const [chargeAmountUsd, setChargeAmountUsd] = useState("");
  const [chargeBusy, setChargeBusy] = useState(false);
  const [chargeError, setChargeError] = useState<string | null>(null);

  const [voidingChargeId, setVoidingChargeId] = useState<string | null>(null);
  const [voidReason, setVoidReason] = useState("");

  const submittedNotices = events.filter((ev) => ev.kind === "payment_submitted");
  const latestNotice =
    submittedNotices.length > 0 ? submittedNotices[submittedNotices.length - 1] : null;
  const noticePayload = (latestNotice?.payload ?? {}) as {
    method?: string;
    kind?: PaymentKind;
    provider_label?: string;
    deposit_usd?: number;
    amount_usd?: number;
    reference?: string;
    phone_number?: string;
  };

  const eligibleSteps: JourneyStep[] = [
    "NEGOTIATING",
    "DEPOSIT_PAID",
    "PRE_DEPARTURE",
    "IN_TRIP",
    "POST_TRIP",
  ];
  if (!eligibleSteps.includes(caseData.current_step)) {
    return null;
  }

  const folio = caseData.folio;
  const balanceDueUsd = folio ? Math.round((folio.balance_due_cents / 100) * 100) / 100 : null;
  const paymentsList = folio?.payments ?? (caseData.payment ? [caseData.payment] : []);
  const chargesList = folio?.extra_charges ?? [];

  async function handleMark(e: React.FormEvent) {
    e.preventDefault();
    const parsed = Number(amount);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setError("Amount (USD) must be greater than 0.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await markManualPayment(
        caseData.id,
        parsed,
        paymentMethod,
        reference.trim() || undefined,
        notes.trim() || undefined,
        paymentKind,
      );
      setAmount("");
      setReference("");
      setNotes("");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to mark payment");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddCharge(e: React.FormEvent) {
    e.preventDefault();
    const parsed = Number(chargeAmountUsd);
    if (!chargeTitle.trim()) {
      setChargeError("Charge title is required.");
      return;
    }
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setChargeError("Extra charge amount (USD) must be greater than 0.");
      return;
    }
    setChargeBusy(true);
    setChargeError(null);
    try {
      await addFolioCharge(caseData.id, {
        category: chargeCategory,
        title: chargeTitle.trim(),
        description: chargeDesc.trim() || undefined,
        amount_usd: parsed,
      });
      setChargeTitle("");
      setChargeDesc("");
      setChargeAmountUsd("");
      onChanged();
    } catch (err) {
      setChargeError(err instanceof ApiError ? err.message : "Failed to add extra charge");
    } finally {
      setChargeBusy(false);
    }
  }

  async function handleVoidCharge(chargeId: string) {
    if (!voidReason.trim()) {
      setChargeError("Provide an audit reason to void this charge.");
      return;
    }
    setChargeBusy(true);
    setChargeError(null);
    try {
      await voidFolioCharge(caseData.id, chargeId, voidReason.trim());
      setVoidingChargeId(null);
      setVoidReason("");
      onChanged();
    } catch (err) {
      setChargeError(err instanceof ApiError ? err.message : "Failed to void charge");
    } finally {
      setChargeBusy(false);
    }
  }

  const expectedDepositUsd =
    caseData.latest_proposal?.price_usd != null
      ? Math.round(caseData.latest_proposal.price_usd * 0.3 * 100) / 100
      : null;

  return (
    <section className="panel" aria-label="Safari folio, installments, and extra costs" style={{ marginBottom: 14 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, paddingRight: 14 }}>
        <h3>Safari Folio &amp; Installments</h3>
        <div style={{ display: "flex", gap: 6 }}>
          <a
            className="btn"
            style={{ fontSize: 11.5, padding: "4px 9px" }}
            href={folioStatementUrl(caseData.id, "html")}
            target="_blank"
            rel="noopener noreferrer"
            data-component-id="link-ops-folio-statement"
          >
            Statement
          </a>
          <a
            className="btn"
            style={{ fontSize: 11.5, padding: "4px 9px" }}
            href={folioStatementUrl(caseData.id, "pdf")}
            target="_blank"
            rel="noopener noreferrer"
            data-component-id="link-ops-folio-pdf"
          >
            PDF Receipt
          </a>
        </div>
      </div>

      <div className="body">
        {folio && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(4, minmax(0, 1fr))",
              gap: 8,
              marginBottom: 12,
            }}
            data-component-id="ops-folio-kpis"
          >
            <div style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #e5ded0", background: "#faf8f5" }}>
              <div style={{ fontSize: 10.5, fontWeight: 700, color: "#6b614e", textTransform: "uppercase" }}>Package</div>
              <div style={{ fontSize: 14, fontWeight: 700 }}>${(folio.package_total_cents / 100).toLocaleString()}</div>
            </div>
            <div style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #e5ded0", background: "#faf8f5" }}>
              <div style={{ fontSize: 10.5, fontWeight: 700, color: "#6b614e", textTransform: "uppercase" }}>Extras</div>
              <div style={{ fontSize: 14, fontWeight: 700 }}>${(folio.extras_total_cents / 100).toLocaleString()}</div>
            </div>
            <div style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #bbf7d0", background: "#f0fdf4" }}>
              <div style={{ fontSize: 10.5, fontWeight: 700, color: "#166534", textTransform: "uppercase" }}>Paid</div>
              <div style={{ fontSize: 14, fontWeight: 700, color: "#166534" }}>${(folio.paid_total_cents / 100).toLocaleString()}</div>
            </div>
            <div
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                border: folio.balance_due_cents > 0 ? "1px solid #fbc4cd" : "1px solid #bbf7d0",
                background: folio.balance_due_cents > 0 ? "#fff1f3" : "#f0fdf4",
              }}
            >
              <div style={{ fontSize: 10.5, fontWeight: 700, color: folio.balance_due_cents > 0 ? "#b42338" : "#166534", textTransform: "uppercase" }}>
                Balance Due
              </div>
              <div style={{ fontSize: 14, fontWeight: 800, color: folio.balance_due_cents > 0 ? "#d93b50" : "#166534" }}>
                ${(folio.balance_due_cents / 100).toLocaleString()}
              </div>
            </div>
          </div>
        )}

        {latestNotice && (
          <div
            data-component-id="banner-ops-payment-submitted"
            style={{
              padding: "9px 11px",
              marginBottom: 10,
              borderRadius: 8,
              background: "#fffbeb",
              border: "1px solid #f59e0b",
              fontSize: 12.5,
              lineHeight: 1.45,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <strong>Client payment notice pending verification</strong>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  const noticedAmt = noticePayload.amount_usd ?? noticePayload.deposit_usd;
                  if (noticedAmt) setAmount(String(noticedAmt));
                  if (noticePayload.method && PAYMENT_METHOD_LABELS[noticePayload.method]) {
                    setPaymentMethod(noticePayload.method);
                  }
                  if (noticePayload.kind) setPaymentKind(noticePayload.kind);
                  if (noticePayload.reference) setReference(noticePayload.reference);
                }}
                data-component-id="btn-prefill-payment-notice"
              >
                Prefill notice
              </button>
            </div>
            <div>{latestNotice.detail}</div>
          </div>
        )}

        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 10,
          }}
        >
          {expectedDepositUsd != null && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setAmount(String(expectedDepositUsd));
                setPaymentKind("deposit");
              }}
              data-component-id="btn-fill-expected-deposit"
            >
              Use 30% deposit (${expectedDepositUsd.toLocaleString()})
            </button>
          )}
          {balanceDueUsd != null && balanceDueUsd > 0 && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setAmount(String(balanceDueUsd));
                setPaymentKind(folio?.status === "balance_due_extras" ? "extra_settlement" : "balance");
              }}
              data-component-id="btn-fill-remaining-balance"
            >
              Fill remaining balance (${balanceDueUsd.toLocaleString()})
            </button>
          )}
        </div>

        <form className="resolve-form" onSubmit={handleMark} data-component-id="manual-payment-form">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <label htmlFor="manual-payment-amount">Amount paid (USD)</label>
              <input
                id="manual-payment-amount"
                type="number"
                min="0"
                step="0.01"
                inputMode="decimal"
                placeholder={balanceDueUsd != null && balanceDueUsd > 0 ? String(balanceDueUsd) : expectedDepositUsd != null ? String(expectedDepositUsd) : "485.50"}
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                data-component-id="input-manual-payment-amount"
              />
            </div>
            <div>
              <label htmlFor="manual-payment-kind">Installment kind</label>
              <select
                id="manual-payment-kind"
                value={paymentKind}
                onChange={(e) => setPaymentKind(e.target.value as PaymentKind)}
                data-component-id="select-manual-payment-kind"
              >
                <option value="deposit">30% Deposit</option>
                <option value="balance">Balance installment</option>
                <option value="extra_settlement">Extra costs settlement</option>
              </select>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <label htmlFor="manual-payment-method">Payment method</label>
              <select
                id="manual-payment-method"
                value={paymentMethod}
                onChange={(e) => setPaymentMethod(e.target.value)}
                data-component-id="select-manual-payment-method"
              >
                <option value="bank_transfer">Bank transfer</option>
                <option value="cash">Cash</option>
                <option value="mobile_money">Mobile money</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div>
              <label htmlFor="manual-payment-reference">Reference (optional)</label>
              <input
                id="manual-payment-reference"
                type="text"
                placeholder="Bank / MoMo transaction ref"
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                data-component-id="input-manual-payment-reference"
              />
            </div>
          </div>

          <label htmlFor="manual-payment-notes">Notes (optional)</label>
          <textarea
            id="manual-payment-notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={2}
            data-component-id="input-manual-payment-notes"
          />

          {error && <div className="login-error">{error}</div>}

          <div className="actions">
            <button className="btn primary" type="submit" disabled={busy} data-component-id="btn-submit-manual-payment">
              {busy ? "Recording..." : "Mark payment received"}
            </button>
          </div>
        </form>

        {paymentsList.length > 0 && (
          <div style={{ marginTop: 14, borderTop: "1px solid #e5ded0", paddingTop: 10 }}>
            <strong style={{ fontSize: 12, textTransform: "uppercase", color: "#6b614e" }}>
              Installments recorded ({paymentsList.length})
            </strong>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
              {paymentsList.map((p, i) => (
                <div
                  key={p.id ?? p.event_id ?? i}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    fontSize: 12.5,
                    padding: "6px 8px",
                    borderRadius: 6,
                    background: "#faf8f5",
                    border: "1px solid #ece5d8",
                  }}
                >
                  <div>
                    <strong>{PAYMENT_KIND_LABELS[p.kind ?? "deposit"] ?? "Payment"}</strong> ·{" "}
                    {paymentProviderLabel(p)}
                    {p.reference ? ` · Ref ${p.reference}` : ""}
                  </div>
                  <strong>${formatPaymentAmount(p)}</strong>
                </div>
              ))}
            </div>
          </div>
        )}

        <div style={{ marginTop: 14, borderTop: "1px solid #e5ded0", paddingTop: 12 }}>
          <strong style={{ fontSize: 12, textTransform: "uppercase", color: "#6b614e" }}>
            Extra Costs &amp; Add-Ons ({chargesList.length})
          </strong>

          {chargesList.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8, marginBottom: 10 }}>
              {chargesList.map((chg) => (
                <div
                  key={chg.id}
                  style={{
                    padding: "8px 10px",
                    borderRadius: 8,
                    border: "1px solid #e5ded0",
                    background: chg.status === "voided" ? "#f5f4f0" : "#ffffff",
                    fontSize: 12.5,
                  }}
                  data-component-id={`ops-extra-charge-${chg.id}`}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                    <div>
                      <span
                        style={{
                          fontSize: 10.5,
                          fontWeight: 700,
                          padding: "1px 6px",
                          borderRadius: 999,
                          background: "#f2ede2",
                          marginRight: 6,
                        }}
                      >
                        {CHARGE_CATEGORY_LABELS[chg.category] ?? chg.category}
                      </span>
                      <strong style={{ textDecoration: chg.status === "voided" ? "line-through" : "none" }}>
                        {chg.title}
                      </strong>
                      {chg.description && <div className="muted" style={{ fontSize: 11.5 }}>{chg.description}</div>}
                      {chg.status === "voided" && chg.void_reason && (
                        <div className="muted" style={{ fontSize: 11.5 }}>Voided: {chg.void_reason}</div>
                      )}
                    </div>
                    <div style={{ textAlign: "right", flexShrink: 0 }}>
                      <strong style={{ textDecoration: chg.status === "voided" ? "line-through" : "none" }}>
                        ${(chg.amount_cents / 100).toLocaleString()}
                      </strong>
                      <div style={{ fontSize: 11, textTransform: "uppercase", fontWeight: 700, color: chg.status === "settled" ? "#166534" : chg.status === "open" ? "#9a5508" : "#6b665d" }}>
                        {chg.status}
                      </div>
                      {chg.status !== "voided" && voidingChargeId !== chg.id && (
                        <button
                          type="button"
                          className="btn"
                          style={{ marginTop: 4, fontSize: 11, padding: "2px 7px" }}
                          onClick={() => {
                            setVoidingChargeId(chg.id);
                            setVoidReason("");
                          }}
                          data-component-id={`btn-ops-void-charge-${chg.id}`}
                        >
                          Void / Waive
                        </button>
                      )}
                    </div>
                  </div>
                  {voidingChargeId === chg.id && (
                    <div style={{ marginTop: 8, display: "flex", gap: 6, alignItems: "center" }}>
                      <input
                        type="text"
                        placeholder="Required audit reason to void"
                        value={voidReason}
                        onChange={(e) => setVoidReason(e.target.value)}
                        style={{ flex: 1 }}
                      />
                      <button
                        type="button"
                        className="btn danger"
                        disabled={chargeBusy}
                        onClick={() => void handleVoidCharge(chg.id)}
                        data-component-id={`btn-ops-confirm-void-${chg.id}`}
                      >
                        Confirm void
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => setVoidingChargeId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          <form className="resolve-form" onSubmit={handleAddCharge} data-component-id="ops-add-charge-form" style={{ marginTop: 8 }}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <div>
                <label htmlFor="ops-charge-category">Category</label>
                <select
                  id="ops-charge-category"
                  value={chargeCategory}
                  onChange={(e) => setChargeCategory(e.target.value as ExtraChargeCategory)}
                >
                  <option value="lodge_incidentals">Lodge incidentals</option>
                  <option value="permit">Permit</option>
                  <option value="gear_porter">Gear &amp; porters</option>
                  <option value="upgrade">Upgrade</option>
                  <option value="activity">Excursion / activity</option>
                  <option value="transport">Transport / charter</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label htmlFor="ops-charge-amount">Amount (USD)</label>
                <input
                  id="ops-charge-amount"
                  type="number"
                  min="1"
                  step="0.01"
                  placeholder="280"
                  value={chargeAmountUsd}
                  onChange={(e) => setChargeAmountUsd(e.target.value)}
                  data-component-id="input-ops-charge-amount"
                />
              </div>
            </div>
            <label htmlFor="ops-charge-title">Extra cost title</label>
            <input
              id="ops-charge-title"
              type="text"
              placeholder="e.g. Hot-air balloon flight or Emergency porter hire"
              value={chargeTitle}
              onChange={(e) => setChargeTitle(e.target.value)}
              data-component-id="input-ops-charge-title"
            />
            <label htmlFor="ops-charge-desc">Notes / description (optional)</label>
            <input
              id="ops-charge-desc"
              type="text"
              placeholder="Lodge desk invoice or permit ref"
              value={chargeDesc}
              onChange={(e) => setChargeDesc(e.target.value)}
            />
            {chargeError && <div className="login-error">{chargeError}</div>}
            <div className="actions">
              <button className="btn" type="submit" disabled={chargeBusy} data-component-id="btn-ops-add-charge">
                {chargeBusy ? "Adding..." : "Add extra cost to folio"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Post-trip summary (Phase C) — rendered under the detail grid for POST_TRIP
// cases. Shows the trip-end date, memoir status (generated w/ version + a PDF
// download link, or pending with a staff "Generate memoir" action that POSTs
// the gated route and refetches the authoritative payload), a campfire-prompts
// placeholder (Task 34 not yet built), a sightings summary, and the
// `trip_ended` audit event when present. Every value is server-sourced; absent
// fields fall back to honest "Not recorded" / "Memoir pending" states.
// ---------------------------------------------------------------------------

/** Extract the client's submitted star rating from the event feed, or `null`.
 *  The `rating_submitted` event carries `{stars, comment}` in its `payload`
 *  (structured) and as a JSON string in `detail`; `payload` is preferred and
 *  `detail` is parsed as a fallback for events persisted before `payload`. */
function extractRating(events: CaseEvent[]): { stars: number; comment: string | null } | null {
  const event = events.find((e) => e.kind === "rating_submitted");
  if (!event) return null;
  let stars: number | null = null;
  let comment: string | null = null;
  const p = event.payload;
  if (typeof p?.stars === "number") stars = p.stars;
  if (typeof p?.comment === "string") comment = p.comment;
  if ((stars === null || comment === null) && event.detail) {
    try {
      const d = JSON.parse(event.detail) as { stars?: unknown; comment?: unknown };
      if (stars === null && typeof d.stars === "number") stars = d.stars;
      if (comment === null && typeof d.comment === "string") comment = d.comment;
    } catch {
      // detail wasn't JSON — ignore; payload already covered it when present.
    }
  }
  if (stars === null) return null;
  return { stars, comment: comment ?? null };
}

function PostTripPanel({
  caseData,
  events,
  onChanged,
}: {
  caseData: CasePayload;
  events: CaseEvent[];
  onChanged: () => void;
}) {
  const sightings = caseData.sightings ?? [];
  const sightingCount = sightings.length;
  const hasMemoir = Boolean(caseData.memoir_artifact_id);
  const memoirVersion = caseData.memoir_version ?? 1;
  const tripEndedEvent = events.find((e) => e.kind === "trip_ended");
  const rating = extractRating(events);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleGenerate() {
    setBusy(true);
    setError(null);
    try {
      await generateMemoir(caseData.id);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to generate memoir");
    } finally {
      setBusy(false);
    }
  }

  // The data model has no structured `species` field per sighting, so the
  // closest honest "what they saw" summary is the per-entry note (where the
  // client records the sighting). Show the count plus a short list of note
  // excerpts; the full entries live in the trip journal below.
  const noteExcerpts = sightings
    .map((s) => s.note?.trim())
    .filter((n): n is string => Boolean(n))
    .slice(0, 5);

  return (
    <section className="posttrip" aria-label="Post-trip summary" data-component-id="panel-post-trip">
      <div className="posttrip-head">
        <div className="posttrip-title">Post-trip</div>
        <span className="posttrip-pill">
          ✨ {hasMemoir ? `Memoir v${memoirVersion}` : "Memoir pending"}
        </span>
      </div>
      <div className="posttrip-body">
        <div className="kv" style={{ marginBottom: 10 }}>
          <span className="k">Trip ended</span>
          <span className="v">
            {caseData.trip_ended_at ? formatTimestamp(caseData.trip_ended_at) : "Not recorded"}
          </span>
          <span className="k">Memoir</span>
          <span className="v">
            {hasMemoir ? (
              <>
                ✓ Memoir generated (v{memoirVersion}){" "}
                {/* Same-origin PDF link. `GET /api/cases/{id}/memoir` is
                    bearer-gated; a new tab carries no Authorization header, so
                    `memoirDownloadUrl` passes the staff token as a `?token=`
                    query param. Resolves without a login prompt only while
                    `AUTH_DISABLED=true` (dev/demo) — same limitation as the
                    trip-brief "Open ↗" link above. */}
                <a
                  className="link"
                  href={memoirDownloadUrl(caseData.id)}
                  target="_blank"
                  rel="noreferrer"
                  data-component-id="link-download-memoir"
                >
                  Download PDF ↗
                </a>
              </>
            ) : (
              "Memoir pending"
            )}
          </span>
        </div>

        {!hasMemoir && (
          <div className="posttrip-action">
            <button
              className="btn amber"
              onClick={handleGenerate}
              disabled={busy}
              data-component-id="btn-generate-memoir"
              title="Generate the memoir PDF (staff only)"
            >
              {busy ? "Generating…" : "Generate memoir"}
            </button>
            {error && <span className="login-error" style={{ marginTop: 0 }}>{error}</span>}
          </div>
        )}

        <div className="divider" />

        <div className="posttrip-block">
          <div className="posttrip-block-h">Sightings summary</div>
          <div className="posttrip-summary">
            {sightingCount > 0 ? (
              <>
                {sightingCount} sighting{sightingCount === 1 ? "" : "s"} recorded
                <ul className="sighting-notes">
                  {noteExcerpts.map((note, i) => (
                    <li key={i}>{note.length > 80 ? `${note.slice(0, 80)}…` : note}</li>
                  ))}
                  {sightings.length > noteExcerpts.length && (
                    <li className="more">
                      +{sightings.length - noteExcerpts.length} more — see trip journal
                    </li>
                  )}
                </ul>
              </>
            ) : (
              <span className="muted">No sightings recorded.</span>
            )}
          </div>
        </div>

        <div className="posttrip-block">
          <div className="posttrip-block-h">Client rating</div>
          <div className="posttrip-summary">
            {rating ? (
              <>
                <div className="rating-display">
                  <span className="rating-stars" aria-label={`Rated ${rating.stars} of 5`}>
                    {[1, 2, 3, 4, 5].map((n) => (
                      <span key={n} className={n <= rating.stars ? "star on" : "star"} aria-hidden="true">
                        ★
                      </span>
                    ))}
                  </span>
                  <span className="rating-score">{rating.stars}/5</span>
                </div>
                {rating.comment && <p className="rating-comment">{rating.comment}</p>}
              </>
            ) : (
              <span className="muted">No rating submitted yet.</span>
            )}
          </div>
        </div>

        <div className="posttrip-block">
          <div className="posttrip-block-h">Post-trip engagement</div>
          <div className="posttrip-summary">
            {hasMemoir ? (
              <p className="muted" style={{ margin: 0, fontSize: "12.5px", lineHeight: 1.5 }}>
                The client is in the Zaabu campfire phase. Memoir v{memoirVersion} has been
                generated from {sightingCount} sighting{sightingCount === 1 ? "" : "s"} and chat
                history. Campfire prompts are delivered on a schedule (2h → 24h → 3d → 7d → 30d)
                with Zaabu.
              </p>
            ) : (
              <p className="muted" style={{ margin: 0, fontSize: "12.5px", lineHeight: 1.5 }}>
                Post-trip follow-up begins once the memoir is generated. Campfire prompts
                (2h → 24h → 3d → 7d → 30d) will be delivered by Zaabu on schedule.
              </p>
            )}
          </div>
        </div>

        {tripEndedEvent && (
          <div className="posttrip-block">
            <div className="posttrip-block-h">Trip-ended event</div>
            <div className="posttrip-event">
              <span className="ev-time">{formatTimestamp(tripEndedEvent.ts)}</span>
              <span className="posttrip-event-kind">{tripEndedEvent.kind}</span>
              {tripEndedEvent.detail && <span className="muted">{tripEndedEvent.detail}</span>}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Trip journal (Phase B §9) — read-only panel rendered under the detail grid
// for IN_TRIP cases. Sightings (the client's append-only journal, newest-first
// per day) render with a bearer-gated photo thumbnail, location-source chip,
// and an amber discrepancy warning when client GPS and photo EXIF disagree.
// `trail_reconstructed` events from the case-events feed render as muted
// "reconstructed from itinerary" cards beneath the real sightings for the
// same day. "Reconstruct trail" POSTs the staff-gated route and refetches.
// ---------------------------------------------------------------------------

type JournalEntry =
  | { kind: "sighting"; date: string; ts: string; sighting: SightingRecord }
  | { kind: "recon"; date: string; ts: string; event: CaseEvent };

interface JournalGroup {
  date: string;
  entries: JournalEntry[];
}

function sightingDate(s: SightingRecord): string {
  return s.captured_at.slice(0, 10);
}

function reconDate(event: CaseEvent): string {
  const d = event.payload.date;
  return typeof d === "string" && d.length >= 10 ? d.slice(0, 10) : event.ts.slice(0, 10);
}

// Merge sightings + reconstructed events into day groups, newest day first.
// Within a day, real sightings render above reconstructions (plan §6); within
// each kind, newest first.
function buildJournalGroups(sightings: SightingRecord[], reconEvents: CaseEvent[]): JournalGroup[] {
  const byDate = new Map<string, JournalEntry[]>();
  const bucket = (date: string): JournalEntry[] => {
    let list = byDate.get(date);
    if (!list) {
      list = [];
      byDate.set(date, list);
    }
    return list;
  };
  for (const s of sightings) {
    const date = sightingDate(s);
    bucket(date).push({ kind: "sighting", date, ts: s.captured_at, sighting: s });
  }
  for (const e of reconEvents) {
    const date = reconDate(e);
    bucket(date).push({ kind: "recon", date, ts: e.ts, event: e });
  }
  return Array.from(byDate.entries())
    .map(([date, entries]) => ({
      date,
      entries: entries.sort((a, b) => {
        if (a.kind !== b.kind) return a.kind === "sighting" ? -1 : 1;
        return b.ts.localeCompare(a.ts);
      }),
    }))
    .sort((a, b) => b.date.localeCompare(a.date));
}

// 1-based day number for a journal date relative to `travel_date` (Day 1 =
// departure day), or null when there is no travel_date or the date predates it.
function dayNumber(dateStr: string, travelDate: string | null): number | null {
  if (!travelDate) return null;
  const start = new Date(`${travelDate}T00:00:00Z`);
  const d = new Date(`${dateStr}T00:00:00Z`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(d.getTime())) return null;
  const diff = Math.round((d.getTime() - start.getTime()) / 86_400_000) + 1;
  return diff >= 1 ? diff : null;
}

function formatDayLabel(dateStr: string): string {
  const d = new Date(`${dateStr}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return dateStr;
  const weekday = d.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
  const month = d.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
  return `${weekday} ${d.getUTCDate()} ${month}`;
}

function isTodayUtc(dateStr: string): boolean {
  const now = new Date();
  const today = `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}-${String(
    now.getUTCDate(),
  ).padStart(2, "0")}`;
  return dateStr === today;
}

function formatCoord(lat: number | null, lng: number | null): string | null {
  if (lat === null || lng === null) return null;
  const latH = lat >= 0 ? "N" : "S";
  const lngH = lng >= 0 ? "E" : "W";
  return `${latH} ${Math.abs(lat).toFixed(2)}° ${lngH} ${Math.abs(lng).toFixed(2)}°`;
}

function locationSourceLabel(source: SightingRecord["location_source"]): string {
  switch (source) {
    case "client_gps":
      return "Client GPS";
    case "exif":
      return "From photo EXIF";
    case "none":
      return "No location";
  }
}

function srcChipClass(source: SightingRecord["location_source"]): string {
  switch (source) {
    case "client_gps":
      return "gps";
    case "exif":
      return "exif";
    case "none":
      return "none";
  }
}

// `<img src>` cannot carry the staff Authorization header, so the thumbnail
// fetches the gated photo bytes via `fetchBlob` and renders an object URL
// (revoked on unmount/URL change). A failed/missing photo leaves a placeholder
// — the journal stays readable without the image.
function SightingThumb({ photo, alt }: { photo: SightingPhotoInfo; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const url = photo.has_photo ? photo.url : null;
  useEffect(() => {
    if (!url) {
      setSrc(null);
      return;
    }
    let objectUrl: string | null = null;
    let cancelled = false;
    fetchBlob(url)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => {
        // Photo missing or fetch failed (404 / auth) — leave the placeholder.
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  return (
    <div className="sthumb">
      {src ? (
        <img src={src} alt={alt} />
      ) : url ? (
        <div className="sthumb-ph">loading…</div>
      ) : (
        <div className="sthumb-ph">no photo</div>
      )}
    </div>
  );
}

function SightingRow({ sighting }: { sighting: SightingRecord }) {
  const coord = formatCoord(sighting.lat, sighting.lng);
  return (
    <div className="srow" data-component-id={`journal-row-${sighting.id}`}>
      <SightingThumb photo={sighting.photo} alt="Sighting photo" />
      <div className="sbody">
        <p className="note">{sighting.note || "(no note)"}</p>
        <div className="meta">
          <span className="stime">{formatTimestamp(sighting.captured_at)}</span>
          <span className={`srcchip ${srcChipClass(sighting.location_source)}`}>
            {locationSourceLabel(sighting.location_source)}
          </span>
          {coord && <span className="coord">{coord}</span>}
          <span className="by">{sighting.recorded_by}</span>
        </div>
        {sighting.location_discrepancy && (
          <div
            className="disc"
            role="alert"
            title="Client GPS and photo EXIF disagree — review before sharing"
            data-component-id={`journal-disc-${sighting.id}`}
          >
            <span className="disc-icon" aria-hidden="true">
              ⚠
            </span>
            <span>
              <b>GPS mismatch</b> — client GPS and photo EXIF disagree. Review before sharing.
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function ReconRow({ event }: { event: CaseEvent }) {
  const p = event.payload;
  const park = typeof p.park === "string" ? p.park : null;
  const lodge = typeof p.lodge_name === "string" ? p.lodge_name : null;
  const where = [park, lodge].filter(Boolean).join(" · ");
  return (
    <div className="srow recon" data-component-id={`journal-row-recon-${event.id}`}>
      <div className="sthumb" aria-label="No photo — itinerary placeholder" />
      <div className="sbody">
        <span className="recon-tag">Reconstructed from itinerary</span>
        <p className="note">No entry was recorded this day{where ? ` — planned at ${where}` : ""}.</p>
        <div className="meta">
          <span className="stime">{formatTimestamp(event.ts)}</span>
          <span className="srcchip itin">Itinerary</span>
          <span className="by">auto · trail_reconstructed</span>
        </div>
      </div>
    </div>
  );
}

function TripJournalPanel({
  caseData,
  events,
  onReconstructed,
}: {
  caseData: CasePayload;
  events: CaseEvent[];
  onReconstructed: () => void;
}) {
  const sightings = caseData.sightings ?? [];
  const reconEvents = events.filter((e) => e.kind === "trail_reconstructed");
  const count = sightings.length;
  const lastAt = lastSightingAt(sightings);
  const travelDate = caseData.travel_date;

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

  async function handleReconstruct() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const resp = await reconstructTrail(caseData.id);
      const n = resp.reconstructed.length;
      setResult(
        n > 0
          ? `Filled ${n} journal gap${n > 1 ? "s" : ""} from the itinerary.`
          : "No new gaps to fill — the trail is up to date.",
      );
      onReconstructed();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reconstruct failed");
    } finally {
      setBusy(false);
    }
  }

  const groups = buildJournalGroups(sightings, reconEvents);

  return (
    <section className="journal" aria-label="Trip journal" data-component-id="panel-trip-journal">
      <div className="jhead">
        <div className="title">Trip journal</div>
        <span className="countpill" data-component-id="chip-sighting-count">
          {count} sighting{count === 1 ? "" : "s"}
        </span>
        <span className="last">
          {lastAt ? (
            <>
              last entry <b>{formatTimestamp(lastAt)}</b>
            </>
          ) : (
            "no entries yet"
          )}
        </span>
        <span className="spacer" />
        <button
          className="btn amber"
          onClick={handleReconstruct}
          disabled={busy}
          data-component-id="btn-reconstruct-trail"
          title="Fill journal gaps from the booked itinerary and photo EXIF"
        >
          {busy ? "Reconstructing…" : "Reconstruct trail"}
        </button>
      </div>
      <div className="jbody">
        {error && <div className="journal-error">{error}</div>}
        {result && (
          <div className="trip-note" style={{ textAlign: "left", padding: "4px 0 8px" }}>
            {result}
          </div>
        )}
        {groups.length === 0 && !busy && (
          <div className="journal-empty">
            No sightings yet. The client's field companion will stream entries here as they sync.
          </div>
        )}
        {groups.map((group) => {
          const num = dayNumber(group.date, travelDate);
          const today = isTodayUtc(group.date);
          return (
            <Fragment key={group.date}>
              <div className="jday">
                {today && <span className="live">● Today</span>}
                {num !== null ? `Day ${num}` : "Reconstructed"} · {formatDayLabel(group.date)}
              </div>
              {group.entries.map((entry) =>
                entry.kind === "sighting" ? (
                  <SightingRow key={`s-${entry.sighting.id}`} sighting={entry.sighting} />
                ) : (
                  <ReconRow key={`r-${entry.event.id}`} event={entry.event} />
                ),
              )}
            </Fragment>
          );
        })}
      </div>
    </section>
  );
}
