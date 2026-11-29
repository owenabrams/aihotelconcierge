import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, ReactElement } from "react";
import { ThinkingOrb } from "thinking-orbs";

import {
  getCampfireMessages,
  streamCampfireMessage,
  updateCampfireMessage,
  uploadCampfireMedia,
} from "../api";
import { clearCampfireDraft, loadCampfireDraft, saveCampfireDraft } from "../offline/campfireDrafts";
import type { CampfireThreadMessage, ChatFrame, SafariCase, Sage2ExtractionFrame } from "../types";
import { Sage2ChipInspector } from "./Sage2ChipInspector";

const CAMPFIRE_ORB_STATE = { idle: "breathing", sending: "composing" } as const;
const GREETING = "Pull up a log by the fire. Share a memory from your journey and we can help you keep it in your own words.";

const ZAABU_TOOL_LABELS: Record<string, string> = {
  get_memories: "Zaabu is retrieving your recorded sightings & trip moments...",
  get_trip_stats: "Zaabu is calculating your safari trip distances & wildlife stats...",
  regenerate_memoir: "Zaabu is regenerating your updated Safari Memoir...",
  get_campfire_history: "Zaabu is reviewing your campfire conversation history...",
  evaluate_campfire_reflection: "Sage2 + Jev are analyzing reflections & keepsakes...",
  notify_salesperson: "Zaabu is alerting your safari specialist...",
};

type CampfireChatProps = { caseData: SafariCase };
type PendingImage = { file: File; previewUrl: string; artifactId?: string };

