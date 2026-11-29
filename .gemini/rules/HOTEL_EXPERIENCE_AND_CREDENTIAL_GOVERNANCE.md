# Hotel AI Experience, Credentials, and Design System Governance

This rule governs the development and AI agent behavior for KHotels Entebbe, Kampala Serena Hotel, and the Multi-Property Hospitality Fleet.

---

## 1. Professional Credentials & API Key Governance (Sage2, Jev, Resend, Stripe, Maps)

1. **Zero Hardcoded Secrets**:
   - Never commit or hardcode API keys, tokens, or webhook secrets in source code, templates, or git repositories.
   - All external keys must be declared as fields on `app.settings.Settings` using Pydantic `SecretStr`.
2. **Environment & Deployment Isolation**:
   - In production (`ENVIRONMENT=production`), all secrets are injected from **Google Cloud Secret Manager** or KMS into container environment variables.
   - Any missing production key MUST fail fast at container boot via `Settings.validate_production_invariants()`, preventing silent transaction failures.
3. **Graceful Multi-Tier Fallbacks (Local Dev / Sandbox)**:
   - For decision classifiers and extractors (Levanto Sage2, Jev System One):
     1. Primary: Streaming live API (`api.levanto.ai` or `api.typesafe.ai`).
     2. Secondary: Fast Gemini Flash / Vertex AI classifier.
     3. Tertiary: Deterministic local `MockDecisionAdapter` (guarantees tests and offline development run with zero external network dependencies).

---

## 2. Airbnb Design Language System (DLS) & UI/UX Standards

All guest-facing portals (`/hotel/{slug}/guest`), Ops Cockpit (`/hotel/ops`), and chat drawers MUST conform to canonical Airbnb DLS conventions:
1. **Brand Accents & Palette**:
   - Primary Airbnb Cereal Coral: `#FF385C` (Hover: `#E00B41`, Soft Tint: `bg-rose-50/80`).
   - Charcoal Headings: `#222222`.
   - Subtle Secondary Body: `#717171`.
   - Structural Hairline Dividers: `#EBEBEB` and `#DDDDDD`.
2. **Component Geometry & Typography**:
   - Fluid modern curvature: `rounded-2xl` (16px) or `rounded-3xl` (24px) for cards, modals, and slide-overs.
   - Pills & Badges: `rounded-full text-[10px] uppercase font-bold tracking-wider px-2.5 py-0.5`.
   - Shadowing: Soft diffuse elevation (`shadow-[0_6px_20px_rgba(0,0,0,0.08)]`), avoiding harsh, dark borders.
3. **Micro-Interactions & Responsiveness**:
   - Touch targets must be at least 44x44px.
   - As-you-type streaming micro-insights (Sage2 / Jev) render as animated status pills above inputs.
   - Mobile drawers must support fluid open/close slide-overs and 1-tap WhatsApp deep links (`https://api.whatsapp.com/send?phone=...`).

---

## 3. Hospitality Concession Stacking & Re-Escalation Governance

When interacting with guests in multi-turn conversations:
1. **Exploratory Inquiries (No Escalation)**:
   - Queries regarding room categories, published rates, airport shuttle times, dining menus, or amenities MUST be answered immediately by the concierge with published facts without triggering manager escalation.
2. **Initial Concession Inquiries (15-Minute SLA Gate)**:
   - Explicit concession requests (discounts, waivers, multi-room group rates) escalate to Tier 1 (Reservations Manager / Director) with an active 15-minute SLA clock.
3. **Concession Stacking & Re-Escalation**:
   - When a guest returns to the chat with an existing approval on record but requests **additional concessions** (e.g., asking for an additional suite upgrade, higher discount, or comped meals on top of their approved rate):
     - The AI concierge must acknowledge the existing approval on file.
     - The AI concierge must NOT repeat a canned approval message.
     - The stacked request must be elevated to **Tier 2 (General Manager Mr. Kash)** under a fresh 15-minute SLA clock for bundled commercial evaluation.
