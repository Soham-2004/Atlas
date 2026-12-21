from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from agentic_project_manager.communication.policy import evaluate_policy, render_message
from agentic_project_manager.communication.prompts import ROLE_PROMPTS
from agentic_project_manager.communication.sandbox import SlackSandbox
from agentic_project_manager.communication.schemas import (
    CommunicationEvent,
    CommunicationEventKind,
    CommunicationGraphState,
    CommunicationPolicy,
    DependencySnapshot,
    DraftProposal,
    OpenCommunicationDecision,
    OutboundMessage,
    PolicyDecision,
    ReplyAssessment,
    ReplyClassification,
    SandboxReceipt,
)
from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.graph.reducers import merge_traces, merge_unique_strings
from agentic_project_manager.graph.tracing import make_trace
from agentic_project_manager.planning.model import ModelCall, PlanningModel
from agentic_project_manager.planning.schemas import FactStatus
from agentic_project_manager.runtime.graph import RunResult


class CommunicationChannels(TypedDict, total=False):
    event: dict[str, Any]
    communication_event: dict[str, Any]
    dependency_snapshot: dict[str, Any]
    policy: dict[str, Any] | None
    event_id: str
    run_id: str
    route: str
    branch: str
    status: str
    policy_decision: dict[str, Any] | None
    draft: dict[str, Any] | None
    outbound_message: dict[str, Any] | None
    sandbox_receipt: dict[str, Any] | None
    reply_assessment: dict[str, Any] | None
    updated_dependency: dict[str, Any] | None
    open_decision: dict[str, Any] | None
    processed_event_ids: Annotated[list[str], merge_unique_strings]
    sent_action_ids: Annotated[list[str], merge_unique_strings]
    traces: Annotated[list[dict[str, Any]], merge_traces]
    errors: Annotated[list[str], merge_unique_strings]


def _model_trace(
    state: CommunicationChannels,
    *,
    node: str,
    call: ModelCall,
) -> dict[str, Any]:
    return make_trace(
        state=state,
        node=node,
        output=call.value.model_dump(mode="json"),
        latency_ms=call.latency_ms,
        model=call.model,
        prompt_version=call.prompt_version,
        input_tokens=call.input_tokens,
        output_tokens=call.output_tokens,
    )


def _open_decision(
    state: CommunicationChannels,
    *,
    reason: str,
) -> OpenCommunicationDecision:
    return OpenCommunicationDecision(
        decision_id=stable_id("decision", state["event_id"], reason),
        reason=reason,
        dependency_key=state["communication_event"]["dependency_key"],
        source_event_id=state["event_id"],
    )


