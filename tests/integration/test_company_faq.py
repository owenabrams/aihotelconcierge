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
"""Integration tests for the company FAQ / knowledge base (Item D):

- `GET/POST /api/admin/faq`, `GET/PUT/DELETE /api/admin/faq/{id}` — staff CRUD,
  mirroring the checklist-definitions / campfire-prompt-definitions pattern.
- The lifespan seed: every company gets the 25-question starter FAQ list.
- `GET /internal/companies/{id}/faq` and `/internal/companies/{id}/testimonials`
  — the internal, bearer-token-gated routes the `get_outfitter_faq` tool calls.
- `list_recent_high_rated_testimonials` filtering by star rating and non-empty
  comment, exercised end to end via seeded `rating_submitted` case events.
"""

from __future__ import annotations

import json

from app.admin_repo import AdminRepository
from app.db import CaseRepository, session_scope
from app.settings import get_settings
from app.state_schema import CaseEvent, ClientProfile, SafariCase, SafariJourneyStep

from .conftest import internal_headers


async def test_lifespan_seeds_25_faqs_for_default_company(api_client) -> None:
    resp = await api_client.get("/api/admin/faq?active_only=false")
    assert resp.status_code == 200
    faqs = resp.json()["faqs"]
    assert len(faqs) == 25
    questions = {f["question"] for f in faqs}
    assert "Why should I travel with us" in questions
    assert "What do previous clients say" in questions
    # sort_order is stable/ordered starting at 0.
    assert [f["sort_order"] for f in faqs] == list(range(25))


async def test_admin_faq_crud_lifecycle(api_client) -> None:
    created = (
        await api_client.post(
            "/api/admin/faq",
            json={
                "question": "Do you offer honeymoon safaris?",
                "answer": "Yes, we do.",
                "sort_order": 99,
            },
        )
    ).json()
    assert created["question"] == "Do you offer honeymoon safaris?"
    assert created["is_active"] is True
    assert created["source"] == "admin"
    faq_id = created["id"]

    got = (await api_client.get(f"/api/admin/faq/{faq_id}")).json()
    assert got["id"] == faq_id

    updated = (
        await api_client.put(
            f"/api/admin/faq/{faq_id}",
            json={
                "answer": "Yes — ask your specialist about our honeymoon add-ons.",
                "is_active": False,
            },
        )
    ).json()
    assert updated["answer"] == "Yes — ask your specialist about our honeymoon add-ons."
    assert updated["is_active"] is False

    deleted = await api_client.delete(f"/api/admin/faq/{faq_id}")
    assert deleted.status_code == 200

    missing = await api_client.get(f"/api/admin/faq/{faq_id}")
    assert missing.status_code == 404


async def test_admin_faq_get_unknown_id_404s(api_client) -> None:
    resp = await api_client.get("/api/admin/faq/does-not-exist")
    assert resp.status_code == 404


async def test_edited_starter_faq_becomes_client_visible(api_client) -> None:
    all_rows = (await api_client.get("/api/admin/faq?active_only=false")).json()["faqs"]
    draft = next(row for row in all_rows if "[EDIT ME]" in row["answer"])
    await api_client.put(
        f"/api/admin/faq/{draft['id']}",
        json={"answer": "Our typical starting price is available from your specialist."},
    )

    settings = get_settings()
    response = await api_client.get(
        f"/internal/companies/{settings.DEFAULT_COMPANY_ID}/faq", headers=internal_headers()
    )
    answers = {row["answer"] for row in response.json()["faqs"]}
    assert "Our typical starting price is available from your specialist." in answers


async def test_admin_faq_active_only_filter(api_client) -> None:
    created = (
        await api_client.post(
            "/api/admin/faq",
            json={"question": "Inactive test question", "answer": "n/a"},
        )
    ).json()
    faq_id = created["id"]
    await api_client.put(f"/api/admin/faq/{faq_id}", json={"is_active": False})

    active_resp = await api_client.get("/api/admin/faq")
    active_questions = {f["question"] for f in active_resp.json()["faqs"]}
    assert "Inactive test question" not in active_questions

    all_resp = await api_client.get("/api/admin/faq?active_only=false")
    all_questions = {f["question"] for f in all_resp.json()["faqs"]}
    assert "Inactive test question" in all_questions


async def test_internal_faq_route_requires_bearer_token(api_client) -> None:
    settings = get_settings()
    resp = await api_client.get(f"/internal/companies/{settings.DEFAULT_COMPANY_ID}/faq")
    assert resp.status_code == 401


