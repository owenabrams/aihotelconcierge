from datetime import datetime, timezone
from types import SimpleNamespace

from app.memoir_preview import build_memoir_preview


def test_preview_excludes_coordinates_and_photo_urls() -> None:
    case = SimpleNamespace(
        sightings=[
            SimpleNamespace(
                id="s1",
                note="Elephants at sunset\nA private note",
                captured_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
                lat=-1.234,
                lng=36.789,
                photo=SimpleNamespace(has_photo=True),
            )
        ]
    )

    preview = build_memoir_preview(case, version=2, generated_at="2026-09-02T00:00:00Z")

    assert preview["schema_version"] == "memoir_preview.v1"
    assert preview["chapters"] == [
        {
            "id": "s1",
            "title": "Elephants at sunset",
            "occurred_at": "2026-09-01T00:00:00+00:00",
            "has_photo": True,
            "location_hidden": True,
        }
    ]
    assert "36.789" not in str(preview)
