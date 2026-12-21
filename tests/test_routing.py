from agentic_project_manager.fixtures import synthetic_event
from agentic_project_manager.graph.events import EventType
from agentic_project_manager.graph.router import route_event


def test_assignment_routes_only_to_planning() -> None:
    event = synthetic_event("route-plan", EventType.ASSIGNMENT)
    assert route_event(event) == "planning"


def test_runtime_events_route_only_to_monitoring() -> None:
    for event_type in (
        EventType.PROGRESS,
        EventType.SLACK,
        EventType.CLOCK,
        EventType.SYSTEM,
    ):
        assert route_event(synthetic_event(event_type.value, event_type)) == "monitoring"

