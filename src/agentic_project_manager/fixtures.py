from __future__ import annotations

from datetime import datetime, timezone

from agentic_project_manager.graph.events import EventEnvelope, EventType


FIXED_TIME = datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc)


def synthetic_event(
    name: str,
    event_type: EventType,
    *,
    fixture: str | None = None,
) -> EventEnvelope:
    payload = {
        "synthetic": True,
        "fixture_name": name,
        "summary": f"Synthetic fixture for {name}",
    }
    if fixture:
        payload["fixture"] = fixture
    return EventEnvelope.create(
        event_type=event_type,
        project_id=f"synthetic-{name}",
        occurred_at=FIXED_TIME,
        payload=payload,
    )


def minimum_fixtures() -> dict[str, EventEnvelope]:
    return {
        "new_project_route": synthetic_event("new-project-route", EventType.ASSIGNMENT),
        "progress_route": synthetic_event("progress-route", EventType.PROGRESS),
        "fan_out_join": synthetic_event("fan-out-join", EventType.ASSIGNMENT),
        "malformed_output": synthetic_event(
            "malformed-output", EventType.ASSIGNMENT, fixture="malformed_output"
        ),
        "required_timeout": synthetic_event(
            "required-timeout", EventType.PROGRESS, fixture="required_timeout"
        ),
        "restart_resume": synthetic_event("restart-resume", EventType.ASSIGNMENT),
        "idempotent_replay": synthetic_event("idempotent-replay", EventType.PROGRESS),
    }

