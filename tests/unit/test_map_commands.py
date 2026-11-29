from app.map_commands import (
    MapCommand,
    WildlifeObservation,
    WildlifePayload,
    approximate_location,
    validate_map_command,
)


def test_approximate_location_never_returns_the_raw_point() -> None:
    location = approximate_location(-2.3, 34.8, stable_key="lion", safety_radius_m=1000)
    assert (location.lat, location.lng) != (-2.3, 34.8)
    assert location.radius_m >= 1000


def test_map_command_validation_rejects_non_allowlisted_payload() -> None:
    command = MapCommand(
        command="show_wildlife_location",
        payload=WildlifePayload(observations=[WildlifeObservation(label="Lion", species_slug="lion", location=approximate_location(-2.3, 34.8, stable_key="lion"), source="ranger")]),
    )
    assert validate_map_command(command.model_dump()) is not None
    assert validate_map_command({"schema_version": 2, "command": "show_wildlife_location", "payload": {}}) is None


def test_map_command_tools_import_and_register_on_in_trip_agent() -> None:
    from app.sub_agents.in_trip.agent import in_trip_agent
    from app.tools import map_command_tools

    expected = {"show_wildlife_location", "fly_to_poi", "track_tourist_trail"}
    assert all(callable(getattr(map_command_tools, name)) for name in expected)
    registered = {
        getattr(tool, "name", None)
        or getattr(getattr(tool, "func", None), "__name__", None)
        for tool in in_trip_agent.tools
    }
    assert expected <= registered


def test_map_command_validation_rejects_payload_for_a_different_action() -> None:
    location = approximate_location(-2.3, 34.8, stable_key="lion")
    wildlife_payload = {
        "observations": [
            {
                "label": "Lion",
                "species_slug": "lion",
                "location": location.model_dump(),
                "source": "ranger",
            }
        ]
    }
    assert validate_map_command(
        {"schema_version": 1, "command": "fly_to_poi", "payload": wildlife_payload}
    ) is None
    assert validate_map_command(
        {
            "schema_version": 1,
            "command": "track_tourist_trail",
            "payload": {"label": "Camp", "location": location.model_dump()},
        }
    ) is None
