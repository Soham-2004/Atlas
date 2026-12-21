from __future__ import annotations

from typing import Literal

from .events import EventEnvelope, MONITORING_EVENT_TYPES, PLANNING_EVENT_TYPES


Route = Literal["planning", "monitoring"]


def route_event(event: EventEnvelope) -> Route:
    if event.event_type in PLANNING_EVENT_TYPES:
        return "planning"
    if event.event_type in MONITORING_EVENT_TYPES:
        return "monitoring"
    raise ValueError(f"No route declared for {event.event_type.value}")

