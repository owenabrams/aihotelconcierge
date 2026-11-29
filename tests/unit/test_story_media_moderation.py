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
"""Fail-closed media moderation policy (Task 17)."""

from __future__ import annotations

from app.community_moderation import ModerationActor
from app.story_media_moderation import review_story_media, status_after_processing


def _actor(role: str = "moderator") -> ModerationActor:
    return ModerationActor(staff_id="staff-1", role=role)


def test_processing_moves_draft_to_moderating_never_auto_approves() -> None:
    assert status_after_processing("draft") == "moderating"
    # Background work never resurrects a review decision.
    assert status_after_processing("rejected") == "rejected"
    assert status_after_processing("approved") == "approved"


def test_approve_draft_is_audited_and_allowed() -> None:
    decision, new_status = review_story_media("draft", "approve", _actor())
    assert decision.ok
    assert new_status == "approved"


def test_reject_moderating_is_allowed() -> None:
    decision, new_status = review_story_media("moderating", "reject", _actor())
    assert decision.ok
    assert new_status == "rejected"


def test_unsupported_action_rejected() -> None:
    decision, new_status = review_story_media("draft", "publish", _actor())
    assert not decision.ok
    assert "unsupported_action:publish" in decision.reasons
    assert new_status is None


def test_unknown_status_rejected() -> None:
    decision, _ = review_story_media("public", "approve", _actor())
    assert not decision.ok
    assert "invalid_status:public" in decision.reasons


def test_terminal_approved_status_not_reviewable() -> None:
    decision, _ = review_story_media("approved", "reject", _actor())
    assert not decision.ok
    assert "status_approved_not_reviewable" in decision.reasons


def test_insufficient_role_rejected() -> None:
    decision, _ = review_story_media("draft", "approve", _actor(role="staff"))
    assert not decision.ok
    assert "insufficient_role" in decision.reasons


def test_moderation_owner_can_approve() -> None:
    decision, new_status = review_story_media(
        "moderating", "approve", _actor(role="moderation_owner")
    )
    assert decision.ok
    assert new_status == "approved"


def test_audit_sink_unavailable_fails_closed() -> None:
    decision, new_status = review_story_media(
        "draft", "approve", _actor(), audit_sink_available=False
    )
    assert not decision.ok
    assert "audit_sink_unavailable" in decision.reasons
    assert new_status is None
