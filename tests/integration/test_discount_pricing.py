"""Focused discount-policy behavior for proposal generation."""

from __future__ import annotations

import pytest

from app.settings import get_settings

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


async def _qualified_case(api_client) -> str:
    created = await api_client.post(
        "/api/cases", json={"name": "Discount Test", "email": "discount@example.com"}
    )
    case_id = created.json()["case"]["id"]
    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Discount Test", "email": "discount@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert lead.status_code == 200, lead.text
    return case_id


async def _set_review_mode(api_client) -> None:
    response = await api_client.put(
        f"/api/admin/tenant-controls?company_id={get_settings().DEFAULT_COMPANY_ID}",
        json={"proposal_mode": "operator_review"},
    )
    assert response.status_code == 200, response.text


async def test_company_runtime_discount_cap_is_applied_and_returned(api_client) -> None:
    await _set_review_mode(api_client)
    runtime = await api_client.put(
        "/api/admin/runtime-settings", json={"max_discount_pct": 7}
    )
    assert runtime.status_code == 200, runtime.text

    case_id = await _qualified_case(api_client)
    response = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": PACKAGE_ID,
            "party_size": 2,
            "month": "jul",
            "adjustments": {"discount_pct": 12},
        },
        headers=internal_headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "draft"
    assert body["discount_pct_requested"] == 12
    assert body["discount_pct_applied"] == 7
    assert body["discount_pct_cap"] == 7
    assert body["discount_capped"] is True


async def test_staff_approved_discount_over_company_cap_is_applied(api_client) -> None:
    await _set_review_mode(api_client)
    runtime = await api_client.put(
        "/api/admin/runtime-settings", json={"max_discount_pct": 7}
    )
    assert runtime.status_code == 200, runtime.text
    case_id = await _qualified_case(api_client)

    escalation = await api_client.post(
        f"/internal/cases/{case_id}/escalations",
        json={"reason": "discount_over_policy", "context": "Client requested 15% off."},
        headers=internal_headers(),
    )
    assert escalation.status_code == 200, escalation.text
    resolved = await api_client.post(
        f"/api/cases/{case_id}/escalations/{escalation.json()['escalation_id']}/resolve",
        json={"resolution": "Approved one-time discount.", "approved_discount_pct": 15},
    )
    assert resolved.status_code == 200, resolved.text

    response = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": PACKAGE_ID,
            "party_size": 2,
            "month": "jul",
            "adjustments": {"discount_pct": 15, "approved_discount_pct": 15},
        },
        headers=internal_headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["discount_pct_requested"] == 15
    assert body["discount_pct_applied"] == 15
    assert body["discount_pct_cap"] == 15
    assert body["discount_capped"] is False


async def test_unverified_over_cap_discount_requires_re_escalation(api_client) -> None:
    await _set_review_mode(api_client)
    case_id = await _qualified_case(api_client)

    response = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": PACKAGE_ID,
            "party_size": 2,
            "month": "jul",
            "adjustments": {"discount_pct": 15, "approved_discount_pct": 15},
        },
        headers=internal_headers(),
    )

    assert response.status_code == 409
    assert "re-escalate" in response.json()["detail"]


async def test_extra_nights_returns_a_client_relayable_validation_error(api_client) -> None:
    await _set_review_mode(api_client)
    case_id = await _qualified_case(api_client)

    response = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": PACKAGE_ID,
            "party_size": 2,
            "month": "jul",
            "adjustments": {"extra_nights": 1},
        },
        headers=internal_headers(),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "extra nights would change the operator-authored itinerary; escalate to a salesperson"
    )


async def test_create_discount_honors_inactive_state(api_client) -> None:
    response = await api_client.post(
        "/api/admin/discounts",
        json={"code": "FUTURE15", "pct": 15, "is_active": False},
    )

    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False
