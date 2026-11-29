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
"""Smoke tests for `app/safari_coordinator/*`, `app/sub_agents/*/*`, and
`app/tools/maps_tools.py` (Task 7).

All of these must import successfully with no network access and without
`GOOGLE_MAPS_API_KEY` set (agents are built once at import time; the Maps
toolset is only ever constructed lazily and guarded by try/except at each
call site). These tests do not call any model — they only exercise the
offline agent-graph construction and prompt-template rendering.
"""

from __future__ import annotations

import pytest

from app.state_schema import SafariJourneyStep

pytestmark = pytest.mark.usefixtures("_no_google_maps_api_key")


@pytest.fixture
def _no_google_maps_api_key(monkeypatch) -> None:
    """Ensure `GOOGLE_MAPS_API_KEY` is unset and the cached `Settings` is cleared.

    `get_settings()` is `lru_cache`d, so any earlier test (or the real
    environment) leaving a key cached could make the maps-toolset-missing
    assertions in this file silently pass for the wrong reason.
    """
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    from app.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# maps_tools.py: import-time safety + lazy OSError
# ---------------------------------------------------------------------------


def test_maps_tools_module_imports_without_key() -> None:
    """Importing `app.tools.maps_tools` must never fail, key or no key."""
    import app.tools.maps_tools  # noqa: F401 - import-only smoke test


def test_get_maps_toolset_constructs_without_key_for_runtime_rotation() -> None:
    from app.tools.maps_tools import get_maps_toolset

    # Credentials are resolved by the per-session header provider, so an admin
    # can add or rotate one without a process restart.
    assert get_maps_toolset() is not None


def test_get_maps_toolset_succeeds_with_key(monkeypatch) -> None:
    from app.settings import get_settings
    from app.tools.maps_tools import get_maps_toolset

    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        toolset = get_maps_toolset()
        assert toolset is not None
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Sub-agent modules: import cleanly, export the expected module-level agent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("module_path", "attr_name"),
    [
        ("app.sub_agents.inspiration.agent", "inspiration_agent"),
        ("app.sub_agents.planning.agent", "planning_agent"),
        ("app.sub_agents.booking.agent", "booking_agent"),
        ("app.sub_agents.pre_departure.agent", "pre_departure_agent"),
        ("app.sub_agents.in_trip.agent", "in_trip_agent"),
        ("app.sub_agents.post_trip.agent", "post_trip_agent"),
    ],
)
def test_sub_agent_module_exports_agent(module_path: str, attr_name: str) -> None:
    import importlib

    module = importlib.import_module(module_path)
    agent = getattr(module, attr_name)
    assert agent.name == attr_name


# ---------------------------------------------------------------------------
# pre_departure_agent: imports with and without GOOGLE_MAPS_API_KEY, carries
# the four Phase A tools plus get_case_status
# ---------------------------------------------------------------------------

_PRE_DEPARTURE_TOOL_NAMES = {
    "get_checklist",
    "update_checklist_item",
    "generate_trip_brief",
    "set_travel_date",
    "get_case_status",
    "get_outfitter_faq",
}


def _agent_tool_names(agent) -> set[str]:
    names = set()
    for tool in agent.tools:
        name = getattr(tool, "name", None) or getattr(tool, "__name__", None)
        if name:
            names.add(name)
    return names


def test_pre_departure_agent_imports_without_maps_key() -> None:
    """Without `GOOGLE_MAPS_API_KEY`, the agent still imports and carries the four
    core tools plus `get_case_status` — just without a Maps toolset.
    """
    import importlib

    module = importlib.import_module("app.sub_agents.pre_departure.agent")
    module = importlib.reload(module)

    assert module.pre_departure_agent.name == "pre_departure_agent"
    tool_names = _agent_tool_names(module.pre_departure_agent)
    assert _PRE_DEPARTURE_TOOL_NAMES.issubset(tool_names)


def test_pre_departure_agent_imports_with_maps_key(monkeypatch) -> None:
    """With `GOOGLE_MAPS_API_KEY` set, the module-level guarded `try/except OSError`
    picks up the Maps toolset instead of falling back — reload to exercise the
    module-import-time construction with the key present.
    """
    import importlib

    from app.settings import get_settings

    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        module = importlib.import_module("app.sub_agents.pre_departure.agent")
        module = importlib.reload(module)
        assert module.pre_departure_agent.name == "pre_departure_agent"
        tool_names = _agent_tool_names(module.pre_departure_agent)
        assert _PRE_DEPARTURE_TOOL_NAMES.issubset(tool_names)
        assert len(module.pre_departure_agent.tools) == len(_PRE_DEPARTURE_TOOL_NAMES) + 1
    finally:
        get_settings.cache_clear()
        importlib.reload(module)


# ---------------------------------------------------------------------------
# in_trip_agent: imports with and without GOOGLE_MAPS_API_KEY, carries
# get_trip_journal + log_sighting + get_case_status
# ---------------------------------------------------------------------------

