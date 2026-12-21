from __future__ import annotations

import tempfile
from pathlib import Path

from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.planning.schemas import CandidatePlan, ContributorDecision
from agentic_project_manager.runtime.planning_graph import PlanningRuntime

from .fixtures import development_projects, event_for, scripts_for


def main() -> None:
    project = development_projects()[0]
    event = event_for(project)
    model = ScriptedPlanningModel(scripts_for(project))
    with tempfile.TemporaryDirectory(prefix="apm-part2-demo-") as directory:
        with PlanningRuntime(Path(directory) / "demo.sqlite", model) as runtime:
            result = runtime.start(event)
            plan = CandidatePlan.model_validate(result.value["candidate_plan"])
            print(f"PROPOSED: {plan.objective}")
            print(f"Target: {plan.target_completion}")
            print("Work graph:")
            for item in plan.work_items:
                prerequisites = ", ".join(item.prerequisites) or "none"
                print(f"  [{item.key}] {item.title} | prerequisites: {prerequisites}")
            print("Dependencies:")
            for item in plan.dependencies:
                print(f"  [{item.key}] {item.description} -> {item.blocked_work_item_key}")
            print("Contributor decision: synthetic approval")
            final = runtime.resume(
                event.event_id,
                ContributorDecision(action="approve", actor_id="synthetic-contributor"),
            )
            print(f"COMMITTED: {final.value['committed_plan']['plan_version_id']}")


if __name__ == "__main__":
    main()
