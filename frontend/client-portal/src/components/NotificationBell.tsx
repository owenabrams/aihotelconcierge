/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Lightweight in-app notification list, derived from
 * `GET /api/cases/{id}/events` (client-redacted event kinds only, per
 * `app/fast_api_app.py::list_case_events`).
 */

import { useState } from "react";
import type { ReactElement } from "react";

import type { CaseEventRecord } from "../types";

const KIND_LABELS: Record<string, string> = {
  state_transition: "Your journey moved forward",
  proposal_created: "A new proposal is ready",
  proposal_updated: "Your proposal was updated",
  client_action: "Your response was recorded",
  payment_confirmed: "Your payment was confirmed",
  reservation_locked: "Your reservation was locked in",
};

function labelFor(kind: string): string {
  return KIND_LABELS[kind] ?? kind.replace(/_/g, " ");
}

function formatTime(ts: string): string {
  try {
    return new Date(ts).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return ts;
  }
}

type NotificationBellProps = {
  events: CaseEventRecord[];
};

export function NotificationBell({ events }: NotificationBellProps): ReactElement {
  const [open, setOpen] = useState(false);
  const recent = [...events].slice(-8).reverse();

  return (
    <>
      <button
        className="notifbell"
        aria-label={`Notifications (${events.length})`}
        onClick={() => setOpen((v) => !v)}
        data-component-id="btn-notifications"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M6 17h12l-1.4-2.1A5 5 0 0 1 16 12V9a4 4 0 0 0-8 0v3c0 .9-.3 1.8-.6 2.9L6 17Z"
            stroke="#F6EFDF"
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
          <path d="M10 20a2 2 0 0 0 4 0" stroke="#F6EFDF" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
        {events.length > 0 && <span className="badge">{events.length}</span>}
      </button>
      {open && (
        <div className="notiflist" role="region" aria-label="Recent notifications">
          {recent.length === 0 && <div className="notifitem">No updates yet.</div>}
          {recent.map((event) => (
            <div className="notifitem" key={event.id}>
              <span className="time">{formatTime(event.ts)}</span>
              <span>{labelFor(event.kind)}</span>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
