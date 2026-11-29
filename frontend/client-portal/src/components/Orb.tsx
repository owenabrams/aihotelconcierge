/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Persistent Orb concierge FAB (plan §7 Task 7). Fixed-position, rendered
 * on every view once a case exists. Visual modes are driven ONLY by real
 * data — never fabricated "AI thinking" states:
 *   - `blocked`  — `case.escalation_blocked === true` (deep-green, slow calm
 *                  pulse per the advisory-blocked mockup). Takes priority
 *                  over everything else: a blocked thread is blocked.
 *   - `streaming`— a chat turn is currently in flight (fast, bright pulse).
 *   - `tool`     — a `tool_call` frame arrived in roughly the last 2s
 *                  (shimmer ring), supplied by `useChatStream.lastToolCall`.
 *   - `error`    — an `error` frame arrived this turn; stays until the next
 *                  successful frame clears `lastError`, or until the drawer
 *                  is opened (see `App.tsx`).
 *   - `idle`     — default gold breathe.
 * The step-accent ring color is keyed by `case.current_step` and only ever
 * changes when that prop changes (i.e. after a server-confirmed
 * `case_update` or a fresh `GET /api/cases/{id}` — never optimistically).
 *
 * Orb animation core (.agents/AGENTS.md — Airbnb Minimalist + Aura Design
 * Language, orb spec modelled on https://orbs.jakubantalik.com): the
 * `thinking-orbs` canvas engine (MIT, zero-dependency, nine hand-tuned
 * dotted-orb animations, no WebGL/no filters) renders inside the existing
 * glass-morphism gold/green/grey shell instead of replacing it — the shell
 * (glow ring, step-accent color, gradient body, click target, aria-label)
 * is the same real-data-driven chrome as before; the *inner* motion is now
 * the tuned canvas animation instead of a CSS keyframe, one real state per
 * `OrbMode`:
 *   - `idle`      -> `breathing` (a ring slowly morphing — calm, waiting)
 *   - `streaming` -> `composing` (an undulating multi-band sash — a reply
 *                    is actively being written)
 *   - `tool`      -> `searching` (a scan meridian sweeps a dotted globe —
 *                    Zuri/Zaabu is looking something up)
 *   - `blocked`   -> `connecting` (a constellation wires itself — the
 *                    thread is being handed to a human specialist)
 *   - `error`     -> `solving` (bands scramble then click back — something
 *                    needs to resolve before the thread can continue)
 * `offline` skips the canvas entirely (disabled button, no motion, per the
 * existing offline mockup) since there is nothing to animate.
 */

import type { CSSProperties, ReactElement } from "react";
import { ThinkingOrb } from "thinking-orbs";
import type { OrbState } from "thinking-orbs";

import type { SafariJourneyStep } from "../types";

export type OrbMode = "idle" | "streaming" | "tool" | "blocked" | "error";

type OrbProps = {
  mode: OrbMode;
  currentStep: SafariJourneyStep;
  unread: boolean;
  open: boolean;
  onToggle: () => void;
  /** When true, render the greyed/offline orb (Phase B): chat needs a
   *  connection; the journal still works offline. Clicks are disabled. */
  offline?: boolean;
};

// Thin step-accent ring color, one per active/inert step — purely cosmetic,
// never used to infer state (that always comes from `case.current_step`
// itself, passed down as `currentStep`).
const STEP_ACCENT: Record<SafariJourneyStep, string> = {
  INQUIRY_RECEIVED: "#C08A2D",
  QUALIFYING: "#C08A2D",
  PROPOSAL_SENT: "#B4552D",
  NEGOTIATING: "#B4552D",
  DEPOSIT_PAID: "#41593C",
  PRE_DEPARTURE: "#41593C",
  IN_TRIP: "#41593C",
  POST_TRIP: "#C08A2D",
};

/** Maps each real, data-driven `OrbMode` to one of the nine tuned
 *  `thinking-orbs` canvas states. See the module doc above for the
 *  rationale behind each pairing. */
const MODE_TO_ORB_STATE: Record<OrbMode, OrbState> = {
  idle: "breathing",
  streaming: "composing",
  tool: "searching",
  blocked: "connecting",
  error: "solving",
};

/** Phase-aware label: "Zuri" (the safari concierge) in every step except
 *  POST_TRIP, where the campfire companion "Zaabu" takes over. */
function getModeLabel(mode: OrbMode, currentStep: SafariJourneyStep): string {
  if (currentStep === "POST_TRIP") {
    const zaabu: Record<OrbMode, string> = {
      idle: "Ask Zaabu",
      streaming: "Zaabu is replying…",
      tool: "Zaabu is checking…",
      blocked: "With your specialist",
      error: "Ask Zaabu",
    };
    return zaabu[mode];
  }
  const zuri: Record<OrbMode, string> = {
    idle: "Ask Zuri",
    streaming: "Zuri is replying…",
    tool: "Zuri is checking…",
    blocked: "With your specialist",
    error: "Ask Zuri",
  };
  return zuri[mode];
}

export function Orb({ mode, currentStep, unread, open, onToggle, offline = false }: OrbProps): ReactElement {
  const label = getModeLabel(mode, currentStep);
  const accent = STEP_ACCENT[currentStep];
  const orbState = MODE_TO_ORB_STATE[mode];

  const isPostTrip = currentStep === "POST_TRIP";
  const conciergeTitle = isPostTrip ? "Zaabu, your campfire companion" : "Zuri, your safari concierge";
  if (offline) {
    // Phase B: chat needs a connection — the journal keeps working offline.
    // Greyed, disabled, with an explanatory tooltip (per the offline mockup).
    return (
      <div className="orbwrap" data-orb-mode="offline">
        <div className="orb-tip" role="tooltip" id="orb-offline-tip">
          <b>Chat needs a connection</b>
          Your journal keeps working offline.
        </div>
        <button
          className="orb orb-off"
          data-component-id="fab-orb-offline"
          disabled
          aria-label={`${isPostTrip ? "Zaabu" : "Zuri"} concierge is offline — chat needs a connection, journal works offline`}
          aria-describedby="orb-offline-tip"
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true" style={{ opacity: 0.6 }}>
            <path d="M4 18c2-6 6-9 8-9s6 3 8 9" stroke="#F6EFDF" strokeWidth="2" strokeLinecap="round" />
            <circle cx="12" cy="6.5" r="2.5" fill="#F6EFDF" />
          </svg>
          <span className="slash" aria-hidden="true" />
        </button>
      </div>
    );
  }

  return (
    <div className="orbwrap" data-orb-mode={mode}>
      <button
        className={`orb orb-${mode}`}
        style={{ "--orb-step-accent": accent } as CSSProperties}
        data-component-id="btn-orb-open-concierge"
        aria-label={
          open
            ? `Close ${conciergeTitle}`
            : `Open ${conciergeTitle}${unread ? " — new message" : ""}`
        }
        aria-expanded={open}
        onClick={onToggle}
      >
        {unread && !open && <span className="unread" aria-hidden="true" />}
        <div className="orb-canvas-wrap" aria-hidden="true">
          <ThinkingOrb state={orbState} size={20} theme="light" data-component-id={`orb-canvas-${mode}`} />
        </div>
      </button>
      {!open && <span className="orblabel">{label}</span>}
    </div>
  );
}
