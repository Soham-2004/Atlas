from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.graph.reducers import merge_traces, merge_unique_strings
from agentic_project_manager.graph.tracing import make_trace
from agentic_project_manager.planning.model import ModelCall, PlanningModel
from agentic_project_manager.planning.prompts import ROLE_PROMPTS
from agentic_project_manager.planning.reducer import (
    assemble_candidate_plan,
    build_specialist_bundle,
    merge_specialist_results,
)
from agentic_project_manager.planning.schemas import (
    AssignmentBrief,
    CandidatePlan,
    ContributorDecision,
    Critique,
    DecompositionOutput,
    DependencyOutput,
    PlanVersion,
    PlanningGraphState,
    ScheduleOutput,
    SpecialistResult,
    SupervisorBrief,
    SupervisorOutput,
)
from agentic_project_manager.runtime.graph import RunResult


class PlanningChannels(TypedDict, total=False):
    event: dict[str, Any]
    assignment: dict[str, Any]
    event_id: str
    run_id: str
    proposal_id: str
    route: str
    status: str
    supervisor_brief: dict[str, Any] | None
    specialist_results: Annotated[list[dict[str, Any]], merge_specialist_results]
    specialist_bundle: dict[str, Any] | None
    supervisor_output: dict[str, Any] | None
    candidate_plan: dict[str, Any] | None
    critique: dict[str, Any] | None
    critique_cycles: int
    review_round: int
    pending_decision: dict[str, Any] | None
    human_decision: dict[str, Any] | None
    committed_plan: dict[str, Any] | None
    processed_event_ids: Annotated[list[str], merge_unique_strings]
    traces: Annotated[list[dict[str, Any]], merge_traces]
    errors: Annotated[list[str], merge_unique_strings]


def _model_trace(
    state: PlanningChannels,
    *,
    node: str,
    call: ModelCall,
    cycle: int | None = None,
) -> dict[str, Any]:
    return make_trace(
        state=state,
        node=node,
        output=call.value.model_dump(mode="json"),
        phase=f"cycle-{cycle}" if cycle is not None else "complete",
        latency_ms=call.latency_ms,
        model=call.model,
        prompt_version=call.prompt_version,
        input_tokens=call.input_tokens,
        output_tokens=call.output_tokens,
        cycle=cycle,
    )


