/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Photorealistic, generated mountain-gorilla sequence. Fifty ordered frames
 * follow the pointer. After nine seconds without input, the gorilla makes a
 * slow autonomous sweep. Reduced-motion users receive one still image.
 */

import { useEffect, useRef } from "react";
import type { ReactElement } from "react";

import {
  GORILLA_FRAME_COUNT,
  idleSweepFrame,
  isIdle,
  pointerToFrame,
} from "./gorillaMath";

const frameUrl = (frame: number): string =>
  `/client/landing/creatures/gorilla/frame-${String(frame + 1).padStart(2, "0")}.webp`;

export function GorillaHero({ paused = false }: { paused?: boolean }): ReactElement {
  const wrapRef = useRef<HTMLDivElement>(null);
  const imageRef = useRef<HTMLImageElement>(null);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    const wrap = wrapRef.current;
    const image = imageRef.current;
    if (!wrap || !image) return undefined;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const finePointer = window.matchMedia("(pointer: fine)").matches;
    const cachedFrames = new Map<number, HTMLImageElement>();
    const loadFrame = (index: number): HTMLImageElement => {
      const cached = cachedFrames.get(index);
      if (cached) return cached;
      const frame = new Image();
      frame.decoding = "async";
      frame.src = frameUrl(index);
      cachedFrames.set(index, frame);
      if (cachedFrames.size > 12) {
        const oldest = cachedFrames.keys().next().value;
        if (typeof oldest === "number" && oldest !== index) cachedFrames.delete(oldest);
      }
      return frame;
    };

    const centerFrame = Math.floor(GORILLA_FRAME_COUNT / 2);
    let frameIndex = -1;
    let targetFrame = centerFrame;
    let lastInput = performance.now();
    let idleStarted = 0;
    let raf = 0;
    let visible = true;

    const draw = (next: number): void => {
      const clamped = Math.max(0, Math.min(GORILLA_FRAME_COUNT - 1, Math.round(next)));
      if (clamped === frameIndex) return;
      const nextImage = loadFrame(clamped);
      void nextImage.decode().then(() => {
        frameIndex = clamped;
        image.src = nextImage.src;
      }).catch(() => undefined);
    };

    const onPointerMove = (event: PointerEvent): void => {
      if (motion.matches || pausedRef.current) return;
      targetFrame = pointerToFrame(event.clientX, 0, window.innerWidth);
      lastInput = performance.now();
      idleStarted = 0;
    };

    const tick = (now: number): void => {
      if (!visible || motion.matches) return;
      if (!pausedRef.current) {
        if (isIdle(lastInput, now)) {
          if (idleStarted === 0) idleStarted = now;
          targetFrame = idleSweepFrame(now - idleStarted);
        }
        const delta = targetFrame - frameIndex;
        draw(Math.abs(delta) < 1 ? targetFrame : frameIndex + Math.sign(delta) * Math.max(1, Math.abs(delta) * 0.16));
      }
      raf = window.requestAnimationFrame(tick);
    };

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? false;
      window.cancelAnimationFrame(raf);
      if (visible && !motion.matches) raf = window.requestAnimationFrame(tick);
    });
    observer.observe(wrap);

    const onMotionChange = (): void => {
      window.cancelAnimationFrame(raf);
      if (motion.matches) {
        image.src = "/client/landing/creatures/gorilla/still.webp";
      } else if (visible) {
        lastInput = performance.now();
        targetFrame = frameIndex < 0 ? centerFrame : frameIndex;
        raf = window.requestAnimationFrame(tick);
      }
    };

    if (finePointer) window.addEventListener("pointermove", onPointerMove, { passive: true });
    motion.addEventListener("change", onMotionChange);
    draw(centerFrame);
    if (!motion.matches) raf = window.requestAnimationFrame(tick);

    return () => {
      window.cancelAnimationFrame(raf);
      observer.disconnect();
      if (finePointer) window.removeEventListener("pointermove", onPointerMove);
      motion.removeEventListener("change", onMotionChange);
    };
  }, []);

  return (
    <div ref={wrapRef} className="bt-creature bt-creature--gorilla" aria-hidden="true">
      <img
        ref={imageRef}
        src="/client/landing/creatures/gorilla/still.webp"
        alt=""
        decoding="async"
        fetchPriority="high"
      />
    </div>
  );
}
