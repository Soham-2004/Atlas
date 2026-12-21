from pathlib import Path

import pytest

from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.replanning.fixtures import (
    base_plan,
    event_for,
    scenarios,
    scripts_for_scenario,
)
from agentic_project_manager.replanning.schemas import (
    CandidatePatch,
    ManagerDecision,
    MonitorRole,
    PlanSnapshot,
)
from agentic_project_manager.runtime.replanning_graph import ReplanningRuntime


def scenario(name: str):
    return next(item for item in scenarios() if item.name == name)


def start_scenario(tmp_path: Path, name: str, *, scripts=None):
    current = base_plan()
    item = scenario(name)
    event = event_for(item)
    model = ScriptedPlanningModel(scripts or scripts_for_scenario(item, current))
    runtime = ReplanningRuntime(tmp_path / f"{name}.sqlite", model)
    return current, item, event, model, runtime


@pytest.mark.parametrize(
    "name",
    [
        "early_completion",
        "duration_overrun",
        "team_departure",
        "license_expiry",
        "scope_change",
    ],
)
def test_material_triggers_reach_manager_without_committing(tmp_path: Path, name: str) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, name)
    with runtime:
        result = runtime.start(event, current)
        assert result.interrupts
        assert result.value["status"] == "awaiting_manager"
        assert result.value["committed_plan"] is None
        assert len(result.value["monitor_results"]) == 4
        assert result.value["finding_ledger"]["findings"][0]["role"] == item.expected_monitor.value


def test_early_completion_shortens_plan_and_preserves_other_state(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "early_completion")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(
            event.event_id,
            ManagerDecision(action="approve", actor_id="synthetic-manager"),
        )
        version = PlanSnapshot.model_validate(result.value["committed_plan"])
        work = {entry.key: entry for entry in version.plan.work_items}
        assert version.plan.target_completion.isoformat() == "2026-09-15"
        assert work["implement_api"].state == "done"
        assert work["approve_interface"].state == "ready"


def test_overrun_moves_target_later(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "duration_overrun")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        version = PlanSnapshot.model_validate(result.value["committed_plan"])
        assert version.plan.target_completion.isoformat() == "2026-09-22"


def test_departure_proposes_inferred_replacement(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "team_departure")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        version = PlanSnapshot.model_validate(result.value["committed_plan"])
        work = {entry.key: entry for entry in version.plan.work_items}
        assert work["implement_api"].owner.value == "Replacement owner required"
        assert work["implement_api"].owner.status.value == "inferred"


def test_expiry_adds_renewal_work_and_dependency(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "license_expiry")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        version = PlanSnapshot.model_validate(result.value["committed_plan"])
        assert "renew_reporting_license" in {entry.key for entry in version.plan.work_items}
        assert "license_renewal_approval" in {entry.key for entry in version.plan.dependencies}


def test_scope_change_adds_work_after_manager_approval(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "scope_change")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        version = PlanSnapshot.model_validate(result.value["committed_plan"])
        assert "write_migration_guide" in {entry.key for entry in version.plan.work_items}


def test_manager_rejection_leaves_plan_unchanged(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "duration_overrun")
    with runtime:
        runtime.start(event, current)
        result = runtime.resume(event.event_id, ManagerDecision(action="reject", actor_id="manager"))
        assert result.value["status"] == "rejected"
        assert result.value["committed_plan"] is None
        assert result.value["current_plan"]["plan_version_id"] == current.plan_version_id


def test_manager_edit_returns_to_critic_before_commit(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("duration_overrun")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    scripts["replanning_critic"] = [scripts["replanning_critic"], scripts["replanning_critic"]]
    model = ScriptedPlanningModel(scripts)
    with ReplanningRuntime(tmp_path / "edit.sqlite", model) as runtime:
        first = runtime.start(event, current)
        edited = CandidatePatch.model_validate(first.value["candidate_patch"]).model_copy(
            update={"rationale": "Manager-edited rationale"}
        )
        second = runtime.resume(
            event.event_id,
            ManagerDecision(action="edit", actor_id="manager", edited_patch=edited),
        )
        assert second.interrupts
        assert second.value["committed_plan"] is None
        final = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        assert final.value["committed_plan"]["approved_patch"]["rationale"] == edited.rationale


def test_manager_interrupt_survives_restart(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    database = tmp_path / "restart.sqlite"
    runtime = ReplanningRuntime(database, ScriptedPlanningModel(scripts_for_scenario(item, current)))
    first = runtime.start(event, current)
    run_id = first.value["run_id"]
    runtime.close()
    with ReplanningRuntime(database, ScriptedPlanningModel({})) as restarted:
        final = restarted.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        assert final.value["run_id"] == run_id
        assert final.value["status"] == "confirmed"


def test_duplicate_event_does_not_create_second_version(tmp_path: Path) -> None:
    current, item, event, model, runtime = start_scenario(tmp_path, "early_completion")
    with runtime:
        runtime.start(event, current)
        first = runtime.resume(event.event_id, ManagerDecision(action="approve", actor_id="manager"))
        replay = runtime.start(event, current)
        assert replay.duplicate
        assert replay.value["committed_plan"]["plan_version_id"] == first.value["committed_plan"]["plan_version_id"]


def test_required_monitor_failure_is_visible_and_blocks_proposal(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    del scripts["resource_constraint"]
    with ReplanningRuntime(tmp_path / "failure.sqlite", ScriptedPlanningModel(scripts)) as runtime:
        result = runtime.start(event, current)
        assert not result.interrupts
        assert result.value["status"] == "incomplete"
        assert any("resource_constraint" in error for error in result.value["errors"])
        assert result.value["committed_plan"] is None


def test_malformed_monitor_output_is_visible_and_blocks_proposal(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    scripts["progress_variance"]["findings"][0]["confidence"] = 2
    with ReplanningRuntime(
        tmp_path / "malformed.sqlite", ScriptedPlanningModel(scripts)
    ) as runtime:
        result = runtime.start(event, current)
        assert result.value["status"] == "incomplete"
        assert any("progress_variance" in error for error in result.value["errors"])
        assert result.value.get("candidate_patch") is None


def test_critic_repairs_twice_then_escalates_incomplete(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("duration_overrun")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    patch = scripts["replanning_supervisor"]
    scripts["replanning_supervisor"] = [patch, patch, patch]
    blocking = {
        "ready": False,
        "issues": [{"code": "impact_gap", "severity": "blocking", "message": "Patch remains incomplete", "affected_keys": ["deploy_api"]}],
        "repair_instructions": ["Cover the full impact"],
    }
    scripts["replanning_critic"] = [blocking, blocking, blocking]
    model = ScriptedPlanningModel(scripts)
    with ReplanningRuntime(tmp_path / "critic.sqlite", model) as runtime:
        result = runtime.start(event, current)
        assert result.interrupts
        assert result.value["critique_cycles"] == 3
        assert result.value["candidate_patch"]["incomplete"] is True
        assert model.calls.count("replanning_supervisor") == 3
        assert model.calls.count("replanning_critic") == 3


def test_irrelevant_event_creates_no_proposal(tmp_path: Path) -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = {role.value: {"findings": []} for role in MonitorRole}
    with ReplanningRuntime(tmp_path / "no-change.sqlite", ScriptedPlanningModel(scripts)) as runtime:
        result = runtime.start(event, current)
        assert result.value["status"] == "no_change"
        assert not result.interrupts
        assert result.value["committed_plan"] is None
