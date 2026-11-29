/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Fixed full-viewport Three.js environmental layer for the Big Ten Safaris
 * landing page (docs/landing/BIGTEN_LANDING_PROMPT.md). Procedural only --
 * no external textures, no postprocessing pass (grain/vignette are CSS,
 * see `landing.css`). Reads scroll progress itself (0 at the top of the
 * page, 1 at the bottom) and eases the sky from dawn haze -> golden hour ->
 * dusk, with a sun disc, a dark terrain/acacia-treeline silhouette, drifting
 * dust particles, and two or three small hot-air balloons.
 *
 * Lazy-loaded: `LandingPage.tsx` imports this module via `React.lazy`, so
 * `three` never lands in the main customer-journey bundle.
 *
 * Performance/accessibility contract (all implemented below):
 *  - `devicePixelRatio` capped at 1.5.
 *  - Particle counts halved under a 768px viewport width.
 *  - The render loop pauses when the tab is hidden (`visibilitychange`) and
 *    resumes on return.
 *  - `prefers-reduced-motion`: renders one static frame held at golden hour
 *    (no particle motion, no balloon drift, no scroll-driven sky, no pointer
 *    parallax) and does not start a `requestAnimationFrame` loop at all.
 *  - Pointer parallax only on `(pointer: fine)` devices.
 *  - Every geometry/material/texture and the renderer itself are disposed on
 *    unmount.
 */

import { useEffect, useRef } from "react";
import type { ReactElement } from "react";
import * as THREE from "three";

const REDUCED_MOTION_PROGRESS = 0.42; // holds the sky at golden hour

/** Sky colour stops: dawn haze -> golden hour -> dusk, sampled at t in [0,1]. */
const SKY_TOP_STOPS: [number, THREE.Color][] = [
  [0, new THREE.Color("#8fa8b0")],
  [0.42, new THREE.Color("#4d7fb0")],
  [1, new THREE.Color("#1b2540")],
];
const SKY_BOTTOM_STOPS: [number, THREE.Color][] = [
  [0, new THREE.Color("#f4d9a8")],
  [0.42, new THREE.Color("#e9a441")],
  [1, new THREE.Color("#c2461e")],
];

function sampleGradient(stops: [number, THREE.Color][], t: number): THREE.Color {
  const clamped = Math.min(1, Math.max(0, t));
  for (let i = 0; i < stops.length - 1; i++) {
    const [t0, c0] = stops[i];
    const [t1, c1] = stops[i + 1];
    if (clamped >= t0 && clamped <= t1) {
      const local = t1 === t0 ? 0 : (clamped - t0) / (t1 - t0);
      return c0.clone().lerp(c1, local);
    }
  }
  return stops[stops.length - 1][1].clone();
}

/** Ridge silhouette height at a given x, shared by the terrain mesh build
 *  loop and the acacia-placement loop below so treeline trunks always sit
 *  exactly on the terrain ridge instead of two copies of the same formula
 *  drifting apart. */
function ridgeAt(x: number): number {
  return Math.sin(x * 0.35) * 0.4 + Math.sin(x * 0.9 + 1.3) * 0.18;
}

/** Creates a `size`x`size` canvas, hands it to `draw` for 2D-context
 *  drawing, and wraps the result as a `THREE.CanvasTexture` with
 *  `needsUpdate` already set -- shared boilerplate for the four procedural
 *  texture factories below. */
function canvasTexture(size: number, draw: (ctx: CanvasRenderingContext2D, size: number) => void): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (ctx) draw(ctx, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.needsUpdate = true;
  return texture;
}

/** Draws a flat-topped acacia silhouette with an irregular canopy onto a
 *  canvas and returns it as a `THREE.CanvasTexture` for a foliage sprite.
 *  Procedural -- no image assets. Near-black green, deliberately uneven
 *  (a handful of overlapping lobes rather than one clean ellipse) so it
 *  reads as a tree, not a lollipop. */