_IN_TRIP_TOOL_NAMES = {
    "get_trip_journal",
    "log_sighting",
    "show_wildlife_location",
    "fly_to_poi",
    "list_curated_pois",
    "track_tourist_trail",
    "get_case_status",
    "get_outfitter_faq",
}


def test_in_trip_agent_imports_without_maps_key() -> None:
    """Without `GOOGLE_MAPS_API_KEY`, the agent still imports and carries the
    two Phase B tools plus `get_case_status` — just without a Maps toolset.
    """
    import importlib

    module = importlib.import_module("app.sub_agents.in_trip.agent")
    module = importlib.reload(module)

    assert module.in_trip_agent.name == "in_trip_agent"
    tool_names = _agent_tool_names(module.in_trip_agent)
    assert _IN_TRIP_TOOL_NAMES.issubset(tool_names)


def test_in_trip_agent_imports_with_maps_key(monkeypatch) -> None:
    """With `GOOGLE_MAPS_API_KEY` set, the module-level guarded `try/except OSError`
    picks up the Maps toolset instead of falling back — reload to exercise the
    module-import-time construction with the key present.
    """
    import importlib

    from app.settings import get_settings

    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        module = importlib.import_module("app.sub_agents.in_trip.agent")
        module = importlib.reload(module)
        assert module.in_trip_agent.name == "in_trip_agent"
        tool_names = _agent_tool_names(module.in_trip_agent)
        assert _IN_TRIP_TOOL_NAMES.issubset(tool_names)
        assert len(module.in_trip_agent.tools) == len(_IN_TRIP_TOOL_NAMES) + 1
    finally:
        get_settings.cache_clear()
        importlib.reload(module)


# ---------------------------------------------------------------------------
# Coordinator: root_agent + app, six sub_agents with expected names
# ---------------------------------------------------------------------------

_EXPECTED_SUB_AGENT_NAMES = [
    "inspiration_agent",
    "planning_agent",
    "booking_agent",
    "pre_departure_agent",
    "in_trip_agent",
    "post_trip_agent",
]


# ---------------------------------------------------------------------------
# Every FunctionTool's declaration must actually build — this is the real
# check ADK performs on the first LLM turn (via `get_type_hints()` on the
# wrapped function). A `ToolContext` (or any other annotation type) imported
# only under `TYPE_CHECKING` in a tools/*.py module resolves fine for mypy
# but raises `NameError: name 'ToolContext' is not defined` at runtime, since
# `from __future__ import annotations` makes every annotation a string that
# only gets `eval()`-ed lazily by `get_type_hints()` against the *module's*
# real globals — which never had `ToolContext` bound if it was TYPE_CHECKING-
# only. Caught this regressing live in prod (every real chat turn's first
# tool call 500'd) with no test catching it beforehand, since plain import
# (`test_sub_agent_module_exports_agent` above) never evaluates annotations.
# `_get_declaration()` is the exact FunctionTool method that failed live.
# `client_email_confirmation` (McpToolset, no `_get_declaration`) doesn't
# apply here — the loop only asserts on `FunctionTool` instances.
# ---------------------------------------------------------------------------


def _assert_every_function_tool_declaration_builds(agent) -> None:
    from google.adk.tools.function_tool import FunctionTool

    checked = 0
    for tool in agent.tools:
        if isinstance(tool, FunctionTool):
            declaration = tool._get_declaration()
            assert declaration is not None, f"{agent.name}: {tool.name} declaration is None"
            checked += 1
    assert checked > 0, f"{agent.name} carries no FunctionTool to check"


@pytest.mark.parametrize(
    ("module_path", "attr_name"),
    [
        ("app.sub_agents.inspiration.agent", "inspiration_agent"),
        ("app.sub_agents.planning.agent", "planning_agent"),
        ("app.sub_agents.booking.agent", "booking_agent"),
        ("app.sub_agents.pre_departure.agent", "pre_departure_agent"),
        ("app.sub_agents.in_trip.agent", "in_trip_agent"),
        ("app.sub_agents.post_trip.agent", "post_trip_agent"),
    ],
)
def test_sub_agent_function_tool_declarations_build(module_path: str, attr_name: str) -> None:
    import importlib

    module = importlib.import_module(module_path)
    agent = getattr(module, attr_name)
    _assert_every_function_tool_declaration_builds(agent)


def test_root_agent_and_app_import() -> None:
    from app.safari_coordinator.agent import app, root_agent

    assert root_agent.name == "safari_coordinator"
    assert app.root_agent is root_agent


def test_root_agent_has_six_expected_sub_agents() -> None:
    from app.safari_coordinator.agent import root_agent

    names = [sub_agent.name for sub_agent in root_agent.sub_agents]
    assert names == _EXPECTED_SUB_AGENT_NAMES
    assert len(names) == 6


