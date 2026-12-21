from __future__ import annotations

import argparse
from pathlib import Path

from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.runtime.planning_graph import PlanningRuntime

from .model import AnthropicPlanningModel, ScriptedPlanningModel
from .schemas import AssignmentBrief, CandidatePlan, ContributorDecision


def _print_plan(plan: CandidatePlan) -> None:
    print(f"Proposal: {plan.proposal_id}")
    print(f"Objective: {plan.objective}")
    print(f"Target: {plan.target_completion or 'unknown'}")
    print("Work items:")
    for item in plan.work_items:
        owner = item.owner.value or item.owner.status.value
        prerequisites = ", ".join(item.prerequisites) or "none"
        print(f"  {item.key}: {item.title} | owner: {owner} | after: {prerequisites}")
    print("Dependencies:")
    if not plan.dependencies:
        print("  none")
    for dependency in plan.dependencies:
        print(
            f"  {dependency.key}: {dependency.description} -> "
            f"{dependency.blocked_work_item_key}"
        )
    if plan.open_decisions:
        print("Open decisions:")
        for decision in plan.open_decisions:
            print(f"  {decision.key}: {decision.question}")


def _start(args: argparse.Namespace) -> None:
    assignment = AssignmentBrief.model_validate_json(Path(args.assignment).read_text())
    event = EventEnvelope.create(
        event_type=EventType.ASSIGNMENT,
        project_id=assignment.project_id,
        occurred_at=assignment.received_at,
        payload={"assignment": assignment.model_dump(mode="json")},
    )
    with PlanningRuntime(args.db, AnthropicPlanningModel()) as runtime:
        result = runtime.start(event)
    plan = CandidatePlan.model_validate(result.value["candidate_plan"])
    _print_plan(plan)
    print(f"Event ID: {event.event_id}")
    print(
        "Decision command: apm-plan decide "
        f"{event.event_id} approve --actor YOUR_ID --db {args.db}"
    )


def _decide(args: argparse.Namespace) -> None:
    if args.action == "edit":
        if not args.edited_plan:
            raise SystemExit("--edited-plan is required for an edit decision")
        plan = CandidatePlan.model_validate_json(Path(args.edited_plan).read_text())
        decision = ContributorDecision(
            action="edit",
            actor_id=args.actor,
            note=args.note,
            edited_plan=plan,
        )
        model = AnthropicPlanningModel()
    else:
        decision = ContributorDecision(
            action=args.action,
            actor_id=args.actor,
            note=args.note,
        )
        model = ScriptedPlanningModel({})
    with PlanningRuntime(args.db, model) as runtime:
        result = runtime.resume(args.event_id, decision)
    if result.interrupts:
        _print_plan(CandidatePlan.model_validate(result.value["candidate_plan"]))
        print("The edited plan passed through critic review and needs a new decision.")
    else:
        print(f"Status: {result.value['status']}")
        if result.value.get("committed_plan"):
            print(f"Committed: {result.value['committed_plan']['plan_version_id']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create and confirm a synthetic project plan")
    subparsers = parser.add_subparsers(dest="command", required=True)

    start = subparsers.add_parser("start")
    start.add_argument("assignment")
    start.add_argument("--db", default=".apm/planning.sqlite")
    start.set_defaults(handler=_start)

    decide = subparsers.add_parser("decide")
    decide.add_argument("event_id")
    decide.add_argument("action", choices=["approve", "edit", "reject"])
    decide.add_argument("--actor", required=True)
    decide.add_argument("--note")
    decide.add_argument("--edited-plan")
    decide.add_argument("--db", default=".apm/planning.sqlite")
    decide.set_defaults(handler=_decide)

    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
