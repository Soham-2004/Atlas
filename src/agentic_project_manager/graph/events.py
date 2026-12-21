from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .identifiers import stable_id


class EventType(str, Enum):
    ASSIGNMENT = "assignment"
    SLACK = "slack"
    CLOCK = "clock"
    SYSTEM = "system"
    PROGRESS = "progress"


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=8)
    event_type: EventType
    project_id: str = Field(min_length=1)
    occurred_at: datetime
    payload: dict[str, Any]
    schema_version: int = 1

    @field_validator("occurred_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value.astimezone(timezone.utc)

    @classmethod
    def create(
        cls,
        *,
        event_type: EventType,
        project_id: str,
        occurred_at: datetime,
        payload: dict[str, Any],
    ) -> "EventEnvelope":
        normalized_time = occurred_at.astimezone(timezone.utc)
        event_id = stable_id(
            "evt",
            event_type.value,
            project_id,
            normalized_time.isoformat(),
            payload,
        )
        return cls(
            event_id=event_id,
            event_type=event_type,
            project_id=project_id,
            occurred_at=normalized_time,
            payload=payload,
        )


PLANNING_EVENT_TYPES = {EventType.ASSIGNMENT}
MONITORING_EVENT_TYPES = {
    EventType.SLACK,
    EventType.CLOCK,
    EventType.SYSTEM,
    EventType.PROGRESS,
}

