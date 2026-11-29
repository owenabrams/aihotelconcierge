"""Operator-authored itinerary admin API regression coverage."""

from __future__ import annotations


async def test_itinerary_save_publish_and_unpublish_refreshes_catalogue(api_client) -> None:
    package_id = "tz-serengeti-budget-camping-6d"
    initial = await api_client.get(f"/api/admin/packages/{package_id}/itinerary")
    assert initial.status_code == 200
    assert initial.json()["itinerary_status"] == "needs_review"

    saved = await api_client.put(
        f"/api/admin/packages/{package_id}/itinerary",
        json={
            "days": [
                {"day_number": 1, "headline": "Arrival", "location": "Arusha", "meals": []},
                {"day_number": 2, "headline": "Drive", "location": "Serengeti", "meals": ["breakfast"]},
            ]
        },
    )
    assert saved.status_code == 200
    assert saved.json()["duration_days"] == 2
    assert saved.json()["itinerary_status"] == "draft"

    published = await api_client.post(f"/api/admin/packages/{package_id}/publish")
    assert published.status_code == 200
    assert published.json()["itinerary_status"] == "published"
    assert published.json()["itinerary_revision"] == 1

    unpublished = await api_client.post(f"/api/admin/packages/{package_id}/unpublish")
    assert unpublished.status_code == 200
    assert unpublished.json()["itinerary_status"] == "draft"


async def test_publish_blocks_gaps_and_preserves_repeated_lodge_days(api_client) -> None:
    package_id = "tz-serengeti-budget-camping-6d"
    lodges = (await api_client.get("/api/admin/lodges?active_only=false")).json()["lodges"]
    lodge_id = lodges[0]["id"]
    saved = await api_client.put(
        f"/api/admin/packages/{package_id}/itinerary",
        json={
            "days": [
                {"day_number": 1, "location": "Serengeti", "lodge_id": lodge_id},
                {"day_number": 3, "location": "Serengeti", "lodge_id": lodge_id},
            ]
        },
    )
    assert saved.status_code == 200
    assert [day["lodge_id"] for day in saved.json()["days"]] == [lodge_id, lodge_id]

    blocked = await api_client.post(f"/api/admin/packages/{package_id}/publish")
    assert blocked.status_code == 400
    assert "no gaps" in blocked.json()["detail"]
