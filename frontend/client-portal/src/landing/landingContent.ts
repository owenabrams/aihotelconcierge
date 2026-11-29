/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * ============================================================================
 * SYNTHETIC PLACEHOLDER CONTENT — NOT REAL BIG TEN SAFARIS MATERIAL
 * ============================================================================
 * Every guide name, guide quote, reviewer name, review quote, and specific
 * traveller statistic in this file is a realistic *placeholder* invented for
 * this build, clearly labelled below at each declaration. None of it should
 * be treated as fact about a real Big Ten Safaris employee or client. Swap
 * these arrays for the outfitter's real material — the components in this
 * folder (`LandingPage.tsx`, `LandingScene.tsx`, `StartWithZuriSheet.tsx`)
 * read only from the shapes exported here, so editing this file is enough;
 * no component changes are required to ship real content.
 *
 * The chapter/geography facts (park names, itinerary stops, the "from
 * US$3,200" headline figure) are drawn from the outfitter's real 14-day
 * Uganda, 11-day Tanzania + Zanzibar, 11-day Namibia, and Rwanda itineraries
 * supplied for this build — those are kept accurate. No other specific
 * price, date, or duration beyond what was supplied is invented here.
 *
 * See docs/landing/BIGTEN_LANDING_PROMPT.md for the full brief this file
 * implements.
 */

const LANDING_BASE = "/client/landing";

/** One editorial photo plate, always with a real `alt` description (never a
 *  caption that reads like a stock-photo directory entry). `src800` is the
 *  mobile/`srcset` candidate; `src1600` is the desktop-resolution plate. */
export type LandingImage = {
  src800: string;
  src1600: string;
  alt: string;
};

function img(basename: string, alt: string): LandingImage {
  return {
    src800: `${LANDING_BASE}/${basename}-800.webp`,
    src1600: `${LANDING_BASE}/${basename}.webp`,
    alt,
  };
}

/** A contextual "Ask Zuri about..." chip. Opens the `StartWithZuriSheet`
 *  with `message` pre-filled, so the first Zuri turn is already about
 *  whatever the visitor was just reading. */
export type LandingChip = {
  label: string;
  message: string;
};

export type LandingCard = {
  id: string;
  kicker: string;
  title: string;
  body: string;
  /** Absent only for the two Rwanda cards, for which no dedicated
   *  photography plate was supplied for this build — see the chapter 6
   *  comment below. `LandingPage` renders those as text-forward cards on a
   *  plain chapter-toned surface instead of guessing at a stand-in photo. */
  image?: LandingImage;
  /** Extra thumbnails shown alongside the main plate on richer cards
   *  (e.g. the Rwenzori trek spans several distinct views). Optional. */
  gallery?: LandingImage[];
  chip: LandingChip;
};

export type LandingChapter = {
  id: string;
  /** Two-digit chapter number for the rail, e.g. "02". */
  number: string;
  /** Short label for the chapter rail (desktop) / mobile menu. */
  navLabel: string;
  title: string;
  kicker: string;
  intro: string;
  cards: LandingCard[];
};

// ---------------------------------------------------------------------------
// Chapters 2-6: the geography, Uganda first.
// ---------------------------------------------------------------------------

export const CHAPTERS: LandingChapter[] = [
  {
    id: "uganda-primates",
    number: "02",
    navLabel: "Gorilla Land",
    title: "Uganda — Gorilla Land",
    kicker: "Chapter 02",
    intro:
      "This is where every one of our Uganda trips starts and where most of our travellers say the trip actually began for them: the first morning in Bwindi, before anyone has spoken above a whisper in an hour.",
    cards: [
      {
        id: "bwindi-gorillas",
        kicker: "Bwindi Impenetrable Forest",
        title: "An hour with a gorilla family",
        body:
          "We brief you the night before at the lodge, then it's an early start and a trek that can run anywhere from 45 minutes to half a day depending on where the family moved overnight. When you find them, you get one hour, full stop — we've learned to stop checking watches and just be there.",
        image: img("uganda-poster", "Illustrated Uganda safari poster art with silhouettes of a gorilla, giraffe, and forest canopy"),
        chip: {
          label: "Ask Zuri about gorilla permits and timing",
          message: "I'd like to know more about gorilla trekking permits in Bwindi — availability, timing, and how fit I need to be.",
        },
      },
      {
        id: "murchison-ziwa-kibale",
        kicker: "Kibale · Murchison Falls · Ziwa",
        title: "Chimps, the Nile in flood, and rhinos back from the brink",
        body:
          "Kibale's chimp tracking is looser and louder than gorilla trekking — they move fast through the canopy and you'll spend more time looking up. Then north to Murchison Falls, where the whole Nile forces itself through a 7-metre gap, and Ziwa, Uganda's rhino sanctuary and one of the country's real conservation comebacks. We usually welcome the group back from the forest with a Batwa dance at the lodge — it's become one of our travellers' favourite half-hours of the whole trip.",
        image: img("dancer", "A Batwa community dancer mid-movement, welcoming trekkers back from the forest"),
        chip: {
          label: "Ask Zuri about the Murchison and Kibale route",
          message: "Can you tell me more about combining Kibale chimp tracking with Murchison Falls and the Ziwa rhino sanctuary?",
        },
      },
    ],
  },
  {
    id: "uganda-beyond",
    number: "03",
    navLabel: "Beyond the Game Drive",
    title: "Uganda — Beyond the Game Drive",
    kicker: "Chapter 03",
    intro:
      "Nobody else sells Uganda like this. The Rwenzori are the mountains most people don't know Uganda has, and this stretch — boardwalks, crater lakes, whitewater, and a lake so calm the locals call it Uganda's Switzerland — is the reason our returning travellers keep coming back for a second trip.",
    cards: [
      {
        id: "rwenzori-boardwalk",
        kicker: "Rwenzori foothills",
        title: "Bogs, boardwalks, and the beginning of the climb",
        body:
          "The lower Rwenzori trail moves through afro-montane bog on raised wooden boardwalks before the real climbing starts. It's cold in a way the equator doesn't prepare you for — pack for it and you'll be glad you did.",
        image: img("rwenzori-boardwalk", "Wooden boardwalk trail crossing highland bog in the Rwenzori foothills"),
        chip: {
          label: "Ask Zuri about the Rwenzori trek",
          message: "What does the Rwenzori trek involve — how many days, how hard is it, and what should I pack?",
        },
      },
      {
        id: "rwenzori-summit",
        kicker: "The roof of Uganda",
        title: "Glaciers on the equator, while they still exist",
        body:
          "Few travellers know Uganda has glaciers at all. The Rwenzori's ice fields are retreating fast, so a summit trip here is increasingly a now-or-never proposition. Multi-day trekkers camp at altitude and wake to a sunrise over cloud that most of Africa never sees.",
        image: img("rwenzori-glacier", "Equatorial glacier ice field on the Rwenzori mountains"),
        gallery: [
          img("summit-group", "Three trekkers silhouetted on a rocky Rwenzori summit above the clouds at sunrise"),
          img("summit-clouds", "Sun breaking through cloud over a Rwenzori summit ridge"),
          img("rwenzori-trail-sun", "Sunlit trail through Rwenzori highland vegetation"),
          img("rwenzori-lake", "A still glacial lake in the upper Rwenzori valleys"),
        ],
        chip: {
          label: "Ask Zuri about the Rwenzori summit route",
          message: "How many days does a Rwenzori summit trek take, and what altitude experience do I need beforehand?",
        },
      },
      {
        id: "nile-rafting",
        kicker: "Jinja",
        title: "The Nile decides how your day goes",
        body:
          "Grade 5 rapids on the White Nile out of Jinja, with calmer stretches for anyone who'd rather watch than paddle through them. We run this as an add-on day for groups already doing the Uganda circuit — it's a genuinely different kind of adrenaline from a game drive.",
        image: img("nile-rafting", "Rafters navigating whitewater rapids on the White Nile near Jinja"),
        chip: {
          label: "Ask Zuri about Nile rafting at Jinja",
          message: "Can I add a day of white-water rafting on the Nile at Jinja to my Uganda itinerary?",
        },
      },
      {
        id: "crater-lakes",
        kicker: "Fort Portal",
        title: "A landscape pockmarked with crater lakes",
        body:
          "The Fort Portal crater field is dozens of volcanic lakes, each a slightly different mineral colour, set among tea plantations. It's one of the quieter days on the itinerary — no wildlife checklist, just a very good afternoon.",
        image: img("crater-lake", "A volcanic crater lake near Fort Portal ringed by green hillside"),
        chip: {
          label: "Ask Zuri about the Fort Portal crater lakes",
          message: "Tell me more about visiting the Fort Portal crater lakes — is this a good add-on day?",
        },
      },
      {
        id: "lake-bunyonyi",
        kicker: "Kigezi highlands",
        title: "Uganda's \"Switzerland\", and the end of the Uganda leg",
        body:
          "Lake Bunyonyi is where most of our Uganda trips wind down before flying out or continuing on to Rwanda — terraced hills, dugout canoes, and one of the few lakes in the region safe to swim in. A good place to sit still for a day after Bwindi and the Rwenzori.",
        image: img("lake-bunyonyi", "Terraced green hills surrounding the still waters of Lake Bunyonyi"),
        chip: {
          label: "Ask Zuri about ending the trip at Lake Bunyonyi",
          message: "Can I finish my Uganda trip at Lake Bunyonyi, or use it as a stop en route to Rwanda?",
        },
      },
    ],
  },
  {
    id: "great-plains",
    number: "04",
    navLabel: "The Great Plains",
    title: "The Great Plains",
    kicker: "Chapter 04",
    intro:
      "Kenya and Tanzania, for the safari most people picture when they picture Africa — but there's a right week and a wrong week, and matching your dates to the migration is most of what Zuri is for here. Our Tanzania and Zanzibar itinerary runs from US$3,200 per person for a group of 4-6.",
    cards: [
      {
        id: "migration-crossing",
        kicker: "Serengeti",
        title: "The crossing, if the timing lines up",
        body:
          "The Mara River crossing is the single most requested moment on this itinerary, and the single hardest one to promise — the herds move on their own schedule, not the calendar's. We plan positioning around the likeliest window, then stay flexible once you're on the ground.",
        image: img("migration-crossing", "Wildebeest herd crossing a river during the Serengeti migration"),
        chip: {
          label: "Ask Zuri about migration timing",
          message: "When is the best time to see the Mara River crossing during the migration?",
        },
      },
      {
        id: "cheetah-family",
        kicker: "Serengeti · Ngorongoro",
        title: "Cats, close, without the crowd",
        body:
          "Cheetah sightings on the short-grass plains are some of the best game-viewing on the whole route — our guides know which conservancies keep vehicle numbers down so a sighting doesn't turn into a dozen jeeps in a circle.",
        image: img("cheetah-family", "A cheetah with cubs resting on the open Serengeti plains"),
        chip: {
          label: "Ask Zuri about big-cat sightings",
          message: "How good are the chances of seeing cheetahs and lions on the Tanzania itinerary?",
        },
      },
      {
        id: "lion-pride",
        kicker: "Serengeti",
        title: "A pride that owns the afternoon",
        body:
          "The Serengeti's resident prides are used enough to vehicles that you can sit with them for as long as the light holds. Late-afternoon drives are usually the best of the day for this — cooler cats, better light, fewer other vehicles.",
        image: img("lion-pride", "A lion pride resting together on the Serengeti savannah"),
        chip: {
          label: "Ask Zuri about the Serengeti game drives",
          message: "How many days of Serengeti game drives are included, and can we extend it?",
        },
      },
      {
        id: "zebra-plains",
        kicker: "Tarangire · Ngorongoro",
        title: "Baobabs, zebra, and the crater floor",
        body:
          "Tarangire's baobab-studded plains and the Ngorongoro Crater floor are the two stops most travellers didn't know to ask for and end up loving as much as the Serengeti itself — denser wildlife in a much smaller area, seen from the crater rim on the way down.",
        image: img("zebra-plains", "Zebra grazing on open savannah grassland beneath an acacia tree"),
        chip: {
          label: "Ask Zuri about Tarangire and Ngorongoro",
          message: "What's the game-viewing like at Tarangire and the Ngorongoro Crater compared to the Serengeti?",
        },
      },
      {
        id: "serengeti-balloon",
        kicker: "Serengeti, dawn",
        title: "Sunrise, from a hot-air balloon",
        body:
          "An optional add-on and, honestly, close to unanimous once people try it: up before dawn, silent above the plains as the light comes up, then a bush breakfast once you're back on the ground. This is our own footage — our balloons, our crew, our plains.",
        image: img("balloon-canopy", "View up into the canopy of a hot-air balloon against the dawn sky over the Serengeti"),
        gallery: [img("balloon-sky", "A hot-air balloon drifting over the Serengeti plains at sunrise")],
        chip: {
          label: "Ask Zuri about the balloon safari add-on",
          message: "Can I add a sunrise hot-air balloon safari over the Serengeti to my Tanzania trip?",
        },
      },
    ],
  },
  {
    id: "desert-ocean",
    number: "05",
    navLabel: "Desert & Ocean",
    title: "Desert & Ocean",
    kicker: "Chapter 05",
    intro:
      "Namibia's dunes and Skeleton Coast on a privately guided route, then Zanzibar for the days you actually stop moving — the two ends of the same trip, and a combination more of our travellers ask for once they've done one African safari already.",
    cards: [
      {
        id: "namibia-desert-elephants",
        kicker: "Damaraland",
        title: "Elephants that shouldn't be able to live here, and do",
        body:
          "Damaraland's desert-adapted elephants cover huge distances between waterholes — tracking them with a local guide through Twyfelfontein's dry riverbeds is one of the more remarkable half-days on any of our itineraries. Windhoek, Sossusvlei's dunes, Swakopmund, and a Himba village visit round out the full 11-day route.",
        image: img("desert-elephants", "Desert-adapted elephants walking across an arid Damaraland riverbed"),
        chip: {
          label: "Ask Zuri about the Namibia itinerary",
          message: "Tell me about the Namibia itinerary — Sossusvlei, Damaraland's desert elephants, and Etosha.",
        },
      },
      {
        id: "zanzibar-beach",
        kicker: "Stone Town · Nungwi",
        title: "The stop where nothing is scheduled",
        body:
          "Most of our Tanzania travellers add three or four days here at the end — Stone Town's old streets and spice markets, then Nungwi's beaches for doing absolutely nothing on purpose. It's the deliberate exhale after a week of early game-drive starts.",
        image: img("zanzibar-beach", "Turquoise water and white sand beach at Nungwi, Zanzibar"),
        chip: {
          label: "Ask Zuri about adding Zanzibar",
          message: "Can I add a few days in Zanzibar — Stone Town and Nungwi — to the end of my Tanzania safari?",
        },
      },
    ],
  },
  {
    id: "rwanda",
    number: "06",
    navLabel: "Rwanda",
    title: "Rwanda",
    kicker: "Chapter 06",
    intro:
      "Kigali, then Nyungwe's canopy walk through a genuinely ancient rainforest, then Volcanoes National Park for a second (or first) gorilla trek in a completely different setting to Bwindi. We run this at both a high-end and a mid-range tier, since permit costs here are the one line item that varies most by budget.",
    cards: [
      // Note (build honesty): no dedicated Rwanda photography plate was
      // supplied with this content batch (see the asset manifest in
      // docs/landing/BIGTEN_LANDING_PROMPT.md) — these two cards render on a
      // plain chapter-toned surface rather than borrowing an unrelated plate.
      {
        id: "nyungwe-canopy",
        kicker: "Nyungwe Forest",
        title: "A canopy walk over one of Africa's oldest rainforests",
        body:
          "Nyungwe's suspended canopy walkway puts you 60 metres above the forest floor, with chimp tracking on the ground the same trip. Kigali itself — clean, hilly, and increasingly a genuine city-break destination in its own right — bookends both ends of the Rwanda leg.",
        chip: {
          label: "Ask Zuri about Nyungwe and Kigali",
          message: "What's included in the Rwanda itinerary around Kigali and the Nyungwe canopy walk?",
        },
      },
      {
        id: "volcanoes-gorillas",
        kicker: "Volcanoes National Park",
        title: "A second gorilla trek, a different mountain",
        body:
          "Volcanoes National Park's terrain is steeper and more volcanic than Bwindi's — a genuinely different trekking experience even for travellers who've done Uganda's gorillas already. We offer this at both a high-end lodge tier and a mid-range tier, since Rwanda's permit pricing is the single biggest cost swing in any of our itineraries.",
        chip: {
          label: "Ask Zuri about Rwanda gorilla permits and tiers",
          message: "What's the difference between the high-end and mid-range tiers for Rwanda gorilla trekking?",
        },
      },
    ],
  },
];

// ---------------------------------------------------------------------------
// Chapter 7: Our people. Guide stories + reviews are SYNTHETIC PLACEHOLDERS.
// ---------------------------------------------------------------------------

/** SYNTHETIC PLACEHOLDER guide profiles. Portraits are deliberately rendered
 *  as initials in a circle (never a stock face) — see `LandingPage.tsx`. */
export type GuideStory = {
  id: string;
  /** SYNTHETIC PLACEHOLDER name. */
  name: string;
  initials: string;
  role: string;
  years: string;
  /** SYNTHETIC PLACEHOLDER first-person quote. */
  quote: string;
};

export const GUIDE_STORIES: GuideStory[] = [
  {
    id: "guide-1",
    name: "Moses Okello", // SYNTHETIC PLACEHOLDER
    initials: "MO",
    role: "Lead guide, Uganda & Rwanda primates",
    years: "12 years guiding",
    quote:
      "I still brief every group the same way I did my first: you're not owed a sighting, you're owed our best effort at one. Most mornings, the forest gives us both.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "guide-2",
    name: "Aisha Mbeki", // SYNTHETIC PLACEHOLDER
    initials: "AM",
    role: "Tanzania & migration specialist",
    years: "9 years guiding",
    quote:
      "People ask me to promise the crossing. I promise I'll put you in the right place for it, and that the rest of the day will still be worth the flight over even if it doesn't happen.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "guide-3",
    name: "Peter Ssali", // SYNTHETIC PLACEHOLDER
    initials: "PS",
    role: "Rwenzori trekking lead",
    years: "7 years guiding",
    quote:
      "Everyone trains for the altitude. Almost nobody trains for the cold and the mud at the same time. Tell me your knees and I'll tell you which route we take.", // SYNTHETIC PLACEHOLDER
  },
];

/** SYNTHETIC PLACEHOLDER reviews — realistic tone and detail, invented
 *  reviewer names, for layout purposes only. */
export type Review = {
  id: string;
  /** SYNTHETIC PLACEHOLDER reviewer name. */
  name: string;
  trip: string;
  /** 1-5. */
  rating: number;
  /** SYNTHETIC PLACEHOLDER quote. */
  quote: string;
};

export const REVIEWS: Review[] = [
  {
    id: "review-1",
    name: "Laura M.", // SYNTHETIC PLACEHOLDER
    trip: "Bwindi gorillas + Murchison Falls",
    rating: 5,
    quote:
      "Our guide radioed ahead about a family that had moved overnight so we didn't waste the morning on the wrong ridge. Small thing, made the whole day.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "review-2",
    name: "The Alvarez Family", // SYNTHETIC PLACEHOLDER
    trip: "Tanzania migration + Zanzibar",
    rating: 5,
    quote:
      "We saw the crossing on day 4 of 5 in the Serengeti, after being told honestly it might not happen. Then four days doing nothing in Nungwi felt earned.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "review-3",
    name: "David & Priya K.", // SYNTHETIC PLACEHOLDER
    trip: "Namibia, privately guided",
    rating: 5,
    quote:
      "Neither of us wanted to self-drive Namibia's gravel roads after reading the horror stories, and having a guide who knew Damaraland's tracks by memory was worth every cent.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "review-4",
    name: "Grace T.", // SYNTHETIC PLACEHOLDER
    trip: "Rwanda gorillas + Nyungwe canopy walk",
    rating: 5,
    quote:
      "The canopy walk terrified me for about ten minutes and then I didn't want to come down. Different trip entirely from the gorilla trek the next day, and we loved both.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "review-5",
    name: "Tomas R.", // SYNTHETIC PLACEHOLDER
    trip: "Rwenzori trek + Jinja rafting",
    rating: 4,
    quote:
      "The mud on day 2 of the Rwenzori nearly beat me — our guide didn't sugarcoat how hard it'd be beforehand, which I appreciated even mid-complaint. Rafting after was the perfect comedown.", // SYNTHETIC PLACEHOLDER
  },
  {
    id: "review-6",
    name: "The Whitfield Group", // SYNTHETIC PLACEHOLDER
    trip: "Uganda + Rwanda combined, 8 travellers",
    rating: 5,
    quote:
      "Coordinating eight people across two countries sounded like a logistics nightmare on paper. It wasn't, once Zuri and the team had our dates and everyone's fitness levels sorted out upfront.", // SYNTHETIC PLACEHOLDER
  },
];

/** SYNTHETIC PLACEHOLDER company stats. Swap for the real figures before
 *  shipping — the "Since 2009" figure is an invented placeholder, not a
 *  verified founding year. */
export type LandingStat = { value: string; label: string };

export const COMPANY_STATS: LandingStat[] = [
  { value: "2009", label: "Guiding since" }, // SYNTHETIC PLACEHOLDER
  { value: "1,900+", label: "Travellers hosted" }, // SYNTHETIC PLACEHOLDER
  { value: "4.9 \u2605", label: "Average trip rating" }, // SYNTHETIC PLACEHOLDER
  { value: "5", label: "Countries: Uganda, Kenya, Tanzania, Rwanda, Namibia" },
];

// ---------------------------------------------------------------------------
// Chapter 8: Zuri.
// ---------------------------------------------------------------------------

/** Opening questions offered as chips in the closing Zuri chapter. Distinct
 *  from per-card chips (those are contextual to the chapter just read). */
export const ZURI_SUGGESTED_QUESTIONS: LandingChip[] = [
  {
    label: "What's the best time for gorilla trekking?",
    message: "What's the best time of year for gorilla trekking in Uganda or Rwanda?",
  },
  {
    label: "Can I combine Uganda and Rwanda in 10 days?",
    message: "Is it realistic to combine Uganda and Rwanda in about 10 days?",
  },
  {
    label: "What should I budget per person?",
    message: "What should I budget per person for a safari like this, all in?",
  },
];

export const ZURI_EXPLAINER =
  "Zuri asks what you want to see, how you like to travel, and what to avoid — then drafts a private itinerary and a real quote, not a generic brochure.";

/** Slugs that get this cinematic landing page instead of the classic
 *  StartView. Kept as one small exported constant (`App.tsx` imports it) so
 *  more outfitters can opt in later without touching component logic. */
export const LANDING_OUTFITTER_SLUGS: readonly string[] = ["bigtensafaris"];
