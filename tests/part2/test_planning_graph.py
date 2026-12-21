from pathlib import Path

from agentic_project_manager.planning.fixtures import development_projects, event_for, scripts_for
from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.planning.schemas import CandidatePlan, ContributorDecision
from agentic_project_manager.runtime.planning_graph import PlanningRuntime


def setup_runtime(tmp_path: Path, *, scripts=None):
    project = development_projects()[0]
    scripts = scripts or scripts_for(project)
    model = ScriptedPlanningModel(scripts)
    runtime = PlanningRuntime(tmp_path / "planning.sqlite", model)
    return project, event_for(project), model, runtime


def test_assignment_reaches_contributor_with_parallel_agent_results(tmp_path: Path) -> None:
    project, event, model, runtime = setup_runtime(tmp_path)
    with runtime:
        result = runtime.start(event)
        assert result.interrupts
        assert result.value["status"] == "awaiting_contributor"
        assert {item["role"] for item in result.value["specialist_results"]} == {
            "decomposition",
            "dependency",
            "schedule",
        }
        assert set(model.calls) == {
            "supervisor_prepare",
            "decomposition",
            "dependency",
            "schedule",
            "supervisor_assemble",
            "critic",
        }
        assert result.value["committed_plan"] is None


def test_only_approved_plan_is_committed(tmp_path: Path) -> None:
    project, event, model, runtime = setup_runtime(tmp_path)
    with runtime:
        runtime.start(event)
        result = runtime.resume(
            event.event_id,
            ContributorDecision(action="approve", actor_id="synthetic-contributor"),
        )
        assert result.value["status"] == "confirmed"
        assert result.value["committed_plan"]["version"] == 1
        assert result.value["committed_plan"]["committed_by"] == "synthetic-contributor"


def test_rejection_preserves_empty_committed_state(tmp_path: Path) -> None:
    project, event, model, runtime = setup_runtime(tmp_path)
    with runtime:
        runtime.start(event)
        result = runtime.resume(
            event.event_id,
            ContributorDecision(action="reject", actor_id="synthetic-contributor"),
        )
        assert result.value["status"] == "rejected"
        assert result.value["committed_plan"] is None


def test_contributor_can_edit_then_approve(tmp_path: Path) -> None:
    project = development_projects()[0]
    scripts = scripts_for(project)
    scripts["critic"] = [scripts["critic"], scripts["critic"]]
    event = event_for(project)
    model = ScriptedPlanningModel(scripts)
    with PlanningRuntime(tmp_path / "edit.sqlite", model) as runtime:
        first = runtime.start(event)
        edited = CandidatePlan.model_validate(first.value["candidate_plan"]).model_copy(
            update={"objective": "Contributor-corrected synthetic objective"}
        )
        second = runtime.resume(
            event.event_id,
            ContributorDecision(
                action="edit",
                actor_id="synthetic-contributor",
                edited_plan=edited,
            ),
        )
        assert second.interrupts
        assert second.value["review_round"] == 1
        assert (
            second.value["pending_decision"]["decision_id"]
            != first.value["pending_decision"]["decision_id"]
        )
        critic_traces = [
            trace
            for trace in second.value["traces"]
            if trace["node"] == "plan_policy_critic"
        ]
        assert len(critic_traces) == 2
        final = runtime.resume(
            event.event_id,
            ContributorDecision(action="approve", actor_id="synthetic-contributor"),
        )
        assert final.value["committed_plan"]["plan"]["objective"] == edited.objective


def test_critic_gets_two_repairs_then_escalates_incomplete(tmp_path: Path) -> None:
    project = development_projects()[0]
    scripts = scripts_for(project)
    scripts["supervisor_assemble"] = [
        scripts["supervisor_assemble"],
        scripts["supervisor_assemble"],
        scripts["supervisor_assemble"],
    ]
    blocking = {
        "ready": False,
        "issues": [
            {
                "code": "missing_owner",
                "severity": "blocking",
                "message": "A critical owner remains unknown",
                "affected_keys": ["deploy_api"],
            }
        ],
        "repair_instructions": ["Keep the owner unknown and mark the plan incomplete"],
    }
    scripts["critic"] = [blocking, blocking, blocking]
    event = event_for(project)
    model = ScriptedPlanningModel(scripts)
    with PlanningRuntime(tmp_path / "repair.sqlite", model) as runtime:
        result = runtime.start(event)
        assert result.interrupts
        assert result.value["critique_cycles"] == 3
        assert result.value["candidate_plan"]["incomplete"] is True
        assert model.calls.count("supervisor_assemble") == 3
        assert model.calls.count("critic") == 3


def test_contributor_interrupt_survives_restart(tmp_path: Path) -> None:
    project = development_projects()[0]
    event = event_for(project)
    database = tmp_path / "restart.sqlite"
    runtime = PlanningRuntime(database, ScriptedPlanningModel(scripts_for(project)))
    first = runtime.start(event)
    run_id = first.value["run_id"]
    runtime.close()

    with PlanningRuntime(database, ScriptedPlanningModel({})) as restarted:
        final = restarted.resume(
            event.event_id,
            ContributorDecision(action="approve", actor_id="synthetic-contributor"),
        )
        assert final.value["run_id"] == run_id
        assert final.value["status"] == "confirmed"


def test_replay_does_not_commit_twice(tmp_path: Path) -> None:
    project, event, model, runtime = setup_runtime(tmp_path)
    with runtime:
        runtime.start(event)
        first = runtime.resume(
            event.event_id,
            ContributorDecision(action="approve", actor_id="synthetic-contributor"),
        )
        replay = runtime.start(event)
        assert replay.duplicate
        assert replay.value["committed_plan"]["plan_version_id"] == first.value["committed_plan"]["plan_version_id"]
