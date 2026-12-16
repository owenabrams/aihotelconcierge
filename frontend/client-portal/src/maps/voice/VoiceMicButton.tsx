/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * "Talk to It!" GEV Voice Microphone Concierge & Intent Engine.
 *
 * Features:
 * 1. Native Web Speech API (SpeechRecognition / webkitSpeechRecognition) for real-time local STT.
 * 2. Natural voice intent parser for flight cruise, speed governor (0.25× gentle to 2.0× swift),
 *    camera perspectives (cockpit, globe, north-up), and safari/Himalayan locations.
 * 3. Graceful fallback on microphone permission block or non-speech browsers with an interactive
 *    quick-action voice command console & typed command input.
 * 4. Real-time feedback bubble with live transcription and visual confirmation checks.
 */

import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import type { MapCamera, MapPresetId } from "../mapTypes";

type VoiceStatus = "idle" | "requesting" | "listening" | "processing" | "speaking" | "error";

type Props = {
  camera: MapCamera | null;
  preset: MapPresetId;
  focusedEntityLabel?: string | null;
  onExecuteTool?: (toolName: string, args: Record<string, unknown>) => void;
};

// Web Speech API interface
interface IWindowSpeech extends Window {
  SpeechRecognition?: any;
  webkitSpeechRecognition?: any;
}

