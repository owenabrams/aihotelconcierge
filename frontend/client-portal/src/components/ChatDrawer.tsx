/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Orb chat drawer (plan §7 Task 7): the bottom-sheet chat UI opened by the
 * Orb FAB. Content (messages, input, escalation-hold banner, error
 * rendering) is ported from the old full-page `ChatView`; only the layout
 * changed — it now floats as a 75%-height sheet over whatever main view is
 * behind it instead of being the whole page.
 */

import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { ReactElement } from "react";
import { ThinkingOrb } from "thinking-orbs";

import { createVideoCall, type VideoCallResponse } from "../api";
import { speechReducer } from "../lib/speech";
import { canStartSafariTrip } from "../lib/tripReadiness";
import type { ChatMessage } from "../hooks/useChatStream";
import type { PackageMatchSummary, SafariCase, Sage2ExtractionFrame, WhatToExpect } from "../types";
import type { OrbMode } from "./Orb";
import { PackageCompare } from "./PackageCompare";
import { Sage2ChipInspector } from "./Sage2ChipInspector";
import { VideoCall } from "./VideoCall";
import { WishListPanel } from "./WishListPanel";

/** Same real-data -> tuned-canvas-state mapping used by the FAB itself
 *  (see Orb.tsx module doc) — kept in sync so the mini avatar next to
 *  agent bubbles and the "is typing" indicator read as the same concierge
 *  identity as the orb the client already tapped to open this drawer. */
const MODE_TO_ORB_STATE = {
  idle: "breathing",
  streaming: "composing",
  tool: "searching",
  blocked: "connecting",
  error: "solving",
} as const;

type ChatDrawerProps = {
  open: boolean;
  onClose: () => void;
  safariCase: SafariCase;
  mode: OrbMode;
  contextLabel: string;
  messages: ChatMessage[];
  matchHint: string | null;
  lastError: string | null;
  streaming: boolean;
  input: string;
  onInputChange: (value: string) => void;
  onSend: () => void;
  /** Send an arbitrary text message into the chat (e.g. a package "tell me more"
   *  pick from the comparison cards). Distinct from `onSend` which fires the
   *  current input value. */
  onSendText: (text: string) => void;
  /** Called when a definitive 404/403 comes back from an action on this case
   *  (currently: starting a video call) — signals the stored case reference
   *  is stale (deleted/unauthorized) so the caller can clear it the same way
   *  a failed initial case-load does, rather than leaving the client stuck
   *  retrying a call that can never succeed. Optional so tests/storybook
   *  callers can omit it. */
  onStaleCaseDetected?: () => void;
  sage2Extraction?: Sage2ExtractionFrame | null;
  activeToolLabel?: string | null;
  turnSteps?: string[];
  onNavigateAction?: (action: "proposal" | "map" | "memoir" | "start_trip") => void;
  onEdgeFeedback?: (messageId: string, helpful: boolean) => void;
};

type StageBannerInfo = {
  stageLabel: string;
  guidance: string;
  ctaLabel?: string;
  ctaAction?: "proposal" | "map" | "memoir" | "start_trip";
};