def build_communication_graph(
    checkpointer: SqliteSaver,
    model: PlanningModel,
    sandbox: SlackSandbox,
):
    def normalize(state: CommunicationChannels) -> CommunicationChannels:
        envelope = EventEnvelope.model_validate(state["event"])
        communication = CommunicationEvent.model_validate(
            envelope.payload.get("communication")
        )
        snapshot = DependencySnapshot.model_validate(state["dependency_snapshot"])
        policy_raw = state.get("policy")
        policy = (
            CommunicationPolicy.model_validate(policy_raw)
            if policy_raw is not None
            else None
        )
        if envelope.project_id != snapshot.project_id:
            raise ValueError("event project does not match the dependency snapshot")
        if communication.dependency_key != snapshot.dependency.key:
            raise ValueError("event targets a different dependency")
        if communication.kind == CommunicationEventKind.FOLLOW_UP_DUE:
            if envelope.event_type != EventType.CLOCK:
                raise ValueError("follow-up events require a clock envelope")
            if policy is None:
                raise ValueError("follow-up events require an approved policy")
            branch = "follow_up"
        else:
            if envelope.event_type != EventType.SLACK:
                raise ValueError("reply events require a Slack envelope")
            branch = "reply"

        base: CommunicationChannels = {
            "event": envelope.model_dump(mode="json"),
            "communication_event": communication.model_dump(mode="json"),
            "dependency_snapshot": snapshot.model_dump(mode="json"),
            "policy": policy.model_dump(mode="json") if policy else None,
            "event_id": envelope.event_id,
            "run_id": stable_id("run", envelope.event_id, "part4"),
            "route": "communication",
            "branch": branch,
            "status": "normalized",
        }
        base["traces"] = [
            make_trace(state=base, node="normalize_communication_event", output=base)
        ]
        return base

    def route_event(state: CommunicationChannels) -> str:
        return "policy_preflight" if state["branch"] == "follow_up" else "reply_matching"

    def policy_preflight(state: CommunicationChannels) -> CommunicationChannels:
        envelope = EventEnvelope.model_validate(state["event"])
        event = CommunicationEvent.model_validate(state["communication_event"])
        snapshot = DependencySnapshot.model_validate(state["dependency_snapshot"])
        policy = CommunicationPolicy.model_validate(state["policy"])
        decision = evaluate_policy(
            event=event,
            event_id=state["event_id"],
            occurred_at=envelope.occurred_at,
            snapshot=snapshot,
            policy=policy,
        )
        update: CommunicationChannels = {
            "policy_decision": decision.model_dump(mode="json"),
            "status": "drafting" if decision.allowed else "blocked",
        }
        if not decision.allowed:
            update["processed_event_ids"] = [state["event_id"]]
            ambiguity_codes = {
                "event_dependency_mismatch",
                "policy_dependency_mismatch",
                "event_policy_mismatch",
                "recipient_not_confirmed",
                "policy_recipient_mismatch",
                "event_recipient_mismatch",
            }
            ambiguous = sorted(ambiguity_codes & set(decision.reason_codes))
            if ambiguous:
                open_decision = _open_decision(
                    state, reason=", ".join(ambiguous)
                )
                update["open_decision"] = open_decision.model_dump(mode="json")
        update["traces"] = [
            make_trace(state=state, node="policy_preflight", output=update)
        ]
        return update

    def after_preflight(state: CommunicationChannels) -> str:
        return "follow_up_drafting" if state["status"] == "drafting" else END

    def draft_follow_up(state: CommunicationChannels) -> CommunicationChannels:
        try:
            call = model.generate(
                role="follow_up_drafting",
                system_prompt=ROLE_PROMPTS["follow_up_drafting"],
                payload={
                    "dependency": state["dependency_snapshot"],
                    "policy_decision": state["policy_decision"],
                },
                output_type=DraftProposal,
            )
            draft = DraftProposal.model_validate(call.value)
            return {
                "draft": draft.model_dump(mode="json"),
                "status": "rendering",
                "traces": [
                    _model_trace(state, node="follow_up_drafting_subagent", call=call)
                ],
            }
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            update: CommunicationChannels = {
                "status": "incomplete",
                "errors": [f"follow_up_drafting failed: {message}"],
            }
            update["traces"] = [
                make_trace(
                    state=state,
                    node="follow_up_drafting_subagent",
                    output=update,
                    status="error",
                    error=message,
                )
            ]
            return update

    def after_draft(state: CommunicationChannels) -> str:
        return "policy_render" if state["status"] == "rendering" else END

    def policy_render(state: CommunicationChannels) -> CommunicationChannels:
        try:
            message = render_message(
                event_id=state["event_id"],
                event=CommunicationEvent.model_validate(state["communication_event"]),
                snapshot=DependencySnapshot.model_validate(
                    state["dependency_snapshot"]
                ),
                policy=CommunicationPolicy.model_validate(state["policy"]),
                decision=PolicyDecision.model_validate(state["policy_decision"]),
                draft=DraftProposal.model_validate(state["draft"]),
            )
            update: CommunicationChannels = {
                "outbound_message": message.model_dump(mode="json"),
                "status": "ready_to_send",
            }
        except Exception as error:
            update = {
                "status": "incomplete",
                "errors": [f"policy render blocked the draft: {error}"],
            }
        update["traces"] = [
            make_trace(state=state, node="policy_render", output=update)
        ]
        return update

    def after_render(state: CommunicationChannels) -> str:
        return "slack_sandbox_send" if state["status"] == "ready_to_send" else END

    def sandbox_send(state: CommunicationChannels) -> CommunicationChannels:
        message = OutboundMessage.model_validate(state["outbound_message"])
        receipt = sandbox.send(message)
        snapshot = DependencySnapshot.model_validate(state["dependency_snapshot"])
        envelope = EventEnvelope.model_validate(state["event"])
        updated = snapshot.model_copy(
            update={
                "dependency": snapshot.dependency.model_copy(
                    update={"state": "waiting"}
                ),
                "last_request_at": envelope.occurred_at,
                "send_count": snapshot.send_count + 1,
            }
        )
        update: CommunicationChannels = {
            "sandbox_receipt": receipt.model_dump(mode="json"),
            "updated_dependency": updated.model_dump(mode="json"),
            "status": "sent",
            "processed_event_ids": [state["event_id"]],
            "sent_action_ids": [message.action_id],
        }
        update["traces"] = [
            make_trace(state=state, node="slack_sandbox_send", output=update)
        ]
        return update

    def reply_matching(state: CommunicationChannels) -> CommunicationChannels:
        try:
            event = CommunicationEvent.model_validate(state["communication_event"])
            call = model.generate(
                role="reply_matching",
                system_prompt=ROLE_PROMPTS["reply_matching"],
                payload={
                    "dependency": state["dependency_snapshot"],
                    "message": event.model_dump(mode="json"),
                },
                output_type=ReplyAssessment,
            )
            assessment = ReplyAssessment.model_validate(call.value)
            if assessment.message_id != event.message_id:
                raise ValueError("assessment targets a different message")
            if assessment.dependency_key != event.dependency_key:
                raise ValueError("assessment targets a different dependency")
            if not set(assessment.evidence_refs) <= {event.source_ref}:
                raise ValueError("assessment cites evidence outside the reply")
            return {
                "reply_assessment": assessment.model_dump(mode="json"),
                "status": "closure_review",
                "traces": [
                    _model_trace(state, node="reply_matching_subagent", call=call)
                ],
            }
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            update: CommunicationChannels = {
                "status": "incomplete",
                "errors": [f"reply_matching failed: {message}"],
            }
            update["traces"] = [
                make_trace(
                    state=state,
                    node="reply_matching_subagent",
                    output=update,
                    status="error",
                    error=message,
                )
            ]
            return update

    def after_reply_matching(state: CommunicationChannels) -> str:
        return "dependency_closure_gate" if state["status"] == "closure_review" else END

    def dependency_closure_gate(
        state: CommunicationChannels,
    ) -> CommunicationChannels:
        event = CommunicationEvent.model_validate(state["communication_event"])
        assessment = ReplyAssessment.model_validate(state["reply_assessment"])
        snapshot = DependencySnapshot.model_validate(state["dependency_snapshot"])
        recipient = snapshot.dependency.required_from
        authorised_sender = (
            recipient.status == FactStatus.CONFIRMED
            and recipient.value == event.sender_id
        )
        update_state = snapshot.dependency.state
        status = "awaiting_answer"
        open_decision: OpenCommunicationDecision | None = None

        if snapshot.dependency.state in {"satisfied", "cancelled"}:
            status = "already_closed"
        elif snapshot.dependency.state == "disputed":
            status = "disputed"
            open_decision = _open_decision(
                state, reason="a human must resolve the disputed dependency"
            )
        elif assessment.classification == ReplyClassification.ANSWER:
            if authorised_sender and assessment.confidence >= 0.8:
                update_state = "satisfied"
                status = "satisfied"
            else:
                reason = (
                    "answer came from an unauthorised sender"
                    if not authorised_sender
                    else "answer confidence is below the closure threshold"
                )
                open_decision = _open_decision(state, reason=reason)
        elif assessment.classification == ReplyClassification.CONTRADICTORY:
            update_state = "disputed"
            status = "disputed"
            open_decision = _open_decision(
                state, reason="reply contradicts the dependency request"
            )

        updated = snapshot.model_copy(
            update={
                "dependency": snapshot.dependency.model_copy(
                    update={"state": update_state}
                ),
                "satisfied_by_message_id": (
                    event.message_id
                    if status == "satisfied"
                    else snapshot.satisfied_by_message_id
                ),
            }
        )
        update: CommunicationChannels = {
            "updated_dependency": updated.model_dump(mode="json"),
            "status": status,
            "processed_event_ids": [state["event_id"]],
        }
        if open_decision:
            update["open_decision"] = open_decision.model_dump(mode="json")
        update["traces"] = [
            make_trace(state=state, node="dependency_closure_gate", output=update)
        ]
        return update

    builder = StateGraph(CommunicationChannels)
    builder.add_node("normalize_communication_event", normalize)
    builder.add_node("policy_preflight", policy_preflight)
    builder.add_node("follow_up_drafting", draft_follow_up)
    builder.add_node("policy_render", policy_render)
    builder.add_node("slack_sandbox_send", sandbox_send)
    builder.add_node("reply_matching", reply_matching)
    builder.add_node("dependency_closure_gate", dependency_closure_gate)

    builder.add_edge(START, "normalize_communication_event")
    builder.add_conditional_edges("normalize_communication_event", route_event)
    builder.add_conditional_edges("policy_preflight", after_preflight)
    builder.add_conditional_edges("follow_up_drafting", after_draft)
    builder.add_conditional_edges("policy_render", after_render)
    builder.add_edge("slack_sandbox_send", END)
    builder.add_conditional_edges("reply_matching", after_reply_matching)
    builder.add_edge("dependency_closure_gate", END)
    return builder.compile(checkpointer=checkpointer)


