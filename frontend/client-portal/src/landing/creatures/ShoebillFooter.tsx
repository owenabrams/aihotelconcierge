/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import type { CompanyBranding } from "../../api";

export interface ShoebillFooterProps {
  company: CompanyBranding;
  onShowClassicStart: () => void;
  onSwitchOutfitter: () => void;
  paused?: boolean;
}

export function ShoebillFooter({ company, onShowClassicStart, onSwitchOutfitter, paused = false }: ShoebillFooterProps): ReactElement {
  const sceneRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const completedRef = useRef(false);
  const [reduced, setReduced] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );

  useEffect(() => {
    const scene = sceneRef.current;
    const video = videoRef.current;
    if (!scene || !video) return undefined;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const start = (): void => {
      if (completedRef.current || motion.matches || paused) return;
      video.play().catch(() => undefined);
    };
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) start();
    }, { threshold: 0.3 });
    const onMotionChange = (event: MediaQueryListEvent): void => {
      setReduced(event.matches);
      if (event.matches) video.pause();
    };
    observer.observe(scene);
    motion.addEventListener("change", onMotionChange);
    return () => {
      observer.disconnect();
      motion.removeEventListener("change", onMotionChange);
    };
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || completedRef.current || reduced) return;
    if (paused) video.pause();
    else if ((sceneRef.current?.getBoundingClientRect().top ?? Infinity) < window.innerHeight) video.play().catch(() => undefined);
  }, [paused, reduced]);

  return (
    <footer className="bt-landing__footer bt-shoebill" data-component-id="footer-shoebill">
      <div className="bt-shoebill__grid" aria-hidden="true" />
      <div className="bt-shoebill__scene" aria-hidden="true" ref={sceneRef}>
        <img className="bt-shoebill__still" src="/client/landing/creatures/shoebill/final.webp" alt="" decoding="async" loading="lazy" />
        {!reduced && (
          <video
            ref={videoRef}
            className="bt-shoebill__video"
            poster="/client/landing/creatures/shoebill/final.webp"
            muted
            playsInline
            preload="none"
            onEnded={(event) => {
              completedRef.current = true;
              event.currentTarget.pause();
            }}
            onError={(event) => { event.currentTarget.style.display = "none"; }}
          >
            <source src="/client/landing/creatures/shoebill/entrance.webm" type="video/webm; codecs=vp9" />
            <source src="/client/landing/creatures/shoebill/entrance.mp4" type="video/mp4" />
          </video>
        )}
        <div className="bt-shoebill__reeds" />
      </div>
      <div className="bt-shoebill__panel">
        <div className="bt-shoebill__links">
          {company.support_email && <a href={`mailto:${company.support_email}`}>{company.support_email}</a>}
          <a href="https://www.instagram.com/bigtensafarisug/" target="_blank" rel="noreferrer">@bigtensafarisug</a>
          <button type="button" onClick={onShowClassicStart} data-component-id="btn-landing-footer-resume">Resume my journey</button>
          <button type="button" onClick={onSwitchOutfitter} data-component-id="btn-landing-footer-switch-outfitter">Switch outfitter</button>
        </div>
        <p className="bt-shoebill__copy">&copy; {new Date().getFullYear()} {company.name}. Uganda-first, ten journeys across Africa.</p>
        <p className="bt-shoebill__credit">Wildlife sequences generated with Google Vertex AI Veo.</p>
      </div>
    </footer>
  );
}
