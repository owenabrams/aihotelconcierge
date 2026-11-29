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
"""Company-scoped case creation via `POST /api/cases` (Stream B, Task 14).

Verifies the `company_id` resolution contract:
- omitted `company_id` -> `Settings.DEFAULT_COMPANY_ID` (the seeded default
  company), so existing callers keep working;
- explicit `company_id` -> validated against the companies table and stored on
  the persisted `SafariCase` (and its indexed `CaseORM.company_id` column);
- unknown `company_id` -> 400.
"""

from __future__ import annotations

from app.admin_repo import AdminRepository
from app.db import CaseRepository, session_scope
from app.settings import get_settings


async def _stored_company_id(case_id: str) -> str | None:
    """Load the persisted `SafariCase.company_id` straight from the DB."""
    async with session_scope() as session:
        case = await CaseRepository(session).get(case_id)
    return case.company_id if case else None


async def test_create_case_without_company_id_defaults_to_default_company(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Default Co", "email": "default@example.com"}
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["current_step"] == "INQUIRY_RECEIVED"
    # No company_id supplied and (AUTH_DISABLED) the caller is a super-admin
    # with no specific company -> falls back to the seeded default company.
    assert await _stored_company_id(case["id"]) == get_settings().DEFAULT_COMPANY_ID


async def test_create_case_with_explicit_company_id_stored(api_client) -> None:
    # Seed a second company to assign the case to (the default company is
    # already seeded as "Big Ten Safaris"/slug "bigtensafaris" by the lifespan).
    async with session_scope() as session:
        company = await AdminRepository(session).create_company(
            name="Acacia Expeditions", slug="acacia"
        )
    company_id = company.id

    resp = await api_client.post(
        "/api/cases",
        json={"name": "Acacia Lead", "email": "acacia@example.com", "company_id": company_id},
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert await _stored_company_id(case["id"]) == company_id


async def test_create_case_with_unknown_company_id_rejected(api_client) -> None:
    resp = await api_client.post(
        "/api/cases",
        json={"name": "Ghost Co", "email": "ghost@example.com", "company_id": "no-such-company"},
    )
    assert resp.status_code == 400
    assert "not found" in resp.json()["detail"]
