"""Durable Campfire turn adapter around the shared chat runner.

The Campfire endpoint deliberately does not implement an agent policy.  It
persists the traveler-side audit trail, then delegates streaming to the same
local/remote runner used by ``/chat`` and stores only public assistant text.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any

from app.chat_service import ChatContext, format_chat_context, run_chat_turn
from app.live_safari import LiveSafariManager, is_thread_blocked
from app.state_schema import CaseEvent, SafariCase
from app.story_repository import StoryConflictError, StoryRepository
from app.story_schema import CampfireTurnCreate

ESCALATION_HOLD_MESSAGE = (
    "This conversation is on hold while our team reviews a request that "
    "needs a human decision. Someone will follow up shortly."
)


def request_digest(body: CampfireTurnCreate) -> str:
    """Hash every persisted input that changes a turn's meaning."""
    payload = body.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def message_payload(message: Any) -> dict[str, Any]:
    return {
        "id": message.id,
        "turn_id": message.turn_id,
        "role": message.role,
        "text": message.text,
        "reviewed_text": message.reviewed_text,
        "status": message.status,
        "include_in_memoir": message.include_in_memoir,
        "inclusion_revision": message.inclusion_revision,
        "card_hidden": message.card_hidden,
        "attachment_ids": list(message.attachment_ids or []),
        "created_at": message.created_at.isoformat(),
    }


