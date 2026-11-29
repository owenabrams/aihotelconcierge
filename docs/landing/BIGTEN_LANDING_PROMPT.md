# Big Ten Safaris — landing page build prompt

This is the implementation brief for the Big Ten Safaris cinematic landing page
that sits in front of Zuri (the planning agent) in the client portal. It follows
the format of Meng To's Kage `PROMPT.md` (a portable, reproducible spec), but the
premise is deliberately different: Kage is a procedural night temple; this page is
**photo- and video-led daytime Africa with a live Three.js atmosphere layer**.

Placeholder content (guide names, review quotes, statistics) is realistic but
synthetic and lives in one file (`src/landing/landingContent.ts`) so the real
Big Ten material can replace it without touching components.

## Experience

- A single continuous scroll, chaptered by Big Ten's real geography, with Uganda
  first. Zuri is the destination of the scroll, not a separate page.
- A fixed full-viewport Three.js canvas is the environmental layer: a procedural
  savannah horizon (dark terrain silhouette, acacia treeline sprites), a sky dome
  whose colour grades from **dawn haze → golden hour → dusk** as scroll progress
  moves 0 → 1, a soft sun disc with a sprite glow (no postprocessing pass; grain
  and vignette are CSS overlays), drifting dust / grass-seed particles, and two or
  three small hot-air balloons that slowly rise and drift (from the client's own
  Serengeti balloon footage).
- Pointer parallax across the canvas and foreground layers on fine-pointer
  devices only. A custom cursor only on fine-pointer devices.
- Photo plates from `/client/landing/*.webp` are editorial chapter cards. Each
  active chapter pins an alpha-cut / masked foreground band (grass, acacia branch,
  elephant silhouette rendered as CSS masks or SVG) at the bottom of the viewport,
  arriving at full opacity, holding, then fading and blurring on handoff.
- Palette: bone `#F4EBDD`, savannah amber `#D9A441`, ember `#C2461E`, deep forest
  `#12261C`, Nile teal `#1E6F6B`, night charcoal `#0F1412`. Typography: one serif
  display face for headlines (the portal's existing `serif` class), one humanist
  sans for body; small technical labels (chapter numbers, coordinates, altitude,
  distance) in uppercase tracked caps.

## Layout (chapters)

1. **Hero** — looping muted balloon video (`hero-balloon-wide.mp4` desktop,
   `hero-balloon-portrait.mp4` mobile, posters as fallback), Big Ten logo large and
   centred, shrinking into the top-left of the fixed header on scroll. Headline
   *"Ten journeys. One Africa."* Sub-line in first person. Primary CTA **Plan my
   safari with Zuri**. Secondary **Explore Uganda** (anchors to chapter 2). A thin
   chapter rail on the right (desktop) lists 01–08 and highlights the active one.
2. **Uganda — Gorilla Land** — Bwindi gorillas, Kibale chimpanzees, Queen Elizabeth
   / Kazinga Channel, Murchison Falls and Ziwa rhinos (from the 14-day itinerary).
   Card CTA: *Ask Zuri about gorilla permits and timing*.
3. **Uganda — Beyond the game drive** — Rwenzori glaciers and boardwalks, Nile
   white-water rafting at Jinja, crater lakes near Fort Portal, Lake Bunyonyi.
   This chapter is the differentiator: nobody else sells Uganda like this.
4. **The Great Plains** — Kenya and Tanzania: Mara river crossing, Serengeti
   cheetahs and lions, Ngorongoro, Tarangire baobabs (from the 11-day Tanzania +
   Zanzibar itinerary).
5. **Desert & Ocean** — Namibia's Sossusvlei dunes, Skeleton Coast and desert
   elephants; Zanzibar's Stone Town and Nungwi (from the Namibia itinerary).
6. **Rwanda** — Volcanoes National Park gorillas, Nyungwe chimps and canopy walk,
   Kigali (from the Rwanda itinerary).
7. **Our people** — first-person guide stories with portraits (placeholder portraits
   are initials in a circle, not stock faces), curated Google-style reviews with
   star ratings, and honest numbers ("Since 2009 · 1,900+ travellers · 4.9 ★").
8. **Zuri** — the closing chapter *is* the conversation entry: a dusk sky, the Zuri
   orb, a short explanation of what Zuri does (asks what you want to see, how you
   travel, what to avoid, then drafts a private itinerary and a real quote), three
   suggested opening questions as chips, and the primary CTA. Footer with contact,
   Instagram link, and the small print.

## Zuri embedding (three touchpoints, same page)

- **Hero CTA and closing CTA** open a lightweight "Start with Zuri" sheet on top of
  the landing (name, email, party size, optional "tell Zuri what you're dreaming
  of"). Submitting creates the case through the existing `createCase` API and
  hands off to the existing discovery form + chat drawer flow. No page load.
- **Contextual chips on chapter cards** ("Ask Zuri about gorilla permits and
  timing") open the same sheet with the message pre-filled, so the first Zuri turn
  is already relevant to what the visitor was looking at.
- **Resume** ("Already planning with us?") reuses the portal's existing resume /
  magic-link flow.

## Motion

- Reveal headings word by word; reveal supporting elements individually with
  small staggered delays, driven by `IntersectionObserver`.
- Slow, eased chapter transitions; the camera target (sun height, haze density,
  balloon drift) interpolates towards per-chapter values — never a hard cut.
- Foreground bands parallax slightly against the canvas on pointer move.
- `prefers-reduced-motion`: no video autoplay (poster instead), no particle
  animation, no word-by-word reveal, no parallax; the full reading experience
  remains intact with the sky held at golden hour.

## Interaction and quality

- Semantic landmarks (`header`, `main`, `section[aria-labelledby]`, `footer`),
  keyboard-reachable CTAs and chips, visible focus rings, `alt` text on every
  plate, and a skip link to the Zuri CTA.
- Working anchor navigation; a compact mobile menu.
- Three.js is lazy-loaded (`React.lazy` + dynamic import) only when the landing
  view mounts, so the customer journey bundle is unaffected. Cap `devicePixelRatio`
  at 1.5, halve particle counts below 768px, pause the render loop when the tab is
  hidden or the canvas is off-screen, and dispose on unmount.
- Assets are local under `public/landing/` with relative `/client/landing/...`
  URLs (the portal is served under `/client/`). No remote fonts, trackers, or
  analytics.
- Avoid glassmorphism, heavy glow, decorative motion without narrative purpose,
  and stock-photo captions that read like a directory listing. Copy is first
  person ("We found this…"), specific, and short.
- Verify at desktop (1440×900) and mobile (390×844): no horizontal overflow, no
  console errors, all assets load, one complete scroll + CTA + sheet + hand-off
  into Zuri works end to end.