class CommunicationRuntime:
    def __init__(self, checkpoint_path: str | Path, model: PlanningModel):
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.checkpoint_path, check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        sandbox_path = self.checkpoint_path.with_suffix(".sandbox.sqlite")
        self.sandbox = SlackSandbox(sandbox_path)
        self.graph = build_communication_graph(self.checkpointer, model, self.sandbox)

    @staticmethod
    def _config(event_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": f"part4:{event_id}"}}

    @staticmethod
    def _result(raw: dict[str, Any], *, duplicate: bool = False) -> RunResult:
        value = {key: item for key, item in raw.items() if key != "__interrupt__"}
        return RunResult(value=value, interrupts=[], duplicate=duplicate)

    def start(
        self,
        event: EventEnvelope,
        dependency_snapshot: DependencySnapshot,
        policy: CommunicationPolicy | None = None,
    ) -> RunResult:
        config = self._config(event.event_id)
        snapshot = self.graph.get_state(config)
        if event.event_id in snapshot.values.get("processed_event_ids", []):
            return RunResult(value=dict(snapshot.values), duplicate=True)
        raw = self.graph.invoke(
            {
                "event": event.model_dump(mode="json"),
                "dependency_snapshot": dependency_snapshot.model_dump(mode="json"),
                "policy": policy.model_dump(mode="json") if policy else None,
            },
            config=config,
        )
        return self._result(raw)

    def state(self, event_id: str) -> CommunicationGraphState:
        snapshot = self.graph.get_state(self._config(event_id))
        return CommunicationGraphState.model_validate(snapshot.values)

    def close(self) -> None:
        self.connection.close()
        self.sandbox.close()

    def __enter__(self) -> "CommunicationRuntime":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
