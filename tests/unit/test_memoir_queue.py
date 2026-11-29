from app.adapters.task_queue import ManualMemoirTaskQueue
from app.memoir_preview import build_memoir_preview


async def test_manual_queue_deduplicates_delivery_ids() -> None:
    queue = ManualMemoirTaskQueue()
    await queue.enqueue_memoir("job-1")
    await queue.enqueue_memoir("job-1")
    assert queue.task_ids == ["job-1"]


def test_ready_preview_uses_immutable_snapshot_not_case_state() -> None:
    snapshot = {
        "sightings": [
            {
                "id": "s-1",
                "note": "Original memory",
                "captured_at": "2026-09-24T00:00:00Z",
                "has_photo": False,
            }
        ],
        "reflections": [{"id": "r-1", "text": "Included at revision 2", "inclusion_revision": 2}],
    }
    preview = build_memoir_preview(snapshot, version=1, generated_at="2026-09-24T00:01:00Z")
    assert preview["chapters"][0]["title"] == "Original memory"
    assert preview["reflections"] == [{"id": "r-1", "text": "Included at revision 2"}]