class CampfireThread:
    """Persisted reflection turns using the existing chat stream as execution seam."""

    def __init__(
        self,
        *,
        case: SafariCase,
        case_repo: Any,
        story_repo: StoryRepository,
        manager: LiveSafariManager,
        is_staff: bool,
    ) -> None:
        self.case = case
        self.case_repo = case_repo
        self.story_repo = story_repo
        self.manager = manager
        self.is_staff = is_staff

    async def _case_update(self) -> dict[str, Any]:
        fresh = await self.case_repo.get(self.case.id)
        payload = await self.manager.case_payload(fresh or self.case)
        if not self.is_staff:
            payload = self.manager.redact_for_client(payload)
        return {"type": "case_update", "case": payload}

    async def stream(self, body: CampfireTurnCreate) -> AsyncIterator[dict[str, Any]]:
        digest = request_digest(body)
        existing = await self.story_repo.get_turn(self.case.id, body.client_turn_id)
        if existing is not None:
            if existing.request_digest != digest:
                raise StoryConflictError("client turn id was already used with a different request")
            # A duplicate may arrive after a lost terminal frame. Reconcile the
            # durable result rather than calling the model a second time.
            if existing.status in {"completed", "failed", "interrupted", "blocked"}:
                for message in await self.story_repo.list_messages(self.case.id, limit=100):
                    if message.turn_id == existing.id and message.role == "assistant":
                        yield {"type": "agent_event", "text": message.text, "reconciled": True}
                yield await self._case_update()
                return
            yield {"type": "agent_event", "text": "Your saved memory is still being reflected on."}
            yield await self._case_update()
            return

        turn, created = await self.story_repo.get_or_create_turn(
            case_id=self.case.id,
            tenant_id=self.case.company_id,
            client_turn_id=body.client_turn_id,
            request_digest=digest,
        )
        if not created:
            for message in await self.story_repo.list_messages(self.case.id, limit=100):
                if message.turn_id == turn.id and message.role == "assistant":
                    yield {"type": "agent_event", "text": message.text, "reconciled": True}
            yield await self._case_update()
            return
        await self.story_repo.add_message(
            case_id=self.case.id,
            turn_id=turn.id,
            ordinal=0,
            role="traveler",
            text=body.message,
            prompt_id=body.prompt_id,
            attachment_ids=body.attachment_ids,
            stop_id=body.stop_id,
        )

        if body.mode == "save_only":
            await self.story_repo.update_turn(turn.id, status="completed")
            yield await self._case_update()
            return

        if is_thread_blocked(self.case):
            await self.story_repo.update_turn(
                turn.id, status="blocked", error_code="escalation_hold"
            )
            yield {"type": "agent_event", "text": ESCALATION_HOLD_MESSAGE}
            yield await self._case_update()
            return

        await self.story_repo.update_turn(turn.id, status="running")
        public_text: list[str] = []
        failed = False
        context = format_chat_context(ChatContext(view="post_trip"), self.case)

        # Sage2 + Jev Campfire Reflection Coprocessor (sub-150ms emotional, intent & service-defect triage)
        sage_preamble = None
        precomputed_triage: dict[str, Any] | None = None
        extra_state: dict[str, Any] = {}
        try:
            from app.services.campfire_sage_engine import get_campfire_sage_engine
            from app.services.safari_jev_engine import evaluate_campfire_jev_decision

            triage_res, jev_res = await asyncio.gather(
                get_campfire_sage_engine().evaluate_reflection(body.message),
                evaluate_campfire_jev_decision(body.message),
                return_exceptions=True,
            )
            triage = None if isinstance(triage_res, Exception) else triage_res
            jev_decision = None if isinstance(jev_res, Exception) else jev_res
            precomputed_triage = {"kind": "campfire", "campfire": triage, "jev": jev_decision}

            hints = []
            if triage and triage.sentiment:
                hints.append(f"sentiment={triage.sentiment} ({triage.sentiment_score:.2f})")
            if triage and triage.species_highlighted:
                hints.append(f"species={', '.join(triage.species_highlighted)}")
            if triage and triage.parks_highlighted:
                hints.append(f"parks={', '.join(triage.parks_highlighted)}")
            if triage and triage.guide_shoutouts:
                hints.append(f"guides={', '.join(triage.guide_shoutouts)}")
            if triage and triage.favorite_moments:
                hints.append(f"highlights={', '.join(triage.favorite_moments)}")
            if triage and triage.memoir_action != "none":
                hints.append(f"memoir_action={triage.memoir_action}")
            if jev_decision:
                hints.append(f"jev_intent={jev_decision.intent}")
                hints.append(f"delight={int(jev_decision.delight_score * 100)}%")
                if jev_decision.rebook_handoff_ready:
                    hints.append(f"rebook_ready={jev_decision.rebook_destination or 'yes'}")

            escalate_flag = bool(
                (triage and triage.service_issue_flag)
                or (jev_decision and jev_decision.escalate_to_ops)
            )
            if escalate_flag:
                issue_desc = (
                    (triage.service_issue_description if triage else None)
                    or "Service defect flagged during post-trip campfire reflection"
                )
                hints.append(f"SERVICE_DEFECT_FLAG={issue_desc}")
                if hasattr(self.case_repo, "append_event"):
                    try:
                        await self.case_repo.append_event(
                            self.case.id,
                            CaseEvent(
                                actor="system",
                                kind="campfire_service_issue_flagged",
                                detail=issue_desc,
                                payload={
                                    "jev_intent": jev_decision.intent if jev_decision else None,
                                    "sentiment": triage.sentiment if triage else None,
                                },
                            ),
                        )
                    except Exception:
                        pass

            if hints:
                summary_str = "; ".join(hints)
                extra_state["coprocessor_summary"] = summary_str
                sage_preamble = f"[Sage2+Jev Campfire Coprocessor: {summary_str}]"
        except Exception:
            pass

        full_preamble = context
        if sage_preamble:
            full_preamble = f"{context}\n{sage_preamble}" if context else sage_preamble
        runner_message = f"{full_preamble}\n\n{body.message}" if full_preamble else body.message
        try:
            async for frame in run_chat_turn(
                case=self.case,
                repo=self.case_repo,
                manager=self.manager,
                message=runner_message,
                precomputed_triage=precomputed_triage,
                extra_state=extra_state or None,
            ):
                frame_type = frame.get("type")
                if frame_type == "case_update":
                    continue
                if frame_type == "agent_event" and isinstance(frame.get("text"), str):
                    public_text.append(frame["text"])
                if frame_type == "error":
                    failed = True
                yield frame
        except (asyncio.CancelledError, GeneratorExit):
            await self.story_repo.update_turn(
                turn.id, status="interrupted", error_code="stream_interrupted"
            )
            raise
        # run_chat_turn normally shields this; retain the saved memory if it doesn't.
        except Exception:
            failed = True
            yield {
                "type": "error",
                "message": "We couldn’t complete that message. Please try again.",
            }

        text = "".join(public_text).strip()
        if text:
            await self.story_repo.add_message(
                case_id=self.case.id,
                turn_id=turn.id,
                ordinal=0,
                role="assistant",
                text=text,
            )
        await self.story_repo.update_turn(
            turn.id,
            status="failed" if failed else "completed",
            error_code="model_failure" if failed else None,
        )
        yield await self._case_update()

    async def include_compatibility_event(self, message: Any) -> None:
        """Keep legacy memoir readers functional without treating assistant text as a quote."""
        if not message.include_in_memoir:
            return
        events = await self.case_repo.list_events(self.case.id)
        if any(
            event.kind == "campfire_response" and event.payload.get("message_id") == message.id
            for event in events
        ):
            return
        text = (message.reviewed_text or message.text).strip()
        await self.case_repo.append_event(
            self.case.id,
            CaseEvent(
                actor="client",
                kind="campfire_response",
                detail="traveler reflection included in memoir source",
                payload={
                    "message_id": message.id,
                    "text": text,
                    "inclusion_revision": message.inclusion_revision,
                },
            ),
        )
        await self.case_repo.append_event(
            self.case.id,
            CaseEvent(
                actor="system",
                kind="memoir_outdated",
                detail="included Campfire reflection changed memoir source",
                payload={"message_id": message.id, "source_revision": message.inclusion_revision},
            ),
        )
