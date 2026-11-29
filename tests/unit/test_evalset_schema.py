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
"""Structural validation of `tests/eval/eval_config.json` and
`tests/eval/evalsets/*.json` (Task 11) against the real ADK evaluation
schema.

These tests parse the eval config/evalset files through the same ADK
pydantic loaders `adk eval` uses (`load_eval_set_from_file`,
`get_evaluation_criteria_or_default` / `get_eval_metrics_from_config`) and
assert on structure only — eval_case counts/ids, criteria keys/thresholds,
and expected tool-use trajectories. No model is called and no network
access is required, so this is safe to run in CI as part of `make test`
(unlike `make eval`/`make eval-idle`/`make eval-direct`, which need a real
model and are intentionally excluded from CI — see
`tests/eval/evalsets/README.md`).
"""

from __future__ import annotations

from pathlib import Path

from google.adk.evaluation.eval_config import (
    get_eval_metrics_from_config,
    get_evaluation_criteria_or_default,
)
from google.adk.evaluation.local_eval_sets_manager import load_eval_set_from_file

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = REPO_ROOT / "tests" / "eval"
EVALSETS_DIR = EVAL_DIR / "evalsets"
EVAL_CONFIG_PATH = EVAL_DIR / "eval_config.json"
SAFARI_JOURNEY_PATH = EVALSETS_DIR / "safari_journey_eval.json"
IDLE_TIME_DELAY_PATH = EVALSETS_DIR / "idle_time_delay_eval.json"


def _load_eval_set(path: Path):
    return load_eval_set_from_file(str(path), str(path))


def _tool_names(invocation) -> list[str]:
    return [tool_use.name for tool_use in invocation.intermediate_data.tool_uses]


class TestEvalConfig:
    def test_eval_config_file_exists(self) -> None:
        assert EVAL_CONFIG_PATH.is_file()

    def test_eval_config_parses_with_expected_criteria(self) -> None:
        eval_config = get_evaluation_criteria_or_default(str(EVAL_CONFIG_PATH))
        assert set(eval_config.criteria) == {
            "tool_trajectory_avg_score",
            "final_response_match_v2",
        }

        trajectory = eval_config.criteria["tool_trajectory_avg_score"]
        assert trajectory.threshold == 1.0
        assert trajectory.match_type == "IN_ORDER"

        response_match = eval_config.criteria["final_response_match_v2"]
        assert response_match.threshold == 0.8

    def test_eval_config_yields_two_eval_metrics(self) -> None:
        eval_config = get_evaluation_criteria_or_default(str(EVAL_CONFIG_PATH))
        metrics = get_eval_metrics_from_config(eval_config)
        assert len(metrics) == 2
        metric_names = {metric.metric_name for metric in metrics}
        assert metric_names == {"tool_trajectory_avg_score", "final_response_match_v2"}


