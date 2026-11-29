/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Big Ten Safaris cinematic landing page. Single continuous scroll,
 * chaptered by real geography (Uganda first), with Zuri as the destination
 * of the scroll rather than a separate page. See
 * docs/landing/BIGTEN_LANDING_PROMPT.md for the full brief and
 * `landingContent.ts` for all copy/data (clearly marked placeholders).
 *
 * The Three.js environmental layer (`LandingScene.tsx`) is lazy-loaded via
 * `React.lazy` so `three` never lands in the main customer-journey bundle --
 * it only downloads once this page actually mounts.
 */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactElement, ReactNode, RefObject } from "react";

import type { CompanyBranding } from "../api";
import { Orb } from "../components/Orb";
import type { CaseEnvelope } from "../types";
import "./landing.css";
import type { LandingCard, LandingChapter, LandingContent, LandingImage } from "@wanderlust/landing/schema";
import { STATIC_LANDING_CONTENT } from "./staticFallback";
import { LandingSceneBoundary } from "./LandingSceneBoundary";
import { StartWithZuriSheet } from "./StartWithZuriSheet";
import { GorillaHero } from "./creatures/GorillaHero";
import { ShoebillFooter } from "./creatures/ShoebillFooter";
import { useIsNarrowViewport, useReducedMotion } from "./useLandingViewport";

const LandingScene = lazy(() => import("./LandingScene"));

export type LandingPageProps = {
  company: CompanyBranding;
  /** Resolved landing content — always the static fallback on frame one,
   *  swapped in place once the published (or previewed) JSON arrives. */
  content: LandingContent;
  onCaseReady: (envelope: CaseEnvelope, dreamTrip: string) => void;
  /** Falls back to the classic StartView (new inquiry / resume / magic
   *  link) -- offered both from the header and from the sheet's "Already
   *  planning with us? Resume" link. */
  onShowClassicStart: () => void;
  onSwitchOutfitter: () => void;
};

const RAIL_ANCHORS: { id: string; number: string; navLabel: string }[] = [
  { id: "people", number: "07", navLabel: "Our People" },
  { id: "zuri", number: "08", navLabel: "Zuri" },
];

/** Shared "reveal once visible" behavior for `Reveal`/`RevealWords` below:
 *  watches its own element with an `IntersectionObserver` and flips to
 *  `visible` (disconnecting) the first time it intersects. Under
 *  `prefers-reduced-motion` this may never fire (or fire without any
 *  animation) -- that's fine, since `.bt-reveal`/`.bt-word` are forced to
 *  `opacity: 1` unconditionally by the reduced-motion CSS block regardless
 *  of this hook's state. */
function useRevealOnce<T extends Element>(threshold: number): { ref: RefObject<T | null>; visible: boolean } {
  const ref = useRef<T>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (visible) return undefined;
    const el = ref.current;
    if (!el) return undefined;
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            setVisible(true);
            observer.disconnect();
          }
        });
      },
      { threshold },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [visible]);

  return { ref, visible };
}

/** Reveals `children` with a fade/rise once scrolled into view. */
function Reveal({
  children,
  delay = 0,
  className = "",
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}): ReactElement {
  const { ref, visible } = useRevealOnce<HTMLDivElement>(0.2);
  const style = { "--bt-reveal-delay": `${delay}s` } as CSSProperties;
  return (
    <div ref={ref} className={`bt-reveal${visible ? " bt-reveal--visible" : ""} ${className}`} style={style}>
      {children}
    </div>
  );
}

/** Word-by-word heading reveal, driven by the same `useRevealOnce` hook. */
function RevealWords({ text }: { text: string }): ReactElement {
  const { ref, visible } = useRevealOnce<HTMLSpanElement>(0.3);
  const words = text.split(" ");
  return (
    <span ref={ref}>
      {words.map((word, i) => (
        <span
          key={`${word}-${i}`}
          className={`bt-word${visible ? " bt-word--visible" : ""}`}
          style={{ "--bt-word-delay": `${i * 0.045}s` } as CSSProperties}
        >
          {word}
          {i < words.length - 1 ? "\u00a0" : ""}
        </span>
      ))}
    </span>
  );
}

function CardMedia({ card }: { card: LandingCard }): ReactElement | null {
  if (!card.image) return null;
  return (
    <>
      <div className="bt-landing__card-media">
        <img
          src={card.image.src1600}
          srcSet={`${card.image.src800} 800w, ${card.image.src1600} 1600w`}
          sizes="(max-width: 640px) 100vw, 33vw"
          alt={card.image.alt}
          loading="lazy"
        />
      </div>
      {card.gallery && card.gallery.length > 0 && (
        <div className="bt-landing__card-gallery">
          {card.gallery.map((extra: LandingImage) => (
            <img key={extra.src800} src={extra.src800} alt={extra.alt} loading="lazy" />
          ))}
        </div>
      )}
    </>
  );
}

