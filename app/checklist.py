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
"""Pre-departure readiness checklist template (Phase A).

`DEFAULT_CHECKLIST_ITEMS` is the client-friendly baseline every case gets
when it enters PRE_DEPARTURE (seeded by `app/resume_handler.py`, Task 2).
`build_checklist_for_package` layers on any package-specific extras declared
in the tour catalogue (e.g. a gorilla-permit confirmation for gorilla-trek
packages) via `pre_departure_checklist_extras`. Checklist items are
self-attested ticks only — no file uploads in Phase A — so this module never
touches the artifact store; it only produces `ChecklistItem` pydantic models
for `app/resume_handler.py` and the checklist endpoints to persist.

Platform Admin (Task 5): `build_checklist_for_package` can also merge
company-scoped `ChecklistDefinitionORM` rows on top of the baseline. Because
the function is sync it cannot run its own async DB query, so the caller
pre-loads the active definitions (via `AdminRepository.list_definitions()`)
into the module-level cache with `set_checklist_definitions()` before calling
`build_checklist_for_package`, then clears them with
`clear_checklist_definitions()` — the same pre-loaded pattern used for the
catalogue in `app.tools.package_matcher`. A definition whose `key` matches a
baseline item overrides that item's `label`/`required`; a new `key` is
appended; package extras always come last. When no definitions are loaded the
behaviour is unchanged (baseline six + package extras only).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import ChecklistItem

DEFAULT_CHECKLIST_ITEMS: list[tuple[str, str]] = [
    ("visa", "Confirm visa / entry requirements for your destination"),
    ("vaccinations", "Confirm required vaccinations and any health prep"),
    ("travel_insurance", "Purchase travel insurance covering your trip dates"),
    ("flight_details", "Share your international flight details with us"),
    ("packing", "Review the packing list for your safari"),
    ("emergency_contact", "Provide an emergency contact for your trip"),
]
"""The six baseline (key, label) pairs every case starts with in PRE_DEPARTURE."""

# Module-level cache of company checklist definitions, pre-loaded by an async
# caller (e.g. `resume_handler`) via `set_checklist_definitions()` immediately
# before a sync `build_checklist_for_package()` call. `build_checklist_for_package`
# is sync and therefore cannot query the DB itself; the caller runs the async
# `AdminRepository.list_definitions()` and hands the rows here. Entries may be
# plain dicts or `ChecklistDefinitionORM` rows — each is read for `key`, `label`,
# `required`, `sort_order`, and `applies_to_package_ids`. Always clear with
# `clear_checklist_definitions()` after use so a later call without a DB session
# falls back to the baseline six.
_checklist_definitions: list[dict] | None = None


def set_checklist_definitions(definitions: list[dict]) -> None:
    """Pre-load company checklist definitions for the next ``build_checklist_for_package`` call.

    ``definitions`` may be plain dicts or ``ChecklistDefinitionORM`` rows; each
    is read for ``key``, ``label``, ``required``, ``sort_order``, and
    ``applies_to_package_ids``. Pass the output of
    ``AdminRepository.list_definitions()``, which already orders by
    ``sort_order``.
    """
    global _checklist_definitions
    _checklist_definitions = list(definitions)


def clear_checklist_definitions() -> None:
    """Drop the pre-loaded definitions so subsequent calls use the baseline only."""
    global _checklist_definitions
    _checklist_definitions = None


def _def_get(defn: Any, name: str, default: Any = None) -> Any:
    """Read a field from a checklist definition that may be a dict or an ORM row."""
    if isinstance(defn, dict):
        return defn.get(name, default)
    return getattr(defn, name, default)


def build_checklist_for_package(
    package: dict[str, Any] | None,
    db: AsyncSession | None = None,
    company_id: str | None = None,
) -> list[ChecklistItem]:
    """Build the PRE_DEPARTURE checklist for a booked package.

    Always includes the six `DEFAULT_CHECKLIST_ITEMS` baseline items, plus
    any package-specific extras declared under `package["pre_departure_checklist_extras"]`
    (a list of `{"key": ..., "label": ...}` dicts, e.g. a gorilla-permit
    confirmation for Uganda/Rwanda gorilla-trek packages). `package=None`
    (package not found / not yet booked) degrades gracefully to just the
    baseline six — unless company definitions are loaded, in which case
    non-package-scoped definition items still apply.

    When company checklist definitions have been pre-loaded via
    `set_checklist_definitions()` they are merged on top of the baseline:
    a definition whose `key` matches a baseline item overrides that item's
    `label` and `required`; a definition with a new `key` is appended as a
    fresh `ChecklistItem`. Definitions with a non-empty
    `applies_to_package_ids` only apply when `package["id"]` is in that list.
    Package extras always append last, after any definition items.

    `db` and `company_id` are accepted for symmetry with the other DB-adapted
    catalogue helpers and so a future async refactor can query directly; the
    current sync implementation drives the merge from the pre-loaded
    `_checklist_definitions` cache rather than these arguments. The caller is
    responsible for pre-loading (and clearing) that cache around each call.

    Args:
        package: The booked package dict (from `app.tools.package_matcher.get_package`),
            or `None`.
        db: Optional async DB session (unused by the sync merge; the caller
            pre-loads definitions instead).
        company_id: Optional company id scope (unused by the sync merge; the
            caller pre-loads definitions instead).

    Returns:
        A list of `ChecklistItem`, all `status="pending"`: baseline items
        first (with any matching definition overrides applied), then new
        definition items in `sort_order`, then any package extras in
        catalogue order.
    """
    items = [ChecklistItem(key=key, label=label) for key, label in DEFAULT_CHECKLIST_ITEMS]
    by_key: dict[str, ChecklistItem] = {item.key: item for item in items}

    if _checklist_definitions:
        package_id = package.get("id") if package else None
        # Iterate in sort_order (defensive — list_definitions already orders).
        ordered = sorted(
            _checklist_definitions,
            key=lambda d: (_def_get(d, "sort_order", 0) or 0, _def_get(d, "key", "") or ""),
        )
        for defn in ordered:
            applies_to = _def_get(defn, "applies_to_package_ids", None)
            # Non-None and non-empty -> only apply to matching package ids.
            if applies_to and (package_id is None or package_id not in applies_to):
                continue
            key = _def_get(defn, "key")
            label = _def_get(defn, "label")
            required = _def_get(defn, "required", True)
            if key in by_key:
                item = by_key[key]
                item.label = label
                item.required = required
            else:
                new_item = ChecklistItem(key=key, label=label, required=required)
                items.append(new_item)
                by_key[key] = new_item

    if package:
        for extra in package.get("pre_departure_checklist_extras", []):
            items.append(ChecklistItem(key=extra["key"], label=extra["label"]))

    return items


def checklist_progress(items: list[ChecklistItem]) -> tuple[int, int]:
    """Return `(done, total)` counts for a checklist."""
    done = sum(1 for item in items if item.status == "done")
    return done, len(items)


__all__ = [
    "DEFAULT_CHECKLIST_ITEMS",
    "build_checklist_for_package",
    "checklist_progress",
    "clear_checklist_definitions",
    "set_checklist_definitions",
]
