from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agentic_project_manager.graph.events import EventEnvelope
from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.graph.reducers import merge_traces, merge_unique_strings
from agentic_project_manager.graph.tracing import make_trace
from agentic_project_manager.planning.model import ModelCall, PlanningModel
from agentic_project_manager.planning.schemas import Critique
from agentic_project_manager.replanning.impact import calculate_impact
from agentic_project_manager.replanning.patches import apply_patch, validate_patch
from agentic_project_manager.replanning.prompts import ROLE_PROMPTS
from agentic_project_manager.replanning.reducer import (
    build_finding_ledger,
    merge_monitor_results,
)
from agentic_project_manager.replanning.schemas import (
    CandidatePatch,
    FindingLedger,
    ImpactReport,
    ManagerDecision,
    MonitorOutput,
    MonitorResult,
    MonitorRole,
    PlanSnapshot,
    ProjectChange,
    ReplanPlanVersion,
    ReplanningGraphState,
)
from agentic_project_manager.runtime.graph import RunResult


class ReplanningChannels(TypedDict, total=False):
    event: dict[str, Any]
    change: dict[str, Any]
    current_plan: dict[str, Any]
    event_id: str
    run_id: str
    proposal_id: str
    route: str
    status: str
    monitor_results: Annotated[list[dict[str, Any]], merge_monitor_results]
    finding_ledger: dict[str, Any] | None
    impact_report: dict[str, Any] | None
    candidate_patch: dict[str, Any] | None
    critique: dict[str, Any] | None
    critique_cycles: int
    pending_decision: dict[str, Any] | None
    human_decision: dict[str, Any] | None
    committed_plan: dict[str, Any] | None
    processed_event_ids: Annotated[list[str], merge_unique_strings]
    traces: Annotated[list[dict[str, Any]], merge_traces]
    errors: Annotated[list[str], merge_unique_strings]