def test_root_agent_never_exposes_a_state_transition_tool() -> None:
    """The coordinator must route only — it must never carry a tool that could
    change `current_step` directly (that's `SafariResumeHandler`'s job alone).
    """
    from app.safari_coordinator.agent import root_agent

    tool_names = set()
    for tool in root_agent.tools:
        name = getattr(tool, "name", None) or getattr(tool, "__name__", None)
        if name:
            tool_names.add(name)
    assert "state_transition" not in tool_names


# ---------------------------------------------------------------------------
# Coordinator instruction template: renders for all 8 states, both
# escalation_blocked variants
# ---------------------------------------------------------------------------


class _FakeSession:
    def __init__(self, state: dict) -> None:
        self.state = state


class _FakeInvocationContext:
    def __init__(self, state: dict) -> None:
        self.session = _FakeSession(state)
        self.artifact_service = None


def _render_instruction(template: str, state: dict) -> str:
    """Render an ADK instruction template against a fake session, offline.

    Uses the real `google.adk.utils.instructions_utils.inject_session_state`
    engine (the same regex-based `{var_name}` substitution ADK applies to
    string instructions at request time) against a minimal fake
    `InvocationContext`, so this test exercises the exact rendering path the
    coordinator uses in production without needing a live ADK session/model.
    """
    from google.adk.agents.readonly_context import ReadonlyContext
    from google.adk.utils.instructions_utils import inject_session_state

    ctx = ReadonlyContext(_FakeInvocationContext(state))
    return _run_async(inject_session_state(template, ctx))


def _run_async(coro):
    import asyncio

    return asyncio.run(coro)


@pytest.mark.parametrize("step", list(SafariJourneyStep))
@pytest.mark.parametrize("escalation_blocked", [True, False])
def test_coordinator_instruction_renders_for_every_state(
    step: SafariJourneyStep, escalation_blocked: bool
) -> None:
    from app.safari_coordinator.personas import persona_for_step
    from app.safari_coordinator.prompt import COORDINATOR_INSTR

    state = {
        "current_step": step.value,
        "case_summary": "Client: Jane Doe | Preferences: party_size=2",
        "pending_signals": ["awaiting_client_reply"],
        "escalation_blocked": escalation_blocked,
        "persona_style": persona_for_step(step),
    }
    rendered = _render_instruction(COORDINATOR_INSTR, state)

    assert "{current_step}" not in rendered
    assert "{case_summary}" not in rendered
    assert "{pending_signals}" not in rendered
    assert "{escalation_blocked}" not in rendered
    assert "{persona_style}" not in rendered
    assert step.value in rendered
    assert str(escalation_blocked) in rendered


def test_coordinator_instruction_only_templates_the_documented_variables() -> None:
    """Guards against accidentally adding more `{var}` placeholders than the
    plan's §2.5 instruction contract (plus the Phase A persona follow-up)
    documents.
    """
    import re

    from app.safari_coordinator.prompt import COORDINATOR_INSTR

    placeholders = set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", COORDINATOR_INSTR))
    assert placeholders == {
        "current_step",
        "case_summary",
        "pending_signals",
        "escalation_blocked",
        "persona_style",
    }


# ---------------------------------------------------------------------------
# initialize_safari_state before_agent_callback: fresh-session defaults
# ---------------------------------------------------------------------------


async def test_initialize_safari_state_seeds_fresh_session_defaults() -> None:
    from app.safari_coordinator.agent import initialize_safari_state

    class _StateDict(dict):
        pass

    class _FakeCallbackContext:
        def __init__(self) -> None:
            self.state = _StateDict()

    callback_context = _FakeCallbackContext()
    await initialize_safari_state(callback_context)

    assert callback_context.state["current_step"] == SafariJourneyStep.INQUIRY_RECEIVED
    assert callback_context.state["case_id"] is None
    assert callback_context.state["pending_signals"] == []
    assert callback_context.state["escalation_blocked"] is False
    assert isinstance(callback_context.state["case_summary"], str)
    # Fresh session defaults to INQUIRY_RECEIVED → Hype-Man persona.
    from app.safari_coordinator.personas import PERSONA_HYPE_MAN

    assert callback_context.state["persona_style"] == PERSONA_HYPE_MAN


async def test_initialize_safari_state_does_not_overwrite_existing_values() -> None:
    from app.safari_coordinator.agent import initialize_safari_state

    class _FakeCallbackContext:
        def __init__(self, state: dict) -> None:
            self.state = state

    callback_context = _FakeCallbackContext(
        {
            "current_step": SafariJourneyStep.NEGOTIATING,
            "case_id": "case-123",
            "pending_signals": ["discount_requested"],
            "escalation_blocked": True,
        }
    )
    await initialize_safari_state(callback_context)

    assert callback_context.state["current_step"] == SafariJourneyStep.NEGOTIATING
    assert callback_context.state["case_id"] == "case-123"
    assert callback_context.state["pending_signals"] == ["discount_requested"]
    assert callback_context.state["escalation_blocked"] is True
