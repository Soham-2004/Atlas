from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from agentic_project_manager.planning.schemas import Dependency, StrictModel


class CommunicationEventKind(str, Enum):
    FOLLOW_UP_DUE = "follow_up_due"
    REPLY_RECEIVED = "reply_received"


class CommunicationEvent(StrictModel):
    kind: CommunicationEventKind
    dependency_key: str = Field(min_length=1)
    source_ref: str = Field(min_length=1)
    requested_policy_id: str | None = None
    recipient_hint: str | None = None
    message_id: str | None = None
    sender_id: str | None = None
    body: str | None = None
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def validate_reply_fields(self) -> "CommunicationEvent":
        reply_fields = (self.message_id, self.sender_id, self.body)
        if self.kind == CommunicationEventKind.REPLY_RECEIVED:
            if any(value is None or value == "" for value in reply_fields):
                raise ValueError("reply events require message_id, sender_id and body")
        elif any(value is not None for value in reply_fields):
            raise ValueError("follow-up events cannot carry reply fields")
        return self


class DependencySnapshot(StrictModel):
    project_id: str = Field(min_length=1)
    dependency: Dependency
    last_request_at: datetime | None = None
    send_count: int = Field(default=0, ge=0)
    satisfied_by_message_id: str | None = None

    @field_validator("last_request_at")
    @classmethod
    def require_request_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("last_request_at must include a timezone")
        return value


class CommunicationPolicy(StrictModel):
    policy_id: str = Field(min_length=1)
    dependency_key: str = Field(min_length=1)
    recipient_id: str = Field(min_length=1)
    channel: Literal["slack_sandbox"] = "slack_sandbox"
    action: Literal["follow_up"] = "follow_up"
    active_from: datetime
    expires_at: datetime
    send_window_start_hour_utc: int = Field(default=9, ge=0, le=23)
    send_window_end_hour_utc: int = Field(default=17, ge=1, le=24)
    minimum_interval_hours: int = Field(default=24, ge=1, le=720)
    max_sends: int = Field(default=3, ge=1, le=20)
    approved_by: str = Field(min_length=1)
    approval_ref: str = Field(min_length=1)
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def validate_policy_window(self) -> "CommunicationPolicy":
        for name, value in (
            ("active_from", self.active_from),
            ("expires_at", self.expires_at),
        ):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must include a timezone")
        if self.expires_at <= self.active_from:
            raise ValueError("policy expiry must follow activation")
        if self.send_window_end_hour_utc <= self.send_window_start_hour_utc:
            raise ValueError("send window must end after it starts")
        return self


class DraftProposal(StrictModel):
    dependency_key: str
    template: Literal["follow_up_question"] = "follow_up_question"
    request_text: str = Field(min_length=1)
    tone: Literal["concise", "neutral", "warm"] = "neutral"
    evidence_refs: list[str] = Field(min_length=1)


class PolicyDecision(StrictModel):
    allowed: bool
    reason_codes: list[str] = Field(default_factory=list)
    policy_id: str
    dependency_key: str
    recipient_id: str | None = None

    @model_validator(mode="after")
    def validate_decision(self) -> "PolicyDecision":
        if self.allowed and self.reason_codes:
            raise ValueError("an allowed policy decision cannot carry denial reasons")
        if not self.allowed and not self.reason_codes:
            raise ValueError("a denied policy decision requires a reason")
        if self.allowed and self.recipient_id is None:
            raise ValueError("an allowed policy decision requires a recipient")
        return self


class OutboundMessage(StrictModel):
    action_id: str
    event_id: str
    policy_id: str
    dependency_key: str
    recipient_id: str
    channel: Literal["slack_sandbox"]
    body: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
    synthetic: Literal[True] = True


class SandboxReceipt(StrictModel):
    sandbox_message_id: str
    action_id: str
    sent_at: datetime
    duplicate: bool = False


class ReplyClassification(str, Enum):
    ANSWER = "answer"
    ACKNOWLEDGEMENT = "acknowledgement"
    PARTIAL = "partial"
    CONTRADICTORY = "contradictory"
    UNRELATED = "unrelated"


class ReplyAssessment(StrictModel):
    message_id: str
    dependency_key: str
    classification: ReplyClassification
    satisfies_dependency: bool
    answer_text: str | None = None
    confidence: float = Field(ge=0, le=1)
    evidence_refs: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_closure_claim(self) -> "ReplyAssessment":
        if self.classification == ReplyClassification.ANSWER:
            if not self.satisfies_dependency or not self.answer_text:
                raise ValueError("answer classifications require answer text and satisfaction")
        elif self.satisfies_dependency:
            raise ValueError("only an answer can satisfy a dependency")
        return self


class OpenCommunicationDecision(StrictModel):
    decision_id: str
    reason: str
    dependency_key: str
    source_event_id: str


class CommunicationGraphState(StrictModel):
    event: dict[str, Any]
    communication_event: CommunicationEvent
    dependency_snapshot: DependencySnapshot
    policy: CommunicationPolicy | None = None
    event_id: str
    run_id: str
    route: Literal["communication"] = "communication"
    branch: Literal["follow_up", "reply"]
    status: str
    policy_decision: PolicyDecision | None = None
    draft: DraftProposal | None = None
    outbound_message: OutboundMessage | None = None
    sandbox_receipt: SandboxReceipt | None = None
    reply_assessment: ReplyAssessment | None = None
    updated_dependency: DependencySnapshot | None = None
    open_decision: OpenCommunicationDecision | None = None
    processed_event_ids: list[str] = Field(default_factory=list)
    sent_action_ids: list[str] = Field(default_factory=list)
    traces: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
