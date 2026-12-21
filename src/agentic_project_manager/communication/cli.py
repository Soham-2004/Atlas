from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path

from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.runtime.communication_graph import CommunicationRuntime

from .fixtures import (
    active_policy,
    base_dependency,
    draft_script,
    follow_up_event,
    reply_event,
    reply_script,
)
from .schemas import DependencySnapshot, ReplyClassification


def main() -> None:
    snapshot = base_dependency()
    policy = active_policy()
    follow_up = follow_up_event(requested_policy_id=policy.policy_id)
    acknowledgement = reply_event(
        message_id="synthetic-msg-ack",
        body="I saw this and will check.",
        occurred_at=datetime(2026, 8, 6, 12, 0, tzinfo=timezone.utc),
    )
    answer = reply_event(
        message_id="synthetic-msg-answer",
        body="Approved. Security review ticket SR-104 is complete.",
        occurred_at=datetime(2026, 8, 6, 15, 0, tzinfo=timezone.utc),
    )
    model = ScriptedPlanningModel(
        {
            "follow_up_drafting": draft_script(snapshot),
            "reply_matching": [
                reply_script(acknowledgement, ReplyClassification.ACKNOWLEDGEMENT),
                reply_script(answer, ReplyClassification.ANSWER),
            ],
        }
    )

    with tempfile.TemporaryDirectory(prefix="apm-part4-demo-") as directory:
        with CommunicationRuntime(Path(directory) / "part4.sqlite", model) as runtime:
            sent = runtime.start(follow_up, snapshot, policy)
            snapshot = DependencySnapshot.model_validate(sent.value["updated_dependency"])
            receipt = sent.value["sandbox_receipt"]
            print(
                f"SENT: {receipt['sandbox_message_id']} | recipient "
                f"{sent.value['outbound_message']['recipient_id']} | sandbox only"
            )

            pending = runtime.start(acknowledgement, snapshot)
            snapshot = DependencySnapshot.model_validate(
                pending.value["updated_dependency"]
            )
            print(
                "ACKNOWLEDGEMENT: dependency remains "
                f"{snapshot.dependency.state}"
            )

            closed = runtime.start(answer, snapshot)
            snapshot = DependencySnapshot.model_validate(
                closed.value["updated_dependency"]
            )
            print(
                f"ANSWER: dependency {snapshot.dependency.key} is "
                f"{snapshot.dependency.state}"
            )
            print(f"SANDBOX MESSAGES: {len(runtime.sandbox.messages())}")


if __name__ == "__main__":
    main()