function turnId(): string {
  return crypto.randomUUID?.() ?? `campfire-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function ordered(messages: CampfireThreadMessage[]): CampfireThreadMessage[] {
  return [...messages].sort((a, b) => a.created_at.localeCompare(b.created_at));
}

export function CampfireChat({ caseData }: CampfireChatProps): ReactElement {
  const [messages, setMessages] = useState<CampfireThreadMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deviceDraftNotice, setDeviceDraftNotice] = useState<string | null>(null);
  const [image, setImage] = useState<PendingImage | null>(null);
  const [partialReply, setPartialReply] = useState("");
  const [sage2Extraction, setSage2Extraction] = useState<Sage2ExtractionFrame | null>(null);
  const [activeToolLabel, setActiveToolLabel] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const pendingTurn = useRef<string | null>(null);
  const messagePanel = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    void Promise.all([getCampfireMessages(caseData.id), loadCampfireDraft(caseData.id)])
      .then(([history, draft]) => {
        if (!active) return;
        setMessages(ordered(history.messages));
        setInput(draft);
        if (draft) setDeviceDraftNotice("On this device — not saved to your trip yet.");
      })
      .catch(() => active && setError("We couldn’t load your saved reflections. Your device draft is still kept here."))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [caseData.id]);

  useEffect(() => {
    const panel = messagePanel.current;
    if (panel) panel.scrollTop = panel.scrollHeight;
  }, [messages, partialReply, sending]);

  useEffect(() => () => { if (image) URL.revokeObjectURL(image.previewUrl); }, [image]);

  function updateDraft(value: string): void {
    setInput(value);
    void saveCampfireDraft(caseData.id, value).catch(() => {
      setDeviceDraftNotice("This browser could not keep a device draft. Save & leave to acknowledge it on your trip.");
    });
  }

  function discardDraft(): void {
    setInput("");
    setDeviceDraftNotice(null);
    void clearCampfireDraft(caseData.id).catch(() => setDeviceDraftNotice("This device draft could not be cleared."));
  }

  function removeImage(): void {
    if (image) URL.revokeObjectURL(image.previewUrl);
    setImage(null);
    if (fileInput.current) fileInput.current.value = "";
  }

  function pickImage(event: ChangeEvent<HTMLInputElement>): void {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setError("Campfire currently supports images only. Video will be available when processing is ready.");
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      setError("Choose an image smaller than 50 MB.");
      return;
    }
    removeImage();
    setImage({ file, previewUrl: URL.createObjectURL(file) });
    setError(null);
  }

  async function ensureImageId(): Promise<string[]> {
    if (!image) return [];
    if (image.artifactId) return [image.artifactId];
    const uploaded = await uploadCampfireMedia(caseData.id, image.file);
    setImage((current) => current ? { ...current, artifactId: uploaded.artifact_id } : current);
    return [uploaded.artifact_id];
  }

  async function submit(mode: "send" | "save_only"): Promise<void> {
    const text = input.trim();
    if ((!text && !image) || sending) return;
    setSending(true);
    setError(null);
    setPartialReply("");
    setActiveToolLabel(null);
    const id = pendingTurn.current ?? turnId();
    pendingTurn.current = id;
    try {
      const attachmentIds = await ensureImageId();
      let streamed = "";
      await streamCampfireMessage(
        caseData.id,
        { client_turn_id: id, message: text || "A photo memory", mode, attachment_ids: attachmentIds },
        (frame: ChatFrame) => {
          if (frame.type === "agent_event") {
            const frameText = (frame as { text?: unknown }).text;
            const toolCall = (frame as { tool_call?: unknown }).tool_call;
            if (typeof frameText === "string" && frameText) {
              streamed += frameText;
              setPartialReply(streamed);
            } else if (typeof toolCall === "string" && toolCall) {
              setActiveToolLabel(
                ZAABU_TOOL_LABELS[toolCall] ?? `Zaabu is running ${toolCall.replace(/_/g, " ")}...`,
              );
            }
          } else if (frame.type === "sage2_extraction") {
            const extraction = frame as Sage2ExtractionFrame;
            if (extraction) setSage2Extraction(extraction);
          } else if (frame.type === "error") {
            setError(typeof frame.message === "string" ? frame.message : "The reply could not be completed.");
          }
        },
      );
      const history = await getCampfireMessages(caseData.id);
      setMessages(ordered(history.messages));
      setInput("");
      setPartialReply("");
      setActiveToolLabel(null);
      pendingTurn.current = null;
      removeImage();
      setDeviceDraftNotice(mode === "save_only" ? "Saved privately to your trip." : null);
      await clearCampfireDraft(caseData.id);
    } catch (cause) {
      setError(cause instanceof Error ? `Your memory is still on this device — ${cause.message}` : "Your memory is still on this device. Reconnect, then retry.");
      setDeviceDraftNotice("On this device — it has not been acknowledged by your trip yet.");
    } finally {
      setSending(false);
    }
  }

  async function toggleMemoir(message: CampfireThreadMessage): Promise<void> {
    try {
      const result = await updateCampfireMessage(caseData.id, message.id, {
        expected_revision: message.inclusion_revision,
        include_in_memoir: !message.include_in_memoir,
      });
      setMessages((current) => current.map((item) => item.id === message.id ? result.message : item));
    } catch {
      setError("That kept-memory choice changed somewhere else. Reloaded history before trying again.");
      const history = await getCampfireMessages(caseData.id);
      setMessages(ordered(history.messages));
    }
  }

  const prompts = (caseData.campfire_prompts ?? []).filter((prompt) => prompt.delivered_at);
  return <div className="campfire-chat" data-component-id="campfire-chat">
    <div className="cf-glow" aria-hidden="true" />
    <header className="cf-header"><span className="cf-flame" aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 2c.5 4-2 6-2 10a4 4 0 0 0 8 0c0-3-2-5-2-8 2.5 1.5 4 4.5 4 8a8 8 0 1 1-16 0c0-3.5 2-6.5 4-8 0 2 1 3 2 3z" /></svg></span><div className="cf-headtext">
      <h3 className="cf-title serif">Gather round the campfire with Zaabu</h3>
      <p className="cf-sub">Remember, reflect, and choose what to keep. Memories are private by default.</p>
    </div></header>
    <Sage2ChipInspector
      safariCase={caseData}
      extraction={sage2Extraction}
      persona="zaabu"
      streaming={sending}
      defaultExpanded={false}
    />
    {prompts.length > 0 && <div className="cf-guided-prompts" aria-label="Reflection prompts">
      {prompts.map((prompt) => <button key={prompt.id} type="button" className="cf-prompt-chip" onClick={() => updateDraft(prompt.prompt_text)}>{prompt.prompt_text}</button>)}
    </div>}
    <div className="cf-messages" ref={messagePanel} role="log" aria-label="Your campfire reflections" aria-busy={loading}>
      {!loading && messages.length === 0 && <div className="cf-msg"><span className="cf-avatar cf-avatar-orb" aria-hidden="true"><ThinkingOrb state={CAMPFIRE_ORB_STATE.idle} size={20} theme="light" /></span><div className="cf-bubble serif"><p>{GREETING}</p></div></div>}
      {messages.filter((message) => !message.card_hidden).map((message) => <div className={`cf-msg${message.role === "traveler" ? " cf-me" : ""}`} key={message.id}>
        {message.role !== "traveler" && <span className="cf-avatar cf-avatar-orb" aria-hidden="true"><ThinkingOrb state={CAMPFIRE_ORB_STATE.idle} size={20} theme="light" /></span>}
        <div className="cf-bubble-wrap"><div className={`cf-bubble${message.role !== "traveler" ? " serif" : ""}`}><p>{message.reviewed_text ?? message.text}</p>{(message.attachment_ids?.length ?? 0) > 0 && <span className="cf-attached-pill">{message.attachment_ids.length} photo attached</span>}</div>
          {message.role === "traveler" && <button type="button" className={`cf-memoir-toggle${message.include_in_memoir ? " is-included" : ""}`} onClick={() => void toggleMemoir(message)}>{message.include_in_memoir ? "Included in next memoir" : "Keep for memoir"}</button>}
        </div>
      </div>)}
      {activeToolLabel && <div className="cf-sub" role="status">{activeToolLabel}</div>}
      {sending && !partialReply && (
        <div className="cf-msg" role="status" aria-label="Zaabu is replying">
          <span className="cf-avatar cf-avatar-orb" aria-hidden="true">
            <ThinkingOrb state={CAMPFIRE_ORB_STATE.sending} size={20} theme="light" />
          </span>
          <div className="cf-bubble cf-typing">
            <span className="cf-dot" />
            <span className="cf-dot" />
            <span className="cf-dot" />
          </div>
        </div>
      )}
      {partialReply && <div className="cf-msg"><span className="cf-avatar cf-avatar-orb" aria-hidden="true"><ThinkingOrb state={CAMPFIRE_ORB_STATE.sending} size={20} theme="light" /></span><div className="cf-bubble serif"><p>{partialReply}</p></div></div>}
      {error && <div className="cf-error" role="alert">{error}</div>}
    </div>
    {image && <div className="cf-media-preview-bar"><img src={image.previewUrl} alt="Image to attach" className="cf-media-thumb" /><button type="button" className="cf-media-remove" onClick={removeImage} aria-label="Remove image">x</button></div>}
    {deviceDraftNotice && <p className="cf-draft-notice" role="status"><span>{deviceDraftNotice}</span> {input && <button type="button" className="cf-discard-btn" onClick={discardDraft}>Discard device draft</button>}</p>}
    <form className="cf-inputbar" onSubmit={(event) => { event.preventDefault(); void submit("send"); }}>
      <input ref={fileInput} type="file" accept="image/*" className="cf-file-input-hidden" onChange={pickImage} aria-label="Attach an image" />
      <button type="button" className="cf-attach-btn" onClick={() => fileInput.current?.click()} disabled={sending} aria-label="Attach an image"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14.5 4h-5L8 6H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3z" /><circle cx="12" cy="12.5" r="3" /></svg></button>
      <input className="cf-input" value={input} onChange={(event) => updateDraft(event.target.value)} disabled={sending} placeholder="Share a memory..." aria-label="Share a memory with Zaabu" />
      <button type="button" className="cf-save-btn" disabled={sending || (!input.trim() && !image)} onClick={() => void submit("save_only")}>Save &amp; leave</button>
      <button type="submit" className="cf-send" disabled={sending || (!input.trim() && !image)} aria-label="Send memory to Zaabu">{sending ? <span className="cf-spinner" /> : "Send"}</button>
    </form>
  </div>;
}