function describeDrawerStage(safariCase: SafariCase): StageBannerInfo {
  switch (safariCase.current_step) {
    case "INQUIRY_RECEIVED":
      return {
        stageLabel: "Stage 1 of 8 · Discovery",
        guidance: "Tell Zuri your travel month, party size, and budget to match live packages.",
      };
    case "QUALIFYING":
      return {
        stageLabel: "Stage 2 of 8 · Matching & Quote",
        guidance: "Compare matched packages above or tap Build Proposal for exact pricing.",
      };
    case "PROPOSAL_SENT":
      return {
        stageLabel: "Stage 3 of 8 · Proposal Ready",
        guidance: "Review your itinerary, ask Zuri for tweaks, or request an updated quote.",
        ctaLabel: safariCase.latest_proposal ? "View Proposal" : undefined,
        ctaAction: safariCase.latest_proposal ? "proposal" : undefined,
      };
    case "NEGOTIATING":
      return {
        stageLabel: "Stage 4 of 8 · Customizing Proposal",
        guidance: "Confirm changes with Zuri to lock your price before paying your deposit.",
        ctaLabel: safariCase.latest_proposal ? "View Proposal" : undefined,
        ctaAction: safariCase.latest_proposal ? "proposal" : undefined,
      };
    case "DEPOSIT_PAID":
      return {
        stageLabel: "Stage 5 of 8 · Deposit Confirmed",
        guidance: "Deposit received — Zuri is preparing your pre-departure readiness brief.",
      };
    case "PRE_DEPARTURE":
      if (canStartSafariTrip(safariCase)) {
        return {
          stageLabel: "Stage 6 of 8 · Travel Day Reached",
          guidance: "Tap Start my trip to activate your live 3D Safari Map and field journal.",
          ctaLabel: "Start my trip",
          ctaAction: "start_trip",
        };
      }
      return {
        stageLabel: "Stage 6 of 8 · Pre-Departure Prep",
        guidance: "Tick off checklist items or ask Zuri about packing, weather, and flights.",
        ctaLabel: "3D Safari Globe",
        ctaAction: "map",
      };
    case "IN_TRIP":
      return {
        stageLabel: "Stage 7 of 8 · Live On Safari",
        guidance: "Pin sightings, share real-time wildlife pins, or view your 3D trip trail.",
        ctaLabel: "Open 3D Map",
        ctaAction: "map",
      };
    case "POST_TRIP":
    default:
      return {
        stageLabel: "Stage 8 of 8 · Campfire & Memoir",
        guidance: "Reflect on memories with Zaabu or regenerate your kept Safari Memoir.",
        ctaLabel: "Open Memoir",
        ctaAction: "memoir",
      };
  }
}