def build_planning_graph(checkpointer: SqliteSaver, model: PlanningModel):
    def normalize_assignment(state: PlanningChannels) -> PlanningChannels:
        event = EventEnvelope.model_validate(state["event"])
        if event.event_type != EventType.ASSIGNMENT:
            raise ValueError("Part 2 accepts assignment events only")
        assignment = AssignmentBrief.model_validate(event.payload.get("assignment"))
        if assignment.project_id != event.project_id:
            raise ValueError("assignment and event project IDs must match")
        base: PlanningChannels = {
            "event": event.model_dump(mode="json"),
            "assignment": assignment.model_dump(mode="json"),
            "event_id": event.event_id,
            "run_id": stable_id("run", event.event_id, "part2"),
            "proposal_id": stable_id("proposal", event.event_id, "v1"),
            "route": "planning",
            "status": "running",
            "critique_cycles": 0,
            "review_round": 0,
            "committed_plan": None,
        }
        base["traces"] = [
            make_trace(state=base, node="normalize_assignment", output=base)
        ]
        return base

    def supervisor_prepare(state: PlanningChannels) -> PlanningChannels:
        call = model.generate(
            role="supervisor_prepare",
            system_prompt=ROLE_PROMPTS["supervisor_prepare"],
            payload={"assignment": state["assignment"]},
            output_type=SupervisorBrief,
        )
        return {
            "supervisor_brief": call.value.model_dump(mode="json"),
            "traces": [
                _model_trace(state, node="project_supervisor_prepare", call=call)
            ],
        }

    def run_specialist(
        state: PlanningChannels,
        *,
        role: str,
        output_type: type[DecompositionOutput | DependencyOutput | ScheduleOutput],
    ) -> PlanningChannels:
        payload = {
            "assignment": state["assignment"],
            "supervisor_brief": state["supervisor_brief"],
        }
        if role in {"dependency", "schedule"}:
            decomposition_result = next(
                SpecialistResult.model_validate(item)
                for item in state.get("specialist_results", [])
                if item.get("role") == "decomposition"
            )
            payload["decomposition"] = decomposition_result.payload
        call = model.generate(
            role=role,
            system_prompt=ROLE_PROMPTS[role],
            payload=payload,
            output_type=output_type,
        )
        result = SpecialistResult(
            role=role,
            payload=call.value.model_dump(mode="json"),
        )
        return {
            "specialist_results": [result.model_dump(mode="json")],
            "traces": [_model_trace(state, node=f"{role}_subagent", call=call)],
        }

    def decomposition(state: PlanningChannels) -> PlanningChannels:
        return run_specialist(state, role="decomposition", output_type=DecompositionOutput)

    def dependency(state: PlanningChannels) -> PlanningChannels:
        return run_specialist(state, role="dependency", output_type=DependencyOutput)

    def schedule(state: PlanningChannels) -> PlanningChannels:
        return run_specialist(state, role="schedule", output_type=ScheduleOutput)

    def plan_reducer(state: PlanningChannels) -> PlanningChannels:
        bundle = build_specialist_bundle(
            state["specialist_results"],
            allowed_evidence_refs={state["assignment"]["source_ref"]},
        )
        output = {"specialist_bundle": bundle.model_dump(mode="json")}
        output["traces"] = [
            make_trace(state=state, node="plan_reducer", output=output)
        ]
        return output

    def supervisor_assemble(state: PlanningChannels) -> PlanningChannels:
        cycle = state.get("critique_cycles", 0)
        payload = {
            "assignment": state["assignment"],
            "supervisor_brief": state["supervisor_brief"],
            "specialist_bundle": state["specialist_bundle"],
            "previous_candidate": state.get("candidate_plan"),
            "critic_feedback": state.get("critique"),
        }
        call = model.generate(
            role="supervisor_assemble",
            system_prompt=ROLE_PROMPTS["supervisor_assemble"],
            payload=payload,
            output_type=SupervisorOutput,
        )
        supervisor = SupervisorOutput.model_validate(call.value)
        bundle = build_specialist_bundle(
            state["specialist_results"],
            allowed_evidence_refs={state["assignment"]["source_ref"]},
        )
        plan = assemble_candidate_plan(
            project_id=state["assignment"]["project_id"],
            proposal_id=state["proposal_id"],
            bundle=bundle,
            supervisor=supervisor,
        )
        return {
            "supervisor_output": supervisor.model_dump(mode="json"),
            "candidate_plan": plan.model_dump(mode="json"),
            "status": "critic_review",
            "traces": [
                _model_trace(
                    state,
                    node="project_supervisor_assemble",
                    call=call,
                    cycle=cycle,
                )
            ],
        }

    def critic(state: PlanningChannels) -> PlanningChannels:
        cycle = state.get("critique_cycles", 0) + 1
        review_round = state.get("review_round", 0)
        call = model.generate(
            role="critic",
            system_prompt=ROLE_PROMPTS["critic"],
            payload={
                "assignment": state["assignment"],
                "candidate_plan": state["candidate_plan"],
                "authority_rules": {
                    "agents_may_commit": False,
                    "confirmed_fields_need_evidence": True,
                    "contributor_approval_required": True,
                },
            },
            output_type=Critique,
        )
        critique = Critique.model_validate(call.value)
        update: PlanningChannels = {
            "critique": critique.model_dump(mode="json"),
            "critique_cycles": cycle,
            "traces": [
                make_trace(
                    state=state,
                    node="plan_policy_critic",
                    output=call.value.model_dump(mode="json"),
                    phase=f"round-{review_round}-cycle-{cycle}",
                    latency_ms=call.latency_ms,
                    model=call.model,
                    prompt_version=call.prompt_version,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    cycle=cycle,
                )
            ],
        }
        if critique.ready or cycle >= 3:
            candidate = CandidatePlan.model_validate(state["candidate_plan"])
            if not critique.ready:
                candidate = candidate.model_copy(update={"incomplete": True})
                update["candidate_plan"] = candidate.model_dump(mode="json")
                update["errors"] = [issue.message for issue in critique.issues]
            pending = {
                "decision_id": stable_id("decision", state["run_id"], review_round, cycle),
                "role": "contributor",
                "proposal_id": state["proposal_id"],
                "prompt": "Approve, edit or reject the version-one synthetic plan",
                "candidate_plan": candidate.model_dump(mode="json"),
                "critic": critique.model_dump(mode="json"),
            }
            update["pending_decision"] = pending
            update["status"] = "awaiting_contributor"
            update["traces"].append(
                make_trace(
                    state={**state, **update},
                    node="contributor_review",
                    output=pending,
                    status="interrupted",
                    phase=f"interrupt-{review_round}-{cycle}",
                    cycle=cycle,
                )
            )
        return update

    def after_critic(state: PlanningChannels) -> str:
        critique = Critique.model_validate(state["critique"])
        if critique.ready or state["critique_cycles"] >= 3:
            return "contributor_review"
        return "project_supervisor_assemble"

    def contributor_review(state: PlanningChannels) -> PlanningChannels:
        raw = interrupt(state["pending_decision"])
        decision = ContributorDecision.model_validate(raw)
        review_round = state.get("review_round", 0)
        update: PlanningChannels = {
            "human_decision": decision.model_dump(mode="json"),
            "pending_decision": None,
        }
        if decision.action == "approve":
            update["status"] = "approval_recorded"
        elif decision.action == "reject":
            update["status"] = "rejected"
            update["processed_event_ids"] = [state["event_id"]]
        else:
            edited = decision.edited_plan
            assert edited is not None
            if edited.project_id != state["assignment"]["project_id"]:
                raise ValueError("edited plan cannot change project ID")
            if edited.proposal_id != state["proposal_id"]:
                raise ValueError("edited plan cannot change proposal ID")
            update["candidate_plan"] = edited.model_dump(mode="json")
            update["critique_cycles"] = 0
            update["review_round"] = review_round + 1
            update["status"] = "critic_review"
        update["traces"] = [
            make_trace(
                state=state,
                node="contributor_review",
                output=update,
                phase=f"resume-{decision.action}-round-{review_round}",
            )
        ]
        return update

    def after_contributor(state: PlanningChannels) -> str:
        decision = ContributorDecision.model_validate(state["human_decision"])
        if decision.action == "approve":
            return "commit_plan"
        if decision.action == "edit":
            return "plan_policy_critic"
        return END

    def commit_plan(state: PlanningChannels) -> PlanningChannels:
        decision = ContributorDecision.model_validate(state["human_decision"])
        if decision.action != "approve":
            raise ValueError("plan service requires contributor approval")
        candidate = CandidatePlan.model_validate(state["candidate_plan"])
        committed_candidate = candidate.model_copy(
            update={
                "work_items": [
                    item.model_copy(update={"state": "ready"})
                    for item in candidate.work_items
                ]
            }
        )
        version = PlanVersion(
            plan_version_id=stable_id("planv", state["event_id"], 1),
            source_event_id=state["event_id"],
            committed_at=datetime.now(timezone.utc),
            committed_by=decision.actor_id,
            plan=committed_candidate,
        )
        update: PlanningChannels = {
            "committed_plan": version.model_dump(mode="json"),
            "status": "confirmed",
            "processed_event_ids": [state["event_id"]],
        }
        update["traces"] = [
            make_trace(state=state, node="plan_service_commit", output=update)
        ]
        return update

    builder = StateGraph(PlanningChannels)
    builder.add_node("normalize_assignment", normalize_assignment)
    builder.add_node("project_supervisor_prepare", supervisor_prepare)
    builder.add_node("decomposition_subagent", decomposition)
    builder.add_node("dependency_subagent", dependency)
    builder.add_node("schedule_subagent", schedule)
    builder.add_node("plan_reducer", plan_reducer)
    builder.add_node("project_supervisor_assemble", supervisor_assemble)
    builder.add_node("plan_policy_critic", critic)
    builder.add_node("contributor_review", contributor_review)
    builder.add_node("commit_plan", commit_plan)

    builder.add_edge(START, "normalize_assignment")
    builder.add_edge("normalize_assignment", "project_supervisor_prepare")
    builder.add_edge("project_supervisor_prepare", "decomposition_subagent")
    builder.add_edge("decomposition_subagent", "dependency_subagent")
    builder.add_edge("decomposition_subagent", "schedule_subagent")
    builder.add_edge(["dependency_subagent", "schedule_subagent"], "plan_reducer")
    builder.add_edge("plan_reducer", "project_supervisor_assemble")
    builder.add_edge("project_supervisor_assemble", "plan_policy_critic")
    builder.add_conditional_edges("plan_policy_critic", after_critic)
    builder.add_conditional_edges("contributor_review", after_contributor)
    builder.add_edge("commit_plan", END)
    return builder.compile(checkpointer=checkpointer)


