import type { ReactElement } from "react";

export type PostTripPriorityInput = {
  hasMemories: boolean;
  replayCompleted: boolean;
  reflectionOpen: boolean;
  memoirReady: boolean;
  memoirRead: boolean;
  rated: boolean;
};

export type PostTripAction = "relive" | "reflect" | "memoir" | "feedback" | "share";

export function nextPostTripAction(input: PostTripPriorityInput): PostTripAction {
  if (!input.replayCompleted && input.hasMemories) return "relive";
  if (input.reflectionOpen || !input.hasMemories) return "reflect";
  if (input.memoirReady && !input.memoirRead) return "memoir";
  if (!input.rated) return "feedback";
  return "share";
}

const copy: Record<PostTripAction, { title: string; label: string }> = {
  relive: { title: "Relive your journey", label: "Open journey replay" },
  reflect: { title: "Keep one memory", label: "Reflect by the campfire" },
  memoir: { title: "Read your memoir", label: "Read your memoir" },
  feedback: { title: "Share feedback", label: "Rate your safari" },
  share: { title: "Share a memory", label: "Choose a story card" },
};

export function PostTripNextAction({ action, onChoose }: { action: PostTripAction; onChoose: () => void }): ReactElement {
  const item = copy[action];
  return <section className="posttrip-next-action" aria-labelledby="posttrip-next-title" data-component-id="posttrip-next-action">
    <p className="kicker">Continue your story</p><h2 id="posttrip-next-title" className="serif">{item.title}</h2>
    <button type="button" className="btn-primary" onClick={onChoose}>{item.label}</button>
  </section>;
}
