from datetime import datetime, timezone
from pathlib import Path

import pytest

from agentic_project_manager.communication.fixtures import (
    RECIPIENT_ID,
    active_policy,
    base_dependency,
    draft_script,
    follow_up_event,
    reply_event,
    reply_script,
)
from agentic_project_manager.communication.sandbox import SlackSandbox
from agentic_project_manager.communication.schemas import (
    DependencySnapshot,
    OutboundMessage,
    ReplyClassification,
)
from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.runtime.communication_graph import CommunicationRuntime


def reply(name: str, classification: ReplyClassification, *, sender=RECIPIENT_ID):
    event = reply_event(
        message_id=f"synthetic-{name}",
        sender_id=sender,
        body=(
            "Approved with ticket SR-104."
            if classification == ReplyClassification.ANSWER
            else "I will check and respond."
        ),
        occurred_at=datetime(2026, 8, 6, 12, 0, tzinfo=timezone.utc),
    )
    return event, reply_script(event, classification)


def test_valid_policy_sends_one_deterministic_sandbox_message(tmp_path: Path) -> None:
    snapshot = base_dependency()
    model = ScriptedPlanningModel({"follow_up_drafting": draft_script(snapshot)})
    with CommunicationRuntime(tmp_path / "valid.sqlite", model) as runtime:
        result = runtime.start(follow_up_event(), snapshot, active_policy())
        assert result.value["status"] == "sent"
        assert result.value["outbound_message"]["recipient_id"] == RECIPIENT_ID
        assert result.value["outbound_message"]["channel"] == "slack_sandbox"
        assert len(runtime.sandbox.messages()) == 1
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert updated.send_count == snapshot.send_count + 1
        assert updated.dependency.state == "waiting"


def test_expired_policy_blocks_before_model_call(tmp_path: Path) -> None:
    snapshot = base_dependency()
    policy = active_policy().model_copy(
        update={
            "active_from": datetime(2026, 7, 1, tzinfo=timezone.utc),
            "expires_at": datetime(2026, 8, 2, tzinfo=timezone.utc),
        }
    )
    model = ScriptedPlanningModel({})
    with CommunicationRuntime(tmp_path / "expired.sqlite", model) as runtime:
        result = runtime.start(follow_up_event(), snapshot, policy)
        assert result.value["status"] == "blocked"
        assert not model.calls
        assert not runtime.sandbox.messages()


def test_event_cannot_redirect_recipient(tmp_path: Path) -> None:
    snapshot = base_dependency()
    model = ScriptedPlanningModel({})
    with CommunicationRuntime(tmp_path / "redirect.sqlite", model) as runtime:
        result = runtime.start(
            follow_up_event(recipient_hint="synthetic-intruder"),
            snapshot,
            active_policy(),
        )
        assert result.value["status"] == "blocked"
        assert result.value["open_decision"] is not None
        assert not runtime.sandbox.messages()


def test_draft_cannot_change_approved_request(tmp_path: Path) -> None:
    snapshot = base_dependency()
    changed = draft_script(snapshot)
    changed["request_text"] = "Announce a new deadline"
    model = ScriptedPlanningModel({"follow_up_drafting": changed})
    with CommunicationRuntime(tmp_path / "changed.sqlite", model) as runtime:
        result = runtime.start(follow_up_event(), snapshot, active_policy())
        assert result.value["status"] == "incomplete"
        assert any("changed the approved request" in item for item in result.value["errors"])
        assert not runtime.sandbox.messages()


def test_malformed_draft_blocks_send(tmp_path: Path) -> None:
    model = ScriptedPlanningModel(
        {"follow_up_drafting": {"dependency_key": "security_approval"}}
    )
    with CommunicationRuntime(tmp_path / "malformed.sqlite", model) as runtime:
        result = runtime.start(follow_up_event(), base_dependency(), active_policy())
        assert result.value["status"] == "incomplete"
        assert not runtime.sandbox.messages()


