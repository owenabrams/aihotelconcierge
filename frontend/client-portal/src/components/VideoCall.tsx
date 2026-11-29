/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Jitsi Meet video call embed. Renders the Jitsi iframe in a responsive
 * container with a close button and loading/error states. The full Jitsi URL
 * (including #config params) is resolved server-side from the company's admin
 * settings, so operators can switch between self-hosted and cloud Jitsi
 * without touching client code.
 */

import { useCallback, useState } from "react";
import type { ReactElement } from "react";

interface VideoCallProps {
  /** Full Jitsi Meet URL (domain + room + #config params) from the server. */
  url: string;
  /** Domain label shown in the header (e.g. "meet.jit.si"). */
  domain: string;
  /** Called when the user closes the video call panel. */
  onClose: () => void;
}

export function VideoCall({ url, domain, onClose }: VideoCallProps): ReactElement {
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleLoad = useCallback(() => setLoaded(true), []);
  const handleError = useCallback(() => {
    setError("Could not load the video call. Check your connection and try again.");
  }, []);

  return (
    <div
      className="vc-wrap"
      role="dialog"
      aria-modal="true"
      aria-label="Video call with your safari specialist"
      data-component-id="panel-video-call"
    >
      <header className="vc-head">
        <div className="vc-head-left">
          <span className="vc-dot" aria-hidden="true" />
          <span className="vc-label">Video call</span>
          <span className="vc-domain">via {domain}</span>
        </div>
        <button
          className="vc-close"
          onClick={onClose}
          aria-label="End video call"
          data-component-id="btn-video-call-close"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M6 6l12 12M18 6 6 18" stroke="#6E5F49" strokeWidth="2.2" strokeLinecap="round" />
          </svg>
        </button>
      </header>

      <div className="vc-body">
        {error && (
          <div className="vc-error" role="alert">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="12" r="10" stroke="#b4552d" strokeWidth="2" />
              <path d="M12 8v4M12 16h.01" stroke="#b4552d" strokeWidth="2" strokeLinecap="round" />
            </svg>
            <p>{error}</p>
          </div>
        )}

        {!loaded && !error && (
          <div className="vc-loading" role="status">
            <span className="vc-spinner" aria-hidden="true" />
            <p>Connecting to video call…</p>
          </div>
        )}

        <iframe
          className={`vc-iframe${loaded ? " on" : ""}`}
          src={url}
          title="Jitsi Meet video call"
          allow="camera;microphone;fullscreen;display-capture"
          onLoad={handleLoad}
          onError={handleError}
          // Jitsi Meet requires these sandbox relaxations for WebRTC:
          //   allow-same-origin — the iframe needs its own origin for Jitsi's JS
          //   allow-scripts    — Jitsi Meet is a full JS SPA
          //   allow-forms      — pre-join / lobby forms
          //   allow-popups     — screensharing may open a popup
          sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
        />
      </div>

      <footer className="vc-foot">
        <p className="vc-foot-text">
          All video calls are private — only people with this link can join.
        </p>
      </footer>
    </div>
  );
}