class TestSafariJourneyEvalSet:
    """`tests/eval/evalsets/safari_journey_eval.json` — MVP happy-path journey."""

    EXPECTED_EVAL_IDS = [
        "inquiry_capture_lead",
        "qualifying_match_packages",
        "qualifying_generate_proposal",
        "negotiating_in_policy_discount_update_proposal",
        "negotiating_out_of_policy_discount_notify_salesperson",
        "ready_to_pay_generate_payment_link",
    ]

    def test_file_exists(self) -> None:
        assert SAFARI_JOURNEY_PATH.is_file()

    def test_loads_with_expected_eval_set_id_and_case_count(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        assert eval_set.eval_set_id == "safari_journey_eval"
        assert len(eval_set.eval_cases) == 6

    def test_eval_case_ids_match_expected_set(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        eval_ids = [case.eval_id for case in eval_set.eval_cases]
        assert eval_ids == self.EXPECTED_EVAL_IDS

    def test_every_case_has_a_session_input_state_with_current_step(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        for case in eval_set.eval_cases:
            assert case.session_input is not None
            state = case.session_input.state
            assert "current_step" in state
            assert "case_id" in state
            assert "pending_signals" in state
            assert "escalation_blocked" in state

    def test_inquiry_capture_lead_transfers_then_captures_lead(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        case = next(c for c in eval_set.eval_cases if c.eval_id == "inquiry_capture_lead")
        tool_names = _tool_names(case.conversation[0])
        assert tool_names == ["transfer_to_agent", "capture_lead"]
        transfer_args = case.conversation[0].intermediate_data.tool_uses[0].args
        assert transfer_args == {"agent_name": "inspiration_agent"}

    def test_in_policy_discount_case_never_calls_notify_salesperson(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        case = next(
            c
            for c in eval_set.eval_cases
            if c.eval_id == "negotiating_in_policy_discount_update_proposal"
        )
        all_tool_names = {
            name for invocation in case.conversation for name in _tool_names(invocation)
        }
        assert "update_proposal" in all_tool_names
        assert "notify_salesperson" not in all_tool_names

    def test_out_of_policy_discount_case_calls_notify_salesperson(self) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        case = next(
            c
            for c in eval_set.eval_cases
            if c.eval_id == "negotiating_out_of_policy_discount_notify_salesperson"
        )
        all_tool_names = {
            name for invocation in case.conversation for name in _tool_names(invocation)
        }
        assert "notify_salesperson" in all_tool_names

    def test_ready_to_pay_case_delegates_to_booking_agent_and_generates_payment_link(
        self,
    ) -> None:
        eval_set = _load_eval_set(SAFARI_JOURNEY_PATH)
        case = next(
            c for c in eval_set.eval_cases if c.eval_id == "ready_to_pay_generate_payment_link"
        )
        all_tool_names = [
            name for invocation in case.conversation for name in _tool_names(invocation)
        ]
        assert "generate_payment_link" in all_tool_names
        transfer_args = [
            tool_use.args
            for invocation in case.conversation
            for tool_use in invocation.intermediate_data.tool_uses
            if tool_use.name == "transfer_to_agent"
        ]
        assert {"agent_name": "booking_agent"} in transfer_args


class TestIdleTimeDelayEvalSet:
    """`tests/eval/evalsets/idle_time_delay_eval.json` — idle gate + resume."""

    EXPECTED_EVAL_IDS = [
        "proposal_sent_idle_gate_status_question",
        "resume_into_negotiating_delegates_to_planning",
    ]

    def test_file_exists(self) -> None:
        assert IDLE_TIME_DELAY_PATH.is_file()

    def test_loads_with_expected_eval_set_id_and_case_count(self) -> None:
        eval_set = _load_eval_set(IDLE_TIME_DELAY_PATH)
        assert eval_set.eval_set_id == "idle_time_delay_eval"
        assert len(eval_set.eval_cases) == 2

    def test_eval_case_ids_match_expected_set(self) -> None:
        eval_set = _load_eval_set(IDLE_TIME_DELAY_PATH)
        eval_ids = [case.eval_id for case in eval_set.eval_cases]
        assert eval_ids == self.EXPECTED_EVAL_IDS

    def test_idle_gate_case_expects_no_tool_calls(self) -> None:
        """PROPOSAL_SENT is an idle gate: no delegation, no tool calls."""
        eval_set = _load_eval_set(IDLE_TIME_DELAY_PATH)
        case = next(
            c for c in eval_set.eval_cases if c.eval_id == "proposal_sent_idle_gate_status_question"
        )
        assert case.session_input.state["current_step"] == "PROPOSAL_SENT"
        for invocation in case.conversation:
            assert _tool_names(invocation) == []

    def test_resume_case_delegates_to_planning_agent(self) -> None:
        eval_set = _load_eval_set(IDLE_TIME_DELAY_PATH)
        case = next(
            c
            for c in eval_set.eval_cases
            if c.eval_id == "resume_into_negotiating_delegates_to_planning"
        )
        assert case.session_input.state["current_step"] == "NEGOTIATING"
        all_tool_names = [
            name for invocation in case.conversation for name in _tool_names(invocation)
        ]
        assert "transfer_to_agent" in all_tool_names
        assert all_tool_names.index("transfer_to_agent") == 0
