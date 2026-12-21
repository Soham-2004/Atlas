from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field

from agentic_project_manager.graph.events import EventEnvelope
from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.graph.reducers import (
    merge_stub_results,
    merge_traces,
    merge_unique_strings,
)
from agentic_project_manager.graph.router import route_event
from agentic_project_manager.graph.state import (
    GraphState,
    HumanDecision,
    PendingDecision,
    RunStatus,
    StubResult,
    StubStatus,
)
from agentic_project_manager.graph.tracing import make_trace
from agentic_project_manager.nodes.stubs import (
    MONITORING_STUBS,
    PLANNING_STUBS,
    monitoring_external_stub,
    monitoring_progress_stub,
    monitoring_resource_stub,
    monitoring_risk_stub,
    planning_decomposition_stub,
    planning_dependencies_stub,
    planning_schedule_stub,
)


class GraphChannels(TypedDict, total=False):
    event: dict[str, Any]
    event_id: str
    run_id: str
    proposal_id: str
    action_id: str
    plan_version_id: str
    route: str
    status: str
    stub_results: Annotated[list[dict[str, Any]], merge_stub_results]
    traces: Annotated[list[dict[str, Any]], merge_traces]
    errors: Annotated[list[str], merge_unique_strings]
    pending_decision: dict[str, Any] | None
    processed_event_ids: Annotated[list[str], merge_unique_strings]
    committed_plan: None


class RunResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    value: dict[str, Any]
    interrupts: list[Any] = Field(default_factory=list)
    duplicate: bool = False


def _normalize_event(state: GraphChannels) -> GraphChannels:
    event = EventEnvelope.model_validate(state["event"])
    route = route_event(event)
    base: GraphChannels = {
        "event": event.model_dump(mode="json"),
        "event_id": event.event_id,
        "run_id": stable_id("run", event.event_id),
        "proposal_id": stable_id("proposal", event.event_id),
        "action_id": stable_id("action", event.event_id),
        "plan_version_id": stable_id("planv", event.event_id, 1),
        "route": route,
        "status": RunStatus.RUNNING.value,
        "committed_plan": None,
    }
    base["traces"] = [make_trace(state=base, node="normalize_event", output=base)]
    return base


def _record_route(state: GraphChannels) -> GraphChannels:
    output = {"route": state["route"]}
    return {"traces": [make_trace(state=state, node="route_event", output=output)]}


def _record_dispatch(state: GraphChannels) -> GraphChannels:
    node = f"{state['route']}_dispatch"
    output = {"fan_out": list(PLANNING_STUBS if state["route"] == "planning" else MONITORING_STUBS)}
    return {"traces": [make_trace(state=state, node=node, output=output)]}


def _reduce_results(state: GraphChannels) -> GraphChannels:
    route = state["route"]
    expected = set(PLANNING_STUBS if route == "planning" else MONITORING_STUBS)
    results = [StubResult.model_validate(item) for item in state.get("stub_results", [])]
    actual = {item.node for item in results if item.branch == route}
    missing = sorted(expected - actual)
    failures = sorted(
        item.node
        for item in results
        if item.branch == route and item.required and item.status != StubStatus.OK
    )
    errors = [*(f"missing required result: {node}" for node in missing)]
    errors.extend(f"required stub failed: {node}" for node in failures)

    node = f"reduce_{route}"
    if errors:
        update: GraphChannels = {
            "status": RunStatus.INCOMPLETE.value,
            "errors": errors,
            "pending_decision": None,
        }
        update["traces"] = [
            make_trace(
                state=state,
                node=node,
                output=update,
                status="error",
                error="; ".join(errors),
            )
        ]
        return update

    role = "contributor" if route == "planning" else "manager"
    pending = PendingDecision(
        decision_id=stable_id("decision", state["run_id"], role),
        role=role,
        proposal_id=state["proposal_id"],
        prompt=f"{role.title()} approval required for synthetic proposal",
    ).model_dump(mode="json")
    update = {
        "status": RunStatus.AWAITING_HUMAN.value,
        "pending_decision": pending,
    }
    update["traces"] = [
        make_trace(state=state, node=node, output=update),
        make_trace(
            state={**state, **update},
            node="human_gate",
            output=pending,
            status="interrupted",
            phase="interrupt",
        ),
    ]
    return update


