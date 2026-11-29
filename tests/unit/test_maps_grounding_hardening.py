"""Regression coverage for Maps Grounding Lite's agent-only boundary."""

from __future__ import annotations

from types import SimpleNamespace

from app.chat_service import _state_delta_for_case
from app.fast_api_app import _journal_sighting
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep, SightingRecord
from app.tools.maps_tools import (
    ALLOWED_MAPS_TOOLS,
    MAPS_CALL_BUDGET_PER_TURN,
    extract_maps_attributions,
    get_maps_toolset,
    maps_tool_budget_callback,
)


def test_maps_toolset_is_explicitly_allowlisted_and_bounded() -> None:
    toolset = get_maps_toolset()
    assert toolset.tool_filter == list(ALLOWED_MAPS_TOOLS)
    assert toolset._connection_params.timeout == 6.0
    assert toolset._connection_params.sse_read_timeout == 15.0


def test_maps_budget_degrades_after_the_per_turn_limit() -> None:
    context = SimpleNamespace(custom_metadata={})
    tool = SimpleNamespace(name="lookup_weather")
    for _ in range(MAPS_CALL_BUDGET_PER_TURN):
        assert maps_tool_budget_callback(tool, {}, context) is None
    result = maps_tool_budget_callback(tool, {}, context)
    assert result is not None
    assert "budget" in result["error"]


def test_maps_budget_accepts_production_adk_keyword_signature() -> None:
    context = SimpleNamespace(custom_metadata={})
    tool = SimpleNamespace(name="search_places")

    result = maps_tool_budget_callback(
        tool=tool,
        args={"query": "Serengeti"},
        tool_context=context,
    )
    assert result is None
    assert context.custom_metadata["maps_grounding_call_count"] == 1


def test_attribution_keeps_exact_title_and_link_only() -> None:
    value = {
        "result": {
            "attributions": [
                {"title": "Google Maps: Serengeti", "link": "https://maps.google.com/example"},
                {"title": "not linked", "link": "javascript:alert(1)"},
            ]
        }
    }
    assert extract_maps_attributions(value) == [
        {"title": "Google Maps: Serengeti", "link": "https://maps.google.com/example"}
    ]


def test_grounding_tool_names_cannot_be_map_command_names() -> None:
    # Only the curated map command functions are accepted by chat_service;
    # Maps MCP responses are handled separately as grounding_sources frames.
    assert not set(ALLOWED_MAPS_TOOLS) & {
        "show_wildlife_location",
        "fly_to_poi",
        "track_tourist_trail",
    }


def test_journal_boundary_removes_exact_gps_before_the_agent_can_ground() -> None:
    sighting = SightingRecord(
        id="s1",
        captured_at="2026-01-01T10:00:00Z",
        lat=-2.3,
        lng=34.8,
        accuracy_m=4,
        heading_deg=90,
    )
    rendered = _journal_sighting(sighting)
    assert not {"lat", "lng", "accuracy_m", "heading_deg"} & rendered.keys()


def test_chat_state_carries_company_for_runtime_key_rotation() -> None:
    case = SafariCase(
        id="case-grounding", user_id="user", company_id="tenant-1",
        client=ClientProfile(name="A", email="a@example.com"),
        current_step=SafariJourneyStep.IN_TRIP,
    )
    assert _state_delta_for_case(case)["company_id"] == "tenant-1"
