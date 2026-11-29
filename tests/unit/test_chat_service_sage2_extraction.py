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
"""Unit tests for the real-time Sage2 preference & reflection extraction in `run_chat_turn`."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from app.chat_service import run_chat_turn
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep


@pytest.fixture
def mock_repo():
    repo = MagicMock()
    repo.get = AsyncMock(return_value=None)
    return repo


@pytest.fixture
def mock_manager():
    manager = MagicMock()
    manager.case_payload = AsyncMock(return_value={"id": "case-test"})
    return manager


@pytest.mark.asyncio
async def test_run_chat_turn_yields_sage2_extraction_for_zuri(mock_repo, mock_manager):
    case = SafariCase(
        id="case-zuri-test",
        user_id="usr-123",
        current_step=SafariJourneyStep.QUALIFYING,
        client=ClientProfile(name="Maya Lin", email="maya@example.com"),
    )

    # Patch local and remote turn to avoid full agent execution
    async def mock_turn(*args, **kwargs):
        yield {"type": "agent_event", "text": "I can arrange that!"}

    with patch("app.chat_service._run_local_turn", side_effect=mock_turn):
        frames = []
        async for frame in run_chat_turn(
            case=case,
            repo=mock_repo,
            manager=mock_manager,
            message="We are 4 people traveling to Serengeti in August with a $15,000 budget",
        ):
            frames.append(frame)

        # Check for sage2_extraction frame
        sage2_frames = [f for f in frames if f.get("type") == "sage2_extraction"]
        assert len(sage2_frames) == 1
        sage = sage2_frames[0]
        assert sage["persona"] == "zuri"
        assert sage["latency_ms"] > 0
        assert "Party Size" in sage["slots"]
        assert "4 travelers" in sage["slots"]["Party Size"]
        assert "Serengeti" in sage["slots"].get("Destinations", "")
        assert "Target Month" in sage["slots"]
        assert "Est. Budget" in sage["slots"]


@pytest.mark.asyncio
async def test_run_chat_turn_yields_sage2_extraction_for_zaabu(mock_repo, mock_manager):
    case = SafariCase(
        id="case-zaabu-test",
        user_id="usr-789",
        current_step=SafariJourneyStep.POST_TRIP,
        client=ClientProfile(name="Liam Ross", email="liam@example.com"),
    )

    async def mock_turn(*args, **kwargs):
        yield {"type": "agent_event", "text": "What an unforgettable safari!"}

    with patch("app.chat_service._run_local_turn", side_effect=mock_turn):
        frames = []
        async for frame in run_chat_turn(
            case=case,
            repo=mock_repo,
            manager=mock_manager,
            message="Our guide Godfrey was incredible and we loved seeing the silverback gorillas!",
        ):
            frames.append(frame)

        sage2_frames = [f for f in frames if f.get("type") == "sage2_extraction"]
        assert len(sage2_frames) == 1
        sage = sage2_frames[0]
        assert sage["persona"] == "zaabu"
        assert "Delight Sentiment" in sage["slots"]
