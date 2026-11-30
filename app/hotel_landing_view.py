"""ORIKA-Inspired Luxury Hospitality Atelier & Direct Conversion Homepage View."""

from __future__ import annotations

_LANDING_HTML_PART1 = """<!DOCTYPE html>
<html lang="en" class="scroll-smooth">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>KHotels Entebbe — Boutique Lakefront Luxury &amp; Direct Concierge</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
  <style>
    :root {
      --atelier-bg: #EAE5DC;
      --atelier-surface: #F6F3EC;
      --atelier-ink: #111111;
      --atelier-charcoal: #222222;
      --atelier-muted: #525252;
      --brand-coral: #FF385C;
      --brand-coral-dark: #E00B41;
      --hairline: #EBEBEB;
    }
    body {
      color: #222222;
      background-color: #F6F3EC;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      -webkit-font-smoothing: antialiased;
      overflow-x: hidden;
    }
    .font-editorial {
      font-family: 'Instrument Serif', Georgia, serif;
    }
    .font-mono-tech {
      font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;
    }
    .dls-card {
      background: rgba(255, 255, 255, 0.94);
      border: 1px solid #EBEBEB;
      border-radius: 20px;
      box-shadow: 0 4px 18px -2px rgba(0, 0, 0, 0.07);
      transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
    }
    .dls-card:hover {
      transform: translateY(-2px);
      box-shadow: 0 10px 26px -4px rgba(0, 0, 0, 0.10);
    }
    .glass-subcard {
      background: rgba(248, 249, 250, 0.90);
      border: 1px solid #E5E7EB;
      border-radius: 16px;
    }
    .dls-btn-rausch {
      background: linear-gradient(to right, #FF385C, #E00B41);
      color: #FFFFFF;
      border-radius: 12px;
      font-weight: 700;
      transition: transform 0.12s ease, box-shadow 0.2s ease, filter 0.2s ease;
    }
    .dls-btn-rausch:hover {
      filter: brightness(1.04);
      box-shadow: 0 8px 20px rgba(255, 56, 92, 0.28);
    }
    .dls-btn-rausch:active {
      transform: scale(0.98);
    }

    /* Sunlit Architectural Atelier Stage (ORIKA Studio Aesthetic) */
    .atelier-stage {
      background:
        radial-gradient(ellipse 80% 55% at 50% 42%, rgba(255, 252, 245, 0.92) 0%, rgba(232, 226, 215, 0.96) 62%, rgba(214, 206, 193, 1) 100%);
      position: relative;
      overflow: hidden;
    }
    /* Window-blind sunlit floor caustics */
    .atelier-caustics {
      background:
        repeating-linear-gradient(
          -24deg,
          rgba(255, 255, 255, 0.28) 0px,
          rgba(255, 255, 255, 0.28) 28px,
          rgba(180, 170, 154, 0.08) 28px,
          rgba(180, 170, 154, 0.08) 64px
        );
      pointer-events: none;
    }
    .atelier-watermark {
      font-size: clamp(4.2rem, 15vw, 15.5rem);
      font-weight: 800;
      letter-spacing: -0.05em;
      color: rgba(255, 255, 255, 0.46);
      text-shadow: 0 2px 30px rgba(160, 150, 135, 0.14);
      user-select: none;
      pointer-events: none;
      line-height: 0.86;
      white-space: nowrap;
    }
    .hero-banner {
      background: linear-gradient(180deg, rgba(17,17,17,0.42) 0%, rgba(17,17,17,0.74) 100%),
                  url('https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1600&q=80') center/cover;
    }

    /* Vertical Tactile Rails (ORIKA Left/Right Controls) */
    .vertical-pill-rail {
      writing-mode: vertical-rl;
      text-orientation: mixed;
      transform: rotate(180deg);
    }

    /* 3D Ring Carousel Stage Cards */
    .ring-stage-container {
      perspective: 1400px;
      touch-action: pan-y;
    }
    .ring-edition-card {
      position: absolute;
      top: 50%;
      left: 50%;
      width: clamp(210px, 23vw, 290px);
      height: clamp(290px, 34vw, 410px);
      margin-left: calc(clamp(210px, 23vw, 290px) / -2);
      margin-top: calc(clamp(290px, 34vw, 410px) / -2);
      border-radius: 22px;
      overflow: hidden;
      cursor: pointer;
      user-select: none;
      background: #1A1A1A;
      border: 1px solid rgba(255, 255, 255, 0.65);
      box-shadow: 0 22px 44px -12px rgba(28, 25, 20, 0.34);
      transition: transform 0.55s cubic-bezier(0.22, 1, 0.36, 1),
                  opacity 0.55s cubic-bezier(0.22, 1, 0.36, 1),
                  filter 0.55s cubic-bezier(0.22, 1, 0.36, 1),
                  box-shadow 0.4s ease;
    }
    .ring-edition-card::after {
      content: '';
      position: absolute;
      inset: 0;
      background: linear-gradient(180deg, rgba(17,17,17,0.08) 0%, rgba(17,17,17,0.22) 52%, rgba(17,17,17,0.86) 100%);
      pointer-events: none;
    }
    .ring-floor-shadow {
      height: 18px;
      background: radial-gradient(ellipse at center, rgba(25, 22, 18, 0.28) 0%, rgba(25, 22, 18, 0) 72%);
      filter: blur(4px);
    }

    /* Serrated Thermal / Linen Hotel Folio Receipt (ORIKA Receipt Adapted for Hospitality) */
    .folio-receipt-paper {
      background: #FFFEFA;
      color: #111111;
      position: relative;
      box-shadow: 0 18px 40px -10px rgba(24, 20, 15, 0.18), 0 1px 3px rgba(0, 0, 0, 0.06);
      border-left: 1px solid #E6E1D6;
      border-right: 1px solid #E6E1D6;
    }
    .folio-serrated-top {
      height: 12px;
      width: 100%;
      background:
        linear-gradient(-45deg, #FFFEFA 6px, transparent 0),
        linear-gradient(45deg, #FFFEFA 6px, transparent 0);
      background-repeat: repeat-x;
      background-size: 12px 12px;
      background-position: left bottom;
    }
    .folio-serrated-bottom {
      height: 12px;
      width: 100%;
      background:
        linear-gradient(-135deg, #FFFEFA 6px, transparent 0),
        linear-gradient(135deg, #FFFEFA 6px, transparent 0);
      background-repeat: repeat-x;
      background-size: 12px 12px;
      background-position: left top;
    }

    /* Interactive Hotspot Nodes on Suite Portrait */
    .hotspot-node {
      width: 34px;
      height: 34px;
      border-radius: 9999px;
      background: rgba(17, 17, 17, 0.88);
      border: 2px solid #FFFFFF;
      color: #FFFFFF;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      translate: -50% -50%;
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.36);
      transition: box-shadow 150ms ease-out, scale 150ms ease-out, background-color 150ms ease-out;
      z-index: 20;
    }
    .hotspot-node:hover {
      scale: 1.12;
      background: #FF385C;
      box-shadow: 0 6px 18px rgba(255, 56, 92, 0.45);
    }
    .hotspot-node:active {
      scale: 0.95;
    }
    .hotspot-node[aria-expanded="true"] {
      scale: 1.16;
      background: #FF385C;
      box-shadow: 0 0 0 4px rgba(255, 56, 92, 0.32), 0 8px 20px rgba(0, 0, 0, 0.4);
      z-index: 25;
    }
    .hotspot-node:focus-visible {
      outline: 2px solid #FFFFFF;
      outline-offset: 3px;
    }
    .hotspot-floating-card {
      transform-origin: top left;
      animation: hotspot-fade-in 150ms ease-out both;
    }
    @media (prefers-reduced-motion: no-preference) {
      .hotspot-floating-card {
        animation: hotspot-grow 280ms linear(0, 0.45 15%, 1.06 35%, 0.98 55%, 1.01 75%, 1) both, hotspot-fade-in 150ms ease-out both;
      }
    }
    @keyframes hotspot-grow {
      from { scale: 0.88; }
    }
    @keyframes hotspot-fade-in {
      from { opacity: 0; }
    }
    .hotspot-callout-pill {
      border: 1px dashed rgba(17, 17, 17, 0.45);
      background: rgba(246, 243, 236, 0.95);
      backdrop-filter: blur(12px);
      border-radius: 9999px;
      padding: 6px 14px;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.04em;
      color: #111111;
      white-space: nowrap;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
    }

    /* CSS Barcode Pattern */
    .folio-barcode {
      height: 38px;
      background: repeating-linear-gradient(
        90deg,
        #111111 0px,
        #111111 2px,
        transparent 2px,
        transparent 5px,
        #111111 5px,
        #111111 6px,
        transparent 6px,
        transparent 9px,
        #111111 9px,
        #111111 13px,
        transparent 13px,
        transparent 15px,
        #111111 15px,
        #111111 17px,
        transparent 17px,
        transparent 21px
      );
    }

    /* Native Modal Dialog Scroll Containment (Modern Web Guidance) */
    dialog:modal {
      overscroll-behavior: contain;
    }
    dialog::backdrop {
      background: rgba(17, 17, 17, 0.55);
      backdrop-filter: blur(6px);
      overflow: hidden;
      overscroll-behavior: contain;
    }

    /* Motion & Reduced Motion Governance */
    @keyframes pulse-subtle {
      0%, 100% { opacity: 1; }
      50% { opacity: 0.4; }
    }
    @keyframes hotspot-ring {
      0% { box-shadow: 0 0 0 0 rgba(255, 56, 92, 0.55); }
      70% { box-shadow: 0 0 0 10px rgba(255, 56, 92, 0); }
      100% { box-shadow: 0 0 0 0 rgba(255, 56, 92, 0); }
    }
    @media (prefers-reduced-motion: no-preference) {
      .live-dot {
        animation: pulse-subtle 2s infinite ease-in-out;
      }
      .hotspot-node-pulse {
        animation: hotspot-ring 2.4s infinite;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .ring-edition-card {
        transition-duration: 0.01ms !important;
      }
    }
  </style>
</head>
<body class="min-h-screen text-[#222222]">

  <!-- Top Luxury Navigation Bar (Minimalist Frosted Glass) -->
  <header class="border-b border-black/10 bg-white/62 backdrop-blur-2xl sticky top-0 z-50 shadow-2xs">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-18 sm:h-20 flex items-center justify-between gap-4">

      <!-- Left: Brand Identity (Always visible, never squished) -->
      <a id="navHotelLogoLink" href="/hotel/__PROPERTY_SLUG__" class="flex items-center space-x-3 shrink-0">
        <div id="navHotelMonogram" class="w-10 h-10 rounded-xl bg-gradient-to-tr from-[#FF385C] to-[#E00B41] flex items-center justify-center text-white font-extrabold text-xl shadow-xs shrink-0">
          K
        </div>
        <div class="whitespace-nowrap">
          <span id="navHotelName" class="text-base sm:text-lg font-extrabold text-[#111111] tracking-tight block leading-tight">KHotels Entebbe</span>
          <span id="navHotelAddress" class="text-[11px] text-neutral-600 font-medium hidden lg:block">Lake Victoria &bull; Entebbe</span>
        </div>
      </a>

      <!-- Center: Clean Single-Line Navigation Links -->
      <nav aria-label="Primary" class="hidden md:flex items-center space-x-7 lg:space-x-9 text-sm font-semibold text-[#111111] whitespace-nowrap">
        <a href="#atelierStageSection" class="hover:text-[#FF385C] transition">Suites</a>
        <a href="#rooms" class="hover:text-[#FF385C] transition">Rates</a>
        <a href="#amenities" class="hover:text-[#FF385C] transition">Wellness</a>
        <a href="#concierge" class="hover:text-[#FF385C] transition">Concierge</a>
        <a href="/hotel" class="hover:text-[#FF385C] transition text-neutral-600">All Hotels</a>
      </nav>

      <!-- Right: Subtle Duty Indicator, QR Key, Saved Stay & Direct Chat -->
      <div class="flex items-center space-x-2.5 sm:space-x-3 shrink-0">
        <span class="hidden lg:inline-flex items-center space-x-1.5 text-xs font-medium text-neutral-700 whitespace-nowrap pr-1">
          <span class="w-2 h-2 rounded-full bg-emerald-500 live-dot shrink-0"></span>
          <span id="navStaffName">Alice on duty</span>
        </span>

        <button type="button" onclick="openQrPassModal()" aria-label="Open Digital Key and Walk-In QR" title="Open Instant Mobile Digital Key &amp; Walk-In QR" class="w-10 h-10 rounded-full border border-black/15 bg-white/55 backdrop-blur-md hover:bg-[#111111] hover:text-white text-[#111111] flex items-center justify-center transition cursor-pointer shrink-0">
          <i class="fa-solid fa-qrcode text-sm"></i>
        </button>

        <button type="button" id="landingFindStayBtn" onclick="openLandingFindStayModal()" class="px-3.5 py-2 rounded-full border border-black/15 bg-white/75 backdrop-blur-md hover:bg-[#222222] hover:text-white text-[#111111] text-xs font-mono-tech font-bold flex items-center space-x-1.5 transition cursor-pointer min-h-[40px] whitespace-nowrap" title="Resume Your Existing Booking Without Logging In">
          <i class="fa-solid fa-magnifying-glass text-[#FF385C] text-xs"></i>
          <span>Find My Booking</span>
        </button>

        <button type="button" id="headerFolioBagBtn" onclick="openFolioBagModal()" class="px-3.5 py-2 rounded-full border border-black/15 bg-white/55 backdrop-blur-md hover:bg-[#111111] hover:text-white text-[#111111] text-xs font-mono-tech font-bold flex items-center space-x-1.5 transition cursor-pointer min-h-[40px] whitespace-nowrap" title="View Your Saved Stay Quote &amp; 30% Deposit Lock">
          <i class="fa-solid fa-bookmark text-[#FF385C] text-[11px]"></i>
          <span class="hidden sm:inline">MY STAY</span>
          <span>(<span id="headerFolioCount">1</span>)</span>
        </button>

        <a href="#concierge" class="dls-btn-rausch px-4 py-2 text-xs flex items-center shadow-xs shrink-0 whitespace-nowrap font-bold min-h-[40px]">
          <i class="fa-solid fa-message mr-1.5"></i><span>Chat Direct</span>
        </a>
      </div>

    </div>
  </header>

  <!-- ========================================================================= -->
  <!-- SECTION 1: INTERACTIVE ROOM & PACKAGE SHOWCASE (3D CAROUSEL / GRID / PRICE) -->
  <!-- ========================================================================= -->
  <section id="atelierStageSection" class="atelier-stage border-b border-[#DCD6C8] relative select-none">
    <!-- Sunlit Window Caustics Overlay -->
    <div class="atelier-caustics absolute inset-0"></div>

    <!-- Giant Architectural Brand Watermark (Center Background) -->
    <div class="absolute inset-0 flex items-center justify-center pointer-events-none overflow-hidden">
      <div id="atelierWatermarkText" class="atelier-watermark tracking-tighter">KHOTELS&reg;</div>
    </div>

    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-6 pb-10 relative z-10">

      <!-- Stage Top Editorial Bar: Hero Context + View Mode Switcher -->
      <div id="heroBannerSection" class="rounded-3xl p-4 sm:p-5 mb-5 bg-white/58 backdrop-blur-xl border border-white/65 shadow-xs flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div class="space-y-1 max-w-2xl">
          <div class="flex flex-wrap items-center gap-2">
            <span id="heroBadge" class="inline-block px-3 py-0.5 rounded-full text-[10px] font-extrabold uppercase tracking-wider bg-[#111111] text-white">
              Boutique Luxury • Entebbe, Uganda
            </span>
            <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-rose-100/90 text-rose-950 border border-rose-200">
              <i class="fa-solid fa-compass text-[#FF385C] mr-1 text-[9px]"></i>INTERACTIVE ROOM &amp; PACKAGE SHOWCASE
            </span>
          </div>
          <h1 id="heroTitle" class="text-xl sm:text-3xl md:text-4xl font-extrabold tracking-tight text-[#111111] leading-tight">
            Lakeside Elegance on the Shores of Lake Victoria
          </h1>
          <p id="heroSubtitle" class="text-xs sm:text-sm text-neutral-700 font-medium leading-relaxed">
            Experience tranquil lake views, 10 minutes from Entebbe International Airport with complimentary chauffeur pickup. Browse our 4 signature room categories and 4 curated packages in 3D Carousel, All-Rooms Grid, or Live Price Calculator view.
          </p>
        </div>

        <!-- Stage Mode Switcher (3D CAROUSEL | ALL 8 OPTIONS | PRICE CALCULATOR) + Pause Control -->
        <div class="flex flex-wrap items-center gap-2 shrink-0">
          <div class="inline-flex items-center p-1 rounded-2xl bg-[#EAE5DC] border border-[#D5CFC2]" role="group" aria-label="Room Showcase View Mode">
            <button type="button" id="modeBtnRing" onclick="setAtelierStageMode('ring')" class="px-3.5 py-2 rounded-xl text-xs font-mono-tech font-bold transition flex items-center space-x-1.5 bg-[#111111] text-white shadow-xs min-h-[40px] cursor-pointer">
              <i class="fa-solid fa-panorama text-[#FF385C] text-[11px]"></i>
              <span>3D CAROUSEL</span>
            </button>
            <button type="button" id="modeBtnGrid" onclick="setAtelierStageMode('grid')" class="px-3.5 py-2 rounded-xl text-xs font-mono-tech font-bold transition flex items-center space-x-1.5 text-[#111111] hover:bg-white/60 min-h-[40px] cursor-pointer">
              <i class="fa-solid fa-grip text-[11px]"></i>
              <span>ALL ROOMS (8)</span>
            </button>
            <button type="button" id="modeBtnFolio" onclick="setAtelierStageMode('folio')" class="px-3.5 py-2 rounded-xl text-xs font-mono-tech font-bold transition flex items-center space-x-1.5 text-[#111111] hover:bg-white/60 min-h-[40px] cursor-pointer">
              <i class="fa-solid fa-calculator text-[#FF385C] text-[11px]"></i>
              <span>PRICE &amp; DETAILS</span>
            </button>
          </div>

          <button type="button" id="orbitAutoBtn" onclick="toggleAutoOrbit()" class="px-3 py-2 rounded-xl bg-white/90 hover:bg-white border border-[#D5CFC2] text-xs font-mono-tech font-bold text-[#111111] flex items-center space-x-1.5 min-h-[40px] cursor-pointer" title="Pause or Resume Automatic Carousel Rotation">
            <i id="orbitAutoIcon" class="fa-solid fa-pause text-[#FF385C] text-[10px]"></i>
            <span id="orbitAutoLabel">Pause Rotation</span>
          </button>
        </div>
      </div>

      <!-- Category filter for the admin-curated carousel shelf -->
      <div class="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div id="edFilterBar" class="flex items-center gap-1 overflow-x-auto max-w-full border-b border-[#D5CFC2]" role="group" aria-label="Filter carousel by category">
          <button type="button" data-ed-filter="all" onclick="filterAtelierEditions('all')" aria-pressed="true" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-[#111111] text-[#111111]">Featured Curations</button>
          <button type="button" data-ed-filter="suite" onclick="filterAtelierEditions('suite')" aria-pressed="false" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-transparent text-neutral-600 hover:text-[#111111]">Suites &amp; Rooms</button>
          <button type="button" data-ed-filter="curated" onclick="filterAtelierEditions('curated')" aria-pressed="false" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-transparent text-neutral-600 hover:text-[#111111]">Curated Packages</button>
          <button type="button" data-ed-filter="safari" onclick="filterAtelierEditions('safari')" aria-pressed="false" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-transparent text-neutral-600 hover:text-[#111111]">Safari &amp; Charter</button>
          <button type="button" data-ed-filter="mice" onclick="filterAtelierEditions('mice')" aria-pressed="false" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-transparent text-neutral-600 hover:text-[#111111]">MICE &amp; Conference</button>
          <button type="button" data-ed-filter="wellness" onclick="filterAtelierEditions('wellness')" aria-pressed="false" class="ed-filter-pill flex-none whitespace-nowrap px-3 py-1.5 text-xs font-bold border-b-2 transition min-h-[38px] cursor-pointer border-transparent text-neutral-600 hover:text-[#111111]">Wellness, Pool &amp; Day Passes</button>
        </div>
        <div class="text-[11px] font-mono-tech text-neutral-700 font-semibold flex items-center space-x-2">
          <span class="inline-flex items-center"><i class="fa-solid fa-hand-pointer text-[#FF385C] mr-1"></i>Drag carousel, use arrow keys, or click any card to see exact pricing</span>
        </div>
      </div>

      <!-- =================================================================== -->
      <!-- MAIN SPATIAL CANVAS CONTAINER (Left Rail + Active Viewport + Right) -->
      <!-- =================================================================== -->
      <div class="relative min-h-[500px] sm:min-h-[540px] flex items-center justify-center">

        <!-- Left Vertical Tactile Pill -->
        <div class="hidden xl:flex flex-col items-center justify-center absolute left-0 top-1/2 -translate-y-1/2 z-30">
          <button type="button" onclick="setAtelierStageMode(atelierMode === 'grid' ? 'ring' : 'grid')" class="vertical-pill-rail py-5 px-2.5 rounded-full border border-dashed border-[#111111]/55 bg-white/80 backdrop-blur-md text-[10px] font-mono-tech font-bold tracking-widest uppercase text-[#111111] hover:bg-[#111111] hover:text-white transition cursor-pointer shadow-xs">
            SUITES &bull; 08
          </button>
        </div>

        <!-- Right Vertical Tactile Switcher -->
        <div class="hidden xl:flex flex-col items-center justify-center absolute right-0 top-1/2 -translate-y-1/2 z-30">
          <div class="py-3 px-2 rounded-full border border-dashed border-[#111111]/55 bg-white/85 backdrop-blur-md flex flex-col items-center space-y-2 shadow-xs">
            <button type="button" onclick="setAtelierStageMode('grid')" id="railBtnGrid" class="vertical-pill-rail py-2 px-1 text-[10px] font-mono-tech font-bold tracking-widest uppercase text-neutral-600 hover:text-[#111111] cursor-pointer">
              GRID
            </button>
            <span id="railIndicatorDot" class="w-3.5 h-3.5 rounded-full bg-[#111111] transition-transform"></span>
            <button type="button" onclick="setAtelierStageMode('ring')" id="railBtnRing" class="vertical-pill-rail py-2 px-1 text-[10px] font-mono-tech font-bold tracking-widest uppercase text-[#111111] cursor-pointer">
              3D VIEW
            </button>
          </div>
        </div>

        <!-- VIEWPORT A: 3D RING RUNWAY CAROUSEL (Default Hero View) -->
        <div id="stageRingViewport" class="w-full xl:px-14">
          <div id="ringDragSurface" class="ring-stage-container relative w-full h-[390px] sm:h-[430px] flex items-center justify-center cursor-grab active:cursor-grabbing">
            <!-- Populated dynamically by renderRingCards() -->
            <div id="ringCardsMount" class="relative w-full h-full"></div>

            <!-- Floating "DRAG OR CLICK" Cursor Pill Indicator -->
            <div class="absolute top-3 right-3 sm:right-8 pointer-events-none inline-flex items-center space-x-1.5 px-3 py-1 rounded-full bg-white/85 backdrop-blur-md border border-dashed border-[#111111]/40 text-[10px] font-mono-tech font-bold text-[#111111] shadow-2xs">
              <i class="fa-solid fa-arrows-left-right text-[#FF385C] text-[10px]"></i>
              <span>DRAG TO BROWSE &bull; CLICK FOR PRICE</span>
            </div>

            <!-- Prev / Next Controls -->
            <button type="button" onclick="stepAtelierEdition(-1)" aria-label="Previous Suite or Package" class="absolute left-1 sm:left-4 top-1/2 -translate-y-1/2 z-30 w-11 h-11 rounded-full bg-white/90 hover:bg-[#111111] text-[#111111] hover:text-white border border-[#D5CFC2] shadow-md flex items-center justify-center transition cursor-pointer">
              <i class="fa-solid fa-chevron-left text-xs"></i>
            </button>
            <button type="button" onclick="stepAtelierEdition(1)" aria-label="Next Suite or Package" class="absolute right-1 sm:right-4 top-1/2 -translate-y-1/2 z-30 w-11 h-11 rounded-full bg-white/90 hover:bg-[#111111] text-[#111111] hover:text-white border border-[#D5CFC2] shadow-md flex items-center justify-center transition cursor-pointer">
              <i class="fa-solid fa-chevron-right text-xs"></i>
            </button>
          </div>

          <!-- Bottom Selected Room Dock (Shows What's Included + Instant Price Calculator CTA) -->
          <div class="mt-3 bg-white/62 backdrop-blur-xl border border-white/65 rounded-2xl p-4 sm:p-5 shadow-sm space-y-3">
            <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
              <!-- Left: Active Suite Counter & Title -->
              <div class="min-w-0">
                <div class="flex items-center space-x-2 text-xs font-mono-tech text-neutral-700 font-bold">
                  <span id="dockEditionCounter">03 / 08</span>
                  <span>|</span>
                  <span id="dockEditionCategory" class="text-[#E00B41] uppercase">SIGNATURE SUITE</span>
                </div>
                <h2 id="dockEditionTitle" class="text-lg sm:text-2xl font-extrabold text-[#111111] tracking-tight mt-0.5">
                  CLASSIC LAKE SUITE
                </h2>
              </div>

              <!-- Right: Primary Action CTAs -->
              <div class="flex items-center gap-2 shrink-0">
                <button type="button" onclick="setAtelierStageMode('folio')" class="px-4 sm:px-5 py-3 rounded-full bg-[#111111] hover:bg-[#FF385C] text-white text-xs font-mono-tech font-bold uppercase tracking-wider flex items-center space-x-2 shadow-md transition cursor-pointer min-h-[44px]">
                  <span class="w-5 h-5 rounded-full bg-white/20 flex items-center justify-center"><i class="fa-solid fa-calculator text-[10px]"></i></span>
                  <span>SEE PRICE &amp; RESERVE</span>
                </button>
                <button type="button" onclick="inquireActiveEdition()" class="px-3.5 py-3 rounded-full bg-white hover:bg-[#F6F3EC] text-[#111111] border border-[#111111] text-xs font-bold flex items-center space-x-1.5 transition cursor-pointer min-h-[44px]" title="Ask Concierge About This Suite">
                  <i class="fa-solid fa-bell-concierge text-[#FF385C]"></i>
                  <span class="hidden sm:inline">Ask Alice</span>
                </button>
              </div>
            </div>

            <!-- Bottom Strip: 3 Included Perks & Features (Full-width 3-column Interactive Pills) -->
            <div id="dockComponentPills" class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-3 border-t border-black/10">
              <!-- Populated dynamically with the 3 included features of the active option -->
            </div>
          </div>
        </div>

        <!-- VIEWPORT B: THE ENTIRE HOSPITALITY COLLECTION — 08 OPTIONS GRID MATRIX -->
        <div id="stageGridViewport" class="w-full xl:px-14 hidden">
          <div class="text-center mb-4">
            <span class="text-[11px] font-mono-tech font-bold uppercase tracking-widest text-neutral-700 bg-white/80 px-3 py-1 rounded-full border border-[#D5CFC2]">
              THE ENTIRE HOSPITALITY COLLECTION &mdash; ALL 8 SUITES &amp; CURATED PACKAGES
            </span>
          </div>
          <div id="atelierGridMount" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <!-- Populated by renderGridCards() -->
          </div>
        </div>

        <!-- VIEWPORT C: SPLIT-SCREEN SUITE PHOTO HOTSPOTS + ITEMIZED STAY PRICE RECEIPT -->
        <div id="stageFolioSplitViewport" class="w-full xl:px-14 hidden">
          <div class="md:grid md:grid-cols-12 md:gap-6 lg:gap-8 items-start">

            <!-- Left Column (md:col-span-7): Italic Header + Hotspot Photo Canvas + Gallery Thumbnails -->
            <div class="md:col-span-7 space-y-3 mb-6 md:mb-0">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span id="splitEditorialKicker" class="text-[11px] font-mono-tech font-bold uppercase tracking-widest text-[#FF385C]">
                    INTERACTIVE SUITE PREVIEW &bull; CLICK DOTS ON PHOTO TO EXPLORE
                  </span>
                  <h2 id="splitEditorialTitle" class="font-editorial italic text-3xl sm:text-5xl text-[#111111] leading-none mt-0.5">
                    *03. Classic Lake Suite
                  </h2>
                </div>
                <div class="flex items-center space-x-2">
                  <button type="button" onclick="stepAtelierEdition(-1)" class="w-10 h-10 shrink-0 rounded-full bg-white border border-[#D5CFC2] hover:border-[#111111] text-[#111111] flex items-center justify-center transition cursor-pointer" title="Previous Option">
                    <i class="fa-solid fa-arrow-left text-xs"></i>
                  </button>
                  <button type="button" onclick="stepAtelierEdition(1)" class="w-10 h-10 shrink-0 rounded-full bg-white border border-[#D5CFC2] hover:border-[#111111] text-[#111111] flex items-center justify-center transition cursor-pointer" title="Next Option">
                    <i class="fa-solid fa-arrow-right text-xs"></i>
                  </button>
                  <button type="button" onclick="setAtelierStageMode('ring')" class="px-3 py-2 rounded-full bg-white border border-[#111111] text-xs font-mono-tech font-bold text-[#111111] hover:bg-[#111111] hover:text-white transition flex items-center space-x-1.5 min-h-[40px] cursor-pointer">
                    <i class="fa-solid fa-xmark text-xs"></i>
                    <span>Back to 3D View</span>
                  </button>
                </div>
              </div>

              <!-- Interactive Portrait Canvas with Spatial Hotspots -->
              <div class="relative rounded-3xl overflow-hidden bg-[#1A1A1A] border border-white/80 shadow-xl h-[360px] sm:h-[430px]">
                <img id="splitMainImage" src="https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp" alt="Selected Suite Preview" class="w-full h-full object-cover transition-all duration-500">
                <div class="absolute inset-0 bg-gradient-to-t from-black/70 via-black/10 to-black/20 pointer-events-none"></div>

                <!-- Top-Left Live Availability Pill -->
                <div class="absolute top-4 left-4 flex flex-wrap items-center gap-2">
                  <span id="splitAllotmentBadge" class="px-3 py-1 rounded-full text-[11px] font-mono-tech font-bold bg-emerald-100/95 text-emerald-950 border border-emerald-300 shadow-xs">
                    <i class="fa-solid fa-lock-open mr-1 text-emerald-700"></i>Instant Direct Availability
                  </span>
                  <span id="splitViewBadge" class="px-3 py-1 rounded-full text-[11px] font-bold bg-black/65 text-white backdrop-blur-md border border-white/20">
                    Lake Victoria Panorama &bull; 42 m&sup2;
                  </span>
                </div>

                <!-- Interactive Hotspot Nodes Overlay -->
                <div id="splitHotspotsMount" class="absolute inset-0"></div>

                <!-- Bottom Active Hotspot Callout Banner & Photo Switcher -->
                <div class="absolute bottom-4 inset-x-4 flex flex-col sm:flex-row sm:items-end justify-between gap-3">
                  <div id="activeHotspotCallout" class="hotspot-callout-pill max-w-full truncate">
                    <i class="fa-solid fa-bullseye text-[#FF385C] mr-1.5"></i>
                    <span id="activeHotspotText">01. DIRECT LAKE VICTORIA VIEW &mdash; $190/NIGHT SINGLE</span>
                  </div>
                  <div id="splitGalleryThumbs" class="flex items-center space-x-2 shrink-0"></div>
                </div>
              </div>

              <!-- Suite Description & Quick Department Guarantee Strip -->
              <div class="dls-card p-4 bg-white/95 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <p id="splitEditionDescription" class="text-xs text-neutral-700 font-medium leading-relaxed">
                  Lake Victoria view suite featuring mini lounge room entry, plush bath robes, in-room iron &amp; board, daily mineral water, coffee maker set, and electronic safe.
                </p>
                <div class="flex items-center space-x-2 shrink-0">
                  <span class="px-2.5 py-1 rounded-lg bg-rose-50 text-[#FF385C] border border-rose-200 text-[11px] font-bold whitespace-nowrap">
                    <i class="fa-solid fa-car-side mr-1"></i>Free Airport Pickup Included
                  </span>
                </div>
              </div>
            </div>

            <!-- Right Column (md:col-span-5): SERRATED ITEMIZED STAY SUMMARY & PRICE RECEIPT -->
            <div class="md:col-span-5">
              <div class="folio-serrated-top"></div>
              <div class="folio-receipt-paper px-5 sm:px-6 py-5 space-y-4">

                <!-- Receipt Header -->
                <div class="flex items-start justify-between border-b border-dashed border-neutral-300 pb-3">
                  <div>
                    <div id="folioBrandTitle" class="text-xl sm:text-2xl font-extrabold tracking-tight text-[#111111]">KHOTELS&reg;</div>
                    <div id="folioIssueCode" class="text-[10px] font-mono-tech text-neutral-700 font-semibold mt-0.5">
                      ITEMIZED STAY SUMMARY &amp; INSTANT PRICE QUOTE
                    </div>
                  </div>
                  <span id="folioSeasonBadge" class="px-2.5 py-1 rounded-md bg-emerald-100/90 text-emerald-950 font-mono-tech font-bold text-[10px] border border-emerald-300">
                    DIRECT RATE
                  </span>
                </div>

                <!-- Live Interactive Stay Configurator inside Receipt -->
                <div class="grid grid-cols-3 gap-2 bg-[#F6F3EC] p-2.5 rounded-xl border border-[#E5E0D5] text-xs">
                  <div>
                    <label id="folioCheckInLabel" for="folioCheckInInput" class="block text-[9px] font-mono-tech font-bold uppercase text-neutral-700">Check-In</label>
                    <input type="date" id="folioCheckInInput" onchange="recalculateActiveFolio()" class="w-full bg-transparent font-mono-tech font-bold text-[11px] text-[#111111] focus:outline-none mt-0.5">
                  </div>
                  <div>
                    <label id="folioNightsLabelInput" for="folioNightsSelect" class="block text-[9px] font-mono-tech font-bold uppercase text-neutral-700">Nights</label>
                    <select id="folioNightsSelect" onchange="recalculateActiveFolio()" class="w-full bg-transparent font-mono-tech font-bold text-[11px] text-[#111111] focus:outline-none mt-0.5">
                      <option value="1">1 Night</option>
                      <option value="2" selected>2 Nights</option>
                      <option value="3">3 Nights</option>
                      <option value="4">4 Nights</option>
                      <option value="5">5 Nights</option>
                      <option value="7">7 Nights</option>
                    </select>
                  </div>
                  <div>
                    <label id="folioAdultsLabelInput" for="folioAdultsSelect" class="block text-[9px] font-mono-tech font-bold uppercase text-neutral-700">Guests</label>
                    <select id="folioAdultsSelect" onchange="recalculateActiveFolio()" class="w-full bg-transparent font-mono-tech font-bold text-[11px] text-[#111111] focus:outline-none mt-0.5">
                      <option value="1">1 Adult (Single)</option>
                      <option value="2" selected>2 Adults (Double)</option>
                      <option value="3">3 Adults (+Twin)</option>
                    </select>
                  </div>
                </div>

                <!-- Progressive-Disclosure Safari Expedition & Staging Configurator (Visible for Edition 07 HEL-SAF) -->
                <div id="safariStagingConfiguratorBox" class="hidden rounded-xl border border-amber-300/90 bg-amber-50/75 p-3 space-y-2.5 text-xs">
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-mono-tech font-extrabold text-[10px] uppercase tracking-wider text-amber-950 flex items-center gap-1.5">
                      <i class="fa-solid fa-compass text-[#FF385C]"></i>
                      <span>Safari Expedition &amp; Staging Bridge</span>
                    </span>
                    <span class="px-2 py-0.5 rounded bg-emerald-900 text-white font-mono-tech font-bold text-[9px]">DUAL-INVOICE</span>
                  </div>
                  <div class="space-y-2">
                    <div>
                      <label for="folioSafariPackageSelect" class="block text-[9px] font-mono-tech font-bold uppercase text-neutral-700">1. Upcountry Safari Circuit (Live Catalogue)</label>
                      <select id="folioSafariPackageSelect" onchange="onSafariCircuitSelectionChange()" class="w-full mt-0.5 px-2.5 py-1.5 rounded-lg bg-white border border-amber-300 font-mono-tech font-bold text-[11px] text-[#111111] focus:outline-none">
                        <option value="ug-bwindi-gorilla-classic-5d">Bwindi Gorilla Trek Classic (5D &bull; $5,600/pp)</option>
                        <option value="staging_only">Entebbe Basecamp Staging Only (Own Safari Arranged)</option>
                      </select>
                    </div>
                    <div>
                      <label for="folioStagingModeSelect" class="block text-[9px] font-mono-tech font-bold uppercase text-neutral-700">2. KHotels Entebbe Staging Nights (Schedule 1)</label>
                      <select id="folioStagingModeSelect" onchange="onSafariStagingModeChange()" class="w-full mt-0.5 px-2.5 py-1.5 rounded-lg bg-white border border-amber-300 font-mono-tech font-bold text-[11px] text-[#111111] focus:outline-none">
                        <option value="1_pre" selected>1 Night Pre-Safari Arrival Staging (Entebbe)</option>
                        <option value="1_pre_1_post">2 Nights: 1 Pre-Safari + 1 Post-Safari Return (Entebbe)</option>
                      </select>
                    </div>
                  </div>
                  <div id="safariPartnerLodgesMount" class="pt-1.5 border-t border-amber-200/80 space-y-1 text-[10px] font-mono-tech text-neutral-800">
                    <!-- Populated dynamically with partner lodges & B2B voucher rules -->
                  </div>
                </div>

                <!-- Itemized Stay Line Items -->
                <div id="folioLineItemsMount" class="space-y-2.5 text-xs font-mono-tech py-1">
                  <!-- Populated dynamically by recalculateActiveFolio() -->
                </div>

                <!-- Optional 1-Tap Hospitality Add-On Toggles -->
                <div class="border-t border-dashed border-neutral-300 pt-3 space-y-1.5">
                  <div class="text-[10px] font-mono-tech font-bold uppercase tracking-wider text-neutral-700">
                    Optional Stay Extras (Tap to add):
                  </div>
                  <div class="grid grid-cols-1 gap-1.5">
                    <button type="button" onclick="toggleFolioAddon('dining')" id="addonBtnDining" class="px-3 py-2 rounded-xl border border-[#E5E7EB] bg-[#F8F9FA] hover:border-[#111111] text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]">
                      <span class="flex items-center space-x-2">
                        <i class="fa-solid fa-utensils text-[#FF385C] text-[10px]"></i>
                        <span class="font-semibold text-[#111111]">Chef Emmanuel Half-Board Dinner</span>
                      </span>
                      <span class="font-bold text-neutral-700">+$35/nt</span>
                    </button>
                    <button type="button" onclick="toggleFolioAddon('fasttrack')" id="addonBtnFasttrack" class="px-3 py-2 rounded-xl border border-[#E5E7EB] bg-[#F8F9FA] hover:border-[#111111] text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]">
                      <span class="flex items-center space-x-2">
                        <i class="fa-solid fa-plane-arrival text-emerald-700 text-[10px]"></i>
                        <span class="font-semibold text-[#111111]">Welcome Bouquet &amp; 2 PM Late Check-Out</span>
                      </span>
                      <span class="font-bold text-neutral-700">+$25</span>
                    </button>
                  </div>
                </div>

                <!-- Totals & 30% Direct Deposit Guarantee Calculation -->
                <div class="border-t border-dashed border-neutral-300 pt-3 space-y-1.5 font-mono-tech">
                  <div class="flex justify-between text-xs text-neutral-700">
                    <span>TOTAL STAY PRICE (<span id="folioNightsLabel">2 NIGHTS</span>)</span>
                    <span id="folioSubtotalUsd" class="font-bold text-[#111111]">$400.00</span>
                  </div>
                  <div class="flex justify-between text-[11px] text-neutral-700">
                    <span>LOCAL CURRENCY EQUIVALENT</span>
                    <span id="folioSubtotalUgx">UGX 1,500,000</span>
                  </div>
                  <div class="flex justify-between items-baseline pt-2 border-t border-neutral-200">
                    <div>
                      <span class="text-xs font-extrabold text-[#111111] block">30% DEPOSIT TO LOCK ROOM TODAY</span>
                      <span class="text-[10px] text-emerald-800 font-bold">Instant Room Lock &bull; Remaining 70% on Arrival</span>
                    </div>
                    <span id="folioDepositUsd" class="text-xl font-extrabold text-[#FF385C]">$120.00</span>
                  </div>
                </div>

                <!-- Primary & Secondary Conversion CTAs -->
                <div class="space-y-2 pt-1">
                  <button type="button" onclick="proceedToDirectDepositCheckout()" class="w-full py-3.5 px-4 bg-[#111111] hover:bg-[#FF385C] text-white font-mono-tech font-bold text-xs uppercase tracking-wider flex items-center justify-between transition cursor-pointer rounded-xl shadow-md min-h-[46px]">
                    <span>LOCK SUITE &amp; PAY 30% DEPOSIT</span>
                    <span class="flex items-center space-x-1.5">
                      <span id="folioCtaDepositBadge" class="bg-white/20 px-2 py-0.5 rounded text-[11px]">$120</span>
                      <i class="fa-solid fa-arrow-right"></i>
                    </span>
                  </button>
                  <div class="grid grid-cols-2 gap-2">
                    <button type="button" onclick="saveCurrentEditionToFolioBag()" class="py-2.5 px-3 rounded-xl border border-[#111111] text-[#111111] hover:bg-[#F6F3EC] font-mono-tech font-bold text-[11px] flex items-center justify-center space-x-1.5 transition cursor-pointer min-h-[42px]">
                      <i class="fa-solid fa-bookmark text-[#FF385C] text-[10px]"></i>
                      <span>SAVE THIS QUOTE</span>
                    </button>
                    <button type="button" onclick="inquireActiveEdition()" class="py-2.5 px-3 rounded-xl border border-[#DDDDDD] bg-[#F8F9FA] hover:border-[#111111] text-[#111111] font-mono-tech font-bold text-[11px] flex items-center justify-center space-x-1.5 transition cursor-pointer min-h-[42px]">
                      <i class="fa-solid fa-comments text-emerald-700 text-[10px]"></i>
                      <span>ASK CONCIERGE</span>
                    </button>
                  </div>
                </div>

                <!-- Barcode & Receipt Footer -->
                <div class="pt-3 text-center space-y-1">
                  <div class="folio-barcode mx-auto max-w-[230px] opacity-85"></div>
                  <p id="folioBarcodeCaption" class="text-[9px] font-mono-tech tracking-widest uppercase text-neutral-700 font-semibold">
                    BEST DIRECT RATE GUARANTEED &bull; KHOTELS OFFICIAL BOOKING
                  </p>
                </div>

              </div>
              <div class="folio-serrated-bottom"></div>

              <!-- Direct Concierge & WhatsApp Links Below Receipt -->
              <div class="mt-3 flex items-center justify-center space-x-6 text-xs font-semibold text-[#111111]">
                <button type="button" onclick="inquireActiveEdition()" class="hover:text-[#FF385C] underline underline-offset-4 flex items-center space-x-1.5 cursor-pointer py-1">
                  <i class="fa-regular fa-comment-dots text-[#FF385C]"></i>
                  <span>Chat with concierge</span>
                </button>
                <a id="folioWhatsappLink" href="https://api.whatsapp.com/send?phone=256772000000&amp;text=Hello%20KHotels%20Concierge%2C%20I%20am%20checking%20availability%20for%20a%20suite." target="_blank" rel="noopener" class="hover:text-emerald-700 underline underline-offset-4 flex items-center space-x-1.5 py-1">
                  <i class="fa-brands fa-whatsapp text-emerald-600 text-sm"></i>
                  <span>WhatsApp Direct</span>
                </a>
              </div>
            </div>

          </div>
        </div>

      </div>

      <!-- Airbnb Floating Search & Direct Rate Capsule (Synchronized with Atelier Folio) -->
      <div class="mt-6 bg-white/62 backdrop-blur-xl text-[#111111] p-2.5 sm:p-2 rounded-2xl sm:rounded-full shadow-lg border border-white/65 flex flex-col sm:flex-row items-stretch sm:items-center divide-y sm:divide-y-0 sm:divide-x divide-black/10 max-w-4xl w-full mx-auto">
        <!-- Where Segment -->
        <div class="px-5 py-2.5 sm:px-5 sm:py-2 text-left flex-1 w-full sm:w-auto">
          <label class="block text-[10px] font-extrabold uppercase tracking-widest text-neutral-700 mb-0.5">Where</label>
          <div class="flex items-center space-x-1.5">
            <i class="fa-solid fa-location-dot text-[#FF385C] text-xs shrink-0"></i>
            <span id="capsuleWhereLabel" class="text-xs sm:text-sm font-bold text-[#111111] truncate block">KHotels Entebbe (Lake Victoria)</span>
          </div>
        </div>
        <!-- Check-in Segment -->
        <div class="px-5 py-2.5 sm:px-5 sm:py-2 text-left flex-1 w-full sm:w-auto">
          <label for="capsuleCheckInInput" class="block text-[10px] font-extrabold uppercase tracking-widest text-neutral-700 mb-0.5">Check-in &amp; Stay</label>
          <div class="flex items-center space-x-1.5">
            <i class="fa-solid fa-calendar-days text-neutral-700 text-xs shrink-0"></i>
            <input id="capsuleCheckInInput" type="text" value="Today (Express)" aria-label="Check-in Date" class="text-xs sm:text-sm font-bold text-[#111111] bg-transparent outline-none w-full">
          </div>
        </div>
        <!-- Direct Benefit Segment -->
        <div class="px-5 py-2.5 sm:px-5 sm:py-2 text-left flex-1 w-full sm:w-auto">
          <label class="block text-[10px] font-extrabold uppercase tracking-widest text-neutral-700 mb-0.5">Direct Benefit</label>
          <div class="flex items-center space-x-1.5">
            <i class="fa-solid fa-gift text-emerald-600 text-xs shrink-0"></i>
            <span id="capsuleDirectBenefit" class="text-xs sm:text-sm font-bold text-[#FF385C] truncate block">Free Airport Transfer</span>
          </div>
        </div>
        <!-- Search CTA Button -->
        <div class="p-1.5 sm:p-1 w-full sm:w-auto shrink-0 flex items-center gap-1.5">
          <button type="button" onclick="setAtelierStageMode('folio')" class="dls-btn-rausch py-3 px-5 text-xs sm:text-sm flex items-center justify-center space-x-2 w-full rounded-xl sm:rounded-full shadow-md font-bold transition cursor-pointer min-h-[44px]">
            <i class="fa-solid fa-receipt"></i>
            <span>Check Direct Rates</span>
          </button>
        </div>
      </div>

    </div>
  </section>
"""

