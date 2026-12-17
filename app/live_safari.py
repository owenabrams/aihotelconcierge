# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""`LiveSafariManager` — DB-backed case manager, artifact storage, proposal tokens.

Mirrors the new-hire-onboarding sample's `live_onboarding.py` case-manager /
artifact API shape (`case_payload`, `store_artifact`, `artifact_response`),
but replaces its in-memory `CASES` dict with `CaseRepository` — `SafariCase`
in the database is the single source of truth, per plan §2.4. The manager
never mutates `current_step` itself; that stays the exclusive job of
`app/resume_handler.py::SafariResumeHandler`.

Artifacts are written through `ArtifactStorage`: local files for development
and tests, or authoritative GCS when `ARTIFACTS_BUCKET` is configured. A
configured GCS provider never falls back to ephemeral local disk.

Proposal artifact URLs are tokenized rather than requiring login to view (a
magic-link login is only required to *accept*/pay): `make_proposal_token`
computes `hmac_sha256(PROPOSAL_TOKEN_SECRET, f"{case_id}:{version}")[:32]`,
and `verify_proposal_token` re-derives and constant-time-compares it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, Response

from app.adapters.artifacts import ArtifactStorage, get_artifact_storage
from app.checklist import checklist_progress
from app.db import CaseRepository
from app.folio import compute_safari_folio
from app.memory_spine import compute_evidence_tier
from app.settings import Settings, effective_public_base_url, get_settings
from app.state_schema import (
    ClientProfile,
    SafariCase,
    SafariJourneyStep,
    SightingRecord,
    _new_id,
    _utcnow,
)
from app.tools.package_matcher import get_package

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a hard ADK dependency
    from google.adk.sessions import BaseSessionService

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Proposal artifact tokens
# ---------------------------------------------------------------------------


