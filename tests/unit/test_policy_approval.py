"""Table-driven tests for the live-community policy approval registry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.community_moderation import (
    APPROVAL_REQUIREMENTS,
    APPROVAL_STATUSES,
    ApprovalRecord,
    activation_blocked_reasons,
    approval_gaps,
    client_policy_config,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)

# Fields that must never appear in client-facing policy config: approver
# identity, evidence references and any legal-document or identity-proof
# payload.
FORBIDDEN_CLIENT_KEYS = (
    "approver",
    "approved_at",
    "expires_at",
    "legal_text",
    "identity_document",
    "evidence",
    "reference",
)


def approved_record(requirement: str, **overrides) -> ApprovalRecord:
    base: dict = {
        "requirement": requirement,
        "version": "v1",
        "status": "approved",
        "approver": "safety-owner",
        "approved_at": NOW - timedelta(days=1),
        "expires_at": NOW + timedelta(days=30),
    }
    base.update(overrides)
    return ApprovalRecord(**base)


def full_registry() -> list[ApprovalRecord]:
    return [approved_record(requirement) for requirement in APPROVAL_REQUIREMENTS]


@pytest.mark.parametrize(
    ("overrides", "expected_suffix"),
    [
        ({"status": "pending"}, "pending"),
        ({"status": "revoked"}, "revoked"),
        ({"approver": "  "}, "no_approver"),
        ({"expires_at": NOW - timedelta(minutes=1)}, "expired"),
    ],
    ids=["pending", "revoked", "blank_approver", "expired"],
)
def test_non_compliant_records_fail_closed(overrides, expected_suffix):
    records = [
        approved_record(record.requirement, **overrides)
        if record.requirement == "privacy_notice_dpia"
        else record
        for record in full_registry()
    ]

    gaps = approval_gaps(records, now=NOW)

    assert gaps == [f"privacy_notice_dpia:{expected_suffix}"]


def test_expiry_boundary_is_inclusive():
    boundary = approved_record("privacy_notice_dpia", expires_at=NOW)
    records = [
        boundary if record.requirement == "privacy_notice_dpia" else record
        for record in full_registry()
    ]

    assert "privacy_notice_dpia:expired" in approval_gaps(records, now=NOW)

    still_valid = approved_record("privacy_notice_dpia", expires_at=NOW + timedelta(seconds=1))
    records = [
        still_valid if record.requirement == "privacy_notice_dpia" else record
        for record in full_registry()
    ]

    assert approval_gaps(records, now=NOW) == []


def test_missing_record_fails_closed():
    records = [r for r in full_registry() if r.requirement != "moderation_owner"]

    assert approval_gaps(records, now=NOW) == ["moderation_owner:missing"]


def test_partial_registry_reports_every_gap():
    records = full_registry()[:3]

    gaps = approval_gaps(records, now=NOW)

    assert gaps == [f"{requirement}:missing" for requirement in APPROVAL_REQUIREMENTS[3:]]


@pytest.mark.parametrize("status", APPROVAL_STATUSES)
def test_unknown_and_known_statuses(status):
    if status in {"pending", "approved", "revoked"}:
        assert approved_record("emergency_operators", status=status).status == status


@pytest.mark.parametrize(
    ("requirement", "status"),
    [("not_a_gate", "approved"), ("privacy_notice_dpia", "approved_maybe")],
)
def test_invalid_records_are_rejected(requirement, status):
    with pytest.raises(ValueError):
        ApprovalRecord(
            requirement=requirement,
            version="v1",
            status=status,
            approver="safety-owner",
        )


def test_satisfied_registry_has_no_gaps():
    assert approval_gaps(full_registry(), now=NOW) == []


# ---------------------------------------------------------------------------
# Client-facing config projection
# ---------------------------------------------------------------------------


def test_client_config_exposes_only_version_and_status():
    config = client_policy_config(full_registry())

    assert set(config) == set(APPROVAL_REQUIREMENTS)
    for entry in config.values():
        assert set(entry) == {"version", "status"}
        assert entry == {"version": "v1", "status": "approved"}


def test_client_config_never_carries_approver_identity_or_legal_payload():
    records = [
        approved_record(
            "privacy_notice_dpia",
            approver="J. Doe (DPO)",
            approved_at=NOW,
            expires_at=NOW,
        )
    ]

    config = client_policy_config(records)

    serialized = repr(config)
    for forbidden in FORBIDDEN_CLIENT_KEYS:
        assert forbidden not in serialized
    assert "J. Doe" not in serialized
    # Long legal-document or identity-proof blobs cannot hide in values.
    assert all(len(value) < 120 for entry in config.values() for value in entry.values())


def test_client_config_of_empty_registry_is_empty():
    assert client_policy_config([]) == {}


# ---------------------------------------------------------------------------
# Activation gates
# ---------------------------------------------------------------------------


def test_activation_requires_explicit_reserve_live_enable():
    # Restrictive default: the per-reserve live kill is off.
    blockers = activation_blocked_reasons(full_registry(), now=NOW)
    assert blockers == ["reserve_live_disabled"]

    assert (
        activation_blocked_reasons(
            full_registry(), now=NOW, reserve_live_enabled=True
        )
        == []
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"policy_store_available": False},
        {"audit_sink_available": False},
    ],
    ids=["policy_store", "audit_sink"],
)
def test_dependency_unavailability_blocks_activation(kwargs):
    blockers = activation_blocked_reasons(
        full_registry(), now=NOW, reserve_live_enabled=True, **kwargs
    )

    assert len(blockers) == 1
    assert blockers[0].endswith("_unavailable")


def test_unsatisfied_registry_blocks_activation_with_all_gaps():
    blockers = activation_blocked_reasons([], now=NOW, reserve_live_enabled=True)

    assert blockers == [f"{requirement}:missing" for requirement in APPROVAL_REQUIREMENTS]


def test_expired_approval_blocks_activation():
    records = [
        approved_record(
            "adult_verification_process",
            expires_at=NOW - timedelta(days=1),
        )
    ]

    blockers = activation_blocked_reasons(records, now=NOW, reserve_live_enabled=True)

    assert "adult_verification_process:expired" in blockers
    # Missing gates and the expired gate are all reported together.
    assert len(blockers) == len(APPROVAL_REQUIREMENTS)