_LANDING_HTML_PART2 = """
  <!-- ========================================================================= -->
  <!-- SECTION 2: UNIVERSAL WELLNESS PRIVILEGES STRIP (Included With Every Stay) -->
  <!-- ========================================================================= -->
  <section class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 -mt-5 relative z-20">
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="dls-card p-4 bg-white/68 backdrop-blur-xl flex items-start space-x-3.5 border border-white/65 shadow-sm">
        <div class="w-10 h-10 rounded-xl bg-rose-50 text-[#FF385C] flex items-center justify-center shrink-0 text-base font-bold">
          <i class="fa-solid fa-dumbbell"></i>
        </div>
        <div>
          <h4 class="text-xs font-extrabold text-[#111111]">24/7 Modern Gym</h4>
          <p class="text-[11px] text-neutral-700 font-medium mt-0.5 leading-snug">Cardio &amp; Weights</p>
        </div>
      </div>

      <div class="dls-card p-4 bg-white/68 backdrop-blur-xl flex items-start space-x-3.5 border border-white/65 shadow-sm">
        <div class="w-10 h-10 rounded-xl bg-emerald-50 text-emerald-700 flex items-center justify-center shrink-0 text-base font-bold">
          <i class="fa-solid fa-spa"></i>
        </div>
        <div>
          <h4 class="text-xs font-extrabold text-[#111111]">Herbal Steam</h4>
          <p class="text-[11px] text-neutral-700 font-medium mt-0.5 leading-snug">Eucalyptus Detox</p>
        </div>
      </div>

      <div class="dls-card p-4 bg-white/68 backdrop-blur-xl flex items-start space-x-3.5 border border-white/65 shadow-sm">
        <div class="w-10 h-10 rounded-xl bg-amber-50 text-amber-700 flex items-center justify-center shrink-0 text-base font-bold">
          <i class="fa-solid fa-hand-sparkles"></i>
        </div>
        <div>
          <h4 class="text-xs font-extrabold text-[#111111]">Foot Massage</h4>
          <p class="text-[11px] text-neutral-700 font-medium mt-0.5 leading-snug">15-Min Welcome Perk</p>
        </div>
      </div>

      <div class="dls-card p-4 bg-white/68 backdrop-blur-xl flex items-start space-x-3.5 border border-white/65 shadow-sm">
        <div class="w-10 h-10 rounded-xl bg-cyan-50 text-cyan-700 flex items-center justify-center shrink-0 text-base font-bold">
          <i class="fa-solid fa-person-swimming"></i>
        </div>
        <div>
          <h4 class="text-xs font-extrabold text-[#111111]">Swimming Pool</h4>
          <p class="text-[11px] text-neutral-700 font-medium mt-0.5 leading-snug">Lakeside Sundeck</p>
        </div>
      </div>
    </div>
  </section>

  <!-- ========================================================================= -->
  <!-- SECTION 3: FOUR SIGNATURE ROOM CATEGORIES & SEASONAL RATE MATRIX         -->
  <!-- ========================================================================= -->
  <section id="rooms" class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
    <div class="flex flex-col md:flex-row md:items-end justify-between mb-8 gap-4">
      <div>
        <span class="text-xs font-bold uppercase tracking-wider text-[#FF385C]">Accommodations &amp; Seasonal Rates</span>
        <h2 class="text-2xl md:text-3xl font-extrabold text-[#111111] mt-1">Four Signature Room Categories</h2>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span id="liveInventorySummaryBadge" class="inline-flex items-center px-3 py-1.5 rounded-full text-xs font-mono-tech font-bold bg-emerald-100/90 text-emerald-950 border border-emerald-300">
          <i class="fa-solid fa-bolt text-emerald-700 mr-1.5 text-[10px]"></i>Direct AI Allotment Pool Active
        </span>
        <button type="button" onclick="setAtelierStageMode('grid'); document.getElementById('atelierStageSection').scrollIntoView({behavior:'smooth'});" class="px-3.5 py-1.5 rounded-full bg-white border border-[#111111] text-xs font-mono-tech font-bold text-[#111111] hover:bg-[#111111] hover:text-white transition cursor-pointer min-h-[38px]">
          <i class="fa-solid fa-grip mr-1 text-[10px]"></i>View All 8 Rooms &amp; Packages
        </button>
      </div>
    </div>

    <div id="signatureRoomsGridMount" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">

      <!-- Room 1: Classic Room / Standard Room -->
      <div class="dls-card overflow-hidden flex flex-col bg-white">
        <div class="h-48 bg-slate-200 relative overflow-hidden group cursor-pointer" onclick="inspectEditionInAtelier(0)">
          <img src="https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp" alt="Classic Room" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
          <div class="absolute top-3 left-3 bg-black/70 text-white backdrop-blur-md px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold">
            SUITE 01 &bull; 28 m&sup2;
          </div>
          <div class="absolute top-3 right-3 bg-white/95 backdrop-blur-md px-3 py-1 rounded-full text-xs font-black text-[#111111] shadow-sm">
            $180 <span class="text-[10px] text-neutral-700 font-normal">/ night</span>
          </div>
          <span class="absolute bottom-2.5 left-2.5 bg-black/65 text-white backdrop-blur-md text-[10px] font-bold px-2 py-0.5 rounded-md">
            Twin Bed Available
          </span>
        </div>
        <div class="p-5 flex-1 flex flex-col justify-between space-y-4">
          <div>
            <div class="flex items-center justify-between">
              <h3 class="font-extrabold text-base text-[#111111]">Classic Room / Standard</h3>
            </div>
            <!-- Occupancy Pricing Pill -->
            <div class="mt-2 p-2.5 bg-[#F8F9FA] border border-[#E5E7EB] rounded-xl text-[11px] space-y-1">
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>1 Person (Single):</span>
                <span class="font-bold text-[#FF385C]">$180 USD</span>
              </div>
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>2 People (Twin):</span>
                <span class="font-bold text-[#FF385C]">$180 USD</span>
              </div>
            </div>
            <!-- Amenities Checklist -->
            <div class="mt-3 space-y-1 text-[11px] text-neutral-700 font-medium">
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Bedding + Optional Separate Twin Bed</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Refrigerated Mini Bar</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>2 Bottles of Water Daily</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Coffee Maker &amp; Tea Set</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Private En-suite Washrooms</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Wardrobe with Electronic Safe</span></div>
              <div class="flex items-center space-x-1.5 text-neutral-500"><i class="fa-solid fa-circle-info text-[10px]"></i><span>Laundry (Charged separately)</span></div>
            </div>
          </div>
          <div class="space-y-2">
            <button type="button" onclick="inspectEditionInAtelier(0)" class="w-full py-2.5 rounded-xl bg-[#111111] hover:bg-[#FF385C] text-white font-mono-tech font-bold text-[11px] uppercase tracking-wider transition cursor-pointer min-h-[42px]">
              <i class="fa-solid fa-calculator mr-1"></i>Calculate Price &amp; Reserve
            </button>
            <button type="button" onclick="startInquiry('Classic Room / Standard Room', 180)" class="w-full py-2 rounded-xl border border-[#222222] text-[#222222] font-semibold text-xs hover:bg-[#F7F7F7] transition cursor-pointer min-h-[40px]">
              Inquire / Book Direct
            </button>
          </div>
        </div>
      </div>

      <!-- Room 2: Classic Suite -->
      <div class="dls-card overflow-hidden flex flex-col bg-white">
        <div class="h-48 bg-slate-200 relative overflow-hidden group cursor-pointer" onclick="inspectEditionInAtelier(1)">
          <img src="https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp" alt="Classic Suite" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
          <div class="absolute top-3 left-3 bg-black/70 text-white backdrop-blur-md px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold">
            SUITE 02 &bull; 38 m&sup2;
          </div>
          <div class="absolute top-3 right-3 bg-white/95 backdrop-blur-md px-3 py-1 rounded-full text-xs font-black text-[#111111] shadow-sm">
            $180 - $190
          </div>
          <span class="absolute bottom-2.5 left-2.5 bg-slate-900/75 text-white backdrop-blur-md text-[10px] font-bold px-2 py-0.5 rounded-md">
            City View &bull; Lounge Entry
          </span>
        </div>
        <div class="p-5 flex-1 flex flex-col justify-between space-y-4">
          <div>
            <h3 class="font-extrabold text-base text-[#111111]">Classic Suite</h3>
            <!-- Occupancy Pricing Pill -->
            <div class="mt-2 p-2.5 bg-[#F8F9FA] border border-[#E5E7EB] rounded-xl text-[11px] space-y-1">
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>1 Person (Single):</span>
                <span class="font-bold text-[#FF385C]">$180 USD</span>
              </div>
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>2 People (Double):</span>
                <span class="font-bold text-[#FF385C]">$190 USD</span>
              </div>
            </div>
            <!-- Amenities Checklist -->
            <div class="mt-3 space-y-1 text-[11px] text-neutral-700 font-medium">
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>City View Panorama</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Lounge Room Entry</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Bar &amp; Coffee Set</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>2 Bottles of Water Daily</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Private En-suite Washrooms</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Wardrobe with Safe</span></div>
              <div class="flex items-center space-x-1.5 text-neutral-500"><i class="fa-solid fa-circle-info text-[10px]"></i><span>Laundry (Charged separately)</span></div>
            </div>
          </div>
          <div class="space-y-2">
            <button type="button" onclick="inspectEditionInAtelier(1)" class="w-full py-2.5 rounded-xl bg-[#111111] hover:bg-[#FF385C] text-white font-mono-tech font-bold text-[11px] uppercase tracking-wider transition cursor-pointer min-h-[42px]">
              <i class="fa-solid fa-calculator mr-1"></i>Calculate Price &amp; Reserve
            </button>
            <button type="button" onclick="startInquiry('Classic Suite', 180)" class="w-full py-2 rounded-xl border border-[#222222] text-[#222222] font-semibold text-xs hover:bg-[#F7F7F7] transition cursor-pointer min-h-[40px]">
              Inquire / Book Direct
            </button>
          </div>
        </div>
      </div>

      <!-- Room 3: Classic Lake Suite -->
      <div class="dls-card overflow-hidden flex flex-col border-[#FF385C]/40 relative bg-white">
        <div class="absolute top-3 left-3 z-10 bg-[#FF385C] text-white px-2.5 py-0.5 rounded-full text-[10px] font-extrabold uppercase tracking-wider shadow">
          SUITE 03 &bull; LAKE VIEW
        </div>
        <div class="h-48 bg-slate-200 relative overflow-hidden group cursor-pointer" onclick="inspectEditionInAtelier(2)">
          <img src="https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp" alt="Classic Lake Suite" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
          <div class="absolute top-3 right-3 bg-white/95 backdrop-blur-md px-3 py-1 rounded-full text-xs font-black text-[#111111] shadow-sm">
            $190 - $200
          </div>
          <span class="absolute bottom-2.5 left-2.5 bg-slate-900/75 text-white backdrop-blur-md text-[10px] font-bold px-2 py-0.5 rounded-md">
            Lake Victoria View &bull; 42 m&sup2;
          </span>
        </div>
        <div class="p-5 flex-1 flex flex-col justify-between space-y-4">
          <div>
            <h3 class="font-extrabold text-base text-[#111111]">Classic Lake Suite</h3>
            <!-- Occupancy Pricing Pill -->
            <div class="mt-2 p-2.5 bg-[#F8F9FA] border border-[#E5E7EB] rounded-xl text-[11px] space-y-1">
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>1 Person (Single):</span>
                <span class="font-bold text-[#FF385C]">$190 USD</span>
              </div>
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>2 People (Double):</span>
                <span class="font-bold text-[#FF385C]">$200 USD</span>
              </div>
            </div>
            <!-- Amenities Checklist -->
            <div class="mt-3 space-y-1 text-[11px] text-neutral-700 font-medium">
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Direct Lake Victoria View</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Lounge Room Entry</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Plush Bath Robes &amp; Slippers</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Iron &amp; Ironing Board</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Bar &amp; Coffee Set</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>2 Bottles of Water Daily</span></div>
              <div class="flex items-center space-x-1.5 text-neutral-500"><i class="fa-solid fa-circle-info text-[10px]"></i><span>Laundry (Charged separately)</span></div>
            </div>
          </div>
          <div class="space-y-2">
            <button type="button" onclick="inspectEditionInAtelier(2)" class="dls-btn-rausch w-full py-2.5 text-[11px] font-mono-tech uppercase tracking-wider shadow-xs cursor-pointer min-h-[42px]">
              <i class="fa-solid fa-calculator mr-1"></i>Calculate Price &amp; Reserve
            </button>
            <button type="button" onclick="startInquiry('Classic Lake Suite', 190)" class="w-full py-2 rounded-xl border border-[#222222] text-[#222222] font-semibold text-xs hover:bg-[#F7F7F7] transition cursor-pointer min-h-[40px]">
              Inquire / Book Direct
            </button>
          </div>
        </div>
      </div>

      <!-- Room 4: Junior Lake Suite -->
      <div class="dls-card overflow-hidden flex flex-col bg-white">
        <div class="h-48 bg-slate-200 relative overflow-hidden group cursor-pointer" onclick="inspectEditionInAtelier(3)">
          <img src="https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp" alt="Junior Lake Suite" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
          <div class="absolute top-3 left-3 bg-black/70 text-white backdrop-blur-md px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold">
            SUITE 04 &bull; 48 m&sup2;
          </div>
          <div class="absolute top-3 right-3 bg-white/95 backdrop-blur-md px-3 py-1 rounded-full text-xs font-black text-[#111111] shadow-sm">
            $200 - $205
          </div>
          <span class="absolute bottom-2.5 left-2.5 bg-slate-900/75 text-white backdrop-blur-md text-[10px] font-bold px-2 py-0.5 rounded-md">
            Elevated Lake Victoria View
          </span>
        </div>
        <div class="p-5 flex-1 flex flex-col justify-between space-y-4">
          <div>
            <h3 class="font-extrabold text-base text-[#111111]">Junior Lake Suite</h3>
            <!-- Occupancy Pricing Pill -->
            <div class="mt-2 p-2.5 bg-[#F8F9FA] border border-[#E5E7EB] rounded-xl text-[11px] space-y-1">
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>1 Person (Single):</span>
                <span class="font-bold text-[#FF385C]">$200 USD</span>
              </div>
              <div class="flex justify-between font-semibold text-[#111111]">
                <span>2 People (Double):</span>
                <span class="font-bold text-[#FF385C]">$205 USD</span>
              </div>
            </div>
            <!-- Amenities Checklist -->
            <div class="mt-3 space-y-1 text-[11px] text-neutral-700 font-medium">
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Elevated Lake Panorama</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Lounge Room Entry</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Plush Bath Robes &amp; Slippers</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Iron &amp; Ironing Board</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>Mini Bar &amp; Coffee Set</span></div>
              <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>2 Bottles of Water Daily</span></div>
              <div class="flex items-center space-x-1.5 text-neutral-500"><i class="fa-solid fa-circle-info text-[10px]"></i><span>Laundry (Charged separately)</span></div>
            </div>
          </div>
          <div class="space-y-2">
            <button type="button" onclick="inspectEditionInAtelier(3)" class="w-full py-2.5 rounded-xl bg-[#111111] hover:bg-[#FF385C] text-white font-mono-tech font-bold text-[11px] uppercase tracking-wider transition cursor-pointer min-h-[42px]">
              <i class="fa-solid fa-calculator mr-1"></i>Calculate Price &amp; Reserve
            </button>
            <button type="button" onclick="startInquiry('Junior Lake Suite', 200)" class="w-full py-2 rounded-xl border border-[#222222] text-[#222222] font-semibold text-xs hover:bg-[#F7F7F7] transition cursor-pointer min-h-[40px]">
              Inquire / Book Direct
            </button>
          </div>
        </div>
      </div>

    </div>
  </section>

  <!-- ========================================================================= -->
  <!-- SECTION 3B: WELLNESS, SPA & LAKESIDE FACILITIES (Anchor: #amenities)      -->
  <!-- ========================================================================= -->
  <section id="amenities" class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-14 scroll-mt-24">
    <div class="flex flex-col md:flex-row md:items-end justify-between mb-6 gap-4">
      <div>
        <span class="text-xs font-bold uppercase tracking-wider text-[#FF385C]">Wellness Sanctuary &amp; Day Passes</span>
        <h2 class="text-2xl md:text-3xl font-extrabold text-[#111111] mt-1">Included for Residents &bull; Open by Day Pass</h2>
        <p class="text-xs sm:text-sm text-neutral-700 mt-1 max-w-2xl">
          Every in-house guest enjoys complimentary access to our 24/7 fitness studio, eucalyptus herbal steam room, 15-minute welcome foot reflexology, and lakeside swimming pool. Non-resident day guests may reserve a daily pass.
        </p>
      </div>
      <button type="button" onclick="filterAtelierEditions('wellness'); document.getElementById('atelierStageSection').scrollIntoView({ behavior: 'smooth' });" class="px-4 py-2.5 rounded-full bg-[#111111] hover:bg-[#FF385C] text-white text-xs font-mono-tech font-bold uppercase tracking-wider transition cursor-pointer shrink-0 min-h-[42px]">
        <i class="fa-solid fa-spa mr-1.5"></i>Explore Wellness &amp; Passes
      </button>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
      <article class="dls-card overflow-hidden bg-white flex flex-col">
        <div class="h-44 relative overflow-hidden bg-slate-200">
          <img src="https://khotels.ug/images/all-images/gym.webp" alt="KHotels 24/7 Modern Fitness Gym" class="w-full h-full object-cover">
          <span class="absolute top-3 left-3 px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-emerald-900/90 text-white">RESIDENT $0</span>
        </div>
        <div class="p-4 space-y-1 flex-1">
          <h3 class="text-sm font-extrabold text-[#111111]">24/7 Modern Fitness Gym</h3>
          <p class="text-xs text-neutral-700">Technogym cardio, free weights, and climate-controlled conditioning floor.</p>
        </div>
      </article>

      <article class="dls-card overflow-hidden bg-white flex flex-col">
        <div class="h-44 relative overflow-hidden bg-slate-200">
          <img src="https://khotels.ug/images/all-images/steam.webp" alt="KHotels Eucalyptus Herbal Steam Room" class="w-full h-full object-cover">
          <span class="absolute top-3 left-3 px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-emerald-900/90 text-white">RESIDENT $0</span>
        </div>
        <div class="p-4 space-y-1 flex-1">
          <h3 class="text-sm font-extrabold text-[#111111]">Eucalyptus Herbal Steam</h3>
          <p class="text-xs text-neutral-700">Jet-lag recovery steam sanctuary with fresh botanical eucalyptus infusion.</p>
        </div>
      </article>

      <article class="dls-card overflow-hidden bg-white flex flex-col">
        <div class="h-44 relative overflow-hidden bg-slate-200">
          <img src="https://khotels.ug/images/all-images/massage.webp" alt="KHotels 15-Minute Welcome Foot Reflexology" class="w-full h-full object-cover">
          <span class="absolute top-3 left-3 px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-emerald-900/90 text-white">RESIDENT $0</span>
        </div>
        <div class="p-4 space-y-1 flex-1">
          <h3 class="text-sm font-extrabold text-[#111111]">15-Min Foot Reflexology</h3>
          <p class="text-xs text-neutral-700">Complimentary welcoming arrival foot ritual for every hotel resident.</p>
        </div>
      </article>

      <article class="dls-card overflow-hidden bg-white flex flex-col">
        <div class="h-44 relative overflow-hidden bg-slate-200">
          <img src="https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80" alt="KHotels Lakeside Swimming Pool and Sundeck" class="w-full h-full object-cover">
          <span class="absolute top-3 left-3 px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-black/75 text-white">DAY PASS $20</span>
        </div>
        <div class="p-4 space-y-1 flex-1">
          <h3 class="text-sm font-extrabold text-[#111111]">Lakeside Pool &amp; Sundeck</h3>
          <p class="text-xs text-neutral-700">Included for residents; non-resident walk-in day passes ($20/day, 25 daily quota).</p>
        </div>
      </article>
    </div>
  </section>

  <!-- ========================================================================= -->
  <!-- SECTION 4: 2-COLUMN LIVE CONCIERGE & MULTI-DEPARTMENT SLA DISPATCH        -->
  <!-- ========================================================================= -->
  <section id="concierge" class="bg-[#EFECE4] py-14 border-t border-[#DCD6C8]">
    <div class="max-w-6xl mx-auto px-4 sm:px-6">

      <div class="flex flex-col md:flex-row md:items-end justify-between mb-8 gap-4">
        <div>
          <span class="text-xs font-bold uppercase tracking-wider text-[#FF385C]">Direct Concierge &amp; Specialist Dispatch</span>
          <h2 class="text-2xl md:text-3xl font-extrabold text-[#111111] mt-1">Talk to Our Front Desk Concierge</h2>
          <p class="text-xs text-neutral-700 font-medium mt-1 max-w-2xl">
            Ask questions about corporate rates, shuttle transfers, conference facilities, or special requests. Powered by Levanto Labs Sage2 (sub-150ms slot extraction) &amp; TypeSafe AI Jev for instant decision speeds.
          </p>
        </div>
        <div class="flex items-center space-x-2 shrink-0">
          <a id="conciergeWhatsappBtn" href="https://api.whatsapp.com/send?phone=256772000000" target="_blank" rel="noopener" class="px-3.5 py-2 rounded-full bg-emerald-100/90 hover:bg-emerald-200/80 text-emerald-950 border border-emerald-300 text-xs font-bold flex items-center space-x-1.5 transition min-h-[40px]">
            <i class="fa-brands fa-whatsapp text-emerald-700 text-sm"></i>
            <span>1-Tap WhatsApp Desk</span>
          </a>
        </div>
      </div>

      <!-- Responsive 2-Column Layout on >=768px (Governance Rule 5.1) -->
      <div class="md:grid md:grid-cols-12 md:gap-6 lg:gap-8 items-start">

        <!-- Left Column (md:col-span-5): On-Duty Hospitality Specialists & Active Folio Card -->
        <div class="md:col-span-5 space-y-4 mb-6 md:mb-0">

          <!-- Multi-Department SLA Specialists Card (Governance Rule 6) -->
          <div class="dls-card p-5 bg-white space-y-3.5">
            <div class="flex items-center justify-between border-b border-[#EBEBEB] pb-3">
              <div>
                <h3 class="text-sm font-extrabold text-[#111111]">On-Duty Hospitality Specialists</h3>
                <p class="text-[11px] text-neutral-700 font-medium">Tap a department to route your inquiry with verified SLA timers</p>
              </div>
              <span class="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold uppercase tracking-wider bg-emerald-100/90 text-emerald-950">
                5 Live Desks
              </span>
            </div>

            <div class="space-y-2">
              <!-- Specialist 1: Alice Namubiru (Front Desk) -->
              <button type="button" onclick="selectSpecialistPrompt('front_desk')" class="w-full p-2.5 rounded-xl bg-[#F8F9FA] hover:bg-rose-50/70 border border-[#E5E7EB] hover:border-[#FF385C] text-left transition flex items-center justify-between cursor-pointer min-h-[52px]">
                <div class="flex items-center space-x-2.5 min-w-0">
                  <div class="w-8 h-8 rounded-full bg-rose-100 text-[#FF385C] flex items-center justify-center text-xs font-bold shrink-0">
                    <i class="fa-solid fa-bell-concierge"></i>
                  </div>
                  <div class="min-w-0">
                    <div class="text-xs font-extrabold text-[#111111] truncate" id="rosterFrontDeskName">Alice Namubiru</div>
                    <div class="text-[10px] text-neutral-700 font-medium truncate">Front Office Reception &amp; Concierge</div>
                  </div>
                </div>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-emerald-100/90 text-emerald-950 shrink-0">5m SLA</span>
              </button>

              <!-- Specialist 2: Chef Emmanuel Kato (Culinary) -->
              <button type="button" onclick="selectSpecialistPrompt('culinary')" class="w-full p-2.5 rounded-xl bg-[#F8F9FA] hover:bg-rose-50/70 border border-[#E5E7EB] hover:border-[#FF385C] text-left transition flex items-center justify-between cursor-pointer min-h-[52px]">
                <div class="flex items-center space-x-2.5 min-w-0">
                  <div class="w-8 h-8 rounded-full bg-amber-100 text-amber-800 flex items-center justify-center text-xs font-bold shrink-0">
                    <i class="fa-solid fa-utensils"></i>
                  </div>
                  <div class="min-w-0">
                    <div class="text-xs font-extrabold text-[#111111] truncate">Chef Emmanuel Kato</div>
                    <div class="text-[10px] text-neutral-700 font-medium truncate">Executive Kitchen &amp; Pure Veg/Halal F&amp;B</div>
                  </div>
                </div>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-amber-100/90 text-amber-950 shrink-0">10m SLA</span>
              </button>

              <!-- Specialist 3: Godfrey Mukasa (Airport Transport) -->
              <button type="button" onclick="selectSpecialistPrompt('transport')" class="w-full p-2.5 rounded-xl bg-[#F8F9FA] hover:bg-rose-50/70 border border-[#E5E7EB] hover:border-[#FF385C] text-left transition flex items-center justify-between cursor-pointer min-h-[52px]">
                <div class="flex items-center space-x-2.5 min-w-0">
                  <div class="w-8 h-8 rounded-full bg-sky-100 text-sky-800 flex items-center justify-center text-xs font-bold shrink-0">
                    <i class="fa-solid fa-car-side"></i>
                  </div>
                  <div class="min-w-0">
                    <div class="text-xs font-extrabold text-[#111111] truncate">Godfrey Mukasa</div>
                    <div class="text-[10px] text-neutral-700 font-medium truncate">Airport Logistics &amp; EBB Chauffeur Radar</div>
                  </div>
                </div>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-sky-100/90 text-sky-950 shrink-0">15m SLA</span>
              </button>

              <!-- Specialist 4: Grace Nakato (Housekeeping) -->
              <button type="button" onclick="selectSpecialistPrompt('housekeeping')" class="w-full p-2.5 rounded-xl bg-[#F8F9FA] hover:bg-rose-50/70 border border-[#E5E7EB] hover:border-[#FF385C] text-left transition flex items-center justify-between cursor-pointer min-h-[52px]">
                <div class="flex items-center space-x-2.5 min-w-0">
                  <div class="w-8 h-8 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center text-xs font-bold shrink-0">
                    <i class="fa-solid fa-bed"></i>
                  </div>
                  <div class="min-w-0">
                    <div class="text-xs font-extrabold text-[#111111] truncate">Grace Nakato</div>
                    <div class="text-[10px] text-neutral-700 font-medium truncate">Executive Housekeeping &amp; Suite Setup</div>
                  </div>
                </div>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-emerald-100/90 text-emerald-950 shrink-0">10m SLA</span>
              </button>

              <!-- Specialist 5: GM Mr. Kash (Commercial & Concessions) -->
              <button type="button" onclick="selectSpecialistPrompt('gm_concession')" class="w-full p-2.5 rounded-xl bg-[#F8F9FA] hover:bg-rose-50/70 border border-[#E5E7EB] hover:border-[#FF385C] text-left transition flex items-center justify-between cursor-pointer min-h-[52px]">
                <div class="flex items-center space-x-2.5 min-w-0">
                  <div class="w-8 h-8 rounded-full bg-purple-100 text-purple-900 flex items-center justify-center text-xs font-bold shrink-0">
                    <i class="fa-solid fa-shield-halved"></i>
                  </div>
                  <div class="min-w-0">
                    <div class="text-xs font-extrabold text-[#111111] truncate">GM Mr. Kash</div>
                    <div class="text-[10px] text-neutral-700 font-medium truncate">Tier 2 Commercial &amp; Group Rate Authority</div>
                  </div>
                </div>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-purple-100/90 text-purple-950 shrink-0">15m SLA</span>
              </button>
            </div>
          </div>

          <!-- Tactile Selected Stay Boarding-Pass Voucher (Bridges Room Selection to Checkout) -->
          <div class="rounded-2xl overflow-hidden bg-white border border-[#DCD6C8] shadow-md">
            <!-- Top Suite Photograph & Editorial Badge Header -->
            <div class="relative h-28 bg-neutral-900 overflow-hidden group cursor-pointer" onclick="setAtelierStageMode('folio'); document.getElementById('atelierStageSection').scrollIntoView({behavior:'smooth'});">
              <img id="sidebarSuiteThumb" src="https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp" alt="Selected Room Preview" class="w-full h-full object-cover opacity-85 group-hover:scale-105 transition duration-500">
              <div class="absolute inset-0 bg-gradient-to-t from-black/85 via-black/35 to-black/20"></div>
              <div class="absolute top-3 inset-x-3.5 flex items-center justify-between">
                <span class="px-2.5 py-0.5 rounded-full text-[9px] font-mono-tech font-bold uppercase tracking-widest bg-black/75 text-white backdrop-blur-md border border-white/15 flex items-center space-x-1.5">
                  <span class="w-1.5 h-1.5 rounded-full bg-emerald-400"></span>
                  <span>SELECTED STAY QUOTE</span>
                </span>
                <span id="sidebarFolioCode" class="px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-white/95 text-[#111111] shadow-xs">SUITE 03 (CLS-LK)</span>
              </div>
              <div class="absolute bottom-2.5 inset-x-3.5 flex items-end justify-between text-white">
                <div class="min-w-0 pr-2">
                  <h4 id="sidebarFolioTitle" class="text-sm font-extrabold leading-tight truncate">Classic Lake Suite</h4>
                  <p id="sidebarSuiteSub" class="text-[10px] text-white/85 font-medium truncate">Direct Lake Victoria View &bull; 42 m&sup2;</p>
                </div>
                <span class="text-[10px] font-mono-tech font-bold text-rose-200 underline shrink-0">Edit Quote</span>
              </div>
            </div>

            <!-- Perforated Boarding-Pass Notch Divider -->
            <div class="relative flex items-center justify-between bg-[#FBF9F5] px-2 py-1">
              <span class="w-4 h-4 rounded-full bg-[#EFECE4] border border-[#DCD6C8] -ml-4 shrink-0"></span>
              <div class="w-full border-t border-dashed border-[#D5CFC2] my-1"></div>
              <span class="w-4 h-4 rounded-full bg-[#EFECE4] border border-[#DCD6C8] -mr-4 shrink-0"></span>
            </div>

            <!-- 3-Cell Itemized Stay Breakdown Grid -->
            <div class="px-4 py-3 bg-[#FBF9F5] space-y-2.5">
              <div class="grid grid-cols-3 gap-2 text-center">
                <div class="p-2 rounded-xl bg-white border border-[#E6E1D6]">
                  <span class="text-[9px] font-mono-tech uppercase text-neutral-600 block">Duration</span>
                  <span id="sidebarStayNights" class="text-xs font-extrabold text-[#111111]">2 Nights</span>
                </div>
                <div class="p-2 rounded-xl bg-white border border-[#E6E1D6]">
                  <span class="text-[9px] font-mono-tech uppercase text-neutral-600 block">Guests</span>
                  <span id="sidebarStayGuests" class="text-xs font-extrabold text-[#111111]">2 Adults</span>
                </div>
                <div class="p-2 rounded-xl bg-white border border-[#E6E1D6]">
                  <span class="text-[9px] font-mono-tech uppercase text-neutral-600 block">Total Price</span>
                  <span id="sidebarStayTotal" class="text-xs font-extrabold text-[#111111]">$400 USD</span>
                </div>
              </div>
              <div class="flex items-center justify-between text-[11px] px-1">
                <span id="sidebarFolioMeta" class="text-neutral-700 font-medium truncate">2 Nights &bull; 2 Adults &bull; Total $400</span>
                <span class="text-emerald-800 font-mono-tech font-bold text-[10px] shrink-0 ml-2"><i class="fa-solid fa-car-side mr-1"></i>Free EBB Pickup</span>
              </div>
            </div>

            <!-- Warm Linen Deposit Lock Footer -->
            <div class="p-4 bg-[#F3EFE6] border-t border-[#E2DDD2] flex items-center justify-between gap-3">
              <div>
                <span class="text-[10px] font-mono-tech font-bold uppercase tracking-wider text-neutral-700 block">30% Deposit to Hold Room</span>
                <div class="flex items-baseline space-x-1.5">
                  <span id="sidebarFolioDeposit" class="text-base font-mono-tech font-extrabold text-[#111111]">$120.00 USD</span>
                  <span class="text-[10px] text-emerald-800 font-semibold">Instant Hold</span>
                </div>
              </div>
              <div class="flex items-center gap-1.5">
                <button type="button" onclick="setAtelierStageMode('folio'); document.getElementById('atelierStageSection').scrollIntoView({behavior:'smooth'});" title="Customize Dates or Add-ons" class="px-2.5 py-2.5 rounded-xl bg-white hover:bg-neutral-100 text-[#111111] border border-[#D5CFC2] text-xs font-bold transition cursor-pointer min-h-[40px]">
                  <i class="fa-solid fa-sliders"></i>
                </button>
                <button type="button" onclick="proceedToDirectDepositCheckout()" class="dls-btn-rausch px-4 py-2.5 text-xs font-bold flex items-center space-x-1.5 cursor-pointer min-h-[40px] shadow-xs">
                  <span>Reserve Now</span>
                  <i class="fa-solid fa-arrow-right text-[10px]"></i>
                </button>
              </div>
            </div>
          </div>

        </div>

        <!-- Right Column (md:col-span-7): Interactive Live Concierge Chat Capsule -->
        <div class="md:col-span-7">
          <div class="dls-card bg-white overflow-hidden shadow-lg border border-[#EBEBEB]">

            <!-- Chat Header -->
            <div class="p-4 sm:p-5 border-b border-[#EBEBEB] bg-[#FAFAFA] flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center space-x-3.5">
                <div class="w-10 h-10 shrink-0 rounded-full bg-rose-50 border border-rose-100 flex items-center justify-center text-[#FF385C] font-bold text-sm">
                  <i class="fa-solid fa-bell-concierge"></i>
                </div>
                <div>
                  <div class="flex items-center space-x-2">
                    <span id="chatStaffName" class="text-sm font-extrabold text-[#111111]">Alice Namubiru</span>
                    <span class="px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-emerald-100/90 text-emerald-950">
                      ON DUTY
                    </span>
                  </div>
                  <p id="chatStaffSlaSubtitle" class="text-[11px] text-neutral-700 font-medium">Front Office Concierge • Guaranteed SLA in &lt;15 mins</p>
                </div>
              </div>
              <div class="flex items-center space-x-2">
                <span id="durableStateBadge" class="text-[10px] font-semibold text-indigo-900 bg-indigo-100/80 px-2.5 py-1 rounded-md border border-indigo-200 flex items-center" title="Linked to Durable 8-State SafariCase State Machine">
                  <span class="inline-block w-1.5 h-1.5 rounded-full bg-indigo-600 mr-1.5"></span>Stage: New Inquiry
                </span>
                <span class="text-[11px] font-semibold text-emerald-950 bg-emerald-100/80 px-2.5 py-1 rounded-md border border-emerald-200 flex items-center">
                  <span class="inline-block w-1.5 h-1.5 rounded-full bg-emerald-600 mr-1.5 live-dot"></span>Concierge Active
                </span>
              </div>
            </div>

            <!-- Messages Area -->
            <div id="chatMessages" class="p-5 sm:p-6 h-80 overflow-y-auto space-y-4 bg-white text-xs">
              <!-- Initial Welcome Message from Concierge -->
              <div class="flex items-start space-x-3">
                <div id="chatWelcomeAvatar" class="w-7 h-7 rounded-full bg-[#FF385C] text-white flex items-center justify-center text-[10px] font-bold shrink-0">
                  K
                </div>
                <div id="chatWelcomeText" class="bg-[#F7F7F7] border border-[#EBEBEB] p-3.5 rounded-2xl max-w-md text-[#111111] font-medium leading-relaxed">
                  Hello! I am Alice Namubiru on desk today at KHotels Entebbe. We offer direct booking perks, 8-minute emergency airport transfers to EBB, dedicated pure vegetarian/Halal cuisine by Chef Emmanuel, and instant decision turnarounds in under 15 minutes. How can I assist you with your upcoming stay?
                </div>
              </div>
            </div>

            <!-- Input Bar -->
            <div class="p-4 border-t border-[#EBEBEB] bg-[#FAFAFA]">
              <div class="flex flex-wrap items-center gap-2 sm:gap-3 mb-2.5">
                <input type="text" id="guestNameInput" value="" placeholder="Your Name" autocomplete="name" class="bg-white border border-[#DDDDDD] rounded-lg px-3 py-2 text-xs text-[#111111] font-semibold flex-1 sm:flex-initial sm:w-40 focus:outline-none focus:border-[#111111] min-h-[40px]">
                <input type="text" id="guestContactInput" placeholder="WhatsApp / Phone / Email" autocomplete="tel" class="bg-white border border-[#DDDDDD] rounded-lg px-3 py-2 text-xs text-[#111111] font-medium flex-1 sm:flex-initial sm:w-52 focus:outline-none focus:border-[#111111] min-h-[40px]" title="Optional: We'll ping your WhatsApp or Email if you step away before manager approves">
                <span class="text-[11px] text-neutral-700 font-medium w-full sm:w-auto">We'll ping your WhatsApp/Email if you step away</span>
              </div>

              <!-- Airbnb DLS Bespoke Inquiries Fast-Track Pills (MICE & Safari Charters) -->
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-1.5 mb-2.5">
                <button type="button" onclick="fillFastTrackPrompt('conference')" class="px-3 py-2 rounded-xl text-xs font-semibold bg-white border border-[#DDDDDD] hover:border-[#111111] text-[#111111] transition flex items-center justify-between shadow-2xs cursor-pointer hover:bg-[#F7F7F7] min-h-[42px]">
                  <span class="flex items-center space-x-1.5 truncate">
                    <i class="fa-solid fa-building-columns text-[#FF385C] text-[11px]"></i>
                    <span class="truncate">Conference Block</span>
                  </span>
                  <span class="text-[10px] text-neutral-700 font-mono-tech ml-1">8+ Rms</span>
                </button>
                <button type="button" onclick="fillFastTrackPrompt('charter')" class="px-3 py-2 rounded-xl text-xs font-semibold bg-white border border-[#DDDDDD] hover:border-[#111111] text-[#111111] transition flex items-center justify-between shadow-2xs cursor-pointer hover:bg-[#F7F7F7] min-h-[42px]">
                  <span class="flex items-center space-x-1.5 truncate">
                    <i class="fa-solid fa-helicopter text-indigo-600 text-[11px]"></i>
                    <span class="truncate">VIP Safari Charter</span>
                  </span>
                  <span class="text-[10px] text-neutral-700 font-mono-tech ml-1">Heli</span>
                </button>
                <button type="button" onclick="fillFastTrackPrompt('anniversary')" class="px-3 py-2 rounded-xl text-xs font-semibold bg-white border border-[#DDDDDD] hover:border-[#111111] text-[#111111] transition flex items-center justify-between shadow-2xs cursor-pointer hover:bg-[#F7F7F7] min-h-[42px]">
                  <span class="flex items-center space-x-1.5 truncate">
                    <i class="fa-solid fa-champagne-glasses text-amber-600 text-[11px]"></i>
                    <span class="truncate">Anniversary Suite</span>
                  </span>
                  <span class="text-[10px] text-neutral-700 font-mono-tech ml-1">Lake</span>
                </button>
              </div>

              <form onsubmit="sendChatMessage(event)" class="flex items-center space-x-2">
                <input type="text" id="chatInput" placeholder="e.g. Can I get a 10% discount for 4 nights in the Classic Lake Suite?" class="flex-1 bg-white border border-[#DDDDDD] rounded-xl px-4 py-3 text-xs text-[#111111] focus:outline-none focus:border-[#111111] transition font-medium min-h-[44px]">
                <button type="submit" id="sendBtn" class="dls-btn-rausch px-6 py-3 text-xs shadow-xs flex items-center space-x-1.5 cursor-pointer min-h-[44px]">
                  <span>Send</span>
                  <i class="fa-solid fa-paper-plane text-[10px]"></i>
                </button>
              </form>

              <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1 text-[10px] text-neutral-700 font-medium mt-2 px-1">
                <span>Try: "What are your conference rates?" &bull; "Do you have airport shuttle?" &bull; "Can I get a discount?"</span>
                <span id="latencyBadge" class="font-mono-tech text-[10px] font-bold text-emerald-900">Concierge Ready</span>
              </div>
            </div>

          </div>
        </div>

      </div>

    </div>
  </section>

  <!-- ========================================================================= -->
  <!-- SECTION 5: DIRECT BOOKING RATE MATCH & 1-TAP PRICE GUARANTEE POLL         -->
  <!-- ========================================================================= -->
  <section id="rateGuarantee" class="max-w-6xl mx-auto px-4 sm:px-6 py-10">
    <div class="dls-card p-6 sm:p-8 bg-white border border-amber-300/80 rounded-3xl shadow-sm space-y-4">
      <div class="flex items-center space-x-3">
        <div class="w-10 h-10 rounded-2xl bg-amber-100 text-amber-950 border border-amber-300 flex items-center justify-center text-base shrink-0">
          <i class="fa-solid fa-hand-holding-heart"></i>
        </div>
        <div>
          <h3 class="text-base font-extrabold text-[#111111]">Not Ready to Complete Your Booking Yet?</h3>
          <p class="text-xs text-neutral-700 font-medium">Tap once (1 second) — our concierge unlocks policy-approved rate matches, airport perks, and flexible dates immediately:</p>
        </div>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs pt-1">
        <button type="button" onclick="sendLandingOneTapPoll('found_cheaper_ota')" class="p-3.5 rounded-2xl bg-[#F8F9FA] border border-[#E5E7EB] hover:border-[#FF385C] text-left font-bold text-[#111111] transition flex items-center space-x-3 cursor-pointer shadow-2xs min-h-[48px]">
          <i class="fa-solid fa-arrow-trend-down text-[#FF385C] text-sm shrink-0"></i>
          <span>Saw lower rate on Booking.com</span>
        </button>
        <button type="button" onclick="sendLandingOneTapPoll('price_too_high')" class="p-3.5 rounded-2xl bg-[#F8F9FA] border border-[#E5E7EB] hover:border-[#FF385C] text-left font-bold text-[#111111] transition flex items-center space-x-3 cursor-pointer shadow-2xs min-h-[48px]">
          <i class="fa-solid fa-scale-balanced text-amber-700 text-sm shrink-0"></i>
          <span>Rate above my travel budget</span>
        </button>
        <button type="button" onclick="sendLandingOneTapPoll('payment_friction')" class="p-3.5 rounded-2xl bg-[#F8F9FA] border border-[#E5E7EB] hover:border-[#FF385C] text-left font-bold text-[#111111] transition flex items-center space-x-3 cursor-pointer shadow-2xs min-h-[48px]">
          <i class="fa-solid fa-mobile-screen-button text-emerald-700 text-sm shrink-0"></i>
          <span>Prefer MTN MoMo / Bank Wire</span>
        </button>
        <button type="button" onclick="sendLandingOneTapPoll('trip_postponed')" class="p-3.5 rounded-2xl bg-[#F8F9FA] border border-[#E5E7EB] hover:border-[#FF385C] text-left font-bold text-[#111111] transition flex items-center space-x-3 cursor-pointer shadow-2xs min-h-[48px]">
          <i class="fa-regular fa-calendar text-blue-700 text-sm shrink-0"></i>
          <span>Dates moved — remind me later</span>
        </button>
      </div>
      <div id="landingOneTapOfferBox" class="hidden p-4 rounded-2xl bg-emerald-100/90 border border-emerald-300 text-xs text-emerald-950 font-bold"></div>
    </div>
  </section>

  <!-- ========================================================================= -->
  <!-- FOOTER: GUEST RAILS & DEPARTMENTAL STAFF WORKSPACES                       -->
  <!-- ========================================================================= -->
  <footer class="border-t border-[#DCD6C8] bg-white py-10 text-xs text-neutral-700">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
      <div class="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 pb-6 border-b border-[#F0F0F0]">
        <div>
          <p id="footerHotelTitle" class="font-bold text-[#111111] text-sm">KHotels Entebbe • Plot 12, Circular Road, Entebbe, Uganda</p>
          <p id="footerHotelCopy" class="mt-0.5 text-neutral-700 font-medium">&copy; 2026 KHotels Entebbe. Boutique Lakefront Luxury &amp; Direct Concierge Reservations.</p>
        </div>
        <div class="flex flex-wrap items-center gap-2.5">
          <span class="text-[10px] font-bold uppercase tracking-wider text-neutral-700 mr-1">Guest Rails:</span>
          <a id="footerGuestLink" href="/hotel/__PROPERTY_SLUG__/guest?ref=latest" class="px-3.5 py-2 rounded-full bg-rose-50 text-[#FF385C] border border-rose-200 hover:bg-rose-100 font-bold flex items-center space-x-1.5 transition min-h-[40px]">
            <i class="fa-solid fa-mobile-screen"></i>
            <span>Guest Digital Key PWA</span>
          </a>
          <a id="footerWalkinLink" href="/hotel/__PROPERTY_SLUG__/walkin" class="px-3.5 py-2 rounded-full bg-emerald-50 text-emerald-900 border border-emerald-200 hover:bg-emerald-100 font-bold flex items-center space-x-1.5 transition min-h-[40px]">
            <i class="fa-solid fa-qrcode"></i>
            <span>Front Desk Walk-In QR</span>
          </a>
          <a href="/hotel" class="px-3.5 py-2 rounded-full bg-slate-100 text-[#111111] border border-slate-200 hover:bg-slate-200 font-bold flex items-center space-x-1.5 transition min-h-[40px]">
            <i class="fa-solid fa-hotel"></i>
            <span>All Hotels</span>
          </a>
        </div>
      </div>

      <!-- Dedicated Departmental Staff Workspaces Grid -->
      <div class="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 text-[11px]">
        <div class="flex items-center space-x-2">
          <span class="font-extrabold uppercase tracking-wider text-[#111111] text-[10px] flex items-center">
            <i class="fa-solid fa-id-badge text-[#FF385C] mr-1.5"></i>Staff Workspaces:
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <a id="footerOpsLink" href="/hotel/__PROPERTY_SLUG__/ops" class="hover:text-[#111111] font-semibold text-indigo-800 hover:underline flex items-center space-x-1">
            <i class="fa-solid fa-gauge text-indigo-600 text-[10px]"></i>
            <span>Operations Cockpit</span>
          </a>
          <span class="text-[#DDDDDD]">&bull;</span>
          <a id="footerKitchenLink" href="/hotel/__PROPERTY_SLUG__/ops#sec-service" class="hover:text-[#111111] font-semibold text-neutral-700 hover:underline flex items-center space-x-1">
            <i class="fa-solid fa-kitchen-set text-rose-500 text-[10px]"></i>
            <span>Kitchen SLA Queue (Chef Emmanuel)</span>
          </a>
          <span class="text-[#DDDDDD]">&bull;</span>
          <a id="footerRoomsLink" href="/hotel/__PROPERTY_SLUG__/ops#sec-rooms" class="hover:text-[#111111] font-semibold text-neutral-700 hover:underline flex items-center space-x-1">
            <i class="fa-solid fa-bed text-emerald-600 text-[10px]"></i>
            <span>Housekeeping Turnaround (Grace Nakato)</span>
          </a>
          <span class="text-[#DDDDDD]">&bull;</span>
          <a id="footerDriverLink" href="/hotel/__PROPERTY_SLUG__/ops#sec-service" class="hover:text-[#111111] font-semibold text-neutral-700 hover:underline flex items-center space-x-1">
            <i class="fa-solid fa-car-side text-sky-600 text-[10px]"></i>
            <span>Chauffeur Radar (Godfrey Mukasa)</span>
          </a>
          <span class="text-[#DDDDDD]">&bull;</span>
          <a id="footerApprovalsLink" href="/hotel/__PROPERTY_SLUG__/ops#sec-approvals" class="hover:text-[#111111] font-semibold text-neutral-700 hover:underline flex items-center space-x-1">
            <i class="fa-solid fa-shield-halved text-purple-600 text-[10px]"></i>
            <span>GM Approvals (Mr Kash)</span>
          </a>
        </div>
      </div>
    </div>
  </footer>

  <!-- ========================================================================= -->
  <!-- FLOATING STAY PREFERENCES INSPECTOR (Sage2 Real-Time Perception Drawer)   -->
  <!-- ========================================================================= -->
  <aside id="sage2FloatingContainer" aria-label="Stay Preferences Inspector" class="fixed bottom-5 right-4 sm:right-6 z-40 flex flex-col items-end pointer-events-none max-w-[calc(100vw-2rem)] sm:max-w-sm w-full">

    <!-- Expanded Floating Card -->
    <div id="sage2FloatingCard" class="pointer-events-auto w-full bg-white/50 backdrop-blur-2xl border border-white/65 ring-1 ring-black/5 rounded-2xl shadow-[0_18px_48px_rgba(17,17,17,0.16)] p-4 mb-2.5 transition-all duration-300 transform origin-bottom-right hidden">
      <!-- Card Header -->
      <div class="flex items-center justify-between pb-2.5 border-b border-black/10 mb-2.5">
        <div class="flex items-center space-x-2">
          <div class="w-6 h-6 rounded-lg bg-rose-500/15 text-[#FF385C] flex items-center justify-center text-xs font-bold shrink-0">
            <i class="fa-solid fa-bell-concierge"></i>
          </div>
          <div>
            <h4 class="text-xs font-extrabold text-[#111111] tracking-tight leading-none">Live Stay Preferences</h4>
            <span class="text-[9px] text-neutral-700 uppercase tracking-wider font-semibold">Real-Time Details</span>
          </div>
        </div>
        <div class="flex items-center space-x-1.5">
          <span id="sage2FloatingLatencyBadge" class="text-[9px] font-mono-tech font-bold text-emerald-950 bg-emerald-100/75 backdrop-blur-sm px-2 py-0.5 rounded-full border border-emerald-300/60 flex items-center">
            <i class="fa-solid fa-bolt mr-1 text-[8px]"></i>120ms
          </span>
          <button onclick="toggleSage2Drawer(false)" type="button" aria-label="Minimize Preferences Drawer" class="w-7 h-7 shrink-0 rounded-full hover:bg-black/10 active:bg-black/15 text-neutral-700 hover:text-[#111111] flex items-center justify-center transition cursor-pointer">
            <i class="fa-solid fa-xmark text-xs"></i>
          </button>
        </div>
      </div>

      <!-- Slots Content Grid -->
      <div id="sage2FloatingChips" class="space-y-1.5 max-h-56 sm:max-h-64 overflow-y-auto pr-1">
        <div class="text-center py-3 px-2 text-neutral-800">
          <i class="fa-solid fa-bell-concierge text-[#FF385C] text-base mb-1 block"></i>
          <p class="text-xs font-bold text-[#111111]">Ready to Tailor Your Stay</p>
          <p class="text-[11px] mt-0.5 leading-snug">Mention your dates, room tier, party size, or celebration in chat. Our concierge notes your details in real time.</p>
          <div class="flex flex-wrap gap-1 justify-center mt-2 pt-2 border-t border-dashed border-black/10">
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Occasion</span>
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Room Tier</span>
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Guests</span>
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Arrival</span>
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Airport Transfer</span>
            <span class="text-[9px] px-2 py-0.5 rounded bg-white/55 border border-white/60 text-neutral-800 font-mono-tech">Special Concession</span>
          </div>
        </div>
      </div>

      <!-- Authority / Governance Footer -->
      <div id="sage2FloatingAuthority" class="mt-3 pt-2 border-t border-black/10 text-[10px] text-neutral-800 flex items-center justify-between">
        <span class="flex items-center space-x-1 truncate max-w-[210px]">
          <i class="fa-solid fa-shield-halved text-emerald-600 shrink-0"></i>
          <span id="sage2PolicyLabel" class="truncate font-semibold">Direct Booking Privilege: Standard Policy</span>
        </span>
        <span id="sage2SlaBadge" class="font-mono-tech text-emerald-950 bg-emerald-100/75 backdrop-blur-sm px-2 py-0.5 rounded-full border border-emerald-300/60 shrink-0 flex items-center">
          <i class="fa-solid fa-check mr-1 text-emerald-700 text-[9px]"></i>Instant Confirmation
        </span>
      </div>
    </div>

    <!-- Collapsed Floating Pill Button -->
    <button id="sage2TogglePill" onclick="toggleSage2Drawer()" type="button" class="pointer-events-auto bg-[#111111]/75 backdrop-blur-xl hover:bg-[#111111]/90 text-white px-4 py-2.5 rounded-full shadow-xl flex items-center space-x-2 text-xs font-bold transition-all duration-200 active:scale-95 border border-white/25 group cursor-pointer min-h-[44px]">
      <i class="fa-solid fa-bell-concierge text-[#FF385C] text-xs"></i>
      <span class="tracking-tight">Stay Details</span>
      <span id="sage2SlotCountPill" class="bg-rose-500/25 text-rose-200 border border-rose-500/30 px-1.5 py-0.2 rounded-full text-[10px] font-mono-tech font-bold">0</span>
      <i id="sage2PillChevron" class="fa-solid fa-chevron-up text-[10px] text-neutral-400 group-hover:text-white transition-transform"></i>
    </button>
  </aside>

  <!-- ========================================================================= -->
  <!-- NATIVE MODAL 1: STAY FOLIO BAG & EXPRESS DEPOSIT DRAWER (closedby="any")  -->
  <!-- ========================================================================= -->
  <dialog id="folioBagModal" closedby="any" aria-labelledby="folioBagModalTitle" class="rounded-3xl p-0 w-full max-w-lg bg-transparent border-0 shadow-2xl m-auto">
    <div class="dls-card bg-white p-6 rounded-3xl border border-[#EBEBEB] space-y-4 text-[#111111]">
      <div class="flex items-center justify-between border-b border-[#EBEBEB] pb-3">
        <div class="flex items-center space-x-2.5">
          <div class="w-9 h-9 shrink-0 rounded-xl bg-[#111111] text-white flex items-center justify-center text-sm">
            <i class="fa-solid fa-receipt text-[#FF385C]"></i>
          </div>
          <div>
            <h3 id="folioBagModalTitle" class="text-base font-extrabold text-[#111111]">Your Saved Stay &amp; Price Summary</h3>
            <p class="text-[11px] text-neutral-700 font-medium">Guaranteed Direct Room Rate &bull; 30% Deposit to Hold Room</p>
          </div>
        </div>
        <button type="button" onclick="closeFolioBagModal()" aria-label="Close Saved Stay Modal" class="w-9 h-9 shrink-0 rounded-full bg-[#F6F3EC] hover:bg-[#EAE5DC] text-[#111111] flex items-center justify-center cursor-pointer">
          <i class="fa-solid fa-xmark text-sm"></i>
        </button>
      </div>

      <div id="folioBagModalContent" class="space-y-3 text-xs">
        <!-- Populated dynamically by renderFolioBagModal() -->
      </div>

      <div class="p-3.5 rounded-2xl bg-[#F8F9FA] border border-[#E5E7EB] space-y-2 text-[11px]">
        <div class="font-bold text-[#111111] flex items-center justify-between">
          <span>Supported Instant Payment Methods:</span>
          <span class="font-mono-tech text-emerald-800">SSL &bull; Instant Hold</span>
        </div>
        <div class="grid grid-cols-3 gap-2 text-center font-mono-tech font-bold text-[10px]">
          <div class="p-2 rounded-xl bg-white border border-[#E5E7EB]">
            <i class="fa-solid fa-mobile-screen-button text-amber-600 mr-1"></i>MTN / Airtel
          </div>
          <div class="p-2 rounded-xl bg-white border border-[#E5E7EB]">
            <i class="fa-regular fa-credit-card text-[#FF385C] mr-1"></i>Visa / Amex
          </div>
          <div class="p-2 rounded-xl bg-white border border-[#E5E7EB]">
            <i class="fa-solid fa-building-columns text-indigo-600 mr-1"></i>Bank Wire
          </div>
        </div>
      </div>

      <div class="flex flex-col sm:flex-row items-center gap-2 pt-1">
        <button type="button" onclick="proceedToDirectDepositCheckout()" class="dls-btn-rausch w-full py-3.5 px-5 text-xs font-mono-tech uppercase tracking-wider flex items-center justify-center space-x-2 cursor-pointer min-h-[46px]">
          <i class="fa-solid fa-lock text-xs"></i>
          <span>Proceed to 30% Deposit Checkout</span>
        </button>
        <button type="button" onclick="closeFolioBagModal(); inquireActiveEdition();" class="w-full sm:w-auto px-4 py-3.5 rounded-xl border border-[#111111] text-xs font-bold text-[#111111] hover:bg-[#F6F3EC] whitespace-nowrap cursor-pointer min-h-[46px]">
          Ask Concierge First
        </button>
      </div>
    </div>
  </dialog>

  <!-- ========================================================================= -->
  <!-- NATIVE MODAL 2: MOBILE DIGITAL KEY & WALK-IN QR HANDOFF (closedby="any")  -->
  <!-- ========================================================================= -->
  <dialog id="qrPassModal" closedby="any" aria-labelledby="qrPassModalTitle" class="rounded-3xl p-0 w-full max-w-md bg-transparent border-0 shadow-2xl m-auto">
    <div class="dls-card bg-white p-6 rounded-3xl border border-[#EBEBEB] space-y-4 text-center text-[#111111]">
      <div class="flex items-center justify-between border-b border-[#EBEBEB] pb-3 text-left">
        <div>
          <h3 id="qrPassModalTitle" class="text-base font-extrabold text-[#111111]">Mobile Companion &amp; Walk-In QR</h3>
          <p class="text-[11px] text-neutral-700 font-medium">Scan to carry your Booking Pass &amp; Digital Key on your phone</p>
        </div>
        <button type="button" onclick="closeQrPassModal()" aria-label="Close QR Modal" class="w-9 h-9 shrink-0 rounded-full bg-[#F6F3EC] hover:bg-[#EAE5DC] text-[#111111] flex items-center justify-center cursor-pointer">
          <i class="fa-solid fa-xmark text-sm"></i>
        </button>
      </div>
      <div class="py-3 flex flex-col items-center justify-center">
        <div class="p-3 rounded-2xl bg-[#F6F3EC] border border-[#E0DCD3] inline-block">
          <img id="qrPassImage" src="/api/qr.svg?size=160&amp;data=https%3A%2F%2Fkhotels.ug%2Fhotel%2Fguest" alt="Mobile Guest Companion QR Code" class="w-36 h-36 rounded-lg">
        </div>
        <p class="text-xs font-mono-tech font-bold text-[#111111] mt-3">EXPRESS DIGITAL KEY &amp; PRE-ARRIVAL PASS</p>
        <p class="text-[11px] text-neutral-700 mt-1 max-w-xs">Opens your personalized pre-arrival check-in, flight radar chauffeur tracker, and room key companion.</p>
      </div>
      <div class="grid grid-cols-2 gap-2">
        <a id="qrModalGuestLink" href="/hotel/__PROPERTY_SLUG__/guest?ref=latest" class="py-2.5 px-3 rounded-xl bg-[#111111] text-white text-xs font-bold flex items-center justify-center space-x-1.5 min-h-[42px]">
          <i class="fa-solid fa-mobile-screen text-[#FF385C]"></i>
          <span>Open Guest PWA</span>
        </a>
        <a id="qrModalWalkinLink" href="/hotel/__PROPERTY_SLUG__/walkin" class="py-2.5 px-3 rounded-xl border border-[#111111] text-[#111111] text-xs font-bold flex items-center justify-center space-x-1.5 min-h-[42px]">
          <i class="fa-solid fa-qrcode text-emerald-700"></i>
          <span>Walk-In Desk QR</span>
        </a>
      </div>
    </div>
  </dialog>

  <!-- ========================================================================= -->
  <!-- NATIVE MODAL 3: PASSWORDLESS FIND MY BOOKING & RESUME (closedby="any")   -->
  <!-- ========================================================================= -->
  <dialog id="landingFindStayDialog" closedby="any" aria-labelledby="landingFindStayTitle" class="rounded-3xl p-0 w-[calc(100vw-2rem)] sm:w-full max-w-lg bg-transparent border-0 shadow-2xl m-auto">
    <div class="dls-card bg-white p-6 rounded-3xl border border-[#EBEBEB] space-y-4 text-[#111111]">
      <div class="flex items-center justify-between border-b border-[#EBEBEB] pb-3">
        <div class="flex items-center space-x-2.5">
          <div class="w-9 h-9 rounded-full bg-rose-50 text-[#FF385C] flex items-center justify-center text-sm shrink-0">
            <i class="fa-solid fa-key"></i>
          </div>
          <div>
            <h3 id="landingFindStayTitle" class="text-base font-extrabold text-[#111111]">Find &amp; Resume My Booking</h3>
            <p class="text-[11px] text-neutral-700 font-medium">No password required &bull; Continue deposit, check-in, or room companion</p>
          </div>
        </div>
        <button type="button" onclick="closeLandingFindStayModal()" aria-label="Close Find Booking Modal" class="w-9 h-9 shrink-0 rounded-full bg-[#F6F3EC] hover:bg-[#EAE5DC] text-[#111111] flex items-center justify-center cursor-pointer">
          <i class="fa-solid fa-xmark text-sm"></i>
        </button>
      </div>

      <div id="landingRecentStayShortcut" class="hidden p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 flex items-center justify-between gap-3">
        <div class="min-w-0">
          <div class="text-[10px] font-bold uppercase tracking-wider text-emerald-800">Saved on this device</div>
          <div id="landingRecentStayLabel" class="text-xs font-extrabold text-emerald-950 truncate"></div>
        </div>
        <a id="landingRecentStayLink" href="#" class="px-3.5 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold shrink-0 whitespace-nowrap">
          Resume Stay &rarr;
        </a>
      </div>

      <form onsubmit="event.preventDefault(); submitLandingStayLookup();" class="space-y-3 text-xs">
        <div>
          <label for="landingLookupQueryInput" class="block text-[10px] font-bold uppercase tracking-wider text-neutral-600 mb-1">Booking Reference, Email, or Phone</label>
          <input type="text" id="landingLookupQueryInput" placeholder="e.g. DIRECT-STE-6969, name@email.com, or +25677..." class="w-full bg-[#FAFAFA] border border-[#DDDDDD] rounded-xl px-3.5 py-2.5 font-semibold text-[#111111] focus:outline-none focus:border-[#111111]" required>
        </div>
        <div>
          <label for="landingLookupLastNameInput" class="block text-[10px] font-bold uppercase tracking-wider text-neutral-600 mb-1">Guest Last Name (Required for email/phone lookup)</label>
          <input type="text" id="landingLookupLastNameInput" placeholder="Surname on reservation" class="w-full bg-[#FAFAFA] border border-[#DDDDDD] rounded-xl px-3.5 py-2.5 font-semibold text-[#111111] focus:outline-none focus:border-[#111111]">
        </div>
        <button type="submit" id="landingLookupSubmitBtn" class="w-full py-3 rounded-xl bg-[#222222] hover:bg-black text-white text-xs font-bold flex items-center justify-center space-x-2 transition cursor-pointer min-h-[44px]">
          <i class="fa-solid fa-magnifying-glass text-[#FF385C]"></i>
          <span>Locate My Reservation</span>
        </button>
      </form>

      <div id="landingLookupResults" class="space-y-2.5 max-h-64 overflow-y-auto"></div>
    </div>
  </dialog>
"""

