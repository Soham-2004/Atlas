from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from agentic_project_manager.fixtures import synthetic_event
from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.graph.state import GraphState


def test_event_ids_are_stable() -> None:
    first = synthetic_event("stable", EventType.ASSIGNMENT)
    second = synthetic_event("stable", EventType.ASSIGNMENT)
    assert first.event_id == second.event_id


def test_event_requires_timezone() -> None:
    with pytest.raises(ValidationError):
        EventEnvelope(
            event_id="evt_invalid",
            event_type=EventType.SYSTEM,
            project_id="synthetic",
            occurred_at=datetime(2026, 8, 4),
            payload={},
        )


def test_agents_cannot_write_committed_plan() -> None:
    event = synthetic_event("authority", EventType.ASSIGNMENT)
    with pytest.raises(ValidationError):
        GraphState.model_validate(
            {
                "event": event.model_dump(mode="json"),
                "event_id": event.event_id,
                "run_id": "run_x",
                "proposal_id": "proposal_x",
                "action_id": "action_x",
                "plan_version_id": "planv_x",
                "route": "planning",
                "status": "running",
                "committed_plan": {"unauthorised": True},
            }
        )

