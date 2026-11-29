"""Fail-closed community safety policy: approvals, presence eligibility, moderation.

This module is the policy boundary for exact live-community presence, member
blocks and the report/moderation queue. It stores only statuses, coarse
labels and references: legal documents, identity proofs and exact contact
coordinates never live here or in any client config derived from it. Every
check fails closed when evidence, the policy store or the audit sink is
unavailable, and restrictive defaults (per-reserve live kill off) are
deployable before any production cohort is activated.

Route adapters and repositories stay thin; persistence for these records is
owned by the control-plane storage layer, not by this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Mapping

__all__ = [
    "APPROVAL_REQUIREMENTS",
    "APPROVAL_STATUSES",
    "ApprovalRecord",
    "BlockRecord",
    "MODERATION_ROLES",
    "MembershipRecord",
    "ModerationActor",
    "ModerationCase",
    "ModerationDecision",
    "ModerationQueue",
    "PRESENCE_WINDOW_FIELDS",
    "PresenceDecision",
    "PresenceRequest",
    "REDACTED_REPORT_KEYS",
    "REPORT_OUTCOMES",
    "REPORT_REASONS",
    "ReportRecord",
    "activation_blocked_reasons",
    "approval_gaps",
    "blocks_prevent_visibility",
    "can_moderate",
    "client_policy_config",
    "consent_withdrawal_invalidates",
    "evaluate_presence_request",
    "next_consent_epoch",
    "redact_report_context",
]


# ---------------------------------------------------------------------------
# Approval registry
# ---------------------------------------------------------------------------

APPROVAL_REQUIREMENTS: tuple[str, ...] = (
    "operator_reserve_geography",
    "adult_verification_process",
    "vulnerability_exclusion",
    "source_model_rights",
    "privacy_notice_dpia",
    "retention_and_residency",
    "provider_browser_key_restrictions",
    "emergency_operators",
    "moderation_owner",
)

APPROVAL_STATUSES: tuple[str, ...] = ("pending", "approved", "revoked")


@dataclass(frozen=True)
class ApprovalRecord:
    """One approval gate. Stores version/status/approver metadata only.

    ``approver`` is a role or named owner for audit purposes; legal
    documents, DPIA text and identity evidence are referenced elsewhere and
    must never be embedded here or in client-facing config.
    """

    requirement: str
    version: str
    status: str
    approver: str
    approved_at: datetime | None = None
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.requirement not in APPROVAL_REQUIREMENTS:
            raise ValueError(f"unknown approval requirement: {self.requirement}")
        if self.status not in APPROVAL_STATUSES:
            raise ValueError(f"unknown approval status: {self.status}")


def approval_gaps(records: Iterable[ApprovalRecord], *, now: datetime) -> list[str]:
    """Return unmet approval gates. Empty list means the registry is satisfied.

    Missing records, non-approved or revoked status, blank approvers and
    expired approvals all fail closed.
    """

    by_requirement: dict[str, ApprovalRecord] = {}
    for record in records:
        by_requirement[record.requirement] = record
    gaps: list[str] = []
    for requirement in APPROVAL_REQUIREMENTS:
        record = by_requirement.get(requirement)
        if record is None:
            gaps.append(f"{requirement}:missing")
            continue
        if record.status != "approved":
            gaps.append(f"{requirement}:{record.status}")
            continue
        if not record.approver.strip():
            gaps.append(f"{requirement}:no_approver")
            continue
        if record.expires_at is not None and record.expires_at <= now:
            gaps.append(f"{requirement}:expired")
    return gaps


def client_policy_config(
    records: Iterable[ApprovalRecord],
) -> dict[str, dict[str, str]]:
    """Project registry records into a safe client-facing config.

    Only requirement, version and status are exposed. Approver identity,
    timestamps, references and any legal-document or identity-proof content
    are deliberately excluded; the client can show "policy vX approved" and
    nothing more.
    """

    return {
        record.requirement: {"version": record.version, "status": record.status}
        for record in records
    }


def activation_blocked_reasons(
    records: Iterable[ApprovalRecord],
    *,
    now: datetime,
    policy_store_available: bool = True,
    audit_sink_available: bool = True,
    reserve_live_enabled: bool = False,
) -> list[str]:
    """List every blocker for activating exact live-community presence.

    Restrictive default: the per-reserve live kill is off unless explicitly
    enabled, so presence stays disabled before and after activation until
    each gate is satisfied. Unknown compliance or moderation ownership in a
    geography means a disabled community there, never a loosely scoped
    workaround.
    """

    blockers = approval_gaps(records, now=now)
    if not policy_store_available:
        blockers.append("policy_store_unavailable")
    if not audit_sink_available:
        blockers.append("audit_sink_unavailable")
    if not reserve_live_enabled:
        blockers.append("reserve_live_disabled")
    return blockers


# ---------------------------------------------------------------------------
# Membership and presence eligibility
# ---------------------------------------------------------------------------

PRESENCE_WINDOW_FIELDS: tuple[str, ...] = ("window_start", "window_end")


@dataclass(frozen=True)
class MembershipRecord:
    """Verified membership bound to an authenticated individual account.

    ``adult_status`` is restricted eligibility status only:
    ``verified`` | ``unknown`` | ``minor`` | ``vulnerable``. Identity
    documents, dates of birth and vulnerability reasons are never carried in
    membership payloads; unknown eligibility fails closed. A shared
    family/group case token cannot establish membership.
    """

    member_id: str
    case_id: str
    tenant_id: str
    operator_id: str
    reserve_id: str
    account_id: str | None
    booking_active: bool
    adult_status: str
    consent_epoch: int
    window_start: datetime | None
    window_end: datetime | None
    suspended_until: datetime | None = None


@dataclass(frozen=True)
class PresenceRequest:
    """One presence request evaluated against the current membership.

    ``token_consent_epoch`` is the epoch baked into the stream ticket;
    ``session_consent_epoch`` is the epoch the gateway session was opened
    under. ``token_window`` records the presence window the ticket was minted
    for so a time-window change invalidates outstanding tickets.
    """

    member_id: str
    tenant_id: str
    operator_id: str
    reserve_id: str
    authenticated_account: bool
    via_shared_case_token: bool
    is_staff: bool
    now: datetime
    token_consent_epoch: int
    session_consent_epoch: int
    token_window: tuple[datetime | None, datetime | None]


@dataclass(frozen=True)
class PresenceDecision:
    allowed: bool
    reasons: tuple[str, ...] = ()


def evaluate_presence_request(
    membership: MembershipRecord | None,
    request: PresenceRequest,
    *,
    policy_store_available: bool = True,
    audit_sink_available: bool = True,
    reserve_live_enabled: bool = True,
) -> PresenceDecision:
    """Decide one exact-presence request; deny means no coordinates flow.

    All dependency failures (policy store, audit sink, per-reserve kill) deny
    closed. Consent epochs must match across membership, session and ticket,
    the request must be inside the current presence window minted into the
    ticket, and staff accounts are never community presence participants.
    """

    reasons: list[str] = []
    if not policy_store_available:
        reasons.append("policy_store_unavailable")
    if not audit_sink_available:
        reasons.append("audit_sink_unavailable")
    if not reserve_live_enabled:
        reasons.append("reserve_live_disabled")
    if membership is None:
        reasons.append("membership_unknown")
        return PresenceDecision(allowed=False, reasons=tuple(reasons))

    if membership.adult_status != "verified":
        reasons.append(f"adult_status_{membership.adult_status}")
    if not membership.booking_active:
        reasons.append("booking_inactive")
    if membership.suspended_until is not None and request.now < membership.suspended_until:
        reasons.append("member_suspended")
    if (
        membership.tenant_id != request.tenant_id
        or membership.operator_id != request.operator_id
        or membership.reserve_id != request.reserve_id
    ):
        reasons.append("scope_mismatch")
    if request.is_staff:
        reasons.append("staff_presence_misuse")
    if request.via_shared_case_token:
        reasons.append("shared_case_token_insufficient")
    elif not request.authenticated_account or membership.account_id is None:
        reasons.append("individual_identity_required")

    current_epoch = membership.consent_epoch
    if request.token_consent_epoch != current_epoch:
        reasons.append("token_consent_stale")
    if request.session_consent_epoch != current_epoch:
        reasons.append("session_consent_stale")

    if membership.window_start is None or membership.window_end is None:
        reasons.append("presence_window_unknown")
    else:
        if not membership.window_start <= request.now <= membership.window_end:
            reasons.append("outside_presence_window")
        if request.token_window != (membership.window_start, membership.window_end):
            reasons.append("presence_window_changed")

    return PresenceDecision(allowed=not reasons, reasons=tuple(reasons))


def next_consent_epoch(current_epoch: int) -> int:
    """Consent withdrawal or re-grant must advance the epoch."""

    return current_epoch + 1


def consent_withdrawal_invalidates(token_epoch: int, current_epoch: int) -> bool:
    """True when a ticket or session predates a consent change."""

    return token_epoch != current_epoch


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BlockRecord:
    block_id: str
    blocker_member_id: str
    blocked_member_id: str
    created_at: datetime
    active: bool = True


def blocks_prevent_visibility(
    member_id_a: str, member_id_b: str, blocks: Iterable[BlockRecord]
) -> bool:
    """Blocks are symmetric: either side's block hides both from each other."""

    pair = {member_id_a, member_id_b}
    return any(
        block.active and {block.blocker_member_id, block.blocked_member_id} == pair
        for block in blocks
    )