class PlanningRuntime:
    def __init__(self, checkpoint_path: str | Path, model: PlanningModel):
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.checkpoint_path, check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = build_planning_graph(self.checkpointer, model)

    @staticmethod
    def _config(event_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": f"part2:{event_id}"}}

    @staticmethod
    def _result(raw: dict[str, Any], *, duplicate: bool = False) -> RunResult:
        interrupts = [item.value for item in raw.get("__interrupt__", ())]
        value = {key: item for key, item in raw.items() if key != "__interrupt__"}
        return RunResult(value=value, interrupts=interrupts, duplicate=duplicate)

    def start(self, event: EventEnvelope) -> RunResult:
        config = self._config(event.event_id)
        snapshot = self.graph.get_state(config)
        if event.event_id in snapshot.values.get("processed_event_ids", []):
            return RunResult(value=dict(snapshot.values), duplicate=True)
        raw = self.graph.invoke({"event": event.model_dump(mode="json")}, config=config)
        return self._result(raw)

    def resume(self, event_id: str, decision: ContributorDecision) -> RunResult:
        raw = self.graph.invoke(
            Command(resume=decision.model_dump(mode="json")),
            config=self._config(event_id),
        )
        return self._result(raw)

    def state(self, event_id: str) -> PlanningGraphState:
        snapshot = self.graph.get_state(self._config(event_id))
        return PlanningGraphState.model_validate(snapshot.values)

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "PlanningRuntime":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
