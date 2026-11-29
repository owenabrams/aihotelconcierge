"""Task delivery boundary for memoir workers.

The application only records work durably and asks this adapter to deliver a
signed/internal worker request.  It never starts an asyncio background task;
failed delivery is repaired by the recovery sweep from the same database rows.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class MemoirTaskQueue(Protocol):
    async def enqueue_memoir(self, job_id: str) -> None: ...


@dataclass
class ManualMemoirTaskQueue:
    """Deterministic local/test adapter; callers explicitly drain task ids."""
    task_ids: list[str] = field(default_factory=list)

    async def enqueue_memoir(self, job_id: str) -> None:
        if job_id not in self.task_ids:
            self.task_ids.append(job_id)


class UnconfiguredMemoirTaskQueue:
    """Production-safe default: admission succeeds and recovery retries delivery."""
    async def enqueue_memoir(self, job_id: str) -> None:
        raise RuntimeError("memoir task queue is not configured")