4. **Routine Questions on Approved Cases**:
   - If a guest with an approved concession asks an informational question (*"What time is check-in?"*), answer the question directly AND append a gentle reminder that their approved terms and deposit link are ready.

---

## 4. Anti-AI Cliché & Zero Unicode Emoji Governance

To preserve luxury boutique hospitality standards (e.g., KHotels Entebbe, Kampala Serena Hotel, Airbnb DLS) and eliminate cheap, generic, or cartoonish AI styling:

1. **Strict Prohibition of Raw Unicode Emojis**:
   - Zero raw Unicode emojis in source code (`.py`, `.html`, `.js`), database records, system prompts, API payloads, or client chat text (e.g., no raw robot, speech bubble, lightning, bell, door, baby, fork/knife, book, tools, star, flame, stopwatch, siren, plate, car, sprout, or glass emojis).
   - Use professional vector iconography strictly: **FontAwesome 6 glyphs** (`<i class="fa-solid fa-..."></i>`) or SVG vector lines with luxury muted palettes (Charcoal `#222222`, Muted Slate `#717171`, Airbnb Coral `#FF385C`, Emerald `#059669`).
   - For ratings, render vector stars (`<i class="fa-solid fa-star text-amber-400"></i>`), never Unicode emoji characters.

2. **Zero Generic AI Styling or Chatbot Clichés**:
   - Never use neon purple gradients, sparkles, glowing rainbow borders, robot avatars, "AI Assistant" badges, or typical generative chatbot tropes.
   - All interactions must represent named, authenticated hospitality professionals (Chef Emmanuel Kato, Grace Nakato, Godfrey Mukasa, Samuel Mugisha, Alice Namubiru, GM Mr. Kash) with clean hotel staff avatars, role badges, and status micro-dots.
   - UI controls must follow quiet luxury: 24px rounded corners, liquid frosted glassmorphism (`backdrop-filter: blur(28px)`), and subtle hairline dividers (`#EBEBEB`).

3. **Assistant Communication Discipline**:
   - The coding assistant MUST NEVER use Unicode emojis in chat responses, lists, proposals, or status updates to the user. Always use clean GitHub-style Markdown text formatting and bullet points.

---

## 5. Responsive Viewport, Glassmorphism Contrast, and Layout Density Governance

To prevent UI cramping, washed-out text, and mobile-only desktop rendering across all guest-facing and ops views:

1. **Fluid Responsive Viewport Breakpoints (No Mobile-Only Traps on Desktop)**:
   - Never restrict a full-page experience to a fixed mobile-only width (e.g. `max-w-xl` / 576px) on desktop viewports.
   - Use responsive multi-tier containers: `max-w-6xl mx-auto px-4 sm:px-6`. On displays >=768px (`md:`), always render the clean 2-column layout (`md:grid md:grid-cols-12 md:gap-6 lg:gap-8`) with `md:col-span-5` (identity/host status) and `md:col-span-7` (interactive workflows) rather than delaying multi-column layout until `lg:` (1024px+). This prevents tablets, iPad split screens, and laptop windows from collapsing into an endless single-column 15-card stack.
2. **Horizontal Density Budget & No Overcrowded Flex Rows**:
   - Never place a descriptive label, 3 or more button pills, and a staff status badge on a single un-wrapped flex row.
   - Rows with mode buttons, tabs, or badges must use responsive stacking: `flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5`, or grid-based wrapping (`grid grid-cols-2 sm:grid-cols-4 gap-1.5`).