_LANDING_HTML_PART3 = """
  <script>
    const PROP_ID = "__PROPERTY_ID__";
    window._activePropertyMomoCode = "__MOMO_CODE__";
    window._activePropertyAirtelCode = "__AIRTEL_CODE__";

    function escapeHtml(str) {
      if (str == null) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
    }

    function loadAbandonedInsights() {
      if (typeof loadAbandonedIntelligence === 'function') {
        return loadAbandonedIntelligence();
      }
      return null;
    }

    let ACTIVE_HOTEL_MONOGRAM = "K";
    let ACTIVE_HOTEL_NAME = "KHotels Entebbe";
    let ACTIVE_HOTEL_SLUG = "__PROPERTY_SLUG__";
    let ACTIVE_HOTEL_TIMEZONE = "Africa/Kampala";
    let ACTIVE_WHATSAPP_NUMBER = "+256 772 000 000";
    let ACTIVE_DEPOSIT_PCT = 30.0;
    let ACTIVE_USD_TO_UGX = 3750.0;
    const CHAT_HISTORY = [];

    let sage2DrawerOpen = false;
    let currentExtractedSlots = {};

    // =========================================================================
    // ORIKA-INSPIRED 08 HOSPITALITY EDITIONS STATE & CATALOGUE
    // =========================================================================
    let atelierMode = 'ring'; // 'ring' | 'grid' | 'folio'
    let atelierFilter = 'all'; // 'all' | 'suite' | 'package'
    let activeEditionIdx = 2; // Default center spotlight: 03. Classic Lake Suite
    let activeHotspotIdx = 0;
    let ringOpenHotspotIdx = null;
    let splitHotspotOpen = false;
    let activePhotoIdx = 0;
    let autoOrbitEnabled = !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    let autoOrbitTimer = null;
    let folioBagItems = [];
    let activeFolioAddons = { dining: false, fasttrack: false };
    let SAFARI_CIRCUITS = [
      {
        id: 'ug-bwindi-gorilla-classic-5d',
        name: 'Bwindi Gorilla Trek Classic',
        tier: 'mid_range',
        duration_days: 5,
        parks: ['Bwindi Impenetrable National Park', 'Lake Mburo National Park'],
        price_per_person_usd: 5600,
        lodges: [
          { id: 'mihingo-lodge', name: 'Mihingo Lodge', park: 'Lake Mburo National Park', nights: 1, tier: 'luxury' },
          { id: 'bwindi-lodge', name: 'Bwindi Gorilla Safari Lodge', park: 'Bwindi Impenetrable National Park', nights: 3, tier: 'mid_range' }
        ],
        includes: ['accommodation', 'all_meals', '4x4_vehicle_and_guide', 'gorilla_trekking_permit_1x', 'park_fees', 'airport_transfers']
      }
    ];
    let selectedSafariPackageId = 'ug-bwindi-gorilla-classic-5d';
    let selectedSafariStagingMode = '1_pre';
    let lastCalculatedFolio = {
      subtotalUsd: 400,
      depositUsd: 120,
      nights: 2,
      adults: 2,
      seasonName: 'Direct Seasonal Rate'
    };

    const ATELIER_EDITIONS = [
      {
        idx: 0,
        number: '01',
        kind: 'suite',
        roomId: 'room_khotels_dlx',
        code: 'STD',
        name: 'Classic Room / Standard Room',
        shortTitle: 'CLASSIC ROOM',
        editorialTitle: '*01. Classic Standard Room',
        categoryLabel: 'SIGNATURE SUITE',
        viewType: 'Garden / Courtyard View',
        sizeM2: 28,
        beds: '1 Queen Bed or 2 Twin Beds',
        priceSingle: 180,
        priceDouble: 180,
        allotmentText: '16 Direct AI Allotment Locked',
        description: 'Comfortable and quiet sanctuary with plush bedding, refrigerated mini bar, daily mineral water, coffee maker set, private washrooms, and electronic safe. Separate twin bed setup available.',
        images: [
          { url: 'https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp', caption: 'Classic Standard Room' },
          { url: 'https://khotels.ug/images/all-images/room-image.webp', caption: 'Twin Bed Arrangement' },
          { url: 'https://khotels.ug/images/all-images/room4.webp', caption: 'En-suite Walk-in Shower' }
        ],
        components: [
          { num: '01', title: 'CLASSIC COURTYARD SUITE (28M²)', priceLabel: '$180 / NT', detail: 'Queen or Twin Bedding + Safe' },
          { num: '02', title: 'EBB AIRPORT CHAUFFEUR PICKUP', priceLabel: 'COMP $0', detail: 'Godfrey Mukasa 8-Min Transfer' },
          { num: '03', title: '15M FOOT MASSAGE & STEAM DETOX', priceLabel: 'COMP $0', detail: 'Universal Wellness Privilege' }
        ],
        hotspots: [
          { x: 36, y: 58, label: 'ORTHOPEDIC QUEEN OR TWIN BEDDING — $180/NT' },
          { x: 68, y: 46, label: 'REFRIGERATED MINI BAR & ARTISAN COFFEE SET — INCLUDED' },
          { x: 52, y: 78, label: 'COMPLIMENTARY EBB CHAUFFEUR PICKUP — DIRECT PERK' }
        ]
      },
      {
        idx: 1,
        number: '02',
        kind: 'suite',
        roomId: 'room_khotels_ste',
        code: 'STE',
        name: 'Classic Suite',
        shortTitle: 'CLASSIC SUITE',
        editorialTitle: '*02. Classic City Suite',
        categoryLabel: 'LOUNGE SUITE',
        viewType: 'City View • Lounge Entry',
        sizeM2: 38,
        beds: '1 King Bed',
        priceSingle: 180,
        priceDouble: 190,
        allotmentText: 'Direct Suite Allotment Active',
        description: 'Spacious 38m² suite featuring a dedicated mini lounge room entry, urban Entebbe panorama, mini bar, coffee maker set, daily mineral water, private washrooms, and personal safe.',
        images: [
          { url: 'https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp', caption: 'Classic Suite King Bedroom' },
          { url: 'https://khotels.ug/images/all-images/room4.webp', caption: 'Private Mini Lounge Entry & City View' },
          { url: 'https://khotels.ug/images/all-images/steam.webp', caption: 'Complimentary Steam & Foot Ritual' }
        ],
        components: [
          { num: '01', title: 'CLASSIC KING SUITE + MINI LOUNGE', priceLabel: '$180–$190', detail: '38m² Executive Footprint' },
          { num: '02', title: 'EBB AIRPORT CHAUFFEUR TRANSFER', priceLabel: 'COMP $0', detail: 'Flight Radar Tracked Pickup' },
          { num: '03', title: '24/7 GYM, STEAM & FOOT MASSAGE', priceLabel: 'COMP $0', detail: 'All-Access Wellness Pass' }
        ],
        hotspots: [
          { x: 44, y: 52, label: 'KING BED + PRIVATE MINI LOUNGE ENTRY — 38 M²' },
          { x: 72, y: 38, label: 'CITY HORIZON PANORAMA & EBB CHAUFFEUR PICKUP — INCLUDED' },
          { x: 32, y: 72, label: '24/7 GYM, HERBAL STEAM & 15M FOOT MASSAGE — COMP $0' }
        ]
      },
      {
        idx: 2,
        number: '03',
        kind: 'suite',
        roomId: 'room_khotels_lake_ste',
        code: 'CLS-LK',
        name: 'Classic Lake Suite',
        shortTitle: 'CLASSIC LAKE SUITE',
        editorialTitle: '*03. Classic Lake Suite',
        categoryLabel: 'FLAGSHIP LAKE VIEW',
        viewType: 'Direct Lake Victoria View',
        sizeM2: 42,
        beds: '1 King Bed',
        priceSingle: 190,
        priceDouble: 200,
        allotmentText: 'Flagship Lake Suite Available',
        description: 'Direct Lake Victoria view suite featuring a private mini lounge room entry, plush bath robes & slippers, in-room iron & board, daily mineral water, coffee maker set, and electronic safe.',
        images: [
          { url: 'https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp', caption: 'Classic Lake Suite Panorama' },
          { url: 'https://khotels.ug/images/all-images/lakeview-image.webp', caption: 'Lake Victoria Horizon & Sundeck' },
          { url: 'https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=1200&q=80', caption: 'Complimentary EBB Airport Chauffeur Pickup' }
        ],
        components: [
          { num: '01', title: 'CLASSIC LAKE VICTORIA SUITE (42M²)', priceLabel: '$190–$200', detail: 'Direct Lake View + Lounge Entry' },
          { num: '02', title: 'PLUSH ROBES, SLIPPERS & PRESSING', priceLabel: 'INCLUDED', detail: 'Grace Nakato VIP Suite Setup' },
          { num: '03', title: 'EBB CHAUFFEUR + 15M FOOT MASSAGE', priceLabel: 'COMP $0', detail: 'Direct Booking Signature Perk' }
        ],
        hotspots: [
          { x: 58, y: 40, label: 'DIRECT LAKE VICTORIA HORIZON GLASS — 42 M²' },
          { x: 34, y: 62, label: 'MINI LOUNGE ENTRY + PLUSH ROBES & SLIPPERS' },
          { x: 64, y: 74, label: 'FREE EBB AIRPORT CHAUFFEUR + 15M FOOT MASSAGE' }
        ]
      },
      {
        idx: 3,
        number: '04',
        kind: 'suite',
        roomId: 'room_khotels_jr_lake',
        code: 'JNR-LK',
        name: 'Junior Lake Suite',
        shortTitle: 'JUNIOR LAKE SUITE',
        editorialTitle: '*04. Junior Lake Suite',
        categoryLabel: 'PENTHOUSE TIER',
        viewType: 'Elevated Lake Victoria View',
        sizeM2: 48,
        beds: '1 King Bed + Chaise Longue',
        priceSingle: 200,
        priceDouble: 205,
        allotmentText: 'Top-Floor Lake Panorama',
        description: 'Elevated 48m² luxury suite featuring panoramic Lake Victoria views, chaise longue reading alcove, mini lounge entry, bath robes, iron board, mini bar, coffee set, and personal safe.',
        images: [
          { url: 'https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp', caption: 'Junior Lake Suite & Chaise Longue' },
          { url: 'https://khotels.ug/images/all-images/lakeview-image.webp', caption: 'Elevated Lounge & Executive Desk' },
          { url: 'https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80', caption: 'Panoramic Lake Victoria Sundeck' }
        ],
        components: [
          { num: '01', title: 'JUNIOR LAKE SUITE + CHAISE (48M²)', priceLabel: '$200–$205', detail: 'Top-Floor Lake Victoria View' },
          { num: '02', title: 'PRIORITY AIRPORT CHAUFFEUR RADAR', priceLabel: 'COMP $0', detail: 'VIP Meet & Greet at EBB' },
          { num: '03', title: 'EUCALYPTUS STEAM & FOOT RITUAL', priceLabel: 'COMP $0', detail: 'Complimentary Arrival Detox' }
        ],
        hotspots: [
          { x: 46, y: 44, label: 'ELEVATED LAKE VICTORIA PANORAMA — 48 M²' },
          { x: 26, y: 68, label: 'DESIGNER CHAISE LONGUE & MINI LOUNGE ENTRY' },
          { x: 74, y: 64, label: 'PLUSH ROBES, SAFE & ARTISAN TEA/COFFEE BAR' }
        ]
      },
      {
        idx: 4,
        number: '05',
        kind: 'package',
        roomId: 'room_khotels_dlx',
        code: 'MICE-08',
        name: 'Victoria Corporate Conference Package',
        shortTitle: 'CONFERENCE & MICE',
        editorialTitle: '*05. Corporate Conference Block',
        categoryLabel: 'MICE & GROUP BLOCK',
        viewType: 'Victoria Hall + Executive Rooms',
        sizeM2: 140,
        beds: '8+ Classic Rooms + Boardroom',
        priceSingle: 210,
        priceDouble: 225,
        allotmentText: 'GM Fast-Track Group Block',
        description: 'Turnkey diplomatic and corporate retreat package combining Classic Room accommodations, Victoria Conference Hall AV setup, Chef Emmanuel executive catering, and group airport shuttle logistics.',
        images: [
          { url: 'https://khotels.ug/images/all-images/conference-hall-841.webp', caption: 'Victoria Executive Boardroom & AV Setup' },
          { url: 'https://khotels.ug/images/all-images/dinning.webp', caption: 'Chef Emmanuel Executive Delegate Catering' },
          { url: 'https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp', caption: 'Delegate Classic Room Block' }
        ],
        components: [
          { num: '01', title: 'DELEGATE SUITE + VICTORIA HALL AV', priceLabel: '$210 / DEL', detail: 'High-Speed Fiber & Projector' },
          { num: '02', title: 'CHEF EMMANUEL BANQUET CATERING', priceLabel: 'INCLUDED', detail: 'AM/PM Tea + Halal/Veg Buffet' },
          { num: '03', title: 'GROUP EBB SHUTTLE COORDINATION', priceLabel: 'COMP $0', detail: 'Dedicated Fleet Dispatch' }
        ],
        hotspots: [
          { x: 52, y: 46, label: 'VICTORIA CONFERENCE HALL + FIBER AV — INCLUDED' },
          { x: 32, y: 66, label: 'CHEF EMMANUEL EXECUTIVE DELEGATE DINING' },
          { x: 72, y: 62, label: '15-MINUTE GM GROUP CONCESSION TURNAROUND' }
        ]
      },
      {
        idx: 5,
        number: '06',
        kind: 'package',
        roomId: 'room_khotels_lake_ste',
        code: 'ROM-LK',
        name: 'Lakefront Anniversary & Romance Package',
        shortTitle: 'ANNIVERSARY PACKAGE',
        editorialTitle: '*06. Lakefront Romance Package',
        categoryLabel: 'CELEBRATION CURATION',
        viewType: 'Lake Sunset Terrace & Suite',
        sizeM2: 42,
        beds: '1 King Lake View Bed',
        priceSingle: 235,
        priceDouble: 245,
        allotmentText: 'Curated by Grace & Chef Emmanuel',
        description: 'Bespoke celebration stay in the Classic Lake Suite with botanical floral turndown by Grace Nakato, private candlelit lakeside dinner by Chef Emmanuel, couples wellness ritual, and late checkout.',
        images: [
          { url: 'https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80', caption: 'Lakeside Sunset Infinity Deck' },
          { url: 'https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp', caption: 'Classic Lake Suite Turndown' },
          { url: 'https://khotels.ug/images/all-images/dinning.webp', caption: 'Private Candlelit Lakeside Tasting Table' }
        ],
        components: [
          { num: '01', title: 'CLASSIC LAKE SUITE + FLORAL SETUP', priceLabel: '$200', detail: 'Grace Nakato Signature Turndown' },
          { num: '02', title: 'CANDLELIT LAKESIDE TASTING MENU', priceLabel: '$45', detail: 'Chef Emmanuel 3-Course Dinner' },
          { num: '03', title: 'COUPLES STEAM & 2PM LATE CHECKOUT', priceLabel: 'COMP $0', detail: 'Direct Celebration Privilege' }
        ],
        hotspots: [
          { x: 48, y: 50, label: 'PRIVATE LAKESIDE SUNDECK & CANDLELIT TABLE' },
          { x: 28, y: 68, label: 'BOTANICAL ROSE TURNDOWN & SPARKLING TOAST' },
          { x: 72, y: 42, label: 'GUARANTEED 2:00 PM LATE CHECKOUT HOLD' }
        ]
      },
      {
        idx: 6,
        number: '07',
        kind: 'package',
        roomId: 'room_khotels_jr_lake',
        code: 'HEL-SAF',
        name: 'VIP Fly-In Safari Staging Package',
        shortTitle: 'SAFARI & CHARTER',
        editorialTitle: '*07. VIP Safari Staging Package',
        categoryLabel: 'AVIATION & SAFARI GATEWAY',
        viewType: 'Junior Lake Suite + EBB Apron Transfer',
        sizeM2: 48,
        beds: '1 King Bed + Gear Lockup',
        priceSingle: 260,
        priceDouble: 280,
        allotmentText: 'Linked to Durable Safari State Machine',
        description: 'Pre- and post-safari luxury staging at Entebbe: Junior Lake Suite accommodation, secure safari luggage vault, early 05:00 AM hot breakfast box, and direct tarmac transfer to Kajjansi/EBB domestic charters.',
        images: [
          { url: 'https://images.unsplash.com/photo-1516426122078-c23e76319801?auto=format&fit=crop&w=1200&q=80', caption: 'East African Fly-In Safari Staging' },
          { url: 'https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp', caption: 'Junior Lake Suite Pre-Departure Sanctuary' },
          { url: 'https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=1200&q=80', caption: 'Direct EBB / Kajjansi Apron Chauffeur Transfer' }
        ],
        components: [
          { num: '01', title: 'JUNIOR LAKE SUITE + GEAR VAULT', priceLabel: '$205', detail: 'Store City Luggage During Safari' },
          { num: '02', title: '05:00 AM SAFARI BREAKFAST & COFFEE', priceLabel: '$35', detail: 'Prepared by Chef Emmanuel' },
          { num: '03', title: 'EBB / KAJJANSI CHARTER APRON TRANSFER', priceLabel: '$40', detail: 'Godfrey Mukasa 4x4 Dispatch' }
        ],
        hotspots: [
          { x: 42, y: 54, label: 'DIRECT KAJJANSI & EBB DOMESTIC CHARTER LINK' },
          { x: 68, y: 38, label: 'COMPLIMENTARY SAFARI LUGGAGE VAULT STORAGE' },
          { x: 54, y: 76, label: '05:00 AM EARLY DEPARTURE BUSH BREAKFAST BOX' }
        ]
      },
      {
        idx: 7,
        number: '08',
        kind: 'package',
        roomId: 'room_khotels_ste',
        code: 'WEL-CUL',
        name: 'Culinary & Eucalyptus Wellness Package',
        shortTitle: 'WELLNESS & DINING',
        editorialTitle: '*08. Wellness & Culinary Retreat',
        categoryLabel: 'HOLISTIC SANCTUARY',
        viewType: 'Classic Suite + Spa & Kitchen Table',
        sizeM2: 38,
        beds: '1 King Bed',
        priceSingle: 220,
        priceDouble: 235,
        allotmentText: 'Pure Veg / Halal / Fresh Lake Catch',
        description: 'Restorative jet-lag recovery stay featuring Classic Suite accommodation, extended eucalyptus herbal steam session, 30-minute reflexology foot ritual, and Chef Emmanuel bespoke Pure Vegetarian, Halal, or Lake Victoria Nile Perch tasting table.',
        images: [
          { url: 'https://khotels.ug/images/all-images/dinning.webp', caption: 'Chef Emmanuel Signature Culinary Table' },
          { url: 'https://khotels.ug/images/all-images/steam.webp', caption: 'Eucalyptus Steam & Foot Reflexology' },
          { url: 'https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp', caption: 'Restorative Classic Suite Sanctuary' }
        ],
        components: [
          { num: '01', title: 'CLASSIC SUITE JET-LAG SANCTUARY', priceLabel: '$190', detail: 'Blackout Drapes & Quiet Wing' },
          { num: '02', title: 'CHEF EMMANUEL TASTING DINNER', priceLabel: '$45', detail: 'Dedicated Pure Veg / Halal / Perch' },
          { num: '03', title: 'EUCALYPTUS STEAM & FOOT RITUAL', priceLabel: 'COMP $0', detail: 'Full Wellness Pavilion Access' }
        ],
        hotspots: [
          { x: 50, y: 56, label: 'CHEF EMMANUEL PURE VEG / HALAL / NILE PERCH TABLE' },
          { x: 30, y: 40, label: 'EUCALYPTUS HERBAL STEAM DETOX PAVILION' },
          { x: 70, y: 72, label: 'EXTENDED RECOVERY FOOT REFLEXOLOGY RITUAL' }
        ]
      }
    ];

    function edCategory(e) {
      return e.carouselCategory || (e.kind === 'suite' ? 'suite' : 'curated');
    }

    function getFilteredEditions() {
      if (!atelierFilter || atelierFilter === 'all') return ATELIER_EDITIONS;
      const list = ATELIER_EDITIONS.filter(e => edCategory(e) === atelierFilter);
      return list.length > 0 ? list : ATELIER_EDITIONS;
    }

    // =========================================================================
    // SPATIAL STAGE RENDERERS (RING / GRID / FOLIO SPLIT)
    // =========================================================================
    function renderRingCards() {
      const mount = document.getElementById('ringCardsMount');
      if (!mount) return;
      const list = getFilteredEditions();
      const total = list.length;
      if (total === 0) return;

      // Ensure activeEditionIdx is in filtered list
      let posInList = list.findIndex(e => e.idx === activeEditionIdx);
      if (posInList === -1) {
        posInList = 0;
        activeEditionIdx = list[0].idx;
      }

      const cardsHtml = list.map((ed, i) => {
        // Compute shortest circular offset from active card
        let diff = i - posInList;
        if (diff > total / 2) diff -= total;
        if (diff < -total / 2) diff += total;

        const absDiff = Math.abs(diff);
        const isCenter = diff === 0;
        const translateX = diff * 185;
        const translateZ = -absDiff * 115;
        const rotateY = diff * -11;
        const scale = isCenter ? 1.04 : Math.max(0.72, 0.92 - absDiff * 0.08);
        const opacity = absDiff > 3 ? 0 : (isCenter ? 1 : Math.max(0.35, 0.88 - absDiff * 0.18));
        const zIndex = 30 - absDiff * 5;
        const filterCss = isCenter ? 'none' : `brightness(${Math.max(0.7, 0.94 - absDiff * 0.08)})`;
        const primaryImg = (ed.images && ed.images[0] && ed.images[0].url) || 'https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp';
        const spots = ed.hotspots || [];
        const comps = ed.components || [];
        const centerHotspotsHtml = isCenter ? spots.map((sp, sIdx) => {
          const isPinOpen = ringOpenHotspotIdx === sIdx;
          return `
          <button
            type="button"
            onclick="event.stopPropagation(); toggleRingHotspot(${sIdx});"
            aria-expanded="${isPinOpen ? 'true' : 'false'}"
            title="Click to inspect feature 0${sIdx + 1}: ${escapeHtml(sp.label)}"
            aria-label="Inspect Feature 0${sIdx + 1}: ${escapeHtml(sp.label)}"
            style="left: ${sp.x}%; top: ${sp.y}%;"
            class="hotspot-node ${isPinOpen ? '' : 'hotspot-node-pulse'} absolute z-20 text-[10px] font-mono-tech font-extrabold">
            <span>0${sIdx + 1}</span>
          </button>
        `;
        }).join('') : '';

        let centerPopoverHtml = '';
        if (isCenter && ringOpenHotspotIdx !== null && spots[ringOpenHotspotIdx]) {
          const rSpot = spots[ringOpenHotspotIdx];
          const rComp = comps[ringOpenHotspotIdx] || comps[0] || {
            num: `0${ringOpenHotspotIdx + 1}`,
            title: rSpot.label,
            priceLabel: 'INCLUDED',
            detail: ed.viewType
          };
          const nextRIdx = spots.length > 0 ? (ringOpenHotspotIdx + 1) % spots.length : 0;
          const openAbove = rSpot.y > 54;
          const posStyle = openAbove
            ? `bottom: calc(${100 - rSpot.y}% + 18px); top: auto; transform-origin: bottom ${rSpot.x}%;`
            : `top: calc(${rSpot.y}% + 18px); bottom: auto; transform-origin: top ${rSpot.x}%;`;
          centerPopoverHtml = `
            <div
              onclick="event.stopPropagation();"
              style="left: 10px; right: 10px; ${posStyle}"
              class="hotspot-floating-card absolute z-30 rounded-2xl bg-white/50 backdrop-blur-2xl border border-white/65 ring-1 ring-black/5 shadow-[0_18px_48px_rgba(17,17,17,0.16)] p-2.5 text-left text-[#111111] cursor-default">
              <div class="flex items-center justify-between gap-1 pb-1.5 border-b border-[#EBEBEB]">
                <span class="px-2 py-0.5 rounded-full bg-[#111111] text-white font-mono-tech font-bold text-[9px] uppercase tracking-wider">
                  PIN 0${ringOpenHotspotIdx + 1} OF 0${spots.length}
                </span>
                <div class="flex items-center gap-1.5">
                  <span class="px-2 py-0.5 rounded-full bg-rose-50 text-[#FF385C] border border-rose-200 font-mono-tech font-extrabold text-[9px]">
                    ${escapeHtml(rComp.priceLabel || 'INCLUDED')}
                  </span>
                  <button type="button" onclick="event.stopPropagation(); closeRingHotspot();" aria-label="Close hotspot details" class="w-5 h-5 rounded-full bg-[#F6F3EC] hover:bg-[#111111] text-[#111111] hover:text-white flex items-center justify-center text-[10px] font-bold transition cursor-pointer">&times;</button>
                </div>
              </div>
              <div class="mt-1.5 space-y-0.5">
                <div class="text-[11px] font-extrabold text-[#111111] leading-snug">${escapeHtml(rComp.title || rSpot.label)}</div>
                <div class="text-[10px] text-neutral-700 font-medium leading-snug">${escapeHtml(rSpot.label)}</div>
                <div class="text-[9px] font-mono-tech text-emerald-800 font-semibold">${escapeHtml(rComp.detail || '')}</div>
              </div>
              <div class="mt-2 pt-1.5 border-t border-[#F0F0F0] flex items-center justify-between gap-1.5">
                <button type="button" onclick="event.stopPropagation(); advanceRingHotspot(${nextRIdx});" class="px-2 py-1 rounded-lg bg-[#F6F3EC] hover:bg-[#111111] text-[#111111] hover:text-white font-mono-tech font-bold text-[9px] transition cursor-pointer">
                  Next Pin (0${nextRIdx + 1}) &rarr;
                </button>
                <button type="button" onclick="event.stopPropagation(); inspectEditionInAtelier(${ed.idx}, ${ringOpenHotspotIdx});" class="px-2 py-1 rounded-lg bg-rose-50 hover:bg-[#FF385C] text-[#FF385C] hover:text-white font-bold text-[9px] transition cursor-pointer">
                  Price &amp; Details &rarr;
                </button>
              </div>
            </div>
          `;
        }

        return `
          <article
            onclick="handleRingCardClick(${ed.idx})"
            style="transform: translate3d(${translateX}px, 0px, ${translateZ}px) rotateY(${rotateY}deg) scale(${scale}); opacity: ${opacity}; z-index: ${zIndex}; filter: ${filterCss}; pointer-events: ${absDiff > 3 ? 'none' : 'auto'};"
            class="ring-edition-card group"
            aria-label="${escapeHtml(ed.number + ' ' + ed.name)}">
            <img src="${escapeHtml(primaryImg)}" alt="${escapeHtml(ed.name)}" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
            ${centerHotspotsHtml}
            ${centerPopoverHtml}
            <div class="absolute top-3 inset-x-3 z-10 flex items-center justify-between pointer-events-none">
              <span class="px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold ${isCenter ? 'bg-[#FF385C] text-white' : 'bg-black/65 text-white'} backdrop-blur-md">
                ${escapeHtml(ed.number)} &bull; ${escapeHtml(ed.code)}
              </span>
              <span class="px-2.5 py-0.5 rounded-full text-[11px] font-mono-tech font-extrabold bg-white/95 text-[#111111] shadow-xs">
                $${ed.priceDouble}<span class="text-[9px] font-normal">${escapeHtml(ed.priceUnit || '/nt')}</span>
              </span>
            </div>
            <div class="absolute bottom-3.5 inset-x-3.5 z-10 text-left text-white space-y-1 pointer-events-none">
              <div class="text-[10px] font-mono-tech uppercase tracking-wider text-rose-200 font-bold">${escapeHtml(ed.viewType)}</div>
              <h3 class="text-sm sm:text-base font-extrabold leading-tight">${escapeHtml(ed.name)}</h3>
              <div class="flex items-center justify-between pt-1 text-[10px] font-mono-tech text-white/90">
                <span>${ed.sizeM2} m&sup2; &bull; ${escapeHtml(ed.beds.split(' ')[0] + ' ' + (ed.beds.split(' ')[1] || ''))}</span>
                <span class="underline decoration-white/60">${isCenter ? 'Price &amp; Details &rarr;' : 'Select'}</span>
              </div>
            </div>
          </article>
        `;
      }).join('');

      mount.innerHTML = cardsHtml;
      updateBottomEditionDock();
    }

    function updateBottomEditionDock() {
      const ed = ATELIER_EDITIONS[activeEditionIdx] || ATELIER_EDITIONS[0];
      const counterEl = document.getElementById('dockEditionCounter');
      const catEl = document.getElementById('dockEditionCategory');
      const titleEl = document.getElementById('dockEditionTitle');
      const pillsEl = document.getElementById('dockComponentPills');

      if (counterEl) counterEl.textContent = `${ed.number} / 0${ATELIER_EDITIONS.length}`;
      if (catEl) catEl.textContent = ed.categoryLabel;
      if (titleEl) titleEl.textContent = `${ed.shortTitle} — $${ed.priceDouble}${(ed.priceUnit || '/nt').toUpperCase()}`;

      if (pillsEl) {
        pillsEl.innerHTML = (ed.components || []).map((c, idx) => {
          const isPillActive = ringOpenHotspotIdx === idx;
          return `
          <button type="button" onclick="toggleRingHotspot(${idx})" class="p-2.5 rounded-xl ${isPillActive ? 'bg-rose-50/90 border-2 border-[#FF385C]' : 'bg-[#F6F3EC]/90 hover:bg-white border border-[#E0DCD3] hover:border-[#111111]'} text-left transition flex items-center space-x-2.5 cursor-pointer min-h-[48px] overflow-hidden w-full">
            <div class="w-7 h-7 shrink-0 rounded-lg ${isPillActive ? 'bg-[#FF385C]' : 'bg-[#111111]'} text-white font-mono-tech text-[10px] font-bold flex items-center justify-center shrink-0">
              ${escapeHtml(c.num)}
            </div>
            <div class="min-w-0 flex-1">
              <div class="flex items-center justify-between gap-2">
                <span class="text-[10px] font-mono-tech font-extrabold text-[#111111] truncate">${escapeHtml(c.title)}</span>
                <span class="font-mono-tech font-extrabold text-[10px] text-[#E00B41] shrink-0">${escapeHtml(c.priceLabel)}</span>
              </div>
              <div class="text-[10px] text-neutral-700 truncate mt-0.5">${escapeHtml(c.detail)}</div>
            </div>
          </button>
        `;
        }).join('');
      }
    }

    function toggleRingHotspot(spotIdx) {
      toggleAutoOrbit(false);
      if (ringOpenHotspotIdx === spotIdx) {
        ringOpenHotspotIdx = null;
      } else {
        ringOpenHotspotIdx = spotIdx;
        activeHotspotIdx = spotIdx;
      }
      renderRingCards();
    }

    function advanceRingHotspot(spotIdx) {
      toggleAutoOrbit(false);
      ringOpenHotspotIdx = spotIdx;
      activeHotspotIdx = spotIdx;
      renderRingCards();
    }

    function closeRingHotspot() {
      ringOpenHotspotIdx = null;
      renderRingCards();
    }

    function renderGridCards() {
      const mount = document.getElementById('atelierGridMount');
      if (!mount) return;
      const list = getFilteredEditions();
      mount.innerHTML = list.map(ed => {
        const isSelected = ed.idx === activeEditionIdx;
        const primaryImg = (ed.images && ed.images[0] && ed.images[0].url) || '';
        return `
          <article onclick="inspectEditionInAtelier(${ed.idx})" class="dls-card overflow-hidden bg-white cursor-pointer flex flex-col justify-between ${isSelected ? 'ring-2 ring-[#FF385C]' : ''}">
            <div class="h-44 relative overflow-hidden bg-neutral-900 group">
              <img src="${escapeHtml(primaryImg)}" alt="${escapeHtml(ed.name)}" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
              <div class="absolute inset-0 bg-gradient-to-t from-black/65 via-transparent to-black/20"></div>
              <span class="absolute top-2.5 left-2.5 px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold bg-black/75 text-white">
                ${escapeHtml(ed.number)} &bull; ${escapeHtml(ed.categoryLabel)}
              </span>
              <span class="absolute top-2.5 right-2.5 px-2.5 py-0.5 rounded-full text-xs font-mono-tech font-extrabold bg-white/95 text-[#111111]">
                $${ed.priceDouble}
              </span>
              <div class="absolute bottom-2.5 left-2.5 right-2.5 text-white">
                <div class="text-[10px] font-mono-tech text-rose-200 font-bold">${escapeHtml(ed.viewType)}</div>
                <h3 class="text-sm font-extrabold truncate">${escapeHtml(ed.name)}</h3>
              </div>
            </div>
            <div class="p-3.5 space-y-2.5">
              <div class="text-[11px] text-neutral-700 font-medium line-clamp-2">${escapeHtml(ed.description)}</div>
              <div class="flex items-center justify-between pt-2 border-t border-[#EBEBEB] text-[11px] font-mono-tech font-bold">
                <span class="text-emerald-800"><i class="fa-solid fa-check mr-1 text-emerald-600"></i>30% Deposit Hold</span>
                <span class="text-[#FF385C] underline">See Price &rarr;</span>
              </div>
            </div>
          </article>
        `;
      }).join('');
    }

    function renderSignatureRoomsGrid() {
      const mount = document.getElementById('signatureRoomsGridMount');
      if (!mount) return;
      const suites = ATELIER_EDITIONS.filter(e => e.kind === 'suite').slice(0, 4);
      if (suites.length === 0) return;

      mount.innerHTML = suites.map((ed, idx) => {
        const heroUrl = (ed.images && ed.images[0] && ed.images[0].url)
          ? ed.images[0].url
          : 'https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp';
        const priceDisplay = ed.priceSingle === ed.priceDouble
          ? `$${ed.priceSingle} <span class="text-[10px] text-neutral-700 font-normal">/ night</span>`
          : `$${ed.priceSingle} - $${ed.priceDouble}`;
        const amenitiesList = Array.isArray(ed.amenities) && ed.amenities.length > 0
          ? ed.amenities.slice(0, 6)
          : [
              ed.viewType || 'Signature View',
              ed.beds || '1 King Bed',
              'Mini Bar & Coffee Set',
              '2 Bottles of Water Daily',
              'Private En-suite Washrooms',
              'Wardrobe with Electronic Safe'
            ];
        const isFeatured = idx === 2;
        const safeRoomName = (ed.name || 'Suite').replace(/'/g, "\\'");

        return `
          <div class="dls-card overflow-hidden flex flex-col ${isFeatured ? 'border-[#FF385C]/40 relative' : ''} bg-white">
            ${isFeatured ? `
              <div class="absolute top-3 left-3 z-10 bg-[#FF385C] text-white px-2.5 py-0.5 rounded-full text-[10px] font-extrabold uppercase tracking-wider shadow">
                SUITE ${escapeHtml(ed.number)} &bull; ${escapeHtml((ed.viewType || 'LAKE VIEW').toUpperCase())}
              </div>
            ` : ''}
            <div class="h-48 bg-slate-200 relative overflow-hidden group cursor-pointer" onclick="inspectEditionInAtelier(${ed.idx})">
              <img src="${escapeHtml(heroUrl)}" alt="${escapeHtml(ed.name)}" class="w-full h-full object-cover group-hover:scale-105 transition duration-500">
              ${!isFeatured ? `
                <div class="absolute top-3 left-3 bg-black/70 text-white backdrop-blur-md px-2.5 py-0.5 rounded-full text-[10px] font-mono-tech font-bold">
                  SUITE ${escapeHtml(ed.number)} &bull; ${ed.sizeM2 || 36} m&sup2;
                </div>
              ` : ''}
              <div class="absolute top-3 right-3 bg-white/95 backdrop-blur-md px-3 py-1 rounded-full text-xs font-black text-[#111111] shadow-sm">
                ${priceDisplay}
              </div>
              <span class="absolute bottom-2.5 left-2.5 bg-slate-900/75 text-white backdrop-blur-md text-[10px] font-bold px-2 py-0.5 rounded-md">
                ${escapeHtml(ed.viewType || ed.beds || 'Direct Suite')} &bull; ${ed.sizeM2 || 36} m&sup2;
              </span>
            </div>
            <div class="p-5 flex-1 flex flex-col justify-between space-y-4">
              <div>
                <div class="flex items-center justify-between">
                  <h3 class="font-extrabold text-base text-[#111111]">${escapeHtml(ed.name)}</h3>
                </div>
                <div class="mt-2 p-2.5 bg-[#F8F9FA] border border-[#E5E7EB] rounded-xl text-[11px] space-y-1">
                  <div class="flex justify-between font-semibold text-[#111111]">
                    <span>1 Person (Single):</span>
                    <span class="font-bold text-[#FF385C]">$${ed.priceSingle} USD</span>
                  </div>
                  <div class="flex justify-between font-semibold text-[#111111]">
                    <span>2 People (Double/Twin):</span>
                    <span class="font-bold text-[#FF385C]">$${ed.priceDouble} USD</span>
                  </div>
                </div>
                <div class="mt-3 space-y-1 text-[11px] text-neutral-700 font-medium">
                  ${amenitiesList.map(am => `
                    <div class="flex items-center space-x-1.5"><i class="fa-solid fa-check text-emerald-600 text-[10px]"></i><span>${escapeHtml(am)}</span></div>
                  `).join('')}
                </div>
              </div>
              <div class="space-y-2">
                <button type="button" onclick="inspectEditionInAtelier(${ed.idx})" class="${isFeatured ? 'dls-btn-rausch' : 'bg-[#111111] hover:bg-[#FF385C] text-white rounded-xl'} w-full py-2.5 font-mono-tech font-bold text-[11px] uppercase tracking-wider transition cursor-pointer min-h-[42px]">
                  <i class="fa-solid fa-calculator mr-1"></i>Calculate Price &amp; Reserve
                </button>
                <button type="button" onclick="startInquiry('${safeRoomName}', ${ed.priceSingle})" class="w-full py-2 rounded-xl border border-[#222222] text-[#222222] font-semibold text-xs hover:bg-[#F7F7F7] transition cursor-pointer min-h-[40px]">
                  Inquire / Book Direct
                </button>
              </div>
            </div>
          </div>
        `;
      }).join('');
    }

    function renderFolioSplitView() {
      const ed = ATELIER_EDITIONS[activeEditionIdx] || ATELIER_EDITIONS[0];
      const titleEl = document.getElementById('splitEditorialTitle');
      const viewEl = document.getElementById('splitViewBadge');
      const allotEl = document.getElementById('splitAllotmentBadge');
      const descEl = document.getElementById('splitEditionDescription');
      const mainImg = document.getElementById('splitMainImage');
      const hotspotsMount = document.getElementById('splitHotspotsMount');
      const thumbsMount = document.getElementById('splitGalleryThumbs');
      const issueCode = document.getElementById('folioIssueCode');

      if (titleEl) titleEl.textContent = ed.editorialTitle;
      if (viewEl) viewEl.innerHTML = `${escapeHtml(ed.viewType)} &bull; ${ed.sizeM2} m&sup2;`;
      if (allotEl) allotEl.innerHTML = `<i class="fa-solid fa-lock-open mr-1 text-emerald-700"></i>${escapeHtml(ed.allotmentText)}`;
      if (descEl) descEl.textContent = ed.description;
      if (issueCode) issueCode.textContent = `${ed.kind === 'package' ? 'PACKAGE' : 'SUITE'} ${ed.number} (${ed.code}) • ITEMIZED STAY QUOTE`;

      const photos = ed.images && ed.images.length > 0 ? ed.images : [{ url: 'https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp', caption: ed.name }];
      if (activePhotoIdx >= photos.length) activePhotoIdx = 0;
      if (mainImg) {
        mainImg.src = photos[activePhotoIdx].url;
        mainImg.alt = photos[activePhotoIdx].caption || ed.name;
      }

      // Render Interactive Hotspot Nodes + Anchored Spatial Detail Popover Card on Suite Portrait
      const spots = ed.hotspots || [];
      const comps = ed.components || [];
      if (activeHotspotIdx >= spots.length) activeHotspotIdx = 0;
      const activeSpot = spots[activeHotspotIdx] || { x: 50, y: 50, label: ed.name };
      const activeComp = comps[activeHotspotIdx] || comps[0] || { num: `0${activeHotspotIdx + 1}`, title: activeSpot.label, priceLabel: 'INCLUDED', detail: ed.viewType };
      const nextSpotIdx = spots.length > 0 ? (activeHotspotIdx + 1) % spots.length : 0;

      // Smart position clamping so the floating popover card opens from the pin without clipping
      const openLeft = activeSpot.x > 55;
      const openUp = activeSpot.y > 62;
      const cardLeftCss = openLeft ? `calc(${activeSpot.x}% - 14px)` : `calc(${activeSpot.x}% + 18px)`;
      const cardTopCss = openUp ? `calc(${activeSpot.y}% - 12px)` : `calc(${activeSpot.y}% - 14px)`;
      const cardTranslateCss = `${openLeft ? '-100%' : '0%'} ${openUp ? '-100%' : '0%'}`;
      const cardOriginCss = `${openUp ? 'bottom' : 'top'} ${openLeft ? 'right' : 'left'}`;

      if (hotspotsMount) {
        const pinsHtml = spots.map((sp, sIdx) => {
          const isAct = splitHotspotOpen && sIdx === activeHotspotIdx;
          return `
            <button
              type="button"
              onclick="selectHotspot(${sIdx})"
              aria-expanded="${isAct ? 'true' : 'false'}"
              aria-label="Inspect Feature 0${sIdx + 1}: ${escapeHtml(sp.label)}"
              style="left: ${sp.x}%; top: ${sp.y}%;"
              class="hotspot-node ${isAct ? '' : 'hotspot-node-pulse'} absolute text-[11px] font-mono-tech font-extrabold">
              <span>0${sIdx + 1}</span>
            </button>
          `;
        }).join('');

        const floatingCardHtml = (splitHotspotOpen && spots.length > 0) ? `
          <div
            key="spot-${activeHotspotIdx}"
            style="left: ${cardLeftCss}; top: ${cardTopCss}; translate: ${cardTranslateCss}; transform-origin: ${cardOriginCss};"
            class="hotspot-floating-card absolute z-30 w-60 sm:w-64 rounded-2xl bg-white/50 backdrop-blur-2xl border border-white/65 ring-1 ring-black/5 shadow-[0_18px_48px_rgba(17,17,17,0.16)] p-3 text-left text-[#111111]">
            <div class="flex items-center justify-between gap-1.5 pb-1.5 border-b border-[#EBEBEB]">
              <span class="px-2 py-0.5 rounded-full bg-[#111111] text-white font-mono-tech font-bold text-[9px] uppercase tracking-wider">
                PIN 0${activeHotspotIdx + 1} OF 0${spots.length}
              </span>
              <div class="flex items-center gap-1.5">
                <span class="px-2 py-0.5 rounded-full bg-rose-50 text-[#FF385C] border border-rose-200 font-mono-tech font-extrabold text-[10px]">
                  ${escapeHtml(activeComp.priceLabel || 'INCLUDED')}
                </span>
                <button type="button" onclick="closeSplitHotspot()" aria-label="Close hotspot details" class="w-5 h-5 rounded-full bg-[#F6F3EC] hover:bg-[#111111] text-[#111111] hover:text-white flex items-center justify-center text-[10px] font-bold transition cursor-pointer">&times;</button>
              </div>
            </div>
            <div class="mt-2 space-y-1">
              <div class="text-xs font-extrabold text-[#111111] leading-snug">${escapeHtml(activeComp.title || activeSpot.label)}</div>
              <div class="text-[11px] text-neutral-700 font-medium leading-snug">${escapeHtml(activeSpot.label)}</div>
              <div class="text-[10px] font-mono-tech text-emerald-800 font-semibold">${escapeHtml(activeComp.detail || '')}</div>
            </div>
            <div class="mt-2.5 pt-2 border-t border-[#F0F0F0] flex items-center justify-between gap-1.5">
              <button type="button" onclick="advanceSplitHotspot(${nextSpotIdx})" class="px-2.5 py-1 rounded-lg bg-[#F6F3EC] hover:bg-[#111111] text-[#111111] hover:text-white font-mono-tech font-bold text-[10px] transition cursor-pointer">
                Next Pin (0${nextSpotIdx + 1}) &rarr;
              </button>
              <button type="button" onclick="askConciergeAboutHotspot(${activeHotspotIdx})" class="px-2.5 py-1 rounded-lg bg-rose-50 hover:bg-[#FF385C] text-[#FF385C] hover:text-white font-bold text-[10px] transition cursor-pointer">
                Ask Alice
              </button>
            </div>
          </div>
        ` : '';

        hotspotsMount.innerHTML = pinsHtml + floatingCardHtml;
      }

      const spotTextEl = document.getElementById('activeHotspotText');
      if (spotTextEl && activeSpot) {
        spotTextEl.textContent = `0${activeHotspotIdx + 1}. ${activeSpot.label}`;
      }

      // Render Gallery Photo Switcher Pills (independent of hotspot clicks)
      if (thumbsMount) {
        thumbsMount.innerHTML = photos.map((p, pIdx) => `
          <button
            type="button"
            onclick="selectGalleryPhoto(${pIdx})"
            class="px-2.5 py-1 rounded-full text-[10px] font-mono-tech font-bold transition cursor-pointer ${pIdx === activePhotoIdx ? 'bg-[#FF385C] text-white shadow-xs' : 'bg-black/65 text-white/90 hover:bg-black'}">
            Angle 0${pIdx + 1}
          </button>
        `).join('');
      }

      recalculateActiveFolio();
    }

    function selectHotspot(idx) {
      if (splitHotspotOpen && activeHotspotIdx === idx) {
        splitHotspotOpen = false;
      } else {
        activeHotspotIdx = idx;
        splitHotspotOpen = true;
      }
      renderFolioSplitView();
    }

    function advanceSplitHotspot(idx) {
      activeHotspotIdx = idx;
      splitHotspotOpen = true;
      renderFolioSplitView();
    }

    function closeSplitHotspot() {
      splitHotspotOpen = false;
      renderFolioSplitView();
    }

    function selectGalleryPhoto(idx) {
      activePhotoIdx = idx;
      renderFolioSplitView();
    }

    function askConciergeAboutHotspot(spotIdx) {
      const ed = ATELIER_EDITIONS[activeEditionIdx] || ATELIER_EDITIONS[0];
      const sp = (ed.hotspots && ed.hotspots[spotIdx]) || { label: ed.name };
      const input = document.getElementById('chatInput');
      if (input) {
        input.value = `Hello Alice, regarding ${ed.name} — can you tell me more about "${sp.label}" and confirm it is included with our direct booking?`;
        document.getElementById('concierge')?.scrollIntoView({ behavior: 'smooth' });
        input.focus();
      }
    }

    function toggleFolioAddon(key) {
      activeFolioAddons[key] = !activeFolioAddons[key];
      const btnDining = document.getElementById('addonBtnDining');
      const btnFast = document.getElementById('addonBtnFasttrack');
      if (btnDining) {
        btnDining.className = activeFolioAddons.dining
          ? 'px-3 py-2 rounded-xl border-2 border-[#111111] bg-rose-50/70 text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]'
          : 'px-3 py-2 rounded-xl border border-[#E5E7EB] bg-[#F8F9FA] hover:border-[#111111] text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]';
      }
      if (btnFast) {
        btnFast.className = activeFolioAddons.fasttrack
          ? 'px-3 py-2 rounded-xl border-2 border-[#111111] bg-emerald-50/70 text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]'
          : 'px-3 py-2 rounded-xl border border-[#E5E7EB] bg-[#F8F9FA] hover:border-[#111111] text-left text-[11px] font-mono-tech flex items-center justify-between transition cursor-pointer min-h-[40px]';
      }
      recalculateActiveFolio();
    }

    function getSelectedSafariCircuit() {
      if (selectedSafariPackageId === 'staging_only') return null;
      return SAFARI_CIRCUITS.find(c => c.id === selectedSafariPackageId) || SAFARI_CIRCUITS[0] || null;
    }

    function hydrateSafariEditionFromCircuit(circuit) {
      const safEd = ATELIER_EDITIONS.find(e => e.code === 'HEL-SAF');
      if (!safEd || !circuit) return;
      const lodges = Array.isArray(circuit.lodges) ? circuit.lodges : [];
      const parks = Array.isArray(circuit.parks) ? circuit.parks : [];
      const lodgeNames = lodges.map(l => `${l.name} (${l.nights || 1} Nt)`).join(' + ') || 'Upcountry Partner Safari Lodges';
      const parkNames = parks.join(' • ') || 'Uganda National Parks';
      const ppUsd = Number(circuit.price_per_person_usd || 5600);

      safEd.allotmentText = `Linked Circuit: ${circuit.name} (${circuit.duration_days || 5}D)`;
      safEd.description = `Composite Entebbe Staging + Upcountry Safari Bridge: Junior Lake Suite staging at ${ACTIVE_HOTEL_NAME} (Schedule 1) paired with ${circuit.name} (${circuit.duration_days || 5} Days across ${parkNames} staying at ${lodgeNames} — $${ppUsd.toLocaleString()}/pp on Schedule 2 Outfitter Contract).`;
      safEd.components = [
        { num: '01', title: 'JUNIOR LAKE SUITE + GEAR VAULT (ENTEBBE)', priceLabel: '$205 / NT', detail: `Schedule 1: ${ACTIVE_HOTEL_NAME} Staging Folio` },
        { num: '02', title: '05:00 AM BUSH BREAKFAST & APRON TRANSFER', priceLabel: '$75 PKG', detail: 'Chef Emmanuel Box ($35) + Kajjansi/EBB Transfer ($40)' },
        { num: '03', title: `${circuit.name.toUpperCase()} (${circuit.duration_days || 5}D CIRCUIT)`, priceLabel: `$${ppUsd.toLocaleString()}/PP`, detail: `Schedule 2: ${lodgeNames} (Voucher Covered)` }
      ];
      safEd.hotspots = [
        { x: 42, y: 54, label: `KAJJANSI / EBB CHARTER TO ${parkNames.toUpperCase()}` },
        { x: 68, y: 38, label: `PARTNER LODGES: ${lodgeNames.toUpperCase()} (B2B VOUCHER)` },
        { x: 54, y: 76, label: 'ENTEBBE SAFARI GEAR VAULT & 05:00 AM BUSH BREAKFAST' }
      ];
    }

    function populateSafariConfiguratorControls() {
      const pkgSelect = document.getElementById('folioSafariPackageSelect');
      if (pkgSelect && Array.isArray(SAFARI_CIRCUITS) && SAFARI_CIRCUITS.length > 0) {
        const opts = SAFARI_CIRCUITS.map(c => {
          const pp = Number(c.price_per_person_usd || 5600).toLocaleString();
          const lNames = (c.lodges || []).map(l => l.name).join(' + ');
          return `<option value="${escapeHtml(c.id)}" ${c.id === selectedSafariPackageId ? 'selected' : ''}>${escapeHtml(c.name)} (${c.duration_days || 5}D &bull; $${pp}/pp${lNames ? ' &mdash; ' + escapeHtml(lNames) : ''})</option>`;
        });
        opts.push(`<option value="staging_only" ${selectedSafariPackageId === 'staging_only' ? 'selected' : ''}>Entebbe Basecamp Staging Only (Own Safari Arranged &mdash; $0 Outfitter Invoice)</option>`);
        pkgSelect.innerHTML = opts.join('');
      }
      renderSafariPartnerLodgesMount();
    }

    function renderSafariPartnerLodgesMount() {
      const mount = document.getElementById('safariPartnerLodgesMount');
      if (!mount) return;
      const circuit = getSelectedSafariCircuit();
      if (!circuit) {
        mount.innerHTML = `
          <div class="p-2 rounded-lg bg-white/90 border border-amber-200 text-[10px]">
            <div class="font-bold text-[#111111]">SCENARIO C: ENTEBBE BASECAMP STAGING ONLY</div>
            <div class="text-neutral-700 mt-0.5">Only <strong>Schedule 1 (${ACTIVE_HOTEL_NAME} Tax Invoice)</strong> will be billed. Your external safari outfitter handles upcountry lodges separately.</div>
          </div>
        `;
        return;
      }
      const lodges = Array.isArray(circuit.lodges) ? circuit.lodges : [];
      const parks = Array.isArray(circuit.parks) ? circuit.parks : [];
      const lodgesHtml = lodges.map(l => `
        <div class="flex items-center justify-between py-0.5">
          <span class="font-bold text-[#111111]"><i class="fa-solid fa-campground text-amber-800 mr-1"></i>${escapeHtml(l.name)} <span class="text-neutral-600 font-normal">(${escapeHtml(l.park || '')})</span></span>
          <span class="px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-950 font-bold text-[9px]">${l.nights || 1} NT &bull; VOUCHER</span>
        </div>
      `).join('');
      mount.innerHTML = `
        <div class="text-[9px] font-bold uppercase text-amber-950">Upcountry Partner Lodges (${escapeHtml(parks.join(' + '))}):</div>
        <div class="divide-y divide-amber-200/60">${lodgesHtml}</div>
        <div class="mt-1 p-1.5 rounded bg-emerald-950 text-emerald-100 text-[9px] leading-snug">
          <i class="fa-solid fa-file-shield mr-1 text-emerald-400"></i><strong>B2B Split-Folio Governance:</strong> Partner lodges receive Master Voucher (Folio A Rate Suppressed &mdash; $0 to guest); Folio B opens at $0.00 for personal bar/laundry/spa incidentals.
        </div>
      `;
    }

    function onSafariCircuitSelectionChange() {
      const sel = document.getElementById('folioSafariPackageSelect');
      if (sel) {
        selectedSafariPackageId = sel.value || 'ug-bwindi-gorilla-classic-5d';
      }
      const circuit = getSelectedSafariCircuit();
      if (circuit) {
        hydrateSafariEditionFromCircuit(circuit);
      }
      renderSafariPartnerLodgesMount();
      renderRingCards();
      renderGridCards();
      if (atelierMode === 'folio') {
        renderFolioSplitView();
      } else {
        recalculateActiveFolio();
      }
    }

    function onSafariStagingModeChange() {
      const sel = document.getElementById('folioStagingModeSelect');
      if (sel) {
        selectedSafariStagingMode = sel.value || '1_pre';
      }
      const nightsSel = document.getElementById('folioNightsSelect');
      if (nightsSel) {
        nightsSel.value = selectedSafariStagingMode === '1_pre_1_post' ? '2' : '1';
      }
      recalculateActiveFolio();
    }

    let lastFolioConfigMode = 'room';
    function syncFolioConfiguratorMode(ed) {
      const basis = ed.pricingBasis || 'per_night';
      const isMice = basis === 'flat_venue_day' || basis === 'per_delegate_day';
      const isPass = basis === 'day_pass_non_resident' || basis === 'per_session';
      const mode = isMice ? 'mice' : (isPass ? 'pass' : 'room');

      const ciLbl = document.getElementById('folioCheckInLabel');
      const nLbl = document.getElementById('folioNightsLabelInput');
      const aLbl = document.getElementById('folioAdultsLabelInput');
      const nSel = document.getElementById('folioNightsSelect');
      const aSel = document.getElementById('folioAdultsSelect');

      if (mode === lastFolioConfigMode) {
        return mode;
      }
      lastFolioConfigMode = mode;

      if (mode === 'mice') {
        if (ciLbl) ciLbl.textContent = 'Event Date';
        if (nLbl) nLbl.textContent = 'Event Days';
        if (aLbl) aLbl.textContent = basis === 'flat_venue_day' ? 'Hire / Delegates' : 'Delegates';
        if (nSel) {
          nSel.innerHTML = [1, 2, 3, 4, 5].map(d => `<option value="${d}" ${d === 1 ? 'selected' : ''}>${d} Day${d > 1 ? 's' : ''}</option>`).join('');
        }
        if (aSel) {
          if (basis === 'flat_venue_day') {
            aSel.innerHTML = `
              <option value="1" selected>Flat Hall Hire ($${ed.priceSingle}/day)</option>
              <option value="10">10 Delegates ($${ed.priceDouble}/del)</option>
              <option value="20">20 Delegates ($${ed.priceDouble}/del)</option>
              <option value="50">50 Delegates ($${ed.priceDouble}/del)</option>
              <option value="100">100 Delegates ($${ed.priceDouble}/del)</option>
            `;
          } else {
            aSel.innerHTML = `
              <option value="10" selected>10 Delegates</option>
              <option value="20">20 Delegates</option>
              <option value="40">40 Delegates</option>
              <option value="60">60 Delegates</option>
            `;
          }
        }
      } else if (mode === 'pass') {
        const nrRate = ed.nonResidentRate ?? ed.priceSingle ?? 20;
        const rRate = ed.residentRate ?? 0;
        if (ciLbl) ciLbl.textContent = 'Visit Date';
        if (nLbl) nLbl.textContent = 'Passes';
        if (aLbl) aLbl.textContent = 'Guest Status';
        if (nSel) {
          nSel.innerHTML = [1, 2, 3, 4, 5].map(d => `<option value="${d}" ${d === 1 ? 'selected' : ''}>${d} Pass${d > 1 ? 'es' : ''}</option>`).join('');
        }
        if (aSel) {
          aSel.innerHTML = `
            <option value="non_resident" selected>Non-Resident ($${nrRate}/pass)</option>
            <option value="resident">Resident Guest (${rRate > 0 ? '$' + rRate : '$0 Included'})</option>
          `;
        }
      } else {
        if (ciLbl) ciLbl.textContent = 'Check-In';
        if (nLbl) nLbl.textContent = 'Nights';
        if (aLbl) aLbl.textContent = 'Guests';
        if (nSel) {
          nSel.innerHTML = [1, 2, 3, 4, 5, 7].map(d => `<option value="${d}" ${d === 2 ? 'selected' : ''}>${d} Night${d > 1 ? 's' : ''}</option>`).join('');
        }
        if (aSel) {
          aSel.innerHTML = `
            <option value="1">1 Adult (Single)</option>
            <option value="2" selected>2 Adults (Double)</option>
            <option value="3">3 Adults (+Twin)</option>
          `;
        }
      }
      return mode;
    }

    async function recalculateActiveFolio() {
      const ed = ATELIER_EDITIONS[activeEditionIdx] || ATELIER_EDITIONS[0];
      const configMode = syncFolioConfiguratorMode(ed);
      const basis = ed.pricingBasis || 'per_night';
      const isSafariPackage = ed.code === 'HEL-SAF';
      const safBox = document.getElementById('safariStagingConfiguratorBox');
      if (safBox) {
        if (isSafariPackage) {
          safBox.classList.remove('hidden');
          populateSafariConfiguratorControls();
        } else {
          safBox.classList.add('hidden');
        }
      }

      const rawAdultsVal = document.getElementById('folioAdultsSelect')?.value || '2';
      let nights = parseInt(document.getElementById('folioNightsSelect')?.value || (configMode === 'room' ? '2' : '1'), 10) || 1;
      if (isSafariPackage) {
        const modeEl = document.getElementById('folioStagingModeSelect');
        if (modeEl) selectedSafariStagingMode = modeEl.value || selectedSafariStagingMode || '1_pre';
        nights = selectedSafariStagingMode === '1_pre_1_post' ? 2 : 1;
        const nightsSel = document.getElementById('folioNightsSelect');
        if (nightsSel) nightsSel.value = String(nights);
      }
      const adults = configMode === 'pass' ? 1 : (parseInt(rawAdultsVal, 10) || 2);
      const checkInVal = document.getElementById('folioCheckInInput')?.value || '';

      let baseNightly = adults === 1 ? ed.priceSingle : ed.priceDouble;
      let unitRateDesc = '';
      let paxOrModeLabel = `${adults} Adult${adults > 1 ? 's' : ''}`;
      let unitCountLabel = `${nights} Night${nights > 1 ? 's' : ''}`;
      let residentStatus = '';

      if (configMode === 'mice') {
        unitCountLabel = `${nights} Event Day${nights > 1 ? 's' : ''}`;
        if (basis === 'flat_venue_day' && adults === 1) {
          baseNightly = ed.priceSingle || 250;
          paxOrModeLabel = 'Flat Hall Hire';
          unitRateDesc = `${nights} Day${nights > 1 ? 's' : ''} &times; $${baseNightly}/day (Flat Hall Hire)`;
        } else {
          const perDel = ed.priceDouble || ed.priceSingle || 45;
          baseNightly = perDel * adults;
          paxOrModeLabel = `${adults} Delegates`;
          unitRateDesc = `${nights} Day${nights > 1 ? 's' : ''} &times; ${adults} Delegates &times; $${perDel}/del`;
        }
      } else if (configMode === 'pass') {
        unitCountLabel = `${nights} Pass${nights > 1 ? 'es' : ''}`;
        residentStatus = rawAdultsVal === 'resident' ? 'resident' : 'non_resident';
        if (residentStatus === 'resident') {
          baseNightly = Number(ed.residentRate ?? 0);
          paxOrModeLabel = baseNightly > 0 ? `Resident ($${baseNightly})` : 'Resident ($0 Included)';
          unitRateDesc = `${nights} Pass${nights > 1 ? 'es' : ''} &bull; In-House Resident Privilege ($${baseNightly})`;
        } else {
          baseNightly = Number(ed.nonResidentRate ?? ed.priceSingle ?? 20);
          paxOrModeLabel = 'Non-Resident Walk-In';
          unitRateDesc = `${nights} Pass${nights > 1 ? 'es' : ''} &times; $${baseNightly}/pass`;
        }
      } else if (isSafariPackage) {
        // For HEL-SAF, use the underlying Junior Lake Suite room rate ($195 single / $205 double) for Schedule 1
        baseNightly = adults === 1 ? 195 : 205;
      }
      let extraPaxNightly = (configMode === 'room' && adults > 2) ? (adults - 2) * 50 : 0;
      let seasonName = isSafariPackage
        ? 'Composite Safari + Staging'
        : (configMode === 'mice' ? 'MICE & Venue Rate' : (configMode === 'pass' ? 'Wellness & Day Pass' : 'Direct Seasonal Rate'));
      let checkOutVal = '';
      if (checkInVal) {
        try {
          const d = new Date(checkInVal + 'T00:00:00');
          d.setDate(d.getDate() + nights);
          checkOutVal = d.toISOString().split('T')[0];
        } catch (_e) {
          checkOutVal = '';
        }
      }

      // Query real server rate endpoint when inspecting a property room
      if (configMode === 'room' && ed.roomId && (ed.kind === 'suite' || isSafariPackage)) {
        try {
          const q = new URLSearchParams({
            adults: String(adults),
            children: '0'
          });
          if (checkInVal) q.set('check_in', checkInVal);
          if (checkOutVal) q.set('check_out', checkOutVal);
          const rRes = await fetch(`/api/properties/${PROP_ID}/rooms/${ed.roomId}/calculate-rate?${q.toString()}`);
          if (rRes.ok) {
            const rData = await rRes.json();
            if (rData.base_occupancy_rate_usd) baseNightly = rData.base_occupancy_rate_usd;
            if (typeof rData.extra_pax_per_night_usd === 'number') extraPaxNightly = rData.extra_pax_per_night_usd;
            if (rData.season_applied && !isSafariPackage) seasonName = rData.season_applied;
          }
        } catch (_err) {
          // Graceful local fallback
        }
      }

      const roomTotal = (baseNightly + extraPaxNightly) * nights;
      const diningTotal = activeFolioAddons.dining ? (35 * nights) : 0;
      const fasttrackTotal = activeFolioAddons.fasttrack ? 25 : 0;

      // Safari Dual-Schedule Calculation when HEL-SAF is active
      const activeCircuit = isSafariPackage ? getSelectedSafariCircuit() : null;
      const bushBreakfastUsd = isSafariPackage ? 35 : 0;
      const apronTransferUsd = isSafariPackage ? 40 : 0;
      const hotelSubtotalUsd = roomTotal + bushBreakfastUsd + apronTransferUsd + diningTotal + fasttrackTotal;
      const hotelDepositUsd = Math.round(hotelSubtotalUsd * (ACTIVE_DEPOSIT_PCT / 100) * 100) / 100;

      const safariPerPersonUsd = (isSafariPackage && activeCircuit) ? Number(activeCircuit.price_per_person_usd || 5600) : 0;
      const safariSubtotalUsd = (isSafariPackage && activeCircuit) ? (safariPerPersonUsd * adults) : 0;
      const safariDepositUsd = Math.round(safariSubtotalUsd * (ACTIVE_DEPOSIT_PCT / 100) * 100) / 100;

      const subtotalUsd = isSafariPackage ? (hotelSubtotalUsd + safariSubtotalUsd) : (roomTotal + diningTotal + fasttrackTotal);
      const depositUsd = isSafariPackage ? Math.round((hotelDepositUsd + safariDepositUsd) * 100) / 100 : Math.round(subtotalUsd * (ACTIVE_DEPOSIT_PCT / 100) * 100) / 100;
      const subtotalUgx = Math.round(subtotalUsd * ACTIVE_USD_TO_UGX);

      const safariLodgesSummary = (activeCircuit && Array.isArray(activeCircuit.lodges))
        ? activeCircuit.lodges.map(l => `${l.name} (${l.nights || 1} Nt)`).join(' + ')
        : 'None (Entebbe Staging Only)';
      const safariParksSummary = (activeCircuit && Array.isArray(activeCircuit.parks))
        ? activeCircuit.parks.join(' • ')
        : 'Entebbe Basecamp Only';

      lastCalculatedFolio = {
        edition: ed,
        nights,
        adults,
        pricingBasis: basis,
        unitCountLabel,
        paxOrModeLabel,
        residentStatus,
        checkIn: checkInVal || new Date().toISOString().split('T')[0],
        checkOut: checkOutVal || '',
        seasonName,
        baseNightly: baseNightly + extraPaxNightly,
        roomTotal,
        diningTotal,
        fasttrackTotal,
        subtotalUsd,
        depositUsd,
        subtotalUgx,
        isSafariPackage,
        safariPackageId: isSafariPackage ? selectedSafariPackageId : '',
        safariPackageName: activeCircuit ? activeCircuit.name : (isSafariPackage ? 'Entebbe Basecamp Staging Only' : ''),
        safariCircuitDays: activeCircuit ? (activeCircuit.duration_days || 5) : 0,
        safariLodgesSummary: isSafariPackage ? safariLodgesSummary : '',
        safariParksSummary: isSafariPackage ? safariParksSummary : '',
        stagingMode: isSafariPackage ? selectedSafariStagingMode : '',
        stagingNights: isSafariPackage ? nights : nights,
        hotelSubtotalUsd: isSafariPackage ? hotelSubtotalUsd : subtotalUsd,
        hotelDepositUsd: isSafariPackage ? hotelDepositUsd : depositUsd,
        safariPerPersonUsd,
        safariSubtotalUsd,
        safariDepositUsd
      };

      const seasonBadge = document.getElementById('folioSeasonBadge');
      if (seasonBadge) seasonBadge.textContent = seasonName.toUpperCase();

      const linesMount = document.getElementById('folioLineItemsMount');
      if (linesMount) {
        const occLabel = adults === 1 ? 'SINGLE' : (adults === 2 ? 'DOUBLE' : `${adults} PAX`);
        const rowCls = (idx) => activeHotspotIdx === idx
          ? 'p-2 -mx-2 rounded-xl bg-rose-50/90 border border-[#FF385C]/40 flex items-start justify-between cursor-pointer transition'
          : 'p-2 -mx-2 rounded-xl hover:bg-[#F6F3EC] border border-transparent flex items-start justify-between cursor-pointer transition';

        if (isSafariPackage) {
          const stagingLabel = selectedSafariStagingMode === '1_pre_1_post'
            ? '1 Night Pre-Safari + 1 Night Post-Safari Return'
            : '1 Night Pre-Safari Arrival Staging';
          let html = `
            <div class="px-2 py-1 rounded bg-[#111111] text-white text-[9px] font-mono-tech font-bold uppercase tracking-wider flex items-center justify-between">
              <span>Schedule 1 &bull; ${ACTIVE_HOTEL_NAME} Staging Invoice</span>
              <span>$${hotelSubtotalUsd.toFixed(2)}</span>
            </div>
            <div onclick="selectHotspot(0)" class="${rowCls(0)}" title="Click to highlight Pin 01 on photo">
              <div>
                <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                  <span>01. JUNIOR LAKE SUITE + GEAR VAULT (${occLabel})</span>
                  ${activeHotspotIdx === 0 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 01</span>' : ''}
                </div>
                <div class="text-[10px] text-neutral-700">${nights} Staging Night${nights > 1 ? 's' : ''} &times; $${baseNightly + extraPaxNightly}/nt &bull; ${stagingLabel}</div>
              </div>
              <span class="font-bold text-[#111111]">$${roomTotal.toFixed(2)}</span>
            </div>
            <div onclick="selectHotspot(2)" class="${rowCls(2)}" title="Click to highlight Pin 03 on photo">
              <div>
                <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                  <span>02. 05:00 AM BUSH BREAKFAST + EBB/KAJJANSI TRANSFER</span>
                  ${activeHotspotIdx === 2 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 03</span>' : ''}
                </div>
                <div class="text-[10px] text-neutral-700">Chef Emmanuel Hot Box ($35) + Charter Apron 4x4 ($40) + Luggage Vault ($0)</div>
              </div>
              <span class="font-bold text-[#111111]">$75.00</span>
            </div>
          `;
          if (diningTotal > 0) {
            html += `
              <div class="flex items-start justify-between text-[#FF385C] px-1">
                <div class="font-bold">02B. CHEF EMMANUEL HALF-BOARD DINING (${nights} nts)</div>
                <span class="font-bold">$${diningTotal.toFixed(2)}</span>
              </div>
            `;
          }
          if (fasttrackTotal > 0) {
            html += `
              <div class="flex items-start justify-between text-emerald-900 px-1">
                <div class="font-bold">02C. VIP EBB BOUQUET &amp; LATE CHECKOUT</div>
                <span class="font-bold">$${fasttrackTotal.toFixed(2)}</span>
              </div>
            `;
          }
          if (activeCircuit) {
            html += `
              <div class="mt-2 px-2 py-1 rounded bg-emerald-950 text-emerald-100 text-[9px] font-mono-tech font-bold uppercase tracking-wider flex items-center justify-between">
                <span>Schedule 2 &bull; Safari Outfitter Expedition Contract</span>
                <span>$${safariSubtotalUsd.toFixed(2)}</span>
              </div>
              <div onclick="selectHotspot(1)" class="${rowCls(1)}" title="Click to highlight Pin 02 on photo">
                <div>
                  <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                    <span>03. ${escapeHtml(activeCircuit.name.toUpperCase())} (${activeCircuit.duration_days || 5}D)</span>
                    ${activeHotspotIdx === 1 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 02</span>' : ''}
                  </div>
                  <div class="text-[10px] text-neutral-700">${adults} Adult${adults > 1 ? 's' : ''} &times; $${safariPerPersonUsd.toLocaleString()}/pp &bull; ${escapeHtml(safariLodgesSummary)}</div>
                  <div class="text-[9px] text-emerald-800 font-bold mt-0.5">B2B Vouchers Issued: Folio A Rate Suppressed ($0 to Guest) &bull; Folio B Incidentals</div>
                </div>
                <span class="font-bold text-emerald-900">$${safariSubtotalUsd.toFixed(2)}</span>
              </div>
            `;
          } else {
            html += `
              <div class="mt-2 px-2 py-1.5 rounded bg-neutral-100 border border-neutral-300 text-[10px] font-mono-tech text-neutral-700 flex items-center justify-between">
                <span>Schedule 2 &bull; Upcountry Safari Outfitter Contract (Own Safari Arranged)</span>
                <span class="font-bold text-[#111111]">$0.00</span>
              </div>
            `;
          }
          linesMount.innerHTML = html;
        } else {
          const comp2 = (ed.components && ed.components[1]) ? ed.components[1] : { title: 'EBB AIRPORT CHAUFFEUR PICKUP', priceLabel: 'COMP $0', detail: 'Godfrey Mukasa • Flight Radar Tracked' };
          const comp3 = (ed.components && ed.components[2]) ? ed.components[2] : { title: '15M FOOT MASSAGE, STEAM & GYM', priceLabel: 'COMP $0', detail: 'Universal Direct Guest Wellness Privilege' };
          const line1Detail = unitRateDesc || `${nights} Night${nights > 1 ? 's' : ''} &times; $${baseNightly + extraPaxNightly}/nt &bull; ${escapeHtml(ed.beds)}`;
          const line1Badge = configMode === 'room' ? occLabel : paxOrModeLabel.toUpperCase();
          let html = `
            <div onclick="selectHotspot(0)" class="${rowCls(0)}" title="Click to highlight Pin 01 on photo">
              <div>
                <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                  <span>01. ${escapeHtml(ed.shortTitle)} (${escapeHtml(line1Badge)})</span>
                  ${activeHotspotIdx === 0 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 01</span>' : ''}
                </div>
                <div class="text-[10px] text-neutral-700">${line1Detail}</div>
              </div>
              <span class="font-bold text-[#111111]">$${roomTotal.toFixed(2)}</span>
            </div>
            <div onclick="selectHotspot(1)" class="${rowCls(1)}" title="Click to highlight Pin 02 on photo">
              <div>
                <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                  <span>02. ${escapeHtml(comp2.title.toUpperCase())}</span>
                  ${activeHotspotIdx === 1 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 02</span>' : ''}
                </div>
                <div class="text-[10px] text-neutral-700">${escapeHtml(comp2.detail || 'Direct Reservation Included Feature')}</div>
              </div>
              <span class="font-bold text-emerald-800">${escapeHtml(comp2.priceLabel || 'COMP $0')}</span>
            </div>
            <div onclick="selectHotspot(2)" class="${rowCls(2)}" title="Click to highlight Pin 03 on photo">
              <div>
                <div class="font-bold text-[#111111] flex items-center space-x-1.5">
                  <span>03. ${escapeHtml(comp3.title.toUpperCase())}</span>
                  ${activeHotspotIdx === 2 ? '<span class="px-1.5 py-0.2 rounded bg-[#FF385C] text-white text-[8px] font-mono-tech">PIN 03</span>' : ''}
                </div>
                <div class="text-[10px] text-neutral-700">${escapeHtml(comp3.detail || 'Universal Direct Guest Wellness Privilege')}</div>
              </div>
              <span class="font-bold text-emerald-800">${escapeHtml(comp3.priceLabel || 'COMP $0')}</span>
            </div>
          `;
          if (diningTotal > 0) {
            html += `
              <div class="flex items-start justify-between text-[#FF385C]">
                <div>
                  <div class="font-bold">04. CHEF EMMANUEL HALF-BOARD DINING</div>
                  <div class="text-[10px] text-neutral-700">Pure Veg / Halal / Fresh Catch (${nights} nts)</div>
                </div>
                <span class="font-bold">$${diningTotal.toFixed(2)}</span>
              </div>
            `;
          }
          if (fasttrackTotal > 0) {
            html += `
              <div class="flex items-start justify-between text-emerald-900">
                <div>
                  <div class="font-bold">05. VIP EBB BOUQUET &amp; LATE CHECKOUT</div>
                  <div class="text-[10px] text-neutral-700">Grace Nakato Suite Preparation</div>
                </div>
                <span class="font-bold">$${fasttrackTotal.toFixed(2)}</span>
              </div>
            `;
          }
          linesMount.innerHTML = html;
        }
      }

      const nightsLabel = document.getElementById('folioNightsLabel');
      if (nightsLabel) {
        nightsLabel.textContent = (isSafariPackage && activeCircuit)
          ? `${nights} STAGING NT + ${activeCircuit.duration_days || 5}D SAFARI`
          : unitCountLabel.toUpperCase();
      }
      const subUsdEl = document.getElementById('folioSubtotalUsd');
      if (subUsdEl) subUsdEl.textContent = `$${subtotalUsd.toFixed(2)}`;
      const subUgxEl = document.getElementById('folioSubtotalUgx');
      if (subUgxEl) subUgxEl.textContent = `UGX ${subtotalUgx.toLocaleString()}`;
      const depUsdEl = document.getElementById('folioDepositUsd');
      if (depUsdEl) depUsdEl.textContent = `$${depositUsd.toFixed(2)}`;
      const ctaDepBadge = document.getElementById('folioCtaDepositBadge');
      if (ctaDepBadge) ctaDepBadge.textContent = `$${depositUsd.toFixed(0)}`;

      // Sync Selected Stay Boarding-Pass Ticket in Concierge Section
      const sbCode = document.getElementById('sidebarFolioCode');
      const sbTitle = document.getElementById('sidebarFolioTitle');
      const sbSub = document.getElementById('sidebarSuiteSub');
      const sbThumb = document.getElementById('sidebarSuiteThumb');
      const sbNights = document.getElementById('sidebarStayNights');
      const sbGuests = document.getElementById('sidebarStayGuests');
      const sbTotal = document.getElementById('sidebarStayTotal');
      const sbMeta = document.getElementById('sidebarFolioMeta');
      const sbDep = document.getElementById('sidebarFolioDeposit');
      const kindLabel = ed.kind === 'package' ? 'PKG' : 'SUITE';
      if (sbCode) sbCode.textContent = `${kindLabel} ${ed.number} (${ed.code})`;
      if (sbTitle) sbTitle.textContent = ed.name;
      if (sbSub) sbSub.textContent = `${ed.viewType} • ${ed.sizeM2} m²`;
      if (sbThumb && ed.images && ed.images[0] && ed.images[0].url) {
        sbThumb.src = ed.images[0].url;
        sbThumb.alt = ed.name;
      }
      if (sbNights) sbNights.textContent = unitCountLabel;
      if (sbGuests) sbGuests.textContent = paxOrModeLabel;
      if (sbTotal) sbTotal.textContent = `$${subtotalUsd.toFixed(0)} USD`;
      if (sbMeta) sbMeta.textContent = `${unitCountLabel} • ${paxOrModeLabel} • Total $${subtotalUsd.toFixed(0)}`;
      if (sbDep) sbDep.textContent = `$${depositUsd.toFixed(2)} USD`;

      // Sync WhatsApp Deep Link with exact Stay Quote details
      const waClean = ACTIVE_WHATSAPP_NUMBER.replace(/[^0-9]/g, '') || '256772000000';
      const waText = encodeURIComponent(
        `Hello ${ACTIVE_HOTEL_NAME} Concierge, I am interested in ${ed.name} (${ed.code}) for ${nights} night(s), ${adults} adult(s). Total Quote: $${subtotalUsd.toFixed(2)} (30% Deposit to Hold: $${depositUsd.toFixed(2)}). Please confirm direct availability and EBB chauffeur pickup.`
      );
      const folioWa = document.getElementById('folioWhatsappLink');
      if (folioWa) folioWa.href = `https://api.whatsapp.com/send?phone=${waClean}&text=${waText}`;
      const concWa = document.getElementById('conciergeWhatsappBtn');
      if (concWa) concWa.href = `https://api.whatsapp.com/send?phone=${waClean}&text=${waText}`;
    }

    function setAtelierStageMode(mode) {
      atelierMode = mode;
      const ringVp = document.getElementById('stageRingViewport');
      const gridVp = document.getElementById('stageGridViewport');
      const folioVp = document.getElementById('stageFolioSplitViewport');

      if (ringVp) ringVp.classList.toggle('hidden', mode !== 'ring');
      if (gridVp) gridVp.classList.toggle('hidden', mode !== 'grid');
      if (folioVp) folioVp.classList.toggle('hidden', mode !== 'folio');

      // Update Mode Switcher button styles
      const btnRing = document.getElementById('modeBtnRing');
      const btnGrid = document.getElementById('modeBtnGrid');
      const btnFolio = document.getElementById('modeBtnFolio');
      const activeCls = 'px-3.5 py-2 rounded-xl text-xs font-mono-tech font-bold transition flex items-center space-x-1.5 bg-[#111111] text-white shadow-xs min-h-[40px] cursor-pointer';
      const idleCls = 'px-3.5 py-2 rounded-xl text-xs font-mono-tech font-bold transition flex items-center space-x-1.5 text-[#111111] hover:bg-white/60 min-h-[40px] cursor-pointer';

      if (btnRing) btnRing.className = mode === 'ring' ? activeCls : idleCls;
      if (btnGrid) btnGrid.className = mode === 'grid' ? activeCls : idleCls;
      if (btnFolio) btnFolio.className = mode === 'folio' ? activeCls : idleCls;

      const dot = document.getElementById('railIndicatorDot');
      if (dot) {
        dot.style.transform = mode === 'grid' ? 'translateY(-6px)' : 'translateY(6px)';
      }

      if (mode === 'ring') renderRingCards();
      if (mode === 'grid') renderGridCards();
      if (mode === 'folio') renderFolioSplitView();
    }

    function filterAtelierEditions(filterKey) {
      atelierFilter = filterKey;
      document.querySelectorAll('.ed-filter-pill').forEach(btn => {
        const on = btn.dataset.edFilter === filterKey;
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
        btn.classList.toggle('border-[#111111]', on);
        btn.classList.toggle('text-[#111111]', on);
        btn.classList.toggle('border-transparent', !on);
        btn.classList.toggle('text-neutral-600', !on);
      });
      const hasAny = ATELIER_EDITIONS.some(e => filterKey === 'all' || edCategory(e) === filterKey);
      const note = document.getElementById('edFilterEmptyNote');
      if (note) note.classList.toggle('hidden', hasAny);

      const list = getFilteredEditions();
      if (list.length > 0 && !list.some(e => e.idx === activeEditionIdx)) {
        activeEditionIdx = list[0].idx;
      }
      renderRingCards();
      renderGridCards();
    }

    function handleRingCardClick(editionIdx) {
      if (activeEditionIdx === editionIdx) {
        // Clicking the center spotlight card opens the Split Folio Receipt View
        ringOpenHotspotIdx = null;
        setAtelierStageMode('folio');
      } else {
        activeEditionIdx = editionIdx;
        activeHotspotIdx = 0;
        ringOpenHotspotIdx = null;
        splitHotspotOpen = false;
        activePhotoIdx = 0;
        renderRingCards();
        recalculateActiveFolio();
      }
    }

    function inspectEditionInAtelier(editionIdx, hotspotIdx) {
      activeEditionIdx = editionIdx;
      ringOpenHotspotIdx = null;
      if (typeof hotspotIdx === 'number') {
        activeHotspotIdx = hotspotIdx;
        splitHotspotOpen = true;
      } else {
        activeHotspotIdx = 0;
        splitHotspotOpen = false;
      }
      activePhotoIdx = 0;
      setAtelierStageMode('folio');
      const stageEl = document.getElementById('atelierStageSection');
      if (stageEl) stageEl.scrollIntoView({ behavior: 'smooth' });
    }

    function stepAtelierEdition(delta) {
      const list = getFilteredEditions();
      if (list.length === 0) return;
      let curPos = list.findIndex(e => e.idx === activeEditionIdx);
      if (curPos === -1) curPos = 0;
      const nextPos = (curPos + delta + list.length) % list.length;
      activeEditionIdx = list[nextPos].idx;
      activeHotspotIdx = 0;
      ringOpenHotspotIdx = null;
      splitHotspotOpen = false;
      activePhotoIdx = 0;
      if (atelierMode === 'ring') renderRingCards();
      if (atelierMode === 'grid') renderGridCards();
      if (atelierMode === 'folio') renderFolioSplitView();
    }

    function toggleAutoOrbit(forceState) {
      if (typeof forceState === 'boolean') {
        autoOrbitEnabled = forceState;
      } else {
        autoOrbitEnabled = !autoOrbitEnabled;
      }
      const icon = document.getElementById('orbitAutoIcon');
      const label = document.getElementById('orbitAutoLabel');
      if (icon) icon.className = autoOrbitEnabled ? 'fa-solid fa-pause text-[#FF385C] text-[10px]' : 'fa-solid fa-play text-emerald-600 text-[10px]';
      if (label) label.textContent = autoOrbitEnabled ? 'Pause Rotation' : 'Resume Rotation';

      if (autoOrbitTimer) {
        clearInterval(autoOrbitTimer);
        autoOrbitTimer = null;
      }
      if (autoOrbitEnabled) {
        autoOrbitTimer = setInterval(() => {
          if (atelierMode === 'ring' && !document.hidden) {
            stepAtelierEdition(1);
          }
        }, 6500);
      }
    }

    function initRingPointerDrag() {
      const surface = document.getElementById('ringDragSurface');
      if (!surface) return;
      let startX = null;
      surface.addEventListener('pointerdown', (ev) => {
        if (ev.target.closest('button')) return;
        startX = ev.clientX;
      });
      surface.addEventListener('pointerup', (ev) => {
        if (startX === null) return;
        const dx = ev.clientX - startX;
        startX = null;
        if (Math.abs(dx) > 42) {
          // User dragged the stage: pause auto-orbit and rotate
          toggleAutoOrbit(false);
          stepAtelierEdition(dx < 0 ? 1 : -1);
        }
      });
    }

    // =========================================================================
    // FOLIO BAG & DIRECT 30% DEPOSIT CHECKOUT FLOWS
    // =========================================================================
    function saveCurrentEditionToFolioBag() {
      const f = lastCalculatedFolio;
      const ed = f.edition || ATELIER_EDITIONS[activeEditionIdx];
      const existingIdx = folioBagItems.findIndex(item => item.code === ed.code);
      const entry = {
        code: ed.code,
        number: ed.number,
        name: ed.name,
        nights: f.nights,
        adults: f.adults,
        subtotalUsd: f.subtotalUsd,
        depositUsd: f.depositUsd
      };
      if (existingIdx >= 0) {
        folioBagItems[existingIdx] = entry;
      } else {
        folioBagItems.push(entry);
      }
      const countEl = document.getElementById('headerFolioCount');
      if (countEl) countEl.textContent = String(folioBagItems.length);
      openFolioBagModal();
    }

    function openFolioBagModal() {
      if (folioBagItems.length === 0) {
        const f = lastCalculatedFolio;
        const ed = f.edition || ATELIER_EDITIONS[activeEditionIdx];
        folioBagItems.push({
          code: ed.code,
          number: ed.number,
          name: ed.name,
          nights: f.nights || 2,
          adults: f.adults || 2,
          subtotalUsd: f.subtotalUsd || 400,
          depositUsd: f.depositUsd || 120
        });
      }
      const mount = document.getElementById('folioBagModalContent');
      if (mount) {
        const totalSub = folioBagItems.reduce((acc, x) => acc + x.subtotalUsd, 0);
        const totalDep = folioBagItems.reduce((acc, x) => acc + x.depositUsd, 0);
        mount.innerHTML = folioBagItems.map(item => `
          <div class="p-3.5 rounded-2xl bg-[#F6F3EC] border border-[#E0DCD3] flex items-center justify-between">
            <div>
              <div class="text-[10px] font-mono-tech font-bold text-[#FF385C]">OPTION ${escapeHtml(item.number)} &bull; ${escapeHtml(item.code)}</div>
              <div class="text-sm font-extrabold text-[#111111]">${escapeHtml(item.name)}</div>
              <div class="text-[11px] text-neutral-700 font-medium">${item.nights} Night(s) &bull; ${item.adults} Adult(s) &bull; Free EBB Chauffeur</div>
            </div>
            <div class="text-right font-mono-tech">
              <div class="text-xs text-neutral-700">Total $${item.subtotalUsd.toFixed(2)}</div>
              <div class="text-sm font-extrabold text-[#111111]">30% Hold: $${item.depositUsd.toFixed(2)}</div>
            </div>
          </div>
        `).join('') + `
          <div class="pt-2 border-t border-dashed border-neutral-300 flex items-center justify-between font-mono-tech">
            <span class="text-xs font-bold text-neutral-700">TOTAL 30% DEPOSIT TO HOLD</span>
            <span class="text-lg font-extrabold text-[#FF385C]">$${totalDep.toFixed(2)} USD</span>
          </div>
        `;
      }
      const dlg = document.getElementById('folioBagModal');
      if (dlg && typeof dlg.showModal === 'function') {
        dlg.showModal();
      }
    }

    function closeFolioBagModal() {
      const dlg = document.getElementById('folioBagModal');
      if (dlg && typeof dlg.close === 'function') {
        dlg.close();
      }
    }

    function openQrPassModal() {
      const dlg = document.getElementById('qrPassModal');
      if (dlg && typeof dlg.showModal === 'function') {
        dlg.showModal();
      }
    }

    function closeQrPassModal() {
      const dlg = document.getElementById('qrPassModal');
      if (dlg && typeof dlg.close === 'function') {
        dlg.close();
      }
    }

    function proceedToDirectDepositCheckout() {
      const f = lastCalculatedFolio;
      const ed = f.edition || ATELIER_EDITIONS[activeEditionIdx];
      const nights = f.nights || parseInt(document.getElementById('folioNightsSelect')?.value || '2', 10) || 2;
      const adults = f.adults || parseInt(document.getElementById('folioAdultsSelect')?.value || '2', 10) || 2;
      const checkIn = f.checkIn || document.getElementById('folioCheckInInput')?.value || new Date().toISOString().split('T')[0];
      let checkOut = f.checkOut || '';
      if (!checkOut && checkIn) {
        try {
          const d = new Date(checkIn + 'T00:00:00');
          d.setDate(d.getDate() + nights);
          checkOut = d.toISOString().split('T')[0];
        } catch (_e) {
          checkOut = '';
        }
      }
      const baseNightly = (f.baseNightly || (adults === 1 ? ed.priceSingle : ed.priceDouble) || 190).toFixed(2);
      const roomTotal = (f.roomTotal || (parseFloat(baseNightly) * nights)).toFixed(2);
      const diningAddon = (f.diningTotal || 0).toFixed(2);
      const fasttrackAddon = (f.fasttrackTotal || 0).toFixed(2);
      const subtotalVal = (f.subtotalUsd || parseFloat(roomTotal)).toFixed(2);
      const depositVal = (f.depositUsd || (parseFloat(subtotalVal) * (ACTIVE_DEPOSIT_PCT / 100))).toFixed(2);
      const refCode = `DIRECT-${ed.code}-${Date.now().toString().slice(-4)}`;
      const heroImg = (ed.images && ed.images[0] && ed.images[0].url) ? ed.images[0].url : '';

      const checkoutContext = {
        property_id: PROP_ID,
        ref: refCode,
        room_id: ed.roomId || '',
        room_code: ed.code || 'STE',
        room_name: ed.name || 'Classic Suite',
        room_view: ed.viewType || 'Lake Victoria View',
        room_size: String(ed.sizeM2 || 38),
        room_beds: ed.beds || '1 King Bed',
        room_img: heroImg,
        nights: String(nights),
        adults: String(adults),
        check_in: checkIn,
        check_out: checkOut,
        season: f.seasonName || 'Direct Rate',
        base_nightly: baseNightly,
        room_total: roomTotal,
        dining_addon: diningAddon,
        fasttrack_addon: fasttrackAddon,
        subtotal: subtotalVal,
        deposit: depositVal,
        deposit_pct: String(ACTIVE_DEPOSIT_PCT || 30),
        pricing_basis: f.pricingBasis || ed.pricingBasis || 'per_night',
        unit_label: f.unitCountLabel || '',
        pax_label: f.paxOrModeLabel || '',
        resident_status: f.residentStatus || ''
      };

      if (ed.code === 'HEL-SAF' || f.isSafariPackage) {
        checkoutContext.safari_package_id = f.safariPackageId || selectedSafariPackageId || 'ug-bwindi-gorilla-classic-5d';
        checkoutContext.safari_package_name = f.safariPackageName || 'Bwindi Gorilla Trek Classic';
        checkoutContext.safari_circuit_days = String(f.safariCircuitDays || 5);
        checkoutContext.safari_lodges = f.safariLodgesSummary || 'Mihingo Lodge (1 Nt) + Bwindi Gorilla Safari Lodge (3 Nt)';
        checkoutContext.safari_parks = f.safariParksSummary || 'Bwindi Impenetrable National Park • Lake Mburo National Park';
        checkoutContext.staging_mode = f.stagingMode || selectedSafariStagingMode || '1_pre';
        checkoutContext.staging_nights = String(f.stagingNights || nights);
        checkoutContext.hotel_subtotal = (f.hotelSubtotalUsd || parseFloat(roomTotal) + 75).toFixed(2);
        checkoutContext.hotel_deposit = (f.hotelDepositUsd || ((parseFloat(roomTotal) + 75) * 0.3)).toFixed(2);
        checkoutContext.safari_per_person = (f.safariPerPersonUsd || 0).toFixed(2);
        checkoutContext.safari_subtotal = (f.safariSubtotalUsd || 0).toFixed(2);
        checkoutContext.safari_deposit = (f.safariDepositUsd || 0).toFixed(2);
      }

      try {
        sessionStorage.setItem('selectedHotelStayCheckout', JSON.stringify(checkoutContext));
      } catch (_e) {
        // Ignore storage errors
      }

      const qs = new URLSearchParams(checkoutContext);
      const targetSlug = ACTIVE_HOTEL_SLUG || 'khotels-entebbe';
      const checkoutPath = `/hotel/${targetSlug}/checkout?${qs.toString()}`;
      window.location.href = window.__prefixAppPath ? window.__prefixAppPath(checkoutPath) : checkoutPath;
    }

    function inquireActiveEdition() {
      const f = lastCalculatedFolio;
      const ed = f.edition || ATELIER_EDITIONS[activeEditionIdx];
      const input = document.getElementById('chatInput');
      if (input) {
        input.value = `Hello, I am interested in ${ed.name} for ${f.nights || 2} nights (${f.adults || 2} guests, total quote $${(f.subtotalUsd || 400).toFixed(0)}). Can you confirm direct availability and airport chauffeur pickup?`;
        document.getElementById('concierge')?.scrollIntoView({ behavior: 'smooth' });
        input.focus();
      }
    }

    // =========================================================================
    // SAGE2 DRAWER & CONCIERGE FUNCTIONS (Preserving All Existing Contracts)
    // =========================================================================
    function toggleSage2Drawer(forceState) {
      const card = document.getElementById('sage2FloatingCard');
      const chevron = document.getElementById('sage2PillChevron');
      if (typeof forceState === 'boolean') {
        sage2DrawerOpen = forceState;
      } else {
        sage2DrawerOpen = !sage2DrawerOpen;
      }

      if (sage2DrawerOpen) {
        card.classList.remove('hidden');
        if (chevron) chevron.className = 'fa-solid fa-chevron-down text-[10px] text-neutral-400';
      } else {
        card.classList.add('hidden');
        if (chevron) chevron.className = 'fa-solid fa-chevron-up text-[10px] text-neutral-400';
      }
    }

    function updateSage2Drawer(decision, journeyStep, caseId, slaMins, requiresApproval, jev = null) {
      const slots = decision?.extracted_slots || {};
      currentExtractedSlots = Object.assign({}, currentExtractedSlots, slots);
      const keys = Object.keys(currentExtractedSlots);

      const countPill = document.getElementById('sage2SlotCountPill');
      if (countPill) {
        countPill.textContent = keys.length;
        countPill.className = keys.length > 0
          ? 'bg-emerald-500/30 text-emerald-200 border border-emerald-500/40 px-1.5 py-0.2 rounded-full text-[10px] font-mono-tech font-bold'
          : 'bg-rose-500/25 text-rose-200 border border-rose-500/30 px-1.5 py-0.2 rounded-full text-[10px] font-mono-tech font-bold';
      }

      const latBadge = document.getElementById('sage2FloatingLatencyBadge');
      if (latBadge) {
        latBadge.innerHTML = `<i class="fa-solid fa-bolt mr-1 text-[8px]"></i>${decision?.latency_ms || 120}ms`;
      }

      const chipsContainer = document.getElementById('sage2FloatingChips');
      if (chipsContainer) {
        if (keys.length === 0) {
          chipsContainer.innerHTML = `
            <div class="text-center py-3 px-2 text-neutral-700">
              <i class="fa-solid fa-bell-concierge text-[#FF385C] text-base mb-1 block"></i>
              <p class="text-xs font-bold text-[#111111]">Ready to Tailor Your Stay</p>
              <p class="text-[11px] mt-0.5 leading-snug">Mention your dates, room tier, party size, or celebration in chat. Our concierge notes your details in real time.</p>
            </div>
          `;
        } else {
          chipsContainer.innerHTML = keys.map(k => `
            <div class="flex items-center justify-between py-1.5 px-3 rounded-xl bg-[#FAFAFA] border border-[#EBEBEB] text-xs hover:border-[#DDDDDD] transition">
              <span class="text-[10px] font-extrabold uppercase tracking-wider text-neutral-700">${escapeHtml(k)}:</span>
              <strong class="font-extrabold text-[#111111] truncate ml-2 text-right">${escapeHtml(currentExtractedSlots[k])}</strong>
            </div>
          `).join('');
        }
      }

      const policyLabel = document.getElementById('sage2PolicyLabel');
      const slaBadge = document.getElementById('sage2SlaBadge');
      const jevSuffix = (jev && jev.decision_label)
        ? ` &middot; Jev: ${escapeHtml(jev.decision_label)} (${Math.round((jev.confidence || 0.9) * 100)}%)`
        : '';
      if (requiresApproval) {
        if (policyLabel) policyLabel.innerHTML = `<strong>Management Authority:</strong> GM Sign-off Required${jevSuffix}`;
        if (slaBadge) {
          slaBadge.className = 'font-mono-tech text-amber-950 bg-amber-100/90 px-2 py-0.5 rounded-full border border-amber-300 font-bold flex items-center';
          slaBadge.innerHTML = `<i class="fa-solid fa-clock mr-1 text-amber-700 text-[9px]"></i>${slaMins || 15}m Turnaround SLA`;
        }
      } else {
        if (policyLabel) policyLabel.innerHTML = `Direct Booking Privilege: Standard Policy${jevSuffix}`;
        if (slaBadge) {
          slaBadge.className = 'font-mono-tech text-emerald-950 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200 flex items-center';
          slaBadge.innerHTML = '<i class="fa-solid fa-check mr-1 text-emerald-700 text-[9px]"></i>Instant Confirmation';
        }
      }

      if (keys.length > 0) {
        toggleSage2Drawer(true);
      }
    }

    function getStaffShortName(name) {
      if (!name) return 'Staff';
      const parts = name.trim().split(/\\s+/);
      if (parts.length <= 1) return parts[0];
      if (/^(mr|mrs|ms|dr|prof)\\.?$/i.test(parts[0])) {
        return parts.slice(0, 2).join(' ');
      }
      return parts[0];
    }

    function formatJourneyStep(step) {
      if (!step) return 'New Inquiry';
      const map = {
        'INQUIRY_RECEIVED': 'New Inquiry',
        'QUALIFYING': 'Understanding Preferences',
        'PROPOSAL_SENT': 'Proposal Ready',
        'NEGOTIATING': 'Tailoring Terms',
        'DEPOSIT_PAID': 'Deposit Confirmed',
        'PRE_DEPARTURE': 'Pre-Arrival Planning',
        'IN_TRIP': 'In-House Stay',
        'POST_TRIP': 'Post-Trip Memoir'
      };
      return map[step] || step.replace(/_/g, ' ');
    }

    function switchLandingHotel(slugOrId) {
      if (!slugOrId) return;
      const cleanSlug = slugOrId.replace(/^prop_/, '');
      const targetHotelPath = `/hotel/${cleanSlug}`;
      window.location.href = window.__prefixAppPath ? window.__prefixAppPath(targetHotelPath) : targetHotelPath;
    }

    function updateTelemetryClock() {
      const el = document.getElementById('telemetryClockLabel');
      if (!el) return;
      try {
        const now = new Date();
        const timeStr = now.toLocaleTimeString('en-US', {
          timeZone: ACTIVE_HOTEL_TIMEZONE || 'Africa/Kampala',
          hour: '2-digit',
          minute: '2-digit',
          hour12: true
        });
        const city = (ACTIVE_HOTEL_NAME || 'ENTEBBE').split(' ')[0].toUpperCase();
        el.textContent = `${city} ${timeStr} EAT`;
      } catch (_e) {
        el.textContent = 'ENTEBBE LIVE EAT';
      }
    }

    async function initLanding() {
      // Set default check-in date input to today
      const dateInput = document.getElementById('folioCheckInInput');
      if (dateInput && !dateInput.value) {
        dateInput.value = new Date().toISOString().split('T')[0];
      }

      renderRingCards();
      renderGridCards();
      recalculateActiveFolio();
      initRingPointerDrag();
      updateTelemetryClock();
      setInterval(updateTelemetryClock, 30000);
      if (autoOrbitEnabled) {
        toggleAutoOrbit(true);
      }

      try {
        const res = await fetch(`/api/properties/${PROP_ID}/landing`);
        if (res.ok) {
          const payload = await res.json();
          const prop = payload.property || {};
          const brand = payload.branding || {};
          const conc = payload.on_duty_concierge || {};
          const hotels = payload.available_hotels || [];
          const dsm = payload.durable_state_machine || {};
          const apiRooms = payload.rooms || [];

          if (prop.timezone) ACTIVE_HOTEL_TIMEZONE = prop.timezone;
          if (prop.whatsapp_number) ACTIVE_WHATSAPP_NUMBER = prop.whatsapp_number;
          if (typeof prop.deposit_pct === 'number') ACTIVE_DEPOSIT_PCT = prop.deposit_pct;
          if (typeof prop.usd_to_ugx_rate === 'number') ACTIVE_USD_TO_UGX = prop.usd_to_ugx_rate;

          if (prop.name) {
            ACTIVE_HOTEL_NAME = prop.name;
            document.title = `${prop.name} — Direct Concierge & Lakefront Luxury Suites`;
            ACTIVE_HOTEL_MONOGRAM = prop.name.trim().charAt(0).toUpperCase();
            document.getElementById('navHotelMonogram').textContent = ACTIVE_HOTEL_MONOGRAM;
            document.getElementById('chatWelcomeAvatar').textContent = ACTIVE_HOTEL_MONOGRAM;
            document.getElementById('navHotelName').textContent = prop.name;
            document.getElementById('navHotelAddress').textContent = prop.address || '';
            document.getElementById('capsuleWhereLabel').textContent = `${prop.name} (${(prop.address || '').split(',')[0] || 'Direct'})`;
            document.getElementById('footerHotelTitle').textContent = `${prop.name} • ${prop.address || ''}`;
            document.getElementById('footerHotelCopy').innerHTML = `&copy; 2026 ${escapeHtml(prop.name)}. All rights reserved.`;

            const wm = document.getElementById('atelierWatermarkText');
            if (wm) {
              const shortBrand = prop.name.split(' ')[0].toUpperCase();
              wm.innerHTML = `${escapeHtml(shortBrand)}&reg;`;
            }
            const fb = document.getElementById('folioBrandTitle');
            if (fb) {
              fb.innerHTML = `${escapeHtml(prop.name.toUpperCase())}&reg;`;
            }
            updateTelemetryClock();
          }

          if (prop.slug) {
            ACTIVE_HOTEL_SLUG = prop.slug;
            document.getElementById('navHotelLogoLink').href = `/hotel/${prop.slug}`;
            const foOps = document.getElementById('footerOpsLink');
            if (foOps) foOps.href = `/hotel/${prop.slug}/ops`;
            const foKitchen = document.getElementById('footerKitchenLink');
            if (foKitchen) foKitchen.href = `/hotel/${prop.slug}/ops#sec-service`;
            const foRooms = document.getElementById('footerRoomsLink');
            if (foRooms) foRooms.href = `/hotel/${prop.slug}/ops#sec-rooms`;
            const foDriver = document.getElementById('footerDriverLink');
            if (foDriver) foDriver.href = `/hotel/${prop.slug}/ops#sec-service`;
            const foAppr = document.getElementById('footerApprovalsLink');
            if (foAppr) foAppr.href = `/hotel/${prop.slug}/ops#sec-approvals`;
            const foWalkin = document.getElementById('footerWalkinLink');
            if (foWalkin) foWalkin.href = `/hotel/${prop.slug}/walkin`;
            const foGuest = document.getElementById('footerGuestLink');
            if (foGuest) foGuest.href = `/hotel/${prop.slug}/guest?ref=latest`;

            const qrGuest = document.getElementById('qrModalGuestLink');
            if (qrGuest) qrGuest.href = `/hotel/${prop.slug}/guest?ref=latest`;
            const qrWalk = document.getElementById('qrModalWalkinLink');
            if (qrWalk) qrWalk.href = `/hotel/${prop.slug}/walkin`;
            const qrImg = document.getElementById('qrPassImage');
            if (qrImg) {
              const guestRel = `/hotel/${prop.slug}/guest?ref=latest`;
              const fullGuestUrl = `${window.location.origin}${window.__prefixAppPath ? window.__prefixAppPath(guestRel) : guestRel}`;
              const qrRel = `/api/qr.svg?size=160&data=${encodeURIComponent(fullGuestUrl)}`;
              qrImg.src = window.__prefixAppPath ? window.__prefixAppPath(qrRel) : qrRel;
            }
          }

          if (brand.hero_badge) document.getElementById('heroBadge').textContent = brand.hero_badge;
          if (brand.hero_title) document.getElementById('heroTitle').textContent = brand.hero_title;
          if (brand.hero_subtitle) document.getElementById('heroSubtitle').textContent = brand.hero_subtitle;
          if (brand.direct_perk_label) document.getElementById('capsuleDirectBenefit').textContent = brand.direct_perk_label;

          // Admin-curated carousel: replace the built-in showcase with the live merchandised list
          const liveEditions = Array.isArray(payload.carousel_editions) ? payload.carousel_editions : [];
          const useLiveCarousel = liveEditions.length > 0;
          if (useLiveCarousel) {
            ATELIER_EDITIONS.length = 0;
            liveEditions.forEach(e => ATELIER_EDITIONS.push(e));
            const spot = ATELIER_EDITIONS.findIndex(e => e.spotlight);
            activeEditionIdx = spot >= 0 ? spot : Math.min(2, ATELIER_EDITIONS.length - 1);
            renderSignatureRoomsGrid();
            renderRingCards();
            renderGridCards();
            if (atelierMode === 'folio') renderFolioSplitView();
            recalculateActiveFolio();
          }
          // Legacy fallback: hydrate the first 4 Suite Editions from room records
          if (!useLiveCarousel && apiRooms.length > 0) {
            apiRooms.slice(0, 4).forEach((r, idx) => {
              const target = ATELIER_EDITIONS[idx];
              if (!target) return;
              target.roomId = r.id || target.roomId;
              target.code = r.code || target.code;
              target.name = r.name || target.name;
              target.shortTitle = (r.name || target.shortTitle).toUpperCase();
              target.editorialTitle = `*0${idx + 1}. ${r.name}`;
              target.viewType = r.view_type || target.viewType;
              target.priceSingle = r.price_single_usd || r.base_rate_usd || target.priceSingle;
              target.priceDouble = r.price_double_usd || r.base_rate_usd || target.priceDouble;
              if (r.size_m2) target.sizeM2 = r.size_m2;
              if (r.beds) target.beds = r.beds;
              if (r.description) target.description = r.description;
              if (typeof r.allotment_rooms === 'number') {
                target.allotmentText = `${r.allotment_rooms} Direct Concierge Room(s) Available`;
              }
              if (Array.isArray(r.amenities) && r.amenities.length > 0) {
                target.amenities = r.amenities;
              }
              if (Array.isArray(r.images) && r.images.length > 0) {
                const merged = [...r.images];
                if (Array.isArray(target.images)) {
                  for (let k = merged.length; k < target.images.length; k++) {
                    merged.push(target.images[k]);
                  }
                }
                target.images = merged;
              }
              if (Array.isArray(r.hotspots) && r.hotspots.length > 0) {
                target.hotspots = r.hotspots.map(h => ({
                  x: Number(h.x ?? 50),
                  y: Number(h.y ?? 50),
                  label: String(h.label || 'Suite Feature')
                }));
              }
              if (Array.isArray(r.components) && r.components.length > 0) {
                target.components = r.components.map((c, cIdx) => ({
                  num: c.num || `0${cIdx + 1}`,
                  title: String(c.title || `Highlight 0${cIdx + 1}`),
                  priceLabel: String(c.priceLabel || 'INCLUDED'),
                  detail: String(c.detail || '')
                }));
              } else if (target.components && target.components[0]) {
                target.components[0].title = `${target.shortTitle} (${target.sizeM2}M²)`;
                target.components[0].priceLabel = `$${target.priceDouble} / NT`;
              }
            });
            renderSignatureRoomsGrid();
            renderRingCards();
            renderGridCards();
            if (atelierMode === 'folio') renderFolioSplitView();
            recalculateActiveFolio();
          }

          // Hydrate Edition 07 (HEL-SAF) from live Safari Catalogue circuits returned by landing endpoint
          if (Array.isArray(payload.safari_circuits) && payload.safari_circuits.length > 0) {
            SAFARI_CIRCUITS = payload.safari_circuits;
            const featuredCircuit = payload.featured_safari_circuit || SAFARI_CIRCUITS[0];
            if (featuredCircuit && featuredCircuit.id) {
              selectedSafariPackageId = featuredCircuit.id;
              hydrateSafariEditionFromCircuit(featuredCircuit);
            }
            populateSafariConfiguratorControls();
            renderRingCards();
            renderGridCards();
            if (atelierMode === 'folio') renderFolioSplitView();
            recalculateActiveFolio();
          }

          if (conc.name) {
            document.getElementById('navStaffName').textContent = `${getStaffShortName(conc.name)} on duty`;
            document.getElementById('chatStaffName').textContent = conc.name;
            const rosterFd = document.getElementById('rosterFrontDeskName');
            if (rosterFd) rosterFd.textContent = conc.name;
            const slaMins = prop.default_sla_minutes || 15;
            const slaSub = document.getElementById('chatStaffSlaSubtitle');
            if (slaSub) slaSub.textContent = `Front Office Concierge • Guaranteed SLA in <${slaMins} mins`;
            if (prop.id !== 'prop_khotels_entebbe') {
              document.getElementById('chatWelcomeText').textContent =
                `Hello! I am ${conc.name} on desk today at ${prop.name} (${prop.address || ''}). We offer direct booking perks (${brand.direct_perk_label || 'Free Airport Transfer'}), bespoke dining, and instant SLA turnarounds in under ${slaMins} minutes. How can I assist you with your stay?`;
            }
          }

          if (dsm.recent_cases && dsm.recent_cases.length > 0) {
            const latestStep = dsm.recent_cases[0].current_step;
            document.getElementById('durableStateBadge').innerHTML = `<span class="inline-block w-1.5 h-1.5 rounded-full bg-indigo-600 mr-1.5"></span>Stage: ${escapeHtml(formatJourneyStep(latestStep))}`;
          }

          const sel = document.getElementById('landingPropertySelect');
          if (sel && hotels.length > 0) {
            sel.innerHTML = hotels.map(h =>
              `<option value="${escapeHtml(h.slug)}" ${h.id === prop.id ? 'selected' : ''}>${escapeHtml(h.name)}</option>`
            ).join('');
          }
        }
      } catch (e) {
        console.error(e);
      }
    }

    function startInquiry(roomName, price) {
      const input = document.getElementById('chatInput');
      input.value = `Hello, I would like to reserve the ${roomName} ($${price}/night). Can you confirm availability and airport pickup?`;
      document.getElementById('concierge').scrollIntoView({ behavior: 'smooth' });
      input.focus();
    }

    async function sendLandingOneTapPoll(reasonCode) {
      const offerBox = document.getElementById('landingOneTapOfferBox');
      if (!offerBox) return;
      offerBox.classList.remove('hidden');
      const reasonMap = {
        'found_cheaper_ota': 'Booking.com Lower Rate Match',
        'price_too_high': 'Travel Budget Direct Assistance',
        'payment_friction': 'MTN / Airtel Mobile Money or Bank Wire Direct Settlement',
        'trip_postponed': 'Flexible Date Rescheduling & Courtesy Hold'
      };
      const label = reasonMap[reasonCode] || reasonCode;
      const guestName = (document.getElementById('guestNameInput')?.value || '').trim();
      const contact = (document.getElementById('guestContactInput')?.value || '').trim();
      const guestEmail = contact.includes('@') ? contact : undefined;
      const guestPhone = (!contact.includes('@') && contact.length >= 7) ? contact : undefined;
      const guestSlug = guestName.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
      const propShort = PROP_ID.replace(/^prop_/, '');
      const pollCaseId = guestSlug
        ? `hcase_${propShort}_${guestSlug}`
        : `landing_poll_${ACTIVE_HOTEL_SLUG || propShort}_${reasonCode}`;

      let offerText = 'We guarantee direct rate matching, complimentary Entebbe Airport transfer, and flexible payment. Mention this in chat to apply immediately!';
      try {
        const res = await fetch(`/api/cases/${encodeURIComponent(pollCaseId)}/exit-poll`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            poll_response: reasonCode,
            notes: `Homepage 1-tap rate guarantee poll (${label})`,
            property_id: PROP_ID,
            guest_name: guestName || undefined,
            guest_email: guestEmail,
            guest_phone: guestPhone,
            source_channel: 'Homepage 1-Tap Guarantee Poll'
          })
        });
        if (res.ok) {
          const d = await res.json();
          if (d && d.winback_offer) {
            offerText = d.winback_offer;
          }
        }
      } catch (_err) {
        // Keep graceful instant offer preview on offline/network glitch
      }
      offerBox.innerHTML = `<div class="flex items-center space-x-2.5"><i class="fa-solid fa-circle-check text-emerald-700 text-sm"></i><span>Instant Direct Privilege Unlocked: <strong>${escapeHtml(label)}</strong> &mdash; ${escapeHtml(offerText)}</span></div>`;
    }

    function fillFastTrackPrompt(type) {
      const input = document.getElementById('chatInput');
      if (!input) return;
      if (type === 'conference') {
        input.value = "We need 12 Classic Rooms and Victoria Conference Hall for a 4-night corporate conference in May with catering.";
      } else if (type === 'charter') {
        input.value = "Looking for a bespoke fly-in safari package with private helicopter charter transfers between luxury lodges for 4 guests.";
      } else if (type === 'anniversary') {
        input.value = "We are celebrating our 10th anniversary in December, looking for a Lake Victoria Suite with airport chauffeur and a direct rate.";
      }
      input.focus();
    }

    function selectSpecialistPrompt(dept) {
      const input = document.getElementById('chatInput');
      if (!input) return;
      if (dept === 'front_desk') {
        input.value = "Hello Alice, what are your published rates and check-in times for the Classic Lake Suite?";
      } else if (dept === 'culinary') {
        input.value = "Chef Emmanuel, do you offer dedicated pure vegetarian, Halal, and fresh Lake Victoria Nile Perch dining options?";
      } else if (dept === 'transport') {
        input.value = "Chauffeur Godfrey, I am arriving on flight QR 1383 at Entebbe Airport (EBB). Can you arrange complimentary airport pickup?";
      } else if (dept === 'housekeeping') {
        input.value = "Grace, can we request an extra twin bed setup and anniversary floral turndown in our suite?";
      } else if (dept === 'gm_concession') {
        input.value = "We are booking a 4-night stay in the Classic Lake Suite and would like to request a 15% direct rate discount.";
      }
      input.focus();
    }

    async function sendChatMessage(e) {
      e.preventDefault();
      const input = document.getElementById('chatInput');
      const name = document.getElementById('guestNameInput').value || 'Guest';
      const contact = (document.getElementById('guestContactInput')?.value || '').trim();
      const msg = input.value.trim();
      if (!msg) return;

      let guestEmail = undefined;
      let guestPhone = undefined;
      if (contact.includes('@')) {
        guestEmail = contact;
      } else if (contact.length >= 7) {
        guestPhone = contact;
      }

      const container = document.getElementById('chatMessages');

      container.innerHTML += `
        <div class="flex items-start justify-end space-x-3">
          <div class="bg-[#111111] text-white p-3.5 rounded-2xl max-w-md leading-relaxed">
            ${escapeHtml(msg)}
          </div>
        </div>
      `;
      input.value = '';
      container.scrollTop = container.scrollHeight;

      document.getElementById('sendBtn').disabled = true;
      document.getElementById('latencyBadge').textContent = 'Reviewing stay preferences...';

      try {
        const t0 = performance.now();
        const res = await fetch('/api/stays/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message: msg,
            guest_name: name,
            guest_email: guestEmail,
            guest_phone: guestPhone,
            property_id: PROP_ID,
            history: CHAT_HISTORY.slice(-8)
          })
        });
        const data = await res.json();
        CHAT_HISTORY.push({ role: 'user', content: msg });
        if (data.reply) {
          CHAT_HISTORY.push({ role: 'assistant', content: data.reply });
        }
        const elapsed = Math.round(performance.now() - t0);
        const intentLabel = ((data.decision && data.decision.intent) || 'room_booking').replace(/_/g, ' ');
        const sage2Eval = data.decision?.evaluator || 'sage2';
        const jevSummary = (data.jev && data.jev.decision_label)
          ? ` · Jev: ${data.jev.decision_label} (${data.jev.latency_ms || 95}ms)`
          : '';
        document.getElementById('latencyBadge').textContent = `Sage2 (${sage2Eval}): ${intentLabel} (${data.decision?.latency_ms || 120}ms)${jevSummary} · Turnaround: ${elapsed}ms`;
        if (data.journey_step) {
          document.getElementById('durableStateBadge').innerHTML = `<span class="inline-block w-1.5 h-1.5 rounded-full bg-indigo-600 mr-1.5"></span>Stage: ${escapeHtml(formatJourneyStep(data.journey_step))}`;
        }

        updateSage2Drawer(data.decision, data.journey_step, data.case_id, data.sla_minutes, data.requires_approval, data.jev);

        const slots = data.decision?.extracted_slots || {};
        const slotKeys = Object.keys(slots);
        let slotsHtml = '';
        if (slotKeys.length > 0) {
          const slotBadges = slotKeys.map(k => `
            <span class="inline-flex items-center space-x-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-[#FAFAFA] border border-[#E0E0E0] text-[#111111] shadow-xs">
              <span class="text-neutral-700 uppercase tracking-wider text-[9px] font-bold">${escapeHtml(k)}:</span>
              <strong class="font-extrabold text-[#111111]">${escapeHtml(slots[k])}</strong>
            </span>
          `).join('');
          slotsHtml = `
            <div class="mb-3 p-3 bg-white border border-[#EBEBEB] rounded-xl shadow-xs">
              <div class="flex items-center justify-between mb-2">
                <div class="flex items-center space-x-1.5 text-xs font-bold text-[#111111]">
                  <i class="fa-solid fa-bell-concierge text-[#FF385C]"></i>
                  <span>Live Stay Preferences</span>
                </div>
                <span class="text-[9px] font-mono-tech font-bold text-emerald-950 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200 flex items-center">
                  <i class="fa-solid fa-bolt mr-1 text-[8px]"></i>${data.decision.latency_ms || 120}ms
                </span>
              </div>
              <div class="flex items-center flex-wrap gap-1.5">
                ${slotBadges}
              </div>
            </div>
          `;
        }

        container.innerHTML += `
          <div class="flex items-start space-x-3">
            <div class="w-7 h-7 rounded-full bg-[#FF385C] text-white flex items-center justify-center text-[10px] font-bold shrink-0">
              ${escapeHtml(ACTIVE_HOTEL_MONOGRAM)}
            </div>
            <div class="bg-[#F7F7F7] border border-[#EBEBEB] p-3.5 rounded-2xl max-w-md text-[#111111] leading-relaxed">
              ${slotsHtml}
              <div class="text-xs leading-relaxed space-y-1.5">${formatConciergeReply(data.reply)}</div>
              ${data.requires_approval ? `
                <div class="mt-2.5 pt-2 border-t border-[#EBEBEB] space-y-1">
                  <div class="flex items-center justify-between text-[11px] font-bold text-amber-950 bg-amber-100/90 px-2.5 py-1.5 rounded-xl border border-amber-300">
                    <div class="flex items-center space-x-1.5">
                      <i class="fa-solid fa-shield-halved text-amber-700"></i>
                      <span>Tier Escalation: General Manager Sign-off</span>
                    </div>
                    <span class="text-[10px] bg-amber-200/80 text-amber-950 px-2 py-0.5 rounded-full flex items-center"><i class="fa-solid fa-clock text-amber-800 mr-1 text-[9px]"></i>${data.sla_minutes || 15}m SLA Active</span>
                  </div>
                  <p class="text-[10px] text-neutral-700 pl-1">Durable Case: <code class="font-mono-tech text-[#111111]">${escapeHtml(data.case_id)}</code> · Stage: <strong class="text-[#111111]">${escapeHtml(formatJourneyStep(data.journey_step))}</strong></p>
                </div>
              ` : ((data.decision?.extracted_slots?.Transfer || data.decision?.intent === 'airport_shuttle') ? `
                <div class="mt-2 pt-2 border-t border-[#EBEBEB] flex items-center space-x-1.5 text-[10px] text-emerald-800 font-semibold">
                  <i class="fa-solid fa-circle-check text-emerald-600"></i>
                  <span>Direct Guest Benefit Confirmed · Free Airport Chauffeur Pickup</span>
                </div>
              ` : '')}
            </div>
          </div>
        `;
        container.scrollTop = container.scrollHeight;
      } catch (err) {
        console.error(err);
      } finally {
        document.getElementById('sendBtn').disabled = false;
      }
    }

    function formatConciergeReply(text) {
      if (!text) return '';
      return text
        .split('&').join('&amp;')
        .split('<').join('&lt;')
        .split('>').join('&gt;')
        .replace(/\\*\\*(.*?)\\*\\*/g, '<strong>$1</strong>')
        .replace(/\\n\\n/g, '<div class="h-2"></div>')
        .replace(/\\n/g, '<br>');
    }

    function openLandingFindStayModal() {
      const dlg = document.getElementById('landingFindStayDialog');
      const shortcutBox = document.getElementById('landingRecentStayShortcut');
      const shortcutLabel = document.getElementById('landingRecentStayLabel');
      const shortcutLink = document.getElementById('landingRecentStayLink');
      try {
        const lastRef = localStorage.getItem('last_stay_ref_' + PROP_ID);
        if (lastRef && shortcutBox && shortcutLink && shortcutLabel) {
          shortcutLabel.textContent = `Booking #${lastRef}`;
          shortcutLink.href = `/hotel/__PROPERTY_SLUG__/guest?ref=${encodeURIComponent(lastRef)}`;
          shortcutBox.classList.remove('hidden');
          const qInput = document.getElementById('landingLookupQueryInput');
          if (qInput && !qInput.value) qInput.value = lastRef;
        }
      } catch (_e) {}
      if (dlg && typeof dlg.showModal === 'function') dlg.showModal();
    }

    function closeLandingFindStayModal() {
      const dlg = document.getElementById('landingFindStayDialog');
      if (dlg) dlg.close();
    }

    async function submitLandingStayLookup() {
      const query = (document.getElementById('landingLookupQueryInput')?.value || '').trim();
      const lastName = (document.getElementById('landingLookupLastNameInput')?.value || '').trim();
      const resultsBox = document.getElementById('landingLookupResults');
      const btn = document.getElementById('landingLookupSubmitBtn');
      if (!query || !resultsBox) return;

      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i><span>Searching Reservations...</span>';
      }
      resultsBox.innerHTML = '';

      try {
        const res = await fetch(`/api/properties/${encodeURIComponent(PROP_ID)}/stays/lookup`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query, last_name: lastName || null })
        });
        const data = await res.json();
        if (!res.ok) {
          resultsBox.innerHTML = `<div class="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-xs">${escapeHtml(data.detail || 'Could not locate reservation.')}</div>`;
          return;
        }
        const matches = data.matches || [];
        if (matches.length === 0) {
          resultsBox.innerHTML = '<div class="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs">No matching stay found for your details. Check your confirmation code or include your surname.</div>';
          return;
        }
        resultsBox.innerHTML = matches.map(m => `
          <div class="p-3.5 rounded-2xl border border-[#EBEBEB] bg-[#FAFAFA] space-y-2">
            <div class="flex items-start justify-between gap-2">
              <div>
                <div class="text-xs font-extrabold text-[#111111]">${escapeHtml(m.guest_name)}</div>
                <div class="text-[11px] font-mono font-bold text-[#FF385C]">${escapeHtml(m.ota_confirmation_no)}${m.assigned_room_number ? ` &bull; Room ${escapeHtml(m.assigned_room_number)}` : ''}</div>
              </div>
              <span class="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-900 text-[10px] font-bold whitespace-nowrap">${escapeHtml(m.stage_label || m.processing_status)}</span>
            </div>
            <div class="text-[11px] text-neutral-700">${escapeHtml(m.room_type_name || 'Suite')} &bull; ${escapeHtml(m.check_in_date || '')} to ${escapeHtml(m.check_out_date || '')}</div>
            <div class="flex flex-wrap gap-2 pt-1">
              <a href="${escapeHtml(m.resume_url)}" onclick="try{localStorage.setItem('last_stay_ref_'+PROP_ID,'${escapeHtml(m.ota_confirmation_no)}')}catch(_e){}" class="flex-1 py-2 px-3 rounded-xl bg-[#FF385C] hover:bg-[#E00B41] text-white text-xs font-bold text-center whitespace-nowrap">
                ${escapeHtml(m.next_action_label || 'Open Stay Portal')} &rarr;
              </a>
              ${m.processing_status === 'awaiting_payment' || m.processing_status === 'pending' ? `
                <a href="${escapeHtml(m.checkout_url)}" class="py-2 px-3 rounded-xl border border-[#111111] text-[#111111] text-xs font-bold text-center whitespace-nowrap">Pay Deposit</a>
              ` : ''}
            </div>
          </div>
        `).join('');
      } catch (err) {
        resultsBox.innerHTML = `<div class="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-xs">${escapeHtml(err.message)}</div>`;
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = '<i class="fa-solid fa-magnifying-glass text-[#FF385C]"></i><span>Locate My Reservation</span>';
        }
      }
    }

    // Progressive enhancement fallback for <dialog closedby="any"> light dismiss
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
        dialog.addEventListener('click', (e) => {
          if (e.target === dialog) dialog.close();
        });
      }
    }

    // Keyboard navigation for Ring / Folio stage when not typing in an input
    document.addEventListener('keydown', (e) => {
      const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (e.key === 'ArrowRight') {
        toggleAutoOrbit(false);
        stepAtelierEdition(1);
      } else if (e.key === 'ArrowLeft') {
        toggleAutoOrbit(false);
        stepAtelierEdition(-1);
      }
    });

    initLanding();
  </script>
</body>
</html>
"""


