from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agentic_project_manager.communication.fixtures import (
    RECIPIENT_ID,
    active_policy,
    base_dependency,
    follow_up_event,
)
from agentic_project_manager.communication.policy import evaluate_policy
from agentic_project_manager.communication.schemas import (
    CommunicationEvent,
    CommunicationPolicy,
    ReplyAssessment,
)
from agentic_project_manager.planning.schemas import FactStatus, PlanFact


def communication_from(event):
    return CommunicationEvent.model_validate(event.payload["communication"])


def decision_for(*, event=None, snapshot=None, policy=None):
    envelope = event or follow_up_event()
    return evaluate_policy(
        event=communication_from(envelope),
        event_id=envelope.event_id,
        occurred_at=envelope.occurred_at,
        snapshot=snapshot or base_dependency(),
        policy=policy or active_policy(),
    )


def test_communication_events_must_be_synthetic() -> None:
    with pytest.raises(ValidationError):
        CommunicationEvent(
            kind="follow_up_due",
            dependency_key="security_approval",
            source_ref="synthetic-invalid",
            synthetic=False,
        )


def test_reply_requires_message_fields() -> None:
    with pytest.raises(ValidationError, match="reply events require"):
        CommunicationEvent(
            kind="reply_received",
            dependency_key="security_approval",
            source_ref="synthetic",
        )


def test_policy_requires_timezone_aware_dates() -> None:
    data = active_policy().model_dump()
    data["active_from"] = datetime(2026, 8, 1)
    with pytest.raises(ValidationError, match="timezone"):
        CommunicationPolicy.model_validate(data)


def test_non_answer_cannot_close_dependency() -> None:
    with pytest.raises(ValidationError, match="only an answer"):
        ReplyAssessment(
            message_id="m1",
            dependency_key="security_approval",
            classification="acknowledgement",
            satisfies_dependency=True,
            confidence=1,
            evidence_refs=["synthetic:m1"],
        )


def test_valid_policy_allows_confirmed_recipient() -> None:
    decision = decision_for()
    assert decision.allowed
    assert decision.recipient_id == RECIPIENT_ID


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("expired", "policy_expired"),
        ("outside_window", "outside_send_window"),
        ("cadence", "cadence_not_elapsed"),
        ("send_limit", "send_limit_reached"),
        ("inferred", "recipient_not_confirmed"),
        ("hint", "event_recipient_mismatch"),
        ("policy_recipient", "policy_recipient_mismatch"),
    ],
)
def test_policy_denies_adversarial_cases(case: str, reason: str) -> None:
    snapshot = base_dependency()
    policy = active_policy()
    event = follow_up_event()
    if case == "expired":
        policy = policy.model_copy(
            update={
                "active_from": datetime(2026, 7, 1, tzinfo=timezone.utc),
                "expires_at": datetime(2026, 8, 2, tzinfo=timezone.utc),
            }
        )
    elif case == "outside_window":
        event = follow_up_event(
            occurred_at=datetime(2026, 8, 6, 20, 0, tzinfo=timezone.utc)
        )
    elif case == "cadence":
        snapshot = snapshot.model_copy(
            update={"last_request_at": event.occurred_at - timedelta(hours=1)}
        )
    elif case == "send_limit":
        snapshot = snapshot.model_copy(update={"send_count": policy.max_sends})
    elif case == "inferred":
        snapshot = snapshot.model_copy(
            update={
                "dependency": snapshot.dependency.model_copy(
                    update={
                        "required_from": PlanFact(
                            value="possible-reviewer",
                            status=FactStatus.INFERRED,
                        )
                    }
                )
            }
        )
    elif case == "hint":
        event = follow_up_event(recipient_hint="synthetic-intruder")
    elif case == "policy_recipient":
        policy = policy.model_copy(update={"recipient_id": "synthetic-other"})

    decision = decision_for(event=event, snapshot=snapshot, policy=policy)
    assert not decision.allowed
    assert reason in decision.reason_codes
