from __future__ import annotations

import tempfile
from pathlib import Path

from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.replanning.schemas import ManagerDecision, PlanSnapshot
from agentic_project_manager.runtime.replanning_graph import ReplanningRuntime

from .fixtures import base_plan, event_for, scenarios, scripts_for_scenario


def main() -> None:
    current = base_plan()
    print(
        f"START: {current.plan_version_id} | target "
        f"{current.plan.target_completion}"
    )
    by_name = {scenario.name: scenario for scenario in scenarios()}
    ordered = [
        by_name["team_departure"],
        by_name["early_completion"],
        by_name["duration_overrun"],
        by_name["license_expiry"],
        by_name["scope_change"],
    ]
    with tempfile.TemporaryDirectory(prefix="apm-part3-demo-") as directory:
        for index, scenario in enumerate(ordered, start=1):
            event = event_for(scenario)
            model = ScriptedPlanningModel(scripts_for_scenario(scenario, current))
            database = Path(directory) / f"{index}-{scenario.name}.sqlite"
            with ReplanningRuntime(database, model) as runtime:
                proposal = runtime.start(event, current)
                impact = proposal.value["impact_report"]
                patch = proposal.value["candidate_patch"]
                print(
                    f"EVENT: {scenario.name} | affected "
                    f"{len(impact['directly_affected_work_item_keys']) + len(impact['downstream_work_item_keys'])} "
                    f"| target delta {impact['projected_completion_delta_days']:+d} days"
                )
                print(
                    f"PROPOSAL: {len(patch['operations'])} operations | manager approval required"
                )
                final = runtime.resume(
                    event.event_id,
                    ManagerDecision(action="approve", actor_id="synthetic-manager"),
                )
                current = PlanSnapshot.model_validate(final.value["committed_plan"])
                print(
                    f"APPROVED: {current.plan_version_id} | version {current.version} "
                    f"| target {current.plan.target_completion}"
                )


if __name__ == "__main__":
    main()