def build_hotel_landing_html(
    property_id: str = "prop_khotels_entebbe",
    momo_merchant_code: str = "619420",
    airtel_merchant_code: str = "KHOTELS",
) -> str:
    """Assemble and return the ORIKA-inspired luxury hotel homepage HTML."""
    import urllib.parse
    from app.hotel_views import get_property_slug

    prop_slug = get_property_slug(property_id)
    raw = _LANDING_HTML_PART1 + _LANDING_HTML_PART2 + _LANDING_HTML_PART3
    rendered = (
        raw.replace("__PROPERTY_ID__", str(property_id))
        .replace("__PROPERTY_SLUG__", str(prop_slug))
        .replace("__MOMO_CODE__", str(momo_merchant_code))
        .replace("__AIRTEL_CODE__", str(airtel_merchant_code))
    )

    if property_id != "prop_khotels_entebbe":
        is_josire = property_id == "prop_josire_residence" or prop_slug == "josire-residence"
        prop_name = "Josire Residence" if is_josire else prop_slug.replace("-", " ").title()
        prop_addr = "Plot 8, Bugonga Hill, Entebbe, Uganda" if is_josire else "Entebbe, Uganda"
        prop_tagline = "Private Boutique Guest House &amp; Sanctuary" if is_josire else "Boutique Hospitality &amp; Direct Concierge"
        prop_short_loc = f"{prop_name} (Entebbe)"
        prop_wa_digits = "256701288900" if is_josire else "256700000000"
        prop_concierge = "Alice Namubiru"
        hero_img = "https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=1200&q=80"
        room_std_img = "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=1200&q=80"
        room_ste_img = "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=1200&q=80"
        room_lake_img = "https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=1200&q=80"
        room_jr_img = "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=1200&q=80"
        dining_img = "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=1200&q=80"
        wellness_gym_img = "https://images.unsplash.com/photo-1534438327276-14e5300c3a48?auto=format&fit=crop&w=1200&q=80"
        wellness_steam_img = "https://images.unsplash.com/photo-1540555700478-4be289fbecef?auto=format&fit=crop&w=1200&q=80"
        wellness_massage_img = "https://images.unsplash.com/photo-1544161515-4ab6ce6db874?auto=format&fit=crop&w=1200&q=80"
        wellness_pool_img = "https://images.unsplash.com/photo-1571896349842-33c89424de2d?auto=format&fit=crop&w=1200&q=80"
        room_bath_img = "https://images.unsplash.com/photo-1584622650111-993a426fbf0a?auto=format&fit=crop&w=1200&q=80"
        conf_img = "https://images.unsplash.com/photo-1497366216548-37526070297c?auto=format&fit=crop&w=1200&q=80"

        try:
            from app.db import get_session
            from app.hotel_models import HotelPropertyConfigORM, PropertyORM

            with get_session() as session:
                p_row = session.get(PropertyORM, property_id)
                if p_row:
                    if p_row.name:
                        prop_name = p_row.name
                        prop_short_loc = f"{prop_name} (Entebbe)"
                    if p_row.address:
                        prop_addr = p_row.address
                cfg_row = (
                    session.query(HotelPropertyConfigORM)
                    .filter(HotelPropertyConfigORM.property_id == property_id)
                    .first()
                )
                if cfg_row:
                    if cfg_row.hero_image_url and "khotels.ug" not in cfg_row.hero_image_url:
                        hero_img = cfg_row.hero_image_url
                    if cfg_row.room_image_url and "khotels.ug" not in cfg_row.room_image_url:
                        room_std_img = cfg_row.room_image_url
                    if cfg_row.dining_image_url and "khotels.ug" not in cfg_row.dining_image_url:
                        dining_img = cfg_row.dining_image_url
                    if cfg_row.whatsapp_number:
                        digits = "".join(ch for ch in cfg_row.whatsapp_number if ch.isdigit())
                        if digits:
                            prop_wa_digits = digits
        except Exception:
            pass

        from app.settings import get_settings

        wa_text = urllib.parse.quote(f"Hello {prop_name} Concierge, I am checking availability for a suite.")
        public_root = (get_settings().PUBLIC_BASE_URL or "https://codetales.co").rstrip("/")
        guest_qr_target = urllib.parse.quote(f"{public_root}/hotel/{prop_slug}/guest", safe="")
        media_replacements = (
            ("https://khotels.ug/images/classic-room-images/classic-lake-suite-10-k-hotels-entebbe-uganda.webp", room_lake_img),
            ("https://khotels.ug/images/all-images/classic-twin-room-2-k-hotels-entebbe-uganda.webp", room_std_img),
            ("https://khotels.ug/images/all-images/classic-suite-2-room-compressor.webp", room_ste_img),
            ("https://khotels.ug/images/all-images/junior-lake-suite-studio-compressor.webp", room_jr_img),
            ("https://khotels.ug/images/all-images/room-image.webp", room_std_img),
            ("https://khotels.ug/images/all-images/room4.webp", room_bath_img),
            ("https://khotels.ug/images/all-images/lakeview-image.webp", hero_img),
            ("https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80", wellness_pool_img),
            ("https://khotels.ug/images/all-images/conference-hall-841.webp", conf_img),
            ("https://khotels.ug/images/all-images/dinning.webp", dining_img),
            ("https://khotels.ug/images/all-images/gym.webp", wellness_gym_img),
            ("https://khotels.ug/images/all-images/steam.webp", wellness_steam_img),
            ("https://khotels.ug/images/all-images/massage.webp", wellness_massage_img),
        )
        for old_url, new_url in media_replacements:
            rendered = rendered.replace(old_url, new_url)

        brand_replacements = (
            ("https%3A%2F%2Fkhotels.ug%2Fhotel%2Fguest", guest_qr_target),
            ("phone=256772000000&amp;text=Hello%20KHotels%20Concierge%2C%20I%20am%20checking%20availability%20for%20a%20suite.", f"phone={prop_wa_digits}&amp;text={wa_text}"),
            ("Plot 12, Circular Road, Entebbe, Uganda", prop_addr),
            ("KHotels Entebbe (Lake Victoria)", prop_short_loc),
            ("KHotels Entebbe — Boutique Lakefront Luxury", f"{prop_name} — {prop_tagline}"),
            ("Boutique Lakefront Luxury &amp; Direct Concierge Reservations.", f"{prop_tagline} &amp; Direct Concierge Reservations."),
            ("KHotels Entebbe Staging Nights", f"{prop_name} Staging Nights"),
            ("on desk today at KHotels Entebbe.", f"on desk today at {prop_name} ({prop_addr})."),
            ("KHotels Entebbe", prop_name),
            ("KHotels 24/7 Modern Fitness Gym", f"{prop_name} 24/7 Fitness Gym"),
            ("KHotels Eucalyptus Herbal Steam Room", f"{prop_name} Herbal Steam Room"),
            ("KHotels 15-Minute Welcome Foot Reflexology", f"{prop_name} Welcome Foot Reflexology"),
            ("KHotels Lakeside Swimming Pool and Sundeck", f"{prop_name} Pool and Sanctuary Sundeck"),
            ("ACTIVE_HOTEL_NAME = \"KHotels Entebbe\"", f"ACTIVE_HOTEL_NAME = \"{prop_name}\""),
            ("Schedule 1: KHotels Entebbe Staging Folio", f"Schedule 1: {prop_name} Staging Folio"),
            ("KHOTELS&reg;", f"{prop_name.upper()}&reg;"),
            ("KHOTELS OFFICIAL BOOKING", f"{prop_name.upper()} OFFICIAL BOOKING"),
            ("roomId: 'room_khotels_", f"roomId: '{property_id}_room_khotels_"),
            ("Victoria Conference Hall", "Conference & Event Space"),
        )
        for old_txt, new_txt in brand_replacements:
            rendered = rendered.replace(old_txt, new_txt)

    return rendered