async def test_internal_faq_route_returns_seeded_rows(api_client) -> None:
    settings = get_settings()
    resp = await api_client.get(
        f"/internal/companies/{settings.DEFAULT_COMPANY_ID}/faq", headers=internal_headers()
    )
    assert resp.status_code == 200
    # Two starter answers remain operator-only until edited.
    assert len(resp.json()["faqs"]) == 23
    assert all("[EDIT ME]" not in faq["answer"] for faq in resp.json()["faqs"])


async def test_new_company_is_seeded_immediately(api_client) -> None:
    created = (
        await api_client.post(
            "/api/admin/companies", json={"name": "New Outfitter", "slug": "new-outfitter"}
        )
    ).json()
    response = await api_client.get(
        f"/internal/companies/{created['id']}/faq", headers=internal_headers()
    )
    assert response.status_code == 200
    assert len(response.json()["faqs"]) == 23


async def test_delete_all_faqs_does_not_reseed_after_restart(api_client) -> None:
    rows = (await api_client.get("/api/admin/faq?active_only=false")).json()["faqs"]
    for row in rows:
        response = await api_client.delete(f"/api/admin/faq/{row['id']}")
        assert response.status_code == 200

    settings = get_settings()
    async with session_scope() as session:
        from app.db import seed_company_faq_for_company

        assert await seed_company_faq_for_company(session, settings.DEFAULT_COMPANY_ID) == 0

    response = await api_client.get(
        f"/internal/companies/{settings.DEFAULT_COMPANY_ID}/faq", headers=internal_headers()
    )
    assert response.json()["faqs"] == []


async def test_internal_faq_route_unknown_company_returns_empty_list(api_client) -> None:
    resp = await api_client.get(
        "/internal/companies/does-not-exist/faq", headers=internal_headers()
    )
    assert resp.status_code == 200
    assert resp.json()["faqs"] == []


async def _seed_rated_post_trip_case(company_id: str, stars: int, comment: str | None) -> str:
    """Create a POST_TRIP case for `company_id` with a `rating_submitted` event."""
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = SafariCase(
            user_id=f"user-{stars}-{comment}",
            current_step=SafariJourneyStep.POST_TRIP,
            client=ClientProfile(name="Jane Client", email="jane@example.com"),
            company_id=company_id,
        )
        await repo.create(case)
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="client",
                kind="rating_submitted",
                detail=json.dumps({"stars": stars, "comment": comment}),
                payload={"stars": stars, "comment": comment},
            ),
        )
    return case.id


async def test_internal_testimonials_route_filters_by_stars_and_comment(api_client) -> None:
    settings = get_settings()
    company_id = settings.DEFAULT_COMPANY_ID

    await _seed_rated_post_trip_case(company_id, stars=5, comment="Absolutely unforgettable trip!")
    await _seed_rated_post_trip_case(company_id, stars=4, comment="Great guides and lodges.")
    # Low star rating -- must be excluded even though it has a comment.
    await _seed_rated_post_trip_case(company_id, stars=2, comment="Disappointing overall.")
    # High star but no comment -- must be excluded (nothing to quote).
    await _seed_rated_post_trip_case(company_id, stars=5, comment=None)
    # High star but whitespace-only comment -- must be excluded.
    await _seed_rated_post_trip_case(company_id, stars=5, comment="   ")

    resp = await api_client.get(
        f"/internal/companies/{company_id}/testimonials", headers=internal_headers()
    )
    assert resp.status_code == 200
    testimonials = resp.json()["testimonials"]

    assert len(testimonials) == 2
    comments = {t["comment"] for t in testimonials}
    assert comments == {"Absolutely unforgettable trip!", "Great guides and lodges."}
    for t in testimonials:
        assert t["stars"] >= 4
        # No client name/email is ever included.
        assert "name" not in t
        assert "email" not in t
        assert "jane" not in json.dumps(t).lower()


async def test_internal_testimonials_route_respects_min_stars_and_limit(api_client) -> None:
    settings = get_settings()
    company_id = settings.DEFAULT_COMPANY_ID

    for i in range(5):
        await _seed_rated_post_trip_case(company_id, stars=5, comment=f"Wonderful trip #{i}")

    resp = await api_client.get(
        f"/internal/companies/{company_id}/testimonials?limit=2",
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert len(resp.json()["testimonials"]) == 2


async def test_internal_testimonials_route_scoped_to_company(api_client) -> None:
    settings = get_settings()
    async with session_scope() as session:
        other_company = await AdminRepository(session).create_company(
            name="Other Outfitter", slug="other-outfitter"
        )

    await _seed_rated_post_trip_case(
        other_company.id, stars=5, comment="Only relevant to the other outfitter"
    )

    resp = await api_client.get(
        f"/internal/companies/{settings.DEFAULT_COMPANY_ID}/testimonials",
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    comments = {t["comment"] for t in resp.json()["testimonials"]}
    assert "Only relevant to the other outfitter" not in comments
