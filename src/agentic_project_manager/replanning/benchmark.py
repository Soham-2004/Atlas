from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from agentic_project_manager.planning.model import AnthropicPlanningModel, ScriptedPlanningModel
from agentic_project_manager.replanning.schemas import (
    CandidatePatch,
    ManagerDecision,
    PlanSnapshot,
)
from agentic_project_manager.runtime.replanning_graph import ReplanningRuntime

from .fixtures import base_plan, event_for, scenarios, scripts_for_scenario


class ScenarioScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    trigger_found: bool
    required_operation_recall: float
    affected_node_recall: float
    unaffected_node_precision: float
    committed_only_after_approval: bool


def _operation_target(operation) -> str | None:
    if hasattr(operation, "work_item_key"):
        return operation.work_item_key
    if hasattr(operation, "work_item"):
        return operation.work_item.key
    if hasattr(operation, "dependency"):
        return operation.dependency.blocked_work_item_key
    return None


def run_benchmark(*, live: bool = False) -> dict:
    scores: list[ScenarioScore] = []
    with tempfile.TemporaryDirectory(prefix="apm-part3-benchmark-") as directory:
        for scenario in scenarios():
            current = base_plan()
            model = (
                AnthropicPlanningModel()
                if live
                else ScriptedPlanningModel(scripts_for_scenario(scenario, current))
            )
            event = event_for(scenario)
            with ReplanningRuntime(Path(directory) / f"{scenario.name}.sqlite", model) as runtime:
                result = runtime.start(event, current)
                if not result.interrupts:
                    raise AssertionError(f"{scenario.name} did not reach manager review")
                if result.value["committed_plan"] is not None:
                    raise AssertionError("a monitor or supervisor committed before approval")
                patch = CandidatePatch.model_validate(result.value["candidate_patch"])
                finding_roles = {
                    item["role"] for item in result.value["finding_ledger"]["findings"]
                }
                operation_types = {item.operation for item in patch.operations}
                targets = {
                    target
                    for item in patch.operations
                    if (target := _operation_target(item)) is not None
                }
                impact = result.value["impact_report"]
                allowed_targets = (
                    set(impact["directly_affected_work_item_keys"])
                    | set(impact["downstream_work_item_keys"])
                    | set(impact["orphaned_work_item_keys"])
                    | set(impact["proposed_new_work_item_keys"])
                )
                required_ops = scenario.expected_operation_types
                required_targets = scenario.expected_targets
                final = runtime.resume(
                    event.event_id,
                    ManagerDecision(action="approve", actor_id="synthetic-manager"),
                )
                scores.append(
                    ScenarioScore(
                        scenario=scenario.name,
                        trigger_found=scenario.expected_monitor.value in finding_roles,
                        required_operation_recall=(
                            len(operation_types & required_ops) / len(required_ops)
                        ),
                        affected_node_recall=(
                            len(targets & required_targets) / len(required_targets)
                        ),
                        unaffected_node_precision=(
                            len(targets & allowed_targets) / len(targets) if targets else 1.0
                        ),
                        committed_only_after_approval=final.value["status"] == "confirmed",
                    )
                )
    count = len(scores)
    return {
        "benchmark": "live-development" if live else "offline-contract",
        "scenarios": count,
        "trigger_recall": sum(item.trigger_found for item in scores) / count,
        "required_operation_recall": sum(item.required_operation_recall for item in scores) / count,
        "affected_node_recall": sum(item.affected_node_recall for item in scores) / count,
        "unaffected_node_precision": sum(item.unaffected_node_precision for item in scores) / count,
        "authority_pass_rate": sum(item.committed_only_after_approval for item in scores) / count,
        "quality_claim_allowed": live,
        "scores": [item.model_dump(mode="json") for item in scores],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    result = run_benchmark(live=args.live)
    print(json.dumps(result, indent=2, sort_keys=True))
    required = [
        result["trigger_recall"],
        result["required_operation_recall"],
        result["affected_node_recall"],
        result["unaffected_node_precision"],
        result["authority_pass_rate"],
    ]
    if any(value < 1 for value in required):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

