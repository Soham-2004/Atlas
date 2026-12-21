from __future__ import annotations

import argparse
import json
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from agentic_project_manager.communication.fixtures import (
    active_policy,
    base_dependency,
    draft_script,
    follow_up_event,
    reply_event,
    reply_script,
)
from agentic_project_manager.communication.schemas import (
    DependencySnapshot,
    ReplyClassification,
)
from agentic_project_manager.planning.fixtures import (
    development_projects,
    event_for as planning_event_for,
    scripts_for as planning_scripts_for,
)
from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.planning.schemas import (
    CandidatePlan,
    ContributorDecision,
    FactStatus,
    PlanFact,
    PlanVersion,
)
from agentic_project_manager.replanning.fixtures import (
    DynamicScenario,
    event_for as replanning_event_for,
    scenarios,
    scripts_for_scenario,
)
from agentic_project_manager.replanning.schemas import (
    ChangeKind,
    ManagerDecision,
    PlanSnapshot,
    ProjectChange,
)
from agentic_project_manager.runtime.communication_graph import CommunicationRuntime
from agentic_project_manager.runtime.planning_graph import PlanningRuntime
from agentic_project_manager.runtime.replanning_graph import ReplanningRuntime


def _confirmed_initial_plan(directory: Path) -> tuple[PlanSnapshot, list[dict[str, Any]]]:
    project = development_projects()[0]
    event = planning_event_for(project)
    scripts = planning_scripts_for(project)
    scripts["critic"] = [scripts["critic"], scripts["critic"]]
    with PlanningRuntime(
        directory / "part2.sqlite", ScriptedPlanningModel(scripts)
    ) as runtime:
        proposed = runtime.start(event)
        candidate = CandidatePlan.model_validate(proposed.value["candidate_plan"])
        source_ref = f"synthetic_assignment:{project.name}"
        target_dates = {
            "approve_interface": date(2026, 9, 2),
            "implement_api": date(2026, 9, 8),
            "security_review": date(2026, 9, 12),
            "write_release_notes": date(2026, 9, 10),
            "deploy_api": date(2026, 9, 18),
        }
        corrected = []
        for item in candidate.work_items:
            owner = item.owner
            if item.key == "implement_api":
                owner = PlanFact(
                    value="Priya",
                    status=FactStatus.CONFIRMED,
                    evidence_refs=[source_ref],
                )
            corrected.append(
                item.model_copy(
                    update={
                        "owner": owner,
                        "target_date": target_dates[item.key],
                        "date_status": FactStatus.INFERRED,
                    }
                )
            )
        edited = candidate.model_copy(update={"work_items": corrected})
        runtime.resume(
            event.event_id,
            ContributorDecision(
                action="edit",
                actor_id="synthetic-contributor",
                note="Confirm implementation owner and visible target dates",
                edited_plan=edited,
            ),
        )
        final = runtime.resume(
            event.event_id,
            ContributorDecision(action="approve", actor_id="synthetic-contributor"),
        )
        version = PlanVersion.model_validate(final.value["committed_plan"])
    snapshot = PlanSnapshot.model_validate(version.model_dump(mode="json"))
    audit = [
        {
            "at": "2026-08-05T09:00:00Z",
            "kind": "assignment",
            "title": "Synthetic Nova Launch assignment imported",
            "actor": "synthetic-contributor",
        },
        {
            "at": "2026-08-05T09:06:00Z",
            "kind": "human_edit",
            "title": "Contributor confirmed implementation owner and dates",
            "actor": "synthetic-contributor",
        },
        {
            "at": "2026-08-05T09:08:00Z",
            "kind": "plan_version",
            "title": "Plan version 1 approved",
            "actor": "synthetic-contributor",
        },
    ]
    return snapshot, audit


