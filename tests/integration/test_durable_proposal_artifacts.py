# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
"""Proposal revision routes read immutable stored artifacts only."""

from __future__ import annotations

from pathlib import Path

import pytest

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")


async def _create_proposal(api_client) -> tuple[str, str]:
    created = await api_client.post(
        "/api/cases", json={"name": "Amara", "email": "amara@example.com", "source": "website"}
    )
    case_id = created.json()["case"]["id"]
    captured = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Amara", "email": "amara@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert captured.status_code == 200
    proposal = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "tz-serengeti-budget-camping-6d", "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert proposal.status_code == 200, proposal.text
    return case_id, proposal.json()["url"].split("?t=", 1)[1]


async def test_premium_html_and_pdf_read_the_stored_revision(api_client) -> None:
    case_id, token = await _create_proposal(api_client)

    premium = await api_client.get(f"/api/proposals/{case_id}/1/premium", params={"t": token})
    assert premium.status_code == 200
    assert "text/html" in premium.headers["content-type"]

    pdf = await api_client.get(f"/api/proposals/{case_id}/1/pdf", params={"t": token})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["content-disposition"].startswith("attachment;")
    assert pdf.content.startswith(b"%PDF")


async def test_lost_historical_premium_artifact_is_honestly_unavailable(api_client) -> None:
    case_id, token = await _create_proposal(api_client)
    artifact_dir = Path("local_artifacts") / "safari" / case_id
    premium_paths = list(artifact_dir.glob("proposal-v1-premium-*.html"))
    assert len(premium_paths) == 1
    premium_paths[0].unlink()

    response = await api_client.get(f"/api/proposals/{case_id}/1/premium", params={"t": token})

    assert response.status_code == 410
    assert "cannot be regenerated" in response.json()["detail"]


async def test_premium_and_pdf_reject_token_for_another_proposal_version(api_client) -> None:
    case_id, first_token = await _create_proposal(api_client)
    second = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "tz-serengeti-budget-camping-6d", "party_size": 2, "month": "aug"},
        headers=internal_headers(),
    )
    assert second.status_code == 200, second.text

    for suffix in ("premium", "pdf"):
        response = await api_client.get(
            f"/api/proposals/{case_id}/2/{suffix}", params={"t": first_token}
        )
        assert response.status_code == 403
        assert "requested version" in response.json()["detail"]
