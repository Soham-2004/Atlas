from __future__ import annotations

from typing import Any, Literal

from agentic_project_manager.graph.state import StubResult, StubStatus
from agentic_project_manager.graph.tracing import make_trace


PLANNING_STUBS = (
    "planning_decomposition_stub",
    "planning_dependencies_stub",
    "planning_schedule_stub",
)

MONITORING_STUBS = (
    "monitoring_progress_stub",
    "monitoring_risk_stub",
    "monitoring_resource_stub",
    "monitoring_external_stub",
)


def _run_stub(
    state: dict[str, Any],
    *,
    node: str,
    branch: Literal["planning", "monitoring"],
) -> dict[str, Any]:
    fixture = state["event"]["payload"].get("fixture")

    if fixture == "malformed_output" and node == "planning_dependencies_stub":
        malformed = {
            "node": node,
            "branch": branch,
            "status": "not-a-status",
            "payload": {},
        }
        return {
            "stub_results": [malformed],
            "traces": [
                make_trace(
                    state=state,
                    node=node,
                    output=malformed,
                    status="error",
                    error="synthetic malformed output",
                )
            ],
        }

    if fixture == "required_timeout" and node == "monitoring_resource_stub":
        result = StubResult(
            node=node,
            branch=branch,
            status=StubStatus.TIMEOUT,
            error="synthetic required timeout",
        ).model_dump(mode="json")
        return {
            "stub_results": [result],
            "traces": [
                make_trace(
                    state=state,
                    node=node,
                    output=result,
                    status="timeout",
                    error="synthetic required timeout",
                )
            ],
        }

    result = StubResult(
        node=node,
        branch=branch,
        status=StubStatus.OK,
        payload={"synthetic_signal": f"{node}:{state['event_id']}"},
    ).model_dump(mode="json")
    return {
        "stub_results": [result],
        "traces": [make_trace(state=state, node=node, output=result)],
    }


def planning_decomposition_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=PLANNING_STUBS[0], branch="planning")


def planning_dependencies_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=PLANNING_STUBS[1], branch="planning")


def planning_schedule_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=PLANNING_STUBS[2], branch="planning")


def monitoring_progress_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=MONITORING_STUBS[0], branch="monitoring")


def monitoring_risk_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=MONITORING_STUBS[1], branch="monitoring")


def monitoring_resource_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=MONITORING_STUBS[2], branch="monitoring")


def monitoring_external_stub(state: dict[str, Any]) -> dict[str, Any]:
    return _run_stub(state, node=MONITORING_STUBS[3], branch="monitoring")

