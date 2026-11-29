/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Minimalist, accessible modal video player for YouTube eyewitness clips and sightings.
 */

import { useEffect, type ReactElement } from "react";
import "./YouTubeModalPlayer.css";

interface YouTubeModalPlayerProps {
  videoId?: string | null;
  videoUrl?: string | null;
  title?: string | null;
  onClose: () => void;
}

export function YouTubeModalPlayer({
  videoId,
  videoUrl,
  title,
  onClose,
}: YouTubeModalPlayerProps): ReactElement | null {
  const hasVideo = Boolean(videoId || videoUrl);

  useEffect(() => {
    if (!hasVideo) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [hasVideo, onClose]);

  if (!hasVideo) return null;

  return (
    <div
      className="yt-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title || "Video player"}
      onClick={onClose}
    >
      <div className="yt-modal-container" onClick={(e) => e.stopPropagation()}>
        <div className="yt-modal-header">
          <div className="yt-modal-title">
            <span className="yt-play-icon" aria-hidden="true">▶</span>
            <span>{title || "Expedition Video Clip"}</span>
          </div>
          <button
            type="button"
            className="yt-modal-close"
            aria-label="Close video player"
            onClick={onClose}
          >
            ✕
          </button>
        </div>

        <div className="yt-video-wrapper">
          {videoUrl ? (
            <video
              src={videoUrl}
              controls
              autoPlay
              playsInline
              aria-label={title || "Safari Eyewitness Video"}
              style={{
                position: "absolute",
                top: 0,
                left: 0,
                width: "100%",
                height: "100%",
                border: "none",
                objectFit: "contain",
                background: "#000",
              }}
            />
          ) : (
            <iframe
              src={`https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&rel=0&modestbranding=1`}
              title={title || "Safari Eyewitness Video"}
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen
            />
          )}
        </div>
      </div>
    </div>
  );
}