function makeAcaciaTexture(): THREE.CanvasTexture {
  return canvasTexture(128, (ctx, size) => {
    ctx.clearRect(0, 0, size, size);
    ctx.fillStyle = "#0a150f";
    // Thin trunk, slightly leaning, tapering towards the canopy.
    ctx.beginPath();
    ctx.moveTo(size * 0.485, size * 0.98);
    ctx.lineTo(size * 0.5, size * 0.5);
    ctx.lineTo(size * 0.525, size * 0.5);
    ctx.lineTo(size * 0.515, size * 0.98);
    ctx.closePath();
    ctx.fill();
    // Irregular flat-topped canopy: a cluster of uneven overlapping lobes,
    // flattened along the top edge rather than one smooth ellipse.
    const lobes: [number, number, number, number][] = [
      [0.5, 0.42, 0.4, 0.13],
      [0.27, 0.47, 0.19, 0.09],
      [0.72, 0.46, 0.21, 0.1],
      [0.4, 0.37, 0.16, 0.08],
      [0.62, 0.39, 0.15, 0.075],
      [0.5, 0.33, 0.22, 0.055],
    ];
    for (const [cx, cy, rx, ry] of lobes) {
      ctx.beginPath();
      ctx.ellipse(size * cx, size * cy, size * rx, size * ry, 0, 0, Math.PI * 2);
      ctx.fill();
    }
    // Flatten the very top with a straight clip so the canopy silhouette
    // still reads as "flat-topped acacia" despite the irregular lobes.
    ctx.globalCompositeOperation = "destination-in";
    ctx.fillStyle = "#000";
    ctx.fillRect(0, size * 0.28, size, size);
    ctx.globalCompositeOperation = "source-over";
  });
}

/** Draws a small hot-air balloon silhouette (envelope + basket, thin rope
 *  lines, a couple of gore-panel seams for shading) in flat white onto a
 *  canvas. Left uncoloured on purpose -- the sprite material's `.color` is
 *  tinted per balloon and re-lit warmer/cooler each frame as scroll
 *  progress moves dawn -> dusk, without regenerating the texture. */
function makeBalloonTexture(): THREE.CanvasTexture {
  return canvasTexture(128, (ctx, size) => {
    ctx.clearRect(0, 0, size, size);
    // Envelope: a rounded "onion" shape, taller than wide, tapering to a
    // narrow neck rather than a plain sphere.
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.moveTo(size * 0.5, size * 0.06);
    ctx.bezierCurveTo(size * 0.86, size * 0.1, size * 0.9, size * 0.42, size * 0.72, size * 0.58);
    ctx.bezierCurveTo(size * 0.64, size * 0.64, size * 0.58, size * 0.64, size * 0.5, size * 0.66);
    ctx.bezierCurveTo(size * 0.42, size * 0.64, size * 0.36, size * 0.64, size * 0.28, size * 0.58);
    ctx.bezierCurveTo(size * 0.1, size * 0.42, size * 0.14, size * 0.1, size * 0.5, size * 0.06);
    ctx.closePath();
    ctx.fill();
    // Gore-panel seams (subtle shading, darker semi-transparent strokes)
    // for a bit of dimension without any real lighting.
    ctx.strokeStyle = "rgba(0, 0, 0, 0.22)";
    ctx.lineWidth = size * 0.012;
    for (const dx of [-0.16, -0.08, 0.08, 0.16]) {
      ctx.beginPath();
      ctx.moveTo(size * (0.5 + dx * 0.3), size * 0.09);
      ctx.quadraticCurveTo(size * (0.5 + dx * 1.15), size * 0.36, size * (0.5 + dx * 0.35), size * 0.63);
      ctx.stroke();
    }
    // Basket: a tiny trapezoid hanging below the neck.
    ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
    ctx.beginPath();
    ctx.moveTo(size * 0.44, size * 0.74);
    ctx.lineTo(size * 0.56, size * 0.74);
    ctx.lineTo(size * 0.58, size * 0.86);
    ctx.lineTo(size * 0.42, size * 0.86);
    ctx.closePath();
    ctx.fill();
    // Rigging lines connecting envelope neck to basket corners.
    ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
    ctx.lineWidth = size * 0.01;
    ctx.beginPath();
    ctx.moveTo(size * 0.5, size * 0.66);
    ctx.lineTo(size * 0.44, size * 0.74);
    ctx.moveTo(size * 0.5, size * 0.66);
    ctx.lineTo(size * 0.56, size * 0.74);
    ctx.stroke();
  });
}

