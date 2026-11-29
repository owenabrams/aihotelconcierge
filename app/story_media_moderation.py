"""Fail-closed moderation policy for safari-story media (Task 17).

Every uploaded media asset starts as ``draft`` and can only become
``approved``/``rejected`` through an audited staff decision. A processing
completion moves ``draft`` to ``moderating`` (awaiting human review); it never
auto-approves.

This module deliberately reuses the decision vocabulary of
``app/community_moderation.py`` (``ModerationDecision``, ``ModerationActor``,
``can_moderate``) rather than forking a parallel moderation queue. Media
moderation is a status transition on the media row, not a report/assign/
escalate flow, so the queue object itself is not reused — only its naming and
the audit-sink-unavailable fail-closed semantics.
"""

from __future__ import annotations

from app.community_moderation import ModerationActor, ModerationDecision, can_moderate

STORY_MEDIA_STATUSES: tuple[str, ...] = ("draft", "moderating", "approved", "rejected")

# Only unresolved states may be reviewed. A rejected asset is terminal and a
# moderator must re-upload to change content (no silent re-approval path).
_REVIEWABLE_STATUSES: frozenset[str] = frozenset({"draft", "moderating"})

_SUPPORTED_ACTIONS: frozenset[str] = frozenset({"approve", "reject"})


def status_after_processing(status: str) -> str:
    """Return the status after successful processing.

    A freshly admitted ``draft`` becomes ``moderating`` once derivatives have
    been produced; any other status (e.g. ``rejected``) is preserved so
    background work never resurrects a decision.
    """

    return "moderating" if status == "draft" else status


def review_story_media(
    status: str,
    action: str,
    actor: ModerationActor,
    *,
    audit_sink_available: bool = True,
) -> tuple[ModerationDecision, str | None]:
    """Validate and produce a media moderation decision.

    Returns ``(decision, new_status)`` where ``new_status`` is ``None`` when
    the decision is rejected. Reasons mirror ``community_moderation.py`` so the
    admin surface reports the same vocabulary.
    """

    if action not in _SUPPORTED_ACTIONS:
        return ModerationDecision(ok=False, reasons=(f"unsupported_action:{action}",)), None
    if status not in STORY_MEDIA_STATUSES:
        return ModerationDecision(ok=False, reasons=(f"invalid_status:{status}",)), None
    if status not in _REVIEWABLE_STATUSES:
        return ModerationDecision(ok=False, reasons=(f"status_{status}_not_reviewable",)), None
    if not can_moderate(actor):
        return ModerationDecision(ok=False, reasons=("insufficient_role",)), None
    if not audit_sink_available:
        return ModerationDecision(ok=False, reasons=("audit_sink_unavailable",)), None
    return ModerationDecision(ok=True), "approved" if action == "approve" else "rejected"


async def evaluate_story_media_with_sage2(
    image_data: str | bytes,
    *,
    caption: str = "",
    mime_type: str = "image/jpeg",
):
    """Run Sage 2 image triage (wildlife tag, safety verification, Memoir cover score)."""
    from app.adapters.decision_classifier import evaluate_image_decision

    return await evaluate_image_decision(
        image_data,
        context_text=caption,
        purpose="safari_sighting",
        mime_type=mime_type,
    )


__all__ = [
    "STORY_MEDIA_STATUSES",
    "ModerationActor",
    "ModerationDecision",
    "evaluate_story_media_with_sage2",
    "review_story_media",
    "status_after_processing",
]
