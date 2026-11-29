/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Website overview: current publish status + the recent revisions list with
 * publish / request-publish / rollback actions. Publishing and rollback are
 * gated on `website:publish`; Editor-tier staff see "Request publish" instead.
 * The revisions comparison/diff view is Phase 3 — Phase 1 lists rows with a
 * Restore (rollback) action for publishers.
 */

import { useCallback, useEffect, useState } from "react";

import {
  fetchWebsitePublished,
  fetchWebsiteRevisions,
  publishWebsite,
  requestWebsitePublish,
  rollbackWebsite,
  type WebsiteRevision,
  type WebsiteRevisionSummary,
} from "../../api";
import { hasPermission } from "@wanderlust/landing/roleCapabilities";

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleDateString();
}

interface WebsiteOverviewProps {
  permissions: string[];
  baseSource: "draft" | "published" | null;
  onReload: () => void;
  /** Flush any pending debounced autosave before publishing/rolling back. */
  onBeforePublish?: () => Promise<void>;
}

export function WebsiteOverview({
  permissions,
  baseSource,
  onReload,
  onBeforePublish,
}: WebsiteOverviewProps) {
  const canPublish = hasPermission(permissions, "website:publish");
  const canEdit = hasPermission(permissions, "website:edit");

  const [published, setPublished] = useState<WebsiteRevision | null>(null);
  const [revisions, setRevisions] = useState<WebsiteRevisionSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [noteVisible, setNoteVisible] = useState(false);
  const [note, setNote] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionOk, setActionOk] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pub, revs] = await Promise.all([fetchWebsitePublished(), fetchWebsiteRevisions()]);
      setPublished(pub);
      setRevisions(revs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function resetActions() {
    setActionError(null);
    setActionOk(null);
    setNoteVisible(false);
    setNote("");
  }

  async function handlePublish() {
    setBusy(true);
    resetActions();
    try {
      await onBeforePublish?.();
      await publishWebsite(note.trim() || undefined);
      setActionOk("Published successfully.");
      await load();
      onReload();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Publish failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleRequestPublish() {
    setBusy(true);
    resetActions();
    try {
      await requestWebsitePublish();
      setActionOk("Publish requested — an administrator can now review and publish.");
      await load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to request publish");
    } finally {
      setBusy(false);
    }
  }

  async function handleRollback(version: number) {
    setBusy(true);
    resetActions();
    try {
      await rollbackWebsite(version);
      setActionOk(`Rolled back to version ${version}.`);
      await load();
      onReload();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Rollback failed");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <div className="loading">Loading website overview…</div>;

  return (
    <div className="ws-overview">
      {error && <div className="error-banner">{error}</div>}

      <div className="ws-status-card admin-form-card">
        <div className="ws-status-row">
          <div>
            <div className="admin-form-card-title">Status</div>
            <div className="ws-status-lines">
              <p>
                <strong>Published:</strong>{" "}
                {published
                  ? `v${published.version} by ${published.published_by || "Unknown"} on ${formatDate(published.published_at)}`
                  : "Not published yet"}
              </p>
              <p>
                <strong>Draft:</strong>{" "}
                {baseSource === "draft"
                  ? "Editing an existing draft"
                  : baseSource === "published"
                    ? "No draft yet — edits start from the published content"
                    : "—"}
              </p>
            </div>
          </div>

          <div className="ws-status-actions">
            {canPublish ? (
              noteVisible ? (
                <div className="ws-publish-note">
                  <input
                    className="admin-form-input"
                    placeholder="Optional change note"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    disabled={busy}
                    data-component-id="inp-website-publish-note"
                  />
                  <button
                    className="admin-btn-primary"
                    onClick={handlePublish}
                    disabled={busy}
                    data-component-id="btn-website-publish-confirm"
                  >
                    {busy ? "Publishing…" : "Confirm publish"}
                  </button>
                  <button
                    className="admin-btn-ghost"
                    onClick={() => {
                      setNoteVisible(false);
                      setNote("");
                    }}
                    disabled={busy}
                    data-component-id="btn-website-publish-cancel"
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <button
                  className="admin-btn-primary"
                  onClick={() => setNoteVisible(true)}
                  disabled={busy}
                  data-component-id="btn-website-publish"
                >
                  Publish
                </button>
              )
            ) : canEdit ? (
              <button
                className="admin-btn-primary"
                onClick={handleRequestPublish}
                disabled={busy}
                data-component-id="btn-website-request-publish"
              >
                Request publish
              </button>
            ) : null}
          </div>
        </div>

        {actionError && <div className="error-banner">{actionError}</div>}
        {actionOk && <div className="ws-ok-banner">{actionOk}</div>}
      </div>

      <div className="admin-form-card">
        <div className="admin-form-card-title">Revisions</div>
        {revisions.length === 0 ? (
          <p className="admin-form-hint">No revisions yet.</p>
        ) : (
          <table className="ws-revisions-table">
            <thead>
              <tr>
                <th>Version</th>
                <th>Status</th>
                <th>Published</th>
                <th>By</th>
                <th>Note</th>
                {canPublish && <th />}
              </tr>
            </thead>
            <tbody>
              {revisions.map((r) => (
                <tr key={r.version}>
                  <td>v{r.version}</td>
                  <td>
                    <span className={`ws-badge ws-badge-${r.status}`}>{r.status}</span>
                  </td>
                  <td>{formatDate(r.published_at)}</td>
                  <td>{r.published_by || r.created_by || "—"}</td>
                  <td className="ws-note-cell">{r.change_note || ""}</td>
                  {canPublish && (
                    <td>
                      <button
                        className="admin-btn-ghost"
                        onClick={() => handleRollback(r.version)}
                        disabled={busy || r.status !== "archived"}
                        data-component-id={`btn-website-rollback-${r.version}`}
                      >
                        Restore
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