function ChapterSection({
  chapter,
  onAskZuri,
}: {
  chapter: LandingChapter;
  onAskZuri: (message: string) => void;
}): ReactElement {
  const titleId = `bt-chapter-${chapter.id}-title`;
  return (
    <section id={chapter.id} className="bt-landing__chapter" aria-labelledby={titleId}>
      <p className="bt-landing__chapter-kicker">{chapter.kicker}</p>
      <h2 id={titleId} className="bt-landing__chapter-title serif">
        <RevealWords text={chapter.title} />
      </h2>
      <Reveal className="bt-landing__chapter-intro">
        <p>{chapter.intro}</p>
      </Reveal>
      <div className="bt-landing__cards">
        {chapter.cards.map((card, i) => (
          <Reveal key={card.id} delay={i * 0.08} className="bt-landing__card">
            <CardMedia card={card} />
            <div className="bt-landing__card-body">
              <p className="bt-landing__card-kicker">{card.kicker}</p>
              <h3 className="bt-landing__card-title serif">{card.title}</h3>
              <p className="bt-landing__card-text">{card.body}</p>
              <button
                type="button"
                className="bt-landing__card-chip"
                data-component-id={`chip-card-${card.id}`}
                onClick={() => onAskZuri(card.chip.message)}
              >
                {card.chip.label}
              </button>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

function Stars({ rating }: { rating: number }): ReactElement {
  const full = Math.round(rating);
  return (
    <span className="bt-landing__review-stars" aria-label={`${rating} out of 5 stars`}>
      {"\u2605".repeat(full)}
      {"\u2606".repeat(5 - full)}
    </span>
  );
}

export function LandingPage({
  company,
  content,
  onCaseReady,
  onShowClassicStart,
  onSwitchOutfitter,
}: LandingPageProps): ReactElement {
  const reduced = useReducedMotion();
  const narrow = useIsNarrowViewport();
  const [scrolled, setScrolled] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [activeChapter, setActiveChapter] = useState("hero");
  const [wildlifePaused, setWildlifePaused] = useState(false);

  const railItems = useMemo(
    () => [
      { id: "hero", number: "01", navLabel: "Welcome" },
      ...content.chapters.map((c) => ({ id: c.id, number: c.number, navLabel: c.navLabel })),
      ...RAIL_ANCHORS,
    ],
    [content.chapters],
  );
  const [sheetOpen, setSheetOpen] = useState(false);
  const [sheetMessage, setSheetMessage] = useState("");

  useEffect(() => {
    function onScroll(): void {
      setScrolled(window.scrollY > 40);
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Chapter-rail highlighting: a section is "active" once it crosses the
  // vertical center band of the viewport. Sections already carry stable
  // `id` attributes, so this looks them up directly rather than keeping a
  // parallel ref registry in sync.
  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            const id = (entry.target as HTMLElement).id;
            if (id) setActiveChapter(id);
          }
        });
      },
      { rootMargin: "-45% 0px -45% 0px", threshold: 0 },
    );
    railItems.forEach((item) => {
      const el = document.getElementById(item.id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [railItems]);

  function openSheet(message = ""): void {
    setSheetMessage(message);
    setSheetOpen(true);
    setMobileMenuOpen(false);
  }

  function scrollToChapter(id: string): void {
    setMobileMenuOpen(false);
    document.getElementById(id)?.scrollIntoView({ behavior: reduced ? "auto" : "smooth" });
  }

  const brand = content.brand;
  const heroVideoSrc = narrow
    ? (brand.heroVideoPortraitUrl ?? STATIC_LANDING_CONTENT.brand.heroVideoPortraitUrl ?? "")
    : (brand.heroVideoWideUrl ?? STATIC_LANDING_CONTENT.brand.heroVideoWideUrl ?? "");
  const heroPosterSrc = narrow
    ? (brand.posterUrlPortrait ?? STATIC_LANDING_CONTENT.brand.posterUrlPortrait ?? "")
    : (brand.posterUrlWide ?? STATIC_LANDING_CONTENT.brand.posterUrlWide ?? "");
  const logoUrl = brand.logoUrl ?? STATIC_LANDING_CONTENT.brand.logoUrl ?? "";

  // Dynamic favicon: the static `<link rel="icon">` in index.html is a build
  // default; once the CMS-provided brand favicon resolves, point the browser
  // tab at it (falling back to the default when the field is cleared).
  useEffect(() => {
    const favicon = brand.faviconUrl;
    if (!favicon) return;
    let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (!link) {
      link = document.createElement("link");
      link.rel = "icon";
      document.head.appendChild(link);
    }
    link.href = favicon;
  }, [brand.faviconUrl]);

  return (
    <div className="bt-landing" data-component-id="landing-page-bigtensafaris">
      <a href="#zuri" className="bt-landing__skip-link">
        Skip to Zuri
      </a>

      <div className="bt-landing__canvas-layer" aria-hidden="true">
        <LandingSceneBoundary>
          <Suspense fallback={null}>
            <LandingScene />
          </Suspense>
        </LandingSceneBoundary>
      </div>
      <div className="bt-landing__grain" aria-hidden="true" />
      <div className="bt-landing__vignette" aria-hidden="true" />

      <header className={`bt-landing__header${scrolled ? " is-scrolled" : ""}`}>
        <div className="bt-landing__brand">
          <img src={logoUrl} alt={`${company.name} logo`} />
          <span className="bt-landing__brand-name serif">{company.name}</span>
        </div>
        <div className="bt-landing__header-actions">
          <button
            type="button"
            className="bt-landing__btn-secondary bt-landing__header-resume"
            onClick={onShowClassicStart}
            data-component-id="btn-landing-classic-start"
          >
            Resume my journey
          </button>
          <button
            type="button"
            className="bt-landing__menu-toggle"
            aria-expanded={mobileMenuOpen}
            aria-label="Open menu"
            onClick={() => setMobileMenuOpen((v) => !v)}
            data-component-id="btn-landing-menu-toggle"
          >
            Menu
          </button>
        </div>
      </header>

      <nav
        className={`bt-landing__mobile-menu${mobileMenuOpen ? " is-open" : ""}`}
        aria-label="Chapters"
        aria-hidden={!mobileMenuOpen}
        // The panel is only ever moved off-screen with a CSS transform, which
        // does not remove it from the tab order or a11y tree on its own --
        // without `inert` its buttons stayed keyboard-focusable (and
        // screen-reader reachable) even while visually hidden, at every
        // viewport width. `inert` (React 19) suppresses both.
        inert={!mobileMenuOpen}
      >
        {railItems.map((item) => (
          <button key={item.id} type="button" onClick={() => scrollToChapter(item.id)}>
            {item.number} · {item.navLabel}
          </button>
        ))}
        <button type="button" onClick={onShowClassicStart} data-component-id="btn-landing-menu-resume">
          Resume my journey
        </button>
        <button type="button" onClick={onSwitchOutfitter} data-component-id="btn-landing-menu-switch-outfitter">
          Switch outfitter
        </button>
      </nav>

      <nav className="bt-landing__rail" aria-label="Chapters">
        {railItems.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`bt-landing__rail-item${activeChapter === item.id ? " is-active" : ""}`}
            onClick={() => scrollToChapter(item.id)}
            data-component-id={`rail-${item.id}`}
            aria-label={`${item.number} \u00b7 ${item.navLabel}`}
          >
            <span className="bt-landing__rail-dot" aria-hidden="true" />
            {item.number}
          </button>
        ))}
      </nav>

      {/* The Orb is a `position: fixed` FAB (see `styles.css` .orbwrap) --
          only mounted once the visitor has scrolled past the hero, so it
          appears "from chapter 2 onward" as a quiet, persistent entry point
          into the same sheet the CTAs/chips open, per the brief. */}
      {activeChapter !== "hero" && (
        <Orb
          mode="idle"
          currentStep="INQUIRY_RECEIVED"
          unread={false}
          open={false}
          onToggle={() => openSheet()}
        />
      )}

      <main>
        <section id="hero" className="bt-landing__hero" aria-labelledby="bt-hero-title">
          <div className="bt-landing__hero-media">
            {reduced ? (
              <img src={heroPosterSrc} alt="Hot-air balloons drifting over the Serengeti at dawn" />
            ) : (
              <video autoPlay muted loop playsInline poster={heroPosterSrc} aria-hidden="true">
                <source src={heroVideoSrc} type="video/mp4" />
              </video>
            )}
          </div>
          <img src={logoUrl} alt="" className="bt-landing__hero-logo" aria-hidden="true" />
          <GorillaHero paused={wildlifePaused} />
          <button
            type="button"
            className="bt-landing__motion-toggle"
            aria-pressed={wildlifePaused}
            onClick={() => setWildlifePaused((value) => !value)}
          >
            {wildlifePaused ? "Resume wildlife motion" : "Pause wildlife motion"}
          </button>
          <h1 id="bt-hero-title" className="bt-landing__hero-headline serif">
            <RevealWords text="Ten journeys. One Africa." />
          </h1>
          <p className="bt-landing__hero-sub">
            We've walked, flown, and rafted every one of these routes ourselves. Tell Zuri what
            you're picturing and we'll build the real thing around it.
          </p>
          <div className="bt-landing__hero-cta-row">
            <button
              type="button"
              className="bt-landing__btn-primary"
              onClick={() => openSheet()}
              data-component-id="btn-landing-hero-cta"
            >
              Plan my safari with Zuri
            </button>
            <button
              type="button"
              className="bt-landing__btn-secondary"
              onClick={() => scrollToChapter(content.chapters[0]?.id ?? "zuri")}
              data-component-id="btn-landing-explore-uganda"
            >
              Explore Uganda
            </button>
          </div>
        </section>

        {content.chapters.map((chapter) => (
          <ChapterSection key={chapter.id} chapter={chapter} onAskZuri={openSheet} />
        ))}

        <section id="people" className="bt-landing__chapter" aria-labelledby="bt-people-title">
          <p className="bt-landing__chapter-kicker">Chapter 07</p>
          <h2 id="bt-people-title" className="bt-landing__chapter-title serif">
            <RevealWords text="Our people" />
          </h2>
          <div className="bt-landing__stats">
            {content.stats.map((stat, i) => (
              <Reveal key={stat.label} delay={i * 0.06} className="bt-landing__stat">
                <p className="bt-landing__stat-value serif">{stat.value}</p>
                <p className="bt-landing__stat-label">{stat.label}</p>
              </Reveal>
            ))}
          </div>

          <div className="bt-landing__guides">
            {content.guideStories.map((guide, i) => (
              <Reveal key={guide.id} delay={i * 0.08} className="bt-landing__guide-card">
                <div className="bt-landing__guide-avatar" aria-hidden="true">
                  {guide.initials}
                </div>
                <p className="bt-landing__guide-name">{guide.name}</p>
                <p className="bt-landing__guide-role">
                  {guide.role} · {guide.years}
                </p>
                <p className="bt-landing__guide-quote">&ldquo;{guide.quote}&rdquo;</p>
              </Reveal>
            ))}
          </div>

          <div className="bt-landing__reviews">
            {content.reviews.map((review, i) => (
              <Reveal key={review.id} delay={i * 0.05} className="bt-landing__review-card">
                <Stars rating={review.rating} />
                <p className="bt-landing__review-quote">&ldquo;{review.quote}&rdquo;</p>
                <p className="bt-landing__review-name" style={{ marginTop: 10 }}>
                  {review.name}
                </p>
                <p className="bt-landing__review-trip">{review.trip}</p>
              </Reveal>
            ))}
          </div>
        </section>

        <section
          id="zuri"
          className="bt-landing__chapter bt-landing__zuri"
          aria-labelledby="bt-zuri-title"
        >
          <p className="bt-landing__chapter-kicker">Chapter 08</p>
          <h2 id="bt-zuri-title" className="bt-landing__chapter-title serif">
            <RevealWords text="Zuri" />
          </h2>
          <p className="bt-landing__zuri-explainer">{content.zuriExplainer}</p>
          <div className="bt-landing__zuri-chips">
            {content.zuriSuggestedQuestions.map((chip) => (
              <button
                key={chip.label}
                type="button"
                className="bt-landing__zuri-chip"
                onClick={() => openSheet(chip.message)}
                data-component-id={`zuri-suggested-${chip.label}`}
              >
                {chip.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="bt-landing__btn-primary"
            onClick={() => openSheet()}
            data-component-id="btn-landing-zuri-cta"
          >
            Plan my safari with Zuri
          </button>
        </section>
      </main>

      <ShoebillFooter
        company={company}
        onShowClassicStart={onShowClassicStart}
        onSwitchOutfitter={onSwitchOutfitter}
        paused={wildlifePaused}
      />

      <StartWithZuriSheet
        open={sheetOpen}
        initialMessage={sheetMessage}
        onClose={() => setSheetOpen(false)}
        onCaseReady={onCaseReady}
        onResumeInstead={() => {
          setSheetOpen(false);
          onShowClassicStart();
        }}
      />
    </div>
  );
}
