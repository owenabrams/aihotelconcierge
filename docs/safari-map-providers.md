# Safari map providers: licensing, keys and operational controls

This document records how the map provider catalogue is licensed, configured
and restricted, and how it links to the live-community approval registry in
`docs/safari-live-community-safety.md`. Provider precedence, health, budgets
and admin surfaces are owned by the immersive-map control plane (Task 12);
this document is the policy reference for what may be enabled and what may
never be exposed.

## Provider catalogue and precedence

The ordered catalogue is direct Google → Cesium ion (hosted Google) →
Mapbox → licensed OSM/raster fallbacks (Esri, Bing aerial/labels where
entitled). Adding a source to the catalogue is not an entitlement: a provider
is available only when its configuration, credentials, coverage and budget
checks pass, and the client sees an explicit `unavailable` reason otherwise.

| Provider | Licensing notes |
|---|---|
| Google (direct) | Terms-of-service-bound raster/3D tiles; root-level requests bill per request with a monthly free tier; account and region entitlements must be verified before activation. |
| Cesium ion (hosted Google) | Separate ion plan covering assets, terrain entitlement and egress; hosted Google imagery subject to Google terms. |
| Mapbox | Map load/style/DEM pricing; style attribution rules are contractual. |
| OSM / Esri / Bing | OSM requires attribution per the ODbL/Guidelines; Esri and Bing require explicit licensing and are catalogue entries, not implied entitlements. |

Attribution must be preserved through every renderer and every fallback
switch; a provider switch never removes the current source's attribution.

## Keys: server secrets, restricted browser keys and client config

- **Server keys never leave the backend.** Direct Google and ion secret
  references live in Secret Manager and are referenced by name in
  configuration; raw values are never returned by any API, admin surface or
  client config, and never logged.
- **Restricted browser keys are, by design, inspectable.** Any key delivered
  to a browser must be key-restricted (HTTP-referrer/origin restrictions,
  API restrictions, per-key quotas) and is labeled as a runtime-visible
  credential, not a secret. Approval of
  `provider_browser_key_restrictions` in the live-community registry covers
  exactly this distinction.
- **Client config carries references, not credentials.** Effective provider
  config served to clients contains availability booleans, coverage
  reasons, entitlement summaries and, where permitted, a restricted browser
  key reference. No server secret, no billing identity, no unrestricted
  key. The same principle as the policy registry: version/status out,
  evidence and documents stay in the backend.
- No arbitrary outbound URL probes and no arbitrary Secret Manager paths:
  admin probe and rotation actions validate against the configured
  provider allowlist.

## Budgets, quotas and health

Each provider record carries an entitlement/budget envelope and health
state. Budget exhaustion and repeated health failures degrade the provider
to `unavailable` with a plain-language reason and fall back down the
precedence list; they never silently switch billing surfaces or strip
attribution. Spend is observable per provider and per tenant scope before
and during the immersive rollout.

## Kill switches and restrictive defaults

- Provider loads are gated behind the global immersive-map controls and the
  tenant controls; a global kill dominates any tenant setting.
- The per-reserve live kill for exact community presence defaults to off
  and is independent of map-provider availability: maps may be enabled
  while live presence is disabled.
- Turning a provider off stops new provider sessions promptly, lets
  in-flight sessions complete or cancel explicitly, and preserves saved
  journal, replay and memoir content.

## Relationship to the approval registry

The live-community approval gate `provider_browser_key_restrictions` must
be approved before any provider key is used to render live-community
presence surfaces. Map providers may serve the private journey story and
2D replay under the general story controls even while live presence remains
disabled; enabling tiles never enables people.
