# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Campfire prompt scheduling and delivery pipeline.

Post-trip reflection prompts are scheduled at intervals after the trip
ends. A background tick endpoint processes undelivered prompts, sends
them to the client via in-app chat plus a best-effort email fallback
(a logged-out/away client has no other push mechanism today — see
``app/admin_models.py::CampfirePromptDefinitionORM`` docstring), and
schedules the next prompt in the sequence.

The schedule itself (which prompts exist, their delay, and their
ordering) is company-scoped and DB-backed via ``CampfirePromptDefinitionORM``
— editable from the admin portal — rather than the fixed module-level
``SCHEDULE`` / ``CAMPFIRE_PROMPTS`` dicts this file used to hardcode.
Those two constants are kept below *only* as the one-time seed values a
brand-new company's row set is bootstrapped from (see
``app/db.py::seed_campfire_prompt_definitions_for_company``) and as a
last-resort fallback (see ``_fallback_schedule_entry``) only for a
company that has no definition rows at all (a legacy deployment). Scheduled
rows retain their source definition id, so rename/reorder changes never rely
on an editable display label.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import CampfirePromptORM, CaseORM, _new_id, _utcnow

logger = logging.getLogger(__name__)

# Original fixed schedule intervals — the kind mapped to (delay after
# trip_end, next_kind). Retained only as seed data / fallback; see module
# docstring. Not consulted at all once a company has DB rows for a kind.
SCHEDULE: dict[str, tuple[timedelta, str | None]] = {
    "2h": (timedelta(hours=2), "24h"),
    "24h": (timedelta(hours=24), "3d"),
    "3d": (timedelta(days=3), "7d"),
    "7d": (timedelta(days=7), "30d"),
    "30d": (timedelta(days=30), None),  # terminal — no next prompt
}

# Original fixed prompt templates — the kind mapped to prompt text. Retained
# only as seed data / fallback; see module docstring.
CAMPFIRE_PROMPTS: dict[str, str] = {
    "2h": (
        "The dust is still on your boots and the memories are fresh. "
        "What's the first moment that comes to mind from your journey — "
        "the one that made you stop and just breathe it all in?"
    ),
    "24h": (
        "Now that you've had your first night back in your own bed, "
        "what do you miss most about being out there? The sounds? The "
        "smells? The rhythm of the days?"
    ),
    "3d": (
        "We'd love to hear your story. If you could describe your safari "
        "in just three words, what would they be — and why?"
    ),
    "7d": (
        "A week since your return — has your perspective shifted on "
        "anything? Sometimes the real journey sinks in slowly."
    ),
    "30d": (
        "One month on. Looking back, what's the single moment you'll "
        "be telling friends about for years to come? We'd treasure "
        "hearing it from you."
    ),
}


def _fallback_schedule_entry(schedule_kind: str) -> tuple[timedelta, str | None]:
    """Last-resort (delay, next_kind) when no DB definition row matches.

    Mirrors the old hardcoded-dict behaviour exactly for legacy companies
    that have never been seeded with definitions.
    """
    return SCHEDULE.get(schedule_kind, (timedelta(hours=2), None))


async def _load_definitions(
    session: AsyncSession, company_id: str
) -> tuple[dict[str, object], list[object], int]:
    """Load definitions by immutable id plus the active ordered schedule.

    The count includes inactive rows so callers can distinguish an intentionally
    disabled schedule from a company that predates definition-backed Campfire.
    """
    from app.admin_repo import AdminRepository

    repo = AdminRepository(session)
    all_rows = await repo.list_campfire_prompt_definitions(
        company_id=company_id, active_only=False
    )
    active_ordered = [row for row in all_rows if row.is_active]
    return {row.id: row for row in all_rows}, active_ordered, len(all_rows)


def _next_definition_after(ordered: list[object], current: object | None) -> object | None:
    """Return the next active definition by stable current identity/order."""
    if current is None:
        return None
    for row in ordered:
        if row.sort_order > current.sort_order or (
            row.sort_order == current.sort_order and row.id > current.id
        ):
            return row
    return None


def _legacy_definition_for_kind(definitions: dict[str, object], schedule_kind: str) -> object | None:
    """Best-effort one-time bridge for pre-identity rows, never for new rows."""
    return next(
        (row for row in definitions.values() if row.schedule_kind == schedule_kind), None
    )


async def _deliver_in_app_chat(prompt: CampfirePromptORM) -> bool:
    """Mark a persisted prompt available to the client Campfire chat path.

    Delivered prompts are read from the authoritative case payload by the
    client portal. The row already exists in this transaction, so this is a
    durable in-app delivery rather than a label assigned after an email failure.
    """
    return bool(prompt.id and prompt.case_id and prompt.prompt_text)


