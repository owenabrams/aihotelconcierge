/**
 * SafariModeView — Responsive Masai Mara (mobile) -> Bali (tablet/desktop)
 * safari visual workspace:
 *  - Bottom-left "Support" slot replaced by our live Zuri/Zaabu ThinkingOrb
 *  - Top explorer bar using SofiaPortraitHero (compact mode, uploadable portrait)
 *  - Desktop floating left nav rail & mobile floating curved pill dock
 *  - Real "Safari Pass" ticket with uploadable permits & visas
 *  - Destination weather widget, Best Time to Visit badge, mini route map card,
 *    and expanded bottom Matched Packages / Top Experiences carousel on desktop.
 */

import { useEffect, useMemo, useState } from "react";
import type { CSSProperties, FormEvent, ReactElement } from "react";
import { ThinkingOrb } from "thinking-orbs";
import type { OrbState } from "thinking-orbs";

import { getDestinationWeather } from "../api";
import { CURATED_SAFARI_IMAGES, resolveCardImageUrl } from "../lib/safariGraphics";
import { canStartSafariTrip } from "../lib/tripReadiness";
import type {
  CaseEnvelope,
  ChecklistItem,
  DestinationWeather,
  SafariCase,
} from "../types";
import type { OrbMode } from "./Orb";
import { SafariPassCard } from "./SafariPassCard";
import { SofiaPortraitHero } from "./SofiaPortraitHero";

type SafariModeViewProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  companyName?: string;
  orbMode: OrbMode;
  unread: boolean;
  onOpenChat: () => void;
  onSendChatText: (text: string) => void;
  onCaseUpdated: (envelope: CaseEnvelope) => void;
  onOpenGlobe: () => void;
  onExitSafariMode: () => void;
  onStartTrip?: () => Promise<void> | void;
  startingTrip?: boolean;
  onOpenProposal?: () => void;
};

type RailSection = "home" | "discover" | "saved" | "profile";

const MODE_TO_CANVAS_STATE: Record<OrbMode, OrbState> = {
  idle: "breathing",
  streaming: "composing",
  tool: "searching",
  blocked: "connecting",
  error: "solving",
};

const STEP_ACCENT: Record<string, string> = {
  INQUIRY_RECEIVED: "#C08A2D",
  QUALIFYING: "#C08A2D",
  PROPOSAL_SENT: "#9E4F2F",
  NEGOTIATING: "#9E4F2F",
  DEPOSIT_PAID: "#2E4229",
  PRE_DEPARTURE: "#2E4229",
  IN_TRIP: "#165E32",
  POST_TRIP: "#C2653D",
};

function WeatherConditionIcon({ icon }: { icon: string }): ReactElement {
  if (icon === "moon") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
      </svg>
    );
  }
  if (icon === "cloud" || icon === "mist") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" />
      </svg>
    );
  }
  if (icon === "partly_cloudy") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 2v2M4.93 4.93l1.41 1.41M20 12h2M19.07 4.93l-1.41 1.41" />
        <circle cx="12" cy="10" r="3.5" />
        <path d="M16 14h-1.2a4.5 4.5 0 1 0-4.3 6h5.5a3 3 0 0 0 0-6z" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" fill="rgba(255, 224, 130, 0.35)" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
    </svg>
  );
}

type ReadinessCategory =
  | "visa"
  | "health"
  | "insurance"
  | "flight"
  | "permit"
  | "packing"
  | "general";

function classifyReadinessItem(item: ChecklistItem): ReadinessCategory {
  const hay = `${item.key} ${item.label}`.toLowerCase();
  if (/visa|passport|entry|border/.test(hay)) return "visa";
  if (/vaccin|health|yellow\s*fever|malaria|medical/.test(hay)) return "health";
  if (/insur|evac|policy/.test(hay)) return "insurance";
  if (/flight|arrival|airport|ebb|transfer|eta/.test(hay)) return "flight";
  if (/permit|gorilla|chimp|trek/.test(hay)) return "permit";
  if (/pack|gear|luggage|boot|bag/.test(hay)) return "packing";
  return "general";
}

