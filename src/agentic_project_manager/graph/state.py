from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .events import EventEnvelope


class RunStatus(str, Enum):
    RUNNING = "running"
    AWAITING_HUMAN = "awaiting_human"
    INCOMPLETE = "incomplete"
    APPROVED = "approved"
    REJECTED = "rejected"


class StubStatus(str, Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    ERROR = "error"


class StubResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node: str = Field(min_length=1)
    branch: Literal["planning", "monitoring"]
    status: StubStatus
    required: bool = True
    payload: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None

    @model_validator(mode="after")
    def validate_error(self) -> "StubResult":
        if self.status == StubStatus.OK and self.error is not None:
            raise ValueError("successful stub output cannot contain an error")
        if self.status != StubStatus.OK and not self.error:
            raise ValueError("failed stub output must name its error")
        return self


class PendingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str
    role: Literal["contributor", "manager"]
    proposal_id: str
    prompt: str


class HumanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal["approve", "reject"]
    actor_id: str = Field(min_length=1)
    note: str | None = None


class GraphState(BaseModel):
    """Validated, serializable view of the accumulated graph channels."""

    model_config = ConfigDict(extra="forbid")

    event: EventEnvelope
    event_id: str
    run_id: str
    proposal_id: str
    action_id: str
    plan_version_id: str
    route: Literal["planning", "monitoring"]
    status: RunStatus
    stub_results: list[StubResult] = Field(default_factory=list)
    traces: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    pending_decision: PendingDecision | None = None
    processed_event_ids: list[str] = Field(default_factory=list)
    committed_plan: None = None