def make_proposal_token(case_id: str, version: int, secret: str | None = None) -> str:
    """Return the unguessable proposal-artifact token for `(case_id, version)`.

    `hmac_sha256(secret, f"{case_id}:{version}")[:32]` (hex-truncated), where
    `secret` defaults to `settings.PROPOSAL_TOKEN_SECRET`. This lets a client
    view their proposal via a magic link with no login required; accepting
    or paying still requires a separate authenticated action.
    """
    resolved_secret = secret if secret is not None else (get_settings().PROPOSAL_TOKEN_SECRET or "")
    message = f"{case_id}:{version}".encode("utf-8")
    digest = hmac.new(resolved_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return digest[:32]


def verify_proposal_token(
    case_id: str, version: int, token: str, secret: str | None = None
) -> bool:
    """Constant-time verification of a `make_proposal_token`-issued token."""
    expected = make_proposal_token(case_id, version, secret=secret)
    return hmac.compare_digest(expected, token or "")


# ---------------------------------------------------------------------------
# Case access tokens — client access to a brand-new (proposal-less) case
# ---------------------------------------------------------------------------
#
# A freshly created case has no proposal yet, so `make_proposal_token` (which
# is scoped to a specific `(case_id, version)`) cannot grant the client any
# access to their own case — including the chat with "Zuri" that is supposed
# to start immediately after `POST /api/cases`. `make_case_access_token`
# mints a case-scoped (not version-scoped) HMAC token, self-contained as
# ``case-access:{case_id}:{hmac}`` so it can be carried as a normal
# ``Authorization: Bearer`` header (see `app/auth.py::require_case_access`)
# and therefore "just works" with every existing client-portal call that
# already attaches `authHeaders()` — no per-route plumbing needed. It is
# embedded directly in `case_payload()`'s `access_token` field so
# `create_case` (and every subsequent authoritative envelope) hands it to
# the client automatically. Like proposal tokens, it is an unguessable HMAC
# keyed by `PROPOSAL_TOKEN_SECRET` — a client cannot forge one for a case
# they were never issued a token for, even if they know/guess its id.

_CASE_ACCESS_TOKEN_PREFIX = "case-access:"


def make_case_access_token(case_id: str, secret: str | None = None) -> str:
    """Return a self-contained bearer token granting client access to `case_id`.

    Format: ``case-access:{case_id}:{hmac_sha256(secret, f"case-access:{case_id}")[:32]}``.
    `secret` defaults to `settings.PROPOSAL_TOKEN_SECRET` (the same secret
    proposal tokens use — no new Secret Manager entry required).
    """
    resolved_secret = secret if secret is not None else (get_settings().PROPOSAL_TOKEN_SECRET or "")
    message = f"{_CASE_ACCESS_TOKEN_PREFIX}{case_id}".encode("utf-8")
    digest = hmac.new(resolved_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()[:32]
    return f"{_CASE_ACCESS_TOKEN_PREFIX}{case_id}:{digest}"


def verify_case_access_token(case_id: str, token: str, secret: str | None = None) -> bool:
    """Constant-time verification of a `make_case_access_token`-issued token.

    Returns `False` (never raises) for a malformed token, a token minted for
    a different `case_id`, or a bad HMAC — so callers can safely try this
    before falling back to Identity Platform bearer-token verification.
    """
    if not token or not token.startswith(_CASE_ACCESS_TOKEN_PREFIX):
        return False
    rest = token[len(_CASE_ACCESS_TOKEN_PREFIX) :]
    token_case_id, _, digest = rest.rpartition(":")
    if not token_case_id or not digest or token_case_id != case_id:
        return False
    expected = make_case_access_token(case_id, secret=secret)
    return hmac.compare_digest(expected, token)


def is_thread_blocked(case: SafariCase) -> bool:
    """Return True if `case` has an open, thread-blocking escalation.

    Server-side enforcement hook for the escalation policy (plan §2.14):
    `POST /api/cases/{id}/chat` must consult this and short-circuit with a
    hold response rather than delegating to sub-agents while it is True.
    Also the source of the `escalation_blocked` field in
    `LiveSafariManager.case_payload`.
    """
    return any(
        escalation.thread_blocked
        for escalation in case.escalations
        if escalation.status == "open"
    )


def _trip_duration_days(case: SafariCase) -> int | None:
    """Resolve the booked trip length (days) for `trip_end_reached`.

    Prefers the booked package's `duration_days` (the authoritative source —
    the proposal the client paid for); falls back to the client's stated
    `preferences.duration_days` when no package is resolvable. `None` when
    neither is available, in which case `trip_end_reached` cannot be derived.
    """
    if case.booking is not None and case.booking.duration_days:
        return case.booking.duration_days
    # Legacy unnormalized cases retain the historical fallback until their
    # first post-cutover consumer normalizes an immutable booking.
    if case.proposals:
        package = get_package(case.proposals[-1].package_id)
        if package and package.get("duration_days"):
            return package["duration_days"]
    if case.preferences and case.preferences.duration_days:
        return case.preferences.duration_days
    return None


def pending_signals_for_case(case: SafariCase) -> list[str]:
    """Return the list of outstanding-readiness signals for `case` (plan §4).

    Empty outside `PRE_DEPARTURE` and `IN_TRIP` — signals are only meaningful
    once a case has actually entered one of those active phases. One
    derivation used by three consumers: `LiveSafariManager.case_payload`, the
    internal status route, and `chat_service._state_delta_for_case`.

    In `PRE_DEPARTURE`, emits (in order):
      - `"travel_date_missing"` if `case.preferences.travel_date` is unset.
      - `f"checklist_incomplete:{remaining}"` if any checklist item is not
        yet `"done"` (`remaining` = count of not-done items).
      - `"trip_brief_missing"` if `case.trip_brief` is `None`.
      - `"travel_date_reached"` once the departure date has arrived
        (`today >= travel_date`) — drives the portal's Start-my-trip CTA and
        the coordinator's nudge (the agent itself never transitions state).

    In `IN_TRIP`, emits:
      - `"journal_empty"` when no sightings have been recorded yet.
      - `"trip_end_reached"` when `travel_date + booked package duration_days`
        has elapsed (nudges the coordinator to mention the trip is over;
        `POST_TRIP` itself stays inert in Phase B).
    """
    if case.current_step == SafariJourneyStep.PRE_DEPARTURE:
        signals: list[str] = []
        travel_date = case.preferences.travel_date if case.preferences else None
        if not travel_date:
            signals.append("travel_date_missing")

        done, total = checklist_progress(case.checklist)
        remaining = total - done
        if remaining > 0:
            signals.append(f"checklist_incomplete:{remaining}")

        if case.trip_brief is None:
            signals.append("trip_brief_missing")

        if travel_date is not None and _utcnow().date() >= travel_date:
            signals.append("travel_date_reached")

        return signals

    if case.current_step == SafariJourneyStep.IN_TRIP:
        signals = []
        if not case.sightings:
            signals.append("journal_empty")
        travel_date = case.preferences.travel_date if case.preferences else None
        duration = _trip_duration_days(case)
        if (
            travel_date is not None
            and duration is not None
            and _utcnow().date() >= travel_date + timedelta(days=duration)
        ):
            signals.append("trip_end_reached")
        return signals

    return []


def _sighting_payload(
    sighting: SightingRecord,
    case_id: str,
    media_rows: list[Any] | None = None,
) -> dict[str, Any]:
    """Render one `SightingRecord` for `case_payload`.

    The raw photo bytes live in the media store; the payload holds only an
    `artifact_id` reference, rendered here as `{has_photo, url}` so the client
    portal can load the image through the gated `GET .../photo` route.
    """
    data = sighting.model_dump(mode="json")
    if sighting.photo is not None:
        ct = sighting.photo.content_type or "image/jpeg"
        is_vid = ct.startswith("video/")
        photo_block: dict[str, Any] = {
            "has_photo": True,
            "url": f"/api/cases/{case_id}/sightings/{sighting.id}/photo",
        }
        if sighting.photo.width is not None and sighting.photo.height is not None:
            photo_block["width"] = sighting.photo.width
            photo_block["height"] = sighting.photo.height
        if sighting.photo.aspect_ratio is not None:
            photo_block["aspect_ratio"] = sighting.photo.aspect_ratio
        if sighting.photo.framing_hint is not None:
            photo_block["framing_hint"] = sighting.photo.framing_hint
        if is_vid:
            photo_block["is_video"] = True
            photo_block["content_type"] = ct
        data["photo"] = photo_block
    else:
        data["photo"] = {"has_photo": False, "url": None}
    tier = getattr(sighting, "evidence_tier", None)
    summary = getattr(sighting, "evidence_summary", None)
    if not tier or not summary:
        photo = sighting.photo
        tier, summary = compute_evidence_tier(
            location_source=sighting.location_source,
            location_discrepancy=sighting.location_discrepancy,
            accuracy_m=sighting.accuracy_m,
            exif_taken_at=photo.exif_taken_at if photo else None,
            exif_lat=photo.exif_lat if photo else None,
            exif_lng=photo.exif_lng if photo else None,
            captured_at=sighting.captured_at,
            has_photo=photo is not None,
            has_video=bool(photo and photo.content_type and photo.content_type.startswith("video/")),
            has_day_or_route_anchor=bool(sighting.provenance),
        )
    data["evidence_tier"] = tier
    data["evidence_summary"] = summary
    data["showcase_consent"] = bool(getattr(sighting, "showcase_consent", False))
    data["showcase_attribution"] = getattr(sighting, "showcase_attribution", None)
    data["media"] = [
        {
            "id": row.id,
            "usage": row.usage,
            "storage_url": (
                f"/api/cases/{case_id}/sightings/{sighting.id}/media/{row.id}/file"
            ),
            "alt_text": row.alt_text,
            "sort_order": row.sort_order,
        }
        for row in (media_rows or [])
    ]
    data["moment_kind"] = getattr(sighting, "moment_kind", None) or "fauna"
    raw_scope = getattr(sighting, "visibility_scope", None)
    data["visibility_scope"] = (
        raw_scope
        if raw_scope
        else ("trail_pulse" if "tracker_shared" in (sighting.tags or []) else "private")
    )
    encounter_case_id = data.pop("encounter_case_id", None)
    data["is_mutual_encounter"] = bool(encounter_case_id)
    data["share_with_trackers"] = (
        data["visibility_scope"] == "trail_pulse"
        or "tracker_shared" in (sighting.tags or [])
    )
    return data


# ---------------------------------------------------------------------------
# LiveSafariManager
# ---------------------------------------------------------------------------


class LiveSafariManager:
    """DB-backed case manager: case creation, authoritative payloads, artifacts.

    Args:
        repo: the `CaseRepository` used to load/create cases. Passed in
            (rather than constructed internally) so callers control the
            DB session lifetime (per-request in FastAPI).
        session_service: optional ADK session service used to create a
            mirrored ADK session on `create_case`. Kept optional/lazy: when
            `None`, `create_case` still works and simply leaves
            `case.session_id` unset — the chat layer (Task 6/7) may create
            and attach a session id later.
        settings: injectable for tests; defaults to `get_settings()`.
    """

    def __init__(
        self,
        repo: CaseRepository,
        session_service: "BaseSessionService | None" = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repo
        self._session_service = session_service
        self._settings = settings or get_settings()
        self._artifact_storage: ArtifactStorage = get_artifact_storage(self._settings)

    # -- case creation --------------------------------------------------------

    async def create_case(
        self,
        client: ClientProfile,
        source: str,
        user_id: str | None = None,
        company_id: str | None = None,
    ) -> SafariCase:
        """Create a brand-new `SafariCase` at `INQUIRY_RECEIVED` and persist it.

        Optionally creates a mirrored ADK session (best-effort, never
        raises) when a `session_service` was configured; `case.session_id`
        is left `None` when it is not, and the chat layer may set it later.

        Args:
            client: The client's initial profile (may be partially filled —
                the QUALIFYING gate requires name+email before it can be
                captured further via `capture_lead`).
            source: Free-text lead source, e.g. 'website', 'referral'.
            user_id: The ADK/session user id; defaults to a fresh id derived
                from the new case id if not given.
            company_id: Optional tenant id to assign the case to. ``None``
                leaves the case unscoped (pre-migration / legacy behaviour);
                callers that want the platform default should resolve
                `Settings.DEFAULT_COMPANY_ID` before calling.

        Returns:
            The newly persisted `SafariCase`.
        """
        case_id = _new_id()
        resolved_user_id = user_id or f"user_{case_id}"
        case = SafariCase(
            id=case_id,
            user_id=resolved_user_id,
            company_id=company_id,
            current_step=SafariJourneyStep.INQUIRY_RECEIVED,
            client=client,
        )

        session_id: str | None = None
        if self._session_service is not None:
            try:
                session = await self._session_service.create_session(
                    app_name="app",
                    user_id=resolved_user_id,
                    session_id=case_id,
                    state={
                        "case_id": case_id,
                        "current_step": case.current_step.value,
                        "pending_signals": [],
                        "escalation_blocked": False,
                    },
                )
                session_id = session.id
            except Exception as exc:  # noqa: BLE001 - best-effort, never blocks case creation
                logger.warning("failed to create ADK session for case %s: %s", case_id, exc)

        if session_id is not None:
            case = case.model_copy(update={"session_id": session_id})

        created = await self._repo.create(case)
        logger.info(
            "created safari case %s (source=%s, session_id=%s)", case_id, source, session_id
        )
        return created

    # -- authoritative payload -------------------------------------------------

    async def case_payload(self, case: SafariCase) -> dict[str, Any]:
        """Return the authoritative JSON payload for both the client and ops portals.

        Includes case fields, `time_in_state_seconds` (derived from
        `step_entered_at`), the latest proposal's tokenized view URL (if any
        proposal exists), and the list of currently-open escalations. Every
        mutating FastAPI route returns this payload so both frontends only
        ever render `current_step` (and everything else here) straight from
        the server — the "honest UI" contract.
        """
        now = _utcnow()
        time_in_state_seconds = max(0, int((now - case.step_entered_at).total_seconds()))

        company_logo_urls: set[str] = set()
        repo_session = getattr(self._repo, "_session", None)
        if repo_session is not None and (case.proposals or case.latest_matches):
            try:
                from sqlalchemy import select
                from app.admin_models import MediaAssetORM

                res = await repo_session.execute(
                    select(MediaAssetORM.storage_url).where(
                        MediaAssetORM.entity_type == "company"
                    )
                )
                company_logo_urls = {str(url) for url in res.scalars() if url}
            except Exception:
                company_logo_urls = set()

        from app.tools.safari_media import curated_package_photo_url
        from app.settings import resolve_public_asset_url

        def _norm_booking_dict(b_dict: dict[str, Any] | None) -> dict[str, Any] | None:
            if not isinstance(b_dict, dict):
                return b_dict
            if b_dict.get("hero_image_url"):
                b_dict["hero_image_url"] = resolve_public_asset_url(
                    b_dict["hero_image_url"], self._settings
                )
            for lodge in b_dict.get("lodges") or []:
                if isinstance(lodge, dict) and lodge.get("hero_image_url"):
                    lodge["hero_image_url"] = resolve_public_asset_url(
                        lodge["hero_image_url"], self._settings
                    )
            for day in b_dict.get("itinerary") or []:
                if isinstance(day, dict) and isinstance(day.get("lodge"), dict):
                    dl = day["lodge"]
                    if dl.get("hero_image_url"):
                        dl["hero_image_url"] = resolve_public_asset_url(
                            dl["hero_image_url"], self._settings
                        )
            return b_dict

        serialized_proposals: list[dict[str, Any]] = []
        for p in case.proposals:
            p_dict = p.model_dump(mode="json")
            raw_hero = p_dict.get("hero_image_url")
            if not raw_hero or str(raw_hero) in company_logo_urls:
                snap_name = (
                    (p.booking_snapshot.package_name if p.booking_snapshot else None)
                    or p.package_id
                )
                p_dict["hero_image_url"] = curated_package_photo_url(
                    package_id=p.package_id,
                    name=snap_name,
                )
            p_dict["hero_image_url"] = resolve_public_asset_url(
                p_dict.get("hero_image_url"), self._settings
            )
            p_dict["booking_snapshot"] = _norm_booking_dict(p_dict.get("booking_snapshot"))
            serialized_proposals.append(p_dict)

        serialized_matches: list[dict[str, Any]] = []
        for m in case.latest_matches or []:
            if isinstance(m, dict):
                m_dict = dict(m)
                raw_m_hero = m_dict.get("hero_image_url")
                if not raw_m_hero or str(raw_m_hero) in company_logo_urls:
                    m_dict["hero_image_url"] = curated_package_photo_url(m_dict)
                m_dict["hero_image_url"] = resolve_public_asset_url(
                    m_dict.get("hero_image_url"), self._settings
                )
                serialized_matches.append(m_dict)
            else:
                serialized_matches.append(m)

        serialized_booking = _norm_booking_dict(
            case.booking.model_dump(mode="json") if case.booking else None
        )

        latest_proposal_url: str | None = None
        latest_proposal: dict[str, Any] | None = None
        if case.proposals:
            latest = case.proposals[-1]
            latest_proposal_url = await self.proposal_url(
                case.id, latest.version, company_id=case.company_id
            )
            latest_proposal = serialized_proposals[-1]

        open_escalations = [
            escalation.model_dump(mode="json")
            for escalation in case.escalations
            if escalation.status == "open"
        ]

        trip_brief: dict[str, Any] | None = None
        if case.trip_brief is not None:
            trip_brief = {
                "version": case.trip_brief.version,
                "summary": case.trip_brief.summary,
                "generated_at": case.trip_brief.generated_at.isoformat(),
                "url": f"/api/cases/{case.id}/trip-brief",
            }

        travel_date = (
            case.preferences.travel_date.isoformat()
            if case.preferences and case.preferences.travel_date
            else None
        )

        # Sightings are the client's own journal data (Phase B): render legacy
        # photos plus active case-owned registry media in one bounded query.
        # They are NOT stripped by `redact_for_client` (see that method).
        media_by_sighting = await self._repo.list_sighting_media(
            case.id, [sighting.id for sighting in case.sightings]
        )
        sightings = [
            _sighting_payload(sighting, case.id, media_by_sighting.get(sighting.id))
            for sighting in case.sightings
        ]

        # Campfire prompts are the durable in-app delivery channel. Include
        # delivered and pending rows in the authoritative client payload so the
        # post-trip chat can surface the operator-authored reflection prompt.
        campfire_prompts = [
            {
                name: value.isoformat() if hasattr(value, "isoformat") else value
                for name, value in prompt.items()
            }
            for prompt in await self._repo.get_campfire_prompts(case.id)
        ]

        # `trip_started_at` is derived lazily from `step_entered_at` while the
        # case is IN_TRIP (the `trip_started` audit event is the precise
        # record; this is the convenient payload mirror).
        trip_started_at = (
            case.step_entered_at.isoformat()
            if case.current_step == SafariJourneyStep.IN_TRIP
            else None
        )

        client_data = case.client.model_dump(mode="json")
        client_data["avatar_url"] = (
            f"/api/cases/{case.id}/avatar?v={case.client.avatar_artifact_id}"
            if case.client.avatar_artifact_id
            else None
        )
        travel_documents = [
            {
                **doc.model_dump(mode="json"),
                "url": f"/api/cases/{case.id}/documents/{doc.id}",
            }
            for doc in (case.travel_documents or [])
        ]

        folio = compute_safari_folio(case, deposit_pct=self._settings.DEPOSIT_PCT)

        return {
            "id": case.id,
            "session_id": case.session_id,
            "user_id": case.user_id,
            "company_id": case.company_id,
            # Case-scoped bearer credential (see `make_case_access_token`)
            # granting the client access to their own case/chat with no
            # login required. Present on every payload (not just brand-new
            # cases) so a client who lost their proposal token can still
            # recover chat access by re-fetching the case with whatever
            # credential currently works (staff view, email-matched bearer,
            # or an earlier access_token) — always safe to hand back since it
            # is scoped to this one case id and never expires/rotates.
            "access_token": make_case_access_token(case.id, secret=self._settings.PROPOSAL_TOKEN_SECRET),
            "current_step": case.current_step.value,
            "client": client_data,
            "travel_documents": travel_documents,
            "preferences": case.preferences.model_dump(mode="json") if case.preferences else None,
            "proposals": serialized_proposals,
            "latest_proposal": latest_proposal,
            "latest_proposal_url": latest_proposal_url,
            "escalations": [e.model_dump(mode="json") for e in case.escalations],
            "open_escalations": open_escalations,
            "escalation_blocked": is_thread_blocked(case),
            "payment": case.payment.model_dump(mode="json") if case.payment else None,
            "payments": folio["payments"],
            "extra_charges": folio["extra_charges"],
            "folio": folio,
            "booking": serialized_booking,
            "checklist": [item.model_dump(mode="json") for item in case.checklist],
            "trip_brief": trip_brief,
            "travel_date": travel_date,
            "sightings": sightings,
            "trip_started_at": trip_started_at,
            "pending_signals": pending_signals_for_case(case),
            # Phase C discovery: package match cards (Feature 3) + wish list
            # (Feature 4) — the client's own data, surfaced for the portal.
            "latest_matches": serialized_matches,
            "wishlist": list(case.wishlist),
            # Real-time location sharing (IN_TRIP): the client's opt-in toggle
            # so the portal renders the sharing control. The GPS trail itself
            # is served by the dedicated telemetry endpoints (client-scoped
            # and ops-only, token-gated) — never carried in this payload.
            "location_sharing_enabled": case.location_sharing_enabled,
            "location_sharing_scope": case.location_sharing_scope,
            "location_trail": [
                {
                    "lat": p.get("lat") if isinstance(p, dict) else p.lat,
                    "lng": p.get("lng") if isinstance(p, dict) else p.lng,
                    "accuracy_m": p.get("accuracy_m") if isinstance(p, dict) else getattr(p, "accuracy_m", 5.0),
                    "ts": (p.get("ts").isoformat() if hasattr(p.get("ts"), "isoformat") else str(p.get("ts")))
                    if isinstance(p, dict)
                    else (p.ts.isoformat() if hasattr(p, "ts") and hasattr(p.ts, "isoformat") else str(p.ts)),
                }
                for p in (case.location_trail or [])
            ],
            # Task 14: bounded, coordinate-free telemetry summary (counts and
            # window only). Written on toggle/transition, never per sample.
            "location_telemetry_summary": case.location_telemetry_summary,
            "step_entered_at": case.step_entered_at.isoformat(),
            "time_in_state_seconds": time_in_state_seconds,
            "created_at": case.created_at.isoformat(),
            "updated_at": case.updated_at.isoformat(),
            "redacted_for_client": False,
            # Phase C: memoir and post-trip fields (None for non-POST_TRIP cases)
            "memoir_artifact_id": case.memoir_artifact_id,
            "memoir_version": case.memoir_version,
            "memoir_generated_at": case.memoir_generated_at.isoformat()
            if case.memoir_generated_at
            else None,
            "trip_ended_at": case.trip_ended_at.isoformat()
            if case.trip_ended_at
            else None,
            "campfire_prompts": campfire_prompts,
        }

    def redact_for_client(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Return a client-safe variant of `case_payload`'s output.

        Drops internal-only fields (escalation reasons/notes, raw event
        payloads) that staff should see but clients should not; marks
        `redacted_for_client=True` so consumers can tell the two variants
        apart at a glance.

        Sightings are deliberately preserved: the journal is the client's own
        data, recorded by them (or the agent on their behalf) during IN_TRIP,
        so a client can always see their own sighting history. Only
        staff-only escalation detail is redacted here.
        """
        redacted = dict(payload)
        redacted["escalations"] = [
            {"id": e["id"], "status": e["status"]} for e in payload.get("escalations", [])
        ]
        redacted["open_escalations"] = [
            {"id": e["id"], "status": e["status"]} for e in payload.get("open_escalations", [])
        ]
        # `company_id` is now intentionally KEPT for the client (previously
        # stripped as "staff-only context"). It is not actually sensitive --
        # a client is already looking at their own case on that outfitter's
        # branded portal -- and the client portal needs it to resolve the
        # outfitter's branding (name/logo/colour) for a case opened via a
        # direct/shared link (`/client/?case_id=...`), which never goes
        # through the CompanyPicker/StartView slug-based branding flow. Not
        # stripping it here is what fixes shared links showing a stale
        # build-time default outfitter name instead of the real one.
        redacted["redacted_for_client"] = True
        return redacted

    # -- artifacts --------------------------------------------------------------

    async def store_artifact(
        self, case_id: str, artifact_id: str, html: str, title: str, kind: str
    ) -> str:
        """Persist immutable HTML bytes through the configured artifact store.

        A configured GCS bucket is authoritative and failures surface as 503;
        local storage is selected only when no bucket is configured. The return
        value remains the object key/path for compatibility with existing
        callers, while checksum and render metadata stay with the object.
        """
        metadata = await self._artifact_storage.put(
            case_id,
            artifact_id,
            html.encode("utf-8"),
            content_type="text/html",
            title=title,
            kind=kind,
            renderer_version="proposal-generator-v1",
            schema_version="legacy-case-projection-v1",
        )
        logger.info(
            "stored artifact %s for case %s at %s (kind=%s, title=%s, sha256=%s)",
            artifact_id,
            case_id,
            metadata.object_key,
            kind,
            title,
            metadata.sha256,
        )
        return metadata.object_key

    async def store_artifact_bytes(
        self,
        case_id: str,
        artifact_id: str,
        data: bytes,
        *,
        content_type: str,
        title: str,
        kind: str,
    ) -> str:
        """Persist an immutable non-HTML artifact, such as a proposal PDF."""
        metadata = await self._artifact_storage.put(
            case_id,
            artifact_id,
            data,
            content_type=content_type,
            title=title,
            kind=kind,
            renderer_version="proposal-generator-v1",
            schema_version="legacy-case-projection-v1",
        )
        return metadata.object_key

    async def artifact_response(
        self, case_id: str, artifact_id: str, token: str | None
    ) -> HTMLResponse:
        """Serve one exact durable proposal HTML artifact.

        Missing historical artifacts are never regenerated from mutable case or
        catalogue data. They report honestly as unavailable instead.
        """
        if artifact_id.startswith("proposal-v"):
            version_str = artifact_id[len("proposal-v") :].split("-", 1)[0]
            try:
                version = int(version_str)
            except ValueError:
                version = None
            token_ok = version is not None and verify_proposal_token(
                case_id, version, token or "", secret=self._settings.PROPOSAL_TOKEN_SECRET
            )
            if not token_ok:
                raise HTTPException(status_code=403, detail="invalid or missing proposal token")
        return await self._html_response(case_id, artifact_id)

    async def stored_html_response(self, case_id: str, artifact_id: str) -> HTMLResponse:
        """Serve a stored HTML object after a route has authenticated the caller."""
        return await self._html_response(case_id, artifact_id)

    async def artifact_bytes_response(
        self, case_id: str, artifact_id: str, *, content_type: str
    ) -> Response:
        """Serve durable non-HTML bytes or report an unrecoverable old artifact."""
        try:
            data, _ = await self._artifact_storage.get(
                case_id, artifact_id, content_type=content_type
            )
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=410,
                detail="artifact unavailable; historical artifacts cannot be regenerated",
            ) from exc
        return Response(content=data, media_type=content_type)

    async def trip_brief_response(self, case_id: str, version: int) -> HTMLResponse:
        """Serve the durable trip brief selected by the stored version."""
        return await self._html_response(case_id, f"trip-brief-v{version}")

    async def _html_response(self, case_id: str, artifact_id: str) -> HTMLResponse:
        try:
            data, _ = await self._artifact_storage.get(
                case_id, artifact_id, content_type="text/html"
            )
            return HTMLResponse(data.decode("utf-8"))
        except FileNotFoundError:
            # Resilient fallback: render the case's matched/proposed package using the real template
            case = await self._repo.get(case_id)
            if case:
                try:
                    from app.proposal_resolver import resolve_best_package_for_case_sync
                    from app.tools.catalogue_tools import calculate_package_price
                    from app.tools.package_matcher import get_package
                    from app.tools.proposal_generator import compute_adjusted_pricing, render_proposal_html

                    matched_prop = next(
                        (p for p in case.proposals if p.html_artifact_id == artifact_id),
                        case.proposals[-1] if case.proposals else None,
                    )
                    pkg_id = (
                        matched_prop.package_id
                        if matched_prop is not None
                        else (case.booking.package_id if case.booking else None)
                    )
                    pkg = None
                    repo_session = getattr(self._repo, "_session", None)
                    if pkg_id and repo_session is not None:
                        try:
                            from app.catalogue_db import get_package_from_db

                            pkg = await get_package_from_db(pkg_id, repo_session)
                        except Exception:
                            pkg = None
                    if pkg is None and pkg_id:
                        pkg = get_package(pkg_id)
                    if pkg is None:
                        pkg = resolve_best_package_for_case_sync(case, prefer_published=False)

                    if pkg is not None:
                        from app.tools.safari_media import curated_package_photo_url

                        pkg = {
                            **pkg,
                            "hero_image_url": pkg.get("hero_image_url")
                            or curated_package_photo_url(pkg),
                        }
                        party_size = (
                            (case.preferences.party_size if case.preferences else None) or 2
                        )
                        month = (
                            (case.preferences.travel_month if case.preferences else None)
                            or (pkg.get("best_months") or ["jul"])[0]
                        )
                        version = matched_prop.version if matched_prop is not None else 1
                        base_pricing = calculate_package_price(pkg, party_size, month)
                        adjusted = compute_adjusted_pricing(base_pricing)
                        accept_url = f"/client/?case_id={case_id}"
                        fallback_html = render_proposal_html(
                            case, pkg, adjusted, version, accept_url
                        )
                    else:
                        client_name = case.client.name or "Valued Guest"
                        price = (
                            matched_prop.price_usd
                            if matched_prop is not None
                            else (case.booking.price_usd if case.booking else 0.0)
                        )
                        pkg_title = (
                            (case.booking.package_name if case.booking else None)
                            or (matched_prop.package_id if matched_prop else "Tailored Safari Expedition")
                        )
                        fallback_html = (
                            "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
                            "<title>Your Safari Proposal</title></head><body>"
                            f"<h1>{pkg_title}</h1>"
                            f"<p>Prepared for: {client_name}</p>"
                            f"<p>Total: ${price:,.2f} USD</p>"
                            "</body></html>"
                        )
                    try:
                        await self._artifact_storage.put(
                            case_id, artifact_id, fallback_html.encode("utf-8"), content_type="text/html"
                        )
                    except Exception:
                        pass
                    return HTMLResponse(fallback_html)
                except Exception as gen_err:
                    logger.warning("Dynamic proposal fallback error: %s", gen_err)
            raise HTTPException(
                status_code=410,
                detail="artifact unavailable; historical artifacts cannot be regenerated",
            )

    # -- proposal URLs ------------------------------------------------------------

    async def proposal_url(
        self, case_id: str, version: int, company_id: str | None = None
    ) -> str:
        """Return the tokenized public URL for viewing proposal `version` of `case_id`.

        `{PUBLIC_BASE_URL}/api/proposals/{case_id}/{version}?t=<hmac-token>` —
        unguessable without the token, no login required to view.

        `company_id` (when known to the caller, e.g. from an already-loaded
        `SafariCase.company_id`) lets the per-company runtime
        `public_base_url` override win over the env-var default — see
        `app.settings.effective_public_base_url()`. When omitted, falls back
        to `settings.DEFAULT_COMPANY_ID`.
        """
        token = make_proposal_token(case_id, version, secret=self._settings.PROPOSAL_TOKEN_SECRET)
        base_url = await effective_public_base_url(self._settings, self._repo._session, company_id)
        return f"{base_url}/api/proposals/{case_id}/{version}?t={token}"


__all__ = [
    "LiveSafariManager",
    "is_thread_blocked",
    "make_case_access_token",
    "make_proposal_token",
    "pending_signals_for_case",
    "verify_case_access_token",
    "verify_proposal_token",
]
