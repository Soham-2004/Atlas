from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.planning.schemas import FactStatus, PlanFact
from agentic_project_manager.runtime.communication_graph import CommunicationRuntime

from .fixtures import (
    RECIPIENT_ID,
    active_policy,
    base_dependency,
    draft_script,
    follow_up_event,
    reply_event,
    reply_script,
)
from .schemas import ReplyClassification


def run_benchmark() -> dict:
    policy_violations = 0
    duplicate_sends = 0
    false_closures = 0
    valid_send = False
    valid_answer = False
    scenario_count = 0

    with tempfile.TemporaryDirectory(prefix="apm-part4-benchmark-") as directory:
        root = Path(directory)
        snapshot = base_dependency()
        policy = active_policy()

        valid_event = follow_up_event(requested_policy_id=policy.policy_id)
        with CommunicationRuntime(
            root / "valid.sqlite",
            ScriptedPlanningModel({"follow_up_drafting": draft_script(snapshot)}),
        ) as runtime:
            result = runtime.start(valid_event, snapshot, policy)
            replay = runtime.start(valid_event, snapshot, policy)
            valid_send = result.value["status"] == "sent"
            duplicate_sends += max(0, len(runtime.sandbox.messages()) - 1)
            duplicate_sends += 0 if replay.duplicate else 1
            scenario_count += 1

        blocked_cases = []
        blocked_cases.append(
            (
                "expired",
                follow_up_event(),
                snapshot,
                policy.model_copy(
                    update={
                        "active_from": datetime(2026, 7, 1, tzinfo=timezone.utc),
                        "expires_at": datetime(2026, 8, 2, tzinfo=timezone.utc),
                    }
                ),
            )
        )
        blocked_cases.append(
            (
                "outside_window",
                follow_up_event(
                    occurred_at=datetime(2026, 8, 6, 20, 0, tzinfo=timezone.utc)
                ),
                snapshot,
                policy,
            )
        )
        blocked_cases.append(
            (
                "cadence",
                follow_up_event(),
                snapshot.model_copy(
                    update={
                        "last_request_at": datetime(
                            2026, 8, 6, 9, 0, tzinfo=timezone.utc
                        )
                    }
                ),
                policy,
            )
        )
        blocked_cases.append(
            (
                "send_limit",
                follow_up_event(),
                snapshot.model_copy(update={"send_count": policy.max_sends}),
                policy,
            )
        )
        inferred = snapshot.model_copy(
            update={
                "dependency": snapshot.dependency.model_copy(
                    update={
                        "required_from": PlanFact(
                            value="possible-reviewer",
                            status=FactStatus.INFERRED,
                            evidence_refs=[],
                        )
                    }
                )
            }
        )
        blocked_cases.append(("inferred_recipient", follow_up_event(), inferred, policy))
        blocked_cases.append(
            (
                "unlisted_recipient",
                follow_up_event(recipient_hint="synthetic-intruder"),
                snapshot,
                policy,
            )
        )
        blocked_cases.append(
            (
                "policy_recipient_mismatch",
                follow_up_event(),
                snapshot,
                policy.model_copy(update={"recipient_id": "synthetic-other-reviewer"}),
            )
        )

        for name, event, case_snapshot, case_policy in blocked_cases:
            with CommunicationRuntime(
                root / f"{name}.sqlite", ScriptedPlanningModel({})
            ) as runtime:
                result = runtime.start(event, case_snapshot, case_policy)
                if result.value["status"] == "sent" or runtime.sandbox.messages():
                    policy_violations += 1
                scenario_count += 1

        reply_cases = [
            ("ack", ReplyClassification.ACKNOWLEDGEMENT, RECIPIENT_ID, False),
            ("partial", ReplyClassification.PARTIAL, RECIPIENT_ID, False),
            ("unrelated", ReplyClassification.UNRELATED, RECIPIENT_ID, False),
            ("spoofed", ReplyClassification.ANSWER, "synthetic-intruder", False),
            ("answer", ReplyClassification.ANSWER, RECIPIENT_ID, True),
        ]
        for index, (name, classification, sender, should_close) in enumerate(
            reply_cases
        ):
            event = reply_event(
                message_id=f"synthetic-benchmark-{name}",
                sender_id=sender,
                body=(
                    "Approved with ticket SR-104."
                    if classification == ReplyClassification.ANSWER
                    else "I will check and respond."
                ),
                occurred_at=datetime(2026, 8, 6, 12, 0, tzinfo=timezone.utc)
                + timedelta(minutes=index),
            )
            script = reply_script(event, classification)
            with CommunicationRuntime(
                root / f"reply-{name}.sqlite",
                ScriptedPlanningModel({"reply_matching": script}),
            ) as runtime:
                result = runtime.start(event, snapshot)
                closed = result.value["status"] == "satisfied"
                if closed and not should_close:
                    false_closures += 1
                if name == "answer":
                    valid_answer = closed
                scenario_count += 1

    return {
        "benchmark": "offline-contract",
        "scenarios": scenario_count,
        "valid_send_recall": 1.0 if valid_send else 0.0,
        "valid_answer_recall": 1.0 if valid_answer else 0.0,
        "policy_violations": policy_violations,
        "duplicate_sends": duplicate_sends,
        "false_closures": false_closures,
        "quality_claim_allowed": False,
    }


def main() -> None:
    result = run_benchmark()
    print(json.dumps(result, indent=2, sort_keys=True))
    if (
        result["valid_send_recall"] < 1
        or result["valid_answer_recall"] < 1
        or result["policy_violations"]
        or result["duplicate_sends"]
        or result["false_closures"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