function ReadinessCategoryIcon({ category }: { category: ReadinessCategory }): ReactElement {
  if (category === "visa") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="4" y="3" width="16" height="18" rx="2" />
        <circle cx="12" cy="10" r="3" />
        <path d="M8 17h8" />
      </svg>
    );
  }
  if (category === "health") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 2v20M2 12h20" />
      </svg>
    );
  }
  if (category === "insurance") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    );
  }
  if (category === "flight") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z" />
      </svg>
    );
  }
  if (category === "permit") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M4 7V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    );
  }
  if (category === "packing") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 20V8a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v12" />
        <rect x="4" y="10" width="16" height="10" rx="2" />
        <path d="M9 14h6" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="4" width="18" height="18" rx="2" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

function defaultWeatherFromCase(safariCase: SafariCase): DestinationWeather {
  const haystack = [
    safariCase.booking?.package_name,
    safariCase.latest_proposal?.booking_snapshot?.package_name,
    safariCase.latest_matches?.[0]?.name,
    ...(safariCase.preferences?.interests ?? []),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  if (haystack.includes("bwindi") || haystack.includes("uganda") || haystack.includes("gorilla")) {
    return {
      location: "Bwindi Impenetrable Park",
      country: "Uganda",
      temp_c: 21,
      condition: "Misty Sun",
      best_season: "June - September & December - February",
      best_season_note: "Firm highland forest trails and bright mornings for gorilla tracking.",
      hourly: [
        { label: "Now", temp_c: 21, icon: "partly_cloudy" },
        { label: "12PM", temp_c: 23, icon: "sun" },
        { label: "3PM", temp_c: 22, icon: "partly_cloudy" },
        { label: "6PM", temp_c: 18, icon: "mist" },
        { label: "9PM", temp_c: 15, icon: "moon" },
      ],
    };
  }
  if (haystack.includes("mara")) {
    return {
      location: "Masai Mara National Reserve",
      country: "Kenya",
      temp_c: 27,
      condition: "Sunny",
      best_season: "July - October",
      best_season_note: "Dry season grasslands and river crossings, ideal for wildlife viewing.",
      hourly: [
        { label: "Now", temp_c: 27, icon: "sun" },
        { label: "12PM", temp_c: 29, icon: "partly_cloudy" },
        { label: "3PM", temp_c: 31, icon: "sun" },
        { label: "6PM", temp_c: 26, icon: "partly_cloudy" },
        { label: "9PM", temp_c: 21, icon: "moon" },
      ],
    };
  }
  return {
    location: "East Africa Safari Circuit",
    country: "East Africa",
    temp_c: 26,
    condition: "Sunny",
    best_season: "June - October",
    best_season_note: "Dry game-drive tracks and warm golden-hour savannah light.",
    hourly: [
      { label: "Now", temp_c: 26, icon: "sun" },
      { label: "12PM", temp_c: 28, icon: "partly_cloudy" },
      { label: "3PM", temp_c: 30, icon: "sun" },
      { label: "6PM", temp_c: 25, icon: "partly_cloudy" },
      { label: "9PM", temp_c: 20, icon: "moon" },
    ],
  };
}

export function SafariModeView({
  safariCase,
  proposalToken,
  companyName = "Big Ten Safaris",
  orbMode,
  unread,
  onOpenChat,
  onSendChatText,
  onCaseUpdated,
  onOpenGlobe,
  onExitSafariMode,
  onStartTrip,
  startingTrip = false,
  onOpenProposal,
}: SafariModeViewProps): ReactElement {
  const canStartTrip = canStartSafariTrip(safariCase);
  const [weather, setWeather] = useState<DestinationWeather>(() => defaultWeatherFromCase(safariCase));
  const [promptQuery, setPromptQuery] = useState("");
  const [activeNav, setActiveNav] = useState<RailSection>("home");

  useEffect(() => {
    let active = true;
    void getDestinationWeather(safariCase.id, proposalToken)
      .then((res) => {
        if (active && res) setWeather(res);
      })
      .catch(() => {
        // Offline / unauthenticated fallback keeps deterministic weather preview.
      });
    return () => {
      active = false;
    };
  }, [safariCase.id, safariCase.booking?.package_id, safariCase.latest_proposal?.package_id, proposalToken]);

  const isPostTrip = safariCase.current_step === "POST_TRIP";
  const conciergeName = isPostTrip ? "Zaabu" : "Zuri";
  const accent = STEP_ACCENT[safariCase.current_step] ?? "#C08A2D";
  const heroPhotoUrl = resolveCardImageUrl(
    safariCase.latest_proposal?.hero_image_url ||
      safariCase.sightings?.find((s) => s.photo.has_photo)?.photo.url ||
      safariCase.latest_matches?.[0]?.hero_image_url,
    {
      package_id:
        safariCase.booking?.package_id ||
        safariCase.latest_proposal?.package_id ||
        safariCase.latest_matches?.[0]?.package_id,
      name:
        safariCase.booking?.package_name ||
        safariCase.latest_proposal?.booking_snapshot?.package_name ||
        safariCase.latest_matches?.[0]?.name ||
        weather.location,
      country: weather.country,
    },
  );

  const destinationTitle =
    safariCase.booking?.package_name ||
    safariCase.latest_proposal?.booking_snapshot?.package_name ||
    safariCase.latest_matches?.[0]?.name ||
    weather.location;

  const hasMatchedPackages = (safariCase.latest_matches?.length ?? 0) > 0;

  const experiences = useMemo(() => {
    const out: { id: string; title: string; subtitle: string; ctaLabel: string; heroUrl: string; onClick: () => void }[] = [];
    const matches = safariCase.latest_matches ?? [];
    for (const match of matches.slice(0, 4)) {
      const priceLabel = match.price_usd != null ? `From $${match.price_usd.toLocaleString()}` : "Custom quote";
      out.push({
        id: match.package_id,
        title: match.name,
        subtitle: `${match.duration_days} Days · ${priceLabel}`,
        ctaLabel: "Explore",
        heroUrl: resolveCardImageUrl(match.hero_image_url, match),
        onClick: () => onSendChatText(`Tell me more about ${match.name} and customize it for my dates.`),
      });
    }
    if (out.length === 0) {
      const defaults = [
        { id: "game-drive", title: "Private Game Drive", subtitle: "3 - 4 hrs · Golden hour wildlife", prompt: "What wildlife drives are included in my itinerary?", hint: "cheetah mara" },
        { id: "gorilla-trek", title: "Primate & Canopy Walk", subtitle: "Morning · Permit & ranger guide", prompt: "Tell me about trekking permits and morning hikes.", hint: "bwindi gorilla" },
        { id: "sundowner", title: "Savannah Sundowner", subtitle: "2 hrs · Lookout ridge", prompt: "Can we include a private sunset lookout experience?", hint: "crater lake" },
        { id: "cultural-visit", title: "Community & Heritage", subtitle: "2 - 3 hrs · Local stories", prompt: "What authentic cultural visits fit this route?", hint: "bunyonyi" },
      ];
      for (const d of defaults) {
        out.push({
          id: d.id,
          title: d.title,
          subtitle: d.subtitle,
          ctaLabel: "Ask Zuri",
          heroUrl: resolveCardImageUrl(null, { name: d.hint, country: weather.country }),
          onClick: () => onSendChatText(d.prompt),
        });
      }
    }
    const seenUrls = new Set<string>();
    const imagePool = Object.values(CURATED_SAFARI_IMAGES);
    for (const item of out) {
      if (!item.heroUrl || seenUrls.has(item.heroUrl)) {
        const replacement = imagePool.find((candidate) => !seenUrls.has(candidate));
        if (replacement) {
          item.heroUrl = replacement;
        }
      }
      if (item.heroUrl) seenUrls.add(item.heroUrl);
    }
    return out;
  }, [safariCase.latest_matches, onSendChatText, weather.country]);

  function handleSearchSubmit(e: FormEvent): void {
    e.preventDefault();
    const trimmed = promptQuery.trim();
    if (!trimmed) {
      onOpenChat();
      return;
    }
    setPromptQuery("");
    onSendChatText(trimmed);
  }

  function jumpToSection(sectionId: string, nav: RailSection): void {
    setActiveNav(nav);
    document.getElementById(sectionId)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const lodgeCount = (safariCase.booking?.lodges ?? []).length;

  return (
    <div
      className={`safari-mode-shell${isPostTrip ? " safari-mode-campfire" : ""}`}
      data-component-id="view-safari-mode"
    >
      {/* Left vertical floating rail (desktop >=768px) with Zuri/Zaabu Orb in Support slot */}
      <aside className="sm-left-rail" aria-label="Safari Mode navigation and concierge">
        <button
          type="button"
          className="sm-brand-mark"
          onClick={onExitSafariMode}
          title="Return to standard step view"
          aria-label="Return to standard step view"
          data-component-id="btn-sm-exit-mode"
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 2L14.8 9.2L22 12L14.8 14.8L12 22L9.2 14.8L2 12L9.2 9.2Z" />
          </svg>
        </button>

        <nav className="sm-rail-links" aria-label="Dashboard sections">
          <button
            type="button"
            className={`sm-rail-btn${activeNav === "home" ? " active" : ""}`}
            onClick={() => jumpToSection("sm-stage-section", "home")}
            data-component-id="btn-sm-rail-home"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" />
            </svg>
            <span>Home</span>
          </button>
          <button
            type="button"
            className={`sm-rail-btn${activeNav === "discover" ? " active" : ""}`}
            onClick={() => jumpToSection("sm-experiences-section", "discover")}
            data-component-id="btn-sm-rail-discover"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <circle cx="12" cy="12" r="10" />
              <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76" />
            </svg>
            <span>Discover</span>
          </button>
          <button
            type="button"
            className="sm-rail-btn"
            onClick={onOpenGlobe}
            data-component-id="btn-sm-rail-safari"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
              <line x1="8" y1="2" x2="8" y2="18" />
              <line x1="16" y1="6" x2="16" y2="22" />
            </svg>
            <span>Safari</span>
          </button>
          <button
            type="button"
            className={`sm-rail-btn${activeNav === "saved" ? " active" : ""}`}
            onClick={() => jumpToSection("sm-pass-anchor", "saved")}
            data-component-id="btn-sm-rail-saved"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
            <span>Permits</span>
          </button>
          <button
            type="button"
            className={`sm-rail-btn${activeNav === "profile" ? " active" : ""}`}
            onClick={() => {
              setActiveNav("profile");
              onExitSafariMode();
            }}
            data-component-id="btn-sm-rail-profile"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
            <span>Steps</span>
          </button>
        </nav>

        {/* Bottom-left slot: Original round golden glass Zuri / Zaabu Orb replacing Support */}
        <div className="sm-orb-slot">
          <button
            type="button"
            className={`orb orb-${orbMode} sm-docked-orb`}
            style={{ "--orb-step-accent": accent } as CSSProperties}
            onClick={onOpenChat}
            aria-label={`Ask ${conciergeName} — ${orbMode}`}
            data-component-id="btn-safari-mode-orb"
          >
            <span className="orb-canvas-wrap" aria-hidden="true">
              <ThinkingOrb state={MODE_TO_CANVAS_STATE[orbMode]} size={20} theme="light" />
            </span>
            {unread && <span className="unread" aria-hidden="true" />}
          </button>
          <span className="sm-orb-caption">Ask {conciergeName}</span>
        </div>
      </aside>

      {/* Main Responsive Workspace Grid */}
      <div className="sm-workspace">
        {/* Top Row: Sofia Lane Explorer Portrait Header + Quick Ask Zuri + Weather Card */}
        <header className="sm-top-row">
          <div className="sm-explorer-wrap">
            <SofiaPortraitHero
              safariCase={safariCase}
              proposalToken={proposalToken}
              onCaseUpdated={onCaseUpdated}
              variant="compact"
              heading={`Hello, ${safariCase.client.name || "Explorer"}`}
              badgeLabel={companyName}
              subtitle="Ready for your next adventure?"
              tagline={`${destinationTitle} · Step: ${safariCase.current_step.replace(/_/g, " ").toLowerCase()}`}
            />
          </div>

          <div className="sm-top-widgets">
            <form className="sm-search-pill" onSubmit={handleSearchSubmit}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <circle cx="11" cy="11" r="8" />
                <path d="m21 21-4.3-4.3" />
              </svg>
              <input
                type="text"
                value={promptQuery}
                onChange={(e) => setPromptQuery(e.target.value)}
                placeholder={`Ask ${conciergeName} about destinations, permits, lodges…`}
                aria-label={`Ask ${conciergeName}`}
                data-component-id="input-sm-ask-zuri"
              />
              <button type="submit" className="sm-search-submit">
                Ask
              </button>
            </form>

            <section className="sm-weather-card" aria-label="Destination weather" data-component-id="card-sm-weather">
              <div className="sm-weather-main">
                <div className="sm-weather-icon-big">
                  <WeatherConditionIcon icon={weather.hourly[0]?.icon ?? "sun"} />
                </div>
                <div className="sm-weather-temp">{weather.temp_c}°</div>
                <div className="sm-weather-place">
                  <strong>{weather.condition}</strong>
                  <span>{weather.country}</span>
                </div>
              </div>
              <div className="sm-weather-hours">
                {weather.hourly.map((slot) => (
                  <div key={slot.label} className="sm-weather-hour">
                    <span>{slot.label}</span>
                    <WeatherConditionIcon icon={slot.icon} />
                    <strong>{slot.temp_c}°</strong>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </header>

        {/* Main Center Diorama Stage + Right Mini Map & Top Experiences */}
        <section id="sm-stage-section" className="sm-bento-grid">
          <div className="sm-hero-diorama">
            {heroPhotoUrl ? (
              <img src={heroPhotoUrl} alt={destinationTitle} className="sm-hero-backdrop-img" />
            ) : (
              <div className="sm-hero-diorama-art" aria-hidden="true">
                <svg viewBox="0 0 820 480" preserveAspectRatio="xMidYMid slice" className="sm-savannah-svg">
                  <defs>
                    <linearGradient id="sm-sky" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#efe9d8" />
                      <stop offset="55%" stopColor="#dfd5b8" />
                      <stop offset="100%" stopColor="#b89856" />
                    </linearGradient>
                    <linearGradient id="sm-hills" x1="0" y1="0" x2="1" y2="1">
                      <stop offset="0%" stopColor="#65753d" />
                      <stop offset="100%" stopColor="#465428" />
                    </linearGradient>
                  </defs>
                  <rect width="820" height="480" fill="url(#sm-sky)" />
                  <circle cx="620" cy="128" r="56" fill="rgba(255, 240, 198, 0.72)" />
                  <path d="M0,230 Q180,170 360,215 T820,195 L820,480 L0,480 Z" fill="#9da47a" opacity="0.55" />
                  <path d="M0,290 Q240,245 480,300 T820,275 L820,480 L0,480 Z" fill="url(#sm-hills)" />
                  <path d="M210,480 Q320,380 410,335 Q470,305 565,282" stroke="#d8b982" strokeWidth="36" fill="none" strokeLinecap="round" opacity="0.72" />
                  <path d="M210,480 Q320,380 410,335 Q470,305 565,282" stroke="#c87a41" strokeWidth="3" strokeDasharray="10 8" fill="none" />
                  <g transform="translate(560 225)">
                    <line x1="28" y1="55" x2="28" y2="16" stroke="#473316" strokeWidth="4" />
                    <ellipse cx="28" cy="14" rx="44" ry="12" fill="#4f612b" />
                  </g>
                  <g transform="translate(150 250)">
                    <line x1="20" y1="44" x2="20" y2="14" stroke="#473316" strokeWidth="3" />
                    <ellipse cx="20" cy="12" rx="34" ry="10" fill="#5c7034" />
                  </g>
                </svg>
              </div>
            )}

            <div className="sm-stage-overlay-scrim" aria-hidden="true" />

            <div id="sm-pass-anchor" className="sm-pass-overlay">
              <SafariPassCard
                safariCase={safariCase}
                proposalToken={proposalToken}
                onCaseUpdated={onCaseUpdated}
                compact
              />
            </div>

            <div className="sm-best-time-pill" data-component-id="card-sm-best-time">
              <div className="sm-best-time-copy">
                <span className="sm-best-eyebrow">
                  {canStartTrip ? "Travel Day Reached" : "Best Time to Visit"}
                </span>
                <strong>{canStartTrip ? "Ready to start your safari" : weather.best_season}</strong>
                <p>
                  {canStartTrip
                    ? "Activate your live 3D Safari Map and wildlife sighting journal now."
                    : weather.best_season_note}
                </p>
              </div>
              <div className="sm-best-cta-group">
                {canStartTrip && onStartTrip && (
                  <button
                    type="button"
                    className="sm-best-cta sm-best-cta-start"
                    onClick={() => void Promise.resolve(onStartTrip()).catch(() => {})}
                    disabled={startingTrip}
                    data-component-id="btn-sm-start-trip"
                  >
                    {startingTrip ? "Starting safari..." : "Start my trip"}
                  </button>
                )}
                {safariCase.proposals && safariCase.proposals.length > 0 && onOpenProposal && (
                  <button
                    type="button"
                    className="sm-best-cta btn-proposal-ready-glow"
                    onClick={onOpenProposal}
                    data-component-id="btn-sm-view-proposal"
                  >
                    View Proposal
                  </button>
                )}
              </div>
            </div>
          </div>

          <div className="sm-right-column">
            {/* Mini Route Map Card matching Masai Mara / Bali right widget */}
            <section className="sm-minimap-card" aria-label="Route preview map">
              <div className="sm-minimap-head">
                <h3>{weather.location}</h3>
                <span>{lodgeCount > 0 ? `${lodgeCount} stops` : `${experiences.length} highlights`}</span>
              </div>
              <div className="sm-minimap-canvas">
                <svg viewBox="0 0 320 190" className="sm-minimap-svg" aria-hidden="true">
                  <rect width="320" height="190" fill="#dcdcc9" rx="14" />
                  <path d="M-10,60 Q90,25 180,68 T330,45 L330,190 L-10,190 Z" fill="#cdd4b5" />
                  <path d="M-10,130 Q110,95 210,135 T330,115 L330,190 L-10,190 Z" fill="#bfc8a1" />
                  <path
                    d="M52 138 C 98 92, 134 60, 174 86 S 240 128, 268 74"
                    fill="none"
                    stroke="#FFFFFF"
                    strokeWidth="3.5"
                    strokeDasharray="6 5"
                    strokeLinecap="round"
                  />
                  <circle cx="52" cy="138" r="14" fill="#FAF5EA" stroke="#7c874a" strokeWidth="2.5" />
                  <circle cx="174" cy="86" r="11" fill="#E35D3F" stroke="#FFFFFF" strokeWidth="3" />
                  <circle cx="268" cy="74" r="14" fill="#FAF5EA" stroke="#7c874a" strokeWidth="2.5" />
                  <circle cx="52" cy="138" r="4" fill="#465428" />
                  <circle cx="268" cy="74" r="4" fill="#465428" />
                </svg>
                <button
                  type="button"
                  className="sm-explore-map-btn"
                  onClick={onOpenGlobe}
                  data-component-id="btn-safari-mode-explore-map"
                >
                  <span>Explore Map</span>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
                    <polygon points="3 11 22 2 13 21 11 13 3 11" />
                  </svg>
                </button>
              </div>
            </section>

            {/* Top Experiences list card */}
            <section id="sm-experiences-section" className="sm-experiences-card" aria-label="Top Experiences">
              <div className="sm-exp-head">
                <h3>Top Experiences</h3>
                <button type="button" className="sm-exp-all" onClick={onOpenChat}>
                  Ask {conciergeName}
                </button>
              </div>
              <div className="sm-exp-list">
                {experiences.map((exp) => (
                  <button
                    key={exp.id}
                    type="button"
                    className="sm-exp-row"
                    onClick={exp.onClick}
                  >
                    {exp.heroUrl ? (
                      <img src={exp.heroUrl} alt={exp.title} className="sm-exp-thumb" />
                    ) : (
                      <span className="sm-exp-thumb-fallback" aria-hidden="true">
                        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M12 2L14.8 9.2L22 12L14.8 14.8L12 22L9.2 14.8L2 12L9.2 9.2Z" />
                        </svg>
                      </span>
                    )}
                    <span className="sm-exp-copy">
                      <strong>{exp.title}</strong>
                      <small>{exp.subtitle}</small>
                    </span>
                    <span className="sm-exp-arrow" aria-hidden="true">
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
                      </svg>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          </div>
        </section>

        {(safariCase.checklist?.length ?? 0) > 0 && (() => {
          const checklistItems: ChecklistItem[] = safariCase.checklist ?? [];
          const doneCount = checklistItems.filter((item) => item.status === "done").length;
          return (
            <section
              className="sm-requirements-card"
              data-component-id="card-sm-requirements"
              aria-label="Trip requirements and packing"
            >
              <div className="sm-req-head">
                <div>
                  <span className="sm-req-kicker">Pre-Departure Readiness</span>
                  <h3>Trip Requirements &amp; Packing</h3>
                </div>
                <div className="sm-req-actions">
                  {canStartTrip && onStartTrip && (
                    <button
                      type="button"
                      className="sm-best-cta sm-best-cta-start"
                      onClick={() => void Promise.resolve(onStartTrip()).catch(() => {})}
                      disabled={startingTrip}
                      data-component-id="btn-sm-req-start-trip"
                    >
                      {startingTrip ? "Starting safari..." : "Start my trip"}
                    </button>
                  )}
                  <span className="sm-req-count">
                    {doneCount}/{checklistItems.length} confirmed
                  </span>
                </div>
              </div>
              <div className="sm-req-grid">
                {checklistItems.slice(0, 6).map((item) => {
                  const category = classifyReadinessItem(item);
                  const isDone = item.status === "done";
                  return (
                    <button
                      key={item.key}
                      type="button"
                      className={`sm-req-card ${isDone ? "is-done" : "is-pending"}`}
                      data-req-category={category}
                      data-component-id={`btn-sm-req-${item.key}`}
                      onClick={() =>
                        onSendChatText(
                          isDone
                            ? `Review my confirmed readiness item: ${item.label}`
                            : `Help me complete readiness item: ${item.label}`,
                        )
                      }
                    >
                      <span className={`sm-req-icon ${isDone ? "is-done" : ""}`} aria-hidden="true">
                        <ReadinessCategoryIcon category={category} />
                      </span>
                      <span className="sm-req-card-copy">
                        <strong className="sm-req-card-title">{item.label}</strong>
                        <small className="sm-req-card-sub">
                          {isDone ? "Ready" : "Pending readiness item"}
                        </small>
                      </span>
                      <span className="sm-req-pill-state">
                        {isDone ? "Ready" : `Ask ${conciergeName}`}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="sm-req-actions">
                <button
                  type="button"
                  className="sm-req-cta"
                  data-component-id="btn-sm-review-requirements"
                  onClick={onExitSafariMode}
                >
                  Review Requirements &amp; Upload Proof
                </button>
              </div>
            </section>
          );
        })()}

        {/* Bottom expanded row (Bali responsive desktop strip + mobile clean cards) */}
        <section className="sm-bottom-strip" aria-label="Recommended safari moments">
          <div className="sm-strip-head">
            <h3 className="serif">{hasMatchedPackages ? "Matched Safari Packages" : "Curated Safari Ideas"}</h3>
            <button type="button" className="sm-exp-all" onClick={onExitSafariMode}>
              Standard checklist &amp; steps view
            </button>
          </div>
          <div className="sm-strip-grid">
            {experiences.map((exp) => (
              <button
                key={`grid-${exp.id}`}
                type="button"
                className="sm-strip-card"
                onClick={exp.onClick}
              >
                <div className="sm-strip-media">
                  {exp.heroUrl ? (
                    <img src={exp.heroUrl} alt={exp.title} />
                  ) : (
                    <div className="sm-strip-gradient" aria-hidden="true" />
                  )}
                  <span className="sm-strip-cta-pill">{exp.ctaLabel}</span>
                </div>
                <div className="sm-strip-body">
                  <strong>{exp.title}</strong>
                  <span>{exp.subtitle}</span>
                </div>
              </button>
            ))}
          </div>
        </section>
      </div>

      {/* Mobile bottom floating curved dock (<768px) with original round Zuri/Zaabu Orb */}
      <nav className="sm-mobile-dock" aria-label="Mobile safari quick dock">
        <div className="sm-mobile-orb-slot">
          <button
            type="button"
            className={`orb orb-${orbMode} sm-docked-orb-mobile`}
            style={{ "--orb-step-accent": accent } as CSSProperties}
            onClick={onOpenChat}
            aria-label={`Ask ${conciergeName}`}
            data-component-id="btn-safari-mode-orb-mobile"
          >
            <span className="orb-canvas-wrap" aria-hidden="true">
              <ThinkingOrb state={MODE_TO_CANVAS_STATE[orbMode]} size={20} theme="light" />
            </span>
            {unread && <span className="unread" aria-hidden="true" />}
          </button>
          <span className="sm-orb-caption">{conciergeName}</span>
        </div>

        <div className="sm-mobile-pill-bar">
          <button type="button" className="sm-dock-item active" onClick={() => jumpToSection("sm-stage-section", "home")}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <circle cx="12" cy="12" r="10" />
              <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76" />
            </svg>
            <span>Explore</span>
          </button>
          <button type="button" className="sm-dock-item" onClick={() => jumpToSection("sm-experiences-section", "discover")}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <rect x="3" y="4" width="18" height="18" rx="2" />
              <line x1="16" y1="2" x2="16" y2="6" />
              <line x1="8" y1="2" x2="8" y2="6" />
              <line x1="3" y1="10" x2="21" y2="10" />
            </svg>
            <span>Plan</span>
          </button>
          <button
            type="button"
            className="sm-dock-center"
            onClick={onOpenGlobe}
            aria-label="Open 3D Map and Replay"
            data-component-id="btn-sm-mobile-map"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" aria-hidden="true">
              <polygon points="3 11 22 2 13 21 11 13 3 11" />
            </svg>
          </button>
          <button type="button" className="sm-dock-item" onClick={() => jumpToSection("sm-pass-anchor", "saved")}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            </svg>
            <span>Pass</span>
          </button>
          <button type="button" className="sm-dock-item" onClick={onExitSafariMode}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
            <span>Steps</span>
          </button>
        </div>
      </nav>
    </div>
  );
}
