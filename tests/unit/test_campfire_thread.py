from types import SimpleNamespace

import pytest

from app.campfire_thread import CampfireThread, request_digest
from app.story_schema import CampfireTurnCreate


class FakeStoryRepository:
    def __init__(self):
        self.messages = []
        self.statuses = []

    async def get_turn(self, case_id, client_turn_id):
        return None

    async def get_or_create_turn(self, **kwargs):
        return SimpleNamespace(id="turn-1"), True

    async def add_message(self, **kwargs):
        self.messages.append(kwargs)

    async def update_turn(self, turn_id, **kwargs):
        self.statuses.append((turn_id, kwargs))


class FakeCaseRepository:
    async def get(self, case_id):
        return SimpleNamespace(id=case_id)


class FakeManager:
    async def case_payload(self, case):
        return {"id": case.id}

    def redact_for_client(self, payload):
        return payload


@pytest.mark.asyncio
async def test_save_only_persists_traveler_before_terminal_case_update():
    repository = FakeStoryRepository()
    thread = CampfireThread(
        case=SimpleNamespace(id="case-1", company_id="tenant-1"),
        case_repo=FakeCaseRepository(),
        story_repo=repository,
        manager=FakeManager(),
        is_staff=False,
    )
    body = CampfireTurnCreate(
        client_turn_id="client-turn-1",
        message="The evening elephants were quiet.",
        mode="save_only",
        attachment_ids=["media-1"],
    )

    frames = [frame async for frame in thread.stream(body)]

    assert repository.messages == [
        {
            "case_id": "case-1",
            "turn_id": "turn-1",
            "ordinal": 0,
            "role": "traveler",
            "text": "The evening elephants were quiet.",
            "prompt_id": None,
            "attachment_ids": ["media-1"],
            "stop_id": None,
        }
    ]
    assert repository.statuses == [("turn-1", {"status": "completed"})]
    assert frames == [{"type": "case_update", "case": {"id": "case-1"}}]


def test_turn_digest_changes_when_mutable_client_input_changes():
    original = CampfireTurnCreate(client_turn_id="same", message="A quiet sunset.")
    edited = CampfireTurnCreate(client_turn_id="same", message="A loud sunset.")

    assert request_digest(original) != request_digest(edited)
