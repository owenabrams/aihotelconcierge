export type SpeechState =
  | { status: "idle"; transcript: string }
  | { status: "listening"; transcript: string }
  | { status: "unsupported"; transcript: string }
  | { status: "denied"; transcript: string }
  | { status: "no-speech"; transcript: string }
  | { status: "cancelled"; transcript: string };

export type SpeechAction =
  | { type: "start" }
  | { type: "result"; transcript: string }
  | { type: "unsupported" }
  | { type: "denied" }
  | { type: "no-speech" }
  | { type: "cancel" }
  | { type: "edit"; transcript: string };

export function speechReducer(state: SpeechState, action: SpeechAction): SpeechState {
  switch (action.type) {
    case "start": return { status: "listening", transcript: state.transcript };
    case "result": return { status: "idle", transcript: action.transcript };
    case "unsupported": return { status: "unsupported", transcript: state.transcript };
    case "denied": return { status: "denied", transcript: state.transcript };
    case "no-speech": return { status: "no-speech", transcript: state.transcript };
    case "cancel": return { status: "cancelled", transcript: state.transcript };
    case "edit": return { status: "idle", transcript: action.transcript };
  }
}
