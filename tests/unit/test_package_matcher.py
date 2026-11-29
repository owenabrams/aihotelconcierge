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
"""Unit tests for `app/tools/package_matcher.py`.

Uses a small fixture catalogue (`tests/fixtures/fixture_catalogue.json`) for
exact, hand-computed score assertions, and the real
`app/profiles/tour_catalogue.json` for broader sanity/determinism checks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.tools import package_matcher
from app.tools.package_matcher import (
    TripPreferencesInput,
    load_catalogue,
    match_packages,
    rank_packages,
)

_FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "fixture_catalogue.json"


@pytest.fixture(autouse=True)
def _fixture_catalogue():
    """Point the module at the small fixture catalogue for every test in this file."""
    package_matcher.clear_db_catalogue()
    package_matcher.set_catalogue_path(_FIXTURE_PATH)
    yield
    package_matcher.reset_catalogue_path()
    package_matcher.clear_db_catalogue()


def test_fixture_catalogue_loads_three_packages() -> None:
    packages = package_matcher.get_packages()
    assert {p["id"] for p in packages} == {
        "fixture-budget-5d",
        "fixture-classic-7d",
        "fixture-luxury-10d",
    }


def test_budget_under_scores_full_forty() -> None:
    """A package priced exactly at the party's budget gets the max 40 budget points."""
    prefs = TripPreferencesInput(party_size=1, budget_usd=1000)
    package = package_matcher.get_package("fixture-budget-5d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(40.0)
    assert any("within budget" in r for r in reasons)


def test_budget_over_scores_zero_budget_points() -> None:
    """A package far over budget scores 0 budget points (floored, never negative)."""
    prefs = TripPreferencesInput(party_size=1, budget_usd=1000)
    package = package_matcher.get_package("fixture-luxury-10d")
    score, reasons = package_matcher.score_package(prefs, package)
    # budget=0 + month=0 (no travel_month given) + duration=0 + interests=0 + tier=0
    assert score == pytest.approx(0.0)
    assert any("over budget" in r for r in reasons)


def test_budget_scales_with_party_size() -> None:
    """Budget is evaluated against price_usd * party_size, not per-person price alone."""
    prefs_solo = TripPreferencesInput(party_size=1, budget_usd=1000)
    prefs_couple = TripPreferencesInput(party_size=2, budget_usd=1000)
    package = package_matcher.get_package("fixture-budget-5d")

    score_solo, _ = package_matcher.score_package(prefs_solo, package)
    score_couple, _ = package_matcher.score_package(prefs_couple, package)

    assert score_solo == pytest.approx(40.0)  # 1000 * 1 == budget
    assert score_couple == pytest.approx(0.0)  # 1000 * 2 way over budget


def test_month_match_scores_full_twenty_five() -> None:
    prefs = TripPreferencesInput(travel_month="jul")
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(25.0)
    assert any("best month" in r for r in reasons)


def test_month_mismatch_scores_zero() -> None:
    prefs = TripPreferencesInput(travel_month="jan")
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(0.0)
    assert any("outside the recommended" in r for r in reasons)


def test_month_accepts_full_name_case_insensitive() -> None:
    prefs = TripPreferencesInput(travel_month="JULY")
    package = package_matcher.get_package("fixture-classic-7d")
    score, _ = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(25.0)


def test_duration_exact_match_scores_full_fifteen() -> None:
    prefs = TripPreferencesInput(duration_days=7)
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(15.0)
    assert any("exact duration match" in r for r in reasons)


def test_duration_far_scores_less_than_close() -> None:
    prefs_close = TripPreferencesInput(duration_days=8)  # 1 day off fixture-classic-7d
    prefs_far = TripPreferencesInput(duration_days=1)  # 6 days off fixture-classic-7d
    package = package_matcher.get_package("fixture-classic-7d")

    score_close, _ = package_matcher.score_package(prefs_close, package)
    score_far, _ = package_matcher.score_package(prefs_far, package)

    assert score_close > score_far
    assert score_close == pytest.approx(12.0)  # 15 - 1*3
    assert score_far == pytest.approx(0.0)  # 15 - 6*3 floored at 0


def test_interest_overlap_matches_includes_and_parks() -> None:
    prefs = TripPreferencesInput(interests=["wildlife"])
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(5.0)
    assert any("matches interests" in r for r in reasons)


def test_tier_preference_match_scores_five() -> None:
    prefs = TripPreferencesInput(tier="classic")
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(5.0)
    assert any("preferred tier" in r for r in reasons)


def test_tier_preference_mismatch_scores_zero() -> None:
    prefs = TripPreferencesInput(tier="luxury")
    package = package_matcher.get_package("fixture-classic-7d")
    score, reasons = package_matcher.score_package(prefs, package)
    assert score == pytest.approx(0.0)


def test_empty_preferences_returns_all_packages_at_zero() -> None:
    """Empty preferences should not error; every package scores 0 and all are returned."""
    prefs = TripPreferencesInput()
    matches = rank_packages(prefs, top_n=10)
    assert len(matches) == 3
    assert all(m.score == pytest.approx(0.0) for m in matches)
    # Stable catalogue order preserved when every score ties.
    assert [m.package["id"] for m in matches] == [
        "fixture-budget-5d",
        "fixture-classic-7d",
        "fixture-luxury-10d",
    ]


def test_top_n_ordering_is_deterministic_and_best_first() -> None:
    prefs = TripPreferencesInput(
        party_size=1,
        budget_usd=3000,
        travel_month="jul",
        duration_days=7,
        interests=["wildlife"],
        tier="classic",
    )
    matches = rank_packages(prefs, top_n=3)
    ids = [m.package["id"] for m in matches]
    assert ids == ["fixture-classic-7d", "fixture-budget-5d", "fixture-luxury-10d"]
    # Scores are strictly descending for this scenario.
    assert matches[0].score > matches[1].score > matches[2].score
    assert matches[0].score == pytest.approx(90.0)

    # Calling again with identical input yields identical output (determinism).
    matches_again = rank_packages(prefs, top_n=3)
    assert [m.score for m in matches_again] == [m.score for m in matches]


def test_top_n_respects_limit() -> None:
    prefs = TripPreferencesInput(travel_month="jul")
    matches = rank_packages(prefs, top_n=2)
    assert len(matches) == 2


def test_rank_packages_returns_draft_and_review_rows_as_preliminary_discovery_options() -> None:
    prefs = TripPreferencesInput()
    packages = [
        {"id": "legacy-static", "price_usd": 1},
        {"id": "draft", "itinerary_status": "draft", "price_usd": 1},
        {"id": "review", "itinerary_status": "needs_review", "price_usd": 1},
        {"id": "published", "itinerary_status": "published", "price_usd": 1},
    ]

    matches = rank_packages(prefs, packages=packages, top_n=10)

    assert [match.package["id"] for match in matches] == ["draft", "review", "published"]
    assert [match.discovery_status for match in matches] == [
        "preliminary", "preliminary", "offerable"
    ]
    assert all(
        match.preliminary_message
        == "Preliminary option: itinerary and availability require admin confirmation."
        for match in matches[:2]
    )
    assert matches[2].preliminary_message is None


def test_default_static_catalogue_is_not_an_offerability_bypass() -> None:
    package_matcher.clear_db_catalogue()
    package_matcher.reset_catalogue_path()

    matches = rank_packages(TripPreferencesInput(), top_n=10)

    assert matches == []
    package_matcher.set_catalogue_path(_FIXTURE_PATH)


async def test_match_packages_tool_returns_output_model() -> None:
    prefs = TripPreferencesInput(travel_month="jul", duration_days=7)
    result = await match_packages(prefs, top_n=2)
    assert len(result.matches) == 2
    assert result.matches[0].score >= result.matches[1].score


# ---------------------------------------------------------------------------
# Real catalogue sanity checks (Task 3 deliverable: 6-8 real East Africa packages)
# ---------------------------------------------------------------------------


def test_real_catalogue_has_six_to_eight_packages_across_tiers() -> None:
    package_matcher.clear_db_catalogue()
    package_matcher.reset_catalogue_path()
    load_catalogue.cache_clear()
    packages = package_matcher.get_packages()
    assert 6 <= len(packages) <= 8
    tiers = {p["tier"] for p in packages}
    assert tiers == {"budget", "classic", "luxury"}
    package_matcher.set_catalogue_path(_FIXTURE_PATH)


async def test_default_legacy_catalogue_matcher_returns_no_new_offers() -> None:
    package_matcher.clear_db_catalogue()
    package_matcher.reset_catalogue_path()
    load_catalogue.cache_clear()
    prefs = TripPreferencesInput(
        party_size=2,
        budget_usd=12000,
        travel_month="jul",
        duration_days=6,
        interests=["gorilla"],
    )

    first = await match_packages(prefs, top_n=3)
    second = await match_packages(prefs, top_n=3)

    assert first.matches == []
    assert second.matches == []
    package_matcher.set_catalogue_path(_FIXTURE_PATH)