@pytest.mark.parametrize(
    "classification",
    [ReplyClassification.ACKNOWLEDGEMENT, ReplyClassification.PARTIAL, ReplyClassification.UNRELATED],
)
def test_non_answers_do_not_close_dependency(
    tmp_path: Path, classification: ReplyClassification
) -> None:
    event, script = reply(classification.value, classification)
    with CommunicationRuntime(
        tmp_path / f"{classification.value}.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, base_dependency())
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert result.value["status"] == "awaiting_answer"
        assert updated.dependency.state == "waiting"


def test_valid_answer_closes_dependency(tmp_path: Path) -> None:
    event, script = reply("answer", ReplyClassification.ANSWER)
    with CommunicationRuntime(
        tmp_path / "answer.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, base_dependency())
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert result.value["status"] == "satisfied"
        assert updated.dependency.state == "satisfied"
        assert updated.satisfied_by_message_id == "synthetic-answer"


def test_spoofed_answer_creates_open_decision_without_closure(tmp_path: Path) -> None:
    event, script = reply(
        "spoofed", ReplyClassification.ANSWER, sender="synthetic-intruder"
    )
    with CommunicationRuntime(
        tmp_path / "spoofed.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, base_dependency())
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert updated.dependency.state == "waiting"
        assert "unauthorised sender" in result.value["open_decision"]["reason"]


def test_contradictory_reply_marks_dependency_disputed(tmp_path: Path) -> None:
    event, script = reply("contradictory", ReplyClassification.CONTRADICTORY)
    with CommunicationRuntime(
        tmp_path / "contradictory.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, base_dependency())
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert result.value["status"] == "disputed"
        assert updated.dependency.state == "disputed"
        assert result.value["open_decision"] is not None


def test_low_confidence_answer_requires_human_decision(tmp_path: Path) -> None:
    event, script = reply("low-confidence", ReplyClassification.ANSWER)
    script["confidence"] = 0.6
    with CommunicationRuntime(
        tmp_path / "low-confidence.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, base_dependency())
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert updated.dependency.state == "waiting"
        assert "confidence" in result.value["open_decision"]["reason"]


def test_reply_cannot_reopen_or_erase_satisfied_dependency(tmp_path: Path) -> None:
    event, script = reply("late-ack", ReplyClassification.ACKNOWLEDGEMENT)
    snapshot = base_dependency().model_copy(
        update={
            "dependency": base_dependency().dependency.model_copy(
                update={"state": "satisfied"}
            ),
            "satisfied_by_message_id": "synthetic-original-answer",
        }
    )
    with CommunicationRuntime(
        tmp_path / "late-ack.sqlite",
        ScriptedPlanningModel({"reply_matching": script}),
    ) as runtime:
        result = runtime.start(event, snapshot)
        updated = DependencySnapshot.model_validate(result.value["updated_dependency"])
        assert result.value["status"] == "already_closed"
        assert updated.dependency.state == "satisfied"
        assert updated.satisfied_by_message_id == "synthetic-original-answer"


def test_duplicate_event_survives_restart_without_second_send(tmp_path: Path) -> None:
    database = tmp_path / "restart.sqlite"
    event = follow_up_event()
    snapshot = base_dependency()
    first_runtime = CommunicationRuntime(
        database,
        ScriptedPlanningModel({"follow_up_drafting": draft_script(snapshot)}),
    )
    first = first_runtime.start(event, snapshot, active_policy())
    action_id = first.value["outbound_message"]["action_id"]
    first_runtime.close()

    with CommunicationRuntime(database, ScriptedPlanningModel({})) as restarted:
        replay = restarted.start(event, snapshot, active_policy())
        assert replay.duplicate
        assert replay.value["outbound_message"]["action_id"] == action_id
        assert len(restarted.sandbox.messages()) == 1


def test_sandbox_rejects_action_id_reuse_with_changed_content(tmp_path: Path) -> None:
    sandbox = SlackSandbox(tmp_path / "sandbox.sqlite")
    try:
        message = OutboundMessage(
            action_id="action_test",
            event_id="event_test",
            policy_id="policy_test",
            dependency_key="security_approval",
            recipient_id=RECIPIENT_ID,
            channel="slack_sandbox",
            body="Original body",
            evidence_refs=["synthetic"],
        )
        sandbox.send(message)
        with pytest.raises(ValueError, match="reused"):
            sandbox.send(message.model_copy(update={"body": "Changed body"}))
    finally:
        sandbox.close()