def _model_trace(
    state: ReplanningChannels,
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


def build_replanning_graph(checkpointer: SqliteSaver, model: PlanningModel):
    def normalize(state: ReplanningChannels) -> ReplanningChannels:
        event = EventEnvelope.model_validate(state["event"])
        change = ProjectChange.model_validate(event.payload.get("change"))
        current = PlanSnapshot.model_validate(state["current_plan"])
        if current.plan.project_id != event.project_id:
            raise ValueError("event project does not match the current plan")
        base: ReplanningChannels = {
            "event": event.model_dump(mode="json"),
            "change": change.model_dump(mode="json"),
            "current_plan": current.model_dump(mode="json"),
            "event_id": event.event_id,
            "run_id": stable_id("run", event.event_id, "part3"),
            "proposal_id": stable_id(
                "proposal", current.plan_version_id, event.event_id
            ),
            "route": "monitoring",
            "status": "monitoring",
            "critique_cycles": 0,
            "committed_plan": None,
        }
        base["traces"] = [
            make_trace(state=base, node="normalize_project_event", output=base)
        ]
        return base

    def run_monitor(
        state: ReplanningChannels,
        *,
        role: MonitorRole,
    ) -> ReplanningChannels:
        try:
            call = model.generate(
                role=role.value,
                system_prompt=ROLE_PROMPTS[role.value],
                payload={
                    "event": state["change"],
                    "current_plan": state["current_plan"],
                },
                output_type=MonitorOutput,
            )
            result = MonitorResult(
                role=role,
                payload=MonitorOutput.model_validate(call.value),
            )
            trace = _model_trace(
                state, node=f"{role.value}_subagent", call=call
            )
        except Exception as error:
            result = MonitorResult(
                role=role,
                status="error",
                error=f"{type(error).__name__}: {error}",
            )
            trace = make_trace(
                state=state,
                node=f"{role.value}_subagent",
                output=result.model_dump(mode="json"),
                status="error",
                error=result.error,
            )
        return {
            "monitor_results": [result.model_dump(mode="json")],
            "traces": [trace],
        }

    def progress_monitor(state: ReplanningChannels) -> ReplanningChannels:
        return run_monitor(state, role=MonitorRole.PROGRESS)

    def communication_monitor(state: ReplanningChannels) -> ReplanningChannels:
        return run_monitor(state, role=MonitorRole.COMMUNICATION)

    def resource_monitor(state: ReplanningChannels) -> ReplanningChannels:
        return run_monitor(state, role=MonitorRole.RESOURCE)

    def scope_monitor(state: ReplanningChannels) -> ReplanningChannels:
        return run_monitor(state, role=MonitorRole.SCOPE)

    def finding_ledger(state: ReplanningChannels) -> ReplanningChannels:
        results = [
            MonitorResult.model_validate(item) for item in state["monitor_results"]
        ]
        ledger = build_finding_ledger(
            event_id=state["event_id"],
            change=ProjectChange.model_validate(state["change"]),
            current_plan=PlanSnapshot.model_validate(state["current_plan"]),
            monitor_results=state["monitor_results"],
        )
        update: ReplanningChannels = {
            "finding_ledger": ledger.model_dump(mode="json")
        }
        failed = [result for result in results if result.status == "error"]
        if failed:
            update["status"] = "incomplete"
            update["errors"] = [
                f"required monitor failed: {result.role.value}: {result.error}"
                for result in failed
            ]
        update["traces"] = [
            make_trace(state=state, node="finding_ledger", output=update)
        ]
        return update

    def after_ledger(state: ReplanningChannels) -> str:
        return END if state.get("status") == "incomplete" else "impact_engine"

    def impact_engine(state: ReplanningChannels) -> ReplanningChannels:
        ledger = FindingLedger.model_validate(state["finding_ledger"])
        if not ledger.findings:
            update: ReplanningChannels = {
                "status": "no_change",
                "processed_event_ids": [state["event_id"]],
            }
            update["traces"] = [
                make_trace(state=state, node="impact_engine", output=update)
            ]
            return update
        event = EventEnvelope.model_validate(state["event"])
        impact = calculate_impact(
            change=ProjectChange.model_validate(state["change"]),
            current_plan=PlanSnapshot.model_validate(state["current_plan"]),
            ledger=ledger,
            event_date=event.occurred_at.date(),
        )
        update = {
            "impact_report": impact.model_dump(mode="json"),
            "status": "replanning",
        }
        update["traces"] = [
            make_trace(state=state, node="impact_engine", output=update)
        ]
        return update

    def after_impact(state: ReplanningChannels) -> str:
        return END if state["status"] == "no_change" else "replanning_supervisor"

    def supervisor(state: ReplanningChannels) -> ReplanningChannels:
        cycle = state.get("critique_cycles", 0)
        call = model.generate(
            role="replanning_supervisor",
            system_prompt=ROLE_PROMPTS["replanning_supervisor"],
            payload={
                "event": state["change"],
                "current_plan": state["current_plan"],
                "finding_ledger": state["finding_ledger"],
                "impact_report": state["impact_report"],
                "previous_patch": state.get("candidate_patch"),
                "critic_feedback": state.get("critique"),
            },
            output_type=CandidatePatch,
        )
        patch = validate_patch(
            patch=CandidatePatch.model_validate(call.value),
            proposal_id=state["proposal_id"],
            change=ProjectChange.model_validate(state["change"]),
            current_plan=PlanSnapshot.model_validate(state["current_plan"]),
            impact=ImpactReport.model_validate(state["impact_report"]),
        )
        return {
            "candidate_patch": patch.model_dump(mode="json"),
            "status": "critic_review",
            "traces": [
                _model_trace(
                    state,
                    node="replanning_supervisor",
                    call=call,
                    cycle=cycle,
                )
            ],
        }

    def critic(state: ReplanningChannels) -> ReplanningChannels:
        cycle = state.get("critique_cycles", 0) + 1
        call = model.generate(
            role="replanning_critic",
            system_prompt=ROLE_PROMPTS["replanning_critic"],
            payload={
                "event": state["change"],
                "current_plan": state["current_plan"],
                "impact_report": state["impact_report"],
                "candidate_patch": state["candidate_patch"],
                "authority": {
                    "manager_approval_required": True,
                    "agents_may_commit": False,
                    "completed_work_preserved": True,
                },
            },
            output_type=Critique,
        )
        critique = Critique.model_validate(call.value)
        update: ReplanningChannels = {
            "critique": critique.model_dump(mode="json"),
            "critique_cycles": cycle,
            "traces": [
                _model_trace(
                    state,
                    node="replanning_critic",
                    call=call,
                    cycle=cycle,
                )
            ],
        }
        if critique.ready or cycle >= 3:
            patch = CandidatePatch.model_validate(state["candidate_patch"])
            if not critique.ready:
                patch = patch.model_copy(update={"incomplete": True})
                update["candidate_patch"] = patch.model_dump(mode="json")
                update["errors"] = [issue.message for issue in critique.issues]
            pending = {
                "decision_id": stable_id("decision", state["run_id"], cycle),
                "role": "manager",
                "proposal_id": state["proposal_id"],
                "prompt": "Approve, edit or reject the supervised plan revision",
                "candidate_patch": patch.model_dump(mode="json"),
                "impact_report": state["impact_report"],
                "critic": critique.model_dump(mode="json"),
            }
            update["pending_decision"] = pending
            update["status"] = "awaiting_manager"
            update["traces"].append(
                make_trace(
                    state={**state, **update},
                    node="manager_review",
                    output=pending,
                    status="interrupted",
                    phase=f"interrupt-{cycle}",
                    cycle=cycle,
                )
            )
        return update

    def after_critic(state: ReplanningChannels) -> str:
        critique = Critique.model_validate(state["critique"])
        if critique.ready or state["critique_cycles"] >= 3:
            return "manager_review"
        return "replanning_supervisor"

    def manager_review(state: ReplanningChannels) -> ReplanningChannels:
        raw = interrupt(state["pending_decision"])
        decision = ManagerDecision.model_validate(raw)
        update: ReplanningChannels = {
            "human_decision": decision.model_dump(mode="json"),
            "pending_decision": None,
        }
        if decision.action == "approve":
            update["status"] = "approval_recorded"
        elif decision.action == "reject":
            update["status"] = "rejected"
            update["processed_event_ids"] = [state["event_id"]]
        else:
            edited = decision.edited_patch
            assert edited is not None
            validate_patch(
                patch=edited,
                proposal_id=state["proposal_id"],
                change=ProjectChange.model_validate(state["change"]),
                current_plan=PlanSnapshot.model_validate(state["current_plan"]),
                impact=ImpactReport.model_validate(state["impact_report"]),
            )
            update["candidate_patch"] = edited.model_dump(mode="json")
            update["critique_cycles"] = 0
            update["status"] = "critic_review"
        update["traces"] = [
            make_trace(
                state=state,
                node="manager_review",
                output=update,
                phase=f"resume-{decision.action}",
            )
        ]
        return update

    def after_manager(state: ReplanningChannels) -> str:
        decision = ManagerDecision.model_validate(state["human_decision"])
        if decision.action == "approve":
            return "plan_service_apply_patch"
        if decision.action == "edit":
            return "replanning_critic"
        return END

    def apply_approved_patch(state: ReplanningChannels) -> ReplanningChannels:
        decision = ManagerDecision.model_validate(state["human_decision"])
        if decision.action != "approve":
            raise ValueError("plan service requires manager approval")
        current = PlanSnapshot.model_validate(state["current_plan"])
        patch = CandidatePatch.model_validate(state["candidate_patch"])
        impact = ImpactReport.model_validate(state["impact_report"])
        revised_plan = apply_patch(
            current_plan=current,
            patch=patch,
            impact=impact,
        )
        version = ReplanPlanVersion(
            plan_version_id=stable_id(
                "planv", current.plan_version_id, state["event_id"]
            ),
            version=current.version + 1,
            previous_plan_version_id=current.plan_version_id,
            source_event_id=state["event_id"],
            committed_at=datetime.now(timezone.utc),
            committed_by=decision.actor_id,
            plan=revised_plan,
            finding_ledger=FindingLedger.model_validate(state["finding_ledger"]),
            impact_report=impact,
            approved_patch=patch,
            manager_decision=decision,
        )
        update: ReplanningChannels = {
            "committed_plan": version.model_dump(mode="json"),
            "status": "confirmed",
            "processed_event_ids": [state["event_id"]],
        }
        update["traces"] = [
            make_trace(state=state, node="plan_service_apply_patch", output=update)
        ]
        return update

    builder = StateGraph(ReplanningChannels)
    builder.add_node("normalize_project_event", normalize)
    builder.add_node("progress_variance_subagent", progress_monitor)
    builder.add_node("dependency_communication_subagent", communication_monitor)
    builder.add_node("resource_constraint_subagent", resource_monitor)
    builder.add_node("scope_change_subagent", scope_monitor)
    builder.add_node("finding_ledger", finding_ledger)
    builder.add_node("impact_engine", impact_engine)
    builder.add_node("replanning_supervisor", supervisor)
    builder.add_node("replanning_critic", critic)
    builder.add_node("manager_review", manager_review)
    builder.add_node("plan_service_apply_patch", apply_approved_patch)

    builder.add_edge(START, "normalize_project_event")
    builder.add_edge("normalize_project_event", "progress_variance_subagent")
    builder.add_edge("normalize_project_event", "dependency_communication_subagent")
    builder.add_edge("normalize_project_event", "resource_constraint_subagent")
    builder.add_edge("normalize_project_event", "scope_change_subagent")
    builder.add_edge(
        [
            "progress_variance_subagent",
            "dependency_communication_subagent",
            "resource_constraint_subagent",
            "scope_change_subagent",
        ],
        "finding_ledger",
    )
    builder.add_conditional_edges("finding_ledger", after_ledger)
    builder.add_conditional_edges("impact_engine", after_impact)
    builder.add_edge("replanning_supervisor", "replanning_critic")
    builder.add_conditional_edges("replanning_critic", after_critic)
    builder.add_conditional_edges("manager_review", after_manager)
    builder.add_edge("plan_service_apply_patch", END)
    return builder.compile(checkpointer=checkpointer)


class ReplanningRuntime:
    def __init__(self, checkpoint_path: str | Path, model: PlanningModel):
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.checkpoint_path, check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = build_replanning_graph(self.checkpointer, model)

    @staticmethod
    def _config(event_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": f"part3:{event_id}"}}

    @staticmethod
    def _result(raw: dict[str, Any], *, duplicate: bool = False) -> RunResult:
        interrupts = [item.value for item in raw.get("__interrupt__", ())]
        value = {key: item for key, item in raw.items() if key != "__interrupt__"}
        return RunResult(value=value, interrupts=interrupts, duplicate=duplicate)

    def start(self, event: EventEnvelope, current_plan: PlanSnapshot) -> RunResult:
        config = self._config(event.event_id)
        snapshot = self.graph.get_state(config)
        if event.event_id in snapshot.values.get("processed_event_ids", []):
            return RunResult(value=dict(snapshot.values), duplicate=True)
        raw = self.graph.invoke(
            {
                "event": event.model_dump(mode="json"),
                "current_plan": current_plan.model_dump(mode="json"),
            },
            config=config,
        )
        return self._result(raw)

    def resume(self, event_id: str, decision: ManagerDecision) -> RunResult:
        raw = self.graph.invoke(
            Command(resume=decision.model_dump(mode="json")),
            config=self._config(event_id),
        )
        return self._result(raw)

    def state(self, event_id: str) -> ReplanningGraphState:
        snapshot = self.graph.get_state(self._config(event_id))
        return ReplanningGraphState.model_validate(snapshot.values)

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "ReplanningRuntime":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
