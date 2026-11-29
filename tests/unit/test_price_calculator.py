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
"""Unit tests for `app/tools/catalogue_tools.py` (`price_calculator`, `lodge_availability`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.tools import package_matcher
from app.tools.catalogue_tools import lodge_availability, price_calculator

_FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "fixture_catalogue.json"


@pytest.fixture(autouse=True)
def _fixture_catalogue():
    package_matcher.set_catalogue_path(_FIXTURE_PATH)
    yield
    package_matcher.reset_catalogue_path()


async def test_seasonal_multiplier_is_applied() -> None:
    result = await price_calculator(package_id="fixture-classic-7d", party_size=2, month="jul")
    assert result.base_usd == pytest.approx(3000 * 2)
    assert result.seasonal_multiplier == pytest.approx(1.25)
    assert result.subtotal_usd == pytest.approx(3000 * 2 * 1.25)
    assert result.total_usd == pytest.approx(result.subtotal_usd)


async def test_month_without_multiplier_defaults_to_one() -> None:
    result = await price_calculator(package_id="fixture-classic-7d", party_size=1, month="oct")
    assert result.seasonal_multiplier == pytest.approx(1.0)
    assert result.subtotal_usd == pytest.approx(3000)


async def test_extras_are_itemised_and_added_to_total() -> None:
    result = await price_calculator(
        package_id="fixture-classic-7d",
        party_size=2,
        month="apr",
        extras=["balloon_safari", "spice_tour"],
    )
    assert len(result.extras) == 2
    balloon = next(e for e in result.extras if e.name == "balloon_safari")
    spice = next(e for e in result.extras if e.name == "spice_tour")
    assert balloon.unit_price_usd == pytest.approx(550.0)
    assert balloon.total_usd == pytest.approx(550.0 * 2)
    assert spice.unit_price_usd == pytest.approx(60.0)
    assert spice.total_usd == pytest.approx(60.0 * 2)

    expected_subtotal = 3000 * 2 * 0.85
    expected_extras = balloon.total_usd + spice.total_usd
    assert result.subtotal_usd == pytest.approx(expected_subtotal)
    assert result.total_usd == pytest.approx(expected_subtotal + expected_extras)


async def test_unknown_extra_gets_stable_default_price() -> None:
    result = await price_calculator(
        package_id="fixture-classic-7d",
        party_size=1,
        month="oct",
        extras=["hot_air_balloon_photo_print"],
    )
    assert len(result.extras) == 1
    assert result.extras[0].unit_price_usd == pytest.approx(150.0)


async def test_deposit_percentage_matches_catalogue_policy() -> None:
    result = await price_calculator(package_id="fixture-classic-7d", party_size=1, month="oct")
    assert result.deposit_pct == pytest.approx(30.0)
    assert result.deposit_usd == pytest.approx(result.total_usd * 0.30)


async def test_deposit_falls_back_to_settings_when_policy_missing(tmp_path, monkeypatch) -> None:
    import json

    catalogue = json.loads(_FIXTURE_PATH.read_text())
    catalogue.pop("policy", None)
    no_policy_path = tmp_path / "no_policy_catalogue.json"
    no_policy_path.write_text(json.dumps(catalogue))

    package_matcher.set_catalogue_path(no_policy_path)
    try:
        result = await price_calculator(package_id="fixture-classic-7d", party_size=1, month="oct")
        from app.settings import get_settings

        assert result.deposit_pct == pytest.approx(float(get_settings().DEPOSIT_PCT))
    finally:
        package_matcher.set_catalogue_path(_FIXTURE_PATH)


async def test_unknown_package_raises_value_error() -> None:
    with pytest.raises(ValueError):
        await price_calculator(package_id="does-not-exist", party_size=2, month="jul")


async def test_lodge_availability_unknown_package_raises_value_error() -> None:
    with pytest.raises(ValueError):
        await lodge_availability(package_id="does-not-exist", month="jul")


class _ScalarResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _AvailabilitySession:
    def __init__(self):
        self._calls = 0

    async def execute(self, _statement):
        self._calls += 1
        if self._calls == 1:
            return _ScalarResult([type("Inventory", (), {"lodge_id": "fixture-lodge-1", "available_slots": 0})()])
        return _ScalarResult(["fixture-lodge-1", "fixture-lodge-2"])


async def test_lodge_availability_reads_configured_slots_from_db() -> None:
    result = await lodge_availability(
        package_id="fixture-classic-7d", month="jul", year=2030, db=_AvailabilitySession()
    )
    assert result.package_id == "fixture-classic-7d"
    assert result.month == "jul"
    assert result.year == 2030
    slots = {slot.lodge_id: slot.available_slots for slot in result.lodges}
    assert slots == {"fixture-lodge-1": 0, "fixture-lodge-2": None}


async def test_lodge_availability_rejects_a_past_year() -> None:
    from datetime import datetime, timezone

    with pytest.raises(ValueError, match="cannot be in the past"):
        await lodge_availability(
            package_id="fixture-classic-7d",
            month="jul",
            year=datetime.now(timezone.utc).year - 1,
        )
