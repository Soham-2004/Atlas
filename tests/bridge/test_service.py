import json
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from agentic_project_manager.bridge.server import create_server
from agentic_project_manager.bridge.service import BridgeError, PlanningBridge


def test_start_runs_canonical_graph_and_reaches_human_interrupt(tmp_path: Path) -> None:
    bridge = PlanningBridge(tmp_path / "bridge.sqlite")

    run = bridge.start("software_release")

    assert run["status"] == "awaiting_contributor"
    assert run["execution"] == {
        "runtime": "canonical-python-langgraph",
        "model_mode": "scripted-contract-v1",
        "checkpoint": "sqlite",
        "human_interrupt": True,
        "live_model": False,
    }
    assert run["committed_plan"] is None
    assert {trace["node"] for trace in run["traces"]} >= {
        "project_supervisor_prepare",
        "decomposition_subagent",
        "dependency_subagent",
        "schedule_subagent",
        "plan_reducer",
        "plan_policy_critic",
        "contributor_review",
    }
    parallel = [trace for trace in run["traces"] if trace["parallel_group"]]
    assert {trace["node"] for trace in parallel} == {
        "dependency_subagent",
        "schedule_subagent",
    }


def test_approval_resumes_same_checkpoint_after_bridge_restart(tmp_path: Path) -> None:
    database = tmp_path / "restart.sqlite"
    first = PlanningBridge(database)
    proposed = first.start("research_delivery")

    restarted = PlanningBridge(database)
    approved = restarted.decide(
        proposed["event_id"],
        {"action": "approve", "actor_id": "synthetic-manager"},
    )

    assert approved["run_id"] == proposed["run_id"]
    assert approved["status"] == "confirmed"
    assert approved["committed_plan"]["committed_by"] == "synthetic-manager"
    assert approved["traces"][-1]["node"] == "plan_service_commit"
    assert PlanningBridge(database).latest()["event_id"] == proposed["event_id"]


def test_manager_edit_returns_to_critic_before_approval(tmp_path: Path) -> None:
    bridge = PlanningBridge(tmp_path / "edit.sqlite")
    proposed = bridge.start("event_launch")

    edited = bridge.decide(
        proposed["event_id"],
        {
            "action": "edit",
            "actor_id": "synthetic-manager",
            "target_completion": "2026-09-15",
        },
    )

    assert edited["status"] == "awaiting_contributor"
    assert edited["candidate_plan"]["target_completion"] == "2026-09-15"
    assert edited["committed_plan"] is None

    approved = bridge.decide(
        proposed["event_id"],
        {"action": "approve", "actor_id": "synthetic-manager"},
    )
    assert approved["committed_plan"]["plan"]["target_completion"] == "2026-09-15"


def test_reject_and_invalid_second_decision_are_safe(tmp_path: Path) -> None:
    bridge = PlanningBridge(tmp_path / "reject.sqlite")
    proposed = bridge.start("software_release")
    rejected = bridge.decide(
        proposed["event_id"],
        {"action": "reject", "actor_id": "synthetic-manager"},
    )
    assert rejected["status"] == "rejected"
    assert rejected["committed_plan"] is None
    with pytest.raises(BridgeError, match="not waiting"):
        bridge.decide(
            proposed["event_id"],
            {"action": "approve", "actor_id": "synthetic-manager"},
        )


def test_http_bridge_exposes_snapshot_start_and_decision(tmp_path: Path) -> None:
    bridge = PlanningBridge(tmp_path / "http.sqlite")
    try:
        server = create_server(bridge, port=0)
    except PermissionError:
        pytest.skip("The test sandbox does not permit a loopback listener.")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(f"{base}/snapshot") as response:
            snapshot = json.load(response)
        assert snapshot["connected"] is True
        assert len(snapshot["templates"]) == 3
        assert snapshot["run"] is None

        request = Request(
            f"{base}/runs",
            data=json.dumps({"template": "software_release"}).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urlopen(request) as response:
            run = json.load(response)["run"]
        assert run["status"] == "awaiting_contributor"

        decision = Request(
            f"{base}/runs/{run['event_id']}/decision",
            data=json.dumps({"action": "approve", "actor_id": "synthetic-manager"}).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urlopen(decision) as response:
            final = json.load(response)["run"]
        assert final["status"] == "confirmed"

        with pytest.raises(HTTPError) as unknown:
            urlopen(f"{base}/runs/not-real")
        assert unknown.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