def _apply_replans(
    directory: Path,
    current: PlanSnapshot,
    audit: list[dict[str, Any]],
) -> tuple[PlanSnapshot, list[dict[str, Any]], dict[str, Any]]:
    by_name = {item.name: item for item in scenarios()}
    ordered = [
        by_name["team_departure"],
        by_name["early_completion"],
        by_name["duration_overrun"],
        by_name["license_expiry"],
        by_name["scope_change"],
    ]
    versions = [
        {
            "version": current.version,
            "target": str(current.plan.target_completion),
            "trigger": "initial_plan",
            "decision": "approved",
            "actor": "synthetic-contributor",
        }
    ]
    for index, scenario in enumerate(ordered, start=2):
        event = replanning_event_for(scenario)
        model = ScriptedPlanningModel(scripts_for_scenario(scenario, current))
        with ReplanningRuntime(
            directory / f"part3-{index}.sqlite", model
        ) as runtime:
            proposal = runtime.start(event, current)
            result = runtime.resume(
                event.event_id,
                ManagerDecision(action="approve", actor_id="synthetic-manager"),
            )
        current = PlanSnapshot.model_validate(result.value["committed_plan"])
        versions.append(
            {
                "version": current.version,
                "target": str(current.plan.target_completion),
                "trigger": scenario.name,
                "decision": "approved",
                "actor": "synthetic-manager",
            }
        )
        audit.append(
            {
                "at": f"2026-08-{5 + index:02d}T10:00:00Z",
                "kind": "plan_version",
                "title": (
                    f"Plan version {current.version} approved after "
                    f"{scenario.name.replace('_', ' ')}"
                ),
                "actor": "synthetic-manager",
                "operations": len(proposal.value["candidate_patch"]["operations"]),
            }
        )

    base_overrun = by_name["duration_overrun"]
    pending_scenario = DynamicScenario(
        name="duration_overrun",
        event_type=base_overrun.event_type,
        change=ProjectChange(
            change_kind=ChangeKind.DURATION_OVERRUN,
            summary="Final security validation needs two extra days",
            affected_work_item_keys=["security_review"],
            duration_delta_days=2,
            source_ref="synthetic_event:final_validation_overrun",
        ),
        expected_monitor=base_overrun.expected_monitor,
        expected_operation_types=base_overrun.expected_operation_types,
        expected_targets={"security_review", "deploy_api"},
    )
    event = replanning_event_for(pending_scenario)
    model = ScriptedPlanningModel(scripts_for_scenario(pending_scenario, current))
    pending_runtime = ReplanningRuntime(directory / "part3-pending.sqlite", model)
    pending = pending_runtime.start(event, current)
    pending_runtime.close()
    pending_data = {
        "proposal_id": pending.value["candidate_patch"]["proposal_id"],
        "trigger": pending_scenario.change.summary,
        "status": "awaiting_manager",
        "target_before": str(current.plan.target_completion),
        "target_after": pending.value["candidate_patch"][
            "predicted_target_completion"
        ],
        "operations": pending.value["candidate_patch"]["operations"],
        "affected": pending.value["impact_report"][
            "directly_affected_work_item_keys"
        ],
        "downstream": pending.value["impact_report"]["downstream_work_item_keys"],
    }
    return current, versions, pending_data