async def _send_campfire_email(
    *,
    session: AsyncSession,
    case_row: CaseORM,
    company_id: str,
    prompt_text: str,
    settings,
) -> bool:
    """Best-effort email fallback for a delivered campfire prompt.

    Returns True on a successful send (caller sets ``delivery_channel =
    "email"``), False on any failure or missing recipient email (caller
    keeps the ``"in_app_chat"`` label) — mirrors the swallow-failure pattern
    used by ``send_welcome`` / ``proposal_ready`` / ``escalation`` emails in
    ``app/fast_api_app.py``. Never raises: a broken email send must not
    crash the tick endpoint for other prompts.
    """
    client_email = (case_row.client_email or "").strip()
    if not client_email:
        return False
    try:
        from app.adapters.email import get_email_provider
        from app.admin_repo import AdminRepository
        from app.settings import effective_public_base_url
        from app.tools.proposal_generator import templates_env

        case_data = (
            case_row.payload
            if isinstance(case_row.payload, dict)
            else json.loads(case_row.payload)
        )
        client_name = (case_data.get("client") or {}).get("name")

        admin_repo = AdminRepository(session)
        company = await admin_repo.get_company(company_id)
        sender_email = company.sender_email if company is not None else None

        base_url = await effective_public_base_url(settings, session, company_id)
        client_portal_link = f"{base_url}/client/?case_id={case_row.id}"

        html = templates_env().get_template("emails/campfire_prompt.html.j2").render(
            client_name=client_name,
            prompt_text=prompt_text,
            client_portal_link=client_portal_link,
        )
        await get_email_provider(settings).send(
            to=client_email,
            subject="A moment to reflect on your safari",
            html=html,
            category="campfire_prompt",
            from_email=sender_email,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - best-effort, must not crash the tick
        logger.warning(
            "failed to send campfire_prompt email for case %s: %s", case_row.id, exc
        )
        return False


async def process_campfire_schedule(
    session: AsyncSession,
    settings=None,
) -> int:
    """Deliver due prompts through a real channel and schedule identity-backed successors.

    Legacy constants are consulted only when a company has no definition rows.
    Companies that deliberately deactivate or remove a definition therefore do
    not silently resume the old hardcoded schedule.
    """
    from app.settings import get_settings

    settings = settings or get_settings()
    now = _utcnow()
    result = await session.execute(
        select(CampfirePromptORM).where(CampfirePromptORM.delivered_at.is_(None))
    )
    undelivered = result.scalars().all()
    delivered_count = 0
    definitions_cache: dict[str, tuple[dict[str, object], list[object], int]] = {}

    for prompt in undelivered:
        case_row = await session.get(CaseORM, prompt.case_id)
        if case_row is None:
            continue
        case_data = case_row.payload if isinstance(case_row.payload, dict) else json.loads(case_row.payload)
        trip_ended_str = case_data.get("trip_ended_at")
        if not trip_ended_str:
            continue
        trip_ended = datetime.fromisoformat(trip_ended_str)
        if trip_ended.tzinfo is None:
            trip_ended = trip_ended.replace(tzinfo=timezone.utc)

        company_id = case_row.company_id or settings.DEFAULT_COMPANY_ID
        if company_id not in definitions_cache:
            definitions_cache[company_id] = await _load_definitions(session, company_id)
        definitions_by_id, active_ordered, definition_count = definitions_cache[company_id]

        # New rows use the immutable definition identity. Existing label-only
        # rows may bridge to a current definition once, but are never used to
        # revive fallback behavior for a configured company.
        definition = (
            definitions_by_id.get(prompt.definition_id)
            if prompt.definition_id
            else _legacy_definition_for_kind(definitions_by_id, prompt.schedule_kind)
        )
        # The label bridge is exclusively for rows written before definition_id
        # existed. Stamp it immediately so later renames/reorders remain tied
        # to the same definition identity.
        if definition is not None and prompt.definition_id is None:
            prompt.definition_id = definition.id
        if definition is not None:
            if not definition.is_active:
                logger.info(
                    "Skipping Campfire prompt %s: source definition %s is inactive",
                    prompt.id,
                    definition.id,
                )
                continue
            delay = timedelta(hours=definition.delay_hours)
        elif definition_count:
            logger.warning(
                "Campfire prompt %s has no current source definition in configured company %s; leaving pending",
                prompt.id,
                company_id,
            )
            continue
        else:
            logger.warning(
                "Company %s has no Campfire definitions; using legacy fallback for prompt %s",
                company_id,
                prompt.id,
            )
            delay, _next_kind = _fallback_schedule_entry(prompt.schedule_kind)

        if now < trip_ended + delay:
            continue

        in_app_delivered = await _deliver_in_app_chat(prompt)
        emailed = await _send_campfire_email(
            session=session,
            case_row=case_row,
            company_id=company_id,
            prompt_text=prompt.prompt_text,
            settings=settings,
        )
        if not in_app_delivered and not emailed:
            logger.warning("No delivery channel succeeded for Campfire prompt %s", prompt.id)
            continue

        prompt.delivered_at = now
        prompt.delivery_channel = "email" if emailed else "in_app_chat"
        delivered_count += 1
        logger.info(
            "Delivered Campfire prompt %s for case %s (kind=%s, channel=%s)",
            prompt.id, prompt.case_id, prompt.schedule_kind, prompt.delivery_channel,
        )

        if definition is not None:
            next_definition = _next_definition_after(active_ordered, definition)
            if next_definition is not None:
                session.add(
                    CampfirePromptORM(
                        id=_new_id(),
                        case_id=prompt.case_id,
                        prompt_text=next_definition.prompt_text,
                        schedule_kind=next_definition.schedule_kind,
                        definition_id=next_definition.id,
                        created_at=now,
                    )
                )
        elif definition_count == 0:
            _fallback_delay, next_kind = _fallback_schedule_entry(prompt.schedule_kind)
            if next_kind:
                session.add(
                    CampfirePromptORM(
                        id=_new_id(),
                        case_id=prompt.case_id,
                        prompt_text=CAMPFIRE_PROMPTS.get(next_kind, f"Reflection prompt ({next_kind})"),
                        schedule_kind=next_kind,
                        created_at=now,
                    )
                )

    if delivered_count:
        await session.commit()
    return delivered_count


async def tick_campfire(session: AsyncSession) -> dict:
    """Process due campfire prompts and return a tick summary.

    Called by the ``POST /internal/campfire/tick`` cron endpoint. Returns
    ``{"delivered": N, "timestamp": ISO string}``.
    """
    delivered = await process_campfire_schedule(session)
    return {"delivered": delivered, "timestamp": _utcnow().isoformat()}