# ---------------------------------------------------------------------------
# Reports and the moderation queue
# ---------------------------------------------------------------------------

REPORT_REASONS: tuple[str, ...] = (
    "harassment",
    "location_spoofing",
    "boundary_probing",
    "compromised_case_link",
    "other",
)

REPORT_OUTCOMES: tuple[str, ...] = ("hide", "suspend", "dismiss", "escalate")

MODERATION_ROLES: tuple[str, ...] = ("moderation_owner", "moderator")

REDACTED_REPORT_KEYS: tuple[str, ...] = (
    "lat",
    "lng",
    "latitude",
    "longitude",
    "coords",
    "coordinates",
    "exact_location",
    "geometry",
)


@dataclass(frozen=True)
class ReportRecord:
    """A traveler report. Carries no exact contact location by construction.

    Context attached to a report passes through :func:`redact_report_context`,
    so a normal report never needs (or keeps) a copied exact location; only a
    coarse approved place label may be stored.
    """

    report_id: str
    reporter_member_id: str
    subject_member_id: str
    reason: str
    created_at: datetime
    note: str = ""
    coarse_place_label: str | None = None


def redact_report_context(context: Mapping[str, object]) -> dict[str, object]:
    """Strip exact-coordinate keys from report context, keep coarse labels."""

    return {
        key: value
        for key, value in context.items()
        if key not in REDACTED_REPORT_KEYS
    }