3. **WCAG AA Glassmorphism Contrast Floor & Content-First Surface (Zero Harsh 3D Pop)**:
   - Cards must NEVER pop up in harsh pseudo-3D or compete with actual content. Strictly prohibit heavy 20px+ drop shadows (`0 20px 48px`) and skeuomorphic specular bevels (`inset 0 1px 0 rgba(255, 255, 255, 0.90)`).
   - Use high-opacity frosted glass (`background: rgba(255, 255, 255, 0.90)`) with soft ambient diffusion (`box-shadow: 0 4px 18px -2px rgba(0, 0, 0, 0.07)`). This provides a calm, glare-free, paper-like reading canvas so the content is the hero.
   - Secondary body text on cards must NEVER use washed-out muted gray (`#717171`) over low-opacity glass. Use high-contrast typography: Headings `#111111`, body text `text-neutral-700` or `text-neutral-600 font-medium`, and helper labels `text-neutral-700 font-semibold uppercase`.
   - Sub-cards and inputs must use clean, flat surfaces (`background: rgba(248, 249, 250, 0.85)` or `#FFFFFF`) with subtle 1px hairline borders (`#E5E7EB`), never nesting translucent 3D glass inside glass.
   - Badges on glass must use solid or semi-opaque backings (`bg-emerald-100/90 text-emerald-950 font-bold`).
4. **Sticky Header Scrim Depth (Zero Scroll Bleed Vibration)**:
   - Sticky navigation headers over scrolling glass content must use a calibrated minimum 85% opacity scrim (`bg-white/85 backdrop-blur-xl border-b border-black/5 shadow-2xs`) to prevent underlying cards, inputs, and colored buttons from bleeding through and causing visual vibration.
5. **Touch Targets & Grid Uniformity**:
   - Multi-option chips and poll buttons must provide minimum 44px touch targets (`min-h-[44px]`) and uniform grid heights to prevent jagged, misaligned buttons on responsive wrapping.
6. **Strict Two-Mode Lifecycle Progressive Disclosure**:
   - Pre-arrival check-in forms (passport upload, flight arrival ETA, payment guarantee rail) and in-house resident tools (incidentals folio ledger, room readiness turnaround, in-room dining menus) must never render simultaneously.
   - Incoming travelers (`pre_arrival`) only see pre-arrival forms; all personal balances ($91.00) and room clean trackers are hidden by default.
   - Completing digital check-in or 2FA room verification immediately flips the view to the in-stay companion (`resident`), revealing folio settlement and service order dispatch with zero full-page reload.
   - Abandonment win-back cards must never appear for guests with an active, confirmed reservation.
7. **Property Fleet Tenant Media Isolation**:
   - Every theme visual customization (page background wallpaper, hero suite banner, property badge, concierge WhatsApp hotline) must be strictly isolated and scoped to the active hotel property ID (`prop_khotels_entebbe`, `prop_serena_kampala`, `prop_chobe_safari_lodge`).
   - Persistent settings must be written to `hotel_property_configs` via `PUT /api/properties/{property_id}/settings` and client-side caching must be property-scoped (`guest_theme_bg_${PROP_ID}`, `guest_theme_hero_${PROP_ID}`) to guarantee zero cross-tenant media leaks.
8. **Enclosure Integrity & Zero Stray DOM Bleed**:
   - All dynamic text, operational tags, and staff inspector notes must reside strictly inside fully closed semantic card containers (`.dls-card`, `.glass-subcard`). Never render raw uncarded text directly against translucent or image wallpapers.

---

## 6. Dynamic Multi-Department SLA Dispatch Governance

When guests dispatch in-room requests or chat with dedicated staff from the Guest PWA:
1. **Dynamic Persona & Role Mapping**:
   - Every action button and countdown timer must dynamically reflect the active department specialist:
     - Culinary / In-Room Dining: Chef Emmanuel Kato (`Executive Kitchen & F&B`, 10m SLA)
     - Housekeeping / Amenities: Grace Nakato (`Executive Housekeeping`, 10m SLA)
     - Airport Transport / Chauffeur: Godfrey Mukasa (`Airport Logistics & Chauffeur`, 15m SLA)
     - Front Desk / Concierge: Alice Namubiru (`Front Office Reception & Concierge`, 5m SLA)
2. **Zero Generic Overwrites**:
   - Dispatching a chauffeur transfer must NEVER trigger or display kitchen culinary messages, and vice versa.
   - Timers must dynamically render the assigned specialist's name, role, live animated countdown bar, Flight Radar status (for transport), and automated delay escalation notice without flickering or hardcoded text overwrites.
