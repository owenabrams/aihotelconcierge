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
"""Bounded resilience for the nested Google Search research agent."""

from __future__ import annotations

import logging
from typing import Any

from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.tool_context import ToolContext

logger = logging.getLogger(__name__)

RESEARCH_UNAVAILABLE_RESPONSE = (
    "RESEARCH_UNAVAILABLE: Current destination research could not be retrieved after "
    "two Google Search attempts. Use only catalogue-backed destination highlights; do not "
    "state current visa, safety, or season facts."
)


class ResilientResearchTool(AgentTool):
    """Retry one blank nested research response with an explicit safari query.

    ``AgentTool`` returns an empty string when a child turn has no text content.
    That is not a useful research result, so handle it at the application boundary
    rather than allowing the parent agent to treat it as successful research.
    """

    async def run_async(
        self, *, args: dict[str, Any], tool_context: ToolContext
    ) -> str:
        result = self._trim(await super().run_async(args=args, tool_context=tool_context))
        if result:
            return result

        logger.warning("Nested destination research returned blank output; retrying once")
        result = self._trim(
            await super().run_async(
                args=self._safari_retry_args(args),
                tool_context=tool_context,
            )
        )
        if result:
            return result

        logger.warning("Nested destination research returned blank output after retry")
        return RESEARCH_UNAVAILABLE_RESPONSE

    @staticmethod
    def _trim(result: Any) -> str:
        """Return nonblank textual child output without surrounding whitespace."""
        return result.strip() if isinstance(result, str) else ""

    @staticmethod
    def _safari_retry_args(args: dict[str, Any]) -> dict[str, Any]:
        """Normalize the original request into an explicit grounded safari query."""
        request = " ".join(str(args.get("request", "")).split())
        return {
            **args,
            "request": (
                "Research this safari destination question using Google Search. "
                "Return only grounded travel information: "
                f"{request}"
            ),
        }


__all__ = ["RESEARCH_UNAVAILABLE_RESPONSE", "ResilientResearchTool"]
