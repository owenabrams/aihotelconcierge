"""Tenant permissions are narrowed to explicit claims."""

import pytest

from app.auth import Principal
from app.tenant_permissions import (
    CATALOGUE_CURATE,
    PROPOSAL_APPROVE,
    PROPOSAL_EDIT_CONTENT,
    PROPOSAL_EDIT_PRICING,
    PROPOSAL_SEND,
    has_tenant_permission,
    normalize_permissions,
    require_permissions,
)


def test_only_known_explicit_permission_claims_are_retained() -> None:
    assert normalize_permissions([PROPOSAL_SEND, "unknown.permission"]) == frozenset(
        {PROPOSAL_SEND}
    )
    assert normalize_permissions("proposal:send") == frozenset()


def test_dot_permission_names_are_retired_before_route_consumption() -> None:
    with pytest.raises(ValueError, match="retired"):
        require_permissions(["proposal.send"])
    assert require_permissions([PROPOSAL_SEND]) == frozenset({PROPOSAL_SEND})
    assert require_permissions([PROPOSAL_EDIT_CONTENT, PROPOSAL_EDIT_PRICING]) == frozenset(
        {PROPOSAL_EDIT_CONTENT, PROPOSAL_EDIT_PRICING}
    )
    with pytest.raises(ValueError, match="duplicate"):
        require_permissions([PROPOSAL_SEND, PROPOSAL_SEND])


def test_explicit_permissions_and_super_admin_are_authorized() -> None:
    operator = Principal(
        uid="operator",
        email="operator@example.com",
        is_staff=True,
        permissions=frozenset({PROPOSAL_APPROVE}),
    )
    super_admin = Principal(uid="root", email=None, is_staff=True, company_id="*")

    assert has_tenant_permission(operator, PROPOSAL_APPROVE)
    assert not has_tenant_permission(operator, PROPOSAL_SEND)
    assert has_tenant_permission(super_admin, CATALOGUE_CURATE)


def test_staff_role_does_not_expand_explicit_claims() -> None:
    staff = Principal(uid="staff", email=None, is_staff=True)
    assert not has_tenant_permission(staff, PROPOSAL_SEND)


def test_non_staff_never_receives_tenant_permissions() -> None:
    client = Principal(
        uid="client",
        email="client@example.com",
        is_staff=False,
        permissions=frozenset({PROPOSAL_SEND}),
    )

    assert not has_tenant_permission(client, PROPOSAL_SEND)