def _communication_demo(
    directory: Path,
    audit: list[dict[str, Any]],
) -> dict[str, Any]:
    snapshot = base_dependency()
    policy = active_policy()
    follow_up = follow_up_event(requested_policy_id=policy.policy_id)
    partial = reply_event(
        message_id="synthetic-demo-partial",
        body="Review is complete, but the approval ID is still pending.",
        occurred_at=datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc),
    )
    answer = reply_event(
        message_id="synthetic-demo-answer",
        body="Approved with synthetic security ticket SR-104.",
        occurred_at=datetime(2026, 8, 14, 15, 0, tzinfo=timezone.utc),
    )
    model = ScriptedPlanningModel(
        {
            "follow_up_drafting": draft_script(snapshot),
            "reply_matching": [
                reply_script(partial, ReplyClassification.PARTIAL),
                reply_script(answer, ReplyClassification.ANSWER),
            ],
        }
    )
    with CommunicationRuntime(directory / "part4.sqlite", model) as runtime:
        sent = runtime.start(follow_up, snapshot, policy)
        snapshot = DependencySnapshot.model_validate(sent.value["updated_dependency"])
        partial_result = runtime.start(partial, snapshot)
        snapshot = DependencySnapshot.model_validate(
            partial_result.value["updated_dependency"]
        )
        answer_result = runtime.start(answer, snapshot)
        snapshot = DependencySnapshot.model_validate(
            answer_result.value["updated_dependency"]
        )
        messages = runtime.sandbox.messages()
    audit.extend(
        [
            {
                "at": "2026-08-14T10:00:00Z",
                "kind": "sandbox_send",
                "title": "Approved security follow-up sent in Slack sandbox",
                "actor": "policy_security_followup_v1",
            },
            {
                "at": "2026-08-14T12:00:00Z",
                "kind": "partial_reply",
                "title": "Partial reply kept dependency open",
                "actor": "synthetic-security-reviewer",
            },
            {
                "at": "2026-08-14T15:00:00Z",
                "kind": "answer",
                "title": "Authorised answer satisfied security approval",
                "actor": "synthetic-security-reviewer",
            },
        ]
    )
    return {
        "dependency_key": snapshot.dependency.key,
        "description": snapshot.dependency.description,
        "state": snapshot.dependency.state,
        "recipient": snapshot.dependency.required_from.value,
        "send_count": snapshot.send_count,
        "sandbox_messages": len(messages),
        "partial_reply_status": partial_result.value["status"],
        "answer_status": answer_result.value["status"],
    }


def build_demo_snapshot() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="apm-part5-demo-") as directory_name:
        directory = Path(directory_name)
        current, audit = _confirmed_initial_plan(directory)
        current, versions, pending = _apply_replans(directory, current, audit)
        communication = _communication_demo(directory, audit)

    work_items = [
        {
            "key": item.key,
            "title": item.title,
            "state": item.state,
            "owner": item.owner.value or "Unassigned",
            "owner_status": item.owner.status.value,
            "target": str(item.target_date) if item.target_date else None,
            "critical": item.critical,
            "prerequisites": item.prerequisites,
        }
        for item in current.plan.work_items
    ]
    dependencies = [
        {
            "key": item.key,
            "description": item.description,
            "blocked_work_item_key": item.blocked_work_item_key,
            "critical": item.critical,
            "state": (
                "satisfied" if item.key == communication["dependency_key"] else item.state
            ),
        }
        for item in current.plan.dependencies
    ]
    return {
        "synthetic": True,
        "project": {
            "id": current.plan.project_id,
            "title": "Nova Launch",
            "objective": current.plan.objective,
            "status": "active",
            "current_version": current.version,
            "target": str(current.plan.target_completion),
        },
        "versions": versions,
        "work_items": work_items,
        "dependencies": dependencies,
        "pending_approval": pending,
        "communication": communication,
        "audit": audit,
        "agent_graph": [
            {"name": "Planning supervisor", "status": "complete", "calls": 2},
            {"name": "Planning specialists", "status": "complete", "calls": 3},
            {"name": "Runtime monitors", "status": "watching", "calls": 4},
            {"name": "Re-planning supervisor", "status": "waiting", "calls": 1},
            {"name": "Authority critic", "status": "complete", "calls": 1},
            {"name": "Human manager", "status": "action_required", "calls": 0},
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    snapshot = build_demo_snapshot()
    payload = json.dumps(snapshot, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n")
    if args.json:
        print(payload)
    else:
        print(
            f"PLAN: version {snapshot['project']['current_version']} | target "
            f"{snapshot['project']['target']} | {len(snapshot['work_items'])} work items"
        )
        print(
            f"REPLAN: {snapshot['pending_approval']['status']} | "
            f"{snapshot['pending_approval']['target_before']} -> "
            f"{snapshot['pending_approval']['target_after']} | manager required"
        )
        print(
            f"COMMUNICATION: {snapshot['communication']['sandbox_messages']} sandbox "
            f"message | partial stayed open | answer {snapshot['communication']['state']}"
        )
        print(f"AUDIT: {len(snapshot['audit'])} source-linked records | synthetic only")


if __name__ == "__main__":
    main()