export function parseVoiceIntent(spoken: string): { toolName: string; args: Record<string, unknown>; feedback: string } | null {
  const s = spoken.toLowerCase().trim();

  // 1. Cruise & Replay Speed Governor
  if (
    s.includes("slow down") ||
    s.includes("slower") ||
    s.includes("gentle") ||
    s.includes("quarter speed") ||
    s.includes("reduce speed") ||
    s.includes("0.25")
  ) {
    return {
      toolName: "set_replay_speed",
      args: { multiplier: 0.25 },
      feedback: "Reduced flight speed to 0.25× (Gentle scenic drift)",
    };
  }

  if (s.includes("half speed") || s.includes("relaxed speed") || s.includes("0.5")) {
    return {
      toolName: "set_replay_speed",
      args: { multiplier: 0.5 },
      feedback: "Set flight speed to 0.5× (Relaxed panoramic glide)",
    };
  }

  if (
    s.includes("normal speed") ||
    s.includes("standard speed") ||
    s.includes("regular speed") ||
    s.includes("1x") ||
    s.includes("1.0")
  ) {
    return {
      toolName: "set_replay_speed",
      args: { multiplier: 1.0 },
      feedback: "Set flight speed to 1.0× (Standard cruise pace)",
    };
  }

  if (s.includes("speed up") || s.includes("faster") || s.includes("fast") || s.includes("1.5")) {
    return {
      toolName: "set_replay_speed",
      args: { multiplier: 1.5 },
      feedback: "Increased flight speed to 1.5× (Swift overview)",
    };
  }

  if (s.includes("double speed") || s.includes("maximum speed") || s.includes("2x") || s.includes("2.0")) {
    return {
      toolName: "set_replay_speed",
      args: { multiplier: 2.0 },
      feedback: "Set flight speed to 2.0× (Expedition transit)",
    };
  }

  // 2. Continuous Trail Cruise
  if (
    s.includes("start cruise") ||
    s.includes("fly trail") ||
    s.includes("trail cruise") ||
    s.includes("cruise mode") ||
    s.includes("follow route") ||
    s.includes("follow trail") ||
    s.includes("cruise flight")
  ) {
    return {
      toolName: "start_trail_cruise",
      args: {},
      feedback: "Initiating Continuous Trail Cruise flight",
    };
  }

  if (
    s.includes("pause cruise") ||
    s.includes("resume cruise") ||
    s.includes("pause flight")
  ) {
    return {
      toolName: "pause_trail_cruise",
      args: {},
      feedback: "Toggled Trail Cruise pause",
    };
  }

  if (
    s.includes("stop cruise") ||
    s.includes("exit cruise") ||
    s.includes("cancel cruise") ||
    s.includes("exit flight")
  ) {
    return {
      toolName: "stop_trail_cruise",
      args: {},
      feedback: "Stopping Trail Cruise flight",
    };
  }

  if (s.includes("next beat") || s.includes("next stop")) {
    return {
      toolName: "next_beat",
      args: {},
      feedback: "Advancing to next story beat",
    };
  }

  if (s.includes("prev beat") || s.includes("previous beat") || s.includes("previous stop")) {
    return {
      toolName: "prev_beat",
      args: {},
      feedback: "Returning to previous story beat",
    };
  }

  if (s.includes("play story") || s.includes("play beats") || s.includes("start story")) {
    return {
      toolName: "play_replay",
      args: {},
      feedback: "Starting guided beat playback",
    };
  }

  // 3. Perspectives & Camera Orientation
  if (
    s.includes("cockpit") ||
    s.includes("first person") ||
    s.includes("eye level") ||
    s.includes("driver view") ||
    s.includes("ground level")
  ) {
    return {
      toolName: "enter_cockpit_view",
      args: {},
      feedback: "Entering Eye-Level Cockpit perspective",
    };
  }

  if (
    s.includes("globe") ||
    s.includes("space") ||
    s.includes("orbit") ||
    s.includes("zoom out") ||
    s.includes("whole world") ||
    s.includes("overview")
  ) {
    return {
      toolName: "zoom_to_globe",
      args: {},
      feedback: "Ascending to High-Altitude Globe Overview",
    };
  }

  if (
    s.includes("north") ||
    s.includes("align north") ||
    s.includes("orient north") ||
    s.includes("reset heading") ||
    s.includes("zero heading")
  ) {
    return {
      toolName: "reset_north",
      args: {},
      feedback: "Aligning camera North-Up (0° heading)",
    };
  }

  // 4. Expeditions & Street Level
  if (s.includes("expedition") || s.includes("mission") || s.includes("stories") || s.includes("scenic trail")) {
    return {
      toolName: "open_missions",
      args: {},
      feedback: "Opening Curated Expeditions drawer",
    };
  }

  if (s.includes("3d lodge") || s.includes("lodge walk") || s.includes("opengeoworld")) {
    return {
      toolName: "open_lodge_walk",
      args: {},
      feedback: "Opening OpenGeoWorld 3D Lodge Walk",
    };
  }

  if (s.includes("street level") || s.includes("panorama") || s.includes("ground inspection")) {
    return {
      toolName: "open_street_level",
      args: {},
      feedback: "Opening Ground Street-Level Viewer",
    };
  }

  // 5. Explicit navigation verbs
  const flyMatch = s.match(/(?:fly to|go to|take me to|navigate to|head to|show|view|find)\s+(.+)/i);
  if (flyMatch) {
    const dest = flyMatch[1].replace(/[.,?!]/g, "").trim();
    return {
      toolName: "fly_to_location",
      args: { location_name: dest },
      feedback: `Navigating to ${dest}`,
    };
  }

  // 6. Direct park & landmark mentions
  if (s.includes("bwindi")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "bwindi" },
      feedback: "Navigating to Bwindi Impenetrable Gorilla Forest",
    };
  }

  if (s.includes("kazinga") || s.includes("queen elizabeth")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "kazinga" },
      feedback: "Navigating to Kazinga Channel & Queen Elizabeth NP",
    };
  }

  if (s.includes("serengeti")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "serengeti" },
      feedback: "Navigating to Serengeti National Park",
    };
  }

  if (s.includes("mara river") || s.includes("mara")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "mara river" },
      feedback: "Navigating to Mara River Great Migration Crossing",
    };
  }

  if (s.includes("ngorongoro")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "ngorongoro" },
      feedback: "Navigating to Ngorongoro Crater Conservation Area",
    };
  }

  if (s.includes("seronera")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "seronera" },
      feedback: "Navigating to Seronera Central Serengeti",
    };
  }

  if (s.includes("jinja") || s.includes("itanda") || s.includes("rafting") || s.includes("nile") || s.includes("bad place")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "jinja" },
      feedback: "Navigating to Jinja White Nile Rafting & Itanda Falls",
    };
  }

  if (s.includes("entebbe")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "entebbe" },
      feedback: "Navigating to Entebbe International Airport & Lake Victoria",
    };
  }

  if (s.includes("mbarara")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "mbarara" },
      feedback: "Navigating to Mbarara Waypoint",
    };
  }

  if (s.includes("ishasha")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "ishasha" },
      feedback: "Navigating to Ishasha Tree-Climbing Lion Sector",
    };
  }

  if (s.includes("rwenzori") || s.includes("margherita") || s.includes("bujuku") || s.includes("stanley")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "rwenzori" },
      feedback: "Navigating to Rwenzori Mountains & Margherita Peak",
    };
  }

  if (s.includes("elgon") || s.includes("sipi") || s.includes("wagagai")) {
    return {
      toolName: "fly_to_location",
      args: { location_name: "elgon" },
      feedback: "Navigating to Mount Elgon Caldera & Sipi Falls",
    };
  }

  return null;
}

