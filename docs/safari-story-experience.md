# Safari story experience

## Compatibility contract

The safari story release extends the existing client and admin portals. It does not replace their navigation, business actions, or journey state machine.

The server remains authoritative for `SafariJourneyStep`. Presentation state such as a selected memory, replay chapter, map renderer, or camera position cannot change the journey step.

Existing case links, proposal tokens, installed-PWA restoration, and the `?view=map&mode=post_trip` replay entry remain supported. Existing payment, proposal, checklist, travel-date, trip-start, concierge, journal, rating, sharing, and PDF actions keep their current handlers.

## Release controls

All new capabilities fail closed.

| Control | Scope | Default | Purpose |
|---|---|---:|---|
| `STORY_EXPERIENCE_ENABLED` | Global | Off | Stops all new safari story entry points and mutations. |
| `MEMOIR_JOBS_ENABLED` | Global | Off | Stops admission of new asynchronous memoir jobs. Existing private artifacts remain readable. |
| `IMMERSIVE_MAP_ENABLED` | Global | Off | Stops optional immersive renderers and returns clients to complete 2D behavior. |
| `IMMERSIVE_MAP_PROVIDERS_ENABLED` | Global | Off | Stops new external and billable immersive-provider sessions. |
| `IMMERSIVE_MAP_TERRAIN_ENABLED` | Global | Off | Separately controls terrain and surface placement. |
| `story_experience_enabled` | Tenant | Off | Allows the staged story experience for one tenant when the global switch is on. |
| `memoir_jobs_enabled` | Tenant | Off | Allows asynchronous memoir requests for one tenant when the global switch is on. |
| `map_3d_enabled` | Tenant | Off | Existing tenant gate for optional 3D maps. |
| `zaabu_post_trip_enabled` | Tenant | Off | Existing tenant gate for guided post-trip reflection. |

A global disabled control always overrides a tenant-enabled control. Missing tenant values serialize as `false`. UI controls do not grant server capabilities by themselves.

Disabling a capability stops new jobs, provider sessions, or mutations promptly. It does not delete or hide existing private reflections, memoir editions, journal entries, or downloaded artifacts.

## Design state matrix

The implementation uses the 38 states in `/code/.plans/designs/safari-story/design-plan.json`. Runtime data must replace all sample content and placeholder geography.

| Area | Required states |
|---|---|
| Preparation | Desktop and phone anticipation, loading, unavailable imagery, and offline preparation. |
| In trip | Desktop and phone map/journal selection, pending outbox, source freshness, and capture actions. |
| Post trip | Desktop and phone next action, guided 2D, reduced motion, and completed replay. |
| Immersive map | Followed entity, transport types, source/layer/preset controls, selected media, provider failure, unsupported device, and offline fallback. |
| Community | Opted-in adult contacts, denied eligibility, stale expiry, and acknowledged or pending emergency hide. |
| Reflection | Durable loading, save, retry, attachment failure, and guided memory-card states. |
| Memoir | Not requested, queued, generating, ready, ready partial, failed, outdated, and private preview. |
| Administration | Provider precedence and health, secret references, budgets, presence controls, scene review, and independent kill switches. |

Every map-dependent state has a map-independent textual equivalent. Reduced motion disables automatic camera travel and autoplay without removing content. Offline mode preserves the journal and authorized cached story snapshot without pretending provider data is current.

## Privacy and attribution invariants

- Recorded, estimated, and planned route segments remain visibly distinct.
- A recorded point does not prove the path between points.
- Exact coordinates never enter URLs, logs, analytics, share cards, or public scene manifests.
- Live community presence uses a separate explicit consent from private specialist tracking.
- Provider attribution remains visible for every active renderer and fallback.
- Missing coverage or provider failure is labeled. The client never simulates photorealistic parity.
- Public or invited stories use reviewed, redacted data. They never expose active live contacts.

## Implementation order

Compatible storage and release controls land first. The privacy-filtered story read model follows. The complete 2D journey remains the baseline before optional providers, assets, live presence, video, or authored scenes activate.