export function ChatDrawer({
  open,
  onClose,
  safariCase,
  mode,
  contextLabel,
  messages,
  matchHint,
  lastError,
  streaming,
  input,
  onInputChange,
  onSend,
  onSendText,
  onStaleCaseDetected,
  sage2Extraction,
  activeToolLabel,
  turnSteps = [],
  onNavigateAction,
  onEdgeFeedback,
}: ChatDrawerProps): ReactElement | null {
  // Anchors the bottom of the actual message thread (Zuri's latest text
  // reply), NOT the bottom of the whole drawer. The drawer also renders a
  // package-comparison grid / "what to expect" style sections after the
  // message list; scrolling to the very end of all of that (the old
  // behaviour) jumped straight past Zuri's reply to the recommendation
  // cards, so a client couldn't tell a reply had even arrived. Anchoring to
  // the end of the message list keeps Zuri's newest bubble in view; the
  // cards remain reachable by scrolling further, but never auto-hide the
  // reply.
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const chatScrollRef = useRef<HTMLElement | null>(null);
  // Keep "What to Expect" collapsed by default inside the drawer so the live
  // message thread retains generous vertical room.
  const [wteOpen, setWteOpen] = useState(false);
  const [matchesCollapsed, setMatchesCollapsed] = useState(false);
  const [selectedPkgId, setSelectedPkgId] = useState<string | null>(null);
  const [isAtBottom, setIsAtBottom] = useState(true);
  const bottomSentinelRef = useRef<HTMLDivElement | null>(null);
  const [speech, dispatchSpeech] = useReducer(speechReducer, { status: "idle", transcript: input });
  const recognitionRef = useRef<{ start: () => void; stop: () => void; abort: () => void; onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onerror: ((event: { error: string }) => void) | null } | null>(null);

  const startListening = useCallback(() => {
    const SpeechRecognition = (window as unknown as { SpeechRecognition?: new () => typeof recognitionRef.current; webkitSpeechRecognition?: new () => typeof recognitionRef.current }).SpeechRecognition
      ?? (window as unknown as { webkitSpeechRecognition?: new () => typeof recognitionRef.current }).webkitSpeechRecognition;
    if (!SpeechRecognition) { dispatchSpeech({ type: "unsupported" }); return; }
    const recognition = new SpeechRecognition();
    if (!recognition) { dispatchSpeech({ type: "unsupported" }); return; }
    recognitionRef.current = recognition;
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results).map((result) => result[0]?.transcript ?? "").join(" ").trim();
      dispatchSpeech({ type: "result", transcript });
      onInputChange(transcript);
    };
    recognition.onerror = (event) => {
      dispatchSpeech({ type: event.error === "not-allowed" || event.error === "service-not-allowed" ? "denied" : "no-speech" });
    };
    dispatchSpeech({ type: "start" });
    recognition.start();
  }, [onInputChange]);

  const cancelListening = useCallback(() => {
    recognitionRef.current?.abort();
    dispatchSpeech({ type: "cancel" });
  }, []);

  // Video call state — client can request a Jitsi Meet room from the chat
  // drawer during the proposal / negotiating stage.
  const [videoCall, setVideoCall] = useState<VideoCallResponse | null>(null);
  const [videoCallLoading, setVideoCallLoading] = useState(false);
  const [videoCallError, setVideoCallError] = useState<string | null>(null);

  const handleStartVideoCall = useCallback(async () => {
    setVideoCallLoading(true);
    setVideoCallError(null);
    try {
      const result = await createVideoCall(safariCase.id);
      setVideoCall(result);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "";
      // A definitive 404/403 here means this case no longer exists or is no
      // longer this client's (e.g. a link/localStorage reference outlived a
      // staff deletion of the case) — the video-call button itself can never
      // succeed again, so tell the caller to drop the stale reference the
      // same way a failed initial case-load does, instead of just showing a
      // generic error the client would retry forever. See
      // `App.tsx`'s `clearStoredCase()` for the sibling case-load path.
      if (/^40[43]\b/.test(msg)) {
        onStaleCaseDetected?.();
        setVideoCallError(
          "This safari case could no longer be found. Please refresh the page to start over.",
        );
      } else {
        const friendly = msg.replace(/^\d{3}\s+[A-Za-z\s]+—\s*/, "");
        setVideoCallError(friendly || "Could not start video call. Your safari specialist is available via text chat.");
      }
    } finally {
      setVideoCallLoading(false);
    }
  }, [safariCase.id, onStaleCaseDetected]);

  const handleCloseVideoCall = useCallback(() => {
    setVideoCall(null);
    setVideoCallError(null);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const matches = safariCase.latest_matches ?? [];

  useEffect(() => {
    const sentinel = bottomSentinelRef.current;
    const root = chatScrollRef.current;
    if (!open || !sentinel || !root || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        setIsAtBottom(entry.isIntersecting);
      },
      { root, threshold: 0.1 },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [open, messages.length, matches.length]);

  useEffect(() => {
    if (open) messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [open, messages]);

  const scrollToLatestBottom = useCallback(() => {
    bottomSentinelRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, []);

  if (!open) return null;

  const blocked = safariCase.escalation_blocked;
  // Feature 1 + 5: surfaced from the latest proposal's authoritative payload
  // (never fabricated client-side). Absent/None until a proposal is generated.
  const latestProposal = safariCase.latest_proposal;
  const specialist = latestProposal?.assigned_specialist ?? null;
  const followUp = latestProposal?.follow_up ?? null;
  const isZaabu = safariCase.current_step === "POST_TRIP";
  const stageBanner = describeDrawerStage(safariCase);

  return (
    <>
      <div className="orbbackdrop" onClick={onClose} aria-hidden="true" />
      <div className="drawer" role="dialog" aria-modal="true" aria-label={isZaabu ? "Zaabu, your campfire companion" : "Zuri, your safari concierge"}>
        <div
          className="grab"
          data-component-id="handle-orb-drawer-drag"
          role="button"
          aria-label="Drag down to close the concierge drawer"
          tabIndex={0}
          onClick={onClose}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") onClose();
          }}
        >
          <span className="bar" />
        </div>

        <header className="dhead">
          <span className={`orbdock orbdock-${mode}`} aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none">
              <path d="M4 18c2-6 6-9 8-9s6 3 8 9" stroke="#FFF7E4" strokeWidth="2" strokeLinecap="round" />
              <circle cx="12" cy="6.5" r="2.5" fill="#FFF7E4" />
            </svg>
          </span>
          <div className="who">
            <h2 className="serif">{isZaabu ? "Zaabu — campfire companion" : "Zuri — safari concierge"}</h2>
            <div className="sub" role="status">
              {blocked ? (
                <>
                  <span className="dot-hold" /> With your specialist
                </>
              ) : (
                <>
                  <span className="dot-live" /> Online · replies in seconds
                </>
              )}
              {latestProposal && (
                <button
                  type="button"
                  className="vc-head-icon-btn"
                  onClick={handleStartVideoCall}
                  disabled={videoCallLoading}
                  title="Request a video call with your safari specialist"
                  aria-label="Request a video call with your safari specialist"
                  data-component-id="btn-request-video-call"
                >
                  {videoCallLoading ? (
                    <span className="vc-spinner-sm" aria-hidden="true" />
                  ) : (
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <polygon points="23 7 16 12 23 17 23 7" />
                      <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
                    </svg>
                  )}
                </button>
              )}
            </div>
          </div>
          <button
            className="closebtn"
            data-component-id="btn-orb-drawer-close"
            aria-label="Close concierge drawer"
            onClick={onClose}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6 6 18" stroke="#6E5F49" strokeWidth="2.2" strokeLinecap="round" />
            </svg>
          </button>
        </header>

        <div className="ctxrow">
          <span className="ctx" data-component-id="chip-orb-context">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" stroke="#2E4229" strokeWidth="2" />
              <circle cx="12" cy="12" r="3" stroke="#2E4229" strokeWidth="2" />
            </svg>
            {contextLabel}
          </span>
        </div>

        {matches.length > 0 && (
          <div className="drawer-matches-dock" data-component-id="bar-drawer-matches-toggle">
            <PackageCompare
              variant="compact-rail"
              matches={matches}
              disabled={streaming}
              selectedPackageId={selectedPkgId}
              proposedPackageId={latestProposal?.package_id ?? null}
              compactCollapsed={matchesCollapsed}
              onToggleCompact={() => setMatchesCollapsed((v) => !v)}
              onViewProposal={onNavigateAction ? () => onNavigateAction("proposal") : undefined}
              onPick={(name) => {
                const found = matches.find((m) => (m.name ?? m.package_id) === name);
                if (found) setSelectedPkgId(found.package_id);
                onSendText(`Tell me more about ${name}`);
              }}
              onRequestProposal={(match) => {
                setSelectedPkgId(match.package_id);
                onSendText(
                  `Please generate a formal proposal for ${match.name ?? match.package_id} (package_id: ${match.package_id}) with exact total pricing.`,
                );
              }}
            />
          </div>
        )}

        <div className="drawer-stage-banner" data-component-id="banner-drawer-stage">
          <div className="drawer-stage-copy">
            <span className="drawer-stage-pill">{stageBanner.stageLabel}</span>
            <p className="drawer-stage-text">{stageBanner.guidance}</p>
          </div>
          <div className="drawer-stage-actions">
            {matches.length > 0 && matchesCollapsed && (
              <button
                type="button"
                className="btn-drawer-stage-packages"
                onClick={() => setMatchesCollapsed(false)}
                data-component-id="btn-drawer-jump-packages"
              >
                Show Matches ({matches.length})
              </button>
            )}
            {stageBanner.ctaLabel && stageBanner.ctaAction && onNavigateAction && (
              <button
                type="button"
                className={`btn-drawer-stage-cta${
                  stageBanner.ctaAction === "proposal"
                    ? " btn-proposal-ready-glow"
                    : stageBanner.ctaAction === "start_trip"
                      ? " is-start-trip"
                      : ""
                }`}
                onClick={() => onNavigateAction(stageBanner.ctaAction!)}
                data-component-id={`btn-drawer-stage-${stageBanner.ctaAction}`}
              >
                {stageBanner.ctaLabel}
              </button>
            )}
          </div>
        </div>

        {/* Auxiliary collapsible context chips kept compact so <main class="chat"> dominates */}
        <div className="drawer-context-strip">
          <Sage2ChipInspector
            safariCase={safariCase}
            extraction={sage2Extraction ?? null}
            persona={isZaabu ? "zaabu" : "zuri"}
            streaming={streaming}
            defaultExpanded={false}
          />
          <WishListPanel items={safariCase.wishlist ?? []} defaultExpanded={false} />
        </div>

        {/* Feature 1 — named human touchpoint: the assigned safari specialist.
            Shown once a proposal carries an assigned_specialist; reassures the
            client a real person is shepherding their itinerary. */}
        {specialist && (
          <section
            className="specialist-card"
            aria-label="Your safari specialist"
            data-component-id="card-orb-specialist"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="8" r="4" stroke="#2E4229" strokeWidth="2" />
              <path d="M4 20c1.5-3.5 4.5-5 8-5s6.5 1.5 8 5" stroke="#2E4229" strokeWidth="2" strokeLinecap="round" />
            </svg>
            <p>
              Your safari specialist <strong>{specialist}</strong> will review your itinerary and reach
              out within 24 hours.
            </p>
          </section>
        )}

        {/* Feature 5 — "What to Expect" value-add card (weather / packing tips /
            a park fact). Collapsible so it stays tucked away once read. */}
        {followUp && (
          <section className="wte-card" aria-label="What to expect on safari">
            <button
              type="button"
              className="wte-head"
              aria-expanded={wteOpen}
              aria-controls="wte-body"
              data-component-id="btn-wte-toggle"
              onClick={() => setWteOpen((v) => !v)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="4" stroke="#96691C" strokeWidth="2" />
                <path
                  d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9 17.7 6.3M6.3 17.7l-1.4 1.4"
                  stroke="#96691C"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              </svg>
              <span className="serif">What to expect</span>
              <svg
                className={`wte-chev${wteOpen ? " open" : ""}`}
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                aria-hidden="true"
              >
                <path d="M6 9l6 6 6-6" stroke="#6e5f49" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            {wteOpen && (
              <div className="wte-body" id="wte-body">
                <p className="wte-park serif">{followUp.park}</p>
                <p className="wte-weather">{followUp.weather}</p>
                {followUp.packing_tips.length > 0 && (
                  <ul className="wte-pack">
                    {followUp.packing_tips.map((tip) => (
                      <li key={tip}>{tip}</li>
                    ))}
                  </ul>
                )}
                <p className="wte-fact">Did you know? {followUp.did_you_know}</p>
              </div>
            )}
          </section>
        )}

        {/* Video call — shown when the client has started a Jitsi Meet session.
            Replaces the chat area with the embedded video call. The specialist
            card / what-to-expect card stay visible above for context. */}
        {videoCall ? (
          <VideoCall
            url={videoCall.url}
            domain={videoCall.domain}
            onClose={handleCloseVideoCall}
          />
        ) : videoCallError ? (
          <div className="vc-inline-error" role="alert" style={{ margin: "16px", padding: "16px", borderRadius: "12px", background: "rgba(254, 242, 242, 0.95)", border: "1px solid #fecaca" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", fontWeight: "700", color: "#991b1b", marginBottom: "6px" }}>
              <i className="fa-solid fa-video" aria-hidden="true" />
              <span>Video Call Consultation</span>
            </div>
            <p style={{ margin: "0 0 12px 0", color: "#7f1d1d", fontSize: "13px", lineHeight: 1.45 }}>{videoCallError}</p>
            <div style={{ display: "flex", gap: "8px" }}>
              <button
                className="admin-btn-primary"
                onClick={handleStartVideoCall}
                data-component-id="btn-video-call-retry"
                style={{ padding: "6px 14px", fontSize: "12px" }}
              >
                Try again
              </button>
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={() => setVideoCallError(null)}
                style={{ padding: "6px 14px", fontSize: "12px", border: "1px solid #d1d5db", background: "#fff", borderRadius: "8px", cursor: "pointer" }}
              >
                Return to Chat
              </button>
            </div>
          </div>
        ) : (
          <>
        <main className="chat" ref={chatScrollRef} aria-label="Concierge conversation">
          {blocked && (
            <section
              className="holdcard"
              role="status"
              aria-label="Conversation on hold for specialist review"
              data-component-id="card-orb-escalation-hold"
            >
              <div className="icon" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
                  <circle cx="12" cy="8" r="4" stroke="#F0EEDF" strokeWidth="2" />
                  <path d="M4 20c1.5-3.5 4.5-5 8-5s6.5 1.5 8 5" stroke="#F0EEDF" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </div>
              <h3 className="serif">Passed to your safari specialist</h3>
              <p>
                One of your questions needs a human touch — our team has been notified and will reply here
                shortly.
              </p>
              <div className="sys">
                This conversation is on hold while our team reviews a request that needs a human decision.
                Someone will follow up shortly.
              </div>
            </section>
          )}

          {messages.map((msg) => (
            <div className={`msg ${msg.from === "client" ? "me" : ""}`} key={msg.id}>
              {msg.from === "agent" && (
                <span className="avatar avatar-orb" aria-hidden="true">
                  <ThinkingOrb
                    state={
                      streaming && msg === messages[messages.length - 1]
                        ? MODE_TO_ORB_STATE.streaming
                        : MODE_TO_ORB_STATE.idle
                    }
                    size={20}
                    theme="light"
                  />
                </span>
              )}
              <div>
                <div className={`bubble${msg.from === "agent" && streaming && msg === messages[messages.length - 1] ? " streaming" : ""}`}>
                  <p>{msg.text}</p>
                  {msg.edgeMeta?.onDevice && (
                    <div
                      data-component-id="edge-ai-offline-reply-footer"
                      style={{
                        marginTop: 8,
                        paddingTop: 6,
                        borderTop: "1px solid rgba(15, 23, 42, 0.1)",
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        gap: 6,
                        fontSize: 11,
                      }}
                    >
                      <span
                        style={{
                          padding: "2px 7px",
                          borderRadius: 999,
                          backgroundColor: "#ecfdf5",
                          color: "#065f46",
                          fontWeight: 600,
                        }}
                      >
                        Offline Edge AI · {msg.edgeMeta.tier}
                      </span>
                      {onEdgeFeedback && !msg.edgeMeta.feedback && (
                        <>
                          <button
                            type="button"
                            onClick={() => onEdgeFeedback(msg.id, true)}
                            style={{
                              padding: "3px 8px",
                              borderRadius: 999,
                              border: "1px solid #059669",
                              backgroundColor: "#ffffff",
                              color: "#065f46",
                              fontWeight: 600,
                              fontSize: 11,
                              cursor: "pointer",
                            }}
                          >
                            Helpful
                          </button>
                          <button
                            type="button"
                            onClick={() => onEdgeFeedback(msg.id, false)}
                            style={{
                              padding: "3px 8px",
                              borderRadius: 999,
                              border: "1px solid #cbd5e1",
                              backgroundColor: "#ffffff",
                              color: "#334155",
                              fontWeight: 600,
                              fontSize: 11,
                              cursor: "pointer",
                            }}
                          >
                            Ask Guide Later
                          </button>
                        </>
                      )}
                      {msg.edgeMeta.feedback && (
                        <span style={{ color: "#0f766e", fontWeight: 600 }}>
                          {msg.edgeMeta.feedback === "helpful" ? "Confirmed helpful" : "Flagged for guide"}
                        </span>
                      )}
                    </div>
                  )}
                </div>
                {msg.sources && msg.sources.length > 0 && (
                  <div className="grounding-sources" aria-label="Sources for this answer">
                    <span>Sources</span>
                    <ul>
                      {msg.sources.map((source) => (
                        <li key={`${source.title}:${source.link}`}>
                          <a href={source.link} target="_blank" rel="noopener noreferrer">{source.title}</a>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="meta">
                  {msg.pending ? (
                    <span className="pending">
                      <span className="spin" aria-hidden="true" /> Sending — saved once confirmed
                    </span>
                  ) : msg.from === "client" ? (
                    "Delivered"
                  ) : (
                    isZaabu ? "Zaabu" : "Zuri"
                  )}
                </div>
              </div>
            </div>
          ))}

          {/* Waiting indicator — shown the moment a turn starts, before the
              first streamed token arrives (no agent bubble exists yet, so
              without this the client sees nothing change and can't tell
              whether Zuri is actually responding). Clears itself as soon as
              the first token lands and a real agent bubble appears above. */}
          {streaming && messages[messages.length - 1]?.from !== "agent" && (
            <div className="msg" role="status" aria-label={isZaabu ? "Zaabu is typing" : "Zuri is typing"}>
              <span className="avatar avatar-orb" aria-hidden="true">
                <ThinkingOrb state={MODE_TO_ORB_STATE[mode]} size={20} theme="light" />
              </span>
              <div>
                <div className="bubble streaming typing-indicator">
                  <ThinkingOrb state={MODE_TO_ORB_STATE.streaming} size={20} theme="light" />
                </div>
              </div>
            </div>
          )}

          {mode === "tool" && (
            <div className="toolcall" role="status" data-component-id="status-orb-tool-call">
              <span className="gear" aria-hidden="true">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
                  <circle cx="12" cy="12" r="3.5" stroke="#96691C" strokeWidth="2" />
                  <path
                    d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1"
                    stroke="#96691C"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
              </span>
              {activeToolLabel || (isZaabu ? "Zaabu is recalling your memories..." : "Zuri is checking live catalogue details...")}
            </div>
          )}

          {turnSteps.length > 0 && (
            <div className="turn-steps-trail" aria-label="Completed assistant steps" data-component-id="list-turn-steps">
              {turnSteps.map((stepText) => (
                <span key={stepText} className="turn-step-chip">
                  {stepText}
                </span>
              ))}
            </div>
          )}

          {/* Anchor the auto-scroll to the end of the actual conversation —
              right after the newest message/typing-indicator, and BEFORE the
              match hint / package-comparison cards / errors below. This is
              what keeps Zuri's latest reply on screen instead of the old
              behaviour of jumping straight to the recommendation cards. */}
          <div ref={messagesEndRef} />

          {matchHint && (
            <section className="match" aria-label="Package match hint">
              <span className="hintlbl">Taking shape</span>
              <div className="body">
                <p>{matchHint}</p>
              </div>
            </section>
          )}

          {lastError && <div className="error">{lastError}</div>}
          <div ref={bottomSentinelRef} className="chat-bottom-sentinel" aria-hidden="true" />
        </main>

        {!isAtBottom && (
          <div className="chat-jump-wrap">
            <button
              type="button"
              className="chat-jump-pill"
              onClick={scrollToLatestBottom}
              data-component-id="btn-chat-jump-bottom"
            >
              Jump to latest
            </button>
          </div>
        )}

        {blocked && (
          <div className="mutenote">Messaging is paused during specialist review.</div>
        )}
        <form
          className="inputbar"
          aria-disabled={blocked}
          onSubmit={(e) => {
            e.preventDefault();
            onSend();
          }}
        >
          <input
            type="text"
            placeholder={
              blocked
                ? "Paused while your specialist reviews…"
                : streaming
                ? isZaabu
                  ? "Zaabu is replying — you can still type"
                  : "Zuri is replying — you can still type"
                : isZaabu
                ? "Message Zaabu…"
                : "Message Zuri…"
            }
            aria-label={
              blocked
                ? "Messaging paused during specialist review"
                : isZaabu
                ? "Message your campfire companion"
                : "Message your safari concierge"
            }
            data-component-id="input-orb-chat-message"
            value={input}
            onChange={(e) => onInputChange(e.target.value)}
            disabled={blocked}
          />
          <button
            className="send"
            type="button"
            aria-label={speech.status === "listening" ? "Cancel voice input" : "Start voice input"}
            title="Voice input is transcribed in your browser; review before sending. Audio is not stored."
            onClick={speech.status === "listening" ? cancelListening : startListening}
            disabled={blocked || streaming}
          >
            {speech.status === "listening" ? "×" : "Mic"}
          </button>
          <button
            className="send"
            type="submit"
            aria-label="Send message"
            data-component-id="btn-orb-send-message"
            disabled={blocked || streaming || !input.trim()}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M3 11.5 21 3l-6.5 18-3-8-8.5-1.5Z" fill="#fff" />
            </svg>
          </button>
        </form>
        {speech.status !== "idle" && (
          <div className="mutenote" role="status">
            {speech.status === "listening" ? "Listening… edit the transcript before you send." :
              speech.status === "unsupported" ? "Voice input is not supported in this browser." :
              speech.status === "denied" ? "Microphone permission was denied. You can still type." :
              speech.status === "no-speech" ? "We didn’t hear speech. Try again or type your message." :
              "Voice input cancelled."}
          </div>
        )}
        <div className="drawer-footer-actions">
          <a
            href={`/?landing=1${safariCase.company_id && safariCase.company_id !== "default" ? `&outfitter=${encodeURIComponent(safariCase.company_id)}` : ""}`}
            target="_blank"
            rel="noopener noreferrer"
            className="drawer-homepage-link"
            data-component-id="link-open-homepage"
            title="Opens homepage in a new tab without losing your active chat session"
          >
            ← Open original homepage (session saved) ↗
          </a>
        </div>
          </>
        )}
      </div>
    </>
  );
}
