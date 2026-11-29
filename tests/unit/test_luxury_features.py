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
"""Unit tests for the luxury personalization features (discovery phase).

Covers the pure/deterministic pieces of Features 1, 3, 4, 5 that have no DB or
HTTP dependency:

- Feature 5: ``build_what_to_expect`` (park weather / packing tips / did-you-know).
- Feature 3: ``match_summary`` + ``match_packages`` persistence via ``tool_context``
  (``internal_request`` mocked with ``httpx.MockTransport``).
- Feature 4: ``format_chat_context`` wish-list segment (cap, dedup, empty).

Feature 1's ``_format_specialist_name`` / ``_resolve_assigned_specialist`` live
in ``app/fast_api_app.py`` (heavy top-level wiring) and are exercised in the
companion integration test ``tests/integration/test_luxury_endpoints.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.chat_service import ChatContext, format_chat_context
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep
from app.tools import _internal_client, package_matcher
from app.tools.package_matcher import (
    PackageMatch,
    TripPreferencesInput,
    match_packages,
    match_summary,
)
from app.tools.proposal_generator import build_what_to_expect

_FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "fixture_catalogue.json"


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _make_case(**overrides) -> SafariCase:
    defaults = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


# ---------------------------------------------------------------------------
# Feature 5 — build_what_to_expect
# ---------------------------------------------------------------------------


def _pkg(**overrides) -> dict:
    base = {
        "id": "p1",
        "name": "Test Safari",
        "tier": "classic",
        "duration_days": 7,
        "parks": ["Serengeti"],
        "lodges": [{"id": "l1"}, {"id": "l2"}],
    }
    base.update(overrides)
    return base


def test_build_what_to_expect_returns_four_key_shape() -> None:
    out = build_what_to_expect(_pkg(), "jul")
    assert set(out.keys()) == {"park", "weather", "packing_tips", "did_you_know"}


def test_build_what_to_expect_serengeti_dry_season() -> None:
    out = build_what_to_expect(_pkg(parks=["Serengeti"]), "jul")
    assert out["park"] == "Serengeti"
    assert "dry season" in out["weather"].lower()
    assert "Serengeti" in out["weather"]
    # The Serengeti park fact is grounded.
    assert "Great Migration" in out["did_you_know"]
    assert isinstance(out["packing_tips"], list)
    assert 1 <= len(out["packing_tips"]) <= 3


def test_build_what_to_expect_gorilla_highland_park() -> None:
    out = build_what_to_expect(_pkg(parks=["Bwindi Impenetrable Forest"], tier="luxury"), "aug")
    assert out["park"] == "Bwindi Impenetrable Forest"
    # Highland gorilla parks get cool/wet weather + gorilla-specific packing.
    assert "highland" in out["weather"].lower() or "cool" in out["weather"].lower()
    assert any("gorilla" in t.lower() or "hiking boots" in t.lower() for t in out["packing_tips"])
    assert "gorilla" in out["did_you_know"].lower()


def test_build_what_to_expect_zanzibar_coast() -> None:
    out = build_what_to_expect(_pkg(parks=["Zanzibar Coast"]), "dec")
    assert out["park"] == "Zanzibar Coast"
    assert "tropical" in out["weather"].lower() or "coast" in out["weather"].lower()
    assert any("swimwear" in t.lower() or "reef-safe" in t.lower() for t in out["packing_tips"])
    assert "Zanzibar" in out["did_you_know"]


def test_build_what_to_expect_unknown_park_falls_back_generically() -> None:
    out = build_what_to_expect(_pkg(parks=["Mystery Park"]), None)
    assert out["park"] == "Mystery Park"
    # No month → generic weather line that still names the park + month phrase.
    assert "Mystery Park" in out["weather"]
    # Unknown park → destination-neutral fact fallback.
    assert "Your destination's protected landscapes" in out["did_you_know"]


def test_build_what_to_expect_no_parks_uses_generic_destination() -> None:
    out = build_what_to_expect(_pkg(parks=[]), "jan")
    assert out["park"] == "your destination"


def test_build_what_to_expect_packing_tips_capped_at_three() -> None:
    out = build_what_to_expect(_pkg(parks=["Serengeti", "Zanzibar Coast"], tier="luxury"), "apr")
    assert len(out["packing_tips"]) <= 3


def test_build_what_to_expect_normalizes_full_month_name() -> None:
    """A full month name ('July') normalizes to the same weather as 'jul'."""
    out_full = build_what_to_expect(_pkg(parks=["Serengeti"]), "July")
    out_key = build_what_to_expect(_pkg(parks=["Serengeti"]), "jul")
    assert out_full["weather"] == out_key["weather"]


def test_build_what_to_expect_rain_season_packing_tip() -> None:
    out = build_what_to_expect(_pkg(parks=["Serengeti"]), "apr")
    assert any("rain" in t.lower() for t in out["packing_tips"])


# ---------------------------------------------------------------------------
# Feature 3 — match_summary + match_packages persistence
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=False)
def _fixture_catalogue():
    """Point the matcher at the small fixture catalogue for the package tests."""
    package_matcher.set_catalogue_path(_FIXTURE_PATH)
    yield
    package_matcher.reset_catalogue_path()


def test_match_summary_flattens_package_match() -> None:
    package = {
        "id": "p-42",
        "name": "Serengeti Classic",
        "tier": "classic",
        "duration_days": 7,
        "parks": ["Serengeti", "Ngorongoro Crater"],
        "lodges": [{"id": "l1"}, {"id": "l2"}, {"id": "l3"}],
    }
    match = PackageMatch(package=package, score=82.5, reasons=["within budget", "great month"])
    summary = match_summary(match)

    assert summary["package_id"] == "p-42"
    assert summary["name"] == "Serengeti Classic"
    assert summary["tier"] == "classic"
    assert summary["duration_days"] == 7
    assert summary["lodges_count"] == 3
    assert summary["parks"] == ["Serengeti", "Ngorongoro Crater"]
    assert summary["score"] == 82.5
    assert summary["reasons"] == ["within budget", "great month"]
    # "Best for" is derived from the parks.
    assert summary["best_for"] == "The Great Migration"


@pytest.mark.parametrize(
    ("parks", "tier", "expected"),
    [
        (["Bwindi Impenetrable Forest"], "luxury", "Gorilla trekking"),
        (["Serengeti", "Zanzibar Coast"], "classic", "Beach & safari combo"),
        (["Masai Mara"], "classic", "The Great Migration"),
        (["Tarangire"], "luxury", "Luxury & honeymoons"),
        (["Tarangire"], "budget", "First-time safari"),
        (["Tarangire"], "classic", "Classic game viewing"),
    ],
)
def test_best_for_derivations(parks, tier, expected) -> None:
    match = PackageMatch(
        package={"id": "x", "name": "X", "tier": tier, "parks": parks, "lodges": []},
        score=50.0,
        reasons=[],
    )
    assert match_summary(match)["best_for"] == expected


def _patched_internal_request(monkeypatch, expected_path, response_json, expected_body=None):
    """Patch `package_matcher.internal_request` with a MockTransport-backed fake."""
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == expected_path
        if expected_body is not None:
            assert json.loads(request.content) == expected_body
        return httpx.Response(200, json=response_json)

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(package_matcher, "internal_request", fake_internal_request)


@pytest.mark.usefixtures("_fixture_catalogue")
async def test_match_packages_persists_summaries_via_tool_context(monkeypatch) -> None:
    case_id = "case-99"
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/internal/cases/{case_id}/matches"
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"matches": captured["body"]["matches"]})

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(package_matcher, "internal_request", fake_internal_request)

    prefs = TripPreferencesInput(party_size=2, budget_usd=1000)
    ctx = _FakeToolContext({"case_id": case_id})
    result = await match_packages(prefs, top_n=2, tool_context=ctx)

    # The matcher still returns the full PackageMatch list.
    assert len(result.matches) == 2
    # And it POSTed flattened summaries (card-shaped dicts, not full packages).
    posted = captured["body"]["matches"]
    assert len(posted) == 2
    assert posted[0]["package_id"] == result.matches[0].package["id"]
    assert "best_for" in posted[0]
    # Summaries never leak the full package dict / lodges.
    assert "lodges" not in posted[0]


@pytest.mark.usefixtures("_fixture_catalogue")
async def test_match_packages_skips_persistence_without_tool_context() -> None:
    """Direct (unit-test) calls pass tool_context=None → no internal POST."""
    # If internal_request were called it would hit a real URL and fail; passing
    # None must skip persistence entirely and just return ranked matches.
    prefs = TripPreferencesInput(party_size=2, budget_usd=1000)
    result = await match_packages(prefs, top_n=3, tool_context=None)
    assert len(result.matches) <= 3
    assert all(hasattr(m, "score") for m in result.matches)


@pytest.mark.usefixtures("_fixture_catalogue")
async def test_match_packages_persistence_failure_does_not_block_result(monkeypatch) -> None:
    """A failing internal POST is logged + swallowed, never blocking the match result."""

    async def failing_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        raise RuntimeError("boom")

    monkeypatch.setattr(package_matcher, "internal_request", failing_internal_request)

    prefs = TripPreferencesInput(party_size=2, budget_usd=1000)
    result = await match_packages(prefs, top_n=2, tool_context=_FakeToolContext({"case_id": "c1"}))
    assert len(result.matches) == 2


# ---------------------------------------------------------------------------
# Feature 4 — format_chat_context wish-list segment
# ---------------------------------------------------------------------------


def test_wishlist_appended_as_separate_capped_line() -> None:
    case = _make_case(current_step=SafariJourneyStep.QUALIFYING)
    context = ChatContext(view="journey", wishlist=["gorillas", "hot air balloon"])
    out = format_chat_context(context, case)
    lines = out.split("\n")
    assert len(lines) == 2
    assert lines[0].startswith("[Portal context —")
    assert lines[1] == "[Client wishlist — gorillas; hot air balloon]"


def test_wishlist_only_context_still_emits_segment() -> None:
    """A context with only a wishlist (no view) still produces the wishlist line."""
    case = _make_case(current_step=SafariJourneyStep.INQUIRY_RECEIVED)
    out = format_chat_context(ChatContext(wishlist=["the Great Migration"]), case)
    assert out == "[Client wishlist — the Great Migration]"
    assert "Portal context" not in out


def test_wishlist_empty_items_dropped() -> None:
    case = _make_case(current_step=SafariJourneyStep.QUALIFYING)
    out = format_chat_context(ChatContext(view="journey", wishlist=["", "  "]), case)
    # All-whitespace items are dropped → no wishlist segment at all.
    assert "Client wishlist" not in out


def test_wishlist_segment_capped_at_280() -> None:
    case = _make_case(current_step=SafariJourneyStep.QUALIFYING)
    many = [f"item-{i:03d}" for i in range(50)]
    out = format_chat_context(ChatContext(wishlist=many), case)
    segment = out.split("\n")[-1]
    assert len(segment) <= 280


def test_wishlist_each_item_capped_at_60() -> None:
    case = _make_case(current_step=SafariJourneyStep.QUALIFYING)
    long_item = "x" * 200
    out = format_chat_context(ChatContext(wishlist=[long_item]), case)
    segment = out.split("\n")[-1]
    # The item itself is capped at 60 chars; the wrapper ("[Client wishlist — …]")
    # is whatever length it is — assert against the real prefix, not a magic number.
    prefix = "[Client wishlist — "
    assert len(segment) == len(prefix) + 60 + 1
    assert segment == f"{prefix}{'x' * 60}]"


def test_preamble_cap_unchanged_when_no_wishlist() -> None:
    """The 200-char preamble cap is untouched when no wishlist is present."""
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    out = format_chat_context(ChatContext(view="pre_departure", proposal_version=999999999), case)
    assert len(out) <= 200
    assert "Client wishlist" not in out
