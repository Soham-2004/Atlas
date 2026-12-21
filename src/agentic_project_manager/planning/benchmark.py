from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from agentic_project_manager.planning.model import AnthropicPlanningModel, ScriptedPlanningModel
from agentic_project_manager.planning.schemas import CandidatePlan, ContributorDecision
from agentic_project_manager.runtime.planning_graph import PlanningRuntime

from .fixtures import HiddenProject, development_projects, event_for, scripts_for


class EpisodeScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    episode: str
    missed_critical_work: list[str]
    missed_critical_dependencies: list[str]
    risk_weighted_recall: float
    plan_node_precision: float
    correction_burden: int


def score_plan(project: HiddenProject, plan: CandidatePlan) -> EpisodeScore:
    proposed_work = {item.key for item in plan.work_items}
    proposed_dependencies = {item.key for item in plan.dependencies}
    expected_work = {item["key"] for item in project.work}
    expected_dependencies = {item["key"] for item in project.dependencies}
    missed_work = sorted(project.critical_work_keys - proposed_work)
    missed_dependencies = sorted(project.critical_dependency_keys - proposed_dependencies)
    critical_total = len(project.critical_work_keys) + len(project.critical_dependency_keys)
    critical_found = critical_total - len(missed_work) - len(missed_dependencies)
    proposed_total = len(proposed_work) + len(proposed_dependencies)
    supported = len(proposed_work & expected_work) + len(proposed_dependencies & expected_dependencies)
    additions = len(expected_work - proposed_work) + len(expected_dependencies - proposed_dependencies)
    deletions = len(proposed_work - expected_work) + len(proposed_dependencies - expected_dependencies)
    return EpisodeScore(
        episode=project.name,
        missed_critical_work=missed_work,
        missed_critical_dependencies=missed_dependencies,
        risk_weighted_recall=critical_found / critical_total if critical_total else 1.0,
        plan_node_precision=supported / proposed_total if proposed_total else 0.0,
        correction_burden=additions + deletions,
    )


def run_benchmark(*, live: bool = False) -> dict:
    scores = []
    calls = 0
    with tempfile.TemporaryDirectory(prefix="apm-part2-benchmark-") as directory:
        for project in development_projects():
            model = AnthropicPlanningModel() if live else ScriptedPlanningModel(scripts_for(project))
            event = event_for(project)
            with PlanningRuntime(Path(directory) / f"{project.name}.sqlite", model) as runtime:
                result = runtime.start(event)
                if not result.interrupts:
                    raise AssertionError(f"{project.name} did not reach contributor review")
                plan = CandidatePlan.model_validate(result.value["candidate_plan"])
                final = runtime.resume(
                    event.event_id,
                    ContributorDecision(action="approve", actor_id="synthetic-contributor"),
                )
                if final.value["status"] != "confirmed":
                    raise AssertionError(f"{project.name} did not commit after approval")
                scores.append(score_plan(project, plan))
                calls += sum(1 for trace in final.value["traces"] if trace.get("model"))

    failures = sum(
        bool(score.missed_critical_work or score.missed_critical_dependencies)
        for score in scores
    )
    return {
        "benchmark": "live-development" if live else "offline-contract",
        "episodes": len(scores),
        "critical_omission_rate": failures / len(scores),
        "risk_weighted_recall": sum(item.risk_weighted_recall for item in scores) / len(scores),
        "plan_node_precision": sum(item.plan_node_precision for item in scores) / len(scores),
        "mean_correction_burden": sum(item.correction_burden for item in scores) / len(scores),
        "model_calls": calls,
        "scores": [item.model_dump(mode="json") for item in scores],
        "quality_claim_allowed": live,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    result = run_benchmark(live=args.live)
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["critical_omission_rate"] > 0 or result["plan_node_precision"] < 0.8:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

