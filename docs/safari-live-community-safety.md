# Safari live-community safety, licensing and moderation

This document is the backend policy record for exact live-community presence,
member blocks, reports, moderation and the approval registry that must be
satisfied before any production cohort is activated. The policy functions
live in `app/community_moderation.py` and are tested by
`tests/unit/test_community_moderation.py` and `tests/unit/test_policy_approval.py`.

## Scope

- Exact live-community presence is **authenticated, opted-in, verified-adult,
  active-scope visibility only**. There are no anonymous endpoints, public
  location links, global map search, exports, distant-person lookup or
  historical trail queries.
- Presence is separate from the specialist own-GPS sharing switch, 3D
  opt-in, authored scenes and every other consent in the product. Enabling
  any of those is never community consent.
- All renderers, tickets and presence payloads are non-authoritative for
  business state; business state changes only through the existing case
  envelope.

## Two identities are never the same as one case

A case bearer or proposal token authorizes access to one traveler's own
case. It does **not** establish individual adult identity. Community
presence requires verified participant membership bound to an
authenticated individual account and session, an active booking, and a
matching tenant + operator + reserve/excursion scope. A shared family or
group case token can neither publish nor read anyone's presence
(`shared_case_token_insufficient`), and an unauthenticated request fails
closed (`individual_identity_required`).

## Adult eligibility and vulnerability exclusion

- Eligibility is stored as a restricted status only: `verified`, `unknown`,
  `minor`, `vulnerable`. Identity documents, dates of birth and
  vulnerability reasons are never stored in membership payloads and never
  shown to other travelers.
- Unknown eligibility fails closed. Minors and vulnerable participants are
  prohibited, not merely hidden by a cosmetic toggle.
- No adult status is inferred from booking names, protected traits or
  browser signals; legal and operations own the proportionate verification
  process recorded in the approval registry.
- An adult may withdraw consent at any time while retaining every other
  traveler feature. Withdrawal or re-grant advances the consent epoch
  (`next_consent_epoch`), which immediately invalidates outstanding stream
  tickets and gateway sessions minted under the previous epoch.

## Consent epochs and time windows

Presence tickets and gateway sessions record the consent epoch and the
presence time window they were minted for. `evaluate_presence_request`
denies a request unless:

1. the membership, session and ticket epochs all match the current epoch
   (`token_consent_stale`, `session_consent_stale`);
2. `now` is inside the current presence window
   (`outside_presence_window`), and the window recorded in the ticket
   matches the membership's current window (`presence_window_changed`) —
   so shrinking or moving a window invalidates outstanding tickets; and
3. the membership actually defines a window (`presence_window_unknown`
   otherwise; missing windows fail closed).

## Blocks and reports

- Blocks are symmetric: either member's block hides both members from each
  other everywhere presence is computed (`blocks_prevent_visibility`).
- Reports carry no exact contact location by construction. Attached context
  passes through `redact_report_context`, which strips `lat`, `lng`,
  `latitude`, `longitude`, `coords`, `coordinates`, `exact_location` and
  `geometry` keys. Only a coarse approved place label may be stored.
- Supported report reasons: `harassment`, `location_spoofing`,
  `boundary_probing`, `compromised_case_link`, `other`.

## Moderation queue

`ModerationQueue` implements acknowledgement, reviewer ownership, escalation
and resolution with audited decisions:

- **Least privilege.** Only `moderation_owner` and `moderator` roles may act;
  support, viewer and content-editor roles are refused
  (`insufficient_role`).
- **Reviewer ownership.** A case assigned to one moderator cannot be taken
  over by another (`reviewer_owned`); only the assigned reviewer or a
  moderation owner resolves it (`not_assigned_reviewer`), and only a
  moderation owner reassigns.
- **Outcomes.** `hide`, `suspend`, `dismiss`, `escalate`. A suspended member
  fails presence evaluation until the suspension lapses
  (`member_suspended`). Escalation requires a written reason and flags the
  case without closing it.
- **Audited decisions.** Every accepted transition (submit, acknowledge,
  assign, escalate, resolve) writes an audit entry with actor, role, action
  and time. If the audit sink is unavailable the queue refuses the
  transition instead of recording an unaudited decision
  (`audit_sink_unavailable`) — moderation fails closed.

No normal report needs, stores or displays a copied exact contact location.

## Approval registry and activation gates

The registry (`ApprovalRecord`, `APPROVAL_REQUIREMENTS`) stores one record
per gate with **policy version, status and approver role** — never the legal
documents, DPIA text or identity evidence themselves, which are referenced
outside client config. `client_policy_config` projects the registry for
clients as `{requirement: {version, status}}` only.

| Gate | Meaning |
|---|---|
| `operator_reserve_geography` | Operator/reserve geography approved for a live cohort. |
| `adult_verification_process` | Proportionate individual adult-verification process approved. |
| `vulnerability_exclusion` | Vulnerability and minor exclusion policy approved. |
| `source_model_rights` | Source and model rights cleared (entities, avatars, GLBs). |
| `privacy_notice_dpia` | Privacy notice and DPIA current and approved. |
| `retention_and_residency` | Retention, deletion and data-residency arrangements approved. |
| `provider_browser_key_restrictions` | Map/browser key restrictions and secret references approved. |
| `emergency_operators` | Emergency operators staffed and reachable. |
| `moderation_owner` | A named moderation owner exists and is reachable. |

`activation_blocked_reasons` returns every blocker and must be empty before
activation. Each check fails closed:

- a missing, pending or revoked record, a blank approver or an expired
  approval blocks activation;
- an unavailable policy store or audit sink blocks activation;
- the per-reserve live kill is **off by default**
  (`reserve_live_disabled`), so a disabled community is shown in any
  geography where compliance or operations cannot support the gates — never
  a loosely scoped workaround.

Approval applies separately to specialist telemetry, exact community
presence and lasting story publication; approving one never approves the
others. Community story publication additionally requires its own
approval/rights/consent record and a coarse approved place label; map
visibility never publishes a photo or a personal story automatically.

## Threat-model coverage and residual risk

The policy tests and this document cover harassment (reports, blocks,
suspension), location spoofing (reports and moderation; server-side
validation remains the control-plane's responsibility), reserve-boundary
probing (scope matching and boundary reports) and compromised or shared case
links (individual identity is required; a case token is never sufficient).

Residual risks that no unit test can remove, stated plainly:

- **Screenshots.** Any visible contact can be photographed by another
  traveler; presence shows pseudonymous avatars and coarse context, but
  on-screen capture is not preventable.
- **Scraping and replay.** Ticketed sessions are short-lived and epochs and
  windows invalidate them, but a determined participant can still record
  their own view; exact coordinates exist only in ephemeral gateway state
  with a short TTL, never in durable control-plane rows.
- **Shared devices and accounts.** Individual authentication reduces but
  does not eliminate account sharing inside a family or group.
- **Staff misuse.** Staff cannot appear as community presence participants
  (`staff_presence_misuse`), moderation actions are audited, and least
  privilege is enforced per transition, but insider risk is reduced, not
  eliminated.

## Documented activation gates (not inferred from tests)

Before any real participant exact visibility: legal/DPIA/notice and
reserve/operator approval recorded in the registry, a named moderation
owner, a practiced incident/hide procedure, retention/no-backup settings
and emergency operators. Passing the policy unit tests is necessary
evidence, not authorization.
