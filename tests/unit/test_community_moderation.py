"""Table-driven policy tests for community presence, blocks and moderation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.community_moderation import (
    MODERATION_ROLES,
    REPORT_OUTCOMES,
    REPORT_REASONS,
    BlockRecord,
    MembershipRecord,
    ModerationActor,
    ModerationQueue,
    PresenceRequest,
    ReportRecord,
    blocks_prevent_visibility,
    consent_withdrawal_invalidates,
    evaluate_presence_request,
    next_consent_epoch,
    redact_report_context,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
WINDOW_START = NOW - timedelta(hours=1)
WINDOW_END = NOW + timedelta(hours=1)


def membership(**overrides) -> MembershipRecord:
    base: dict = {
        "member_id": "member-1",
        "case_id": "case-1",
        "tenant_id": "tenant-1",
        "operator_id": "operator-1",
        "reserve_id": "reserve-1",
        "account_id": "account-1",
        "booking_active": True,
        "adult_status": "verified",
        "consent_epoch": 2,
        "window_start": WINDOW_START,
        "window_end": WINDOW_END,
        "suspended_until": None,
    }
    base.update(overrides)
    return MembershipRecord(**base)


def request(**overrides) -> PresenceRequest:
    base: dict = {
        "member_id": "member-1",
        "tenant_id": "tenant-1",
        "operator_id": "operator-1",
        "reserve_id": "reserve-1",
        "authenticated_account": True,
        "via_shared_case_token": False,
        "is_staff": False,
        "now": NOW,
        "token_consent_epoch": 2,
        "session_consent_epoch": 2,
        "token_window": (WINDOW_START, WINDOW_END),
    }
    base.update(overrides)
    return PresenceRequest(**base)


def report(report_id: str = "report-1", **overrides) -> ReportRecord:
    base: dict = {
        "report_id": report_id,
        "reporter_member_id": "member-1",
        "subject_member_id": "member-2",
        "reason": "harassment",
        "created_at": NOW,
    }
    base.update(overrides)
    return ReportRecord(**base)


# ---------------------------------------------------------------------------
# Presence eligibility policy (table-driven)
# ---------------------------------------------------------------------------

CASES = [
    # (label, membership overrides, request overrides, keyword overrides, expected reasons)
    ("verified_adult_within_window", {}, {}, {}, ()),
    ("membership_unknown", None, {}, {}, ("membership_unknown",)),
    (
        "age_unknown_fails_closed",
        {"adult_status": "unknown"},
        {},
        {},
        ("adult_status_unknown",),
    ),
    ("minor_excluded", {"adult_status": "minor"}, {}, {}, ("adult_status_minor",)),
    (
        "vulnerable_excluded",
        {"adult_status": "vulnerable"},
        {},
        {},
        ("adult_status_vulnerable",),
    ),
    ("booking_inactive", {"booking_active": False}, {}, {}, ("booking_inactive",)),
    (
        "suspended_member",
        {"suspended_until": WINDOW_END},
        {},
        {},
        ("member_suspended",),
    ),
    ("reserve_scope_mismatch", {}, {"reserve_id": "reserve-2"}, {}, ("scope_mismatch",)),
    ("staff_presence_misuse", {}, {"is_staff": True}, {}, ("staff_presence_misuse",)),
    (
        "shared_family_case_token_insufficient",
        {},
        {"via_shared_case_token": True},
        {},
        ("shared_case_token_insufficient",),
    ),
    (
        "no_individual_identity",
        {"account_id": None},
        {"authenticated_account": False},
        {},
        ("individual_identity_required",),
    ),
    ("token_consent_epoch_stale", {}, {"token_consent_epoch": 1}, {}, ("token_consent_stale",)),
    (
        "session_consent_epoch_stale",
        {},
        {"session_consent_epoch": 1},
        {},
        ("session_consent_stale",),
    ),
    (
        "presence_window_unknown",
        {"window_start": None, "window_end": None},
        {},
        {},
        ("presence_window_unknown",),
    ),
    (
        "outside_time_window",
        {},
        {"now": WINDOW_END + timedelta(minutes=1)},
        {},
        ("outside_presence_window",),
    ),
    (
        "time_window_change_invalidates_ticket",
        {},
        {"token_window": (WINDOW_START, WINDOW_END + timedelta(hours=1))},
        {},
        ("presence_window_changed",),
    ),
    (
        "policy_store_unavailable",
        {},
        {},
        {"policy_store_available": False},
        ("policy_store_unavailable",),
    ),
    (
        "audit_sink_unavailable",
        {},
        {},
        {"audit_sink_available": False},
        ("audit_sink_unavailable",),
    ),
    (
        "per_reserve_live_kill",
        {},
        {},
        {"reserve_live_enabled": False},
        ("reserve_live_disabled",),
    ),
    (
        "dependency_failures_stack",
        {},
        {},
        {"policy_store_available": False, "audit_sink_available": False},
        ("policy_store_unavailable", "audit_sink_unavailable"),
    ),
]


@pytest.mark.parametrize(
    ("label", "membership_overrides", "request_overrides", "kwargs", "expected"),
    CASES,
    ids=[case[0] for case in CASES],
)
def test_presence_request_policy_table(
    label, membership_overrides, request_overrides, kwargs, expected
):
    record = None if membership_overrides is None else membership(**membership_overrides)
    decision = evaluate_presence_request(record, request(**request_overrides), **kwargs)

    assert decision.allowed == (not expected)
    assert decision.reasons == expected


def test_membership_unknown_is_fail_closed():
    decision = evaluate_presence_request(None, request())
    assert not decision.allowed
    assert decision.reasons == ("membership_unknown",)


def test_consent_withdrawal_advances_epoch_and_invalidates_tickets():
    assert next_consent_epoch(2) == 3
    assert next_consent_epoch(0) == 1
    assert consent_withdrawal_invalidates(token_epoch=1, current_epoch=2)
    assert not consent_withdrawal_invalidates(token_epoch=2, current_epoch=2)


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def test_blocks_are_symmetric_and_active_only():
    blocks = [
        BlockRecord("b1", "member-1", "member-2", NOW, active=True),
        BlockRecord("b2", "member-1", "member-3", NOW, active=False),
    ]
    assert blocks_prevent_visibility("member-1", "member-2", blocks)
    assert blocks_prevent_visibility("member-2", "member-1", blocks)
    assert not blocks_prevent_visibility("member-1", "member-3", blocks)
    assert not blocks_prevent_visibility("member-2", "member-3", blocks)
    assert not blocks_prevent_visibility("member-2", "member-3", [])


# ---------------------------------------------------------------------------
# Reports: no exact contact location in a normal report
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("lat", -1.35),
        ("lng", 36.85),
        ("latitude", -1.35),
        ("longitude", 36.85),
        ("coords", (-1.35, 36.85)),
        ("coordinates", {"lat": -1.35, "lng": 36.85}),
        ("exact_location", "under the acacia tree"),
        ("geometry", {"type": "Point"}),
    ],
)
def test_report_context_redacts_exact_locations(key, value):
    context = {key: value, "note": "verbal abuse", "coarse_place_label": "north plains"}
    redacted = redact_report_context(context)

    assert key not in redacted
    assert redacted["note"] == "verbal abuse"
    assert redacted["coarse_place_label"] == "north plains"


def test_submitted_report_never_keeps_exact_contact_location():
    queue = ModerationQueue()
    assert queue.submit(
        report(),
        context={"lat": -1.35, "lng": 36.85, "coarse_place_label": "river crossing"},
        now=NOW,
    ).ok

    stored = queue.get("report-1")
    assert stored.context == {"coarse_place_label": "river crossing"}
    assert stored.report.coarse_place_label is None


@pytest.mark.parametrize("reason", REPORT_REASONS)
def test_supported_report_reasons_are_accepted(reason):
    queue = ModerationQueue()
    assert queue.submit(report(report_id=f"report-{reason}", reason=reason), now=NOW).ok


def test_unsupported_and_duplicate_reports_are_rejected():
    queue = ModerationQueue()
    rejected = queue.submit(report(report_id="report-x", reason="vendetta"), now=NOW)
    assert not rejected.ok
    assert rejected.reasons == ("unsupported_reason:vendetta",)

    assert queue.submit(report(), now=NOW).ok
    duplicate = queue.submit(report(), now=NOW)
    assert not duplicate.ok
    assert duplicate.reasons == ("duplicate_report",)


# ---------------------------------------------------------------------------
# Moderation queue: least privilege, ownership, outcomes, audited decisions
# ---------------------------------------------------------------------------


def owner() -> ModerationActor:
    return ModerationActor("staff-owner", "moderation_owner")


def moderator(staff_id: str = "staff-mod") -> ModerationActor:
    return ModerationActor(staff_id, "moderator")


@pytest.mark.parametrize("role", MODERATION_ROLES)
def test_moderation_roles_can_acknowledge(role):
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)
    assert queue.acknowledge("report-1", ModerationActor("s1", role), now=NOW).ok


@pytest.mark.parametrize("role", ["support", "viewer", "content_editor", ""])
def test_non_moderation_roles_cannot_touch_the_queue(role):
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)
    actor = ModerationActor("staff-x", role)

    assert not queue.acknowledge("report-1", actor, now=NOW).ok
    assert not queue.assign("report-1", actor, "staff-mod", now=NOW).ok
    assert not queue.resolve("report-1", actor, "hide", now=NOW).ok
    assert not queue.escalate("report-1", actor, reason="abuse", now=NOW).ok
    assert queue.get("report-1").status == "pending"
    assert [entry["action"] for entry in queue.audit_entries()] == ["submit"]


def test_unknown_report_is_rejected():
    queue = ModerationQueue()
    assert queue.acknowledge("missing", owner(), now=NOW).reasons == ("report_unknown",)


def test_acknowledge_assign_and_resolve_flow_is_audited():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)

    assert queue.acknowledge("report-1", moderator(), now=NOW).ok
    acknowledged = queue.get("report-1")
    assert acknowledged.status == "acknowledged"
    assert acknowledged.acknowledged_by == "staff-mod"

    assert queue.assign("report-1", moderator(), "staff-mod", now=NOW).ok
    assert queue.get("report-1").status == "in_review"

    decision = queue.resolve("report-1", moderator("staff-mod"), "hide", now=NOW)
    assert decision.ok
    resolved = queue.get("report-1")
    assert resolved.status == "resolved"
    assert resolved.outcome == "hide"
    assert resolved.resolved_by == "staff-mod"

    actions = [entry["action"] for entry in queue.audit_entries()]
    assert actions == ["submit", "acknowledge", "assign", "resolve"]
    assert all(entry["at"] == NOW.isoformat() for entry in queue.audit_entries())


def test_assign_is_reviewer_owned_and_owner_may_reassign():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)

    assert queue.assign("report-1", moderator("staff-a"), "staff-a", now=NOW).ok

    # A different moderator may not take over an owned case; the owner may.
    assert queue.assign("report-1", moderator("staff-b"), "staff-b", now=NOW).reasons == (
        "reviewer_owned",
    )
    assert queue.get("report-1").reviewer_id == "staff-a"
    assert queue.assign("report-1", owner(), "staff-b", now=NOW).ok
    assert queue.get("report-1").reviewer_id == "staff-b"


@pytest.mark.parametrize("outcome", REPORT_OUTCOMES)
def test_assigned_reviewer_or_owner_resolves_any_supported_outcome(outcome):
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)
    queue.assign("report-1", moderator("staff-a"), "staff-a", now=NOW)

    assert queue.resolve("report-1", moderator("staff-a"), outcome, now=NOW).ok
    assert queue.get("report-1").outcome == outcome


def test_unassigned_reviewer_cannot_resolve_another_moderators_case():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)
    queue.assign("report-1", moderator("staff-a"), "staff-a", now=NOW)

    blocked = queue.resolve("report-1", moderator("staff-b"), "hide", now=NOW)
    assert not blocked.ok
    assert blocked.reasons == ("not_assigned_reviewer",)
    assert queue.get("report-1").status == "in_review"

    assert queue.resolve("report-1", owner(), "hide", now=NOW).ok


def test_resolution_twice_is_refused():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)
    queue.resolve("report-1", owner(), "dismiss", now=NOW)

    again = queue.resolve("report-1", owner(), "hide", now=NOW)
    assert not again.ok
    assert again.reasons == ("already_resolved",)


def test_unsupported_outcome_is_refused():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)

    refused = queue.resolve("report-1", owner(), "ban_forever", now=NOW)
    assert not refused.ok
    assert refused.reasons == ("unsupported_outcome:ban_forever",)


def test_escalation_requires_a_reason_and_flags_the_case():
    queue = ModerationQueue()
    queue.submit(report(), now=NOW)

    missing = queue.escalate("report-1", moderator(), reason="   ", now=NOW)
    assert not missing.ok
    assert missing.reasons == ("escalation_reason_required",)

    assert queue.escalate("report-1", moderator(), reason="repeat harassment", now=NOW).ok
    case = queue.get("report-1")
    assert case.escalated is True
    assert case.status == "in_review"


def test_submit_also_fails_closed_when_audit_sink_is_unavailable():
    queue = ModerationQueue(audit_sink_available=False)

    assert not queue.submit(report(), now=NOW).ok
    assert queue.get("report-1") is None
    assert queue.audit_entries() == []


def test_audit_sink_unavailable_refuses_state_changes():
    queue = ModerationQueue(audit_sink_available=False)
    # Seed a case directly to test transitions while the audit sink is down.
    from app.community_moderation import ModerationCase

    seeded = ModerationCase(report=report())
    queue._cases["report-1"] = seeded
    actor = owner()

    assert queue.acknowledge("report-1", actor, now=NOW).reasons == ("audit_sink_unavailable",)
    assert queue.assign("report-1", actor, "staff-a", now=NOW).reasons == (
        "audit_sink_unavailable",
    )
    assert queue.escalate("report-1", actor, reason="abuse", now=NOW).reasons == (
        "audit_sink_unavailable",
    )
    assert queue.resolve("report-1", actor, "hide", now=NOW).reasons == ("audit_sink_unavailable",)

    assert seeded.status == "pending"
    assert seeded.escalated is False
    assert queue.audit_entries() == []