export function VoiceMicButton({
  camera,
  preset,
  focusedEntityLabel,
  onExecuteTool,
}: Props): ReactElement {
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [transcript, setTranscript] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isConsoleOpen, setIsConsoleOpen] = useState(false);
  const [typedInput, setTypedInput] = useState("");

  const recognitionRef = useRef<any>(null);
  const feedbackTimerRef = useRef<number | null>(null);

  // Clean up timers & speech instances on unmount
  useEffect(() => {
    return () => {
      if (feedbackTimerRef.current != null) {
        window.clearTimeout(feedbackTimerRef.current);
      }
      if (recognitionRef.current != null) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
        recognitionRef.current = null;
      }
    };
  }, []);

  function executeIntent(intent: { toolName: string; args: Record<string, unknown>; feedback: string }) {
    setStatus("processing");
    setTranscript(intent.feedback);

    if (onExecuteTool) {
      onExecuteTool(intent.toolName, intent.args);
    }

    if (feedbackTimerRef.current != null) {
      window.clearTimeout(feedbackTimerRef.current);
    }
    feedbackTimerRef.current = window.setTimeout(() => {
      setStatus("idle");
      setTranscript(null);
    }, 3800);
  }

  function handleExecuteTyped(commandText: string) {
    if (!commandText.trim()) return;
    const intent = parseVoiceIntent(commandText);
    if (intent) {
      executeIntent(intent);
    } else {
      setStatus("processing");
      setTranscript(`Matching route stop for "${commandText.trim()}"...`);
      if (onExecuteTool) {
        onExecuteTool("fly_to_location", { location_name: commandText.trim() });
      }
      if (feedbackTimerRef.current != null) {
        window.clearTimeout(feedbackTimerRef.current);
      }
      feedbackTimerRef.current = window.setTimeout(() => {
        setStatus("idle");
        setTranscript(null);
      }, 3200);
    }
    setTypedInput("");
    setIsConsoleOpen(false);
  }

  async function handleToggleVoice() {
    if (status === "listening" || status === "processing") {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
      setStatus("idle");
      setTranscript(null);
      return;
    }

    setStatus("requesting");
    setErrorMessage(null);
    setTranscript(null);

    const win = window as unknown as IWindowSpeech;
    const SpeechRecognitionClass = win.SpeechRecognition || win.webkitSpeechRecognition;

    if (!SpeechRecognitionClass) {
      // Browser does not have speech recognition: show quick command console
      setStatus("error");
      setErrorMessage("Speech recognition not supported in this browser. Opening command console...");
      setIsConsoleOpen(true);
      setTimeout(() => setStatus("idle"), 2500);
      return;
    }

    try {
      const recognition = new SpeechRecognitionClass();
      recognitionRef.current = recognition;
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.lang = "en-US";

      recognition.onstart = () => {
        setStatus("listening");
        setTranscript("Listening... Speak a command (e.g. 'Slow down', 'Start cruise', 'Fly to Bwindi')");
      };

      recognition.onresult = (event: any) => {
        let interim = "";
        let final = "";

        for (let i = event.resultIndex; i < event.results.length; ++i) {
          const item = event.results[i];
          if (item.isFinal) {
            final += item[0].transcript;
          } else {
            interim += item[0].transcript;
          }
        }

        const currentSpoken = (final || interim).trim();
        if (currentSpoken) {
          setTranscript(`"${currentSpoken}"`);
        }

        if (final.trim()) {
          const intent = parseVoiceIntent(final);
          if (intent) {
            executeIntent(intent);
          } else {
            // General query fallback
            setStatus("processing");
            setTranscript(`"${final.trim()}" — Searching route waypoints...`);
            if (onExecuteTool) {
              onExecuteTool("fly_to_location", { location_name: final.trim() });
            }
            setTimeout(() => {
              setStatus("idle");
              setTranscript(null);
            }, 3500);
          }
        }
      };

      recognition.onerror = (event: any) => {
        console.warn("Speech recognition error:", event.error);
        if (event.error === "not-allowed" || event.error === "permission-denied") {
          setStatus("error");
          setErrorMessage("Microphone access blocked. Use the Voice Console below!");
          setIsConsoleOpen(true);
        } else if (event.error === "no-speech") {
          setStatus("idle");
          setTranscript(null);
        } else {
          setStatus("error");
          setErrorMessage(`Mic error: ${event.error || "unavailable"}`);
          setTimeout(() => setStatus("idle"), 3000);
        }
      };

      recognition.onend = () => {
        setStatus((prev) => (prev === "listening" ? "idle" : prev));
      };

      recognition.start();
    } catch (err) {
      console.warn("Could not start speech recognition:", err);
      setStatus("error");
      setErrorMessage("Could not initialize microphone. Opening command console...");
      setIsConsoleOpen(true);
      setTimeout(() => setStatus("idle"), 3000);
    }
  }

  const quickCommands = [
    { label: "Slow Down (0.25x Gentle)", command: "slow down" },
    { label: "Start Trail Cruise", command: "start cruise" },
    { label: "Pause / Resume Cruise", command: "pause cruise" },
    { label: "Speed Up (1.5x Swift)", command: "speed up" },
    { label: "Fly to Bwindi Forest", command: "fly to bwindi" },
    { label: "Fly to Kazinga Channel", command: "fly to kazinga" },
    { label: "Fly to Serengeti NP", command: "fly to serengeti" },
    { label: "Fly to Mara River", command: "fly to mara river" },
    { label: "Fly to Jinja Nile Rafting", command: "fly to jinja" },
    { label: "Fly to Rwenzori Mountains", command: "fly to rwenzori" },
    { label: "Fly to Mount Elgon & Sipi", command: "fly to elgon" },
    { label: "Eye-Level Cockpit", command: "cockpit" },
    { label: "Reset Corridor Framing", command: "zoom to globe" },
    { label: "Align North-Up", command: "align north" },
  ];

  return (
    <div className="voice-mic-container">
      {/* Primary GEV MIC Toggle Button */}
      <button
        type="button"
        className={`gev-mic-btn status-${status}`}
        onClick={() => void handleToggleVoice()}
        aria-label="Toggle GEV Voice Microphone"
        title="Click GEV MIC and speak commands like 'Slow down', 'Fly to Bwindi', 'Start cruise'"
      >
        <svg className="mic-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
          <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
          <line x1="12" y1="19" x2="12" y2="23" />
        </svg>
        <span className="mic-label">
          {status === "idle" && "GEV MIC"}
          {status === "requesting" && "STARTING..."}
          {status === "listening" && "LISTENING..."}
          {status === "processing" && "EXECUTING..."}
          {status === "speaking" && "SPEAKING..."}
          {status === "error" && "MIC RECOVERY"}
        </span>
        {status === "listening" && <span className="mic-pulse-wave" aria-hidden="true" />}
      </button>

      {/* Voice Console Shortcut Pill (allows instant one-click commands & manual typing) */}
      <button
        type="button"
        className="voice-console-trigger-btn"
        onClick={() => setIsConsoleOpen((prev) => !prev)}
        title="Open GEV Voice & Quick Command Console"
        aria-label="Open Voice Commands Console"
      >
        Commands
      </button>

      {/* Error Toast */}
      {errorMessage && (
        <div className="voice-error-toast" role="alert">
          {errorMessage}
        </div>
      )}

      {/* Live Transcript Bubble */}
      {transcript && (
        <div className="voice-transcript-bubble" role="status">
          <span className="transcript-text">{transcript}</span>
        </div>
      )}

      {/* Quick Voice Commands & Manual Console Modal */}
      {isConsoleOpen && (
        <div
          className="voice-commands-modal"
          role="dialog"
          aria-label="GEV Voice & Intent Command Console"
        >
          <div className="voice-modal-header">
            <span className="voice-modal-title">GEV VOICE &amp; INTENT CONSOLE</span>
            <button
              type="button"
              className="voice-modal-close"
              onClick={() => setIsConsoleOpen(false)}
              aria-label="Close Voice Console"
            >
              ✕
            </button>
          </div>

          <p className="voice-modal-subtitle">
            Speak into the mic or tap any command below to direct the map and flight speed:
          </p>

          {/* Quick Action Pills Grid */}
          <div className="voice-quick-grid">
            {quickCommands.map((item) => (
              <button
                key={item.command}
                type="button"
                className="voice-quick-chip"
                onClick={() => handleExecuteTyped(item.command)}
              >
                {item.label}
              </button>
            ))}
          </div>

          {/* Manual Typed Command Input */}
          <form
            className="voice-typed-row"
            onSubmit={(e) => {
              e.preventDefault();
              handleExecuteTyped(typedInput);
            }}
          >
            <input
              type="text"
              className="voice-typed-input"
              placeholder="Or type: e.g. 'slow down', 'cockpit', 'fly to serengeti'..."
              value={typedInput}
              onChange={(e) => setTypedInput(e.target.value)}
              aria-label="Type a voice command"
            />
            <button
              type="submit"
              className="voice-typed-submit"
              disabled={!typedInput.trim()}
            >
              Execute ›
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
