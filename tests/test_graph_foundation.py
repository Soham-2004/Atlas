from pathlib import Path

import pytest

from agentic_project_manager.fixtures import minimum_fixtures
from agentic_project_manager.graph.state import HumanDecision
from agentic_project_manager.graph.tracing import TraceRecord
from agentic_project_manager.nodes.stubs import MONITORING_STUBS, PLANNING_STUBS
from agentic_project_manager.runtime.graph import GraphRuntime


def approve(runtime: GraphRuntime, event_id: str):
    return runtime.resume(
        event_id,
        HumanDecision(action="approve", actor_id="synthetic-human"),
    )


def test_planning_fan_out_joins_deterministically(tmp_path: Path) -> None:
    event = minimum_fixtures()["fan_out_join"]
    with GraphRuntime(tmp_path / "plan.sqlite") as runtime:
        first = runtime.start(event)
        assert first.interrupts
        state = runtime.state(event.event_id)
        assert state.route == "planning"
        assert [item.node for item in state.stub_results] == sorted(PLANNING_STUBS)
        assert state.committed_plan is None


def test_monitoring_route_has_only_monitoring_stubs(tmp_path: Path) -> None:
    event = minimum_fixtures()["progress_route"]
    with GraphRuntime(tmp_path / "monitor.sqlite") as runtime:
        runtime.start(event)
        state = runtime.state(event.event_id)
        assert state.route == "monitoring"
        assert [item.node for item in state.stub_results] == sorted(MONITORING_STUBS)


def test_malformed_output_fails_before_commit(tmp_path: Path) -> None:
    event = minimum_fixtures()["malformed_output"]
    with GraphRuntime(tmp_path / "malformed.sqlite") as runtime:
        with pytest.raises(Exception):
            runtime.start(event)
        committed = runtime.committed_values(event.event_id)
        assert committed.get("committed_plan") is None
        assert not committed.get("processed_event_ids", [])
        assert not committed.get("stub_results", [])


def test_required_timeout_blocks_completion_but_keeps_results(tmp_path: Path) -> None:
    event = minimum_fixtures()["required_timeout"]
    with GraphRuntime(tmp_path / "timeout.sqlite") as runtime:
        result = runtime.start(event)
        assert not result.interrupts
        state = runtime.state(event.event_id)
        assert state.status.value == "incomplete"
        assert len(state.stub_results) == len(MONITORING_STUBS)
        assert any("monitoring_resource_stub" in error for error in state.errors)


def test_interrupt_survives_process_restart(tmp_path: Path) -> None:
    event = minimum_fixtures()["restart_resume"]
    database = tmp_path / "restart.sqlite"
    runtime = GraphRuntime(database)
    first = runtime.start(event)
    run_id = first.value["run_id"]
    assert first.interrupts
    runtime.close()

    with GraphRuntime(database) as restarted:
        final = approve(restarted, event.event_id)
        assert final.value["run_id"] == run_id
        assert final.value["status"] == "approved"
        assert event.event_id in final.value["processed_event_ids"]
        assert len(restarted.history(event.event_id)) > 1


def test_duplicate_event_has_no_second_effect(tmp_path: Path) -> None:
    event = minimum_fixtures()["idempotent_replay"]
    with GraphRuntime(tmp_path / "replay.sqlite") as runtime:
        runtime.start(event)
        first = approve(runtime, event.event_id)
        trace_count = len(first.value["traces"])
        replay = runtime.start(event)
        assert replay.duplicate
        assert replay.value["run_id"] == first.value["run_id"]
        assert len(replay.value["traces"]) == trace_count


def test_trace_records_are_complete(tmp_path: Path) -> None:
    event = minimum_fixtures()["new_project_route"]
    with GraphRuntime(tmp_path / "trace.sqlite") as runtime:
        runtime.start(event)
        result = approve(runtime, event.event_id)
        records = [TraceRecord.model_validate(item) for item in result.value["traces"]]
        nodes = {record.node for record in records}
        assert {
            "normalize_event",
            "route_event",
            "planning_dispatch",
            "reduce_planning",
            "human_gate",
            *PLANNING_STUBS,
        } <= nodes
        assert all(record.input_ref and record.output_ref for record in records)
