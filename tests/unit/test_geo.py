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
"""Unit tests for `app.tools.geo` — the park/region -> country lookup that
backs the `TourPackageORM.country` / `LodgeORM.country` backfill."""

from app.tools.geo import country_for_park, country_for_parks


def test_country_for_park_recognizes_every_catalogue_park() -> None:
    assert country_for_park("Serengeti") == "Tanzania"
    assert country_for_park("Ngorongoro Crater") == "Tanzania"
    assert country_for_park("Lake Manyara") == "Tanzania"
    assert country_for_park("Tarangire") == "Tanzania"
    assert country_for_park("Zanzibar Coast") == "Tanzania"
    assert country_for_park("Masai Mara") == "Kenya"
    assert country_for_park("Lake Naivasha") == "Kenya"
    assert country_for_park("Amboseli") == "Kenya"
    assert country_for_park("Bwindi Impenetrable Forest") == "Uganda"
    assert country_for_park("Lake Mburo") == "Uganda"
    assert country_for_park("Volcanoes National Park") == "Rwanda"


def test_country_for_park_is_case_and_whitespace_insensitive() -> None:
    assert country_for_park("  serengeti  ") == "Tanzania"
    assert country_for_park("MASAI MARA") == "Kenya"


def test_country_for_park_returns_none_for_unknown_or_missing_park() -> None:
    assert country_for_park("Some Unlisted Park") is None
    assert country_for_park(None) is None
    assert country_for_park("") is None


def test_country_for_parks_uses_first_recognized_park_in_itinerary_order() -> None:
    # tz-northern-circuit-luxury-9d's actual parks list.
    assert (
        country_for_parks(["Serengeti", "Ngorongoro Crater", "Tarangire", "Lake Manyara"])
        == "Tanzania"
    )
    # ke-masai-mara-luxury-8d's actual parks list.
    assert country_for_parks(["Masai Mara", "Amboseli"]) == "Kenya"


def test_country_for_parks_skips_unrecognized_leading_park() -> None:
    assert country_for_parks(["Some Unlisted Park", "Masai Mara"]) == "Kenya"


def test_country_for_parks_returns_none_when_no_park_recognized_or_empty() -> None:
    assert country_for_parks(["Some Unlisted Park"]) is None
    assert country_for_parks([]) is None
    assert country_for_parks(None) is None
