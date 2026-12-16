/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Chat turn / SSE stream logic, extracted from the old full-page `ChatView`
 * so it can be shared by the Orb (visual mode flags) and `ChatDrawer`
 * (message list + input). Streams SSE frames from
 * `POST /api/cases/{id}/chat` (per `app/chat_service.py`'s documented
 * contract) but — honest-UI — only ever applies `current_step` (and the
 * rest of the case) from the terminal `case_update` frame or a fresh
 * `GET /api/cases/{id}`, never from intermediate `agent_event` (text or
 * tool_call) frames.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { getChatHistory, streamChatTurn } from "../api";
import { parseMapCommand, type MapCommand } from "../lib/mapCommands";
import { getEdgeAIProvider } from "../offline/edgeAiProvider";
import type { CaseEnvelope, ChatContext, ChatFrame, SafariCase, Sage2ExtractionFrame } from "../types";

export type GroundingSource = { title: string; link: string };

export type EdgeChatMeta = {
  tier: string;
  approachArm: string;
  evidenceEventId?: string;
  onDevice: boolean;
  feedback?: "helpful" | "needs_guide";
};

export type ChatMessage = {
  id: string;
  from: "client" | "agent" | "system";
  text: string;
  /** Exact MCP attributions, rendered below the answer rather than in a map. */
  sources?: GroundingSource[];
  edgeMeta?: EdgeChatMeta;
  pending?: boolean;
};

// How long a tool-call shimmer stays visible after the last tool_call frame
// (plan §7 Task 7 — Orb "tool" mode, ~2s).
const TOOL_CALL_VISIBLE_MS = 2_000;

export const TOOL_LABELS: Record<string, string> = {
  list_catalogue_packages: "Reviewing live safari catalogue...",
  get_package_details: "Checking itinerary & lodge details...",
  calculate_package_price: "Calculating grounded package quote...",
  evaluate_safari_intake: "Analyzing trip preferences (Sage2)...",
  evaluate_campfire_reflection: "Analyzing trip reflection & keepsakes...",
  match_packages: "Zuri is matching safari packages for your dates & budget...",
  capture_lead: "Saving your traveler details...",
  add_to_wishlist: "Adding experience to your safari wish list...",
  generate_proposal: "Drafting your tailored safari proposal...",
  update_proposal: "Updating your proposal & quote options...",
  lodge_availability: "Checking lodge availability for your dates...",
  generate_payment_link: "Preparing your deposit payment link...",
  lock_reservation: "Locking in lodge & guide reservations...",
  notify_salesperson: "Escorting request to our senior safari specialist...",
  get_checklist: "Loading your pre-departure readiness checklist...",
  update_checklist_item: "Updating your pre-departure checklist...",
  generate_trip_brief: "Compiling your final pre-departure trip brief...",
  set_travel_date: "Confirming your safari travel dates...",
  log_sighting: "Pinning wildlife sighting to your 3D Map & Memoir...",
  get_trip_journal: "Loading your live field journal entries...",
  get_memories: "Retrieving your recorded safari memories...",
  get_trip_stats: "Summarizing distances & species spotted...",
  regenerate_memoir: "Regenerating your updated Safari Memoir...",
  get_campfire_history: "Reviewing your campfire reflection history...",
  search_places: "Checking regional safari parks & routes...",
  lookup_weather: "Checking seasonal park weather...",
  compute_routes: "Mapping overland transfer timings...",
};

let messageCounter = 0;
function nextId(): string {
  messageCounter += 1;
  return `msg-${messageCounter}`;
}

export type UseChatStreamOptions = {
  caseId: string;
  /** Called with the fresh authoritative case whenever a terminal `case_update` frame arrives. */
  onCaseUpdate: (envelope: CaseEnvelope) => void;
  /** Initial greeting bubble shown before any turn — mirrors the old ChatView welcome text. */
  initialGreeting?: string;
  /** Optional proposal token when a link visitor views the case without Firebase auth. */
  proposalToken?: string | null;
  /** Cached dossier summary used for grounded zero-signal Edge AI fallback. */
  offlineFactSummary?: string;
};

export type UseChatStreamResult = {
  messages: ChatMessage[];
  sendMessage: (text: string, context?: ChatContext | null) => Promise<void>;
  submitEdgeFeedback: (messageId: string, helpful: boolean) => void;
  streaming: boolean;
  /** Tool name from the most recent `tool_call` frame, cleared ~2s after it arrives. */
  lastToolCall: string | null;
  activeToolLabel: string | null;
  turnSteps: string[];
  /** Set when an `error` frame arrives this turn; cleared on the next successful turn. */
  lastError: string | null;
  matchHint: string | null;
  mapCommand: MapCommand | null;
  sage2Extraction: Sage2ExtractionFrame | null;
};