/** Radial-gradient glow disc for the sun sprite -- procedural, no assets. */
function makeSunTexture(): THREE.CanvasTexture {
  return canvasTexture(256, (ctx, size) => {
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, "rgba(255, 244, 214, 1)");
    gradient.addColorStop(0.35, "rgba(255, 214, 140, 0.7)");
    gradient.addColorStop(1, "rgba(255, 214, 140, 0)");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
  });
}

/** Soft round dust/grass-seed particle sprite -- procedural, no assets. */
function makeDustTexture(): THREE.CanvasTexture {
  return canvasTexture(32, (ctx, size) => {
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, "rgba(244, 235, 221, 0.9)");
    gradient.addColorStop(1, "rgba(244, 235, 221, 0)");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
  });
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function isFinePointer(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(pointer: fine)").matches;
}

export default function LandingScene(): ReactElement {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    // WebGL guard (review P1): `THREE.WebGLRenderer`'s constructor throws
    // synchronously when WebGL is unavailable (disabled, blocklisted GPU,
    // headless CI, `webgl.disabled` prefs, etc). That throw happens inside
    // this effect, not during render, so `LandingSceneBoundary`'s render-phase
    // error boundary alone cannot catch it. Probe for a context first, and
    // also wrap construction in try/catch, then bail out cleanly -- leaving
    // the container empty so the CSS gradient background and CTAs still show
    // -- instead of letting the error propagate and unmount the whole page.
    const probeCanvas = document.createElement("canvas");
    const hasWebGL = !!(probeCanvas.getContext("webgl2") || probeCanvas.getContext("webgl"));
    if (!hasWebGL) return undefined;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    } catch (err) {
      // eslint-disable-next-line no-console -- surfaced for debugging only; the page still renders its CSS fallback.
      console.warn("LandingScene: WebGL renderer failed to initialize, falling back to CSS background", err);
      return undefined;
    }

    let reduced = prefersReducedMotion();
    const finePointer = isFinePointer();

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, window.innerWidth / window.innerHeight, 0.1, 100);
    camera.position.set(0, 0.6, 6);

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(window.innerWidth, window.innerHeight);
    container.appendChild(renderer.domElement);

    const disposables: Array<{ dispose: () => void }> = [];
    const track = <T extends { dispose: () => void }>(item: T): T => {
      disposables.push(item);
      return item;
    };

    // -- Sky dome: a big inverted sphere whose material colour we update
    // every frame from the dawn/golden/dusk gradient sampled at scroll
    // progress. A vertex-colour gradient (top vs horizon) is baked once.
    const skyGeometry = track(new THREE.SphereGeometry(50, 24, 16));
    const skyColors = new Float32Array(skyGeometry.attributes.position.count * 3);
    skyGeometry.setAttribute("color", new THREE.BufferAttribute(skyColors, 3));
    const skyMaterial = track(
      new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide, fog: false }),
    );
    const sky = new THREE.Mesh(skyGeometry, skyMaterial);
    scene.add(sky);

    function paintSky(progress: number): void {
      const top = sampleGradient(SKY_TOP_STOPS, progress);
      const bottom = sampleGradient(SKY_BOTTOM_STOPS, progress);
      const positions = skyGeometry.attributes.position;
      const colors = skyGeometry.attributes.color as THREE.BufferAttribute;
      for (let i = 0; i < positions.count; i++) {
        const y = positions.getY(i);
        const t = Math.min(1, Math.max(0, (y + 50) / 100));
        const mixed = bottom.clone().lerp(top, t);
        colors.setXYZ(i, mixed.r, mixed.g, mixed.b);
      }
      colors.needsUpdate = true;
      renderer.setClearColor(bottom);
    }

    // -- Terrain silhouette: a low, wide dark ridge across the bottom third.
    const terrainGeometry = track(new THREE.PlaneGeometry(60, 6, 40, 1));
    const posAttr = terrainGeometry.attributes.position;
    for (let i = 0; i < posAttr.count; i++) {
      const x = posAttr.getX(i);
      posAttr.setY(i, posAttr.getY(i) + ridgeAt(x));
    }
    posAttr.needsUpdate = true;
    const terrainMaterial = track(new THREE.MeshBasicMaterial({ color: 0x0b1712 }));
    const terrain = new THREE.Mesh(terrainGeometry, terrainMaterial);
    terrain.position.set(0, -3, -6);
    scene.add(terrain);

    // -- Acacia treeline: a handful of sprites scattered along the ridge,
    // never above the horizon band, smaller the further back they sit
    // (basic perspective: scale shrinks as |z| grows).
    const acaciaTexture = track(makeAcaciaTexture());
    const acaciaMaterial = track(
      new THREE.SpriteMaterial({ map: acaciaTexture, transparent: true, depthWrite: false, opacity: 0.85 }),
    );
    const acaciaCount = window.innerWidth < 768 ? 4 : 6;
    for (let i = 0; i < acaciaCount; i++) {
      const sprite = new THREE.Sprite(acaciaMaterial);
      const jitter = Math.sin(i * 3.1) * 0.9;
      const x = (i / Math.max(1, acaciaCount - 1) - 0.5) * 15 + jitter;
      const depth = -6 - (i % 3) * 1.6 - Math.abs(Math.sin(i * 2.3)) * 1.2; // -6..-11
      const perspective = 6 / -depth; // smaller further away
      const scale = (0.55 + Math.sin(i * 1.7) * 0.15) * perspective;
      sprite.scale.set(scale, scale, 1);
      sprite.position.set(x, ridgeAt(x) - scale * 0.32, depth);
      sprite.renderOrder = 1;
      scene.add(sprite);
    }

    // -- Sun: soft, low-alpha, sky band only, always drawn behind
    // everything else via an explicit render order.
    const sunTexture = track(makeSunTexture());
    const sunMaterial = track(
      new THREE.SpriteMaterial({ map: sunTexture, transparent: true, depthWrite: false, opacity: 0.5 }),
    );
    const sun = new THREE.Sprite(sunMaterial);
    sun.scale.set(2.4, 2.4, 1);
    sun.renderOrder = -1;
    scene.add(sun);

    // -- Dust / grass-seed particles.
    const dustTexture = track(makeDustTexture());
    const dustCount = window.innerWidth < 768 ? 90 : 180;
    const dustGeometry = track(new THREE.BufferGeometry());
    const dustPositions = new Float32Array(dustCount * 3);
    const dustSpeeds = new Float32Array(dustCount);
    for (let i = 0; i < dustCount; i++) {
      dustPositions[i * 3] = (Math.random() - 0.5) * 16;
      dustPositions[i * 3 + 1] = Math.random() * 5 - 2.5;
      dustPositions[i * 3 + 2] = (Math.random() - 0.5) * 8 - 2;
      dustSpeeds[i] = 0.05 + Math.random() * 0.12;
    }
    dustGeometry.setAttribute("position", new THREE.BufferAttribute(dustPositions, 3));
    const dustMaterial = track(
      new THREE.PointsMaterial({
        map: dustTexture,
        size: 0.12,
        transparent: true,
        depthWrite: false,
        opacity: 0.55,
      }),
    );
    const dust = new THREE.Points(dustGeometry, dustMaterial);
    scene.add(dust);

    // -- Balloons: two or three, small and distant, confined to the sky
    // band well above the horizon (never below ~45% of the viewport) --
    // a silhouette sprite per balloon, gently rising/drifting, tinted
    // warmer at dawn and darker at dusk each frame (see renderFrame).
    const balloonTexture = track(makeBalloonTexture());
    // Warm balloon envelope tones only (amber, red-orange, gold) -- never a
    // cool hue, which would read as a stray cyan dot rather than a balloon.
    const balloonHues = [0.08, 0.02, 0.12];
    const balloonCount = window.innerWidth < 768 ? 2 : 3;
    type Balloon = { sprite: THREE.Sprite; material: THREE.SpriteMaterial; hue: number; baseX: number; baseY: number };
    const balloons: Balloon[] = [];
    for (let i = 0; i < balloonCount; i++) {
      const material = track(
        new THREE.SpriteMaterial({ map: balloonTexture, transparent: true, depthWrite: false, opacity: 0.72 }),
      ) as THREE.SpriteMaterial;
      const sprite = new THREE.Sprite(material);
      const z = -10 - i * 2.4;
      const height = 0.42 - i * 0.05;
      sprite.scale.set(height * 0.75, height, 1);
      const baseX = -3 + i * 3;
      const baseY = 1.3 + i * 0.45; // always comfortably in the sky band
      sprite.position.set(baseX, baseY, z);
      sprite.renderOrder = 1;
      scene.add(sprite);
      balloons.push({ sprite, material, hue: balloonHues[i % balloonHues.length], baseX, baseY });
    }

    // -- Pointer parallax target (fine pointers only). Attached
    // unconditionally -- whether it's actually *applied* each frame is
    // gated on the live `reduced` flag inside `renderFrame`, so toggling
    // `prefers-reduced-motion` mid-session (see `onReducedMotionChange`
    // below) takes effect without needing to add/remove this listener.
    const pointer = { x: 0, y: 0 };
    function onPointerMove(event: PointerEvent): void {
      pointer.x = (event.clientX / window.innerWidth - 0.5) * 2;
      pointer.y = (event.clientY / window.innerHeight - 0.5) * 2;
    }
    if (finePointer) {
      window.addEventListener("pointermove", onPointerMove);
    }

    // -- Scroll progress (0 at top, 1 at bottom of the document). Also
    // attached unconditionally for the same live-toggle reason: while
    // `reduced` is true, `progress` is pinned to `REDUCED_MOTION_PROGRESS`
    // by `onReducedMotionChange`/the render loop guard below, so a
    // background scroll listener updating this variable is harmless.
    let progress = reduced ? REDUCED_MOTION_PROGRESS : 0;
    function readScrollProgress(): number {
      const doc = document.documentElement;
      const max = doc.scrollHeight - window.innerHeight;
      if (max <= 0) return 0;
      return Math.min(1, Math.max(0, window.scrollY / max));
    }
    function onScroll(): void {
      progress = readScrollProgress();
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    if (!reduced) {
      progress = readScrollProgress();
    }

    function onResize(): void {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight);
    }
    window.addEventListener("resize", onResize);

    let running = true;
    let rafId: number | null = null;

    function onVisibility(): void {
      running = document.visibilityState === "visible";
      if (!running) {
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
        return;
      }
      // Guard on `rafId === null` so a rapid hidden/visible flap (or a
      // still-pending frame from before the tab was hidden) never stacks up
      // more than one live `requestAnimationFrame` loop.
      if (!reduced && rafId === null) {
        rafId = requestAnimationFrame(animate);
      }
    }
    document.addEventListener("visibilitychange", onVisibility);

    // Plain elapsed-seconds tracker (avoids the deprecated `THREE.Clock`).
    const clockStart = performance.now();
    function elapsedSeconds(): number {
      return (performance.now() - clockStart) / 1000;
    }

    function renderFrame(t: number): void {
      // Sun arcs across the sky as progress goes 0 -> 1 (dawn -> dusk),
      // staying high in the sky band (top ~40% of the viewport).
      const angle = Math.PI * (0.08 + t * 0.84);
      sun.position.set(Math.cos(angle) * 9, Math.sin(angle) * 3.4 + 2.6, -8);
      paintSky(t);

      // Balloons: warm-lit at dawn, darker at dusk -- tinted via the
      // sprite material colour so the shared silhouette texture never
      // needs to be redrawn. Applied every frame, including the single
      // reduced-motion frame.
      const lightness = 0.62 - t * 0.3;
      const saturation = 0.62 - t * 0.22;
      balloons.forEach((balloon) => {
        balloon.material.color.setHSL(balloon.hue, saturation, lightness);
      });

      if (!reduced) {
        const elapsed = elapsedSeconds();
        balloons.forEach((balloon, i) => {
          // Gentle rise-and-fall + horizontal drift, always confined to
          // the sky band the balloon was seeded in -- never dips towards
          // the horizon or below.
          balloon.sprite.position.y = balloon.baseY + Math.sin(elapsed * 0.09 + i * 1.7) * 0.22;
          balloon.sprite.position.x = balloon.baseX + Math.sin(elapsed * 0.06 + i) * 0.5;
        });

        const positions = dustGeometry.attributes.position as THREE.BufferAttribute;
        for (let i = 0; i < dustCount; i++) {
          const y = positions.getY(i) + dustSpeeds[i] * 0.02;
          positions.setY(i, y > 3 ? -2.5 : y);
          positions.setX(i, positions.getX(i) + Math.sin(elapsed * 0.2 + i) * 0.0015);
        }
        positions.needsUpdate = true;
      }

      if (finePointer && !reduced) {
        camera.position.x += (pointer.x * 0.4 - camera.position.x) * 0.04;
        camera.position.y += (0.6 - pointer.y * 0.2 - camera.position.y) * 0.04;
        camera.lookAt(0, 0, -5);
      }

      renderer.render(scene, camera);
    }

    function animate(): void {
      if (!running) return;
      renderFrame(progress);
      rafId = requestAnimationFrame(animate);
    }

    // React live to the OS/browser `prefers-reduced-motion` preference
    // changing while the page is open (review P2) -- rather than sampling
    // it once at mount. Switching in: cancel the loop and hold one static
    // golden-hour frame. Switching out: resume from the current scroll
    // position.
    const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    function onReducedMotionChange(event: MediaQueryListEvent): void {
      reduced = event.matches;
      if (reduced) {
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
        progress = REDUCED_MOTION_PROGRESS;
        renderFrame(progress);
      } else {
        progress = readScrollProgress();
        if (running && rafId === null) {
          rafId = requestAnimationFrame(animate);
        }
      }
    }
    motionQuery.addEventListener("change", onReducedMotionChange);

    // Reduced motion: render exactly one static frame, held at golden hour,
    // and never start a requestAnimationFrame loop.
    renderFrame(progress);
    if (!reduced) {
      rafId = requestAnimationFrame(animate);
    }

    return () => {
      running = false;
      if (rafId !== null) cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pointermove", onPointerMove);
      document.removeEventListener("visibilitychange", onVisibility);
      motionQuery.removeEventListener("change", onReducedMotionChange);
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, []);

  // The fixed/inset positioning and z-index for this layer are supplied by
  // the `.bt-landing__canvas-layer` wrapper `LandingPage` renders around
  // this component (via `LandingSceneBoundary`/`Suspense`) -- this element
  // is just the Three.js canvas mount point, so it stays unstyled to avoid
  // a second, redundant fixed layer.
  return <div ref={containerRef} aria-hidden="true" />;
}
