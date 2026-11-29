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
"""Unit tests for `app/checklist.py` and the new `app/state_schema.py` fields."""

from __future__ import annotations

import pytest

from app.checklist import (
    DEFAULT_CHECKLIST_ITEMS,
    build_checklist_for_package,
    checklist_progress,
    clear_checklist_definitions,
    set_checklist_definitions,
)
from app.state_schema import ChecklistItem, SafariCase


@pytest.fixture
def _reset_definitions() -> None:
    """Ensure no leftover pre-loaded definitions leak between tests."""
    clear_checklist_definitions()
    yield
    clear_checklist_definitions()


def test_build_checklist_for_package_with_none_returns_baseline_six() -> None:
    items = build_checklist_for_package(None)
    assert len(items) == 6
    assert [item.key for item in items] == [key for key, _ in DEFAULT_CHECKLIST_ITEMS]
    assert all(item.status == "pending" for item in items)


def test_build_checklist_for_package_without_extras_key_returns_baseline_six() -> None:
    package = {"id": "some-package", "name": "Some Package"}
    items = build_checklist_for_package(package)
    assert len(items) == 6


def test_build_checklist_for_package_appends_extras() -> None:
    package = {
        "id": "ug-bwindi-gorilla-classic-5d",
        "pre_departure_checklist_extras": [
            {"key": "gorilla_permit_confirmation", "label": "Confirm your gorilla trekking permit"}
        ],
    }
    items = build_checklist_for_package(package)
    assert len(items) == 7
    assert items[-1].key == "gorilla_permit_confirmation"
    assert items[-1].status == "pending"
    # baseline items still come first, unchanged.
    assert [item.key for item in items[:6]] == [key for key, _ in DEFAULT_CHECKLIST_ITEMS]


def test_build_checklist_for_package_multiple_extras() -> None:
    package = {
        "pre_departure_checklist_extras": [
            {"key": "extra_one", "label": "Extra one"},
            {"key": "extra_two", "label": "Extra two"},
        ]
    }
    items = build_checklist_for_package(package)
    assert len(items) == 8
    assert [item.key for item in items[6:]] == ["extra_one", "extra_two"]


def test_checklist_progress_counts_done_vs_total() -> None:
    items = [
        ChecklistItem(key="a", label="A", status="done"),
        ChecklistItem(key="b", label="B", status="pending"),
        ChecklistItem(key="c", label="C", status="done"),
    ]
    assert checklist_progress(items) == (2, 3)


def test_checklist_progress_empty_list() -> None:
    assert checklist_progress([]) == (0, 0)


def test_checklist_progress_all_pending() -> None:
    items = build_checklist_for_package(None)
    assert checklist_progress(items) == (0, 6)


def test_safari_case_old_payload_without_new_keys_still_validates() -> None:
    """Old case payloads (pre-Phase-A) lack `checklist`/`trip_brief` — pydantic
    defaults must fill them in cleanly so old sqlite rows still deserialize."""
    old_payload = {
        "id": "case-123",
        "user_id": "user-abc",
        "current_step": "DEPOSIT_PAID",
    }
    case = SafariCase.model_validate(old_payload)
    assert case.checklist == []
    assert case.trip_brief is None
    assert case.preferences is None


def test_safari_case_old_preferences_payload_without_travel_date_validates() -> None:
    old_payload = {
        "id": "case-123",
        "user_id": "user-abc",
        "preferences": {"party_size": 2, "budget_usd": 5000},
    }
    case = SafariCase.model_validate(old_payload)
    assert case.preferences is not None
    assert case.preferences.travel_date is None


# ---------------------------------------------------------------------------
# Platform Admin (Task 5): DB checklist-definition merge
# ---------------------------------------------------------------------------


def test_definition_override_updates_baseline_label_and_required(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [
            {"key": "visa", "label": "Upload your e-visa PDF", "required": False, "sort_order": 0},
        ]
    )
    items = build_checklist_for_package(None)
    visa = next(item for item in items if item.key == "visa")
    assert visa.label == "Upload your e-visa PDF"
    assert visa.required is False
    # Override, not append — baseline count is unchanged.
    assert len(items) == 6
    assert [item.key for item in items] == [key for key, _ in DEFAULT_CHECKLIST_ITEMS]


def test_definition_new_key_appends_item(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [
            {
                "key": "gorilla_permit",
                "label": "Confirm gorilla trekking permit",
                "required": True,
                "sort_order": 10,
            },
        ]
    )
    items = build_checklist_for_package(None)
    assert len(items) == 7
    assert items[-1].key == "gorilla_permit"
    assert items[-1].label == "Confirm gorilla trekking permit"
    assert items[-1].required is True
    assert items[-1].status == "pending"
    # baseline items still come first, unchanged.
    assert [item.key for item in items[:6]] == [key for key, _ in DEFAULT_CHECKLIST_ITEMS]


def test_definition_applies_to_package_ids_filters_by_package(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [
            {
                "key": "permit",
                "label": "Permit",
                "required": True,
                "sort_order": 1,
                "applies_to_package_ids": ["pkg-a"],
            },
        ]
    )
    matching = build_checklist_for_package({"id": "pkg-a"})
    assert any(item.key == "permit" for item in matching)
    other = build_checklist_for_package({"id": "pkg-b"})
    assert not any(item.key == "permit" for item in other)
    # A package-scoped definition does not apply when there is no package.
    assert not any(item.key == "permit" for item in build_checklist_for_package(None))


def test_definition_empty_applies_to_means_all_packages(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [
            {
                "key": "global_extra",
                "label": "Global",
                "required": True,
                "sort_order": 5,
                "applies_to_package_ids": [],
            },
        ]
    )
    items = build_checklist_for_package({"id": "any-pkg"})
    assert any(item.key == "global_extra" for item in items)


def test_package_extras_append_after_definition_items(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [
            {"key": "def_extra", "label": "Def extra", "required": True, "sort_order": 2},
        ]
    )
    package = {
        "id": "pkg-x",
        "pre_departure_checklist_extras": [
            {"key": "pkg_extra", "label": "Pkg extra"},
        ],
    }
    items = build_checklist_for_package(package)
    assert [item.key for item in items] == [
        *[key for key, _ in DEFAULT_CHECKLIST_ITEMS],
        "def_extra",
        "pkg_extra",
    ]


def test_clear_checklist_definitions_restores_baseline(_reset_definitions: None) -> None:
    set_checklist_definitions(
        [{"key": "extra", "label": "Extra", "required": True, "sort_order": 1}],
    )
    assert len(build_checklist_for_package(None)) == 7
    clear_checklist_definitions()
    assert len(build_checklist_for_package(None)) == 6


def test_build_checklist_accepts_orm_like_rows(_reset_definitions: None) -> None:
    """Definitions may be passed as ORM rows (attribute access), not just dicts."""

    class _Row:
        key = "visa"
        label = "Visa override"
        required = False
        sort_order = 0
        applies_to_package_ids = None

    set_checklist_definitions([_Row()])
    items = build_checklist_for_package(None)
    visa = next(item for item in items if item.key == "visa")
    assert visa.label == "Visa override"
    assert visa.required is False
    assert len(items) == 6
