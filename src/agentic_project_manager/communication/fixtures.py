from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.planning.schemas import Dependency, FactStatus, PlanFact

from .schemas import (
    CommunicationEvent,
    CommunicationEventKind,
    CommunicationPolicy,
    DependencySnapshot,
    ReplyClassification,
)


PROJECT_ID = "synthetic-software_release"
DEPENDENCY_KEY = "security_approval"
DEPENDENCY_REF = "synthetic_dependency:security_approval"
RECIPIENT_ID = "synthetic-security-reviewer"


def base_dependency() -> DependencySnapshot:
    dependency = Dependency(
        key=DEPENDENCY_KEY,
        description="Security team approval for the reporting API",
        blocked_work_item_key="deploy_api",
        required_from=PlanFact(
            value=RECIPIENT_ID,
            status=FactStatus.CONFIRMED,
            evidence_refs=[DEPENDENCY_REF],
        ),
        due_date=date(2026, 8, 7),
        date_status=FactStatus.CONFIRMED,
        critical=True,
        evidence_refs=[DEPENDENCY_REF],
        state="waiting",
    )
    return DependencySnapshot(
        project_id=PROJECT_ID,
        dependency=dependency,
        last_request_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
        send_count=1,
    )


def active_policy() -> CommunicationPolicy:
    return CommunicationPolicy(
        policy_id="policy_security_followup_v1",
        dependency_key=DEPENDENCY_KEY,
        recipient_id=RECIPIENT_ID,
        active_from=datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc),
        expires_at=datetime(2026, 8, 31, 0, 0, tzinfo=timezone.utc),
        send_window_start_hour_utc=9,
        send_window_end_hour_utc=17,
        minimum_interval_hours=24,
        max_sends=3,
        approved_by="synthetic-manager",
        approval_ref="synthetic_policy_approval:security_followup",
    )


def follow_up_event(
    *,
    occurred_at: datetime | None = None,
    recipient_hint: str | None = None,
    requested_policy_id: str | None = None,
) -> EventEnvelope:
    when = occurred_at or datetime(2026, 8, 6, 10, 0, tzinfo=timezone.utc)
    communication = CommunicationEvent(
        kind=CommunicationEventKind.FOLLOW_UP_DUE,
        dependency_key=DEPENDENCY_KEY,
        source_ref=f"synthetic_clock:{when.isoformat()}",
        recipient_hint=recipient_hint,
        requested_policy_id=requested_policy_id,
    )
    return EventEnvelope.create(
        event_type=EventType.CLOCK,
        project_id=PROJECT_ID,
        occurred_at=when,
        payload={"communication": communication.model_dump(mode="json")},
    )


def reply_event(
    *,
    message_id: str,
    sender_id: str = RECIPIENT_ID,
    body: str,
    occurred_at: datetime,
) -> EventEnvelope:
    communication = CommunicationEvent(
        kind=CommunicationEventKind.REPLY_RECEIVED,
        dependency_key=DEPENDENCY_KEY,
        source_ref=f"synthetic_message:{message_id}",
        message_id=message_id,
        sender_id=sender_id,
        body=body,
    )
    return EventEnvelope.create(
        event_type=EventType.SLACK,
        project_id=PROJECT_ID,
        occurred_at=occurred_at,
        payload={"communication": communication.model_dump(mode="json")},
    )


def draft_script(snapshot: DependencySnapshot | None = None) -> dict[str, Any]:
    current = snapshot or base_dependency()
    return {
        "dependency_key": current.dependency.key,
        "template": "follow_up_question",
        "request_text": current.dependency.description,
        "tone": "neutral",
        "evidence_refs": current.dependency.evidence_refs,
    }


def reply_script(
    event: EventEnvelope,
    classification: ReplyClassification,
    *,
    confidence: float = 1.0,
) -> dict[str, Any]:
    communication = CommunicationEvent.model_validate(event.payload["communication"])
    is_answer = classification == ReplyClassification.ANSWER
    return {
        "message_id": communication.message_id,
        "dependency_key": communication.dependency_key,
        "classification": classification.value,
        "satisfies_dependency": is_answer,
        "answer_text": communication.body if is_answer else None,
        "confidence": confidence,
        "evidence_refs": [communication.source_ref],
    }