@dataclass(frozen=True)
class ModerationActor:
    """Staff actor with a role; least privilege is enforced per transition."""

    staff_id: str
    role: str


def can_moderate(actor: ModerationActor) -> bool:
    return actor.role in MODERATION_ROLES


@dataclass
class ModerationCase:
    report: ReportRecord
    status: str = "pending"
    reviewer_id: str | None = None
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    outcome: str | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    escalated: bool = False
    context: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ModerationDecision:
    ok: bool
    reasons: tuple[str, ...] = ()


class ModerationQueue:
    """Acknowledge / assign / resolve / escalate flow with audited decisions.

    Every accepted transition writes an audit entry (actor, role, action,
    time). If the audit sink is unavailable the queue refuses state changes
    instead of recording unaudited moderation actions. Reviewer ownership is
    enforced: only the assigned reviewer or a moderation owner resolves a
    case, and only a moderation owner reassigns it.
    """

    def __init__(self, *, audit_sink_available: bool = True) -> None:
        self._cases: dict[str, ModerationCase] = {}
        self._audit: list[dict[str, object]] = []
        self.audit_sink_available = audit_sink_available

    def get(self, report_id: str) -> ModerationCase | None:
        return self._cases.get(report_id)

    def cases(self) -> list[ModerationCase]:
        return list(self._cases.values())

    def audit_entries(self) -> list[dict[str, object]]:
        return list(self._audit)

    def _record_audit(self, entry: dict[str, object]) -> ModerationDecision:
        if not self.audit_sink_available:
            return ModerationDecision(ok=False, reasons=("audit_sink_unavailable",))
        self._audit.append(entry)
        return ModerationDecision(ok=True)

    def submit(
        self,
        report: ReportRecord,
        *,
        context: Mapping[str, object] | None = None,
        now: datetime,
    ) -> ModerationDecision:
        if report.reason not in REPORT_REASONS:
            return ModerationDecision(
                ok=False, reasons=(f"unsupported_reason:{report.reason}",)
            )
        if report.report_id in self._cases:
            return ModerationDecision(ok=False, reasons=("duplicate_report",))
        decision = self._record_audit(
            {
                "action": "submit",
                "report_id": report.report_id,
                "reason": report.reason,
                "at": now.isoformat(),
            }
        )
        if not decision.ok:
            return decision
        self._cases[report.report_id] = ModerationCase(
            report=report,
            context=redact_report_context(context or {}),
        )
        return decision

    def acknowledge(
        self, report_id: str, actor: ModerationActor, *, now: datetime
    ) -> ModerationDecision:
        case = self._cases.get(report_id)
        if case is None:
            return ModerationDecision(ok=False, reasons=("report_unknown",))
        if not can_moderate(actor):
            return ModerationDecision(ok=False, reasons=("insufficient_role",))
        if case.status == "resolved":
            return ModerationDecision(ok=False, reasons=("already_resolved",))
        decision = self._record_audit(
            {
                "action": "acknowledge",
                "report_id": report_id,
                "actor": actor.staff_id,
                "role": actor.role,
                "at": now.isoformat(),
            }
        )
        if not decision.ok:
            return decision
        case.status = "acknowledged"
        case.acknowledged_at = now
        case.acknowledged_by = actor.staff_id
        return decision

    def assign(
        self,
        report_id: str,
        actor: ModerationActor,
        reviewer_id: str,
        *,
        now: datetime,
    ) -> ModerationDecision:
        case = self._cases.get(report_id)
        if case is None:
            return ModerationDecision(ok=False, reasons=("report_unknown",))
        if not can_moderate(actor):
            return ModerationDecision(ok=False, reasons=("insufficient_role",))
        if case.status == "resolved":
            return ModerationDecision(ok=False, reasons=("already_resolved",))
        if (
            case.reviewer_id is not None
            and case.reviewer_id != reviewer_id
            and actor.role != "moderation_owner"
        ):
            return ModerationDecision(ok=False, reasons=("reviewer_owned",))
        decision = self._record_audit(
            {
                "action": "assign",
                "report_id": report_id,
                "actor": actor.staff_id,
                "role": actor.role,
                "reviewer": reviewer_id,
                "at": now.isoformat(),
            }
        )
        if not decision.ok:
            return decision
        case.reviewer_id = reviewer_id
        case.status = "in_review"
        return decision

    def escalate(
        self,
        report_id: str,
        actor: ModerationActor,
        *,
        reason: str,
        now: datetime,
    ) -> ModerationDecision:
        case = self._cases.get(report_id)
        if case is None:
            return ModerationDecision(ok=False, reasons=("report_unknown",))
        if not can_moderate(actor):
            return ModerationDecision(ok=False, reasons=("insufficient_role",))
        if case.status == "resolved":
            return ModerationDecision(ok=False, reasons=("already_resolved",))
        if not reason.strip():
            return ModerationDecision(ok=False, reasons=("escalation_reason_required",))
        decision = self._record_audit(
            {
                "action": "escalate",
                "report_id": report_id,
                "actor": actor.staff_id,
                "role": actor.role,
                "escalation_reason": reason,
                "at": now.isoformat(),
            }
        )
        if not decision.ok:
            return decision
        case.escalated = True
        case.status = "in_review"
        return decision

    def resolve(
        self,
        report_id: str,
        actor: ModerationActor,
        outcome: str,
        *,
        now: datetime,
    ) -> ModerationDecision:
        case = self._cases.get(report_id)
        if case is None:
            return ModerationDecision(ok=False, reasons=("report_unknown",))
        if not can_moderate(actor):
            return ModerationDecision(ok=False, reasons=("insufficient_role",))
        if case.status == "resolved":
            return ModerationDecision(ok=False, reasons=("already_resolved",))
        if outcome not in REPORT_OUTCOMES:
            return ModerationDecision(
                ok=False, reasons=(f"unsupported_outcome:{outcome}",)
            )
        if (
            case.reviewer_id is not None
            and actor.staff_id != case.reviewer_id
            and actor.role != "moderation_owner"
        ):
            return ModerationDecision(ok=False, reasons=("not_assigned_reviewer",))
        decision = self._record_audit(
            {
                "action": "resolve",
                "report_id": report_id,
                "actor": actor.staff_id,
                "role": actor.role,
                "outcome": outcome,
                "at": now.isoformat(),
            }
        )
        if not decision.ok:
            return decision
        case.status = "resolved"
        case.outcome = outcome
        case.resolved_at = now
        case.resolved_by = actor.staff_id
        return decision
