"""Safe, structured data for authenticated memoir web previews."""

from __future__ import annotations

from typing import Any


def build_memoir_preview(source: Any, *, version: int, generated_at: str | None) -> dict[str, Any]:
    """Render only the immutable source captured on the edition/job.

    ``source`` accepts a legacy case only for migration compatibility; new
    editions always pass their persisted snapshot.
    """
    snapshot = source if isinstance(source, dict) else None
    sightings = snapshot.get("sightings", []) if snapshot is not None else source.sightings
    chapters = []
    for sighting in sightings:
        if snapshot is not None:
            note = (sighting.get("note") or "A moment from your safari").strip()
            item_id, occurred_at = sighting["id"], sighting["captured_at"]
            has_photo, location_hidden = bool(sighting.get("has_photo")), False
        else:
            note = (sighting.note or "A moment from your safari").strip()
            item_id, occurred_at = sighting.id, sighting.captured_at.isoformat()
            has_photo = bool(sighting.photo.has_photo)
            location_hidden = sighting.lat is not None or sighting.lng is not None
        chapters.append(
            {
                "id": item_id,
                "title": note.splitlines()[0][:240] or "A moment from your safari",
                "occurred_at": occurred_at,
                "has_photo": has_photo,
                "location_hidden": location_hidden,
            }
        )
    reflections = snapshot.get("reflections", []) if snapshot is not None else []
    return {
        "schema_version": "memoir_preview.v1",
        "version": version,
        "generated_at": generated_at,
        "cover_title": "Your Safari Memoir",
        "chapters": chapters,
        "map": {"available": False, "reason": "Locations are kept private in this preview."},
        "sections": {
            "journal": "ready",
            "reflections": "ready" if reflections else "empty",
            "media": "ready" if chapters else "empty",
        },
        "reflections": [{"id": item["id"], "text": item["text"]} for item in reflections],
    }
