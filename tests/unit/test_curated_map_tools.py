"""Focused safety tests for Zuri's published-curated map tools."""

from __future__ import annotations

from types import SimpleNamespace

from app.tools import map_command_tools
from app.tools.map_command_tools import FlyToPoiInput, ListCuratedPoisInput


def _published_row(*, precision: str = "approximate") -> SimpleNamespace:
    return SimpleNamespace(
        id="curated-lion-rock",
        name="Lion Rock",
        category_slug="viewpoint",
        description="A curated place.",
        tags=["wildlife"],
        location={"type": "Point", "coordinates": [34.8, -2.3]},
        location_precision=precision,
        safety_radius_m=2_000,
        published_at=None,
        provenance="operator",
        species_slugs=["lion"],
    )


def test_withheld_curated_coordinate_is_never_projected() -> None:
    assert map_command_tools._coordinates(_published_row(precision="withheld")) is None


def test_legacy_case_uses_default_company() -> None:
    assert map_command_tools._company_id(SimpleNamespace(company_id=None)) == (
        map_command_tools.get_settings().DEFAULT_COMPANY_ID
    )


async def test_listing_returns_curated_ids_without_coordinates(monkeypatch) -> None:
    row = _published_row()

    async def case(_context):
        return SimpleNamespace(company_id="tenant-a")

    async def entries(company_id, **_kwargs):
        assert company_id == "tenant-a"
        return [("poi", row)]

    monkeypatch.setattr(map_command_tools, "_case_for_context", case)
    monkeypatch.setattr(map_command_tools, "_published_curated_entries", entries)
    result = await map_command_tools.list_curated_pois(ListCuratedPoisInput(query="lion"), object())
    assert result.pois[0].id == row.id
    assert "lat" not in result.pois[0].model_dump()
    assert "lng" not in result.pois[0].model_dump()


async def test_fly_to_poi_only_uses_curated_result_and_projects_it(monkeypatch) -> None:
    row = _published_row()

    async def case(_context):
        return SimpleNamespace(company_id="tenant-a")

    async def entries(company_id, **kwargs):
        assert company_id == "tenant-a"
        assert kwargs["poi_id"] == row.id
        return [("poi", row)]

    monkeypatch.setattr(map_command_tools, "_case_for_context", case)
    monkeypatch.setattr(map_command_tools, "_published_curated_entries", entries)
    command = await map_command_tools.fly_to_poi(FlyToPoiInput(poi_id=row.id), object())
    assert command.payload.label == "Lion Rock"
    assert (command.payload.location.lat, command.payload.location.lng) != (-2.3, 34.8)