/**
 * Extracted SSE/turn-handling hook (plan §7 Task 7). Exposes the message
 * buffer plus the stream lifecycle flags (`streaming`, `lastToolCall`,
 * `lastError`) the Orb needs for its real-data-only visual modes — nothing
 * here is optimistic; `current_step` only ever changes via `onCaseUpdate`.
 */
export function useChatStream({
  caseId,
  onCaseUpdate,
  initialGreeting,
  proposalToken,
  offlineFactSummary,
}: UseChatStreamOptions): UseChatStreamResult {
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    initialGreeting ? [{ id: nextId(), from: "agent", text: initialGreeting }] : [],
  );
  const [streaming, setStreaming] = useState(false);
  const [lastToolCall, setLastToolCall] = useState<string | null>(null);
  const [activeToolLabel, setActiveToolLabel] = useState<string | null>(null);
  const [turnSteps, setTurnSteps] = useState<string[]>([]);
  const [lastError, setLastError] = useState<string | null>(null);
  const [matchHint, setMatchHint] = useState<string | null>(null);
  const [mapCommand, setMapCommand] = useState<MapCommand | null>(null);
  const [sage2Extraction, setSage2Extraction] = useState<Sage2ExtractionFrame | null>(null);
  const toolCallTimerRef = useRef<number | null>(null);
  const fetchedHistoryCaseRef = useRef<string>("");
  const seededGreetingCaseRef = useRef<string>(initialGreeting && caseId ? caseId : "");
  const [historyLoadedForCase, setHistoryLoadedForCase] = useState<string>("");

  useEffect(() => {
    return () => {
      if (toolCallTimerRef.current) window.clearTimeout(toolCallTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!caseId) {
      fetchedHistoryCaseRef.current = "";
      seededGreetingCaseRef.current = "";
      setHistoryLoadedForCase("");
      setMessages([]);
      return;
    }
    if (fetchedHistoryCaseRef.current === caseId) return;
    fetchedHistoryCaseRef.current = caseId;
    let cancelled = false;
    void getChatHistory(caseId, proposalToken)
      .then((res) => {
        if (cancelled) return;
        const persisted = (res.messages ?? []).map(
          (m): ChatMessage => ({
            id: m.id || nextId(),
            from: m.role === "user" ? "client" : "agent",
            text: m.text,
            pending: false,
          }),
        );
        if (persisted.length > 0) {
          seededGreetingCaseRef.current = caseId;
          setMessages((prev) => {
            // Preserve any optimistic/streamed messages already initiated this session
            // while backfilling earlier turns above them if prev only held greeting/new turn.
            const nonGreetingPrev = prev.filter((m) => !m.id.startsWith("greeting-"));
            if (nonGreetingPrev.length === 0) return persisted;
            const existingTexts = new Set(nonGreetingPrev.map((m) => `${m.from}:${m.text}`));
            const olderOnly = persisted.filter((m) => !existingTexts.has(`${m.from}:${m.text}`));
            return [...olderOnly, ...nonGreetingPrev];
          });
        }
        setHistoryLoadedForCase(caseId);
      })
      .catch(() => {
        if (!cancelled) setHistoryLoadedForCase(caseId);
      });
    return () => {
      cancelled = true;
    };
  }, [caseId, proposalToken]);

  useEffect(() => {
    if (!caseId || !initialGreeting) return;
    if (historyLoadedForCase !== caseId) return;
    if (seededGreetingCaseRef.current === caseId) return;
    setMessages((prev) => {
      if (prev.length > 0) return prev;
      seededGreetingCaseRef.current = caseId;
      return [{ id: `greeting-${caseId}`, from: "agent", text: initialGreeting }];
    });
  }, [caseId, historyLoadedForCase, initialGreeting]);

  const sendMessage = useCallback(
    async (text: string, context?: ChatContext | null): Promise<void> => {
      const trimmed = text.trim();
      if (!trimmed || streaming) return;

      setStreaming(true);
      setLastError(null);
      setTurnSteps([]);
      setActiveToolLabel(null);
      const clientMsgId = nextId();
      setMessages((prev) => [...prev, { id: clientMsgId, from: "client", text: trimmed, pending: true }]);

      let agentBuffer = "";
      const agentMsgId = nextId();
      let agentMsgAdded = false;

      function handleFrame(frame: ChatFrame): void {
        if (frame.type === "agent_event") {
          const frameText = (frame as { text?: unknown }).text;
          const toolCall = (frame as { tool_call?: unknown }).tool_call;
          if (typeof frameText === "string" && frameText) {
            agentBuffer += frameText;
            setMessages((prev) => {
              if (!agentMsgAdded) {
                agentMsgAdded = true;
                return [...prev, { id: agentMsgId, from: "agent", text: agentBuffer }];
              }
              return prev.map((m) => (m.id === agentMsgId ? { ...m, text: agentBuffer } : m));
            });
          } else if (typeof toolCall === "string" && toolCall) {
            const readableLabel =
              TOOL_LABELS[toolCall] ?? `Working on ${toolCall.replace(/_/g, " ")}...`;
            setLastToolCall(toolCall);
            setActiveToolLabel(readableLabel);
            setTurnSteps((prev) => (prev.includes(readableLabel) ? prev : [...prev, readableLabel]));
            if (toolCallTimerRef.current) window.clearTimeout(toolCallTimerRef.current);
            toolCallTimerRef.current = window.setTimeout(() => setLastToolCall(null), TOOL_CALL_VISIBLE_MS);
            if (toolCall === "match_packages") {
              setMatchHint("Zuri is checking packages in our catalogue that match your trip...");
            }
          }
        } else if (frame.type === "grounding_sources") {
          const sources = (frame as { sources?: unknown }).sources;
          if (Array.isArray(sources) && agentMsgAdded) {
            const safeSources = sources.filter(
              (source): source is GroundingSource =>
                typeof source === "object" && source !== null
                && typeof (source as GroundingSource).title === "string"
                && /^https?:\/\//.test((source as GroundingSource).link),
            );
            if (safeSources.length) {
              setMessages((prev) => prev.map((m) => (
                m.id === agentMsgId ? { ...m, sources: safeSources } : m
              )));
            }
          }
        } else if (frame.type === "error") {
          const message = (frame as { message?: unknown }).message;
          setLastError(typeof message === "string" ? message : "Chat is temporarily unavailable.");
        } else if (frame.type === "map_command") {
          const command = parseMapCommand(frame);
          if (command) setMapCommand(command);
        } else if (frame.type === "sage2_extraction") {
          const extraction = frame as Sage2ExtractionFrame;
          if (extraction && extraction.slots) {
            setSage2Extraction(extraction);
          }
        } else if (frame.type === "case_update") {
          const updatedCase = (frame as { case?: SafariCase }).case;
          if (updatedCase) {
            onCaseUpdate({ case: updatedCase });
          }
        }
      }

      try {
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
          throw new Error("Device is offline");
        }
        await streamChatTurn(caseId, trimmed, handleFrame, context ?? undefined);
        setMessages((prev) => prev.map((m) => (m.id === clientMsgId ? { ...m, pending: false } : m)));
      } catch (err) {
        try {
          const edgeRes = await getEdgeAIProvider().chat({
            prompt: trimmed,
            caseId,
            offlineFactSummary,
            context: context?.view ? `Current view: ${context.view}` : undefined,
          });
          setMessages((prev) => [
            ...prev.map((m) => (m.id === clientMsgId ? { ...m, pending: false } : m)),
            {
              id: agentMsgId,
              from: "agent",
              text: edgeRes.text,
              edgeMeta: {
                tier: edgeRes.tier,
                approachArm: edgeRes.approachArm,
                evidenceEventId: edgeRes.evidenceEventId,
                onDevice: edgeRes.onDevice,
              },
            },
          ]);
        } catch {
          setMessages((prev) => prev.map((m) => (m.id === clientMsgId ? { ...m, pending: false } : m)));
          setLastError(
            err instanceof Error ? `Chat is temporarily unavailable — ${err.message}` : "Chat is temporarily unavailable.",
          );
        }
      } finally {
        setStreaming(false);
        setActiveToolLabel(null);
      }
    },
    [caseId, offlineFactSummary, onCaseUpdate, streaming],
  );

  const submitEdgeFeedback = useCallback((messageId: string, helpful: boolean): void => {
    setMessages((prev) =>
      prev.map((m) => {
        if (m.id !== messageId || !m.edgeMeta) return m;
        if (m.edgeMeta.evidenceEventId) {
          getEdgeAIProvider().recordOutcomeFeedback(m.edgeMeta.evidenceEventId, helpful);
        }
        return {
          ...m,
          edgeMeta: {
            ...m.edgeMeta,
            feedback: helpful ? "helpful" : "needs_guide",
          },
        };
      }),
    );
  }, []);

  return {
    messages,
    sendMessage,
    submitEdgeFeedback,
    streaming,
    lastToolCall,
    activeToolLabel,
    turnSteps,
    lastError,
    matchHint,
    mapCommand,
    sage2Extraction,
  };
}