def _should_interrupt(state: GraphChannels) -> str:
    return "human_gate" if state["status"] == RunStatus.AWAITING_HUMAN.value else END


def _human_gate(state: GraphChannels) -> GraphChannels:
    decision_raw = interrupt(state["pending_decision"])
    decision = HumanDecision.model_validate(decision_raw)
    status = RunStatus.APPROVED if decision.action == "approve" else RunStatus.REJECTED
    output = {
        "status": status.value,
        "pending_decision": None,
        "processed_event_ids": [state["event_id"]],
    }
    output["traces"] = [
        make_trace(
            state=state,
            node="human_gate",
            output={"decision": decision.model_dump(mode="json"), **output},
            phase="resume",
        )
    ]
    return output


def build_graph(checkpointer: SqliteSaver):
    builder = StateGraph(GraphChannels)
    builder.add_node("normalize_event", _normalize_event)
    builder.add_node("route_event", _record_route)
    builder.add_node("planning_dispatch", _record_dispatch)
    builder.add_node("monitoring_dispatch", _record_dispatch)
    builder.add_node("planning_decomposition_stub", planning_decomposition_stub)
    builder.add_node("planning_dependencies_stub", planning_dependencies_stub)
    builder.add_node("planning_schedule_stub", planning_schedule_stub)
    builder.add_node("monitoring_progress_stub", monitoring_progress_stub)
    builder.add_node("monitoring_risk_stub", monitoring_risk_stub)
    builder.add_node("monitoring_resource_stub", monitoring_resource_stub)
    builder.add_node("monitoring_external_stub", monitoring_external_stub)
    builder.add_node("reduce_planning", _reduce_results)
    builder.add_node("reduce_monitoring", _reduce_results)
    builder.add_node("human_gate", _human_gate)

    builder.add_edge(START, "normalize_event")
    builder.add_edge("normalize_event", "route_event")
    builder.add_conditional_edges(
        "route_event",
        lambda state: state["route"],
        {"planning": "planning_dispatch", "monitoring": "monitoring_dispatch"},
    )
    builder.add_edge("planning_dispatch", "planning_decomposition_stub")
    builder.add_edge("planning_dispatch", "planning_dependencies_stub")
    builder.add_edge("planning_dispatch", "planning_schedule_stub")
    builder.add_edge(
        list(PLANNING_STUBS),
        "reduce_planning",
    )
    builder.add_edge("monitoring_dispatch", "monitoring_progress_stub")
    builder.add_edge("monitoring_dispatch", "monitoring_risk_stub")
    builder.add_edge("monitoring_dispatch", "monitoring_resource_stub")
    builder.add_edge("monitoring_dispatch", "monitoring_external_stub")
    builder.add_edge(
        list(MONITORING_STUBS),
        "reduce_monitoring",
    )
    builder.add_conditional_edges("reduce_planning", _should_interrupt)
    builder.add_conditional_edges("reduce_monitoring", _should_interrupt)
    builder.add_edge("human_gate", END)
    return builder.compile(checkpointer=checkpointer)


class GraphRuntime:
    def __init__(self, checkpoint_path: str | Path):
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.checkpoint_path, check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = build_graph(self.checkpointer)

    @staticmethod
    def _config(event_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": event_id}}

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

    def resume(self, event_id: str, decision: HumanDecision) -> RunResult:
        raw = self.graph.invoke(
            Command(resume=decision.model_dump(mode="json")),
            config=self._config(event_id),
        )
        return self._result(raw)

    def state(self, event_id: str) -> GraphState:
        snapshot = self.graph.get_state(self._config(event_id))
        return GraphState.model_validate(snapshot.values)

    def history(self, event_id: str) -> list[Any]:
        return list(self.graph.get_state_history(self._config(event_id)))

    def committed_values(self, event_id: str) -> dict[str, Any]:
        """Read the last checkpoint without applying uncommitted pending writes."""
        checkpoint = self.checkpointer.get_tuple(self._config(event_id))
        if checkpoint is None:
            return {}
        return dict(checkpoint.checkpoint.get("channel_values", {}))

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "GraphRuntime":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
